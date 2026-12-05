# Implementation plan

Phases follow EXECUTION_PROMPT.md §4. Each sprint: acceptance criteria → build → tests → security review → docs → tracker.

## Sprint 1 — Phase A Foundation ✅ (this delivery)
Acceptance criteria met: see FEATURE_TRACKER.md. Remaining Phase A items moved to Sprint 2.

## Sprint 2 — finish Foundation + first deploy
1. Deploy to Render with Supabase (DEPLOYMENT.md); confirm `/healthz`, register a real test school.
2. Email verification for new accounts (Resend), resend-verification screen.
3. Custom role editor (create role, tick permissions; system roles' core permissions locked).
4. HTMX for member actions (no full page reloads).
5. Session list / "log out other devices".

## Sprint 2 — Phase B Student & Family Core ✅
Delivered (see FEATURE_TRACKER). Deployment and email verification moved to Sprint 3 because they need the owner's Render/Supabase/Resend accounts.

## Sprint 3 — Phase C part 1 ✅
Academic structure, enrolment, teacher scoping, daily attendance. Deployment still waiting on the owner's accounts.

## Sprint 4 — Phase C part 2 ✅
Grading, components, score entry, approval workflow, report cards, promotion.

## Sprint 5 — gap filling ✅
## Sprint 6 — Phase D communication (part 1) ✅

## Sprint 7 — next (proposed)
Phase D part 2: secure file storage (Supabase Storage, signed URLs) → attachments and images in messages, class group chats with moderation, near-live updates, Events & Calendar. Then Phase E (Classroom Activity Centre), which reuses the same storage.

## (Earlier Sprint 5 proposal)
Phase D (Communication): notification service (in-app + email via Resend; SMS/WhatsApp stay off until configured), announcements, class groups and parent–teacher messaging with moderation; send absence and results-published notices. Optional Phase C extras first if the school prefers: timetable, affective-domain ratings, bulk report-card PDF.

## (Original Sprint 4 plan)
1. Grading schemes (school-defined bands), assessment components and weights (e.g. CA 40 / Exam 60) per term.
2. Score entry per class-subject by the subject teacher; validation against maximums.
3. Result workflow: draft → submitted → approved (principal) → published; history kept; parents see only published results (respecting `can_view_results`).
4. Report cards (positions optional, comments, attendance summary) as printable pages.
5. End-of-year promotion wizard.

## (Earlier Sprint 3 plan)
1. Deploy (DEPLOYMENT.md) once accounts are ready; smoke-test on Render.
2. Email verification, custom-role editor, guardian merge tool, re-adding removed members.
3. Phase C: academic years & terms (configurable), classes (migrate `current_class`), subjects, teacher assignments → restrict teachers to their classes.

## (Original Sprint 3 plan, now done)
Data model first (DATABASE_DESIGN.md "Next"): `students`, `families`, `guardians`, `guardian_relationships` (with custody flags), `enrollments` stub.
Workflows: register student (single / family), link verified guardian, add second child, child switcher, parent and student portals, Student 360 page.
Tests: guardian can see only linked children; custody restriction blocks a guardian; cross-school student id → 404.

## Sprint 4+ — Phase C Academic Operations
Academic years/terms (configurable, not hardcoded), classes, subjects, teacher assignments, timetable, attendance register, assessments, grading schemes (configurable), results with approval/publication history, report cards.

Then D → J in order. Each phase starts by updating this file with its sprint breakdown.

## Next actions (for whoever picks this up)
- Run the test suite: `python manage.py test tests`.
- Read KNOWN_ISSUES.md before starting Sprint 2.
