# Provider dependencies

Optional providers never block unrelated features. If one is missing, its feature shows "Not configured" and everything else keeps working.

| Feature | Needs | If missing |
|---|---|---|
| Whole app | Postgres (`DATABASE_URL`) | Falls back to local SQLite (development only) |
| Invitation emails | Resend | Invitation is created; admin copies the link manually |
| Password reset emails | Resend | Request completes; no email sent (logged) |
| AI Workspace (G) | OpenAI | Module shows "Not configured" |
| OCR (G) | Google Cloud Vision | OCR disabled; other file analysis continues |
| Payments, subscriptions, store checkout (F) | Paystack only | Online payment disabled; no other gateway substituted |
| File storage (E/G) | Supabase Storage | Uploads disabled |
| SMS (D) | Termii | SMS channel off |
| Push (D) | FCM | Push channel off |
| WhatsApp (D) | WhatsApp Business Cloud API | WhatsApp channel off |
| Calls (D) | Daily **or** Agora (one, not both) | Calling hidden; no fake call buttons |
| Transport maps (H) | Google Maps | Routes shown as lists |
| Error monitoring (J) | Sentry | Errors go to Render logs |
| Product analytics (I) | PostHog | No analytics events |
