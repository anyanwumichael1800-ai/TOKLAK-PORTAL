"""One-click demo school: a realistic Nigerian secondary school filled with
students, staff, parents, attendance, results, fees, events, transport,
library, boarding, health, clubs, store stock and gate clocking, so every
screen looks alive in a sales meeting.

Demo schools are flagged `is_demo`: they never send real email, SMS, WhatsApp
or push messages (see notifications.services.notify and accounts.invites)."""
import datetime
import random
import secrets
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from apps.accounts import services as acc
from apps.accounts.models import Membership, Role, User
from apps.core import audit

from .models import DemoLogin

FIRST = ["Chidinma", "Emeka", "Tobi", "Zainab", "Ifeoma", "Musa", "Adaeze", "Tunde", "Halima", "Obinna", "Funke",
         "Ibrahim", "Ngozi", "Segun", "Aisha", "Kelechi", "Yetunde", "Chukwudi", "Bisi", "Uche", "Amina", "Femi",
         "Nneka", "Sani", "Temitope", "Ebuka", "Khadija", "Dapo", "Chiamaka", "Yusuf"]
LAST = ["Okafor", "Adeyemi", "Bello", "Eze", "Abubakar", "Ogunleye", "Nwosu", "Balogun", "Danjuma", "Okeke",
        "Afolabi", "Musa", "Chukwu", "Ibrahim", "Oyelaran", "Obi", "Lawal", "Nnamdi", "Akande", "Yakubu"]
CLASSES = ["JSS 1A", "JSS 2A", "JSS 3A", "SS 1A", "SS 2A", "SS 3A"]
SUBJECTS = ["Mathematics", "English Language", "Basic Science", "Civic Education", "Computer Studies",
            "Igbo Language"]
STAFF = [  # (role key, label, first, last)
    ("head_admin", "Head Admin", "Grace", "Okonkwo"),
    ("principal", "Principal", "Samuel", "Adebayo"),
    ("teacher", "Teacher", "Ada", "Eze"),
    ("teacher", "Teacher", "Bayo", "Lawal"),
    ("teacher", "Teacher", "Fatima", "Sule"),
    ("teacher", "Teacher", "Peter", "Okoro"),
    ("accountant", "Accountant", "Joy", "Nwachukwu"),
    ("librarian", "Librarian", "Mary", "Ajayi"),
    ("nurse", "School Nurse", "Esther", "Udo"),
    ("driver", "Bus Driver", "Kunle", "Oladipo"),
    ("security_officer", "Security Officer", "Garba", "Haruna"),
]


class DemoError(Exception):
    pass


def _school_days(today, count):
    days, d = [], today
    while len(days) < count:
        if d.weekday() < 5:
            days.append(d)
        d -= datetime.timedelta(days=1)
    return list(reversed(days))


def _user(email, first, last, password):
    return User.objects.create_user(email=email, password=password, full_name=f"{first} {last}")


@transaction.atomic
def create_demo_school(*, owner, name="Bright Future Academy (Demo)", request=None):
    """Build a demo school. Returns (school, password). The password is shown once."""
    from apps.academics import services as ac
    from apps.attendance import services as att
    from apps.familylink import services as fam
    from apps.finance import services as fin
    from apps.results import services as rs
    from apps.students import services as stu

    rnd = random.Random()
    password = "Demo-" + secrets.token_urlsafe(9)
    tag = secrets.token_hex(3)
    today = timezone.localdate()
    D = datetime.timedelta

    def email(slug):
        return f"demo-{tag}-{slug}@demo.toklak.ng"

    # People and the school --------------------------------------------------------------------
    head = _user(email("head"), "Grace", "Okonkwo", password)
    school = acc.provision_school(name=name, head_user=head, motto="Knowledge, Character, Service",
                                  address="14 Allen Avenue, Ikeja, Lagos", state="Lagos")
    school.is_demo = True
    school.save(update_fields=["is_demo"])
    hm = Membership.objects.get(user=head, school=school)
    staff = {"head_admin": [head]}
    DemoLogin.objects.create(school=school, user=head, role_label="Head Admin", sort=0)
    for i, (key, label, first, last) in enumerate(STAFF[1:], start=1):
        u = _user(email(f"{key}{i}"), first, last, password)
        acc._add_membership(u, school, key)
        staff.setdefault(key, []).append(u)
        if key != "teacher" or len(staff["teacher"]) == 1:
            DemoLogin.objects.create(school=school, user=u, role_label=label, sort=i)
    teachers = staff["teacher"]

    # Academic year, classes, subjects --------------------------------------------------------
    year = ac.create_year(school=school, name=f"{today.year}/{today.year + 1}", start_date=today - D(75),
                          end_date=today + D(240), make_current=True)
    term = ac.create_term(year=year, name="First Term", order=1, start_date=today - D(70), end_date=today + D(30),
                          make_current=True)
    classes = []
    for i, cname in enumerate(CLASSES):
        classes.append(ac.save_class(school=school, data={"name": cname, "class_teacher": teachers[i % len(teachers)],
                                                           "level_order": i + 1}))
    subjects = [ac.create_subject(school=school, name=n) for n in SUBJECTS]
    for c in classes:
        for j, s in enumerate(subjects):
            ac.assign_subject(school_class=c, subject=s, teacher=teachers[j % len(teachers)])

    # Students and parents ----------------------------------------------------------------------
    students = {c.pk: [] for c in classes}
    parents_made = 0
    for c in classes:
        for k in range(10):
            first, last = rnd.choice(FIRST), rnd.choice(LAST)
            st = stu.register_student(school=school, data={"first_name": first, "last_name": last,
                                                           "gender": rnd.choice(["female", "male"]),
                                                           "date_of_birth": today - D(365 * (10 + c.level_order) + rnd.randint(0, 300))})
            ac.enroll(student=st, school_class=c, year=year)
            students[c.pk].append(st)
            pname = f"{rnd.choice(['Mrs', 'Mr'])} {rnd.choice(FIRST)} {last}"
            phone = f"080{rnd.randint(10000000, 99999999)}"
            g, _ = fam.find_or_create_guardian(school=school, full_name=pname, phone=phone)
            fam.link_guardian(student=st, guardian=g, relationship=rnd.choice(["mother", "father"]), is_primary=True)
            fam.verify_guardian(guardian=g, method="in_person_id")
            if parents_made < 2:  # two parent logins to show FamilyLink
                pu = _user(email(f"parent{parents_made + 1}"), pname.split()[1], last, password)
                inv = acc.create_invitation(actor_membership=hm, role=Role.objects.get(school=school, key="parent"),
                                            guardian=g, phone=phone)
                acc.accept_invitation(pu, inv)
                DemoLogin.objects.create(school=school, user=pu, role_label="Parent", sort=20 + parents_made)
                parents_made += 1
    first_student = students[classes[0].pk][0]
    su = _user(email("student1"), first_student.first_name, first_student.last_name, password)
    inv = acc.create_invitation(actor_membership=hm, role=Role.objects.get(school=school, key="student"),
                                student=first_student, phone="08000000000")
    acc.accept_invitation(su, inv)
    DemoLogin.objects.create(school=school, user=su, role_label="Student", sort=30)

    # Attendance: the last 10 school days -------------------------------------------------------
    for day in _school_days(today, 10):
        for c in classes:
            marks = {}
            for st in students[c.pk]:
                r = rnd.random()
                status = "absent" if r < 0.06 else "late" if r < 0.12 else "present"
                marks[st.pk] = (status, "")
            att.save_register(membership=hm, school_class=c, day=day, marks=marks)

    # Results: scores in every subject; JSS 1A published --------------------------------------
    rs.create_scheme(school=school, name="WAEC-style (A1–F9)", bands=rs.WAEC_STYLE)
    for n, mx in (("1st CA", 20), ("2nd CA", 20), ("Exam", 60)):
        rs.add_component(term=term, name=n, max_score=Decimal(mx))
    comps = list(term.components.all())
    for c in classes[:3]:
        for s in subjects:
            sheet = rs.get_sheet(school_class=c, subject=s, term=term)
            rs.save_scores(membership=hm, sheet=sheet, entries={
                (st.pk, comp.pk): rnd.randint(int(float(comp.max_score) * 0.35), int(comp.max_score))
                for st in students[c.pk] for comp in comps})
            rs.submit(membership=hm, sheet=sheet)
            rs.approve(membership=hm, sheet=sheet)
    rs.publish_class(membership=hm, school_class=classes[0], term=term)

    # Fees: invoices for everyone, most partly or fully paid -----------------------------------
    fin.add_fee_item(membership=hm, term=term, name="Tuition", amount_kobo=15000000)
    fin.add_fee_item(membership=hm, term=term, name="Development levy", amount_kobo=2500000)
    fin.add_fee_item(membership=hm, term=term, name="Books and stationery", amount_kobo=1800000)
    fin.generate_invoices(membership=hm, term=term)
    from apps.finance.models import Invoice
    for n, inv in enumerate(Invoice.objects.filter(school=school)):
        r = rnd.random()
        if r < 0.55:
            amount = inv.balance_kobo
        elif r < 0.8:
            amount = inv.balance_kobo // 2
        else:
            continue
        fin.record_payment(membership=hm, invoice=inv, amount_kobo=amount,
                           method=rnd.choice(["transfer", "pos", "cash"]), reference=f"DEMO-{n:04d}")
    for cat, desc, amt in (("salaries", "October staff salaries", 420000000), ("utilities", "Diesel for generator", 18500000),
                           ("supplies", "Chalk, markers and printing paper", 6200000),
                           ("maintenance", "Classroom ceiling fan repairs", 4500000)):
        fin.record_expense(membership=hm, category=cat, description=desc, amount_kobo=amt, spent_on=today - D(rnd.randint(1, 20)))

    _fill_other_modules(school, head, staff, classes, students, today, rnd)
    audit.record("growth.demo_created", request=request, school=school, target=school,
                 summary=f"Demo school created by {owner.email}")
    return school, password


def _fill_other_modules(school, head, staff, classes, students, today, rnd):
    """Events, announcements, library, transport, boarding, health, clubs, store, gate clocking."""
    from apps.clocking.models import Gate, StaffClock, StudentGateLog
    from apps.connect.models import Announcement
    from apps.events.models import Event
    from apps.ops import models as ops
    from apps.store.models import Product, Variant

    D = datetime.timedelta
    now = timezone.now()
    all_students = [s for lst in students.values() for s in lst]
    for title, cat, days in (("Mid-term break", "holiday", 9), ("PTA meeting", "pta", 4),
                             ("Inter-house sports", "sports", 16), ("First term examinations", "exam", 22)):
        Event.objects.create(school=school, title=title, category=cat, starts_on=today + D(days),
                             audience="everyone", created_by=head, location="School hall")
    for title, body in (("Welcome back!", "We're glad to welcome all students and parents to the new term."),
                        ("Inter-house sports", "Sports day is in two weeks. Students should come in their house colours.")):
        Announcement.objects.create(school=school, title=title, body=body, audience="everyone", author=head,
                                    sent_at=now - D(days=rnd.randint(1, 10)))
    for title, author, cat, copies in (("Things Fall Apart", "Chinua Achebe", "Literature", 6),
                                       ("New General Mathematics JSS 1", "M. F. Macrae", "Mathematics", 12),
                                       ("Basic Science for JSS", "STAN", "Science", 8),
                                       ("Half of a Yellow Sun", "Chimamanda Ngozi Adichie", "Literature", 4)):
        ops.Book.objects.create(school=school, title=title, author=author, category=cat, copies=copies)
    driver = staff.get("driver", [None])[0]
    bus = ops.Vehicle.objects.create(school=school, name="School bus 1", plate_number="LND-482-KJ", capacity=32,
                                     driver_name=driver.full_name if driver else "", driver_phone="08030000001")
    ops.Route.objects.create(school=school, name="Ikeja – Ojodu", vehicle=bus,
                             stops="Ikeja Along\nOmole Phase 1\nOjodu Berger\nSchool gate")
    house = ops.House.objects.create(school=school, name="Unity House", gender="mixed")
    for r in ("Room 1", "Room 2", "Room 3"):
        ops.Room.objects.create(school=school, house=house, name=r, beds=6)
    for name, kind in (("Football", "sport"), ("Debate society", "society"), ("Coding club", "club")):
        ops.Club.objects.create(school=school, name=name, kind=kind, meets="Wednesdays, 2pm")
    nurse = staff.get("nurse", [None])[0]
    for st in rnd.sample(all_students, 3):
        ops.ClinicVisit.objects.create(school=school, student=st, visited_at=now - D(days=rnd.randint(0, 7)),
                                       complaint=rnd.choice(["Headache", "Stomach ache", "Mild fever"]),
                                       action_taken="Rested and given water", recorded_by=nurse)
    ops.Visitor.objects.create(school=school, name="Mr Chuks Obi", purpose="Meeting with the principal",
                               checked_in_at=now - D(hours=2), recorded_by=staff.get("security_officer", [None])[0])
    ops.MaintenanceTicket.objects.create(school=school, title="Leaking roof in JSS 2A", location="JSS 2A classroom",
                                         priority="urgent", reported_by=head)
    for name, cat, price, sizes in (("School uniform", "uniform", 850000, ["Size 8", "Size 10", "Size 12"]),
                                    ("Exercise books (pack of 10)", "stationery", 300000, ["Standard"]),
                                    ("Sports T-shirt", "uniform", 450000, ["S", "M", "L"])):
        p = Product.objects.create(school=school, name=name, category=cat, price_kobo=price)
        for i, size in enumerate(sizes):
            Variant.objects.create(school=school, product=p, label=size, sku=f"D{p.pk}-{i}",
                                   stock=rnd.randint(4, 40), reorder_level=5)
    gate = Gate.objects.create(school=school, name="Main gate")
    for users in staff.values():
        for u in users:
            if rnd.random() < 0.85:
                arrive = timezone.make_aware(datetime.datetime.combine(today, datetime.time(7, rnd.randint(5, 59))))
                StaffClock.objects.create(school=school, user=u, date=today, in_at=arrive, in_gate=gate, in_method="scan")
    for st in all_students:
        if rnd.random() < 0.9:
            arrive = timezone.make_aware(datetime.datetime.combine(today, datetime.time(7, rnd.randint(10, 59))))
            StudentGateLog.objects.create(school=school, student=st, date=today, arrived_at=arrive, in_gate=gate,
                                          in_method="card")


@transaction.atomic
def delete_demo_school(*, school, request=None):
    if not school.is_demo:
        raise DemoError("Only demo schools can be deleted here.")
    user_ids = list(DemoLogin.objects.filter(school=school).values_list("user_id", flat=True))
    user_ids += list(Membership.objects.filter(school=school, user__email__endswith="@demo.toklak.ng")
                     .values_list("user_id", flat=True))
    audit.record("growth.demo_deleted", request=request, school=None, target=None,
                 summary=f"Demo school '{school.name}' deleted")
    _delete_school_rows(school)
    User.objects.filter(pk__in=set(user_ids), email__endswith="@demo.toklak.ng").delete()


def _delete_school_rows(school):
    """Delete a demo school with everything in it. Many records are PROTECTed (a fee
    invoice can't vanish while its payments exist), so clear the blocking rows first,
    refusing outright if any of them belongs to a different school."""
    from django.db import transaction
    from django.db.models.deletion import ProtectedError, RestrictedError
    with transaction.atomic():
        for _ in range(40):
            try:
                with transaction.atomic():
                    school.delete()
                return
            except (ProtectedError, RestrictedError) as exc:
                blockers = list(exc.protected_objects if isinstance(exc, ProtectedError) else exc.restricted_objects)
                for obj in blockers:
                    owner = getattr(obj, "school_id", school.pk)
                    if owner not in (school.pk, None):
                        raise DemoError("A record from another school is linked to this demo; not deleting.")
                for obj in blockers:
                    try:
                        with transaction.atomic():
                            obj.delete()
                    except (ProtectedError, RestrictedError):
                        pass  # removed on a later pass, once what blocks it is gone
        raise DemoError("Could not delete the demo school; please try again.")
