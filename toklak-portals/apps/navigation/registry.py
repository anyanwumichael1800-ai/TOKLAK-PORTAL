"""Single source of truth for the 31 principal modules, their navigation groups,
the permission each needs, and their build status.

Status is honest: only modules whose real functionality exists are BUILT.
Everything else renders a "not yet built" page that says which phase delivers it.
"""
from dataclasses import dataclass

from django.utils.translation import gettext_lazy as _

BUILT = "built"
PARTIAL = "partial"
PLANNED = "planned"


@dataclass(frozen=True)
class Module:
    slug: str
    name: str
    group: str
    phase: str
    status: str
    features: tuple
    url_name: str = ""  # set for built/partial modules
    icon: str = "•"

    @property
    def view_permission(self):
        return f"{self.slug}.view"


GROUPS = (
    "Overview", "Learning", "Community", "Operations", "Insights",
    "Intelligence", "Administration", "Account",
)

MODULES = (
    Module("dashboard", _("Dashboard"), "Overview", "A", BUILT,
           ("Personalized welcome", "KPIs", "Quick actions", "Recent activities", "Pending approvals",
            "Upcoming events", "Tasks", "Reminders", "Subscription info", "AI assistance"),
           url_name="dashboard:home", icon="◧"),
    # Learning
    Module("academics", _("Academics"), "Learning", "C", PARTIAL,
           ("Academic years", "Terms", "Classes", "Subjects", "Curriculum", "Lesson plans", "Timetable",
            "Assignments", "Homework", "Learning materials", "Online learning", "Exams", "Assessments",
            "Grading", "Results", "Report cards", "Academic progress", "Academic analytics"),
           url_name="academics:home", icon="✎"),
    Module("students", _("Students"), "Learning", "B", BUILT,
           ("Student directory", "Admissions", "Enrollment", "Student 360", "Profiles", "Documents",
            "Attendance", "Behavior", "Discipline", "Welfare", "Activities", "Transfers", "Graduation",
            "Alumni records", "Search"), url_name="students:list", icon="☺"),
    Module("teachers_staff", _("Teachers & Staff"), "Learning", "C", BUILT,
           ("Staff directory", "Teacher profiles", "Departments", "Assignments", "Timetables",
            "Staff attendance", "Leave", "Contracts", "Documents", "Performance", "Communication",
            "Permissions"), url_name="staff:home", icon="♟"),
    Module("classroom_activity", _("Classroom Activity Centre"), "Learning", "E", PARTIAL,
           ("Activity feed", "Drafts", "Camera capture", "Photo upload", "Video upload", "Submissions",
            "Pending review", "Approved", "Rejected", "Published", "Parent visibility", "Media library",
            "Reports"), url_name="activities:home", icon="◉"),
    Module("library", _("Library"), "Learning", "H", BUILT,
           ("Dashboard", "Books", "Categories", "Catalog", "Loans", "Returns", "Reservations", "Overdue",
            "Fines", "Digital resources", "Members", "Reports"), url_name="ops:library", icon="▤"),
    # Community
    Module("familylink", _("FamilyLink"), "Community", "B", PARTIAL,
           ("Family directory", "Family profiles", "Parent accounts", "Guardian accounts",
            "Family registration", "Single-student registration", "Multiple children", "Child switching",
            "Family invitations", "Guardian verification", "Custody restrictions", "Guardian access controls",
            "Family notifications", "Family history"), url_name="familylink:home", icon="⌂"),
    Module("school_connect", _("School Connect"), "Community", "D", PARTIAL,
           ("Inbox", "Direct messages", "Class groups", "School groups", "Parent-teacher conversations",
            "Announcements", "Attachments", "Voice notes", "Read receipts", "Search", "Moderation",
            "Message requests", "Settings"), url_name="connect:home", icon="✉"),
    Module("events", _("Events & Calendar"), "Community", "D", PARTIAL,
           ("School calendar", "Academic calendar", "Events", "Meetings", "Examinations", "Holidays",
            "Parent meetings", "Reminders", "Registration", "Calendar sharing"), url_name="events:calendar", icon="▦"),
    Module("clubs", _("Clubs, Sports & Activities"), "Community", "H", BUILT,
           ("Clubs", "Sports", "Teams", "Memberships", "Coaches", "Training", "Competitions",
            "Achievements", "Schedules", "Reports"), url_name="ops:clubs", icon="⚑"),
    # Operations
    Module("finance", _("Finance"), "Operations", "F", PARTIAL,
           ("Dashboard", "Fee structures", "Student fees", "Invoices", "Payments", "Payment verification",
            "Payment plans", "Discounts", "Scholarships", "Balances", "Receipts", "Expenses", "Income",
            "Budgets", "Accounting entries", "Reconciliation", "Imports", "Reports", "Audit history"), url_name="finance:home", icon="₦"),
    Module("campus_store", _("Campus Store"), "Operations", "F", PARTIAL,
           ("Dashboard", "Products", "Categories", "Variants", "Inventory", "Stock movements", "Suppliers",
            "Purchase orders", "POS", "Orders", "Sales", "Receipts", "Refunds", "Customer accounts",
            "Stock alerts", "Reports", "Settings"), url_name="store:home", icon="⛁"),
    Module("attendance", _("Attendance"), "Operations", "C", PARTIAL,
           ("Student attendance", "Staff attendance", "Class attendance", "Register", "Late arrivals",
            "Early departures", "Absence reasons", "Notifications", "Analytics", "Reports",
            "Configurable methods"), url_name="attendance:home", icon="✓"),
    Module("hr", _("Human Resources"), "Operations", "H", BUILT,
           ("Dashboard", "Staff records", "Recruitment", "Contracts", "Payroll records", "Leave",
            "Benefits", "Performance reviews", "Training", "Documents", "Reports"), url_name="ops:hr", icon="⚇"),
    Module("procurement", _("Procurement"), "Operations", "H", BUILT,
           ("Dashboard", "Requests", "Approvals", "Suppliers", "Purchase orders", "Deliveries", "Records",
            "Budgets", "Reports"), url_name="ops:procurement", icon="⇄"),
    Module("transport", _("Transport"), "Operations", "H", BUILT,
           ("Dashboard", "Vehicles", "Drivers", "Routes", "Stops", "Student assignments", "Transport fees",
            "Maintenance", "Transport attendance", "Reports"), url_name="ops:transport", icon="⛟"),
    Module("boarding", _("Boarding & Accommodation"), "Operations", "H", BUILT,
           ("Dashboard", "Houses", "Dormitories", "Rooms", "Bed assignments", "Housemasters",
            "Boarding students", "Check-in", "Check-out", "Visitors", "Welfare", "Boarding fees", "Reports"),
           url_name="ops:boarding", icon="▣"),
    Module("facilities", _("Facilities & Maintenance"), "Operations", "H", BUILT,
           ("Dashboard", "Buildings", "Classrooms", "Equipment", "Maintenance requests", "Repairs",
            "Preventive maintenance", "Inspections", "Assets", "Reports"), url_name="ops:facilities", icon="⚒"),
    Module("health", _("Health & Welfare"), "Operations", "H", BUILT,
           ("Dashboard", "Student health records", "Medical visits", "Emergency contacts",
            "Medication records", "Nurse notes", "Welfare cases", "Support plans", "Restricted access",
            "Reports"), url_name="ops:health", icon="✚"),
    Module("security", _("Security & Visitors"), "Operations", "H", BUILT,
           ("Dashboard", "Visitors", "Check-in", "Check-out", "Approved contacts", "Incident reports",
            "Emergency procedures", "Access logs", "Reports"), url_name="ops:security", icon="⛨"),
    Module("clocking", _("Gate Clocking"), "Operations", "", BUILT,
           ("Gate kiosk with rotating QR code", "Staff clock in and out", "Lateness rules", "Absence and leave",
            "Forgotten clock-out corrections", "Student ID cards", "Student gate arrivals and departures",
            "Parents' arrival notices", "Register mismatch alerts", "Today board", "History and CSV export",
            "Monthly summaries", "Payroll information", "Reports"),
           url_name="clocking:today", icon="⏱"),
    # Insights / Intelligence
    Module("reports", _("Reports & Analytics"), "Insights", "I", PARTIAL,
           ("School analytics", "Academic", "Student", "Attendance", "Finance", "Store", "Staff",
            "Operational", "Custom reports", "Export centre", "Scheduled reports"), url_name="reports:home", icon="▲"),
    Module("ai_workspace", _("Omega (AI)"), "Intelligence", "G", PARTIAL,
           ("AI chat", "File upload", "Document analysis", "Spreadsheet analysis", "Image analysis",
            "Audio transcription", "AI writing", "Data extraction", "Report generation", "Task planner",
            "Action agent", "Task history", "AI usage", "AI credits", "Saved workspaces", "AI settings"),
           url_name="ai:home", icon="✦"),
    # Administration
    Module("certificates", _("Certificates & Alumni"), "Administration", "H", BUILT,
           ("Certificate templates", "Issuance", "Verification", "Graduation records", "Alumni directory",
            "Alumni communication", "Alumni events", "Reports"), url_name="ops:certificates", icon="✪"),
    Module("complaints", _("Complaints & Support"), "Administration", "H", BUILT,
           ("Dashboard", "Complaints", "Requests", "Feedback", "Incident reporting", "Assignment",
            "Resolution tracking", "Escalation", "History"), url_name="ops:complaints", icon="☏"),
    Module("notifications", _("Notifications"), "Administration", "D", PARTIAL,
           ("Inbox", "In-app", "Email", "Push", "Templates", "Delivery history", "Preferences", "Rules"),
           url_name="notifications:inbox", icon="◔"),
    # Account
    Module("subscription", _("Subscription & Billing"), "Account", "F", PARTIAL,
           ("Current plan", "School subscription", "Individual subscription", "Plan comparison", "Upgrade",
            "Downgrade", "Renewal", "Billing history", "Invoices", "Paystack transactions", "AI usage",
            "Usage limits", "Add-ons"), url_name="billing:home", icon="◈"),
    Module("integrations", _("Integrations"), "Account", "A", PARTIAL,
           ("Integration directory", "Credential status", "Provider configuration", "Webhook status",
            "Integration logs", "Usage monitoring", "Connection health"),
           url_name="accounts:integrations", icon="⚙"),
    Module("settings", _("Settings"), "Account", "A", PARTIAL,
           ("Personal profile", "School profile", "Branding", "User management", "Roles", "Permissions",
            "Audit logs", "Academic settings", "Security", "Privacy", "Data import/export", "Backup"),
           url_name="accounts:settings", icon="☰"),
    Module("help", _("Help & Documentation"), "Account", "", BUILT,
           ("Help centre", "Tutorials", "FAQs", "Getting started", "Support tickets", "Contact support",
            "System status", "Release notes"), url_name="help:home", icon="?"),
)
# Module 30, the Super Admin Console, is deliberately not in this list: it lives at
# /platform/, outside school navigation, and is gated by User.is_platform_admin.

MODULES_BY_SLUG = {m.slug: m for m in MODULES}

# Action permissions (beyond "<module>.view")
ACTION_PERMISSIONS = {
    "users.manage": "Invite, remove and change roles of school members",
    "roles.view": "View roles and their permissions",
    "roles.manage": "Create custom roles and change role permissions",
    "school.settings": "Edit school profile and branding",
    "audit.view": "View the school audit log",
    "join.teacher_code": "View and rotate the teacher join code",
    "join.admin_link": "View and rotate the admin invite link",
    "join.staff_codes": "Turn staff join codes on or off, make new codes and choose whether new staff need approval",
    "integrations.view": "View integration status for the school",
    "students.manage": "Register and edit students; run admissions",
    "familylink.manage": "Manage families, guardians and guardian links",
    "guardians.verify": "Verify a guardian's identity",
    "students.view_all": "See every student (otherwise teachers see only their classes)",
    "academics.manage": "Set up years, terms, classes, subjects; enrol and move students",
    "attendance.take": "Take registers for classes you lead or teach",
    "attendance.manage": "Take and correct any class's register; view all attendance",
    "results.enter": "Enter scores for subjects you teach",
    "homework.set": "Set and mark homework for subjects you teach",
    "students.behaviour": "Record behaviour notes for students you can see (and share them with parents)",
    "students.discipline": "Record and close discipline cases",
    "forms.manage": "Create forms and consent slips, send them to parents and see who signed",
    "merits.award": "Give merit points to students in classes you lead or teach",
    "merits.manage": "Set up houses, give demerits, cancel points",
    "earlywarning.view": "See the early-warning list for classes you lead or teach (all classes with academics.manage)",
    "results.manage": "Set up grading and assessment components; enter any scores",
    "results.approve": "Approve, return, publish and reopen results",
    "results.view_all": "View every class's results and report cards",
    "announcements.post": "Post announcements to the school, staff, parents, students or classes",
    "connect.moderate": "Review reported messages and hide abusive ones",
    "events.manage": "Add, change and cancel school events",
    "activities.post": "Create classroom activities for classes you teach",
    "activities.review": "Approve, reject and publish classroom activities",
    "finance.manage": "Fees, invoices, payments, discounts, expenses",
    "store.manage": "Campus Store products, stock and sales",
    "subscription.manage": "Choose and pay for the school's plan",
    "lessonnotes.review": "Vet (approve or return) teachers' lesson notes",
    "payroll.manage": "Prepare and approve payroll records; see bank details for payment",
    "library.manage": "Catalogue books, lend and return, fines",
    "transport.manage": "Vehicles, routes and student transport assignments",
    "transport.trips": "Run bus trips: scan parents' passes and mark children boarded or dropped off",
    "boarding.manage": "Houses, rooms and bed assignments",
    "health.manage": "See and record student health information (restricted)",
    "hr.manage": "See all staff leave requests and decide them",
    "procurement.manage": "Approve purchase requests and track orders",
    "facilities.manage": "Handle maintenance requests",
    "security.manage": "Check visitors in and out",
    "clubs.manage": "Create clubs and manage memberships",
    "certificates.manage": "Issue and revoke certificates",
    "complaints.manage": "See and respond to all complaints",
    "clocking.gate": "Run the gate kiosk: show the staff clock-in QR code and scan students' ID cards",
    "clocking.manage": "Clocking settings and gates, approve clock corrections, mark duty elsewhere, print ID cards",
}


def all_permission_codes():
    codes = {m.view_permission: f"Open {m.name}" for m in MODULES}
    codes.update(ACTION_PERMISSIONS)
    return codes


_ALL_VIEWS = tuple(m.view_permission for m in MODULES)
_BASE = ("dashboard.view", "notifications.view", "settings.view", "help.view", "complaints.view")


def _views(*slugs):
    return tuple(f"{s}.view" for s in slugs)


# Default role templates (copied into each school on creation, then editable per
# school in the database — permissions are data, not code).
ROLE_TEMPLATES = {
    "head_admin": {
        "name": "Head Admin",
        "permissions": _ALL_VIEWS + tuple(ACTION_PERMISSIONS),
    },
    "admin": {
        "name": "Admin",
        "permissions": _ALL_VIEWS + tuple(p for p in ACTION_PERMISSIONS if p != "join.admin_link"),
    },
    "principal": {
        "name": "Principal / Head Teacher",
        "permissions": _BASE + _views("academics", "students", "teachers_staff", "attendance",
                                      "classroom_activity", "events", "reports", "school_connect",
                                      "familylink") + ("audit.view", "roles.view", "students.manage",
                                                       "familylink.manage", "guardians.verify",
                                                       "students.view_all", "academics.manage",
                                                       "attendance.manage", "results.manage",
                                                       "results.approve", "results.view_all",
                                                       "announcements.post", "connect.moderate",
                                                       "events.manage", "activities.review", "lessonnotes.review",
                                                       "homework.set", "earlywarning.view", "forms.manage", "students.behaviour",
                                                       "students.discipline",
                                                       "merits.award", "merits.manage")
        + _views("library", "clubs", "certificates", "facilities", "procurement", "security", "transport",
                 "boarding", "hr", "clocking") + ("clubs.manage", "complaints.manage", "certificates.manage",
                                                 "procurement.manage", "facilities.manage", "clocking.manage"),
    },
    "teacher": {
        "name": "Teacher",
        "permissions": _BASE + _views("academics", "students", "attendance", "classroom_activity",
                                      "school_connect", "events", "ai_workspace", "library", "clubs", "hr",
                                      "facilities")
        + ("attendance.take", "results.enter", "activities.post", "homework.set", "earlywarning.view",
           "merits.award", "students.behaviour"),
    },
    "parent": {
        "name": "Parent / Guardian",
        "permissions": _BASE + _views("familylink", "attendance", "academics", "finance", "campus_store",
                                      "school_connect", "classroom_activity", "events", "subscription"),
    },
    "student": {
        "name": "Student",
        "permissions": _BASE + _views("academics", "attendance", "classroom_activity", "school_connect",
                                      "events", "library", "ai_workspace", "subscription", "clubs"),
    },
    "accountant": {
        "name": "Accountant",
        "permissions": _BASE + _views("finance", "reports", "procurement", "hr", "teachers_staff") + ("finance.manage", "payroll.manage"),
    },
    "librarian": {"name": "Librarian", "permissions": _BASE + _views("library", "hr") + ("library.manage",)},
    "store_manager": {
        "name": "Store Manager",
        "permissions": _BASE + _views("campus_store", "procurement", "reports", "hr") + ("store.manage",),
    },
    "hr_manager": {
        "name": "HR Manager",
        "permissions": _BASE + _views("hr", "teachers_staff", "reports", "clocking") + ("hr.manage",
                                                                                       "clocking.manage"),
    },
    "transport_manager": {
        "name": "Transport Manager",
        "permissions": _BASE + _views("transport", "reports", "hr") + ("transport.manage", "transport.trips"),
    },
    "driver": {
        "name": "Bus Driver / Escort",
        "permissions": _BASE + _views("transport") + ("transport.trips",),
    },
    "nurse": {"name": "School Nurse", "permissions": _BASE + _views("health", "hr") + ("health.manage",)},
    "housemaster": {"name": "Housemaster / Matron",
                    "permissions": _BASE + _views("boarding", "hr") + ("boarding.manage",)},
    "security_officer": {"name": "Security Officer",
                         "permissions": _BASE + _views("security", "hr") + ("security.manage", "clocking.gate")},
    "gate": {"name": "Gate Officer", "permissions": _BASE + _views("hr") + ("clocking.gate",)},
    "facilities_manager": {"name": "Facilities Manager",
                           "permissions": _BASE + _views("facilities", "procurement", "hr") + ("facilities.manage",)},
}
