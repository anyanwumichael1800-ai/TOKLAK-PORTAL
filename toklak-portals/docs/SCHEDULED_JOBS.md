# Scheduled jobs (event reminders, scheduled reports)

TOKLAK runs a few jobs on a timer:
- **Event reminders:** sent N days before an event, if the event asks for one.
- **Scheduled reports:** custom reports emailed every Monday or on the 1st of each month.

Render's free plan has no cron, so a free GitHub Action calls a secured address every hour. The jobs remember what they already did, so running them twice is harmless.

## Set up (5 minutes)
1. Make a long random secret, for example by running this in PowerShell: `[guid]::NewGuid().ToString() + [guid]::NewGuid().ToString()`.
2. **Render** → your service → Environment → add `CRON_SECRET` = that secret. Optionally add `SITE_URL` = `https://toklak-portal.onrender.com`. Save.
3. **GitHub** → repo → Settings → Secrets and variables → Actions → add:
   - `CRON_SECRET`: the same secret
   - `SITE_URL`: `https://toklak-portal.onrender.com`
4. GitHub → Actions → **Hourly scheduled jobs** → Run workflow. It should finish green and print something like `{"event_reminders": 0, "scheduled_reports": 0}`.

Without the secret, the address refuses every request (403). You can also run `python manage.py run_scheduled` from a Render shell.
