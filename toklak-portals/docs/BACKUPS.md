# Backups and uptime

## Daily database backup (free, runs on GitHub)

`.github/workflows/backup.yml` runs `scripts/backup.sh` every night at 02:17 Lagos time. It:

1. dumps the whole Supabase database with `pg_dump`,
2. encrypts the dump with AES-256 using your `BACKUP_PASSPHRASE` (nobody can open it without that passphrase),
3. uploads it to a **private** Supabase Storage bucket called `toklak-backups`,
4. deletes backups older than 30 days.

Status: **configured, not verified**. It is marked verified only after the first successful run on GitHub.

### One-time setup (about 10 minutes)

1. **Make the bucket.** Supabase → Storage → New bucket → name `toklak-backups` → leave "Public bucket" **off** → Save.
2. **Choose a passphrase.** Use a long sentence only you know. Write it on paper and keep it safe: **if you lose it, the backups cannot be opened.**
3. **Add four secrets on GitHub.** Repo → Settings → Secrets and variables → Actions → New repository secret:
   - `DATABASE_URL`: the same value as on Render.
   - `BACKUP_PASSPHRASE`: your sentence.
   - `SUPABASE_URL`: e.g. `https://xxxx.supabase.co`.
   - `SUPABASE_SERVICE_ROLE_KEY`: Supabase → Project Settings → API → `service_role` key.
4. **Test it.** Repo → Actions → "Daily database backup" → Run workflow. After 1–3 minutes it should be green, and a file `daily/toklak-YYYY-MM-DD.dump.enc` appears in the bucket.

### Restoring a backup (emergency only)

```bash
openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 -in toklak-2026-12-19.dump.enc -out db.dump
pg_restore --no-owner --no-privileges --clean --if-exists -d "$DATABASE_URL" db.dump
```

Practise restoring into a **new, empty** Supabase project first. Never practise on the live database.

## Uptime monitoring (free)

`/healthz` answers `{"status": "ok", "database": true}` when the site and database are both fine.

1. Create a free account at uptimerobot.com.
2. Add New Monitor → type **HTTP(s)** → URL `https://toklak-portal.onrender.com/healthz` → interval 5 minutes.
3. Add your email (and the mobile app for push alerts).

On Render's Free plan the service sleeps after 15 minutes without visitors. A 5-minute monitor keeps it awake during the day, but Free has a monthly hours limit. For real schools, use the Starter plan, which never sleeps.
