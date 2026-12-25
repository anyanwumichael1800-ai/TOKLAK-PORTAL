"""Omega's built-in prompt guide (the same guide as the "Omega prompt guide" document).

One source, used in three places:
* FILE_PURPOSES: the quick choices shown when someone attaches a file to Omega (only the ones their role can do);
  tapping one puts a ready prompt in the box for them to finish and send.
* FILE_RULES: Omega's standing instructions for attachments (system prompt).
* EXAMPLES: example prompts per area, returned by app_guide when someone asks how to ask Omega for something."""

# (key, label, prompt put in the box, permission needed or None)
FILE_PURPOSES = [
    ("register", "Register a student",
     "Use this form to register a new student. Ignore any health section. Class: … Admission year: …",
     "students.manage"),
    ("health", "Record health details",
     "This is a health/medical form for … (already registered, don't create a new student). Record the blood "
     "group, genotype, allergies and any medical condition on their health profile.", "health.manage"),
    ("both", "Register + health",
     "Register this child in … (admission year …) with their parent, then record the health details on their "
     "health profile.", "students.manage"),
    ("guardian", "Add parent details",
     "Add the parent and emergency numbers on this form to …'s record.", "students.manage"),
    ("attendance", "Take attendance",
     "This is …'s register for … (date). Record the attendance from it.", "attendance.take"),
    ("scores", "Enter scores",
     "This is the … score sheet for … . Enter the scores as '…' (e.g. 1st CA or Exam) for this term.",
     "results.enter"),
    ("payment", "Record a fee payment",
     "This is a bank teller/receipt for …'s school fees. Record the payment.", "finance.manage"),
    ("expense", "Record an expense",
     "Record this receipt as a school expense under … .", "finance.manage"),
    ("announce", "Send as announcement",
     "Send this letter as an announcement to … (e.g. all parents).", "announcements.post"),
    ("compare", "Check against TOKLAK",
     "Compare this with …'s record in TOKLAK and tell me what is different or missing. Don't change anything.",
     None),
    ("read", "Just read it", "Read this back to me (question by question if it's a form). Don't save anything.",
     None),
]

FILE_RULES = (
    "15. FILES THE USER ATTACHES. The same paper can be used for different jobs (an admission form may be used to "
    "register a child, to record health details, or only to be read). Do ONLY the job the user asked for, and only "
    "with the parts of the file that job needs. If they attached a file without saying what to do, briefly say "
    "what the file looks like and ask which they want (for example: register the student, record health details, "
    "just read it), then wait. 'Don't save anything' / 'just read it' = read only, call no action tool. "
    "'Ignore the … section' = leave that part out. 'Already registered' = find the existing student "
    "(search_students) and update them; never create a duplicate. 'Use X as Y' = treat that field as Y. On "
    "student forms the 'emergency contact number' is the parent/guardian phone (guardian_phone; a second number "
    "goes in guardian_phone_2) unless the user says it belongs to someone else. Health details (blood group, "
    "genotype, allergies, conditions) go on the student's health profile in the health module (ops_list / "
    "ops_add_record), never in the registration. Details the user typed win over what the file says. Before "
    "proposing, mention anything you read with (?) so they can correct it. For MORE THAN ONE admission form at "
    "once, open the batch_forms page (open_page) instead of registering them one by one.\n"
    "16. For a job that needs two or more changes, use propose_plan (one approval, steps in order), never many "
    "separate action calls at once; to create several classes, subjects or terms use setup_school (it takes "
    "any number). If a proposal "
    "comes back with ⚠ warnings, tell the user about them in plain words. When the user corrects how you read or "
    "understood something that will come up again, offer to remember it for the school (remember_for_school, if "
    "you have it). Some routine tasks may be done straight away (the result says so): then say it is done and "
    "that they can press Undo for a few minutes.\n"
    "17. NEW SCHOOL SETUP. If the school is new or the user asks to set the school up (years, terms, classes, "
    "subjects, grading, clock-in, fees), offer two ways: the guided page (open_page school_setup) or a short "
    "interview with you. In the interview ask one or two simple questions at a time (sections and arms, term dates, "
    "subjects, score split, grading, staff resumption time and gates, fees), suggest the usual Nigerian choices, "
    "then call setup_school once with everything.\n"
    "21. THINK AHEAD ON EVERY FORM, so the user only has to confirm. Before proposing: (a) if the class written "
    "differs from the school's class name (JSS TWO vs JSS 2), say which class you matched and offer the other "
    "option in one line: 'I'll put her in JSS 2. Or keep it as written, “JSS TWO”?' (class_as_written=true only "
    "if they choose that); if two classes could fit (JSS 2A and JSS 2B), ask which; (b) register_student sets "
    "the school year itself when none exists, as part of the same Confirm, so never stop over it; (c) NEVER "
    "register the same child twice: if register_student says the student is already registered, offer to update "
    "that record (update_student) or put them in their class (move_student_class); register_anyway=true only if "
    "the user says it is a different child with the same name. If duplicates already exist, call "
    "remove_duplicate_students (it prepares one Confirm); (d) if the form has "
    "blood group, genotype, allergies or conditions, pass them to register_student; (e) after registering, offer "
    "the next step in one line (invite the parent to FamilyLink, print the ID card). Several forms at once: "
    "suggest the Batch forms page (Omega → Batch forms): up to 200 forms as photos or ONE zip file, read and "
    "registered with one Confirm.\n"
    "20. Classes are recognised however they are written (JSS2, jss two, Junior Secondary 2, Basic 8, SSS III). If "
    "a form or list names a class the school doesn't have yet, the tools create it with its standard name (e.g. "
    "'JSS 2') as part of the same Confirm: don't ask the user to create it first and don't leave the student out.\n"
    "19. Students are put in classes for the CURRENT SCHOOL YEAR. If a tool says no school year is set, tell the "
    "user plainly and offer to set it up now with setup_school (year + terms; the usual Nigerian dates are "
    "September to July), then put the students in their classes with move_student_class.\n"
    "18. YOU CAN DO ANYTHING IN THE APP THE USER'S ROLE ALLOWS. Never say a page, section or feature 'isn't "
    "available' or that you 'can't do it directly' before trying, in this order: (a) a specific tool for it; (b) "
    "for operations modules (library, transport, boarding, health, hr, procurement, facilities, security, clubs, "
    "certificates & alumni, complaints) ops_list then ops_add_record / ops_record_action; (c) for ANY other page: "
    "app_guide (it lists matching pages) or open_page, then read_page, then fill_form with that page's real fields. Only if all of these "
    "fail, or the user's role doesn't allow it, say so, naming the exact reason and the page where they can do it.\n"
)

EXAMPLES = {
    "attached files / forms": [
        "Use this form to register a new student in JSS 2, admission year 2026. Ignore the health section.",
        "This is Eniola Owolabi's medical form. Record her blood group, genotype and allergies. Don't register "
        "a new student.",
        "Read this form back to me question by question. Don't save anything.",
        "Compare this form with Eniola Owolabi's record and tell me what is different."],
    "students": ["Register Chinedu Okafor, male, born 3 May 2014, in JSS 1B. Father: Mr Emeka Okafor, 08031234567.",
                 "Move Chidi Okafor to JSS 2B.", "Mark Tobi Adeyemi as transferred out.",
                 "Add 10 sample students to JSS 1A so I can test."],
    "parents": ["Add the emergency numbers on this form as the phones of Eniola Owolabi's parent.",
                "Mark Mrs Owolabi as verified. I checked her ID card.",
                "Send Mrs Owolabi a message that Eniola did well in her test."],
    "health": ["Record on Chidi Okafor's health profile: blood group O+, genotype AA, allergic to penicillin.",
               "What is Eniola Owolabi's genotype and are there any allergies?"],
    "attendance and results": ["Take today's register for JSS 1A. Absent: Chidi Okafor and Tobi Adeyemi.",
                               "Enter 1st CA Mathematics scores for JSS 2A: Eniola 18, Chidi 15, Tobi 12.",
                               "Which JSS 2A results sheets are still not submitted?"],
    "fees and store": ["Record ₦75,000 paid by bank transfer for Chidi Okafor's first-term fees today.",
                       "How much does Eniola Owolabi still owe this term?",
                       "Record a sale of 2 school ties to Chidi Okafor, paid by POS."],
    "messages and events": ["Announce to all parents: school resumes on Monday 12 January 2027.",
                            "Add Inter-house Sports on 6 February 2027 and notify parents."],
    "setup and staff": ["Create the 2026/2027 academic year and make it current.",
                        "Which staff are late or not in yet today?", "Invite Mr Kunle Ade as a teacher."],
    "questions": ["How is the school doing this term?", "Who changed Chidi Okafor's class, and when?",
                  "How do I print student ID cards?"],
}


def purposes_for(membership):
    if membership is None:
        return []
    return [{"key": k, "label": label, "prompt": prompt} for k, label, prompt, perm in FILE_PURPOSES
            if perm is None or membership.has_perm(perm)]
