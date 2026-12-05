# Deployment (Render + Supabase), step by step

## 1. Supabase database
1. supabase.com → New project. Region: pick the one closest to your Render region (e.g. Frankfurt for both). Save the database password somewhere safe.
2. Project → **Connect** → copy the **Session pooler** connection string (it starts `postgresql://postgres.<ref>:...@aws-...pooler.supabase.com:5432/postgres`). Replace `[YOUR-PASSWORD]` with your password.
   - Use the *Session pooler*, not "Direct connection" (direct is IPv6-only and Render can't reach it) and not the *Transaction pooler* on port 6543 (it breaks some Django database features).

## 2. Code on GitHub
Push this folder to a **private** GitHub repo. Make sure `.env` is not committed (`git status` should not list it).

## 3. Render service
1. render.com → **New → Blueprint** → choose the repo. Render reads `render.yaml`.
2. When asked, fill in:
   - `DATABASE_URL` = the Supabase session-pooler string from step 1
   - `PLATFORM_OWNER_EMAIL` = your email
   - `RESEND_API_KEY`, `EMAIL_FROM` = optional now (password reset and invitation emails need them)
   - `OPENAI_API_KEY` = optional now (nothing uses it until Phase G)
3. Click **Apply**. The build runs `build.sh`: install → collect static → migrate → cache table → permissions → RLS lock-down.
4. When it's live, open `https://<your-service>.onrender.com/healthz`: you should see `{"status": "ok", "database": true}`.

## 3a. File storage (Supabase Storage)
1. Supabase → Storage → New bucket → name `toklak-private`, **Public bucket: OFF**.
2. Supabase → Project Settings → API: copy the Project URL and the `service_role` key.
3. In Render set `FILE_STORAGE=supabase`, `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, `SUPABASE_STORAGE_BUCKET=toklak-private`.
   The service-role key stays on the server; it is never sent to browsers.

## 3b. New settings (Sprint 5)
- `PLATFORM_OWNER_EMAIL` = your email: unlocks the owner console (live users & costs).
- `REQUIRE_EMAIL_VERIFICATION` = leave unset (`auto`): verification switches on by itself once `RESEND_API_KEY` is set.
- After first sign-in, the Super Admin Console asks you to set up two-step sign-in with an authenticator app. Save the recovery codes.

## 3c. New settings (0.8.0)
- `PAYSTACK_PUBLIC_KEY`, `PAYSTACK_SECRET_KEY`: online payments. Set the Paystack webhook URL to `https://<your-service>/webhooks/paystack`.
- `OPENAI_API_KEY` (+ optional `OPENAI_MODEL`): AI Workspace assistant.
- `SUBSCRIPTION_TRIAL_DAYS` (30), `SUBSCRIPTION_GRACE_DAYS` (7), `LIBRARY_FINE_PER_DAY_KOBO` (5000 = ₦50): optional.
- The build's `sync_permissions` step gives existing schools the new permissions and roles; migrations give existing schools a full-access trial.

## 3d. New settings (0.9)
- SMS: `TERMII_API_KEY`, `TERMII_SENDER_ID` (optional `TERMII_BASE_URL`, `TERMII_CHANNEL`).
- WhatsApp: `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_BUSINESS_ACCOUNT_ID`, `WHATSAPP_VERIFY_TOKEN`, `WHATSAPP_TEMPLATE_NAME` (optional `WHATSAPP_TEMPLATE_LANG`, `WHATSAPP_API_VERSION`).
- Translations are committed as compiled `.mo` files in `locale/`; nothing extra to install on Render.

## 4. Create your Super Admin account
Render → your service → **Shell**:
```bash
python manage.py createsuperuser
```
Enter your email (the same as `PLATFORM_OWNER_EMAIL`), your name and a strong password. Then sign in and open `/platform/`.

## 5. Custom domain (optional)
Render → Settings → Custom Domains → add `portal.yourdomain.ng`, set the DNS record it shows, then add `DJANGO_CSRF_TRUSTED_ORIGINS=https://portal.yourdomain.ng` and `DJANGO_ALLOWED_HOSTS=portal.yourdomain.ng` in Environment.

## Every later deploy
Push to the main branch; Render rebuilds and re-runs `build.sh` (all steps are safe to repeat).

## Backups and recovery
- Supabase takes daily backups on paid plans (Project → Database → Backups). On the free plan, run `pg_dump` yourself regularly.
- To restore: Supabase backup restore, or `psql "$DATABASE_URL" < backup.sql`, then redeploy.
- Backup verification is a Phase J task: restore into a scratch project and run the tests against it.

## Local development
See README.md.
