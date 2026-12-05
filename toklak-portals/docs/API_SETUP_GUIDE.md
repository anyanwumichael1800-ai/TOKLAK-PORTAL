# API setup guide

Only set up what the current phase needs. Put values in `.env` locally and in Render → Environment in production. Never paste keys into chats, code, or commits.

## Needed now
**Supabase (database)**: see DEPLOYMENT.md step 1 → `DATABASE_URL`, `DB_SSL_REQUIRE=1`.

**Resend (email)**
1. resend.com → Domains → add your domain, add the DNS records it shows, wait for "Verified".
2. API Keys → Create (permission: Sending access) → `RESEND_API_KEY`.
3. `EMAIL_FROM="TOKLAK PORTALS <no-reply@yourdomain.ng>"` (must use the verified domain).
4. Test: Settings → Invitations → invite your own second email address.

## Later phases
- **OpenAI** (Phase G): platform.openai.com → API keys → `OPENAI_API_KEY`. Set a monthly budget limit in the OpenAI dashboard.
- **Paystack** (Phase F): dashboard → Settings → API Keys & Webhooks → test keys first (`pk_test_…`, `sk_test_…`).
- **Supabase API** (Phase D/E): Project Settings → API → `SUPABASE_URL`, anon key, service-role key (service-role is server-only).
- Termii / FCM / WhatsApp / Maps / Daily or Agora / Sentry / PostHog / Google Cloud Vision: only when their module is built.
