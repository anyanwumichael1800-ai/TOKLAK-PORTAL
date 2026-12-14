# Database design

Postgres (Supabase). All tables in `public`, RLS enabled deny-all (see ARCHITECTURE.md).

## Current tables (Phase A)

| Table | Purpose | Key constraints |
|---|---|---|
| `tenants_school` | The tenant: profile, branding, configuration, status, join credentials | `slug` unique; `teacher_join_code` unique; `admin_invite_token` unique |
| `accounts_user` | A person; email login | `email` unique; `is_platform_admin` flag |
| `accounts_permission` | Permission codes seeded from registry | `code` unique |
| `accounts_role` | Per-school role | unique (`school`, `key`) |
| `accounts_role_permissions` | Role ↔ permission | |
| `accounts_membership` | User ↔ school with one role; `is_head`; `status` active/removed/pending (pending = joined with a code that needs approval: no access); `joined_with` → staff join code | unique (`user`, `school`); **at most one `is_head=true` per school** (partial unique) |
| `accounts_staffjoincode` | Sign-up code per staff role (0.9.6): `code` like `DRV-7K2P`, `active`, `requires_approval`, `rotated_at`, `created_by` | one per role (`role` one-to-one); `code` unique across the platform; Teacher row keeps `code` empty (value stays in `tenants_school.teacher_join_code`) |
| `accounts_invitation` | Single-use, email-bound, 7-day invitation | `token` unique |
| `core_auditlog` | Append-only action log | index (`school`, `-created_at`); ORM blocks update/delete |
| `toklak_cache` | Shared cache (login throttling) | created by `createcachetable` |

Removing a member sets `status=removed` (history preserved); nothing is hard-deleted.

## Conventions for new tables
- School-owned data subclasses `TenantScopedModel` (adds `school_id` FK, `created_at`, `updated_at`).
- Money: integer **kobo** (or `DecimalField(max_digits=14, decimal_places=2)`) plus `currency` — never floats.
- Consequential changes inside `transaction.atomic()`; financial records are never edited — use reversal/adjustment rows.
- Add indexes for every `(school_id, …)` filter used by list pages.

## Phase B tables (implemented)

| Table | Purpose | Key constraints |
|---|---|---|
| `students_student` | Student record; interim free-text `current_class`; optional `family`, optional portal `user` | unique (`school`, `admission_number`); one student record per user per school |
| `students_application` | Admission application → `student` on acceptance | status submitted/under_review/accepted/rejected |
| `familylink_family` | Household grouping siblings and guardians | |
| `familylink_guardian` | Parent/guardian; optional `user`; verification status, method, by, at | one guardian record per user per school |
| `familylink_guardianrelationship` | Guardian ↔ student link with access flags and `custody_restricted`; ended links kept | at most one **active** link per guardian–student pair |

`tenants_school` gained `admission_number_prefix`, `next_admission_seq`. `accounts_invitation` gained optional `guardian`, `student`.

## Phase C tables (implemented, sprint 3)

| Table | Purpose | Key constraints |
|---|---|---|
| `academics_academicyear` | School year | unique name per school; one current per school; end > start |
| `academics_term` | Term/semester inside a year | unique name per year; one current per school; end > start |
| `academics_schoolclass` | Class/arm, class teacher | unique name per school |
| `academics_subject` | Subject | unique name per school |
| `academics_classsubject` | Subject in class + teacher | unique (class, subject) |
| `academics_enrollment` | Student in class for a year; ended rows are history | one **active** enrolment per student per year |
| `attendance_attendancerecord` | Daily mark | one mark per student per day |

`students_student.current_class` is now a display label kept in sync by enrolment (source of truth: `academics_enrollment`).

## Results tables (implemented, sprint 4)

| Table | Purpose | Key constraints |
|---|---|---|
| `results_gradingscheme` | School's grading scheme; `show_positions` | unique name; one default per school |
| `results_gradeband` | Grade + starting % + remark | unique grade and unique start per scheme |
| `results_assessmentcomponent` | Scored part of a term (name, max) | unique name per term |
| `results_resultsheet` | Subject × class × term, workflow status | one per class–subject–term |
| `results_resultsheetevent` | submitted / approved / returned / reopened / published, by whom, note | append-only by design |
| `results_score` | One component score for a student | one per sheet–student–component |
| `results_reportcomment` | Class teacher / principal comments | one per student–term |

## 0.8.0 tables (Phases F–H)
| Table | Purpose | Key rules |
|---|---|---|
| `finance_financesettings` | Per-school number sequences, bank details | sequences advanced under row lock |
| `finance_feeitem` / `finance_invoice` / `finance_invoiceline` | Fees per term; one live invoice per student per term; lines (fees, discounts…) | amounts in kobo; invoice number unique per school |
| `finance_payment` | Payments and receipts | amount > 0; reference and receipt unique per school; reversed, never deleted |
| `finance_expense` | Spending | reversed, never deleted |
| `finance_paystacktransaction` / `finance_webhookevent` | Online payments; received webhooks | reference unique; webhook payload hash unique (replay-safe) |
| `billing_plan` / `billing_schoolsubscription` / `billing_individualsubscription` | Plans, a school's plan and period, personal AI plans | one subscription per school / user |
| `store_product` / `store_variant` / `store_sale` / `store_saleline` / `store_stockmovement` | Campus Store | stock ≥ 0 (DB check); SKU and sale number unique per school |
| `ai_aiconversation` / `ai_aimessage` / `ai_aiaction` / `ai_aiusage` / `ai_importjob` | Chats, proposals, usage (tokens), imports | proposals executed once |
| `ops_*` (book, loan, vehicle, route, transportassignment, house, room, bedassignment, healthprofile, clinicvisit, leaverequest, purchaserequest, maintenanceticket, visitor, club, clubmembership, certificate, complaint, trip, tripstop, familytransportpass) | Operations modules | one active route / bed per student (partial unique indexes); certificate code globally unique; one trip per route+date+kind; one stop per trip+student; one active bus pass per family (or per guardian without a family); pass token and short code globally unique |
| `clocking_clockingsettings` / `clocking_gate` / `clocking_staffclock` / `clocking_staffduty` / `clocking_clockcorrection` / `clocking_studentcard` / `clocking_studentgatelog` | Gate clocking (0.9.5) | one settings row per school; gate name unique per school; one clock row per staff member per day and one gate log per student per day; one card per student, card token globally unique; gate codes are never stored (HMAC of school + gate + 30-second window) |

## Earlier sprint 4 draft
`grading_schemes` (bands per school), `assessment_components` (CA1, CA2, exam weights), `scores`, `result_sheets` (draft → submitted → approved → published, with history), `report_cards`, `timetable_slots`.

## Earlier Phase C draft
`academic_years`, `terms`, `classes` (replace `current_class` text via data migration), `subjects`, `teacher_assignments`, `enrollments`, `attendance_records`.

## Superseded Phase B draft
`students` (school, admission_no unique per school, names, dob, gender, status) · `families` · `guardians` (optional link to `accounts_user`) · `guardian_relationships` (student, guardian, relationship, is_primary, can_view_results, can_view_fees, custody_restricted, verified_at) · `enrollments` (student, class, academic_year, status).
