# Integration status

Live status is on the **Integrations** page in the app and on the Super Admin Console. "Configured" = credentials present; it is never shown as "Verified" until a safe live test exists.

| Provider | Level | Status in this build | Used by | Live test |
|---|---|---|---|---|
| Supabase Postgres | Required (prod) | Code ready; tested on Postgres 16 locally | Everything | `/healthz` |
| Resend | Optional | Code ready (invitations, password reset); not tried with a live key | Email | Planned: send to owner address |
| OpenAI | Optional | **Configured, not verified**: Chat Completions with tool calling; tested with simulated responses | AI Workspace (G) | Ask one question after adding the key |
| Paystack | Optional (only gateway) | **Configured, not verified**: initialize, verify, signed webhook; tested with simulated responses | School subscriptions and personal AI plans only (no school fees) | Test-mode payment after deploy (DEPLOY_ONCE.md 4a) |
| Supabase Storage | Optional (required for uploads in production) | Code ready; not tried against a live bucket | Files (E) | Upload one photo after deploy |
| Termii (SMS) | Optional | **Configured, not verified**: send API; tested with simulated responses | Notices, phone invitations | Send yourself a test notice |
| WhatsApp Business Cloud API | Optional | **Configured, not verified**: template messages; needs an approved template | Notices, phone invitations | Send yourself a test notice |
| FCM, Daily/Agora, Google Maps, Sentry, PostHog, Google Cloud Vision | Optional | Not used yet | See PROVIDER_DEPENDENCIES.md | — |
