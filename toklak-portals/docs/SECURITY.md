# Security

## In place (Phase A)
- **Tenant isolation**: school resolved from server session + DB membership check on every request; all lookups scoped to `request.school`; cross-school ids → 404. Tested against session tampering.
- **Authorization**: per-school DB roles/permissions; enforced in views and in `services.py` (not just hidden buttons).
- **Protected Head Admin**: DB constraint (one head per school) + service rules.
- **Supabase Data API closed**: RLS deny-all on every public table (`harden_supabase`, runs on each deploy).
- **Passwords**: Django PBKDF2 hashing; min 10 chars; common/numeric/similar-to-name rejected.
- **Login throttling**: 5 failures / 15 min per email+IP (shared DB cache); throttles are audited.
- **Sessions**: HttpOnly, SameSite=Lax, Secure in production, 12-hour lifetime; logout is POST-only.
- **Transport**: HTTPS redirect, HSTS, `X-Frame-Options: DENY`, nosniff, same-origin referrer policy.
- **CSRF** on all forms; **XSS**: Django auto-escaping, no `|safe` on user data; brand colour validated as hex.
- **Open redirect** blocked on `?next=`.
- **Audit log** append-only; metadata keys containing password/secret/token/key/code are redacted.
- **Secrets** only from environment; never displayed (integration page shows presence only); `.env` git-ignored; production refuses to boot without `DJANGO_SECRET_KEY`.
- **Django admin** disabled unless `DJANGO_ADMIN_PATH` is set to a secret path.
- **Parents cannot self-register**; invitations are single-use, email-bound, expire in 7 days.
- **No third-party scripts** at runtime (Alpine.js vendored).

## Children's data (Phase B)
- A guardian sees a child only if: their guardian record is linked to their login **in this school**, the school has **verified** them, the link is **active**, and it is **not custody-restricted**. One function (`familylink/access.py`) decides this; every portal view uses it.
- The selected child is re-validated on every request, so ending a link, removing verification or adding a custody restriction takes effect on the next page load.
- Parents cannot self-register or self-verify; accepting an admission never verifies a guardian.
- Teachers can see the student directory but not guardian contacts, addresses or family details.
- Custody restrictions require a written note; verification records method, who and when; all are audited.

## Teachers' access (Phase C)
- Without `students.view_all`/`students.manage`, a teacher sees only students actively enrolled this year in a class they lead or teach; other students' pages return 404.
- Registers can be taken only for those classes (or by `attendance.manage`), only for enrolled students, never for future dates; every save is audited with what changed.

## Results (sprint 4)
- Only the assigned subject teacher (or `results.manage`) can enter scores, only for students on that class's roster, only while the sheet is draft/returned.
- Approval, return, reopen and publish need `results.approve`; every step is recorded on the sheet and in the audit log.
- Parents and students see published subjects only; reopening a published sheet hides it immediately. Parents also need the per-child results permission.

## Sprint 5 additions
- **Two-step sign-in** (TOTP): secret encrypted with a key derived from `DJANGO_SECRET_KEY`; each code usable once; 8 hashed single-use recovery codes; code entry throttled; the session isn't signed in until the code is checked (5-minute window). Required for platform admins.
- **Email verification**: signed, 3-day links tied to the current email; enforced automatically once Resend is configured.
- **Role editor**: you can't grant permissions you don't hold, edit your own role, or change the Head Admin role; only the Head Admin edits the Admin role.
- **Headers**: Content-Security-Policy (self-only; scripts still need inline/eval), Permissions-Policy, Cross-Origin-Opener-Policy.
- **Owner console**: requires platform admin + 2FA + matching `PLATFORM_OWNER_EMAIL`; everyone else gets 404. The email log stores recipient domains only.
- ⚠️ Rotating `DJANGO_SECRET_KEY` invalidates all 2FA secrets (users must set it up again) and all sessions.

## Communication (Sprint 6)
- Who may message whom is decided on the server for every new conversation; parents can't contact other parents or students, students only their teachers.
- Only participants can read or post in a conversation (others get 404); removed members can't post.
- Reported messages: moderators see the reported message and the three before it, nothing else; hiding is audited.
- Announcements require `announcements.post`; the sender confirms the exact text and recipient count, and the send is refused if either changed after review.
- Notification links are internal paths only; email delivery outcomes are recorded without message bodies.

## Files & activities (Sprint 7)
- Files live in a private bucket (or a private folder in development) under random keys; there is no public URL. Every download goes through `/app/files/<uuid>/`, which checks the viewer can see the message or activity the file belongs to; otherwise 404.
- File type is detected from its bytes; only JPEG/PNG/WebP, PDF and MP4 are accepted. Photos are re-encoded, removing GPS location and camera details. Served files carry a sandboxing CSP and `nosniff`.
- Activities reach families only after review and publication; taking one down hides its media immediately.

## Payments, plans, AI and operations (0.8.0)
- Paystack is the only gateway, and it takes subscription money only; school fees are never paid through TOKLAK (a fee transaction would be rejected, not applied). Checkout starts on the server (the secret key never reaches browsers). A payment counts only after the server re-verifies it with Paystack and the amount and currency match exactly; each reference is applied once, however many times Paystack calls back. Webhooks need a valid HMAC-SHA512 signature and are de-duplicated; the webhook's own amount is never trusted.
- Staff can't record "online" payments by hand; every manual payment needs a unique reference; reversals keep the receipt on record. Money is stored as whole kobo (no rounding drift).
- Plan entitlements are enforced on the server for every request (middleware), not just hidden in menus. Only `subscription.manage` holders pay for the school; personal AI plans never unlock school modules.
- AI: tools run as the signed-in member through the same visibility functions as pages, and only if the plan includes the module. Tool output is treated as data (system rules say to ignore instructions inside it). Any change is a proposal the person must confirm; permissions are re-checked at confirmation and each proposal runs once. Requests are rate-limited and credit-checked before calling OpenAI; the key stays on the server.
- Imports write nothing until the preview is approved; each import runs once and is audited.
- Health records are visible only to `health.manage` (School Nurse role and admins); guardians are told only that a child was sent home. Complaint handlers don't see a hidden filer's name. The certificate verification page shows only school, student name, title, date and validity, and is rate-limited per IP.
- Approvals can't be self-approved (leave, purchase requests).

## 0.9 additions
- Omega: the browser only *animates* steps; the change happens on the server after Confirm, with permissions re-checked and a single execution. Tools never return more than the page would show the same person. No tools exist for passwords, two-step sign-in, recovery codes, emails, payments, removing the Head Admin or deleting the school. Paused for students during CBT attempts; parents can opt a child out of AI use.
- CBT: correct answers and explanations are never sent while a test is open; option order is shuffled per attempt and mapped back on the server; the deadline is set when the attempt starts and enforced server-side; page-leaving is counted for teachers.
- Pickup: codes are 6 digits, valid for one use on one day, rate-limited at the gate (20 tries / 10 min per staff); restricted guardians are flagged "DO NOT RELEASE"; every release is logged and parents notified. Pickup photos are private files served only to gate staff and the child's guardians.
- Staff bank account numbers, pension PINs and tax IDs are encrypted at rest (Fernet, key derived from `DJANGO_SECRET_KEY`); only payroll staff see the account numbers (bank schedule download is audited). Payroll must be approved by a second person when one exists.
- Service worker caches static files only, never school pages. CSV exports are protected against spreadsheet formula injection.
- Data-protection: self-service JSON export (rate-limited, audited), requests to the school with recorded answers, consent history kept append-only.

## 0.9.2 integrations
- Third-party origins are allowed only on the page that needs them: Google Maps frames on the route-map page; Daily frames, camera and microphone on the call page; Firebase scripts on the notification-preferences page. Every other page keeps the strict policy.
- Video rooms are private, expire after 2 hours and need a per-person token, which is only issued to the conversation's participants. Calls aren't recorded.
- Push messages carry only what the in-app notification shows; dead device tokens are deleted. The Firebase private key stays on the server.
- Sentry: `send_default_pii` off, and a scrubber removes users, cookies, form bodies, query strings and headers (except user-agent/referer).
- PostHog: sent from the server only, with hashed user/school IDs and numbers removed from paths; no browser tracking script.
- Omega document reading: the photo is re-encoded (location data removed), not stored, and the text is marked to Omega as data, not instructions.

- Pictures are private: a person's picture is visible only to people who share a school with them; a student's photo only to staff who can see that student, the child's verified parents and the student; a school logo only to its members. Uploads are checked as real images, shrunk to 512 px and stripped of location data; old pictures are deleted when replaced. The general file route never serves them.

## Omega's voice
- Voice recordings go to OpenAI only to be written down; TOKLAK does not store them. Omega reads aloud only its own replies in the listener's own conversations (no arbitrary text-to-speech), rate-limited to 120 spoken replies an hour per person, and paused during CBT.
- The microphone is allowed for TOKLAK's own pages only (`Permissions-Policy: microphone=(self)`); audio plays from `blob:` URLs only.
- "My own voice" (voice copying): adults only (never students or anyone linked to a student record); recorded live in the browser while reading a consent statement that includes the person's own name, which is transcribed and checked before any copy is made (a random clip of someone else is refused); used only to read Omega's replies to that same person, never for messages, calls, notices or anything other people hear; one-tap delete removes it from ElevenLabs and TOKLAK; creation and deletion are audited.

## Credential rotation
1. Create the new key at the provider.
2. Update it in Render → Environment → Save (service restarts).
3. Confirm the Integrations page shows "Configured" and the feature works.
4. Revoke the old key at the provider.
Paystack: after rotating the secret key, webhooks signed with the old key are rejected; nothing else changes. OpenAI: rotate any time.
Teacher code / staff join codes / admin link: Settings → Join codes. "Make new code" (or "Generate new link") stops the old one instantly; a staff code can also be switched off.

## Staff join codes (0.9.6)
- One code per staff role, unique across the platform (`ABC-XXXX`, 4 characters from a 32-letter alphabet). Off until a Head Admin/Admin turns it on; "New staff need approval" is on by default, so a guessed or leaked code only produces a request that someone must approve.
- Wrong codes are limited to 10 per IP address per 15 minutes across the Teacher and Staff doors (`join.code_throttled` is audited). A wrong code never creates an account.
- Codes can never grant Head Admin, Admin, Parent, Student, or any role that holds `users.manage`, `roles.manage`, `school.settings`, `join.admin_link`, `join.teacher_code`, `join.staff_codes`, `subscription.manage` or `integrations.view`. Checked when the code is made, when it is used and when the person is approved.
- Waiting members (`status = pending`) have no access: the tenant middleware and every query use `status = active` only.
- Code values are never written to the audit log, and Omega never reads them (the page is on Omega's blocklist; its tools return on/off state only).

## Open items
See KNOWN_ISSUES.md (email verification, 2FA, per-IP global rate limits, Content-Security-Policy header).
