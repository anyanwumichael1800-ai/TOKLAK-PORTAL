# Changelog

## 0.9.4 — 2026-12-07 — Bus trips with parents' QR passes
- Transport: daily bus trips (`Trip`, `TripStop`), run by drivers/escorts on their phones (`/app/ops/transport/trips/`): start the morning or afternoon trip, mark each child Boarded / Dropped off / Absent (Undo for mistakes), scan a parent's QR pass with the phone camera (browser `BarcodeDetector`, Chrome/Android) or type its 8-character code (iPhone fallback), confirm with tick boxes, End trip with a red warning listing children still on board (recorded; transport managers alerted).
- Family bus pass (`FamilyTransportPass`, `/app/familylink/bus-pass/`): one QR code + short code per FamilyLink family (or per guardian without a family), covering the children of the family's verified guardians through active links; a child is left off if any guardian in the family is custody-restricted from them. Coverage is worked out live on each scan. "Get a new code" rotates it (audited). Shows each child's route, pickup point and today's bus status.
- Scans on a morning trip mark the family's children on that route as boarded; on an afternoon trip, dropped off. Other routes' children are ignored. Wrong codes limited to 10 per driver per 10 minutes (120 checks in total).
- Notifications: new category "School bus" (`transport`): in-app, WhatsApp and push on by default; SMS and email off unless the parent turns them on. Only guardians allowed to receive notices (verified, active, not custody-restricted) are told.
- Transport page: "Today's buses" panel (trips running, waiting / on the bus / dropped off / absent, children still on a bus in red); Trip history with route/date/problem filters.
- Reports: `bus_trips`, `bus_routes`, `bus_absence` (transport.manage) with charts; transport findings in insights; "children on a bus right now" in Operations.
- Omega: `bus_status` (read), `start_trip` and `mark_bus_child` (confirm first); pages `bus_trips`, `trip_history`, `my_bus_pass`.
- New permission `transport.trips`; new role "Bus Driver / Escort" (`driver`); Transport Manager gets `transport.trips` (existing schools get both through `sync_permissions` on deploy).
- Help: Transport guide updated; tutorial "Run a bus trip with parents' QR passes"; FAQ "How does my bus pass work?".
- Migrations: `ops.0002_bus_trips`, `notifications.0005_transport_category`.

## 0.9.3 — 2026-12-07 — Omega does anything, charts everywhere, Help & Documentation
- Omega can use any form in the app: `read_page` + `fill_form` (`apps/ai/pages.py`, `apps/ai/actions_more.py`). On Confirm the form is posted through the page's own view as the user, so permissions, plan checks, validation and audit all apply. Blocklist: passwords, two-step sign-in, recovery codes, email change, login/join, billing/Paystack, platform console, deleting the school, Head Admin hand-over.
- New Omega actions: academic years and terms (create, make current), subjects, assign subject to class, `add_sample_students` (≤30, labelled sample).
- `open_page` accepts any page key, URL name or /app/ path, with fuzzy matching against an automatic catalogue of every page (new pages are openable with no code change).
- Omega app knowledge: `app_guide` (help articles + module map + pages + Omega's own abilities, all built at runtime) and `school_insights`; `school_report` accepts every report key.
- Reports & Analytics: Analytics overview with KPI tiles, plain-English findings and up to 14 server-drawn SVG charts (`apps/reports/charts.py`); 16 new reports (income vs expenses, growth, collection rate, who has paid by class, payment methods, expenses by category, attendance trend and weekday, score histogram, grades, admissions, status, top products, staff by role, leave, payroll); period filter. "School at a glance" on the dashboard; collections chart on Finance home.
- Help & Documentation (`apps/help`): help centre with 70 articles (getting started per role, a guide for every module, tutorials, FAQs), search, release notes, system status, support tickets (platform console: /platform/support/). New optional env `SUPPORT_EMAIL`.
- `reportlab` added to requirements (PDF report cards needed it).

## 0.9.2 — 2026-12-05 — Omega opens pages, new look, integrations
- Omega `open_page` tool (`apps/ai/navigate.py`, ~65 pages): opens pages straight away, no confirmation; respects what the user may see.
- New logo and dark navy/blue/gold circuit theme (`static/brand/`, icons, theme layer in `toklak.css`).
- Push notifications via Firebase Cloud Messaging (`apps/notifications/push.py`, `DeviceToken`, `Preference.push`, `static/js/push.js`, push handlers in the service worker).
- Google Maps route maps (`ops:route_map`), Daily video calls (`apps/connect/calls.py`, `CallRoom`), Google Cloud Vision / OpenAI document reading for Omega (`apps/ai/vision.py`, 📎 in the dock).
- Pictures: `User.photo`, `Student.photo`, `School.logo` (private StoredFiles; `apps/core/photos.py`, `{% load photos %}` tags, `/app/photos/...` routes with their own access checks). Upload on My profile, School profile, Register/Edit student, the student page and HR's staff page. Shown in the top bar, menu, student list, staff list, members, parent portal and on PDF report cards.
- Omega voice: mic in the Omega box (MediaRecorder + silence detection, hands-free loop), `api_ask` accepts `audio` (OpenAI transcription), `api_speak/<message>` (OpenAI TTS, owner's own replies only), friendly any-language persona; `VoiceUsage` + cost-meter metrics `voice_heard_minutes` / `voice_spoken_minutes`.
- Omega voice settings (`/app/ai/voice/`): 13 preset voices with cached samples; "My own voice" via ElevenLabs Instant Voice Cloning (`apps/ai/cloning.py`, `VoiceProfile`), adults only, spoken-consent check, owner-only use, delete. New env: `ELEVENLABS_API_KEY`, `ELEVENLABS_MODEL`, `OPENAI_TTS_VOICE`, `OPENAI_TTS_MODEL`, `OPENAI_TRANSCRIBE_MODEL`.
- Sentry (scrubbed) and PostHog (server-side, anonymous) — `apps/core/analytics.py`.
- New env: `FCM_WEB_API_KEY`, `FCM_SENDER_ID`, `FCM_APP_ID`, `FCM_VAPID_KEY`, `GOOGLE_CLOUD_VISION_API_KEY`, `SENTRY_ENVIRONMENT`, `SENTRY_TRACES_SAMPLE_RATE`. Removed: `GOOGLE_CLOUD_PROJECT_ID`, `GOOGLE_APPLICATION_CREDENTIALS`. Agora is not used.

## 0.9.0 — 2026-12-05 — Omega and the "best school portal" batch
- School fees are records only (client decision): online fee checkout removed; any fee transaction reaching Paystack is rejected. Paystack takes subscription money only.
- Omega (renamed from "AI Workspace"): on-screen agent dock on every page (`static/js/ai-agent.js`) that plays each proposal on the real pages before a Confirm card; ~40 tools (`apps/ai/tools.py`, `apps/ai/actions.py`); long-term memory tools (`payment_history`, `student_history`, `search_history`, `recall_conversations`); JSON API (`/app/ai/api/…`); paused during CBT attempts; respects AI opt-outs; replies in the user's language.
- New apps: `planning` (timetable, lesson notes), `cbt`, `reports`, `safeguard` (pickup, consent, data requests, privacy), `staff` (records, payroll).
- Notifications: SMS (Termii) and WhatsApp (Cloud API, template messages) with per-category preferences and defaults; phone-number invitations with WhatsApp → SMS fallback; owner meter counts SMS/WhatsApp.
- PWA: manifest, icons, static-only service worker, offline page, Install button.
- PDF report cards (ReportLab); per-child "results are out" notices linking to the PDF.
- Generic audited edit screens for operations records.
- i18n: `LANGUAGES` en/yo/ig/ha, `User.language`, `UserLanguageMiddleware`, `locale/` (82 strings; regenerate with `python locale/build_locale.py .`).
- New permissions: `lessonnotes.review`, `payroll.manage`. New setting: `School.require_money_2fa`. New env: `TERMII_BASE_URL`, `TERMII_CHANNEL`, `WHATSAPP_TEMPLATE_NAME`, `WHATSAPP_TEMPLATE_LANG`, `WHATSAPP_API_VERSION`, `OPENAI_BASE_URL`, `LIBRARY_FINE_PER_DAY_KOBO`.
- Fixes found while building: CBT auto-submit was rolled back when a late answer arrived; AI proposals' failure status was rolled back; flaky certificate test; stale "Fees coming in Phase F" card in the parent portal; Omega could have helped students during tests (now paused).
- 425 automated tests on SQLite and Postgres 16; upgrade from the 0.8 database tested.

## 0.8.0 — 2026-12-05 — Phases F, G, H (one combined release)
- New apps: `finance`, `billing`, `store`, `ai`, `ops`.
- Finance: fees, invoices, payments with unique references, receipts, reversals, discounts, expenses, parent fee pages, Paystack checkout/verify/webhook (`/webhooks/paystack`).
- Billing: plans (seeded with the spec's proposed prices, editable at Super Admin → Plans), trials, grace period, server-side entitlement middleware, "Upgrade" badges, renewal banner, individual AI plans and credits.
- Campus Store: products, variants, stock movements, POS, refunds, low-stock alerts.
- AI Workspace: OpenAI tool-calling assistant with permission-checked read tools, confirm-before-acting proposals, rate limit, credits, token metering; spreadsheet student import.
- Operations: Library, Transport, Boarding, Health, HR leave, Procurement, Facilities, Security visitors, Clubs, Certificates (public `/verify/<code>/`), Complaints.
- New permissions: `finance.manage`, `store.manage`, `subscription.manage`, and `<module>.manage` for the 11 operations modules; `complaints.view` for everyone. New roles: School Nurse, Housemaster / Matron, Security Officer, Facilities Manager (added to existing schools by `sync_permissions`).
- New env: `PAYSTACK_PUBLIC_KEY`, `PAYSTACK_SECRET_KEY`, `OPENAI_MODEL`, `SUBSCRIPTION_TRIAL_DAYS`, `SUBSCRIPTION_GRACE_DAYS`, `LIBRARY_FINE_PER_DAY_KOBO`. New dependency: `openpyxl`.
- Fixes found while building: invoice lines now re-read totals under a lock; invoice due dates are never in the past; plain inputs and date fields styled consistently.
- 332 automated tests (SQLite + Postgres 16); upgrade from the 0.7.0 database tested.

## 0.7.0 — 2026-12-05 — Sprint 7: Phase D part 2 + Phase E
- Private file storage with upload safety (byte-level type check, limits, metadata stripping) and access-checked serving.
- Message attachments, class group chats, near-live updates.
- Events & Calendar.
- Classroom Activity Centre with review, publishing and family gallery.
- New permissions: `events.manage`, `activities.post`, `activities.review`. New env: `FILE_STORAGE`, `SUPABASE_STORAGE_BUCKET`.
- Fix found by tests: conversation page crashed after a context-name clash.

## 0.6.0 — 2026-12-05 — Sprint 6: Phase D (communication)
- New `notifications` app: in-app inbox, bell, email delivery by preference with delivery records, dedupe.
- New `connect` app: direct messages with contact rules, read state, reporting and moderation; announcements with a confirm-exact-recipients step.
- Automatic notices: absences, results submitted/returned/published, guardian verified, message reports.
- New permissions: `announcements.post`, `connect.moderate`.
- Fixes found by tests: conversation reuse between the same two people; verification notice used a stale record.

## 0.5.0 — 2026-12-05 — Sprint 5: gap filling
- Email verification (auto-on with Resend); two-step sign-in with recovery codes; mandatory for platform admins.
- Content-Security-Policy, Permissions-Policy, COOP headers.
- Role editor with anti-escalation rules; custom roles; restore removed members.
- Upgrades now remember which permissions each role was offered, so school removals stick.
- Merge duplicate guardians and families.
- Register edit window (per school); "Left early" attendance mark.
- Character ratings on report cards; print a whole class's report cards.
- Owner console: live users and a cost meter driven by measured usage and owner-entered prices.
- Email log (domain only) for usage metering.
- New dependencies: cryptography, pyotp, segno. New env: `REQUIRE_EMAIL_VERIFICATION`.

## 0.4.0 — 2026-12-05 — Sprint 4: Phase C part 2 (results)
- New `results` app: grading schemes and grades, assessment components per term, result sheets and scores, report comments.
- Score entry for subject teachers; approval workflow with return/reopen and per-sheet history; publish per class.
- Report cards (printable) for staff, parents (published only, permission-checked) and students.
- End-of-year promotion with repeaters and graduation; class labels follow the current year.
- Dashboard: results awaiting approval; quick links to registers and results.
- New permissions: `results.enter`, `results.manage`, `results.approve`, `results.view_all`.
- 167 automated tests (SQLite + Postgres 16).

## 0.3.0 — 2026-12-05 — Sprint 3: Phase C part 1 (academic structure + attendance)
- New `academics` app: academic years, terms/semesters, classes, subjects, class–subject–teacher assignments, per-year enrolments with history.
- New `attendance` app: daily class registers (present/late/absent/excused + reason), day overview, class term report, student and parent views.
- Teachers now see only students in classes they lead or teach (was: whole directory).
- Registration picks a real class; class changes go through an audited "Change class" action; withdrawing a student ends their enrolment.
- One-click conversion of old free-text class labels into classes and enrolments.
- New permissions: `students.view_all`, `academics.manage`, `attendance.take`, `attendance.manage` (added to existing schools on deploy).
- 132 automated tests (SQLite + Postgres 16).

## 0.2.0 — 2026-12-05 — Sprint 2: Phase B Student & Family Core
- New apps: `students` (students, admissions) and `familylink` (families, guardians, guardian links, access rules).
- Admission numbers: per-school prefix + year + locked sequence; manual numbers allowed and checked.
- Registration with optional guardian; sibling detection by email or Nigerian-normalised phone (no duplicate guardians).
- Admissions workflow: record, review, accept (creates student + guardian link) or reject with reason.
- Student 360 page; status changes; student portal login invitations.
- FamilyLink: family directory, guardian records, verification (method + who/when), per-link access flags, custody restrictions, ending links with history.
- Parent portal with child switching (validated on every request); student "My record" portal.
- Invitations can target a guardian or student record; teacher-parents keep their staff role.
- `sync_permissions` now also adds new permissions to existing schools' system roles (never removes).
- Dashboard: student, admissions and verification KPIs; parent and student cards.
- Fix: verification and student edits save only their own fields (a stale save could have unlinked a login).
- 95 automated tests (SQLite + Postgres 16).

## 0.1.0 — 2026-12-05 — Sprint 1: Phase A Foundation
- New Django project: core, tenants, accounts, navigation, dashboard, platform_admin apps.
- Multi-tenant schools with server-verified tenant resolution and school switching.
- Four sign-up doors: Head Admin (register school), Admin (invite link), Teacher (teacher code), Parent (email invitation).
- Per-school roles from 11 templates; permission codes seeded from the module registry.
- Head Admin protections and Admin-management rules.
- Member management, invitations, join-code rotation, roles viewer, school profile & branding, personal profile.
- Append-only audit log with secret redaction; school and platform viewers.
- 30-module navigation in 8 groups + Super Admin Console; honest "not yet built" pages.
- Role-aware dashboard using real data only.
- Super Admin Console: overview, school directory, suspend/reactivate, audit log, integration status.
- Integration registry for all spec providers (status only, never values).
- Login throttling, password reset via Resend, security headers, POST-only logout.
- Supabase hardening command (RLS deny-all on public tables).
- Render blueprint, build script, health check.
- 54 automated tests (SQLite + Postgres 16).
