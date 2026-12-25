"""Omega can OPEN pages for the user ("open the report cards", "take me to JSS 1A's
register", "show me Ada's record"). Opening a page changes nothing, so no
confirmation is needed. The page's own permission checks still apply when it
loads, and names are only resolved among records the user can see."""
from django.urls import reverse

# key → (url name, what it is, needs: None | "student" | "class" | "subject+class", query string builder)
PAGES = {
    "dashboard": ("dashboard:home", "Home dashboard", None),
    "students": ("students:list", "Student list", None),
    "student": ("students:detail", "One student's record (add/change the student's photo here)", "student"),
    "edit_student": ("students:edit", "Edit a student's details and photo", "student"),
    "register_student": ("students:create", "Register a new student", None),
    "admissions": ("students:admissions", "Admissions / applications", None),
    "batch_forms": ("ai:batch", "Batch admission forms: read many forms at once and register them together", None),
    "omega_settings": ("ai:settings", "Omega settings: school instructions, lessons, trusted tasks, briefing", None),
    "briefing": ("ai:briefing", "Today's morning briefing", None),
    "data_management": ("accounts:data_management", "Data, export & backups; clear school data (start over) or "
                        "close the school account (Head Admin, with a 10-minute wait)", None),
    "school_setup": ("ai:school_setup", "Set up my school with Omega (guided questions for a new school)", None),
    "academics": ("academics:home", "Academics: classes and subjects", None),
    "academic_setup": ("academics:setup", "Academic years and terms (make a term or year current/active)", None),
    "terms": ("academics:setup", "Academic years and terms", None),
    "years": ("academics:setup", "Academic years and terms", None),
    "new_class": ("academics:class_create", "Create a class", None),
    "class": ("academics:class", "One class (students, subjects, teacher)", "class"),
    "subjects": ("academics:subjects", "Subjects", None),
    "timetable": ("planning:timetable", "Timetable (mine, or a class's)", "class?"),
    "lesson_notes": ("planning:notes", "Lesson notes", None),
    "new_lesson_note": ("planning:note_new", "Write a lesson note", None),
    "cbt": ("cbt:home", "CBT tests and question banks", None),
    "my_cbt": ("cbt:student_home", "A student's own CBT tests", None),
    "attendance": ("attendance:home", "Attendance overview", None),
    "register": ("attendance:register", "A class's attendance register", "class"),
    "attendance_report": ("attendance:class_report", "A class's attendance report", "class"),
    "results": ("results:home", "Results overview", None),
    "results_sheet": ("results:sheet", "A subject's results sheet for a class", "subject+class"),
    "class_report_cards": ("results:class_reports", "All report cards for a class", "class"),
    "report_card": ("results:report_card", "One student's report card", "student"),
    "report_card_pdf": ("results:report_card_pdf", "One student's report card as PDF", "student"),
    "my_children_results": ("results:child", "A parent's view of their child's report card", None),
    "my_results": ("results:mine", "A student's own results", None),
    "messages": ("connect:home", "School Connect messages", None),
    "new_message": ("connect:new", "Start a new message", None),
    "announcements": ("connect:announcements", "Announcements", None),
    "new_announcement": ("connect:compose", "Write an announcement", None),
    "calendar": ("events:calendar", "School calendar", None),
    "new_event": ("events:new", "Add an event", None),
    "activities": ("activities:home", "Classroom activity (photos and posts)", None),
    "families": ("familylink:home", "FamilyLink: families and guardians", None),
    "my_children": ("familylink:portal", "A parent's children page", None),
    "safety": ("safeguard:parent", "A parent's pickup and consent page", None),
    "pickup_approvals": ("safeguard:approvals", "Pickup approvals and consent list", None),
    "gate": ("safeguard:gate", "Gate: child pickup check", None),
    "fees": ("finance:fees", "Fees setup", None),
    "finance": ("finance:home", "Finance overview", None),
    "invoices": ("finance:invoices", "Invoices", None),
    "expenses": ("finance:expenses", "Expenses", None),
    "family_fees": ("finance:family", "A parent's fees and receipts", None),
    "store": ("store:home", "Campus Store", None),
    "store_till": ("store:pos", "Campus Store till (new sale)", None),
    "store_sales": ("store:sales", "Campus Store sales", None),
    "reports": ("reports:home", "Reports & Analytics", None),
    "staff": ("staff:home", "Teachers & Staff directory", None),
    "payroll": ("staff:payroll", "Payroll", None),
    "my_payslips": ("staff:me", "My staff record and payslips", None),
    "members": ("accounts:members", "People and roles", None),
    "invitations": ("accounts:invitations", "Invitations", None),
    "join_codes": ("accounts:join_codes", "Join codes: the code for each staff role (teacher, driver, nurse, "
                   "accountant, security, gate officer, custom roles), turn codes on/off, make a new code, approval "
                   "setting; the admin invite link", None),
    "staff_waiting": ("accounts:members", "Staff waiting for approval after joining with a code (Members page)",
                      None),
    "roles": ("accounts:roles", "Roles and permissions", None),
    "settings": ("accounts:settings", "Settings", None),
    "school_profile": ("accounts:school_profile", "School profile settings and school logo upload", None),
    "my_profile": ("accounts:profile", "My profile (profile picture, name, phone, language)", None),
    "two_step": ("accounts:twofactor", "Two-step sign-in", None),
    "integrations": ("accounts:integrations", "Integrations (API keys status)", None),
    "audit_log": ("accounts:audit_log", "Activity (audit) log", None),
    "notifications": ("notifications:inbox", "Notifications", None),
    "notification_settings": ("notifications:preferences", "Notification settings (email/SMS/WhatsApp)", None),
    "subscription": ("billing:home", "Subscription & billing", None),
    "omega": ("ai:home", "Omega's full page", None),
    "import_students": ("ai:import_home", "Import students from a spreadsheet", None),
    "my_data": ("safeguard:my_data", "My data & privacy", None),
    "data_requests": ("safeguard:requests", "Data protection requests", None),
    "bus_trips": ("ops:bus_trips", "Today's bus trips: start a trip, scan parents' bus passes, mark children", None),
    "trip_history": ("ops:trip_history", "Bus trip history (who boarded, dropped off, absent)", None),
    "my_bus_pass": ("familylink:bus_pass", "A parent's bus pass QR code and today's bus status for their children",
                    None),
    "clock_in": ("clocking:me", "Clock in / out: scan the gate QR code; my clocking this month; fix a forgotten "
                 "clock-out", None),
    "gate_kiosk": ("clocking:kiosk", "Gate kiosk: the rotating staff clock-in QR code and student ID card scanning",
                   None),
    "clocking_today": ("clocking:today", "Gate clocking today: staff in, late, not in; students arrived, still in "
                       "school, register mismatches", None),
    "clocking_history": ("clocking:history", "Clocking history: every clock-in/out and student gate scan, CSV",
                         None),
    "clocking_summary": ("clocking:summary", "Staff attendance monthly summary: days present, lates, absences, "
                         "average arrival, hours", None),
    "clock_corrections": ("clocking:corrections", "Clocking corrections waiting for approval", None),
    "clocking_settings": ("clocking:settings", "Clocking settings: resumption/closing time, grace, working days, "
                          "gates, duty elsewhere", None),
    "id_cards": ("clocking:cards", "Student ID cards with gate QR codes: print a class's cards, replace a lost card",
                 None),
}
OPS_MODULES = ("library", "transport", "boarding", "health", "hr", "procurement", "facilities", "security", "clubs",
               "certificates", "complaints")


def resolve(m, page, student="", class_name="", subject=""):
    from .actions import find_class, find_student, find_subject
    from .tools import ToolError
    raw = str(page).strip()
    page = raw.lower().replace(" ", "_").replace("-", "_")
    if raw.startswith("/") or (":" in raw and " " not in raw):
        from . import pages
        path = pages.to_path(m, raw)
        return path, "Opening the page"
    if page in OPS_MODULES:
        return reverse(f"ops:{page}"), f"Opening {page.replace('_', ' ').title()}"
    if page not in PAGES:
        # Any other page of the app, found in the automatic catalogue of every page.
        from . import pages
        hits = pages.find_pages(m, raw, 1)
        if not hits:
            raise ToolError("I couldn't find that page. Use app_guide to look it up.")
        return hits[0]["path"], f"Opening {hits[0]['label'].lower()}"
    name, label, needs = PAGES[page]
    if needs == "student":
        s = find_student(m, student)
        return reverse(name, args=[s.pk]), f"Opening {label.lower()} for {s.full_name}"
    if needs == "class":
        c = find_class(m, class_name)
        return reverse(name, args=[c.pk]), f"Opening {label.lower()}: {c.name}"
    if needs == "class?":
        if class_name:
            c = find_class(m, class_name)
            return reverse(name) + f"?class={c.pk}", f"Opening {c.name}'s timetable"
        return reverse(name), f"Opening {label.lower()}"
    if needs == "subject+class":
        c, subj = find_class(m, class_name), find_subject(m, subject)
        return reverse(name, args=[c.pk, subj.pk]), f"Opening {subj.name} results for {c.name}"
    return reverse(name), f"Opening {label.lower()}"
