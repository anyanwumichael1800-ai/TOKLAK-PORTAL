# Feature tracker

Statuses: NOT STARTED · PLANNED · IN PROGRESS · IMPLEMENTED · TESTED · VERIFIED · BLOCKED.
"TESTED" = automated tests pass. "VERIFIED" = tests pass **and** the flow was exercised end-to-end in a real browser against a running server.

## Phase A — Foundation (Sprint 1)

| Feature | Status | Evidence |
|---|---|---|
| Project architecture | VERIFIED | ARCHITECTURE.md; `manage.py check` clean; boots in production mode |
| Database (Postgres/Supabase-ready, migrations) | VERIFIED | Migrations + 54 tests pass on Postgres 16 and SQLite |
| Supabase Data API lock-down (RLS deny-all) | TESTED | `harden_supabase` run on Postgres 16; `anon` reads 0 rows |
| Authentication (email login, logout via POST) | VERIFIED | AuthTests; browser walkthrough |
| Login throttling (shared cache) | TESTED | `test_login_rate_limited` |
| Password reset (via Resend) | TESTED | PasswordResetTests (end-to-end with mocked delivery). Not yet tried with a live Resend key |
| Role-based authorization (DB permissions, per-school roles) | VERIFIED | PermissionTests; teacher menu filtered in browser |
| Tenant isolation | TESTED | TenantIsolationTests (session tampering, cross-school ids, switching) |
| School registration → Head Admin | VERIFIED | Web flow test + browser |
| Admin join via invite link | VERIFIED | Tests + browser (mobile) |
| Teacher join via teacher code | VERIFIED | Tests + browser |
| Email invitations (parents etc.) | VERIFIED | Tests + browser (created; email "not configured" path shown honestly) |
| Head Admin / Admin removal rules | TESTED | RemovalRuleTests |
| School configuration (profile, branding colour, timezone) | VERIFIED | Page loads and saves; brand colour applied |
| User management (list, search, filter, change role, remove) | VERIFIED | Tests + browser |
| Teacher code / admin link rotation | TESTED | JoiningTests, PermissionTests |
| Multi-school users + school switcher | TESTED | `test_multi_school_user_can_switch` |
| Dashboard framework (role-aware, real data only) | VERIFIED | Browser: head vs teacher dashboards |
| Navigation (30 modules, 8 groups + platform, permission-aware) | VERIFIED | `test_head_navigation_has_29_school_modules`; browser |
| Design system (tokens, components, responsive) | VERIFIED | Screenshots desktop + 390px mobile |
| Audit logging (append-only, redaction, viewer) | TESTED | AuditTests |
| Super Admin Console (directory, suspend/reactivate, audit, integrations) | TESTED | PlatformConsoleTests |
| Integration registry (status, never shows secrets) | TESTED | `test_integrations_never_return_values` |
| Health check `/healthz` | VERIFIED | Production-mode check returns 200 with DB status |
| Render deployment config | IMPLEMENTED | `render.yaml`, `build.sh`; **not yet deployed to a live Render service** |

## Phase B — Student & Family Core (Sprint 2)

| Feature | Status | Evidence |
|---|---|---|
| Student records + auto admission numbers (per-school prefix, locked sequence) | TESTED | RegistrationTests |
| Single-student registration (with optional first guardian) | VERIFIED | Tests + browser |
| Family registration / create family during enrollment / link existing family | VERIFIED | Auto-family on link; "register a child into this family"; sibling by same phone reuses guardian (browser: +234 vs 0 format) |
| Duplicate-guardian prevention (email or normalised phone, per school) | TESTED | `test_second_child_same_phone_reuses_guardian_and_family`, admissions sibling test |
| Admissions (record → review → accept/reject; accept creates student + guardian link) | VERIFIED | AdmissionsTests + browser |
| Student 360 (profile, guardians & access, family & siblings, portal login, history) | VERIFIED | Browser; teacher sees no guardian contacts (test) |
| Student status changes (withdrawn, graduated, transferred) | TESTED | `test_status_change_audited` |
| FamilyLink staff: families, guardians, verification queue, link/unlink, per-link access settings | VERIFIED | Tests + browser |
| Guardian verification (method required, who/when recorded, reversible) | VERIFIED | Tests + browser |
| Custody restrictions (note required, blocks all access immediately) | VERIFIED | Test + browser (child disappeared from parent portal) |
| Per-aspect guardian permissions (results / fees / attendance / pick-up / emergency) | TESTED | `test_aspect_flags` (data pages arrive with Phases C/F) |
| Multiple guardians per child, multiple children per guardian | TESTED | GuardianAccessTests |
| Relationship history (ended links kept, re-link allowed) | TESTED | `test_ended_link_removes_access_and_keeps_history` |
| Parent portal (My children) with child switching | VERIFIED | Tests (incl. session tampering) + browser on 390px phone |
| Guardian portal invitations (links login to guardian record) | VERIFIED | Tests + browser |
| Teacher-who-is-a-parent keeps role and gains "My children" | TESTED | `test_teacher_who_is_also_parent_keeps_teacher_role` |
| Student portal (own record) + student invitations | TESTED | `test_student_portal_invite` |
| Role upgrade on deploy (new permissions added to existing schools, custom changes kept) | TESTED | RoleUpgradeTests; ran on a Phase A Postgres DB (9 grants, then 0) |
| Family notifications | PLANNED | Needs notification service (Phase D) |
| Student documents & photos | PLANNED | Needs secure file storage (Phase E) |

## Phase C — Academic Operations, part 1 (Sprint 3)

| Feature | Status | Evidence |
|---|---|---|
| Academic years (one current per school, no overlaps) | VERIFIED | SetupTests + browser |
| Terms / semesters (school-defined names and dates, inside the year, no overlaps, one current) | VERIFIED | SetupTests + browser |
| Classes (level, order, class teacher, capacity, active) | VERIFIED | Tests + browser |
| Subjects + class–subject–teacher assignments | VERIFIED | Tests + browser |
| Enrolment per year; class changes end old enrolment (history + reason) | TESTED | EnrolmentTests; DB allows one active enrolment per student per year |
| Register a student straight into a class; admissions auto-enrol if the class exists | TESTED | EnrolmentTests |
| Convert old free-text class labels into classes + enrolments | TESTED | `test_convert_labels` (idempotent) |
| Leaving the school (withdrawn etc.) ends enrolments | TESTED | `test_withdrawing_student_ends_enrollment` |
| Teachers limited to students in classes they lead or teach (fixes K11) | VERIFIED | TeacherScopeTests + browser |
| Daily class register (present / late / absent / excused + reason) | VERIFIED | AttendanceTests + phone-size browser run |
| Register rules: own classes only, roster only, no future dates, inside current year, all students marked, re-save updates | TESTED | AttendanceTests |
| Attendance overview by day (taken / partly / not taken) + school rate | VERIFIED | Browser |
| Class attendance report by term (rates) | TESTED | `test_class_report` |
| Student 360: class, class history, term attendance | VERIFIED | Browser |
| Parent portal attendance (respects per-link flag) | VERIFIED | Test + browser |
| Student "My attendance" | TESTED | `test_student_sees_own_attendance` |
| Timetable | PLANNED | Sprint 4/5 |
| Assessments, exams, grading schemes, results, report cards | PLANNED | Sprint 4 |
| Staff attendance, early departures, attendance notifications | PLANNED | Staff attendance with HR (H); notifications with Phase D |
| End-of-year promotion / new-year rollover | PLANNED | Sprint 4 |

## Phase C — part 2 (Sprint 4): assessments, results, report cards, promotion

| Feature | Status | Evidence |
|---|---|---|
| Grading schemes (school-defined grades + starting %; WAEC-style and A–F templates; one in use) | VERIFIED | GradingTests + browser |
| Assessment components per term (e.g. CA/CA/Exam), copy from another term, locked once results are submitted | TESTED | GradingTests |
| Score entry by the subject teacher only; max/negative/non-number checks; whole save rolls back on error | VERIFIED | ScoreEntryTests + browser (browser also blocks over-max) |
| Totals, %, grade, subject position (ties share), class average | TESTED | ScoreEntryTests |
| Workflow: draft → submitted → approved → published; return with reason; reopen published | VERIFIED | WorkflowTests + browser |
| Approval & publication history kept per sheet | TESTED | `test_publish_only_approved_and_history` |
| Approval queue, all-classes status grid, publish per class | VERIFIED | Browser |
| Report cards: subjects, components, grade, remark, class average, optional positions, overall average/grade, attendance, class-teacher & principal comments, print/PDF | VERIFIED | ReportCardTests + browser (desktop, phone, print) |
| Parents see only published subjects and only with the results permission; students see their own | VERIFIED | Tests + browser on phone |
| End-of-year promotion (class mapping, repeaters, graduation; safe to re-run) | TESTED | PromotionTests |
| Class labels switch to the new year when it becomes current | TESTED | `test_switching_year_updates_class_labels` |
| Timetable | PLANNED | Later sprint |
| Results notifications to parents | PLANNED | Phase D |

## Sprint 5 — gap filling

| Feature | Status | Evidence |
|---|---|---|
| Email verification (required automatically once Resend is configured; existing accounts kept working) | TESTED | VerificationTests; upgrade left 0 users unverified |
| Two-step sign-in (authenticator app, encrypted secret, one-time codes, 8 recovery codes, throttled) | VERIFIED | TwoFactorTests + browser (setup, recovery codes, fresh-code login) |
| Platform admins must use two-step sign-in | VERIFIED | Browser: console redirects to setup |
| Content-Security-Policy and other security headers | TESTED | HeadersTests; browser runs show no CSP errors |
| Custom role editor (can't grant what you don't hold; Head Admin role locked; own role locked; only Head edits Admin) | VERIFIED | RoleEditorTests + browser |
| Updates never re-add a permission a school removed | TESTED | RoleUpgradeTests; Postgres upgrade backfilled offered codes |
| Restore removed members | TESTED | RestoreMemberTests |
| Merge duplicate guardians / families (links, login, history kept; audited) | TESTED | MergeTests |
| Register edit window (school setting, admins exempt) | TESTED | AttendanceGapTests |
| "Left early" attendance mark (counts as attended) | VERIFIED | Test + phone browser |
| Character ratings (affective + psychomotor, school-defined items, class teacher enters) | VERIFIED | RatingsPrintTests + browser |
| Print all report cards for a class (published only, or staff check copy) | VERIFIED | Browser print preview |
| Owner console: live users now / hour / day, per school | VERIFIED | Browser (owner only; others get 404/403) |
| Owner cost meter: measured usage × owner-entered prices, month-end projection, budget warnings, failed-email warning | VERIFIED | OwnerConsoleTests + browser |

## Phase D — Communication (Sprint 6)

| Feature | Status | Evidence |
|---|---|---|
| Shared notification service (in-app always; email by preference; dedupe; sent/failed/skipped recorded; emails after commit) | TESTED | NotificationServiceTests |
| Notification inbox (per school), bell with unread count, open/mark read, preferences | VERIFIED | Tests + browser (parent on phone) |
| SMS / WhatsApp / push shown as "Not configured" and never faked | IMPLEMENTED | Preferences page |
| Absence notices to allowed guardians (once per child per day) | VERIFIED | EventNoticeTests + browser |
| Results notices: submitted → approvers; returned/reopened → teacher; published → allowed guardians & students | TESTED | `test_results_workflow_notices` |
| Guardian verified notice | TESTED | `test_verification_notifies_guardian` |
| Direct messages with server-checked contact rules (parents ↔ office & their children's teachers; students ↔ their teachers; staff ↔ anyone; no parent↔parent / student↔student) | VERIFIED | MessagingRuleTests + browser |
| One conversation per pair, unread counts, "Seen" receipts, message notices throttled to 1 per conversation per 15 min | TESTED | `test_conversation_flow_reuse_notify_read` |
| Report a message; moderators (`connect.moderate`) see only the message + 3 before it; hide or dismiss; audited | VERIFIED | ModerationTests + browser |
| Announcements to everyone / staff / parents / students / specific classes, with a review step showing exact recipients and text; re-confirmation if anything changes; frozen recipient list | VERIFIED | AnnouncementTests + browser |
| Dashboard: unread conversations and latest announcements | VERIFIED | Browser |
| Class group chats, attachments, voice notes, realtime updates, calling, events calendar | PLANNED | Sprint 7+ (see KNOWN_ISSUES) |

## Sprint 7 — Phase D part 2 + Phase E

| Feature | Status | Evidence |
|---|---|---|
| Private file storage (local for dev, Supabase Storage for production), served only after an access check, random keys | TESTED | FileSafetyTests; Supabase backend **not yet tried against a live bucket** |
| Upload safety: type detected from bytes (spoofed extensions rejected), size limits, photos re-encoded with location/camera data stripped, oversized photos scaled down | TESTED | FileSafetyTests |
| Photo/PDF attachments in messages (participants only; hidden with the message) | VERIFIED | AttachmentTests + browser |
| Class group chats (teachers + verified parents of current students, worked out live; parents post only if allowed; moderators can read) | VERIFIED | ClassGroupTests + browser |
| Near-live message updates (every 10 s, only while the tab is visible) | VERIFIED | Poll test + browser (update arrived without reload) |
| Events & Calendar (month view, upcoming list, audiences incl. specific classes, optional notification, cancel) | VERIFIED | EventTests + browser |
| Classroom Activity Centre: phone camera capture, drafts, submit, approve / request changes / reject (reason required), publish, take down, history | VERIFIED | ActivityTests + browser |
| Families see only published activities of their children's current classes; media follows the same rule | VERIFIED | ActivityTests + browser |
| Notices: activity to review, review outcome, published to families, events, class group posts | TESTED | ActivityTests, EventTests |

## Phase F — Finance, payments, subscriptions, Campus Store

| Feature | Status | Evidence |
|---|---|---|
| Fee items per term (all or chosen classes, optional extras); invoice generation, safe to repeat | VERIFIED | InvoiceTests + browser |
| Money stored as whole kobo; naira input parsing rejects negatives/junk/over-precision | TESTED | MoneyTests |
| Payments (cash / transfer / POS) with unique references, part payments, no overpaying, numbered receipts | VERIFIED | InvoiceTests + browser |
| Discounts / scholarships / adjustments (can't go below what's paid), reversals, void rules | TESTED | InvoiceTests |
| Parents see (not pay) only their children's invoices when the school shares fees; guardians notified of payments | TESTED | ParentAccessTests + browser (390px) |
| Paystack checkout for subscriptions only (no school fees online; any fee transaction is rejected), verify before applying, amount/currency mismatch blocked, idempotent | TESTED (mocked) | PaystackTests. **Configured, not verified live** |
| Paystack webhook: HMAC-SHA512 signature, replay-safe, payload amount never trusted | TESTED (mocked) | `test_webhook_signature_and_replay` |
| Expenses with reversal; term summary (billed, collected, outstanding, rate, net) | VERIFIED | Browser |
| School plans + individual AI plans (editable by platform admin), trial on sign-up, grace, core-only after expiry | TESTED | EntitlementTests |
| Server-side module locking by plan (middleware) + "Upgrade" badge in navigation | TESTED | `test_starter_plan_locks_finance` |
| Manual subscription change by platform admin (audited) | IMPLEMENTED | School detail page |
| AI credits: school pool first, then personal plan | TESTED | `test_ai_credits_school_first_then_personal` |
| Campus Store: products/variants, receiving, counted adjustments, POS, receipts, refunds, low stock; stock never negative | VERIFIED | StoreTests + browser |

## Phase G — AI Workspace

| Feature | Status | Evidence |
|---|---|---|
| Chat with OpenAI function calling (model configurable) | TESTED (mocked) | AssistantTests, LLMClientTests. **Configured, not verified live** |
| Read tools use the same permission/visibility functions as pages; plan gating | TESTED | `test_teacher_tools_respect_permissions`, `test_plan_gates_tools` |
| Consequential actions are proposals; explicit confirm; permission re-check; executed once | TESTED | `test_action_needs_confirmation_and_runs_once`, `test_permission_rechecked_at_execution` |
| Prompt-injection rules, argument filtering, rate limit, credit check before any call, failures not charged | TESTED | AssistantTests |
| Token usage feeds the owner cost meter | TESTED | `test_owner_meter_counts_tokens` |
| Spreadsheet student import (CSV/XLSX): map → preview (errors, duplicates) → approve → execute once → audit | VERIFIED | ImportTests + browser |

## Phase H — Operations modules

| Feature | Status | Evidence |
|---|---|---|
| Section framework (per-module view/manage permissions, owner scoping, audited actions, tenant-scoped forms) | TESTED | NavigationTests, IsolationTests |
| Library: catalogue, lending (copy limit), returns, automatic overdue fines | VERIFIED | LibraryTests + browser |
| Transport: vehicles, routes, seat limits, one route per student | TESTED | TransportBoardingClubsTests |
| Boarding: houses (girls/boys), rooms, bed limits, check-out | TESTED | `test_boarding_gender_capacity` |
| Health (restricted to health.manage): profiles, sick-bay visits; guardians told only "sent home" | TESTED | RestrictedModuleTests |
| HR leave: request, approve/decline (reason), withdraw; nobody decides their own | VERIFIED | HRTests + browser |
| Procurement: request → approve → ordered → received; no self-approval | TESTED | ProcurementFacilitiesTests |
| Facilities maintenance requests with notification when fixed | TESTED | `test_maintenance_ticket` |
| Security visitor check-in/out | TESTED | `test_visitors` |
| Clubs & memberships | TESTED | `test_clubs` |
| Certificates with public verification (minimal data, rate-limited) and revocation | VERIFIED | CertificateComplaintTests + browser |
| Complaints with hidden-name option and notified responses | VERIFIED | `test_complaint_flow_and_hidden_name` + browser |
| New roles (Nurse, Housemaster, Security Officer, Facilities Manager) added to existing schools on deploy | TESTED | `test_new_roles_added_to_existing_schools`; Postgres upgrade run |

## 0.9 — Omega and the "best school portal" batch

| Feature | Status | Evidence |
|---|---|---|
| School fees records-only; Paystack for subscriptions only | TESTED | `test_no_online_fee_payment_route`, `test_fee_transaction_is_never_applied` |
| Omega on-screen agent (walk-through on real pages, Confirm card, runs once, permission re-check) | VERIFIED | test_ai_agent.py + browser (message, attendance) with a stand-in AI server. **OpenAI not verified live** |
| Omega actions across the app (~20 action tools) and read tools | TESTED | ActionTests, AiPlanningTests, AiCbtTests |
| Omega long-term memory (payments over years with receipts, student history, activity log, past chats) | VERIFIED | MemoryTests + browser ("How much has Chidinma paid…") |
| Omega paused during CBT; AI opt-out respected; replies in user's language | TESTED | `test_assistant_paused_during_a_test`, `test_ai_opt_out_respected`, `test_profile_setting_and_omega_rule` |
| SMS + WhatsApp notices with preferences; phone invitations | TESTED (mocked) | test_channels.py. **Not verified live** |
| Installable app (manifest, service worker, offline page) | VERIFIED | test_pwa.py + Chromium (controller active, offline page) |
| Reports & Analytics + CSV export (formula-safe) | TESTED | test_reports.py |
| PDF report cards; per-child publish notices | VERIFIED | PdfTests + rendered PDF checked |
| Timetable (clash checks) and lesson notes (vetting) | TESTED | test_planning.py |
| CBT (banks, CSV import, timed shuffled tests, server deadline, marking, send to results) | VERIFIED | test_cbt.py + browser as a student on a phone |
| Child pickup (approved people with photos, one-time codes, do-not-release, log, parent notices) | TESTED | PickupTests |
| Consent records, My data export, data-protection requests, privacy notice | TESTED | ConsentTests, DataRightsTests |
| Optional 2FA requirement for money staff | TESTED | Money2FATests |
| Teachers & Staff records (encrypted bank/pension/tax IDs) and payroll records | TESTED | test_staff.py |
| Audited edit screens for operations records | TESTED | `EditTests` |
| Yorùbá / Igbo / Hausa (navigation + parent pages) | VERIFIED | test_languages.py + screenshot. **Native-speaker review pending** |

## 0.9.6 — Staff self sign-up with join codes

| Feature | Status | Evidence |
|---|---|---|
| A join code per staff role (`DRV-7K2P`), unique across the platform; off by default; teacher code unchanged | TESTED | `CodeTests`, `TeacherCodeTests` |
| Head Admin / Admin / Parent / Student and admin-level roles can never have or use a code | TESTED | `WhoCanJoinTests` |
| "Staff" door on the landing popup; check → "You're joining X as Y" → join; rate-limited wrong codes | TESTED | `StaffDoorTests` |
| "New staff need approval": waiting members have no access; approve / decline on Members; notices; audit | TESTED | `ApprovalTests` |
| Join codes page (switches, Make new code, copy, counts), `join.staff_codes`, `sync_permissions` | TESTED | `JoinCodesPageTests` |
| Omega: `join_codes_status`, `join_requests`, `set_join_code`, `decide_join_request`; help tutorial + FAQs | TESTED | `OmegaAndHelpTests` |
| Pages on a phone (Join codes cards, Staff door) | **Rendered with the test client only** | Needs a look on a real phone |

## 0.9.5 — Gate clocking (staff and students)

| Feature | Status | Evidence |
|---|---|---|
| Gate kiosk with a QR / 6-character code that changes every 30 s (current + previous window only), foreign-school and tampered codes rejected | TESTED | `TokenTests` |
| Staff clock in / out with confirm screen, double-scan guard, rate limit, device recorded; phone-camera link | TESTED | `StaffClockTests` |
| Late / left early / absent rules with leave, duty elsewhere, holidays, term breaks, working days, per-type hours, exempt roles | TESTED | `RuleTests` |
| Forgotten clock-in/out corrections, approval (not your own), audit, notices | TESTED | `CorrectionTests` |
| Student ID cards (print A4, replace = revoke), kiosk card scan in/out, typed admission number with confirm | TESTED | `StudentGateTests` |
| Parents' "arrived / left school" notices (custody restrictions, attendance access, preferences) | TESTED | `StudentGateTests` |
| Gate vs class register mismatch flags (read-only on attendance) + class teacher notice | TESTED | `RegisterFlagTests` |
| Today board, history + CSV, monthly summary + CSV, payroll information, roles and `sync_permissions` | TESTED | `PermissionPageTests` |
| Clocking reports, insights, Omega tools and pages | TESTED | `ReportOmegaTests` |
| Camera scanning (`BarcodeDetector`), wake lock, full screen on a real Android tablet | **Not verified on a device** | Needs a check on the gate tablet |

## 0.9.2 — Omega opens pages, new look, all integrations

| Feature | Status | Evidence |
|---|---|---|
| Omega opens any page on request (no confirmation; only pages the user may see) | VERIFIED | OpenPageTests + browser |
| New TOKLAK logo and navy/blue/gold circuit theme | VERIFIED | Screenshots (desktop, phone) |
| Push notifications (Firebase) | TESTED (mocked) | PushTests. **Not verified live** |
| Bus route maps (Google Maps) | TESTED (mocked) | MapsTests |
| Video calls in School Connect (Daily) | TESTED (mocked) | CallTests |
| Omega reads photos of documents (Vision / OpenAI fallback) | TESTED (mocked) | VisionTests |
| Profile pictures, school logo, student photos (also on report cards); HR staff pictures | VERIFIED | test_photos.py + browser |
| Omega voice: 🎤 talk in any language, Omega answers out loud in the same language, hands-free back-and-forth | TESTED (mocked) | TalkTests |
| Omega voice picker (13 voices with samples) and owner-only "My own voice" with spoken consent check | TESTED (mocked) | TalkTests, OwnVoiceTests |
| Sentry error monitoring, PostHog analytics (anonymous) | TESTED (mocked) | SentryTests, AnalyticsTests |

## Later phases

| Module | Phase | Status |
|---|---|---|
| Teachers & Staff | C | PLANNED |
| Timetable | C | PLANNED |
| Voice notes, video calls | D | PLANNED |
| Budgets, reconciliation, payment plans, supplier records, purchase orders as documents | F/H | PLANNED |
| AI document/image/audio analysis, report generation, saved workspaces | G | PLANNED |
| Staff records, payroll, transport fees/attendance, alumni directory, incident reports | H | PLANNED |
| Reports & Analytics, search, insights | I | PLANNED |
| Production readiness (pen test, load test, backups, monitoring, pilot) | J | PLANNED |
