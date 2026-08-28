#!/usr/bin/env python3
"""
sync_icals.py

Fetches iCal (.ics) feeds from Hostfully for each Bairro Alto apartment (and the
full-building package feed), and creates cleaning-job records in Airtable's
"Trabalhos" table for any checkout that doesn't have a job yet.

Safe to run on a schedule (cron, GitHub Actions, etc.) - it de-duplicates using
each booking's iCal UID, stored in the "iCal UID" field on Trabalhos, so re-running
it will never create the same job twice.

Requires:
    pip install icalendar requests

Environment variable required:
    AIRTABLE_API_KEY   - a personal access token with data.records:read/write
                          scope on the Isiscare Job Scheduler base.
"""

import os
import sys
from datetime import date, timedelta
from icalendar import Calendar
import requests

# --- Configuration -----------------------------------------------------

BASE_ID = "appdMLdjaqmbPKLGc"
TRABALHOS_TABLE_ID = "tblMTXpXfc4LAbTbe"

# Field IDs on Trabalhos
FLD_DATA = "fldVuQtoPHXzdasUC"          # Data (date) - checkout date
FLD_PROPRIEDADE = "fldguYjg0nDtY0zIc"   # Propriedade (linked record)
FLD_NOTAS = "fldn1P58gtiQwMiHT"         # Notas para o Responsável
FLD_ICAL_UID = "fldpWTo5a0vEnrptm"      # iCal UID (dedup key)

# Each entry: which iCal feed maps to which Airtable property record(s).
# A single-apartment feed maps to one property. The full-building package
# feed maps to all 4 apartments - one job gets created per apartment per
# booking.
FEEDS = [
    {
        "label": "Bairro Alto 1",
        "ical_url": "https://platform.hostfully.com/api/public/calendars/properties/7eccd1aa-b368-4eca-9ba4-944ac0905422/calendar.ics?showHold=true",
        "property_record_ids": ["recmQ0d9yy6WF7rCP"],
        "checkout_offset_days": 0,
    },
    {
        "label": "Bairro Alto 2",
        "ical_url": "https://platform.hostfully.com/api/public/calendars/properties/99e87c12-d82a-4c50-a3d5-37cd0fa09b18/calendar.ics?showHold=true",
        "property_record_ids": ["recCZOya1uqiVk7Mk"],
        "checkout_offset_days": 0,
    },
    {
        "label": "Bairro Alto 3",
        "ical_url": "https://platform.hostfully.com/api/public/calendars/properties/b21e4e19-6fbe-41bf-a8ea-896fc17e45e3/calendar.ics?showHold=true",
        "property_record_ids": ["receAZDJ5ct3fUr2x"],
        "checkout_offset_days": 0,
    },
    {
        "label": "Bairro Alto 4",
        "ical_url": "https://platform.hostfully.com/api/public/calendars/properties/67e78f4f-c79e-4679-8735-72446b26a7a8/calendar.ics?showHold=true",
        "property_record_ids": ["recPLY5cqT0qftMEy"],
        "checkout_offset_days": 0,
    },
    {
        "label": "Bairro Alto - Full Building (package bookings)",
        "ical_url": "https://platform.hostfully.com/api/public/calendars/properties/f517dd63-37fc-4b80-ab68-0210e6b4f899/calendar.ics?showHold=true",
        "property_record_ids": [
            "recmQ0d9yy6WF7rCP", "recCZOya1uqiVk7Mk",
            "receAZDJ5ct3fUr2x", "recPLY5cqT0qftMEy",
        ],
        # This listing's feed gives DTEND as the last night of the stay
        # rather than the checkout day itself - confirmed against real
        # bookings. The individual apartment feeds above do NOT need this.
        "checkout_offset_days": 1,
    },
]

AIRTABLE_API_URL = f"https://api.airtable.com/v0/{BASE_ID}/{TRABALHOS_TABLE_ID}"


# --- Helpers -------------------------------------------------------------

def fetch_bookings(ical_url, checkout_offset_days=0):
    """Fetch and parse an iCal feed into a list of (uid, checkout_date, guest_summary)."""
    resp = requests.get(ical_url, timeout=30)
    resp.raise_for_status()
    cal = Calendar.from_ical(resp.text)

    bookings = []
    for component in cal.walk("VEVENT"):
        uid = str(component.get("UID"))
        summary = str(component.get("SUMMARY", ""))
        dtend = component.get("DTEND").dt
        raw_end = dtend if isinstance(dtend, date) else dtend.date()
        checkout_date = raw_end + timedelta(days=checkout_offset_days)
        bookings.append((uid, checkout_date, summary))
    return bookings


def existing_uids(headers):
    """Pull every iCal UID already stored in Trabalhos, so we know what to skip."""
    uids = set()
    params = {"fields[]": FLD_ICAL_UID, "pageSize": 100, "returnFieldsByFieldId": "true"}
    offset = None
    while True:
        if offset:
            params["offset"] = offset
        r = requests.get(AIRTABLE_API_URL, headers=headers, params=params, timeout=30)
        r.raise_for_status()
        payload = r.json()
        for rec in payload.get("records", []):
            uid = rec.get("fields", {}).get(FLD_ICAL_UID)
            if uid:
                uids.add(uid)
        offset = payload.get("offset")
        if not offset:
            break
    return uids


def create_job(headers, checkout_date, property_record_id, uid, note):
    body = {
        "fields": {
            FLD_DATA: checkout_date.isoformat(),
            FLD_PROPRIEDADE: [property_record_id],
            FLD_ICAL_UID: uid,
            FLD_NOTAS: note,
        }
    }
    r = requests.post(AIRTABLE_API_URL, headers=headers, json=body, timeout=30)
    r.raise_for_status()
    return r.json()


# --- Main ------------------------------------------------------------------

def main():
    api_key = os.environ.get("AIRTABLE_API_KEY")
    if not api_key:
        print("ERROR: set the AIRTABLE_API_KEY environment variable.", file=sys.stderr)
        sys.exit(1)

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    print("Loading existing job UIDs from Airtable to avoid duplicates...")
    known_uids = existing_uids(headers)
    print(f"  {len(known_uids)} jobs already on file.\n")

    total_created = 0
    for feed in FEEDS:
        print(f"Checking feed: {feed['label']}")
        bookings = fetch_bookings(feed["ical_url"], feed.get("checkout_offset_days", 0))
        print(f"  {len(bookings)} booking(s) found in feed.")

        for uid, checkout_date, summary in bookings:
            if uid in known_uids:
                continue  # already have a job for this booking

            for property_record_id in feed["property_record_ids"]:
                note = f"{feed['label']}: {summary}"
                create_job(headers, checkout_date, property_record_id, uid, note)
                total_created += 1
                print(f"  + created job for {checkout_date} ({summary})")

            known_uids.add(uid)  # don't double-create if UID repeats within a run

        print()

    print(f"Done. {total_created} new job(s) created.")


if __name__ == "__main__":
    main()
