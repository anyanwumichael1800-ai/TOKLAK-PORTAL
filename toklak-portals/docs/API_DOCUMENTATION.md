# Routes (Phase A)

Server-rendered HTML endpoints. All POSTs need a CSRF token. "Perm" is the permission checked server-side.

| Method | Path | Perm | Purpose |
|---|---|---|---|
| GET | `/` | public | Landing + four-option sign-up popup |
| GET | `/healthz` | public | `{"status","database"}`; 503 if DB down |
| GET/POST | `/accounts/login/` | public | Email + password; throttled |
| POST | `/accounts/logout/` | signed in | |
| GET/POST | `/accounts/password-reset/…` | public | Django reset flow via Resend |
| GET/POST | `/accounts/register-school/` | public | New school; caller becomes Head Admin |
| GET/POST | `/accounts/join/admin/<token>/` | public | Join as Admin via Head Admin's link |
| GET/POST | `/accounts/join/teacher/` | public, wrong codes rate-limited | Join with the teacher code (any staff join code also works) |
| GET/POST | `/accounts/join/staff/` (`?code=` prefills; `/join/staff/` redirects here) | public, wrong codes rate-limited (10 per IP per 15 min, shared with the Teacher door) | `step=check` + `code`: shows "You're joining <school> as <role>"; `step=join` + `code` (+ account fields): joins, re-checking the code |
| GET | `/accounts/waiting/` | signed in | "Waiting for approval" page for people whose join needs approval |
| GET | `/accounts/join/parent/` | public | Explains parent invitation |
| GET/POST | `/accounts/invite/<token>/` | public | Accept single-use invitation |
| GET | `/accounts/no-school/` | signed in | No membership / school suspended |
| POST | `/accounts/switch-school/` | member of target | Change active school |
| GET | `/app/` | member | Dashboard |
| GET | `/app/m/<module>/` | `<module>.view` | Module page (or "not yet built") |
| GET | `/accounts/settings/` | member | Settings hub |
| GET/POST | `/accounts/settings/profile/` | member | Own profile |
| GET/POST | `/accounts/settings/school/` | `school.settings` | School profile & branding |
| GET | `/accounts/settings/members/` | `users.manage` | Members list (search, filter) |
| POST | `/accounts/settings/members/<id>/remove/` | `users.manage` + rules | Remove member |
| POST | `/accounts/settings/members/<id>/role/` | `users.manage` + rules | Change role |
| GET/POST | `/accounts/settings/invitations/` | `users.manage` | Create/list invitations |
| POST | `/accounts/settings/invitations/<id>/revoke/` | `users.manage` | Revoke |
| GET/POST | `/accounts/settings/join-codes/` | `join.teacher_code` (Teacher card) / `join.staff_codes` (other staff cards) / `join.admin_link` (admin link) | Join codes. POST `role` + `change` = `on` / `off` / `new_code` / `approval_on` / `approval_off`; legacy `rotate=teacher` / `rotate=admin` |
| POST | `/accounts/settings/members/<id>/decide/` | `users.manage`, not your own | `decision` = `approve` / `decline` for someone waiting for approval |
| GET | `/accounts/settings/roles/` | `roles.view` | Roles & permissions |
| GET | `/accounts/settings/audit-log/` | `audit.view` | School audit log |
| GET | `/accounts/integrations/` | `integrations.view` | Provider status |
| GET | `/platform/` · `/platform/schools/` · `/platform/schools/<id>/` · `/platform/audit/` | platform admin | Super Admin Console |
| POST | `/platform/schools/<id>/status/` | platform admin | Suspend / reactivate |

### Phase B

| Method | Path | Perm | Purpose |
|---|---|---|---|
| GET | `/app/students/` | `students.view` | Directory (search, status filter) |
| GET/POST | `/app/students/new/` | `students.manage` | Register student (+ optional guardian; `?family=<id>`) |
| GET | `/app/students/<id>/` | `students.view` | Student 360 (guardian/family details need `students.manage` or `familylink.manage`) |
| GET/POST | `/app/students/<id>/edit/` | `students.manage` | Edit |
| POST | `/app/students/<id>/status/` | `students.manage` | Change status |
| POST | `/app/students/<id>/link-guardian/` | `familylink.manage` | Link existing/new guardian |
| POST | `/app/students/<id>/invite/` | `students.manage` | Student portal invitation |
| GET | `/app/students/me/` | linked student | Student's own record |
| GET | `/app/students/admissions/` · `new/` · `<id>/` | `students.manage` | Admissions list / record / review-accept-reject |
| GET | `/app/familylink/` | staff or guardian | Routes to staff directory or parent portal |
| GET | `/app/familylink/my-children/` | guardian | Parent portal |
| POST | `/app/familylink/my-children/switch/` | guardian | Switch child (validated) |
| GET/POST | `/app/familylink/families/` · `new/` · `<id>/` | `familylink.manage` | Families; add guardian to family |
| GET/POST | `/app/familylink/guardians/` · `<id>/` | `familylink.manage` | Guardians; edit details |
| POST | `/app/familylink/guardians/<id>/verify/` | `guardians.verify` | Verify / remove verification |
| POST | `/app/familylink/guardians/<id>/add-child/` | `familylink.manage` | Link another child |
| POST | `/app/familylink/guardians/<id>/invite/` | `familylink.manage` | Parent portal invitation |
| GET/POST | `/app/familylink/links/<id>/` | `familylink.manage` | Access settings / custody |
| POST | `/app/familylink/links/<id>/end/` | `familylink.manage` | End link |

### Phase C (sprint 3)

| Method | Path | Perm | Purpose |
|---|---|---|---|
| GET | `/app/academics/` | `academics.view` | Classes (teachers: their own) + setup checklist |
| GET/POST | `/app/academics/setup/` | `academics.manage` | Years, terms, set current, convert labels |
| GET/POST | `/app/academics/subjects/` | `academics.manage` | Subjects |
| GET/POST | `/app/academics/classes/new/` | `academics.manage` | Create class |
| GET | `/app/academics/classes/<id>/` | `academics.view` + visible | Roster, subjects, (manage) edit/enrol |
| POST | `/app/academics/classes/<id>/edit/` · `subjects/` · `subjects/<cs>/remove/` · `enroll/` | `academics.manage` | Class changes |
| POST | `/app/students/<id>/class/` | `academics.manage` | Change / set class |
| GET | `/app/attendance/` | take/manage (parents → portal, students → mine) | Day overview |
| GET/POST | `/app/attendance/classes/<id>/?date=` | can take this class | Register |
| GET | `/app/attendance/classes/<id>/report/?term=` | can take this class | Term report |
| GET | `/app/attendance/mine/` | linked student | Own attendance |

### Results (sprint 4)

| Method | Path | Perm | Purpose |
|---|---|---|---|
| GET | `/app/results/?term=` | results staff (parents → child, students → mine) | My subjects, approval queue, class grid |
| GET/POST | `/app/results/setup/?term=` | `results.manage` | Grading schemes, grades, components |
| GET/POST | `/app/results/classes/<c>/subjects/<s>/?term=` | view: teacher/class teacher/approvers; edit: subject teacher or `results.manage`; approve/return: `results.approve` | Score sheet |
| GET/POST | `/app/results/classes/<c>/reports/?term=` | class teacher, `results.view_all`, `results.approve` (publish) | Class report list + publish |
| GET/POST | `/app/results/students/<id>/report-card/?term=` | same; comments by class teacher / approver | Staff report card |
| GET | `/app/results/child/` · `/app/results/mine/` | verified guardian with results flag / linked student | Published report cards |
| GET/POST | `/app/results/promotion/` | `academics.manage` | End-of-year promotion |

### Communication (Sprint 6)

| Method | Path | Perm | Purpose |
|---|---|---|---|
| GET | `/app/notifications/` · `<id>/` | member | Inbox; open (marks read, internal redirect) |
| POST | `/app/notifications/read-all/` | member | Mark all read |
| GET/POST | `/app/notifications/preferences/` | member | Email preferences |
| GET | `/app/connect/` | member | Conversations |
| GET/POST | `/app/connect/new/` | member (contact rules) | Start conversation |
| GET/POST | `/app/connect/c/<id>/` | participant | Read / reply |
| POST | `/app/connect/messages/<id>/report/` | participant | Report |
| GET/POST | `/app/connect/reports/` | `connect.moderate` | Hide / dismiss |
| GET | `/app/connect/announcements/` · `<id>/` | recipients (and posters) | Announcements |
| GET/POST | `/app/connect/announcements/new/` | `announcements.post` | Compose → review → send |

### Finance, billing, store (0.8.0)

| Method | Path | Perm | Purpose |
|---|---|---|---|
| GET | `/app/finance/` | `finance.manage` (others → family page) | Term summary, recent payments |
| GET/POST | `/app/finance/fees/` | `finance.manage` | Fee items, generate invoices, bank details |
| GET | `/app/finance/invoices/` | `finance.manage` | Search/filter invoices |
| GET/POST | `/app/finance/invoices/<id>/` | manager, or guardian with fees flag, or the student | View; managers record payment / add line / reverse / void |
| GET | `/app/finance/receipts/<id>/` | same as invoice | Receipt |
| GET | `/app/finance/family/` | `finance.view` | Parent/student fees and store receipts |
| GET/POST | `/app/finance/expenses/` | `finance.manage` | Expenses |
| GET | `/app/finance/paystack/callback/?reference=` | member | Return from Paystack; verifies server-side |
| POST | `/webhooks/paystack` | Paystack signature | `charge.success` → verify → apply once |
| GET | `/app/billing/` · POST `/app/billing/checkout/<plan>/` | `subscription.view` / `subscription.manage` | School plan |
| GET | `/app/billing/me/` · POST `/app/billing/me/checkout/<plan>/` | signed in | Personal AI plan |
| GET/POST | `/app/billing/admin/plans/` · POST `/app/billing/admin/schools/<id>/subscription/` | platform admin (2FA) | Plans and manual subscription |
| GET/POST | `/app/store/` · `products/<id>/` · `pos/` · `sales/` · `sales/<id>/` · POST `sales/<id>/refund/` | `store.manage` (receipts also to linked families) | Campus Store |

### AI Workspace (0.8.0)

| Method | Path | Perm | Purpose |
|---|---|---|---|
| GET | `/app/ai/` · `/app/ai/c/<id>/` | `ai_workspace.view` (own chats only) | Chats |
| POST | `/app/ai/send/` · `/app/ai/c/<id>/send/` | `ai_workspace.view` | Ask |
| POST | `/app/ai/actions/<id>/` (`decision=confirm|reject`) | the person it was proposed to | Confirm / cancel a proposal |
| GET/POST | `/app/ai/import/` · `/app/ai/import/<id>/` | `students.manage` | Upload → map → preview → execute / cancel |

Assistant tools: `search_students`, `student_attendance`, `fees_overview`, `upcoming_events`, `low_stock` (read); `propose_announcement`, `propose_event` (proposals).

### Operations (0.8.0)

| Method | Path | Perm | Purpose |
|---|---|---|---|
| GET/POST | `/app/ops/<module>/` · `/app/ops/<module>/<section>/` | `<module>.view` (sections marked manage-only need `<module>.manage`) | List + add |
| POST | `/app/ops/<module>/<section>/<id>/<action>/` | `<module>.manage`, or the owner for owner actions | Row actions (return, approve, check out, resolve, revoke…) |
| GET | `/verify/<code>/` | public, rate-limited | Certificate verification |

Modules and sections: library (books, loans), transport (routes, vehicles, riders), boarding (rooms, houses, beds), health (visits, profiles), hr (leave), procurement (requests), facilities (tickets), security (visitors), clubs (clubs, members), certificates (certificates), complaints (complaints).

### Bus trips (0.9.4)

| Method | Path | Perm | Purpose |
|---|---|---|---|
| GET/POST | `/app/ops/transport/trips/` | `transport.trips` | Today's trips; POST starts (or reopens a running) trip |
| GET | `/app/ops/transport/trips/<id>/` | `transport.view` or `transport.trips` | Trip page (buttons only with `transport.trips`) |
| POST | `/app/ops/transport/trips/<id>/mark/<stop>/` | `transport.trips` | Mark a child boarded / dropped / absent / waiting (undo) |
| POST | `/app/ops/transport/trips/<id>/scan/` | `transport.trips`, rate-limited | `code` = QR payload or short code: preview; with `confirm=1` + `student`[]: mark the ticked children |
| GET/POST | `/app/ops/transport/trips/<id>/close/` | `transport.trips` | Warning page listing children still on board; POST ends the trip |
| GET | `/app/ops/transport/trips/history/` | `transport.view` | Trip history (filters: `route`, `from`, `to`, `flagged`) |
| GET/POST | `/app/familylink/bus-pass/` | verified guardian | The family's bus pass (QR + short code) and today's status; POST gets a new code |

### Gate clocking (0.9.5)

| Method | Path | Perm | Purpose |
|---|---|---|---|
| GET | `/app/clocking/` | `clocking.view` | Today board (staff in/late/not in/leave; students arrived/left/still in; register mismatches) |
| GET | `/app/clocking/me/` (`?g=<gate QR payload>` opens the confirm screen) | staff (role not parent/student, or active staff record) | My clocking, scan / type the gate code |
| POST | `/app/clocking/me/scan/` | staff, rate-limited | `code`: preview (stores a 2-minute pending clock in the session); `confirm=1` + `action` (in / out / out_only): save |
| GET/POST | `/app/clocking/me/correction/` | staff | Ask for a forgotten clock-in/out correction |
| GET/POST | `/app/clocking/corrections/` | `clocking.manage` | Approve / decline corrections (`pk`, `decision`, `note`) |
| GET | `/app/clocking/gate/` and `/app/clocking/gate/<gate>/` (`?mode=students`) | `clocking.gate` | Gate kiosk (full screen) |
| GET | `/app/clocking/gate/<gate>/code/` | `clocking.gate` | JSON `{svg, code, seconds_left, period, server_ms}`; never cached |
| POST | `/app/clocking/gate/<gate>/card/` | `clocking.gate`, rate-limited | JSON: student ID card scanned (`code` = `TOKLAK-CARD:<token>`) → arrive / leave / repeat |
| POST | `/app/clocking/gate/<gate>/admission/` | `clocking.gate`, rate-limited | Typed admission number → photo confirm; `confirm=1` records |
| GET | `/app/clocking/history/` (`kind`, `from`, `to`, `person`, `class`, `export=csv`) | `clocking.view` | Clock and gate history |
| GET | `/app/clocking/summary/` (`month=YYYY-MM`, `export=csv`) | `clocking.view` | Staff monthly summary |
| GET | `/app/clocking/staff/<user>/` | `clocking.view`, `payroll.manage` or self | One staff member's month |
| GET | `/app/clocking/student/<id>/` | `clocking.view` or the child's guardian (attendance allowed) | One student's gate month |
| GET/POST | `/app/clocking/settings/` | `clocking.manage` | Rules, gates, duty elsewhere |
| GET | `/app/clocking/cards/` (`class`, `q`, `print=1`) | `clocking.manage` | Student ID cards (A4 sheet) |
| POST | `/app/clocking/cards/<student>/replace/` | `clocking.manage` | New card token; the old card stops working |

A JSON API (for mobile apps and AI tools) will be added under `/api/` when a module needs it, documented here.

### 0.9 endpoints

| Method | Path | Perm | Purpose |
|---|---|---|---|
| POST | `/app/ai/api/ask/` `{text, conversation}` | `ai_workspace.view` | Ask Omega → `{reply, actions:[{id, summary, steps}]}` |
| POST | `/app/ai/api/actions/<id>/` `{decision}` | the person it was proposed to | Confirm / cancel → `{ok, message, url}` |
| GET | `/app/ai/api/history/<conversation>/` | owner | Messages + pending proposals |
| GET | `/app/reports/` · `/app/reports/export/<key>.csv` | `reports.view` + per-report permission | Analytics |
| GET | `/app/results/students/<id>/report-card.pdf` · `/app/results/classes/<id>/reports.pdf` | staff, or parent/student for published results | PDF report cards |
| GET/POST | `/app/academics/plan/timetable/` · `lesson-notes/…` | `academics.view` (edit: `academics.manage`; vet: `lessonnotes.review`) | Timetable, lesson notes |
| GET/POST | `/app/academics/cbt/…` (banks, tests) · `my-tests/…` (students) · `attempts/<id>/answer/` (JSON) | subject teachers / students of the class | CBT |
| GET/POST | `/app/familylink/safety/` · `…/approvals/` · `/app/gate/` | guardians / `familylink.manage` / gate staff | Pickup security, consent |
| GET/POST | `/app/my-data/` · `/app/data-requests/` · `/privacy/` | signed in / `users.manage` / public | Data protection |
| GET/POST | `/app/staff/…` (directory, edit, payroll, payslips, `me/`) | `teachers_staff.view`, `hr.manage`, `payroll.manage`, own payslips | Staff & payroll |
| GET/POST | `/app/ops/<module>/<section>/<id>/edit/` | `<module>.manage` | Audited edit |
| GET | `/manifest.webmanifest` · `/sw.js` · `/offline/` | public | Installable app |
