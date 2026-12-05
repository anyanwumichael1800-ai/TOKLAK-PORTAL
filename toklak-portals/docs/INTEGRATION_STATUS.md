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
| Firebase Cloud Messaging | Optional | **Configured, not verified**: HTTP v1 with a signed service-account token; tested with simulated responses | Push notifications | Turn on push in Preferences, send yourself a message |
| Google Maps (Embed API) | Optional | **Configured, not verified**: directions embed through a route's stops | Transport → Routes → Map | Open a route map |
| Daily | Optional | **Configured, not verified**: private rooms + meeting tokens; tested with simulated responses | School Connect video calls | Call a second account |
| OpenAI voice (speech-to-text, text-to-speech) | Optional (same key as Omega) | **Configured, not verified**: tested with simulated responses | Omega 🎤 talk and spoken replies | Talk to Omega once |
| ElevenLabs | Optional | **Configured, not verified**: Instant Voice Cloning + text-to-speech; tested with simulated responses | Omega "My own voice" (owner-only) | Make your own voice once |
| Agora | Not used | Daily does the calls; keys not needed | — | — |
| Sentry | Optional | **Configured, not verified**: server errors with personal data stripped | Monitoring | Check the first event after deploy |
| PostHog | Optional | **Configured, not verified**: anonymous server-side page views | Analytics | See page views in PostHog |
| Google Cloud Vision | Optional | **Configured, not verified**: DOCUMENT_TEXT_DETECTION; OpenAI vision is the fallback | Omega 📎 document reading | Attach a photo to Omega |
