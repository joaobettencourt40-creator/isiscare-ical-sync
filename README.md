# Isiscare iCal Sync

Runs `sync_icals.py` on a schedule (every 2 hours, via GitHub Actions) to pull
checkout dates from the Bairro Alto Hostfully iCal feeds and create cleaning
job records in the Isiscare Airtable base. Safe to re-run — it de-duplicates
using each booking's iCal UID.

## Setup

1. Push this repo to GitHub.
2. In the repo, go to **Settings → Secrets and variables → Actions → New repository secret**.
3. Add a secret named `AIRTABLE_API_KEY` with a Personal Access Token that has
   `data.records:read` and `data.records:write` scopes on the Isiscare base.
4. That's it — the workflow in `.github/workflows/sync.yml` runs automatically
   every 2 hours, and can also be triggered manually from the Actions tab
   ("Run workflow").

## Running locally

```bash
pip install -r requirements.txt
AIRTABLE_API_KEY=your_token_here python sync_icals.py
```
