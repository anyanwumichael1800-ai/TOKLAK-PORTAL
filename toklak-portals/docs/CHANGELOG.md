# Changelog

## 0.16.0 — 2026-12-24 — TOKLAK teaches itself; Omega does certificates
- **Welcome on first login**, different for Head Admin, teacher, bursar, gate officer, parent and other staff, with 2–3 next steps (links or ready Omega prompts), Show me around, What can Omega do?, Maybe later.
- **Guided tour** (`static/js/tour.js`): bubbles on the menu, briefing, bell, Omega button, page tips, Help and profile; Skip/Done remembered; replay from Help (`?tour=1`).
- **Omega can help here** tips on many pages (students, attendance, results, finance, academics, clocking, events, announcements, messages, lesson notes, homework, CBT, store, health, early warning, dashboard), filtered by role; hide/show per person.
- **Helpful empty pages** (students, classes, events, homework, invoices, attendance) point to the Omega way.
- **What can Omega do?** page (`/app/ai/help/`, the ? button in the top bar): golden rule, attach-file choices, example prompts by area for the person's role, search, Try it buttons.
- **New in TOKLAK** card for existing users after an update (`apps/ai/onboarding.RELEASES`); new people skip old news.
- **Certificates & Alumni with Omega:** `issue_certificate` (testimonial, completion, award, transfer, participation; one student or a whole class; opens the printable certificate; undo for one), `list_certificates`, `revoke_certificate`, `add_alumnus`, `email_alumni`.
- **Rule 18:** Omega must try a specific tool, then the operations tools, then read_page + fill_form on any page, before ever saying something can't be done.

## 0.15.1 — 2026-12-24 — Set up my school with Omega
- Guided page (`/app/ai/setup/`, Head Admin / `school.settings`; button on the dashboard setup checklist and the Omega page): school details, sections and arms, school year and terms (Nigerian calendar filled in), subjects per section, score split, grading (WAEC A1–F9, A–F or custom), staff clock-in times, working days and gates, fees.
- Omega tool `setup_school` (also usable from a chat interview). One Confirm creates everything in one transaction; re-running never duplicates; each fee follows as its own proposal. A "what's next" page lists the remaining human steps.

## 0.15.0 — 2026-12-24 — Omega in control (safely)
- **School instructions & lessons** (Omega → Omega settings, Head Admin / `school.settings`): standing rules for every chat; lessons Omega learns from corrections (`remember_for_school`, confirmed) are used in chats and when reading forms.
- **Batch admission forms** (Omega → Batch admission forms): up to 30 photos or a scanned PDF, read one by one (1 AI credit each), one editable review table with unclear fields highlighted, register all ticked; the form is kept on each student's Documents.
- **Checks before saving:** possible duplicate students, odd Nigerian phone numbers, existing families, unlikely ages; possible double fee payments.
- **Multi-step jobs:** `propose_plan` — one approval, steps run in order in one transaction; money, results, roles, student status and announcements pause for their own Confirm.
- **Undo** (10 minutes) for registers, scores, student registration (removes a new parent too), classes, events and lessons.
- **Trusted routine tasks:** the school may let Omega do a short fixed list of low-risk jobs without asking; each is logged ("ai.action_auto") and can be undone. Risky tools can never be trusted.
- **Morning briefing:** dashboard card and `/app/ai/briefing/`; delivered hourly-check on school days at the school's hour (in-app, optional email). Rule-based, no AI cost.
- **Early warnings:** Monday digest to early-warning viewers about serious flags.
- **Omega on WhatsApp for staff** (school switch): same permissions as the app; reply YES/NO to proposals; risky actions must be confirmed in the app. Configured, not verified live.
- Scanned PDFs attached to Omega are now read page by page.

## 0.14.0 — 2026-12-19 — Every module completed
- **Fix:** iPhone (HEIC) photos were refused for student photos, profile pictures and school logos ("Only photos (JPEG, PNG or WebP) can be uploaded"). HEIC is now read and converted to JPG; the photo size limit is 15 MB.
- **Scheduled jobs** (`apps/core/scheduled.py`): event reminders, scheduled reports and planned plan changes. Run hourly by `.github/workflows/scheduled.yml` calling `/internal/run-scheduled/` with `CRON_SECRET`, or `python manage.py run_scheduled`. Set-up guide: `docs/SCHEDULED_JOBS.md`.
- **Classroom Activity:** camera buttons, media library, reports.
- **FamilyLink:** family history.
- **School Connect:** voice notes, read-receipt privacy switch, “Seen by N” in groups, search, message requests, settings.
- **Events:** reminders, RSVP with capacity and deadline, private iCal calendar link.
- **Attendance:** analytics; method setting (gate scans can fill the register); absence reason can be required.
- **Notifications:** delivery history, school channel rules, message templates.
- **Reports:** custom reports and scheduled report emails.
- **Omega:** reads PDFs, spreadsheets and audio recordings; workspaces; task planner.
- **Subscription:** downgrade at period end; add-ons (Omega credits, extra module) via Paystack.
- **Integrations:** live connection checks, integration log, webhook status, usage.
- **Settings:** academic settings, data export ZIP (Head Admin with two-step sign-in), backup status.
- New requirement: `pypdf==7.4.2` (checked on PyPI). New env: `CRON_SECRET`, optional `SITE_URL`.
- All 30 modules are marked Built (`docs/MODULE_AUDIT.md`).
- Migrations: events 0002, attendance 0003, notifications 0007, connect 0005, reports 0001, ai 0005, billing 0003, core 0004.

## 0.13.0 — 2026-12-19 — Finance, Campus Store and Academics completed
- **Finance:**
  - **Verify payments:** parents report a bank or transfer payment (reference, optional teller photo) and the bursar confirms it, which records the payment and sends the receipt, or rejects it with a reason. Fees are still never paid through TOKLAK.
  - **Payment plans** on invoices: 2–6 instalments that must add up to the balance, with late flags; parents are told.
  - **Other income** (donations, PTA, hire, grants).
  - **Budgets** per expense category per term (budget vs spent).
  - **Ledger:** every money movement with a running balance, journal entries for anything else, CSV.
  - **Bank reconciliation:** upload a statement CSV; credits are matched by reference, or by the same amount within 3 days; shows what's in the bank but not in TOKLAK, and the reverse.
  - **Imports:** payments and expenses from CSV, recorded exactly like typed entries.
- **Campus Store:** suppliers; purchase orders, which add stock as goods arrive (capped at what was ordered); **parent orders** (parents order for their child and pay at the store when collecting, which makes a normal sale; switch on in Settings); customer accounts; low-stock alerts to managers; reports (by item, method, day, stock value, CSV); settings (online orders, collection point, receipt note, alerts).
- **Academics** (`apps/learning`): curriculum (scheme of work per class subject per term, weeks marked taught, coverage overview); learning materials (private files or links, for the class and their parents); online lessons (meeting links, class and parents told, cancel, add recordings); academic progress across terms (chart and per-subject table, for staff, the student or parents); academic analytics (class × subject averages, pass rate, strongest subject, curriculum coverage).
- Marked Built: Finance, Campus Store, Academics.
- Migrations: `finance.0002`, `store.0002`, `learning.0001`. Tests: `tests/test_finance_more.py`, `tests/test_store_more.py`, `tests/test_academics_more.py`.

## 0.12.0 — 2026-12-19 — 13 modules completed (Partial → Built)
- Full audit of every module's promised features: `docs/MODULE_AUDIT.md` lists what is now covered and the exact gaps left in the 14 modules still marked Partial.
- **Operations modules:** every module has an **Overview** tab (record counts and what needs attention: overdue loans, due maintenance, late exeats, unsafe inspections, ending contracts…) and **Download CSV** on every list (same columns and rows the viewer may see; audited).
- **New sections:**
  - Library: reservations, digital resources, members & cards.
  - Transport: vehicle maintenance, transport fees billed onto term invoices.
  - Boarding: exeat check-out/in (parents told), visitors, welfare, boarding fees billed onto invoices.
  - Facilities: buildings, rooms, assets, preventive maintenance, inspections (Unsafe alerts the Head).
  - Health (restricted): medication given, nurse notes, welfare cases, support plans.
  - Security: incident reports, emergency procedures with drills (visible to everyone who can open Security).
  - HR: vacancies and applicants, contracts, benefits, performance reviews (staff see their own), training.
  - Procurement: suppliers, budgets (committed vs left).
  - Clubs: schedule & training, competitions, achievements.
  - Certificates: alumni directory, alumni events, a printable branded certificate, email to alumni who agreed.
  - Complaints: assign to me, escalate to the Head.
- **Student & staff records** (`apps/records`): student documents (private), behaviour notes (shareable with parents, who are told), discipline cases (parents asked to contact the school), staff documents, departments with heads, and a staff record page with contracts, reviews, training and leave. New permissions `students.behaviour` (Teacher, Principal) and `students.discipline` (Principal).
- Marked Built: Library, Transport, Boarding, Facilities, Health, Security, Procurement, Clubs, Complaints, Students, Teachers & Staff, HR, Certificates.
- Migrations: `ops.0003`, `records.0001`. Tests: `tests/test_ops_complete.py`, `tests/test_records.py` (every role × every operations page).

## 0.11.0 — 2026-12-19 — Offline register & scores, forms & consent, merit & house points
- **Offline register and scores.** `static/js/outbox.js` (on every app page) sends opted-in forms (`data-offline-label`) with fetch. If the network is down or drops, the form's fields are kept in this phone's localStorage, tagged with the user id (another account on a shared phone never sends them), and sent automatically on reconnect, every 30 s, and on each page load. A bottom bar shows what's waiting, with Try again / Discard for refusals. The register and score sheet answer `X-Toklak-Offline: 1` requests with JSON `{ok, message}` (`apps/core/offline.py`), so failures are exact (incomplete register, sheet approved meanwhile, edit window passed). Pages are still never cached, as before. Verified end to end in headless Chrome.
- **Forms & consent** (`apps/consent`, Community → Forms & consent, `forms.manage`; parents: Forms to sign, `/app/familylink/forms/mine/`). Consent (Yes/No) or acknowledgement, optional questions (required with `*`), classes or whole school, due date; draft → send (parents notified) → remind non-signers → close. Parents sign with a typed full name and a finger-drawn signature (PNG checked server-side). One answer per child, changeable by the same guardian until closed or due; receipt code = hash of form text, answer, answers, name and time; IP and device kept. Tally, CSV, printable signed copy. Only verified guardians of children in the chosen classes can sign. Audit: `consent.sent/reminded/closed/signed/changed`.
- **Merit & house points** (`apps/merits`, Learning → Merit points). Houses (separate from boarding), even share-out, moves. Teachers (`merits.award`) give +1…+5 with a reason to students in their classes (10 a day per student per teacher); demerits, unlimited and voiding need `merits.manage`. Points count for the student's house at the time. Student and parents notified. Term house table, top students, an assembly leaderboard screen, and student/parent views. Audit: `merits.awarded/voided/house_assigned/houses_shared`.
- New permissions `forms.manage`, `merits.award` (Teacher, Principal), `merits.manage` (Principal); Head Admin/Admin automatically.
- Help: offline register FAQ; consent forms and merit points tutorials.
- Migrations: `consent.0001`, `merits.0001`. Tests: `tests/test_community.py` (8, including every demo role loading every new page).

## 0.10.0 — 2026-12-19 — Exam practice, homework, early warning
- **Exam practice** (`apps/practice`, Learning → Exam practice, `/app/academics/practice/`). Teachers open a CBT question bank for practice with an exam style (`QuestionBank.practice_open`, `practice_exam`: WAEC, NECO, BECE, JAMB or school). A bank used in a published CA/exam/mock can't be opened, and drops out of practice while such a test is live, so answers can't leak. Students choose the number of questions (10/20/40/60) and an optional timer, and see their score, topic breakdown and corrections at the end; answers are never sent before finishing. **Explain with Omega** for any question is made once per question and cached (`OmegaExplanation`, school credits, `AIUsage`). **Topics to work on** (3+ answers, under 70%) and **Practise weak topics**. Teachers see per-class practice and the hardest topics; parents see their child's practice where results are shared.
- **Homework** (`apps/homework`, `/app/academics/homework/`). Set for class subjects you teach (`homework.set`) with instructions, due date, optional score and worksheet (photo/PDF); students notified, parents optionally. Students hand in text and/or a photo/PDF (editable until marked; late flagged; late can be refused). Teachers mark with score and feedback (student and parents notified); **Remind** non-submitters and their parents (once a day); cancel. Files are private: only the teacher, the student and that student's guardians can open them.
- **Early warning** (`apps/earlywarning`, `/app/academics/early-warning/`, `earlywarning.view`). Flags students in your classes for low or falling attendance, low or dropping averages (approved/published results), and missed homework, as Serious or Watch. **Follow-up notes** and **Ask parents to contact the school** (polite notice to verified guardians). Audit `earlywarning.followup`.
- New permissions `homework.set` and `earlywarning.view` (Teacher, Principal; Head Admin/Admin get them automatically; existing schools through `sync_permissions` on deploy). New Learning menu items: Homework / My homework, Exam practice, Early warning.
- Help tutorials: homework, exam practice, early warning.
- Migrations: `cbt.0002`, `practice.0001`, `homework.0001`, `earlywarning.0001`. Tests: `tests/test_learning.py` (10, including every demo role loading every new page).

## 0.9.9 — 2026-12-19 — Omega on WhatsApp for parents
- New app `apps/whatsapp`. Parents link their WhatsApp number once with a one-time `LINK-XXXXXX` code (My children → Omega on WhatsApp, `/app/whatsapp/`). Only a hash of the code is stored; it lasts 15 minutes and works once.
- Webhook `/webhooks/whatsapp`: Meta verify handshake; every POST must be signed (`X-Hub-Signature-256` with `WHATSAPP_APP_SECRET`) or it gets 403; replies are ignored for other business numbers; retried message ids are skipped; message text is never stored.
- Answers about the parent's OWN verified children only, and only what the school shares (attendance with gate times, latest published results, fee balances, events in the next 30 days). AI answers have no tools (read-only) and use school credits (`AIUsage`). Without AI it still answers menu numbers 1–5 and keywords. `UNLINK`/`STOP` stops it.
- Limits: 30/hour per linked number, 3/day to unknown numbers, 5 code tries/hour. Audit: `whatsapp.linked`, `whatsapp.unlinked`.
- New env: `WHATSAPP_APP_SECRET`, `WHATSAPP_DISPLAY_NUMBER`. Status: configured, not verified. Setup guide in `docs/WHATSAPP_OMEGA.md`. Help FAQ "Can I ask Omega about my child on WhatsApp?".
- Migration `whatsapp.0001_initial`. Tests: `tests/test_whatsapp_omega.py` (13).

## 0.9.8 — 2026-12-19 — Demo school, referrals, setup checklist, pricing page, backups
- **Demo school** (owner console → Demo school, `/platform/demo/`): one button builds "Bright Future Academy (Demo)" with 11 staff, 6 classes, 60 students with parents, 10 days of attendance, approved and published results, fees, payments, expenses, library, transport, boarding, clinic, visitors, store and today's gate clocking. One password, shown once. **Sign in as** any role (Head, Principal, Teacher, Accountant, Parent, Student…) with an orange demo bar and "Back to the owner console". Demo schools never send email, SMS, WhatsApp or push (in-app only), and invitation links are shown instead of sent. **Delete** removes the school and all its demo accounts. Switching is limited to `@demo.toklak.ng` accounts. Audit: `growth.demo_created`, `growth.demo_sign_in_as`, `growth.demo_deleted`.
- **Refer a school, get a free month** (Settings → Refer a school, `/app/growth/refer/`): each school has a code (`School.referral_code`); `/accounts/register-school/?ref=CODE` links the new school; on its first paid subscription the referrer gets 30 days added, once (`ReferralReward`), and its heads are notified. Demo codes are ignored.
- **Setup checklist** on the dashboard for heads of new schools: logo, academic year, classes, students, teachers, parents, fees, with a progress bar and Hide. Hidden for demo schools and once complete.
- **Features & pricing page** (`/pricing/`, linked from the landing page): features, live plan prices from the Plans table, FAQs, and a free-trial button that keeps `?ref=`.
- **Daily encrypted backups** (`.github/workflows/backup.yml`, `scripts/backup.sh`): pg_dump → AES-256 → private Supabase bucket `toklak-backups`, keeps 30 days. Configured, not verified: see `docs/BACKUPS.md` (also covers UptimeRobot on `/healthz`).
- PWA: the app no longer shows "You're offline" when one request fails; it retries and reconnects on its own (0.9.7 offline fix).
- Migrations: `tenants.0006_growth_fields`, `growth.0001_initial`. Tests: `tests/test_growth.py`, `tests/test_growth_pages.py`, `tests/test_offline_retry.py`.

## 0.9.6 — 2026-12-14 — Staff self sign-up with join codes
- Every staff role can now join by itself with a code for its role: drivers, nurses, accountants, librarians, security, gate officers, HR, store, transport, boarding, facilities, principals and any custom role. Codes look like `DRV-7K2P` (3-letter prefix from the role + 4 easy-to-read characters) and are unique across the platform, so the code alone says which school and which role (`apps/accounts/joincodes.py`, model `StaffJoinCode`).
- Never joinable: Head Admin, Admin, Parent, Student, and any role holding `users.manage`, `roles.manage`, `school.settings`, `join.admin_link`, `join.teacher_code`, `join.staff_codes`, `subscription.manage` or `integrations.view` (checked when a code is made, used and approved).
- Settings → **Join codes** (was "Teacher code & admin link"): a card per role with the code, Copy, an on/off switch, **Make new code** (old code stops at once, with a confirm), **New staff need approval** switch, and how many joined / are waiting. Codes are made the first time they're needed and start off; Teacher stays on with no approval, exactly as before (its value is still `School.teacher_join_code`). Admin link section unchanged. New permission `join.staff_codes` (Head Admin and Admin; existing schools get it through `sync_permissions`).
- Landing popup: new **Staff** door → `/accounts/join/staff/` (short link `/join/staff/`): enter the code → "You're joining Kestrel Hill Academy as School Nurse" → create an account or use the signed-in one → join. The Teacher door also accepts staff codes. Wrong or switched-off codes get a friendly message; 10 wrong codes per IP per 15 minutes on both doors (the Teacher door had no limit before).
- Approval: when on (the default for staff codes), the person's membership is `pending` (new status) and gives no access at all; they see a "Waiting for approval" page. Head Admins/Admins (`users.manage`) are notified and **Approve** / **Decline** under "Waiting for approval" on Members (also a dashboard tile). Decline deletes the request (audit kept). An invitation to someone waiting lets them in.
- Audit: `join.code_on`, `join.code_off`, `join.code_rotated` (`join.teacher_code_rotated` for teachers), `join.code_approval_on/off`, `join.code_throttled`, `member.joined`, `member.join_requested`, `member.approved`, `member.declined`. Codes are never logged. Admins are notified of every code join (teacher code included).
- Omega: `join_codes_status`, `join_requests` (read), `set_join_code`, `decide_join_request` (confirm first); pages `join_codes`, `staff_waiting`. Omega never reads codes out.
- Help: tutorial "Let drivers, nurses and other staff join with a code"; FAQs "How do I add a nurse, driver, accountant or other staff member?" and "I joined with a code and it says Waiting for approval"; getting-started (Head Admin, Admin, staff), Settings and Teachers & Staff guides and "Invite a teacher or staff member" updated.
- Migration: `accounts.0008_staff_join_codes`. Tests: `tests/test_staff_join.py` (41).

## 0.9.5 — 2026-12-14 — Gate clocking for staff and students
- New module **Gate Clocking** (`apps/clocking`, `/app/clocking/`, registry slug `clocking`, Operations group; 30 modules + console).
- Gate kiosk (`/app/clocking/gate/`): a full-screen page for a school tablet at the gate. Shows a QR code and a 6-character code that change every 30 seconds (HMAC of school + gate + 30-second window, key derived from `SECRET_KEY`; only the current and previous window are accepted, so screenshots stop working within ~60 s). The page fetches a small JSON endpoint, keeps the screen on (Wake Lock where supported), shows a big clock and the school name, says when it is offline or signed out, and keeps the gate tablet's session alive while open. Several gates per school.
- Staff clock in/out (`/app/clocking/me/`): scan with the in-app camera (`BarcodeDetector`) or type the code; the QR holds a link, so an iPhone's own camera app also works. First scan = in, next = out, with a confirm screen (late / left-early warning). Double scans within 2 minutes refused; 5 wrong codes per 10 minutes per person; device user-agent recorded. "Forgot to clock in, leaving now" option.
- Rules (Settings tab, `clocking.manage`): resumption/closing time, grace minutes, working days, optional times per employment type, exempt roles, "count absences from" date, students' late time and register check time. Absent = working day (not a calendar holiday, inside a term when terms are set) with no clock-in, no approved leave (HR) and no "duty elsewhere" mark. Gates and duty-elsewhere managed on the same page.
- Corrections: staff ask for a forgotten clock-in/out with a reason; `clocking.manage` approves/declines (not their own); audited and notified.
- Students: revocable personal QR per student on printable ID cards (`/app/clocking/cards/`, 10 per A4, 85.6 × 54 mm, photo/name/class/admission number/school logo); "Replace card" makes the old one stop working. The kiosk's "Scan student cards" mode scans cards with the camera (front/back camera switch, beep, big result panel) or takes a typed admission number with a photo confirm. First scan = arrived, later = left.
- Parents: new notification category "Gate arrivals" (`gate`: in-app, push and WhatsApp on by default; SMS and email off) — "Chinedu arrived at school at 7:42am" / "Chinedu left school at 3:31pm" to verified, non-custody-restricted guardians allowed to see attendance. My children shows today's gate status and a Gate history page.
- Register check (read-only on attendance): a student scanned in at the gate but marked absent in the class register, or not marked present by the check time, is flagged on the Today board and the class teacher is notified (post-save signal in a savepoint; register behaviour unchanged).
- Today board (`clocking.view`, refreshes every minute), History with filters and CSV, Monthly summary per staff member (working days, present, late, left early, absent, leave/duty, average arrival, hours) with CSV, per-staff and per-student month pages.
- Payroll: payroll run and payslip show each person's days absent and late arrivals for the month, for information only (no deductions).
- Reports: `staff_punctuality`, `staff_lates`, `staff_arrival_weekday`, `gate_arrivals`, `late_students_class` (`clocking.view`) with charts; clocking findings in insights; dashboard panel and quick actions.
- Omega: `clocking_status` and `my_clocking` (read), `decide_clock_correction` and `mark_staff_duty` (confirm first); pages `clock_in`, `gate_kiosk`, `clocking_today`, `clocking_history`, `clocking_summary`, `clock_corrections`, `clocking_settings`, `id_cards`. Omega can't read the live gate code or clock anyone in (`/app/clocking/gate/` and `/app/clocking/me/` are blocked for read/fill).
- Permissions: `clocking.view`, `clocking.gate`, `clocking.manage`; new role "Gate Officer" (`gate`: base + HR (leave requests) + `clocking.gate`); Security Officer gets `clocking.gate`; Principal and HR Manager get `clocking.view` + `clocking.manage`. Existing schools get them through `sync_permissions` on deploy. Gate officers can see student photos (to check faces at the gate).
- Help: Gate Clocking guide; tutorials "Set up the gate kiosk", "Clock in and out at the gate", "Print student ID cards", "Fix a forgotten clock-out"; FAQs "How do I get a message when my child arrives at school?", "Why does my clocking say Late or Absent?".
- Plans: the module is in Enterprise (`*`) and trials; add `clocking` to a plan's modules in the console to include it elsewhere.
- Migrations: `clocking.0001_gate_clocking`, `notifications.0006_gate_category`. Tests: `tests/test_clocking.py` (29).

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
