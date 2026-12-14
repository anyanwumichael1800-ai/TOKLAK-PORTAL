# Testing

```bash
python manage.py test tests            # SQLite (default)
DATABASE_URL=postgres://... python manage.py test tests   # Postgres (same engine as Supabase)
```

**Last run (final, Sprint 7): 253 tests, all passing on SQLite and on PostgreSQL 16.** Upgrade from the Sprint 6 database: 9 new grants, then 0; RLS on 7 new tables. Upgrade from the Sprint 4 database: 2 new grants, 0 on re-run; 0 users left unverified; offered-codes backfilled. The Postgres database from earlier sprints was migrated forward again (12 new permission grants, then 0). The Postgres database from earlier sprints was migrated forward each time (`sync_permissions` added 9 grants in Sprint 2 and 12 in Sprint 3, then 0 on re-run). Upgrade path also exercised: a Phase A Postgres database was migrated forward and `sync_permissions` added 9 grants, then 0 on re-run.

| Suite | What it proves |
|---|---|
| ProvisioningTests | New school gets per-school roles + protected Head Admin; one head per school enforced by DB |
| RemovalRuleTests | Head can't be removed; only Head manages Admins; teachers can't manage; removed members lose access |
| JoiningTests | Teacher code / admin link / invitations work, rotate, expire, are email-bound and single-use; failed joins create no account |
| TenantIsolationTests | Session tampering, cross-school ids, school switching, suspension |
| PermissionTests | Pages and navigation follow role permissions; unbuilt modules have no action buttons |
| AuditTests | Actions audited; entries immutable; secrets redacted |
| AuthTests | Throttling, login, open-redirect protection, POST-only logout |
| PasswordResetTests | Full reset flow through the Resend backend; unknown emails reveal nothing; works with email unconfigured |
| PlatformConsoleTests | Only platform admins enter; suspension audited |
| HealthTests | `/healthz`; integration registry never returns secret values |

Manual browser walkthrough (Playwright, desktop + 390px mobile): register school → dashboard → join codes → every settings page → invite parent → teacher joins with code (sees filtered menu, gets 403 on members) → admin joins via link on mobile. No console errors.

### Phase B suites (`tests/test_phase_b.py`)
| Suite | What it proves |
|---|---|
| RegistrationTests | Admission numbers sequential/unique/per-school; sibling reuse by phone formats; teacher view-only; no guardian contacts for teachers; cross-school 404 |
| AdmissionsTests | Accept creates student + link, never verifies; no double-accept; sibling application reuses guardian; reject |
| GuardianAccessTests | Unverified sees nothing; only linked children; switching; session tampering; custody restriction; ended links; aspect flags; cross-school isolation for the same login; staff pages blocked |
| InvitationLinkingTests | Guardian/student invites link records; teacher-parent keeps role; old invites revoked; cross-school refused |
| StaffFamilyLinkWebTests | Verification permission + method rules; cross-school ids 404; forms reject other schools' guardians; all pages render |
| RoleUpgradeTests | New permissions reach existing schools without undoing custom changes |

Browser walkthrough (Sprint 2): register 3 students (one sibling via +234 phone format) → admissions application → verify and invite guardian → parent accepts on a 390px phone, switches children, is refused the staff directory → staff adds custody restriction → child disappears from the parent's portal.

### Phase C suites (`tests/test_phase_c.py`)
| Suite | What it proves |
|---|---|
| SetupTests | One current year/term; no overlaps; terms inside year; semesters OK; class teacher must be a member; teachers can't set up |
| EnrolmentTests | Class changes keep history; DB one-active rule; withdrawal ends enrolment; cross-school refused; label conversion idempotent; web register/admission enrol |
| TeacherScopeTests | Class/subject teachers see only their students; moves update visibility; principal sees all |
| AttendanceTests | Register permissions, roster, dates, statuses, re-save, summaries; parent flag; student view; report |
| PagesRenderTests | All new pages render; other schools' classes 404 |

Browser walkthrough (Sprint 3): set up year, term, subject, class with class teacher → register 3 students into the class → teacher on a 390px phone takes the register (one absent with reason, one late) → head sees it on the day overview and Student 360 → verified parent sees the absence and reason on their phone.

### Results suites (`tests/test_results.py`)
| Suite | What it proves |
|---|---|
| GradingTests | Grade lookup at boundaries; schemes need a 0% grade; one default; components locked once used |
| ScoreEntryTests | Only the subject teacher; max/negative/non-number rejected with full rollback; roster-only; ties; web entry |
| WorkflowTests | Completeness before submit; locking; approver-only; return needs reason; publish only approved; history; reopen hides |
| ReportCardTests | Figures and positions; parent/student published-only; results flag; staff-only pages; class-teacher comments; cross-school 404 |
| PromotionTests | Promote/repeat/graduate; re-run safe; labels follow current year; teachers blocked; no backwards promotion |

Browser walkthrough (Sprint 4): teacher enters Maths scores (browser blocks a 75/60), submits → head sees 3 awaiting approval, returns Basic Science with a reason, approves Maths and English, publishes 2 → adds principal's comment → parent on a phone sees Maths and English only; print view checked.

### Sprint 5 suite (`tests/test_sprint5.py`)
Verification, two-step sign-in (encryption, replay, recovery, throttling, web setup), headers, role editor anti-escalation, restore, merges, register window, left early, ratings, bulk print, owner console (access, live users, cost maths, warnings, privacy of email log).

Browser walkthrough (Sprint 5): owner forced into 2FA setup → recovery codes → cost items + budget → over-budget warning; fresh-code login; teacher marks "left early" on a phone; head adds standard rating items, creates a "Bursar" role; teacher enters ratings; whole-class print preview checked (found and fixed an attended-days display bug).

### Phase D suite (`tests/test_phase_d.py`)
Notification service (dedupe, internal links only, preferences, honest delivery records, per-school inbox), event notices (absence once per day, only allowed guardians; results workflow; verification), messaging rules (parents, students, staff, outsiders, removed members), moderation, announcements (audiences, confirm fingerprint incl. CRLF/LF, permissions, recipient-only access).

Browser walkthrough (Sprint 6): teacher marks absence → parent's bell shows it on a phone → parent messages the class teacher (only teachers + office offered) → teacher replies → head reviews and sends a class announcement (3 recipients shown) → parent dashboard shows it → parent reports a message → head dismisses.

### Sprint 7 suite (`tests/test_sprint7.py`)
File safety (byte sniffing, spoofed files, GPS/EXIF stripping, size limit, unattached files never served), attachments (participants only, hidden with message, limits), class groups (live membership, posting rules, access), polling, events (visibility, rules, notifications, pages), activities (who can post, full workflow, visibility per role, media access, take-down, cross-school).

Browser walkthrough (Sprint 7): teacher on a phone creates an activity with two photos → submits → head approves and publishes → parent sees both photos; head adds an event with notification → calendar and parent dashboard show it; teacher posts in the class group with a photo; a second post appears on the parent's open page within 10 s.

### Phase F suite (`tests/test_phase_f.py`)
Money parsing/formatting, invoice generation by class and idempotency, part payments, overpay, duplicate references, staff can't fake online payments, reversal and void rules, discounts vs paid, accountant/teacher permissions, parent access with and without the fees flag, notifications, cross-school isolation; Paystack (mocked HTTP): settle success idempotent, amount/currency mismatch, failed charge, webhook bad signature and replay, subscription and individual plan payments, callback page, pay button only when configured; entitlements: trial, plan lock (403 + nav badge), grace → expired core-only, platform-admin-only manual changes, AI credit order; Campus Store: overselling, all-or-nothing sales, references, refunds once, adjustments, low stock, permissions, parent receipt access, pages.

### Phase G suite (`tests/test_phase_g.py`)
Assistant (mocked OpenAI): tool call → answer with usage recorded, tools per role and plan, unoffered tools refused, teacher search scope, proposals need confirmation and run once, other users can't confirm, permission re-check at execution, argument filtering, no credits → no call, rate limit, failures not charged, injection rules in system prompt, private chats, pages, cost meter; HTTP client request shape; import: header guessing, preview (ok/duplicate/error, date and class normalisation), execute once, XLSX dates, bad files, permissions, cross-school, full browser-style flow.

### Phase H suite (`tests/test_phase_h.py`)
Every operations section opens for the Head Admin; role limits; new roles added to existing schools; library copy limits and fines; borrower validation and school-scoped admission numbers; leave flow (own-only, no self-approval, reasons); purchase request steps; maintenance notices; health restriction and upsert; clinic notice without details; visitors; transport seats and single route; boarding gender and capacity; clubs; certificate verify/revoke and rate limit; complaints with hidden name; cross-school actions; plan lock.

Browser walkthrough (0.8.0): head adds a fee, bank details, generates 4 invoices, records a transfer payment; adds a shirt with sizes, sells 2 (live total), receipt; billing page; AI page "not configured"; imports a 3-row CSV (1 ok, 1 duplicate, 1 error → 1 imported); library loan; certificate issued and verified in a private window; teacher on a phone raises a hidden-name complaint and requests leave; parent on a phone sees one invoice. No console errors.

### 0.9.6 staff join codes (`tests/test_staff_join.py`, 41 tests)
`CodeTests` (code → school + role, format, typed variants, lazy/off by default, rotated/off codes refused, clash retry, suspended school), `WhoCanJoinTests` (Head Admin/Admin/Parent/Student never, even by tampered POST or a forced DB row; role that gains `users.manage` stops working; custom roles), `StaffDoorTests` (landing door, check → confirm → join, approval, straight-in, signed-in users, wrong/tampered codes, rate limit on both doors), `TeacherCodeTests` (existing code unchanged, switches, legacy rotate button), `ApprovalTests` (no access while waiting, approve, decline, permissions, invitation lets them in, counts), `JoinCodesPageTests` (permissions, switches, audit without codes, `sync_permissions` for existing schools), `OmegaAndHelpTests`.

### 0.9 suites
`test_ai_agent.py` (actions, memory, API, dock), `test_channels.py` (Termii/WhatsApp request shapes, preferences, phone invitations, meter), `test_pwa.py`, `test_reports.py` (analytics, CSV safety, PDFs, notices), `test_planning.py`, `test_cbt.py`, `test_safeguard.py`, `test_staff.py`, `test_languages.py`, plus edit-screen tests in `test_phase_h.py`.

Browser walkthroughs (0.9): Omega with a stand-in AI server — message to a teacher (navigates, picks recipient, types, Confirm → sent), attendance (marks shown on the real register), five-year payment question answered with receipts; student takes a CBT on a phone (timer, autosave, submit, corrections); service worker active and offline page shown with the network off; parent portal in Yorùbá.

Rule: every new module adds tests for its tenant isolation and permission checks before it can be marked TESTED.
