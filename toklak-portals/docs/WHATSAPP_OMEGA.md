# Omega on WhatsApp (parents)

Parents chat with Omega on WhatsApp about **their own children**: attendance, the latest published results, fee balances, coming events, and today's gate clocking.

Status: **configured, not verified.** Built against Meta's documented WhatsApp Cloud API and tested with simulated messages. It becomes verified after a live test with a real number.

## Safety
- A number is answered only after it is **linked with a one-time code** shown in the parent's signed-in account (15 minutes, works once; only a hash is stored).
- Omega gets only the parent's own **verified, active, non-custody-restricted** children, and only the aspects (attendance, results, fees) the school shares on that link. It has **no tools**: it cannot change, send, pay or delete anything.
- Every webhook call must carry Meta's `X-Hub-Signature-256` made with your App Secret. Unsigned calls get 403, and the feature stays off until `WHATSAPP_APP_SECRET` is set.
- Message text is not stored; only message ids (kept 7 days, to ignore Meta's retries).
- Limits: 30 messages an hour per linked number, 3 replies a day to unknown numbers, 5 code tries an hour.
- AI answers use the school's Omega credits (recorded in AI usage). When AI is off or credits run out, Omega still answers the menu (1–5) and simple keywords without AI.
- Demo schools: works the same, but only with demo accounts.

## Setup (once, about 30 minutes)
You already have the WhatsApp Business Cloud API from notifications (`WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_BUSINESS_ACCOUNT_ID`, `WHATSAPP_VERIFY_TOKEN`).

1. **App Secret.** developers.facebook.com → your app → App settings → Basic → App secret → Show. On Render → Environment, add `WHATSAPP_APP_SECRET` with that value.
2. **Display number.** Add `WHATSAPP_DISPLAY_NUMBER`: your WhatsApp business number in international digits, e.g. `2349012345678`. It is used for the "Open WhatsApp" button.
3. Save on Render (it redeploys).
4. **Webhook.** In the Meta app → WhatsApp → Configuration → Webhook → Edit:
   - Callback URL: `https://toklak-portal.onrender.com/webhooks/whatsapp`
   - Verify token: the same value as `WHATSAPP_VERIFY_TOKEN`
   - Verify and save, then under Webhook fields **Subscribe** to `messages`.
5. **Test.** Sign in as a verified parent → My children → Omega on WhatsApp → Get my code → send it from your phone → you should get "✅ Linked!". Then send `1`.

Replies are free-form messages, which Meta allows within 24 hours of the parent's own message. Omega only ever replies, so no template is needed. Check Meta's current pricing for service conversations before going live.


## Staff mode (0.15)
When a school ticks "Let staff use Omega from WhatsApp" in Omega settings, staff can link their number on the
Omega on WhatsApp page. A linked staff number gets the full Omega with that person's permissions. Proposals are
confirmed by replying YES (NO cancels). Money, results, roles, student status, invitations and announcements are
never confirmed from WhatsApp; they wait in the app. Status: configured, not verified with a live number.
