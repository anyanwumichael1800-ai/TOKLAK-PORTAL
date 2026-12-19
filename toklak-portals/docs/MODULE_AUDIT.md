# Module audit (19 Dec 2026)

Each module's promised features (from `apps/navigation/registry.py`) were checked against the real pages and
models. A module is marked **BUILT** only when every feature on its list works; otherwise it stays **PARTIAL**.

## Built in 0.12 (were Partial)

| Module | How the previously missing features are covered |
|---|---|
| Library | Reservations (student told when ready), digital resources, members & library cards, Overview dashboard, CSV reports |
| Transport | Vehicle maintenance log with next-due alerts, transport fees billed onto each rider's term invoice (once per term), Overview, CSV |
| Boarding | Exeat check-out/check-in (parents told), boarding visitors, welfare concerns, boarding fees billed onto invoices, Overview, CSV |
| Facilities | Buildings, classrooms & rooms, assets & equipment (tags, condition, value, custodian), preventive maintenance schedules, inspections (Unsafe alerts the Head), Overview, CSV |
| Health | Medication given log, nurse notes, welfare cases, support plans (all restricted to health.manage), Overview, CSV |
| Security | Incident reports, emergency procedures with drill dates; approved contacts = Gate: child pickup; access logs = Gate Clocking + visitor log; Overview, CSV |
| Procurement | Supplier directory, budgets with committed vs left (purchase requests can name a budget); purchase orders and deliveries are the request's Ordered and Received steps; Overview, CSV |
| Clubs | Schedule & training sessions, competitions & results, achievements (student or team, school → international), Overview, CSV |
| Complaints | Assign to me, escalate to the Head (notified), Overview, CSV |
| Students | Documents (private upload), behaviour notes (shareable with parents), discipline cases (parents asked to contact the school), welfare (links to health welfare cases), alumni records |
| Teachers & Staff | Departments with heads, staff documents, contracts, performance reviews, training (staff see their own) |
| HR | Recruitment (vacancies → applicants by stage), contracts (ending-soon alerts), benefits, performance reviews, training, staff documents |
| Certificates | Printable branded certificate template with verification code, graduation records and alumni directory, alumni events, email to alumni who agreed |

| Finance (0.13) | Payment verification (parents report bank/transfer payments; bursar confirms, which creates the receipt), payment plans (instalments with late flags), other income, budgets per category per term, ledger with journal entries and running balance (CSV), bank reconciliation (statement CSV matched by reference or amount/date), imports (payments, expenses) |
| Campus Store (0.13) | Suppliers, purchase orders that add stock on receipt, parent orders (pay at the store when collecting), customer accounts, low-stock alerts to managers, store reports (by item, method, day, stock value; CSV), store settings |
| Academics (0.13) | Curriculum (scheme of work per class subject per term, weeks marked taught, coverage), learning materials (private files or links), online lessons (meeting links, class and parents told, recordings), academic progress across terms (chart), academic analytics (class × subject averages, pass rate, coverage) |

Every Operations module now has an **Overview** tab (counts and what needs attention) and **Download CSV** on every list.

## Built in 0.14 (the last 11)

| Module | How the previously missing features are covered |
|---|---|
| Classroom Activity Centre | Take-a-photo / record-a-video camera buttons, media library (photos and videos you may see, by class), activity reports (by class, by teacher, review time, CSV) |
| FamilyLink | Family history: every change to a family (guardians, links, verification, access, merges) from the audit log |
| School Connect | Voice notes (recorded in the browser, real audio checked), read receipts with a privacy switch (and “Seen by N” in groups), message search (only your own conversations), message requests (optional for staff), chat settings |
| Events & Calendar | Reminders N days before (scheduled jobs), registration/RSVP with places and deadline (CSV), private iCal link for Google/Apple/Outlook calendars |
| Attendance | Analytics (daily trend, by class, by weekday, chronic absence, common reasons); configurable method (register only, or gate scans fill the register) and “absence reason required” |
| Reports & Analytics | Custom reports (choose datasets, period; view, print, CSV); scheduled reports (weekly/monthly email and in-app, each person gets only what their role may see) |
| Omega (AI) | Reads PDFs, spreadsheets (CSV/Excel with column statistics) and audio recordings (transcribed) as well as photos; saved workspaces with notes; task planner (turn an answer into a checklist) |
| Notifications | Delivery history (sent/failed/skipped per channel), school-wide channel rules per kind of notice, message templates used when writing announcements |
| Subscription | Downgrade at the end of the paid period (no early cut-off), add-ons (extra Omega credits or one extra module) paid via Paystack |
| Integrations | Live connection checks (“Verified” only after a successful check), integration log, webhook status (Paystack, WhatsApp), usage monitoring (last 30 days) |
| Settings | Academic settings page, whole-school data export (ZIP of CSVs; Head Admin with two-step sign-in; audited), data import links, backup status |

**All 30 modules are now Built.**
