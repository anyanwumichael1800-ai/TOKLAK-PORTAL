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

Every Operations module now has an **Overview** tab (counts and what needs attention) and **Download CSV** on every list.

## Still Partial: exact gaps

| Module | Missing |
|---|---|
| Academics | Curriculum / scheme of work, learning materials library, online learning (live/recorded lessons), academic progress over terms, academic analytics page |
| Classroom Activity Centre | Media library view, activity reports |
| FamilyLink | Family history (timeline of a family's changes) |
| School Connect | Voice notes, read receipts, message search, message requests, chat settings |
| Events & Calendar | Event reminders, registration / RSVP, calendar sharing (iCal link) |
| Finance | Payment plans (instalments), other income, budgets, accounting entries (journal), bank reconciliation, imports |
| Campus Store | Categories, suppliers, purchase orders, customer accounts, stock alerts page, store reports, store settings |
| Attendance | Attendance analytics (trends), configurable methods (choose register / gate / both) |
| Reports & Analytics | Custom reports, scheduled reports |
| Omega (AI) | Saved workspaces, task planner, spreadsheet analysis, audio transcription of uploaded files |
| Notifications | Message templates, notification rules, delivery history page |
| Subscription | Downgrade flow, add-ons |
| Integrations | Integration logs, usage monitoring, connection health checks, webhook status |
| Settings | Data export, academic settings page, backup status |
