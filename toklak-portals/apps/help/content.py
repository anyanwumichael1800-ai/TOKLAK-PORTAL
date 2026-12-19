"""TOKLAK help content: the single source for the Help centre AND for Omega.

Pure Python on purpose: no database access, no Django request objects, so the
AI assistant can import it anywhere to answer "how do I...?" questions.

Interface
---------
ARTICLES            list of dicts: slug, title, category, module, roles, summary, body
CATEGORIES          {"getting-started": "Getting started", "guide": ..., "tutorial": ..., "faq": ...}
get(slug)           -> article dict or None
search(query, limit=5) -> list of article dicts ranked by keyword match (title > summary > body)
for_module(slug)    -> list of article dicts for that registry module (guides first)
for_role(role_key)  -> the "getting started" article for a role key (falls back to the general staff one)

Body format: plain text. Paragraphs are separated by a blank line; numbered
steps are lines starting "1. ", "2. "...; bullets are lines starting "- ".
Every step here was checked against the real pages, buttons and menus.
"""
import re
from textwrap import dedent

CATEGORIES = {
    "getting-started": "Getting started",
    "guide": "Guides",
    "tutorial": "Tutorials",
    "faq": "FAQs",
}

STAFF_ROLES = ("principal", "librarian", "store_manager", "hr_manager", "transport_manager", "nurse",
               "housemaster", "security_officer", "facilities_manager", "driver", "gate")
ADMINS = ("head_admin", "admin")

OMEGA_TIP = ("Tip: tap ✦ Ask Omega (bottom corner of every page) and tell it what you want in your own words. "
             "Omega opens the right page and fills it in for you, but nothing is saved until you press Confirm.")

ARTICLES = []


def _add(slug, title, category, module, roles, summary, body):
    assert category in CATEGORIES, category
    ARTICLES.append({
        "slug": slug, "title": title, "category": category, "module": module, "roles": tuple(roles),
        "summary": summary, "body": dedent(body).strip(),
    })


# =====================================================================
# Getting started (one per main role, plus a general one)
# =====================================================================

_add("getting-started-head-admin", "Getting started as Head Admin", "getting-started", "", ("head_admin",),
     "Set up your school on TOKLAK in the right order, from your profile to fees.",
     """
     As Head Admin you own the school's account. You registered the school (Get started, then Head Admin, then Register your school), nobody can remove you, and only you can add or change Admins.

     Do these once, in this order:

     1. Protect your account: open Settings, then Two-step sign-in, and press Turn on. Save the recovery codes it shows you.
     2. Open Settings, then School profile & branding. Check the name, motto, email, phone, address, colour and timezone, upload your logo, and press Save changes.
     3. Open Academics, then the Years & terms tab. Create the academic year (for example 2026/2027), add your terms, and press Make current on the current term.
     4. Still in Academics, press New class for each class and choose a class teacher. Add subjects in the Subjects tab, then open each class and use Assign a subject to give each subject a teacher.
     5. Bring your staff in: open Settings, then Join codes. Give teachers the teacher code. For other staff (drivers, nurses, accountants, security, gate officers and so on) turn on the code for their role and give it to them; you approve each new person on the Members page. Share the Admin invite link privately with your Admins only. You can also invite anyone by email or phone from Settings, then Invitations.
     6. Register students: Students, then Register student, or import a whole spreadsheet with Omega (Omega, then Import students from a spreadsheet).
     7. Invite parents from FamilyLink: open a guardian and press Invite to portal, then Mark as verified once you have checked who they are.
     8. Set fees: Finance, then Fees. Add each fee and press Generate invoices.
     9. Check your plan in Subscription & Billing.

     - Your sidebar shows every module. Other people only see the modules their role allows.
     - Every important action is recorded in Settings, then Audit log.

     Omega can do most of this with you. Tap ✦ Ask Omega and say, for example, "Create the 2026/2027 academic year with three terms". You always press Confirm before anything is saved.
     """)

_add("getting-started-admin", "Getting started as Admin", "getting-started", "", ("admin",),
     "How Admins join, what they can do, and the first things to check.",
     """
     Admins help the Head Admin run the school. You join with the private Admin invite link the Head Admin sends you: open it, sign in or create your account, and press Join as Admin.

     Admins can open every module. The only differences from the Head Admin:

     - Only the Head Admin can see or change the Admin invite link.
     - Only the Head Admin can remove Admins or change their role. Nobody can remove or change the Head Admin.
     - You cannot manage your own membership.

     Good first steps:

     1. Open Settings, then Two-step sign-in, and turn it on. Administrators should always use it.
     2. Open Academics and check the setup checklist at the top (year, terms, classes, subjects).
     3. Open Settings, then Members, to see who has joined and their roles. People who joined with a staff join code that needs approval are listed under Waiting for approval: press Approve or Decline.
     4. Open Students to check the student list, and FamilyLink, then Awaiting verification, to verify parents.

     """ + OMEGA_TIP)

_add("getting-started-teacher", "Getting started as a Teacher", "getting-started", "", ("teacher",),
     "Join your school, then take registers, enter scores and share class activities.",
     """
     You join with your school's teacher code. On the TOKLAK home page press Get started, choose Teacher, enter the code and press Join school. Ask your school office for the code.

     You only see the classes you lead (class teacher) or teach a subject in. If Academics shows no classes, ask an administrator to make you a class teacher or subject teacher.

     Your everyday tasks:

     1. Take the register: Attendance, then Take register next to your class. Mark each student and press Save register.
     2. Enter scores: Academics, then the Results tab. Under My subjects press Enter scores, then Save draft or Save & submit for approval.
     3. Lesson notes: Academics, then the Lesson notes tab, then New lesson note.
     4. Share class moments: Classroom Activity Centre, then New activity. Submit it for review; families see it once it is published.
     5. Messages: School Connect, then New message, or use your class group.
     6. Request leave: Human Resources, then Request leave.
     7. Clock in and out (if your school uses Gate Clocking): open Clock in / out on your phone at the gate and scan the QR code on the gate screen. See the tutorial "Clock in and out at the gate".

     Omega can do these with you: tap ✦ Ask Omega and say "Mark Emeka absent in JSS 1A" or "Write my lesson note on fractions". You can also tap the microphone and talk. Nothing is saved until you press Confirm.
     """)

_add("getting-started-parent", "Getting started as a Parent or Guardian", "getting-started", "", ("parent",),
     "Accept your invitation, see your children's attendance, results and fees, and reach the school.",
     """
     Parents join only by invitation from the school, to protect children's information. The school sends you a link by email, WhatsApp or SMS. Open it, create your account (or sign in) and press Accept invitation.

     Before you can see a child's details, the school checks who you are and marks you as verified. If you see "There are no children you can view right now", please contact the school office.

     What you can do:

     - My children (FamilyLink): switch between your children and see attendance, published report cards (View report card) and fees (See invoices and receipts). The school decides which of these each guardian can see.
     - School Connect: read announcements and message your child's teachers.
     - Events & Calendar: see school dates.
     - Safety & pickup: list who may collect your children, and create a one-time pickup code for someone else.
     - Notifications: choose how you are told about absences, results and announcements (in the app, email, SMS, WhatsApp or push).
     - Language: open My profile and choose English, Yorùbá, Igbo or Hausa.

     School fees are not paid inside TOKLAK. Pay at the bank or the school office as you normally do; the school records your payment and you then see the receipt under fees.
     """)

_add("getting-started-student", "Getting started as a Student", "getting-started", "", ("student",),
     "Sign in, find your record, results, tests and library books.",
     """
     Your school invites you from your student record (the Student portal login section). Open the invitation, create your account and press Accept invitation.

     What you can see:

     - My record (top of the menu): your details, your report card and your attendance.
     - My CBT tests: computer-based tests your teachers publish. Press Start, answer, and press Submit answers before time runs out.
     - Academics: your classes and timetable.
     - Classroom Activity Centre: published activities from your class.
     - Library, Clubs, Events & Calendar and School Connect.

     Omega can help you study if your school allows it. It is paused while you are taking a CBT test.
     """)

_add("getting-started-accountant", "Getting started as an Accountant", "getting-started", "", ("accountant",),
     "Fees, invoices, payments, expenses and payroll records.",
     """
     As Accountant you look after the school's money records. You can open Finance, Reports & Analytics, Procurement, Human Resources and Teachers & Staff.

     1. Set this term's fees: Finance, then Fees. Use Add a fee for each item, then press Generate invoices.
     2. Record payments: Finance, then Invoices. Open the invoice, fill Record payment (amount, method, reference) and press Record payment. A numbered receipt is created.
     3. Record expenses: Finance, then Expenses, then Record expense.
     4. Payroll: Teachers & Staff, then Payroll. Press Prepare payroll for the month, check it, then Approve.
     5. See the totals: Finance shows collection rate and outstanding balance; Reports & Analytics has fee reports you can download as CSV.

     School fees are never paid online in TOKLAK. Parents pay at the bank or office; you record the payment with its reference. A reference cannot be used twice.

     """ + OMEGA_TIP)

_add("getting-started-staff", "Getting started for other staff", "getting-started", "", STAFF_ROLES,
     "For principals, librarians, nurses, store, HR, transport, bus drivers, boarding, security and facilities staff.",
     """
     Your school gave you a role (for example Librarian, School Nurse or Security Officer). Your sidebar shows only the modules that role can open; most of your work happens in one or two of them.

     Joining: ask your school office for the join code for your role (it looks like DRV-7K2P). On the TOKLAK home page press Get started, choose Staff, enter the code and press Continue. Check the school and role it shows, create your account (or sign in) and press Join (or Ask to join). If your school checks new staff first, you'll see Waiting for approval until a Head Admin or Admin approves you; then press Check again. You can also join from an invitation the school sends you.

     1. Open your module from the sidebar (for example Library, Health & Welfare or Security & Visitors).
     2. Use the tabs at the top to move between sections, and the form on the right to add a record. Press Save.
     3. Use the buttons beside each row (for example Mark returned, Check out or Mark fixed) to move work along.
     4. Request leave in Human Resources, and see your payslips in My staff record & payslips.

     Bus drivers and escorts: open Bus trips in the sidebar (or Today's bus trips on your home page) on your phone. See the tutorial "Run a bus trip with parents' QR passes".

     Gate Officers: open Gate kiosk in the sidebar on the gate tablet and leave it on. See the tutorial "Set up the gate kiosk". Every staff member clocks in and out with Clock in / out (see "Clock in and out at the gate").

     If you need a module you cannot see, ask your Head Admin; roles can be changed in Settings, then Roles & permissions.

     """ + OMEGA_TIP)

# =====================================================================
# Guides: one per registry module
# =====================================================================

_add("guide-dashboard", "Dashboard", "guide", "dashboard", (),
     "Your home page: the figures, shortcuts and news that matter to your role.",
     """
     The Dashboard is the first page you see after signing in. Open it any time from Dashboard at the top of the sidebar.

     What it shows depends on your role:

     - Key figures such as active students, open applications, results awaiting approval and guardians awaiting verification. Tap a figure to open that list.
     - Coming up: the next school events.
     - Messages and the latest announcements.
     - My children for parents, and your own record for students.
     - Quick actions: buttons for the things you do most.
     - A reminder about your subscription when a trial or plan is ending.

     If you own the school and have not turned on two-step sign-in, a yellow notice reminds you.
     """)

_add("guide-academics", "Academics", "guide", "academics", (),
     "Years, terms, classes, subjects, timetable, lesson notes, CBT, results and promotion.",
     """
     Academics is where the school year is organised. The tabs across the top are: Classes, Timetable, Lesson notes, CBT, Results, and for administrators Subjects, Grading & components, Years & terms and Promotion.

     Setting up (administrators):

     1. Years & terms: create the academic year, add terms with their dates, and press Make current on the current year and term.
     2. Classes: press New class, give the name, level and class teacher, then Create class.
     3. Subjects: add each subject in the Subjects tab.
     4. Open a class to Assign a subject with its teacher, and to Enrol students.

     The Classes tab shows a checklist until all four steps are done.

     Teaching:

     - Timetable: add periods, then fill each day's cells.
     - Lesson notes: teachers write notes and submit them for vetting; reviewers Approve or Return for changes.
     - CBT: question banks and computer-based tests (see the CBT tutorial).
     - Results: score entry, approval, publishing and report cards.
     - Promotion: at the end of the year, move students into next year's classes, marking any who repeat.

     Teachers see only the classes they lead or teach.

     """ + OMEGA_TIP)

_add("guide-students", "Students", "guide", "students", (),
     "Student directory, registration, admissions and the Student 360 page.",
     """
     Students holds every student record. Tabs: Directory, Register student and Admissions.

     - Directory: search by name or admission number and open a student.
     - Register student: add a student directly. The admission number is generated automatically unless you type one.
     - Admissions: record applications (New application), mark them under review, then Accept & create student or Reject application.

     The student page (Student 360) shows profile, class and class history, attendance this term, results and fees, parents and guardians, family and siblings, and history. From there you can:

     - Edit the record or change the photo.
     - Change class (with a reason) or Set status (for example when a student leaves).
     - Link a guardian.
     - Invite the student to their own portal login.

     Teachers see only the students in their classes.

     """ + OMEGA_TIP)

_add("guide-teachers-staff", "Teachers & Staff", "guide", "teachers_staff", (),
     "Staff directory, staff records and payroll records.",
     """
     Teachers & Staff lists everyone in the school who is not a parent or student, with their role, job title, department and employment type.

     1. Press Add details (or Edit) beside a person to fill in their staff record and picture, then Save.
     2. Payroll (top right, for people allowed to manage payroll): set pension, NHF and PAYE rates, press Prepare payroll for a month, check each line, then Approve. You can download a Bank schedule (CSV).
     3. Staff see their own record and payslips under My staff record & payslips in the Account section of the menu.

     Leave requests are handled in Human Resources. Bringing in new staff is done in Settings: Join codes (a code for each staff role) or Invitations.
     """)

_add("guide-classroom-activity", "Classroom Activity Centre", "guide", "classroom_activity", (),
     "Teachers share photos and videos of class life; reviewers approve; families see them.",
     """
     The Classroom Activity Centre lets teachers share what happened in class with that class's families, safely.

     1. Teacher: press New activity, choose the class, add a title, date, description and photos or videos (you can use your phone camera), then Save draft.
     2. Open the draft and press Submit for review.
     3. Reviewer: open it and choose Approve, Request changes or Reject.
     4. Reviewer: press Publish to families. Families of that class can now see it. Use Unpublish to take it down.

     Every step is kept in the activity's History. Children whose parents did not give photo consent are listed for reviewers.
     """)

_add("guide-library", "Library", "guide", "library", (),
     "Catalogue books, lend them, record returns and fines.",
     """
     Open Library from the sidebar (Learning). It has two tabs: Catalogue and Loans & returns.

     1. Catalogue: fill Add book (title, author, ISBN, category, shelf, copies) and press Save.
     2. Loans & returns: fill Lend a book, choosing a student or a staff borrower. The due date defaults to 14 days if left empty. Press Save.
     3. When the book comes back press Mark returned. If it was late, the fine is worked out automatically; press Fine paid when it is paid.

     Staff with library management permission do the lending. Omega can lend books too: "Lend Things Fall Apart to Zainab".
     """)

_add("guide-familylink", "FamilyLink", "guide", "familylink", (),
     "Families, guardians, verification, access settings and the parent portal.",
     """
     FamilyLink connects children to the adults allowed to see them. Staff see three tabs: Families, Guardians and Awaiting verification. Parents see My children instead.

     For staff:

     1. Families: press New family, or open a family to add a guardian or register a child into it.
     2. Guardians: open a guardian to link another child, edit details, or press Invite to portal (by email, or by WhatsApp/SMS for parents without email).
     3. Awaiting verification: check the guardian's identity and press Mark as verified. Children's details stay hidden until then.
     4. Access settings (beside each child on a guardian): choose whether that guardian can see results, fees and attendance, can pick the child up, is the primary or emergency contact, and set a custody restriction (which blocks all portal access to that child). Press Save access settings. Use End link to remove the link.
     5. Duplicate records: use Merge into this on the guardian page, or Merge a duplicate family on the family page.

     For parents: My children shows each child's attendance, report card and fees, with a switch between children.

     """ + OMEGA_TIP)

_add("guide-school-connect", "School Connect", "guide", "school_connect", (),
     "Messages, class groups, video calls and announcements.",
     """
     School Connect is the school's safe messaging. Tabs: Messages, Announcements, New announcement (for people allowed to post) and Reports (for moderators).

     - New message: search for the person in To, write and press Send. Safe-contact rules decide who can message whom.
     - Class groups: each class has a group chat. The class teacher can choose whether parents can post.
     - Attach photos or PDFs to messages.
     - Video call: press Video call in a conversation (when video calls are set up on the platform).
     - Report: anyone can report a message. Moderators see it under Reports and can Hide message or Dismiss report.

     Announcements: press New announcement, write the title and message, choose who should receive it (everyone, all staff, all parents and guardians, students or specific classes), then press Review recipients. Check the list and press Send.

     """ + OMEGA_TIP)

_add("guide-events", "Events & Calendar", "guide", "events", (),
     "The school calendar: events, exams, holidays and meetings.",
     """
     Events & Calendar shows a month view with the next events under Coming up. Use the arrows to move between months and Today to come back.

     1. Press Add event (if you may manage events). Fill the details and choose who it is for (including specific classes). Tick Notify the audience now to tell those people straight away. Press Save event.
     2. Open an event to Edit it or press Cancel event. Cancelled events stay on the calendar marked Cancelled.

     Omega can add events for you: "Add PTA meeting on Friday at 2pm". You confirm before it is saved.
     """)

_add("guide-clubs", "Clubs, Sports & Activities", "guide", "clubs", (),
     "Clubs, societies and teams, and who belongs to them.",
     """
     Open Clubs, Sports & Activities from the sidebar (Community). Tabs: Clubs & teams, and Memberships.

     1. Clubs & teams: fill Add club (name, type: club, sport/team or society, patron, when it meets, description) and press Save.
     2. Memberships: fill Add member (club, student, position) and press Save. Use Remove to take a student off.

     Everyone with access can see the clubs; staff with clubs management permission make changes.
     """)

_add("guide-finance", "Finance", "guide", "finance", (),
     "Fees, invoices, payment records, receipts and expenses.",
     """
     Finance keeps the school's fee and spending records. Tabs: Overview, Fees, Invoices and Expenses. Use the term picker at the top right to change term.

     - Overview: collection rate, outstanding balance, net position and recent payments.
     - Fees: add each fee for the term (all classes or chosen ones; optional fees such as bus or lunch), then press Generate invoices. It is safe to press again: students who already have an invoice are skipped. Put your bank details under Bank details on invoices.
     - Invoices: filter and open an invoice to Record payment, Add a line (an extra fee, a discount, a scholarship or an adjustment), Print, or Void it (with a reason) if nothing is paid.
     - Receipts: every payment gets a numbered receipt. Reverse a wrong payment; the receipt stays on record.
     - Expenses: Record expense with category, description, amount and date.

     School fees are not paid online in TOKLAK. Parents pay at the bank or office (cash, bank transfer or POS card) and the school records the payment with its reference. Paystack is used only for TOKLAK subscriptions.

     Parents see their own children's invoices and receipts when the school shares fees with them.

     """ + OMEGA_TIP)

_add("guide-campus-store", "Campus Store", "guide", "campus_store", (),
     "Products, stock, point of sale, receipts and refunds.",
     """
     Campus Store runs the school shop (uniforms, books and so on).

     1. Add product: name, category, price and description, then Add product.
     2. Open a product to add variants (for example sizes), Receive stock (Add) and record a Stock count (Set) with a reason. Stock can never go below zero. Use Change price or Hide from sale when needed.
     3. New sale: enter quantities, choose Paid by (cash, bank transfer or POS card), add a reference and optionally the student's admission number, then Record sale. A receipt is created.
     4. Sales: open any sale to Print it or Refund it. Refunds put the items back in stock.

     Low-stock items are listed at the top of the store page. Omega can record sales and stock changes for you, with your confirmation.
     """)

_add("guide-attendance", "Attendance", "guide", "attendance", (),
     "Daily class registers, reasons for absence and attendance reports.",
     """
     Attendance lists the classes you may take a register for, for the chosen date (change the date and press Go).

     1. Press Take register (or View / edit if already taken).
     2. Choose present, late, left early, absent or excused for each student, with an optional reason. Mark unmarked as present fills in the rest.
     3. Press Save register.

     - Parents of absent students are notified automatically.
     - Registers can be changed for a few days (set in School profile); after that only an administrator can change them.
     - Report shows each student's present, late, absent and excused counts and attendance rate.
     - Parents see attendance in My children; students in My attendance.

     Omega can take registers: "Mark Emeka absent in JSS 1A".
     """)

_add("guide-hr", "Human Resources", "guide", "hr", (),
     "Leave requests and decisions.",
     """
     Open Human Resources from the sidebar (Operations). The Leave tab holds leave requests.

     1. Any staff member: fill Request leave (type of leave, start date, end date, reason) and press Save. You see only your own requests and can Withdraw one that is still pending.
     2. HR manager: see every request and press Approve or Decline, with an optional note. The staff member is told the decision.

     Staff records and payroll are in Teachers & Staff.
     """)

_add("guide-procurement", "Procurement", "guide", "procurement", (),
     "Purchase requests, approvals, orders and deliveries.",
     """
     Open Procurement from the sidebar (Operations). The Purchase requests tab holds every request.

     1. Press New request: title, items, supplier and estimated cost, then Save. You see your own requests.
     2. An approver (procurement management permission) presses Approve or Decline. Nobody can approve their own request.
     3. When ordered, press Mark ordered; when the goods arrive, press Mark received.
     """)

_add("guide-clocking", "Gate Clocking", "guide", "clocking", (),
     "Staff clock in and out by scanning a QR code that changes every 30 seconds; the gate scans students' ID cards and parents get arrival messages.",
     """
     Gate Clocking records when staff arrive and leave, and when students come in and go home, at the school gate. Open Gate Clocking from the sidebar (Operations). The tabs are Today, History, Monthly summary, Corrections, Student ID cards, Settings and My clocking.

     How it works at the gate:

     - A school tablet or phone at the gate opens Gate kiosk. It shows a big QR code, a 6-character code under it, the school's name and a large clock. The code changes every 30 seconds and only the current and previous codes work, so a screenshot or a WhatsApp photo of it stops working within about a minute.
     - Staff clock in by opening Clock in / out on their own phone and scanning the code (or typing the 6 characters). The first scan of the day clocks them in; the next clocks them out. A confirm screen says which, and warns if it will count as late or left early.
     - Students don't need phones. The gate officer presses Scan student cards on the kiosk and holds each student's ID card up to the camera. The first scan of the day records Arrived; a later scan records Left. No card? Type the admission number and confirm the student's photo.
     - Parents and guardians allowed to receive notices get a message straight away, for example "Chinedu arrived at school at 7:42am" and "Chinedu left school at 3:31pm".

     Rules (Settings tab, for people who manage clocking):

     - Staff resumption time, closing time and grace minutes. Late = clocked in after resumption time plus grace. Left early = clocked out before closing time. You can set different hours for part-time, contract, NYSC or volunteer staff (taken from each person's staff record).
     - Working days (Monday to Friday by default). Holidays on the school calendar (Events, category Holiday / break) and days between terms are never working days.
     - Absent = a working day with no clock-in, no approved leave (Human Resources, Leave) and no "duty elsewhere" mark. Today only counts as absent after closing time. Absences are counted from the "Count absences from" date and from the day the person joined.
     - Roles that don't clock in: people with these roles are never counted late or absent.
     - Students are late after (for reports) and Register check time (see below).
     - Gates: add a gate for each entrance with its own tablet; switch one off when it isn't used.
     - Duty elsewhere: mark a staff member who is away on school business so they aren't counted absent.

     The Today board (Today tab) shows staff clocked in, late, not in yet, on leave or duty elsewhere and who left early, and students arrived, late, left and still in school. It refreshes itself every minute.

     Register check: if a student came through the gate but is marked absent in today's class register, or isn't marked present by the register check time, they appear in red under "Check these students" on the Today board and the class teacher gets a message. The class register itself is never changed by Gate Clocking.

     History lists every clock-in and gate scan by date, staff member or class, and downloads as CSV. Monthly summary shows each staff member's working days, days present, lates, left early, absences, leave, average arrival time and hours worked, also as CSV. On the payroll screens, each payslip shows that month's days absent and late arrivals for information only: nothing is deducted automatically.

     Reports & Analytics has Staff punctuality, Lates by staff, Staff arrival by weekday, Student gate arrivals and Late students by class.

     Who can do what: Head Admins and Admins can do everything. Principals and HR Managers see the Today board, history and reports and manage clocking. The Gate Officer role (and Security Officers) can open the gate kiosk but cannot see payroll or change settings. Every staff member can clock in and out and see their own record. Every clock-in, correction, card replacement and settings change is in the activity log.
     """)

_add("guide-transport", "Transport", "guide", "transport", (),
     "Routes, vehicles and drivers, which students ride which bus, daily bus trips and parents' QR bus passes.",
     """
     Open Transport from the sidebar (Operations). At the top is Today's buses; below it are the tabs Routes, Vehicles & drivers and Student assignments.

     Set up (transport managers and admins):

     1. Vehicles & drivers: Add vehicle with plate number, number of seats, driver's name and phone.
     2. Routes: Add route with its vehicle, stops (one per line, in order) and morning departure time. Each route has a Map: Google Maps when the platform has a Google key, otherwise a free OpenStreetMap map with the stops as numbered pins and a Directions link for each stop.
     3. Student assignments: Assign student to a route with a pickup point. A bus cannot be given more students than it has seats. Press End when a student stops using the bus. The pickup point is what parents see in their bus messages (for example "dropped off at Ogui Road").
     4. Give each driver or escort a TOKLAK login with the role Bus Driver / Escort (Settings, then Invitations). That role can open Transport and run bus trips, nothing else.

     Every day (drivers and escorts, on their phone):

     - Bus trips (sidebar) or Run a bus trip (on the Transport page): choose the route and Morning or Afternoon, then press Start trip.
     - The trip page lists every child on the route with big Boarded, Dropped off and Absent buttons, and Undo for mistakes.
     - Scan parent's pass opens the phone camera and reads the parent's QR code (Chrome on Android). On a morning trip it marks that family's children on this route as boarded; on an afternoon trip, as dropped off. On iPhones, or if the camera can't scan, type the 8-character code under the parent's QR code instead.
     - A confirmation screen shows which children will be marked. Untick any child who isn't travelling, then press Confirm. Children of the family who are not on this route are listed and left alone.
     - Press End trip at the end. If any child is still marked on the bus, a red warning lists them first; ending anyway is recorded and the transport managers are alerted.

     What parents get: each guardian allowed to receive notices gets a message as it happens, for example "Chinedu boarded Bus 2 (Route A) at 7:05am", "Chinedu was dropped off at Ogui Road at 3:42pm" or "Chinedu was marked absent from the morning bus". They arrive in TOKLAK and by WhatsApp and push notification by default; parents can also turn on SMS or email under Notifications, then Settings (School bus).

     Watching the day (school): Today's buses on the Transport page shows every trip running, how many children are waiting, on the bus, dropped off and absent, and lists children still on a bus in red. Trip history lists every trip, filtered by route and dates, with problem trips in red. Reports & Analytics has Bus trips, Bus trips by route and Bus absences.

     Wrong codes are limited: after 10 wrong codes in 10 minutes the driver must wait or mark children by hand. Every change is in the audit log.
     """)

_add("guide-boarding", "Boarding & Accommodation", "guide", "boarding", (),
     "Houses, rooms and bed assignments for boarders.",
     """
     Open Boarding & Accommodation from the sidebar (Operations). Tabs: Houses & rooms, Houses and Bed assignments.

     1. Houses: Add house with a name, who it is for (girls, boys or mixed) and its housemaster.
     2. Houses & rooms: Add room in a house with the number of beds.
     3. Bed assignments: Assign bed to a student. Rooms cannot be filled past their bed count, and a girls' or boys' house only takes the right students. Press Check out when a student leaves the room.
     """)

_add("guide-facilities", "Facilities & Maintenance", "guide", "facilities", (),
     "Report things that need fixing and track the repair.",
     """
     Open Facilities & Maintenance from the sidebar (Operations). The Maintenance requests tab holds every request.

     1. Anyone with access: press Report an issue, give a title, location, priority and description, and press Save. You see the requests you reported.
     2. Facilities staff see all requests: press Start work, then Mark fixed when done.
     """)

_add("guide-health", "Health & Welfare", "guide", "health", (),
     "Restricted student health records and sick-bay visits.",
     """
     Health & Welfare is restricted: only staff with health management permission (such as the School Nurse) can see these records.

     1. Sick bay visits: Record visit with the student, complaint, action taken and whether they were sent home, then Save.
     2. Health profiles: Save profile with blood group, genotype, allergies, conditions, medication and emergency contact. Saving again for the same student updates the profile.

     If a student is sent home, their verified guardians get a short notice with no medical details.
     """)

_add("guide-security", "Security & Visitors", "guide", "security", (),
     "Visitor check-in and check-out, and the child pickup gate.",
     """
     Open Security & Visitors from the sidebar (Operations).

     1. Visitors: press Check visitor in with name, phone, purpose, who they are visiting and badge number, then Save.
     2. When they leave, press Check out.

     Child pickup: open Gate: child pickup (Operations). Search for the child to see who is allowed to collect them and press Released to them, or check a parent's one-time pickup code and release the child. Pickup approvals & consent lists people parents have asked to add.
     """)

_add("guide-reports", "Reports & Analytics", "guide", "reports", (),
     "Live reports from your school's records, downloadable as CSV.",
     """
     Reports & Analytics shows live figures from your school's records. Choose a report on the left; it appears on the right with bars where useful.

     Reports include students by class, attendance rates, students to follow up, results by class and subject, fee collection, students owing fees, payments by month, Campus Store sales and operations at a glance.

     1. Pick a report from the list.
     2. Press Download CSV (Excel) to open it in a spreadsheet.

     You only see reports for areas your role may see. Omega can read reports to you: "Which classes have the lowest attendance this term?"
     """)

_add("guide-ai-workspace", "Omega (AI)", "guide", "ai_workspace", (),
     "Omega, the AI that operates TOKLAK for you, by text or voice, always with your confirmation.",
     """
     Omega is TOKLAK's AI. It can answer questions and do tasks across the app: messages, announcements, events, students, classes, invitations, attendance, scores and results, fee records, expenses, the store, operations modules, timetable, lesson notes, CBT and reports.

     1. Tap ✦ Ask Omega at the bottom of any page (or open Omega (AI) in the sidebar for full chats).
     2. Type what you want, or tap the microphone and speak.
     3. Watch Omega open the page and fill it in.
     4. Press Confirm to save, or Cancel. Nothing changes until you confirm, and your permissions are checked again.

     - Omega only sees what you are allowed to see, and remembers the school's history (for example "How much has Ada paid in five years?").
     - Import students from a spreadsheet: upload a .csv or .xlsx, match columns, preview, then approve.
     - Voice: the speaker button turns spoken replies on or off; the voice button lets you choose Omega's voice.
     - Omega never handles passwords, two-step sign-in, subscription payments, removing the Head Admin or deleting the school.
     - It is paused for students during CBT tests and respects parents who opted their child out of AI use.
     """)

_add("guide-certificates", "Certificates & Alumni", "guide", "certificates", (),
     "Issue certificates anyone can verify, and revoke them if needed.",
     """
     Open Certificates & Alumni from the sidebar (Administration).

     1. Issue certificate: choose the student, type (completion, award or prize, testimonial and others), title and date, then Save.
     2. Each certificate gets a code. Anyone can check it at the Verify link; that page shows only the school, the student's name, the title, the date and whether it is valid.
     3. To cancel one, type a reason and press Revoke. The verify page then shows it as revoked.
     """)

_add("guide-complaints", "Complaints & Support", "guide", "complaints", (),
     "Raise a complaint or request with the school, and track the response.",
     """
     Everyone can use Complaints & Support (Administration).

     1. Fill Raise a complaint or request: subject, category, details, and tick Hide my name from the people handling it if you prefer. Press Save.
     2. You see the ones you raised, with their status and the school's response.
     3. Handlers see all of them, press Start review, and then Resolve with a response; you are notified. You can Close your own.

     If you hide your name, handlers do not see it (it is still kept in the audit trail).

     This is for the school. For help with TOKLAK itself, use Help & Documentation, then Contact support.
     """)

_add("guide-notifications", "Notifications", "guide", "notifications", (),
     "Your inbox of notices, and how you want to be told.",
     """
     The bell at the top of every page shows how many unread notifications you have. Open it to see your inbox, filter by type, open a notice, or press Mark all as read.

     Preferences: press Preferences and choose, for each type (attendance, results, announcements, messages, classroom activities, events, account and security), whether to receive it in the app, by email, SMS, WhatsApp or push. Press Save preferences.

     Push notifications: on the Preferences page press Turn on push for this device.

     SMS and WhatsApp only work once they are set up on the platform; until then they are shown as not configured.
     """)

_add("guide-subscription", "Subscription & Billing", "guide", "subscription", (),
     "Your school's plan, trial, renewal and personal AI plans.",
     """
     Subscription & Billing shows your current plan, its status (free trial, active, grace period or expired), your school's AI credits this month and payment history.

     1. Compare plans (Starter, Professional, Enterprise) and press Pay monthly or Pay yearly. Payment is by Paystack; TOKLAK never sees your card.
     2. My personal AI plan lets one person buy extra Omega credits for themselves.

     - New schools get a 30-day free trial. After a plan ends there is a 7-day grace period; then only core modules stay open. Your data is always kept.
     - Modules not in your plan show an Upgrade badge.
     - If online payment is not set up, contact TOKLAK support to pay by transfer; your plan is then updated by the platform.

     Paystack is only for subscriptions. School fees are never paid through TOKLAK.
     """)

_add("guide-integrations", "Integrations", "guide", "integrations", (),
     "Which outside services (email, SMS, WhatsApp, AI, payments) are switched on.",
     """
     Integrations lists the outside services TOKLAK can use, what each is for, and whether it is configured: database, file storage, OpenAI (Omega), Paystack (subscriptions), Resend (email), Termii (SMS), WhatsApp, Firebase (push), Google Maps, Daily (video calls) and others.

     - Configured means the platform has the credentials; it does not prove the service is working right now.
     - Credentials are set by the TOKLAK platform team on the server. Secret values are never shown.
     - For a plain-language summary, see Help & Documentation, then System status.
     """)

_add("guide-settings", "Settings", "guide", "settings", (),
     "Your profile, two-step sign-in, school profile, members, invitations, roles and audit log.",
     """
     Settings brings together:

     - Personal profile: your name, phone, picture and language (English, Yorùbá, Igbo or Hausa).
     - Two-step sign-in: a code from an authenticator app at sign-in. Recommended for administrators.
     - School profile & branding: name, motto, contacts, colour, timezone, logo, admission number prefix and how many days teachers may edit a register.
     - User management (Members): see members, Change a role, Remove or Restore someone.
     - Invitations: invite parents and staff by email or phone, and Revoke unused invitations.
     - Join codes: the teacher code, a code for each other staff role (driver, nurse, accountant, security and any custom role) with an on/off switch, Make new code and a "New staff need approval" switch, and (Head Admin only) the Admin invite link.
     - Members also shows anyone Waiting for approval after joining with a code: Approve or Decline them.
     - Roles & permissions: see what each role can open, Create a custom role and Save permissions.
     - Audit log: every important action, with who did it and when.

     You only see the parts your role allows. The Head Admin cannot be removed; only the Head Admin manages Admins; nobody can change their own role.
     """)

_add("guide-help", "Help & Documentation", "guide", "help", (),
     "Guides, tutorials, FAQs, release notes, system status and support tickets.",
     """
     Help & Documentation is in the Account section of the sidebar.

     - Search: type a question or a word (for example "invoice" or "register").
     - Getting started: a guide for your role is shown first.
     - Guides: one for every module.
     - Tutorials: step by step for common tasks.
     - FAQs: quick answers.
     - Release notes: what has changed in TOKLAK.
     - System status: whether the database, Omega, email, SMS, WhatsApp and push are working.
     - Contact support: open a ticket with the TOKLAK team and follow the replies.

     You can also ask Omega: "How do I generate invoices?"
     """)

# =====================================================================
# Tutorials
# =====================================================================

_add("tutorial-academic-year", "Set up the academic year and terms, and make a term current", "tutorial", "academics",
     ADMINS + ("principal",),
     "Create the year, add terms with dates, and mark the current term.",
     """
     Most of TOKLAK (registers, results, fees) works on the current term, so do this first.

     1. Open Academics from the sidebar and choose the Years & terms tab.
     2. Under New academic year, type the name (for example 2026/2027), the start date and end date. Leave Make this the current year ticked. Press Create year.
     3. In the year's card, press Add a term. Type the name (for example First Term), its order (1), start and end dates. Tick Make this the current term for the term you are in. Press Add term.
     4. Repeat Add a term for the other terms.
     5. Later in the year, press Make current next to the next term when it starts.

     Terms, semesters and their dates are entirely up to your school.

     Omega can do it: "Create the 2026/2027 academic year with First, Second and Third Term". Check the dates and press Confirm.
     """)

_add("tutorial-register-student", "Register a student", "tutorial", "students", ADMINS + ("principal",),
     "Add a new student, put them in a class and link a parent.",
     """
     1. Open Students from the sidebar and press Register student.
     2. Leave Admission number empty to get the next number automatically, or type one.
     3. Fill first name, last name and gender, and choose the class. The student is enrolled in that class for the current year.
     4. Optionally add date of birth, admission date, address, state of origin, previous school and a photo.
     5. Under Parent / guardian, type the name, relationship, and a phone number or email. If that guardian already exists, the child joins their family.
     6. Press Register student.

     For many students at once, use Omega, then Import students from a spreadsheet.

     Omega can do it: "Register Chidi Okafor, boy, JSS 1A". Press Confirm when it is filled in.
     """)

_add("tutorial-invite-teacher", "Invite a teacher or staff member", "tutorial", "settings", ADMINS,
     "Use a join code (teachers and every staff role), or send an invitation.",
     """
     Teachers: share the teacher code.

     1. Open Settings, then Join codes.
     2. Give the teacher the code shown on the Teacher card (press Copy).
     3. The teacher goes to the TOKLAK home page, presses Get started, chooses Teacher, enters the code and presses Join school.

     Other staff roles (driver, nurse, accountant, librarian, security and so on): turn on the code for their role on the same page. See the tutorial "Let drivers, nurses and other staff join with a code".

     Or send a personal invitation:

     1. Open Settings, then Invitations.
     2. Type their email, or a phone number for people without email (sent by WhatsApp or SMS), and choose the role.
     3. Press Create invitation. It works once, for 7 days.

     Admins join only with the Head Admin's private Admin invite link. If a code or link leaks, press Make new code (or Generate new link for the admin link); the old one stops working.

     Omega can send invitations: "Invite ada@example.com as Librarian".
     """)

_add("tutorial-staff-join-codes", "Let drivers, nurses and other staff join with a code", "tutorial", "settings",
     ADMINS,
     "Add a nurse, driver, accountant or any other staff member: turn on the join code for their role and give it to them.",
     """
     Every staff role has its own join code, for example DRV-7K2P for Bus Driver / Escort or NRS-4HQM for School Nurse. The code tells TOKLAK which school and which role, so new staff join in the right place without you typing their details. Head Admins and Admins can do this (anyone whose role has "Turn staff join codes on or off").

     1. Open Settings, then Join codes.
     2. Find the role (for example School Nurse) and turn on the Code is off switch. A code appears.
     3. Leave New staff need approval on (recommended). Each new person then waits until you approve them.
     4. Press Copy and send the code to the new staff member, with the sign-up page shown at the top (Get started, then Staff, on the TOKLAK home page).
     5. They enter the code, check "You're joining (your school) as School Nurse", create their account and press Ask to join.
     6. You get a notification. Open Settings, then Members. Under Waiting for approval press Approve (or Decline). Approved staff can sign in straight away.

     - Make new code: if a code is shared with the wrong people. The old code stops working at once; people who already joined are not affected.
     - Turn the code off when you are not hiring. Nobody can join with it until you turn it back on.
     - Each card shows how many people joined with the code and how many are waiting.
     - Custom roles you create in Roles & permissions get a card too. Head Admin, Admin, Parent and Student can never have a code, nor can any role that can manage people, roles, settings or billing; use Invitations for those.
     - The teacher code works as before: it is on and needs no approval unless you change it.

     Omega can do this with you: "Turn on the nurse code", "Make a new driver code" or "Approve Ngozi". You press Confirm first. Omega never reads codes out; copy them from the Join codes page.
     """)

_add("tutorial-invite-parent", "Invite and verify a parent", "tutorial", "familylink", ADMINS + ("principal",),
     "Give a parent access to their child, safely.",
     """
     1. Open FamilyLink, then Guardians, and open the parent's record (it is created when you register a student with a guardian, or from a family with Add guardian).
     2. Check their children are linked. Use Link another child if needed.
     3. Press Invite to portal. The invitation goes by email, or by WhatsApp or SMS if there is no email.
     4. When you have confirmed who they are, press Mark as verified. Until then they cannot see the children's details.
     5. Optional: beside each child press Access settings to choose what this guardian can see.

     You can also invite from the student page (Parents & guardians) or from Settings, then Invitations, with the role Parent / Guardian.

     Omega can do it: "Invite Mrs Okafor to the parent portal and mark her verified".
     """)

_add("tutorial-take-register", "Take the daily register", "tutorial", "attendance", ("teacher",) + ADMINS,
     "Mark attendance for your class in under a minute.",
     """
     1. Open Attendance from the sidebar. Today's date is chosen; change it and press Go for another day.
     2. Press Take register beside your class.
     3. Press Mark unmarked as present, then change only the students who are late, left early, absent or excused. Add a reason if you know it.
     4. Press Save register.

     Parents of absent students are notified automatically. You can correct a register for a few days; after that, ask an administrator.

     Omega can do it, by text or voice: "Mark Emeka and Tolu absent in JSS 1A, everyone else present". Press Confirm.
     """)

_add("tutorial-enter-scores", "Enter scores and publish results", "tutorial", "academics", ("teacher",) + ADMINS,
     "From score entry to approval to parents seeing the report card.",
     """
     Before you start, an administrator sets up the grading scheme and the assessment components (for example CA and Exam) in Academics, then Grading & components.

     Teacher:

     1. Open Academics, then the Results tab.
     2. Under My subjects press Enter scores for the class and subject.
     3. Type each student's scores. Press Save draft to continue later.
     4. Press Save & submit for approval when finished.

     Approver (for example the principal):

     1. In Results, Waiting for your approval lists submitted subjects. Press Review.
     2. Check the sheet and press Approve, or Return to the teacher with a note.

     Publishing:

     1. In Results, press the class's Report cards link.
     2. Press Publish approved subjects. Parents and students get a "results are out" notice and can see the report card.

     Omega can enter scores and move results along: "Enter these Maths CA scores for JSS 2B". You confirm each step.
     """)

_add("tutorial-print-report-cards", "Print report cards", "tutorial", "academics", ADMINS + ("teacher", "principal"),
     "Print one student's report card or a whole class, or save them as PDF.",
     """
     1. Open Academics, then the Results tab, and press the class's Report cards link.
     2. Optional: press Character ratings to fill affective traits and psychomotor skills.
     3. For one student, press Report card on their row, then Print or Download PDF. Class teacher's and principal's comments are added on the card.
     4. For the whole class, press Print all report cards (then Print / save as PDF), or Download all as PDF.

     Published only is the default; choose Include unpublished to preview before publishing.
     """)

_add("tutorial-fees-invoices", "Set fees and generate invoices", "tutorial", "finance", ADMINS + ("accountant",),
     "Create this term's fees and bill every enrolled student in one click.",
     """
     1. Open Finance, then the Fees tab. Check the term at the top right.
     2. Under Add a fee, type the name (for example Tuition) and amount in naira. Tick classes, or none for all classes. Tick Optional for extras such as bus or lunch. Press Add fee.
     3. Repeat for every fee.
     4. Type your bank details under Bank details on invoices and press Save; they print on every invoice.
     5. Press Generate invoices and confirm. Every enrolled student without an invoice this term gets one. Pressing it again is safe.
     6. Add optional fees, discounts or scholarships to single invoices with Add a line.

     Omega can do it: "Add a ₦85,000 tuition fee for all classes this term and generate invoices".
     """)

_add("tutorial-record-payment", "Record a fee payment", "tutorial", "finance", ADMINS + ("accountant",),
     "Record a bank, cash or POS payment and give the parent a receipt.",
     """
     School fees are paid at the bank or the school office, not online. You record each payment in TOKLAK.

     1. Open Finance, then Invoices. Search or filter to find the student's invoice and open it.
     2. Under Record payment type the amount (part payments are fine), choose the method (cash, bank transfer or POS card) and type the reference (teller, transfer or POS number).
     3. Press Record payment. A numbered receipt is created; press its number, then Print.

     A reference cannot be used twice. If you made a mistake, press Reverse on the payment; the receipt stays on record as reversed. Parents see the receipt if the school shares fees with them.

     Omega can do it: "Record ₦50,000 bank transfer for Ada Obi, reference 123456".
     """)

_add("tutorial-announcement", "Post an announcement", "tutorial", "school_connect", ADMINS + ("principal",),
     "Send a notice to the whole school, staff, parents or chosen classes.",
     """
     1. Open School Connect, then New announcement.
     2. Type the Title and the Message.
     3. Under Who should receive it? choose everyone, all staff, all parents and guardians, students, or specific classes (then tick the classes).
     4. Press Review recipients. TOKLAK shows exactly how many people will receive it; open Show recipients to check names.
     5. Press Send, or Edit to change it.

     People are notified by their own preferences (in the app, email, SMS, WhatsApp or push).

     Omega can draft it: "Announce to JSS 1 parents that school closes at 12 on Friday". You review and Confirm.
     """)

_add("tutorial-omega", "Use Omega by text and voice", "tutorial", "ai_workspace", (),
     "Ask Omega questions or tell it to do things, typing or talking.",
     """
     1. Tap ✦ Ask Omega at the bottom of any page.
     2. Type your request, for example "Send a message to Mrs Ada" or "How many students are absent today?", and press Send.
     3. Or tap the microphone, speak, and stop talking; Omega hears you and replies. Turn spoken replies on or off with the speaker button.
     4. When Omega proposes a change, it opens the page and fills it in. Read it, then press Confirm, or Cancel.
     5. To attach a photo of a document (for example a list of names), tap the paperclip.
     6. Open Omega (AI) in the sidebar to see your past chats. Choose Omega's voice with the voice button in the Omega box.

     Omega replies in Yorùbá, Igbo or Hausa if that is your language. It only sees what you are allowed to see.
     """)

_add("tutorial-cbt", "Create and run a CBT test", "tutorial", "academics", ("teacher",) + ADMINS,
     "Build a question bank, publish a computer-based test and send scores to results.",
     """
     1. Open Academics, then the CBT tab.
     2. Under New question bank choose the subject, give it a name and press Create bank.
     3. In the bank, Add a question (options, correct answer, marks), or Import from CSV.
     4. Back in CBT press New test: give a title, choose the question bank, class, number of questions, duration and when it opens and closes. Press Save.
     5. Open the test and press Publish to the class. Students find it in My CBT tests.
     6. Watch results come in. Press Close now to end early. Press Send scores to move scores into the results component (for example CA).

     Omega can write questions for you: "Write 20 maths questions on fractions for JSS 1".
     """)

_add("tutorial-import-students", "Import students from a spreadsheet", "tutorial", "students", ADMINS,
     "Bring a whole list of students in from Excel or CSV.",
     """
     1. Open Omega (AI) in the sidebar and press Import students from a spreadsheet.
     2. Under 1. Upload choose your .csv or .xlsx file and press Upload.
     3. Under 2. Match columns, tell TOKLAK which column is the name, gender, class and so on, and press Preview.
     4. Under 3. Review check the rows, errors and possible duplicates.
     5. Press 4. Approve and import. The import runs once and is recorded in the audit log.

     This works even when Omega's AI is not switched on.
     """)

_add("tutorial-leave", "Request leave", "tutorial", "hr", (),
     "Ask for annual, sick or other leave and follow the decision.",
     """
     1. Open Human Resources from the sidebar.
     2. In the Request leave form choose the kind of leave, the start date and end date, and give a reason.
     3. Press Save. The request shows as pending.
     4. You are notified when HR approves or declines it. You can press Withdraw while it is still pending.
     """)

_add("tutorial-two-step", "Turn on two-step sign-in", "tutorial", "settings", (),
     "Protect your account with a code from your phone.",
     """
     1. Open Settings, then Two-step sign-in.
     2. In an authenticator app on your phone (for example Google Authenticator or Microsoft Authenticator), add an account and scan the QR code. If you can't scan, type the key shown under it.
     3. Type the 6-digit code and press Turn on.
     4. Save the recovery codes in a safe place. Each one works once if you lose your phone.

     From then on, after your password you type the code from the app. Omega never handles two-step sign-in for you.
     """)

_add("tutorial-support-ticket", "Contact TOKLAK support", "tutorial", "help", (),
     "Open a support ticket and follow the replies.",
     """
     1. Open Help & Documentation, then Contact support.
     2. Choose a category (question, problem, billing or feature request), write a short subject and describe what happened.
     3. Press Send to support.
     4. Your ticket appears under My tickets. When the TOKLAK team replies you get a notification; open the ticket to read it and reply.

     For complaints about the school itself (not the app), use Complaints & Support instead.
     """)

_add("tutorial-gate-kiosk", "Set up the gate kiosk", "tutorial", "clocking", ADMINS + ("gate", "security_officer", "principal", "hr_manager"),
     "Put a tablet at the gate that shows the staff clock-in code and scans students' ID cards.",
     """
     You need a cheap Android tablet or phone with Chrome, a charger near the gate, and internet (Wi-Fi or data).

     1. An Admin invites the gate person with the role Gate Officer (Settings, then Invitations). That role opens the gate kiosk and nothing else: no payroll, no settings, no student records.
     2. An Admin checks the rules once: Gate Clocking, then Settings. Set resumption time, closing time, grace minutes, working days and "Count absences from", and press Save rules. Add a gate for each entrance if you have more than one.
     3. On the gate tablet, sign in as the Gate Officer and open Gate kiosk in the sidebar. If you have more than one gate, choose this tablet's gate.
     4. Press Full screen. The kiosk keeps the screen on while it is open. If the screen still goes dark, set the tablet's screen timeout to Never in its Android settings, and keep it charging.
     5. Leave it on the Staff tab in the morning and afternoon: staff scan the big QR code with their phones. The code changes every 30 seconds; a gold bar shows the time left.
     6. For students, press Scan student cards, then Start camera, and hold each ID card up to the camera. A green screen means arrived, blue means left, amber means already scanned. Switch camera swaps between the front and back camera. If a card is missing, type the admission number, check the photo and press Confirm.

     If the internet drops, the kiosk says "No internet" and hides the code until it is back. If it says "Signed out", sign in again. Sign the tablet in with the Gate Officer account, never an Admin's.
     """)

_add("tutorial-clock-in", "Clock in and out at the gate", "tutorial", "clocking", (),
     "Scan the QR code on the gate screen with your phone when you arrive and when you leave.",
     """
     1. When you arrive, open TOKLAK on your phone and press Clock in / out (in the sidebar or on your home page).
     2. Press Scan gate code and point your camera at the QR code on the gate screen. On an iPhone, you can instead point the iPhone's own Camera app at the QR code and tap the link it shows.
     3. No camera? Type the 6-character code shown under the QR code and press Check. Type the code showing now: it changes every 30 seconds.
     4. Check the confirm screen. It shows the time and whether you are clocking in or out, and warns you if it will count as late or left early. Press Yes, clock me in.
     5. When you leave, do the same again: this time it clocks you out.

     Forgot to clock in this morning and now leaving? On the confirm screen press "I forgot to clock in this morning; I'm leaving now", then ask for a correction for the morning. Your Clock in / out page shows your last two weeks and this month's days present, lates and absences.
     """ + OMEGA_TIP)

_add("tutorial-id-cards", "Print student ID cards", "tutorial", "clocking", ADMINS + ("principal", "hr_manager"),
     "Print a class's ID cards with each student's personal QR code, and replace a lost card.",
     """
     1. Add student photos first if you can: open a student's page and upload a photo (the card shows initials when there is no photo).
     2. Open Gate Clocking, then the Student ID cards tab.
     3. Choose a class. Every active student in the class gets a card with the school name and logo, photo, name, class, admission number and a personal QR code.
     4. Press Print (A4). In the print window choose A4, scale 100% (Actual size) and turn on Background graphics. Ten cards fit on a page, each the standard ID-card size (85.6 × 54 mm).
     5. Cut them out and laminate them, or print them on PVC card stock.

     A student lost their card? Find the student (by name or admission number) and press Replace card, then print the new one. The old card stops working straight away, so a found or stolen card can't be used. Cards of students who leave the school stop working automatically.
     """)

_add("tutorial-fix-clock-out", "Fix a forgotten clock-out", "tutorial", "clocking", (),
     "Ask for a correction when you forgot to clock in or out; managers approve it.",
     """
     For staff:

     1. Open Clock in / out. Days with a problem show Fix next to them (for example "No clock-out").
     2. Press Fix, or Forgot to clock in or out?. Choose what happened, the day, the real time and a short reason (for example "My phone battery died"), then press Send request.
     3. You get a message when it is approved or declined. Requests can cover the last month.

     For people who manage clocking (Admins, Principal, HR Manager):

     1. Open Gate Clocking, then Corrections (the Today board also says when some are waiting).
     2. Read the reason, add a note if you like, and press Approve or Decline. Approving records the time given, marked as an approved correction. Nobody can approve their own request.

     Every request and decision is in the activity log.
     """ + OMEGA_TIP)

_add("tutorial-bus-trip", "Run a bus trip with parents' QR passes", "tutorial", "transport",
     ADMINS + ("transport_manager", "driver"),
     "Start the morning or afternoon trip, scan each family's bus pass, and end the trip with every child accounted for.",
     """
     You need the role Bus Driver / Escort or Transport Manager (or be an Admin). Use your phone; the pages are made for it.

     1. Open Bus trips in the sidebar (or Today's bus trips on your home page).
     2. Choose your route, choose Morning (home to school) or Afternoon (school to home), and press Start trip. Every child assigned to the route appears, marked Waiting.
     3. When a parent brings children to the bus (morning) or meets the bus at home (afternoon), press Scan parent's pass and point the camera at the QR code on the parent's phone. If your phone can't scan (for example an iPhone), type the 8-character code under their QR code into the box and press Check.
     4. Check the list on the confirmation screen. Untick any child who isn't travelling today, then press Confirm. In the morning they become On the bus; in the afternoon, Dropped off. Children of that family on another route are listed but not changed.
     5. No pass? Use the buttons beside each child: Boarded, Dropped off or Absent. Press Undo if you tap the wrong one.
     6. At the end, press End trip. If any child is still marked on the bus, the page shows their names in red: walk through the bus and check every seat. Go back and press Dropped off for anyone who got off. Ending with children still marked on the bus is recorded and the transport manager is alerted.

     Parents get a message each time their child is marked. If a pass says it isn't valid, the parent may have just got a new code: ask them to open My bus pass again.
     """ + OMEGA_TIP)

# =====================================================================
# FAQs
# =====================================================================

_add("faq-pay-fees-online", "Can parents pay school fees online in TOKLAK?", "faq", "finance", (),
     "No. Fees are paid at the bank or school office and recorded by the school.",
     """
     No. By the school's choice, school fees are not paid through TOKLAK. Parents pay at the bank or the school office (cash, bank transfer or POS card) as usual. The school then records the payment with its reference, and the parent sees the receipt in My children, then See invoices and receipts.

     Paystack is used only for the school's TOKLAK subscription and personal AI plans.
     """)

_add("faq-parent-no-children", "I am a parent and I can't see my child. Why?", "faq", "familylink", ("parent",),
     "The school must link and verify you first.",
     """
     To protect children, the school must link you to your child and mark you as verified before you see any details. The school also decides what each guardian may see (attendance, results, fees).

     Please contact the school office. They can check your record in FamilyLink, link your child and verify you.
     """)

_add("faq-whatsapp-omega", "Can I ask Omega about my child on WhatsApp?", "faq", "familylink", ("parent",),
     "Yes: link your WhatsApp number once with a code from My children.",
     """
     Yes, once TOKLAK has switched it on. Open My children and press Set it up under Omega on WhatsApp (or go to /app/whatsapp/). Press Get my code and send the LINK code to Omega on WhatsApp from your phone. It works once, for 15 minutes.

     Then ask in your own words, in any language: "How is Ada doing?", "What's my balance?", "Did Tobi reach school?". You can also reply 1 for attendance, 2 for results, 3 for fees, 4 for events and 5 for the gate.

     Omega only reads your own children's information, and only what the school shares with you. It can't change anything, and fees are still paid to the school directly. Messages are not stored. Send UNLINK to stop, or press Unlink WhatsApp on the same page.
     """)

_add("tutorial-homework", "Set, collect and mark homework", "tutorial", "academics", ("teacher", "principal", "head_admin", "admin", "student", "parent"),
     "Teachers set homework, students hand in text or a photo, teachers mark with feedback.",
     """
     Teachers: open Learning, then Homework. Choose the class and subject (only the ones you teach), write a title and instructions, set the due date, and optionally a score ("out of") and a worksheet photo or PDF. Tick Tell parents too if you want parents told. Students are notified at once.

     Open a homework to see who has handed in. Type a score and feedback and press Mark; the student and parents are told. Press Remind those who haven't handed in to nudge students and their parents (once a day).

     Students: open My homework, open the homework, write your answer or take a photo of your work, and press Hand in. You can change it until your teacher marks it. Late work is allowed unless your teacher switched it off.

     Parents: open Homework to see what is due, what was handed in, and the marks and feedback (where the school shares results with you).
     """)

_add("tutorial-exam-practice", "Exam practice for WAEC, NECO, BECE and JAMB", "tutorial", "academics", ("teacher", "principal", "head_admin", "admin", "student", "parent"),
     "Teachers open a question bank for practice; students practise with corrections and Omega explanations.",
     """
     Teachers: in CBT, open a question bank (you can ask Omega to write questions into it), choose the exam style (WAEC, NECO, BECE, JAMB or school practice) and tick Open for practice. Use a separate bank from your real tests and exams, because students see the answers after practising. A bank used in a published test or exam can't be opened until that test is closed.

     Students: open Exam practice, choose a subject, how many questions and whether to use a timer, then Start practice. At the end you see your score, your score by topic, and corrections. Press Explain with Omega on any question you got wrong. Topics to work on lists your weakest topics; press Practise weak topics to drill them.

     Teachers see each class's practice and the hardest topics on the Exam practice page. Parents see their child's recent practice and topics to work on.
     """)

_add("tutorial-early-warning", "Use the early-warning list", "tutorial", "academics", ("teacher", "principal", "head_admin", "admin"),
     "See students who may need support, and record your follow-up.",
     """
     Open Learning, then Early warning. It lists students in your classes who may need support this term: attendance under 90% (serious under 80%), 3 or more absences in two weeks, an average under 50% (serious under 40%) or 10+ points down on last term, or 3 or more homework not handed in over 30 days. Students with three or more of these are serious.

     Treat it as a prompt for a conversation, not a judgement. After you act, write a short note (for example "called mother, extra lessons on Tuesdays") and press Save. Tick Ask parents to contact the school to send the parents a polite message. Notes are shared with other staff who can see that student.
     """)

_add("faq-offline-register", "Can I take the register or enter scores with a bad network?", "faq", "attendance", ("teacher", "principal", "head_admin", "admin"),
     "Yes. If the network drops when you press Save, your work is kept on your phone and sent later.",
     """
     Yes. Open the register (or score sheet) while you have signal. If the network is gone or drops when you press Save, a bar at the bottom says it's saved on this phone. It sends by itself when you're back online, even if you open another page. Keep the app open, or open it again later.

     If the school's system refuses it (for example the score sheet was approved in the meantime), the bar tells you why, with Try again and Discard. Work saved on a phone is only ever sent by the same account that saved it.

     For privacy, pages themselves are not stored on the phone, so open the register while you still have signal.
     """)

_add("tutorial-consent-forms", "Send a permission slip or consent form", "tutorial", "familylink", ("principal", "head_admin", "admin", "parent"),
     "Parents read and sign on their phones; you see who said yes, no or hasn't answered.",
     """
     Open Community, then Forms & consent. Write a title and what parents are agreeing to (dates, cost, transport). Choose Consent (Yes or No) or Acknowledgement, add questions (end a line with * to make it required, e.g. "Emergency phone *"), choose classes (or none for the whole school) and an optional due date. Press Save draft, check it, then Send to parents.

     Parents open Forms to sign, choose their answer, type their full name and sign with a finger. Each answer gets a receipt code. One parent answers per child, and can change the answer until the form closes or the due date passes.

     On the form you see Yes, No and Not yet for every student. Remind parents who haven't signed, download a CSV, or open a printable signed copy. Close the form when you're done.
     """)

_add("tutorial-merit-points", "Give merit points and run house points", "tutorial", "students", ("teacher", "principal", "head_admin", "admin", "student", "parent"),
     "Teachers give +1 to +5 points; houses compete on a leaderboard.",
     """
     Set up houses first (Principal or Head Admin): open Learning, then Merit points, then Houses. Add your houses with a colour, then press Share students without a house evenly.

     Teachers: open Merit points, choose a class, tick students, choose +1 to +5 and a reason, and press Give points. Students and parents are told straight away. You can give one student up to 10 points a day. Demerits and cancelling points are for staff who manage merits.

     Open Leaderboard screen on the projector at assembly to show house totals and the top students this term. Students and parents see their points, recent awards and the house table.
     """)

_add("faq-report-bank-payment", "I paid fees at the bank. How does the school know?", "faq", "finance", ("parent",),
     "Report it on the invoice; the bursar confirms it and you get a receipt.",
     """
     Fees are paid to the school's bank account or at the school office, never through TOKLAK. After paying, open My children, then See invoices and receipts, open the invoice and fill in I've paid at the bank or by transfer: the amount, how you paid, the reference and the date (and a photo of the teller if you have one).

     The bursar checks the school's bank and confirms it. You then get a receipt in TOKLAK. If they can't find it, they tell you why. Each reference can be reported once.
     """)

_add("faq-store-orders", "Can I order uniforms or books for my child?", "faq", "campus_store", ("parent",),
     "Yes, if the school has switched on online orders. You pay when you collect.",
     """
     If your school takes online orders, School store appears in your menu. Choose your child, the items and how many, add a note (for example the sizes) and press Send order. You're told when it's ready, then you pay at the store (cash, transfer or POS) when collecting. Nothing is paid online. You can cancel an order until it's ready.
     """)

_add("faq-parent-join", "How does a parent join? Can parents sign up by themselves?", "faq", "familylink", (),
     "Parents join only from the school's invitation.",
     """
     Parents cannot sign themselves up; this protects children's data. The school sends an invitation by email, WhatsApp or SMS (from FamilyLink, the student page, or Settings, then Invitations). The parent opens the link, creates an account and presses Accept invitation. Invitations work once and expire after 7 days; the school can send a new one.
     """)

_add("faq-add-staff", "How do I add a nurse, driver, accountant or other staff member?", "faq", "settings", ADMINS,
     "Turn on the join code for their role in Settings, then Join codes, or send an invitation.",
     """
     Open Settings, then Join codes. Turn on the code for the role (for example School Nurse), press Copy and give it to the person. They press Get started, then Staff, on the TOKLAK home page and enter the code. If New staff need approval is on, approve them in Settings, then Members, under Waiting for approval. You can also send an invitation from Settings, then Invitations. See the tutorial "Let drivers, nurses and other staff join with a code".
     """)

_add("faq-waiting-approval", "I joined with a code and it says Waiting for approval", "faq", "settings", (),
     "Your school checks new staff first. A Head Admin or Admin must approve you.",
     """
     Your school has asked to check new staff before they get in. The Head Admin and Admins were told when you joined. Once one of them presses Approve on the Members page, press Check again (or sign in) and you are in.

     If it takes long, contact your school office. If they declined, ask them for the right code or an invitation. "That code has been turned off" means the school switched the code off or made a new one; ask for the current code.
     """)

_add("faq-bus-pass", "How does my bus pass work?", "faq", "transport", ("parent",),
     "One QR code for your family: show it to the bus staff and get a message when your children board and get off.",
     """
     If your children use the school bus, open My bus pass (in the sidebar, or the My bus pass button on your home page). You will see a QR code, an 8-character code under it, and each child the pass covers with their route and pickup point.

     - One pass covers all your children at the school who use the bus. Other verified parents or guardians in your family see the same pass.
     - In the morning, show the QR code to the driver or escort when your children get on. In the afternoon, show it when they are dropped off. If their phone can't scan, read out the 8-character code.
     - The driver sees which of your children will be marked and can untick a child who isn't travelling.
     - You get a message each time, for example "Chinedu boarded Bus 2 (Route A) at 7:05am" or "Chinedu was dropped off at Ogui Road at 3:42pm", and if a child is marked absent from the bus. The page also shows today's status for each child.
     - Messages come in TOKLAK and by WhatsApp and push notification. To also get SMS or email, open Notifications, then Settings, and tick them for School bus.
     - Keep the code private. If you shared it by mistake or lost your phone, press Get a new code: the old QR code and short code stop working at once.
     - The bus pass only records bus trips. It never lets anyone collect your child at the school gate; that is done in Safety & pickup.

     If a child is missing from your pass, contact the school office: they manage which children are on which route and who is linked to them.
     """)

_add("faq-gate-arrivals", "How do I get a message when my child arrives at school?", "faq", "clocking", ("parent",),
     "If the school uses gate ID cards, you get a message when your child's card is scanned in and out.",
     """
     If your school uses Gate Clocking, each student has an ID card with a personal QR code. The gate officer scans it when your child comes in and when they go home, and you get a message at once, for example "Chinedu arrived at school at 7:42am" and "Chinedu left school at 3:31pm".

     - Messages come in TOKLAK and by WhatsApp and push notification. To also get SMS or email, open Notifications, then Settings, and tick them for Gate arrivals.
     - Only parents and guardians the school has verified, and who may see attendance, get these messages. A guardian with a custody restriction never does.
     - My children shows whether your child has been scanned today; Gate history lists every arrival and departure this month.
     - No message? Your child may not have scanned their card (for example they came in with a group), or the card was replaced. The class register is still the official attendance record. Contact the school office if you are worried.
     - Lost card: tell the school. They replace it and the old card stops working.
     """)

_add("faq-why-late", "Why does my clocking say Late or Absent?", "faq", "clocking", (),
     "Late and absent follow your school's resumption time, grace minutes and working days.",
     """
     - Late: you clocked in after the school's resumption time plus its grace minutes (for example 7:30am + 10 minutes).
     - Left early: you clocked out before closing time.
     - Absent: a working day with no clock-in, no approved leave and no "duty elsewhere" mark. Holidays on the school calendar, days between terms and non-working days never count.
     - No clock-out: you clocked in but not out. Ask for a correction (Clock in / out, then Fix).

     If you were away on school business, ask whoever manages clocking to mark you on "duty elsewhere" for that day. Approved leave in Human Resources is taken into account automatically. Payroll shows absences and lates for information only; nothing is deducted automatically.
     """)

_add("faq-forgot-password", "I forgot my password", "faq", "", (),
     "Use Forgot your password? on the sign-in page.",
     """
     1. On the Sign in page press Forgot your password?
     2. Type your email and press Send reset link.
     3. Open the email and choose a new password.

     If you use two-step sign-in and lost your phone, use one of your recovery codes. Omega never handles passwords.
     """)

_add("faq-teacher-no-classes", "I am a teacher and I see no classes", "faq", "academics", ("teacher",),
     "An administrator must make you a class teacher or subject teacher.",
     """
     Teachers only see the classes they lead or teach. Ask an administrator to open the class in Academics and choose you as class teacher, or use Assign a subject with you as the teacher.
     """)

_add("faq-omega-safe", "Can Omega change things without my permission?", "faq", "ai_workspace", (),
     "No. Omega only proposes; you press Confirm.",
     """
     No. Omega opens pages and fills them in, but nothing is saved until you press Confirm. Your permissions are checked again at that moment, and each confirmed action runs once.

     Omega only sees what you are allowed to see. It never handles passwords, two-step sign-in, subscription payments, removing the Head Admin or deleting the school.
     """)

_add("faq-omega-not-working", "Omega says it isn't configured", "faq", "ai_workspace", (),
     "The platform's AI service must be switched on.",
     """
     Omega needs an AI service set up by the TOKLAK platform team. Check Help & Documentation, then System status. If Omega AI shows as not switched on, contact support. Spreadsheet import still works without it.

     Omega also stops when your school's monthly AI credits run out (see Subscription & Billing), and is paused for students during CBT tests.
     """)

_add("faq-sms-whatsapp", "Why are SMS or WhatsApp messages not being sent?", "faq", "notifications", (),
     "They must be set up on the platform, and the person must have a phone number and want them.",
     """
     SMS and WhatsApp are sent only when they are set up on the platform (see System status), when the person has a phone number, and when their notification preferences allow it. By default only time-sensitive notices such as absences go by SMS, because SMS costs money. Each person can change this in Notifications, then Preferences.
     """)

_add("faq-module-locked", "A module says Upgrade. What does that mean?", "faq", "subscription", (),
     "The module is not in your school's current plan.",
     """
     Modules not included in your school's plan show an Upgrade badge and cannot be opened. The Head Admin (or anyone allowed to manage the subscription) can change plan in Subscription & Billing. If a plan has ended, core modules keep working and no data is lost.
     """)

_add("faq-remove-head-admin", "Can the Head Admin be removed or changed?", "faq", "settings", ADMINS,
     "No. The Head Admin is the protected owner of the school.",
     """
     No. The Head Admin owns the school's account and cannot be removed or demoted. Only the Head Admin can add, remove or change Admins, and nobody can change their own role. If ownership really must change, contact TOKLAK support.
     """)

_add("faq-wrong-payment", "I recorded a payment by mistake", "faq", "finance", ADMINS + ("accountant",),
     "Reverse it; the receipt stays on record.",
     """
     Open the invoice in Finance, then Invoices, and press Reverse on the payment. The balance goes back up and the receipt stays on record marked as reversed, so the history is honest. Then record the correct payment. A reference number can only be used once.
     """)

_add("faq-change-register", "Can I change a register after saving it?", "faq", "attendance", ("teacher",) + ADMINS,
     "Yes, for a few days; after that only an administrator can.",
     """
     Yes. Open Attendance, choose the date, and press View / edit. Teachers can change a register for the number of days set in School profile & branding. After that, only an administrator can change it.
     """)

_add("faq-language", "Can TOKLAK show Yorùbá, Igbo or Hausa?", "faq", "settings", (),
     "Yes, for each person, from My profile.",
     """
     Yes. Open Settings, then Personal profile, choose your language and press Save. Many screens for parents, and Omega's replies, then use that language.
     """)

_add("faq-install-app", "Can I install TOKLAK on my phone?", "faq", "", (),
     "Yes, with the Install app button.",
     """
     Yes. Open TOKLAK in your phone's browser and press Install app at the top of the page (or use your browser's Add to Home screen). It then opens like an app. School information is never stored on the phone; an offline page shows when you have no connection.
     """)

_add("faq-data-safety", "Who can see our school's information?", "faq", "", (),
     "Only your school's members, and each only what their role allows.",
     """
     Each school's information is completely separate from every other school. Inside your school, people see only what their role allows; teachers see only their classes; parents see only their verified children. Every important action is recorded in the audit log. Anyone can download their own data from My data & privacy.
     """)

_add("faq-results-not-showing", "Parents can't see results. Why?", "faq", "academics", ADMINS + ("teacher", "parent"),
     "Results must be approved and published, and shared with that guardian.",
     """
     Parents see a report card only after the subject results are approved and the class's results are published (Academics, Results, the class's Report cards, then Publish). The guardian must also be verified and allowed to see results in their Access settings.
     """)

_add("faq-subscription-pay", "How do we pay for TOKLAK?", "faq", "subscription", ADMINS,
     "In Subscription & Billing, by Paystack, or by transfer through support.",
     """
     Open Subscription & Billing and press Pay monthly or Pay yearly on a plan. Payment is handled by Paystack; TOKLAK never sees your card. If online payment is not available, contact TOKLAK support to pay by transfer and the platform team will update your plan.
     """)

_add("faq-support", "How do I get help from the TOKLAK team?", "faq", "help", (),
     "Open a ticket in Help & Documentation, then Contact support.",
     """
     Open Help & Documentation, then Contact support, and send a ticket. You are notified when the TOKLAK team replies. You can also ask Omega how to do something.
     """)


# =====================================================================
# Lookup helpers (pure Python)
# =====================================================================

_BY_SLUG = {a["slug"]: a for a in ARTICLES}
assert len(_BY_SLUG) == len(ARTICLES), "duplicate help article slug"

_STOP = {"a", "an", "the", "and", "or", "to", "of", "in", "on", "for", "is", "it", "i", "my", "how", "do", "can",
         "what", "why", "with", "be", "me", "we", "our", "this", "that", "at", "by", "from", "you", "your", "does"}
_WORD = re.compile(r"[a-z0-9À-ɏ]+")


def _terms(text):
    return [w for w in _WORD.findall((text or "").lower()) if w not in _STOP and len(w) > 1]


def get(slug):
    """The article with this slug, or None."""
    return _BY_SLUG.get(slug)


def search(query, limit=5):
    """Articles ranked by simple keyword matches: title 5, summary 3, body 1 (per occurrence, capped)."""
    terms = _terms(query)
    if not terms:
        return []
    phrase = " ".join(terms)
    scored = []
    for i, a in enumerate(ARTICLES):
        title, summary, body = a["title"].lower(), a["summary"].lower(), a["body"].lower()
        score = 0
        matched = 0
        for t in terms:
            hit = 0
            if t in title:
                hit += 5
            if t in summary:
                hit += 3
            hit += min(body.count(t), 3)
            if hit:
                matched += 1
            score += hit
        if not score:
            continue
        score += matched * 2  # prefer articles matching more of the words
        if len(terms) > 1 and phrase in title:
            score += 5
        scored.append((-score, i, a))
    scored.sort()
    return [a for _, _, a in scored[:max(0, int(limit))]]


def for_module(slug):
    """Articles about one registry module, guide(s) first, then tutorials and FAQs."""
    order = {"guide": 0, "getting-started": 1, "tutorial": 2, "faq": 3}
    return sorted((a for a in ARTICLES if a["module"] == slug), key=lambda a: order[a["category"]])


def for_role(role_key):
    """The getting-started article for a role key (custom roles get the general staff one)."""
    started = [a for a in ARTICLES if a["category"] == "getting-started"]
    for a in started:
        if role_key in a["roles"]:
            return a
    return get("getting-started-staff")


def by_category(category):
    return [a for a in ARTICLES if a["category"] == category]
