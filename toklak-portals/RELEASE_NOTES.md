# TOKLAK PORTALS: release notes (0.9.2 — Phases A–H, the "best school portal" batch, and integrations)

One combined release of everything built so far. Deploy with `DEPLOY_ONCE.md`.

## What schools get

**Foundation (A)**
- Many schools on one platform, each completely separate; one person can belong to several schools.
- Sign-up popup with five doors: Head Admin (registers the school), Admin (Head Admin's private link), Teacher (school's teacher code), Staff (a join code for each staff role — drivers, nurses, accountants, security and more — with optional approval), Parent (email invitation only).
- Head Admin can't be removed; only the Head Admin manages Admins. Roles and permissions are stored per school and editable (with anti-escalation rules).
- 30-module navigation that shows each role only what it may open; unbuilt modules are labelled, with no fake buttons.
- Audit log of every important action; Super Admin Console for the platform.

**Students & families (B)**
- Student records with automatic admission numbers, admissions workflow, Student 360 page.
- FamilyLink: families, guardians, identity verification, per-child access settings, custody restrictions, merge duplicates.
- Parent portal with child switching; student portal.

**Academics (C)**
- Years and terms (school-defined), classes, subjects, teacher assignments, enrolment history, end-of-year promotion.
- Teachers see only their own classes' students.
- Daily registers (present / late / left early / absent / excused + reason), with an edit window.
- Grading schemes, CA/exam components, score entry, approval and publishing workflow with history, printable report cards (single or whole class) with character ratings.

**Communication (D)**
- Notification bell and inbox; email by preference (Resend). SMS/WhatsApp shown as "not configured" until set up.
- Automatic notices: absences, results, verification, activities, events, messages.
- Direct messages with safe contact rules, class group chats, photo/PDF attachments, near-live updates, reporting and moderation.
- Announcements with a "check exact recipients" step; Events & Calendar.

**Classroom Activity Centre (E)**
- Teachers capture photos/videos on their phones, submit for review; reviewers approve, request changes or reject; published activities appear for that class's families.

**Finance, payments & store (F)**
- Fees per term (by class, optional extras), one-click invoice generation (safe to repeat), discounts, scholarships and adjustments.
- Record cash / transfer / POS payments with a reference that can't be used twice; part payments; numbered receipts; reversals keep the receipt on record; void unpaid invoices.
- Parents see their own children's invoices and receipts (only where the school shares fees). **School fees are not paid through TOKLAK** (client decision): parents pay at the bank or school office and the school records it. Paystack is used only for subscriptions.
- Expenses, collection rate, outstanding balance and net position per term.
- Subscriptions: school plans (Starter / Professional / Enterprise) and personal AI plans, paid via Paystack or set by the platform admin; 30-day trial, 7-day grace, then core-only (data kept). Locked modules show an "Upgrade" badge and are blocked on the server.
- Campus Store: products with sizes/variants, stock receiving and counted adjustments with reasons, point-of-sale with receipts linked to students, refunds that restock, low-stock alerts. Stock can never go negative.

**AI Workspace (G)**
- Assistant that answers using only what the signed-in person may see (student search, attendance, fee totals, events, low stock), limited further by the school's plan.
- It can draft announcements and calendar events, but nothing happens until the person presses **Confirm**; permissions are checked again then, and each draft runs once.
- Protection against instructions hidden in data; per-person hourly limit; monthly AI credits (school pool first, then personal plan); token usage feeds the owner cost meter.
- Spreadsheet student import (.csv / .xlsx): column matching, preview with errors and possible duplicates, approve, import once, audited. Works without OpenAI.

**Operations (H)**
- Library (catalogue, lending, returns, automatic overdue fines), Transport (vehicles, routes, seat limits, student assignments), Boarding (houses, rooms, bed limits, girls/boys houses), Health (restricted records and sick-bay visits; guardians told only that a child was sent home), HR (leave requests and decisions), Procurement (requests → approval → ordered → received; nobody approves their own), Facilities (maintenance requests), Security (visitor check-in/out), Clubs & teams, Certificates (public verification page showing only what a verifier needs; revocation), Complaints (optional hidden name for handlers, responses notify the person).
- New roles: School Nurse, Housemaster / Matron, Security Officer, Facilities Manager. Existing schools receive them on deploy.

**Omega, the AI that runs the app (0.9)**
- "✦ Ask Omega" on every page. Tell it what to do ("Send a message to Mrs Ada", "Mark Emeka absent in JSS 1A", "Lend Things Fall Apart to Zainab", "Write my lesson note on fractions", "Write 20 maths questions") and you watch it open the right page and fill it in; nothing is saved until you press **Confirm**, permissions are checked again then, and each action runs once.
- Covers messages, announcements, events, students, classes, roles and invitations, guardian verification, attendance, scores and the results workflow, fee records, expenses, the store, every operations module, timetable, lesson notes, CBT and reports.
- Never forgets: answers about the past from the school's permanent records ("How much has Ada paid in five years?") with dates, receipt numbers and who recorded each payment; searches the activity log and its own past chats.
- Sees only what the person asking may see; respects parents who opt their child out of AI use; paused for students during CBT tests; replies in Yorùbá, Igbo or Hausa for people who choose those languages. It never handles passwords, two-step sign-in, subscription payments, removing the Head Admin or deleting the school.

**Reaching parents (0.9)**
- WhatsApp and SMS notices (Termii, WhatsApp Business), chosen per person per type; invitations by phone number for parents without email.
- Installable phone app with an offline page; school pages are never stored on the phone.
- Yorùbá, Igbo and Hausa for navigation and the main parent pages.

**Teaching & assessment (0.9)**
- Timetables with teacher/room clash checks; weekly lesson notes with vetting by the principal.
- CBT: question banks (typed, CSV or written by Omega), timed tests with shuffled questions and options, server-enforced time limits, instant marking, corrections, "hardest questions", and one click to send scaled scores into the results sheet.
- PDF report cards (one student or a whole class); each parent gets a notice that opens their child's PDF.
- Reports & Analytics with Excel-friendly downloads.

**Safety, privacy & staff (0.9)**
- Child pickup: approved pickup people with photos, one-time daily codes from parents, a gate check that shows "DO NOT RELEASE" for restricted guardians, a log of every release and an instant notice to parents.
- Parent consent (photos in the app, publicity, AI use), "My data" downloads and data-protection requests under the NDPA, a privacy notice, optional two-step sign-in requirement for money staff.
- Teachers & Staff records (bank, pension and tax IDs encrypted), payroll records with pension, NHF and the school's PAYE bands, approval by a second person, payslips and a bank schedule.
- Edit screens (audited, old → new values) for operations records.
- **School fees are records only**: parents pay at the bank or school office; Paystack is used only for subscriptions.

## New in 0.9.2
- **Omega opens pages for you.** "Open JSS 1A's report cards", "show me the timetable": it goes straight there.
- **New look:** the TOKLAK T logo with a dark navy, blue and gold circuit theme.
- **Push notifications** on phones and computers (Firebase), chosen per type in Notifications → Preferences.
- **Bus route maps** (Google Maps), **video calls** in one-to-one School Connect chats (Daily), and **Omega reads photos of documents** (📎).
- **Pictures everywhere:** everyone can add a profile picture; the school can upload its logo (shown in the menu and printed on report cards); each student can have a photo (when registering, editing, or from the student's page), printed on their report card; HR can add staff pictures.
- **Talk to Omega:** tap 🎤 and speak in any language; Omega answers out loud in the same language and keeps listening for a natural back-and-forth. Pick from 13 voices, or (adults only) let Omega talk to you in **your own voice**.
- **Sentry** error alerts and **PostHog** usage analytics, both without personal data.
Set the keys up with `DEPLOY_ONCE.md` step 4d.

## Security
Email verification (auto with Resend) · two-step sign-in (required for platform admins) · login throttling · content-security policy · private file storage with byte-level type checks and photo location stripping · Supabase tables locked from the public API · tenant isolation tested throughout.

## Owner console (only anyanwumichael1800@gmail.com)
Live users now / last hour / last day by school, and a monthly cost meter: measured usage × the prices you enter, month-end projection and budget warnings.

## Quality
- 425 automated tests, passing on SQLite and PostgreSQL 16 (Supabase's engine). Paystack, OpenAI, Termii and WhatsApp are tested with simulated responses.
- Every sprint was also walked through in a real browser (desktop and phone sizes).
- Upgrades from earlier versions were tested and are safe to re-run.

## Not built yet (next batch)
Phase J (production hardening, Help centre). Paystack, OpenAI, Termii, WhatsApp, Firebase, Google Maps, Daily, Sentry, PostHog and Google Cloud Vision are **configured but not yet verified live**: do the test payment, a test question to Omega and a test notice after deploying (DEPLOY_ONCE.md steps 4a–4c). The Yorùbá, Igbo and Hausa wording should be checked by native speakers. Known limitations are listed honestly in `docs/KNOWN_ISSUES.md`.
