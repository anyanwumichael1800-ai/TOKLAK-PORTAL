"""Helping new people find their way: Omega's welcome, the guided tour, page tips, the help page, and
'New in TOKLAK' cards after updates. Everything is filtered by what the person's role may do."""
from django.urls import reverse
from django.utils import timezone

# ------------------------------------------------------------------ "New in TOKLAK" (newest first)
# Add an entry here with each release. People who joined after it never see it.
RELEASES = [
    {"id": "2026-12-omega", "title": "New in TOKLAK: Omega can do much more",
     "items": [
         ("Set up a new school in one go with Omega", "ai:school_setup", "school.settings"),
         ("Register many students at once from photos of admission forms", "ai:batch", "students.manage"),
         ("A morning briefing on your dashboard: what needs attention today", "ai:briefing", None),
         ("Undo: a ↶ button for a few minutes after Omega does something", None, "ai_workspace.view"),
         ("Teach Omega your school's rules in Omega settings", "ai:settings", "school.settings"),
         ("Omega now warns you about possible duplicates and wrong phone numbers", None, "students.manage"),
         ("Attach a photo and Omega asks what to do with it", None, "ai_workspace.view"),
     ]},
]


def latest_release():
    return RELEASES[0]["id"] if RELEASES else ""


# ------------------------------------------------------------------ page tips: namespace -> ideas
# (label, prompt for Omega, permission or None)
PAGE_TIPS = {
    "students": [("Register from photos of admission forms", "", "students.manage", "ai:batch"),
                 ("Find a student", "Find the student named ", None, ""),
                 ("Who has no parent linked?", "Which students have no parent or guardian linked?",
                  "students.manage", "")],
    "attendance": [("Take today's register by voice", "Take today's register for my class. Absent: ",
                    "attendance.take", ""),
                   ("Who is absent today?", "Who is absent today?", None, ""),
                   ("Read a register photo", "", "attendance.take", "")],
    "results": [("Enter scores from a photo", "This is a score sheet. Enter the scores as ", "results.enter", ""),
                ("What's still missing?", "Which results sheets still have missing scores?", None, ""),
                ("Results waiting for approval", "Which results sheets are waiting for approval?", "results.approve",
                 "")],
    "finance": [("Record a payment from a teller photo", "This is a bank teller. Record the payment for ",
                 "finance.manage", ""),
                ("Who owes the most?", "Which students owe the most this term?", "finance.manage", ""),
                ("Collected this term", "How much school fees have we collected this term?", "finance.manage", "")],
    "academics": [("Set up classes and subjects with Omega", "", "school.settings", "ai:school_setup"),
                  ("Create a new term", "Create the next term and make it current. Dates: ", "academics.manage",
                   "")],
    "clocking": [("Who is late today?", "Which staff are late or not in yet today?", "clocking.view", ""),
                 ("Print student ID cards", "Open the student ID cards page.", "clocking.manage", "")],
    "events": [("Add an event", "Add an event: ", "events.manage", ""),
               ("What's coming up?", "What events do we have in the next 30 days?", None, "")],
    "announcements": [("Write an announcement", "Write an announcement to all parents about ",
                       "announcements.post", "")],
    "connect": [("Message a parent", "Send a message to the parent of ", None, "")],
    "lessonnotes": [("Write a lesson note", "Write a lesson note for ", None, "")],
    "homework": [("Set homework", "Set homework for ", "homework.set", "")],
    "cbt": [("Make a test with Omega", "Write 20 multiple-choice questions on ", None, "")],
    "store": [("What's running low?", "Which Campus Store items are running low?", "store.manage", "")],
    "health": [("Record from a medical form", "This is a medical form for (already registered). Record the "
                                              "health details on their health profile.", "health.manage", "")],
    "dashboard": [("How is the school doing?", "How is the school doing this term?", None, ""),
                  ("What can Omega do?", "", None, "ai:help")],
    "earlywarning": [("Who needs help most?", "Which students on the early-warning list need help most?", None, "")],
}

# help page areas -> permission needed to show the area (None = everyone with Omega)
HELP_AREA_PERMS = {
    "attached files / forms": None, "students": "students.manage", "parents": "students.manage",
    "health": "health.manage", "attendance and results": None, "fees and store": "finance.manage",
    "messages and events": None, "setup and staff": "academics.manage", "questions": None,
}


def _ok(m, perm):
    return perm is None or (m is not None and m.has_perm(perm))


def state_for(m, create=False):
    from .models import OnboardingState
    if m is None:
        return None
    st = OnboardingState.objects.filter(school=m.school, user=m.user).first()
    if st is None and create:
        st = OnboardingState.objects.create(school=m.school, user=m.user)
    return st


def role_kind(m):
    from apps.connect.services import is_staff_member
    if m.is_head or m.has_perm("school.settings"):
        return "head"
    if not is_staff_member(m):
        return "parent"
    if m.has_perm("finance.manage"):
        return "bursar"
    if m.has_perm("clocking.gate") and not m.has_perm("attendance.take"):
        return "gate"
    if m.has_perm("attendance.take") or m.has_perm("results.enter"):
        return "teacher"
    return "staff"


def welcome(m, ai_on):
    """The first-login card: a greeting for this person's role and 2-3 next steps (links or Omega prompts)."""
    kind = role_kind(m)
    first = (m.user.full_name or "").split(" ")[0]
    b = []
    if kind == "head":
        from apps.growth.setup import progress
        p = progress(m.school)
        text = ("I'm Omega, your school assistant. "
                + ("Your school isn't fully set up yet. I can do it with you in about 15 minutes."
                   if p["done"] < p["total"] else "Your school is set up. Here's what I can do for you."))
        b.append(("Set up my school", reverse("ai:school_setup"), ""))
        b.append(("Register students from form photos", reverse("ai:batch"), ""))
    elif kind == "teacher":
        text = "I'm Omega. I can take your register, enter scores from a photo of your score sheet, and write lesson notes."
        b += [("Take today's register", "", "Take today's register for my class. Absent: "),
              ("Enter scores from a photo", "", "This is my score sheet. Enter the scores as "),
              ("Write a lesson note", "", "Write a lesson note for ")]
    elif kind == "bursar":
        text = "I'm Omega. I can record payments from teller photos and tell you who owes what."
        b += [("Record a payment", "", "This is a bank teller. Record the payment for "),
              ("Who owes the most?", "", "Which students owe the most this term?"),
              ("Collected this term", "", "How much school fees have we collected this term?")]
    elif kind == "gate":
        text = "Welcome! Open the gate kiosk to clock staff in and scan students' ID cards."
        b.append(("Open the gate kiosk", reverse("clocking:kiosk"), ""))
    elif kind == "parent":
        text = "Welcome! Here you can follow your child's attendance, results, homework and school news."
        b += [("How is my child doing?", "", "How is my child doing this term?"),
              ("Any homework?", "", "Does my child have homework due?")]
    else:
        text = "I'm Omega, your school assistant. Ask me anything about your work here, or ask how to do something."
        b.append(("What can Omega do?", reverse("ai:help"), ""))
    if not ai_on:
        b = [x for x in b if x[1]]
        if kind != "gate":
            text = "Welcome to TOKLAK PORTALS! Use the menu on the left to find your pages."
    b = [{"label": lbl, "url": url, "prompt": prompt} for lbl, url, prompt in b][:3]
    return {"title": f"Welcome{', ' + first if first else ''}! 👋", "text": text, "buttons": b, "kind": kind}


def page_tips(m, namespace):
    out = []
    for label, prompt, perm, url_name in PAGE_TIPS.get(namespace or "", []):
        if not _ok(m, perm):
            continue
        out.append({"label": label, "prompt": prompt or ("" if url_name else label),
                    "url": reverse(url_name) if url_name else ""})
    return out[:3]


def whats_new(m, st):
    rel = RELEASES[0] if RELEASES else None
    if rel is None or st is None or st.seen_release == rel["id"]:
        return None
    items = []
    for text, url_name, perm in rel["items"]:
        if _ok(m, perm):
            items.append({"text": text, "url": reverse(url_name) if url_name else ""})
    return {"id": rel["id"], "title": rel["title"], "items": items[:6]} if items else None


def context(request):
    """Template context for every app page (called from the navigation context processor)."""
    m = getattr(request, "membership", None)
    if m is None or request.resolver_match is None:
        return {}
    ns = request.resolver_match.namespace
    if ns in ("ai",) and request.resolver_match.url_name in ("school_setup",):
        return {}
    from .control import settings_for  # noqa: F401  (keeps import errors visible early)
    ai_on = m.has_perm("ai_workspace.view")
    st = state_for(m)
    ctx = {"onboarding_ai": ai_on}
    if st is None or st.welcomed_at is None:
        ctx["onboarding_welcome"] = welcome(m, ai_on)
        return ctx
    if not st.tips_hidden and ai_on:
        ctx["onboarding_tips"] = page_tips(m, ns)
    ctx["onboarding_new"] = whats_new(m, st)
    return ctx


def mark(m, what):
    st = state_for(m, create=True)
    now = timezone.now()
    if what == "welcomed":
        st.welcomed_at = now
        st.seen_release = st.seen_release or latest_release()  # new people don't need old news
    elif what == "tour_done":
        st.tour_done_at = now
        st.welcomed_at = st.welcomed_at or now
    elif what == "hide_tips":
        st.tips_hidden = True
    elif what == "show_tips":
        st.tips_hidden = False
    elif what == "seen_release":
        st.seen_release = latest_release()
    else:
        raise ValueError("unknown")
    st.save()
    return st


def help_areas(m):
    from .prompts import EXAMPLES
    return [(area, prompts) for area, prompts in EXAMPLES.items() if _ok(m, HELP_AREA_PERMS.get(area))]
