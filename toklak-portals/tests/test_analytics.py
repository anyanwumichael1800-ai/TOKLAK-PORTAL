"""Analytics: SVG chart renderers, chart-bearing datasets, insights, the Analytics overview and the
dashboard's "School at a glance" — including who must NOT see school-wide money."""
import datetime
import re
import xml.etree.ElementTree as ET
from decimal import Decimal

from django.core.cache import cache
from django.db import connection
from django.test import SimpleTestCase, TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.academics import services as ac
from apps.accounts import services as acc
from apps.accounts.models import Membership, Role, User
from apps.attendance import services as at
from apps.familylink import services as fam
from apps.finance import services as fin
from apps.finance.models import Invoice, Payment
from apps.reports import charts
from apps.reports import services as rep
from apps.results import services as rs
from apps.store import services as store
from apps.store.models import Sale
from apps.students import services as stu

PW = "Str0ng-Passw0rd!"
TODAY = timezone.localdate()
D = datetime.timedelta
SVG_NS = "{http://www.w3.org/2000/svg}"


def main(resp):
    """Only the page's own content (the sidebar has a ₦ icon for the Finance menu item)."""
    html = resp.content.decode()
    return html[html.index('<main class="content">'):html.index("</main>")]


def svgs(html):
    """Parse every <svg> in the markup (fails the test if any is malformed)."""
    found = re.findall(r"<svg\b.*?</svg>", str(html), flags=re.S)
    return [ET.fromstring(s) for s in found]


class ChartRendererTests(SimpleTestCase):
    def assertChart(self, html, n_svgs=1):
        trees = svgs(html)
        self.assertEqual(len(trees), n_svgs, html)
        root = trees[0]
        self.assertEqual(root.get("role"), "img")
        self.assertTrue(root.get("aria-label"))
        self.assertIn("viewBox", root.attrib)
        self.assertIsNotNone(root.find(f"{SVG_NS}title"))
        self.assertIsNotNone(root.find(f"{SVG_NS}desc"))
        return root

    def assertEmpty(self, html):
        self.assertIn("chart-empty", html)
        self.assertIn("No data", html)
        self.assertNotIn("chart-svg", html)
        svgs(html)  # the little icon is still valid markup

    def test_formatting(self):
        self.assertEqual(charts.fmt(1_200_000, "money"), "₦1.2M")
        self.assertEqual(charts.fmt(350_000, "money"), "₦350k")
        self.assertEqual(charts.fmt(850, "money"), "₦850")
        self.assertEqual(charts.fmt(-2_500_000, "money"), "-₦2.5M")
        self.assertEqual(charts.fmt(2_400_000, "money", short=False), "₦2,400,000")
        self.assertEqual(charts.fmt(64, "pct"), "64%")
        self.assertEqual(charts.fmt(48.5, "pct"), "48.5%")
        self.assertEqual(charts.fmt("—"), "—")
        self.assertEqual(charts.fmt(Decimal("12.0")), "12")

    def test_ticks_and_bins(self):
        self.assertEqual(charts.nice_ticks(0, 95), [0, 25, 50, 75, 100])
        t = charts.nice_ticks(-30, 70)
        self.assertLessEqual(t[0], -30)
        self.assertGreaterEqual(t[-1], 70)
        self.assertIn(0, t)
        self.assertEqual(charts.nice_ticks(0, 0), [0, 0.25, 0.5, 0.75, 1])
        labels, counts = charts.bins([0, 9.9, 10, 55, 100, 100, None, "x"], [0, 10, 50, 100])
        self.assertEqual(labels, ["0–9", "10–49", "50–100"])
        self.assertEqual(counts, [2, 1, 3])

    def test_empty_states(self):
        self.assertEmpty(charts.line([], []))
        self.assertEmpty(charts.line(["Jan"], [("A", [None])]))
        self.assertEmpty(charts.bar([], []))
        self.assertEmpty(charts.hbar(["a"], [None]))
        self.assertEmpty(charts.stacked(["a"], [("x", [0])]))
        self.assertEmpty(charts.grouped([], []))
        self.assertEmpty(charts.histogram([], []))
        self.assertEmpty(charts.donut(["a", "b"], [0, 0]))
        self.assertEqual(charts.sparkline([]), "")
        self.assertEqual(charts.from_dataset(None), "")
        self.assertEqual(charts.from_dataset({"rows": []}), "")
        self.assertEmpty(charts.from_dataset({"title": "T", "columns": ["a", "b"], "rows": [],
                                              "chart": {"type": "bar"}}))
        self.assertEmpty(charts.from_dataset({"title": "T", "columns": ["a", "b"], "rows": [["x", 0]],
                                              "chart": {"type": "line"}}))

    def test_one_point(self):
        root = self.assertChart(charts.line(["Nov"], [("Fees", [2_400_000])], kind="money", title="Fees"))
        self.assertIn("₦2,400,000", root.get("aria-label"))
        self.assertChart(charts.bar(["JSS 1"], [80], kind="pct"))
        self.assertChart(charts.hbar(["Maths"], [48], kind="pct"))
        self.assertChart(charts.stacked(["JSS 1"], [("Paid", [5]), ("Owing", [3])]))
        self.assertChart(charts.grouped(["Nov"], [("A", [1]), ("B", [2])]))
        self.assertIn("<circle", charts.donut(["Cash"], [10]))
        self.assertChart(charts.donut(["Cash"], [10]))
        self.assertChart(charts.sparkline([5]))

    def test_many_points_and_hover_titles(self):
        labels = [f"M{i}" for i in range(30)]
        html = charts.line(labels, [{"name": "Income", "values": list(range(30))},
                                    {"name": "Expenses", "values": [x * 0.5 for x in range(30)]}], kind="money")
        root = self.assertChart(html)
        self.assertIn("chart-legend", html)  # 2 series → legend
        tips = [t.text for t in root.iter(f"{SVG_NS}title")]
        self.assertTrue(any("M29 · Income" in (t or "") for t in tips))
        # x labels are thinned so they don't collide
        x_labels = [t for t in root.iter(f"{SVG_NS}text") if (t.text or "").startswith("M")]
        self.assertLess(len(x_labels), 30)
        self.assertTrue(any(t.text == "M29" for t in x_labels))  # the latest point is always labelled
        self.assertChart(charts.bar([f"{i}" for i in range(12)], list(range(12))))
        self.assertChart(charts.histogram(*charts.bins(range(100), list(range(0, 101, 10)))))
        self.assertChart(charts.grouped([f"{i}" for i in range(12)], [("A", range(12)), ("B", range(12))]))

    def test_gaps_and_negative_net(self):
        root = self.assertChart(charts.line(["a", "b", "c", "d"], [("Net", [100, None, -250, 50])], kind="money"))
        self.assertIn("-₦250", root.get("aria-label"))
        html = charts.bar(["Oct", "Nov", "Dec"], [-20.5, 0, 18], kind="pct", signed=True)
        self.assertChart(html)
        self.assertIn("var(--bad)", html)
        self.assertIn("var(--ok)", html)
        self.assertIn("+18%", html)
        self.assertChart(charts.hbar(["a", "b"], [-5, 5], signed=True))
        self.assertChart(charts.stacked(["a"], [("x", [-5]), ("y", [5])]))  # negatives treated as 0

    def test_crowded_bars_turn_horizontal_and_labels_escape(self):
        html = charts.bar([f"Senior Secondary {i}" for i in range(14)], range(14))
        self.assertIn("Horizontal bar chart", html)
        html = charts.hbar(['<script>alert("x")</script>'], [3])
        self.assertNotIn("<script>", html)
        self.assertChart(html)

    def test_donut_folds_extra_parts(self):
        html = charts.donut(list("abcdefg"), [7, 6, 5, 4, 3, 2, 1], kind="money")
        self.assertIn("Other", html)
        self.assertEqual(html.count("<path"), 5)
        self.assertChart(html)

    def test_theme_colours_are_css_variables(self):
        html = charts.line(["a", "b"], [("A", [1, 2]), ("B", [2, 1])])
        self.assertIn("var(--accent)", html)
        self.assertIn("var(--gold)", html)
        self.assertNotRegex(html, r"fill:#[0-9a-fA-F]{3,6}")


# ---------------------------------------------------------------------- seeded school
def user(email, name="U"):
    return User.objects.create_user(email=email, password=PW, full_name=name)


class SeededSchool(TestCase):
    """Three classes, a term of fees and payments spread over months, expenses, registers,
    published results and store sales."""

    @classmethod
    def setUpTestData(cls):
        cls.head = user("head@a.ng", "Head")
        cls.school = acc.provision_school(name="Alpha", head_user=cls.head)
        cls.hm = Membership.objects.get(user=cls.head)
        cls.year = ac.create_year(school=cls.school, name="Y", start_date=TODAY - D(200),
                                  end_date=TODAY + D(160), make_current=True)
        cls.term = ac.create_term(year=cls.year, name="First", order=1, start_date=TODAY - D(90),
                                  end_date=TODAY + D(30), make_current=True)
        cls.t = user("t@a.ng", "Teacher")
        cls.tm = acc.join_with_teacher_code(cls.t, cls.school.teacher_join_code)
        cls.classes, cls.kids = [], {}
        names = ["Ada", "Ben", "Chi", "Dayo", "Emeka", "Funmi"]
        for i, cname in enumerate(["JSS 1A", "JSS 1B", "JSS 2A"]):
            c = ac.save_class(school=cls.school, data={"name": cname, "class_teacher": cls.t, "level_order": i})
            cls.classes.append(c)
            cls.kids[c.pk] = []
            for j, f in enumerate(names[:4]):
                s = stu.register_student(school=cls.school, data={
                    "first_name": f, "last_name": f"C{i}", "gender": "female" if j % 2 == 0 else "male"})
                ac.enroll(student=s, school_class=c, year=cls.year)
                cls.kids[c.pk].append(s)

        # Fees: ₦50,000 each. JSS 1A pays in full, JSS 1B part-pays, JSS 2A mostly owes.
        fin.add_fee_item(membership=cls.hm, term=cls.term, name="Tuition", amount_kobo=5_000_000)
        fin.generate_invoices(membership=cls.hm, term=cls.term)
        plan = {0: [5_000_000] * 4, 1: [2_000_000] * 4, 2: [5_000_000, 0, 0, 0]}
        ages = [120, 95, 62, 33, 3]
        n = 0
        for ci, amounts in plan.items():
            for s, amt in zip(cls.kids[cls.classes[ci].pk], amounts):
                if amt:
                    inv = Invoice.objects.get(student=s)
                    p = fin.record_payment(membership=cls.hm, invoice=inv, amount_kobo=amt,
                                           method=["cash", "transfer", "pos"][n % 3], reference=f"R{n}")
                    when = timezone.now() - D(days=ages[n % len(ages)])
                    Payment.objects.filter(pk=p.pk).update(created_at=when)
                    n += 1
        for k, (cat, amt, days) in enumerate([("salaries", 3_000_000, 100), ("utilities", 800_000, 64),
                                              ("supplies", 1_200_000, 31), ("salaries", 3_000_000, 2)]):
            fin.record_expense(membership=cls.hm, category=cat, description=f"E{k}", amount_kobo=amt,
                               spent_on=TODAY - D(days))

        # Registers for the last 12 weekdays: JSS 2A has two chronic absentees.
        days = [TODAY - D(i) for i in range(0, 25) if (TODAY - D(i)).weekday() < 5][:12]
        for d in days:
            for c in cls.classes:
                marks = {}
                for j, s in enumerate(cls.kids[c.pk]):
                    absent = (c.name == "JSS 2A" and j < 2) or (j == 3 and d.day % 3 == 0)
                    marks[s.pk] = ("absent" if absent else ("late" if j == 2 else "present"), "")
                at.save_register(membership=cls.hm, school_class=c, day=d, marks=marks)

        # Results: Maths and English for JSS 1A and JSS 1B, published.
        rs.create_scheme(school=cls.school, name="WAEC", bands=rs.WAEC_STYLE)
        comp = rs.add_component(term=cls.term, name="Exam", max_score=Decimal(100))
        scores = {"Mathematics": [35, 48, 52, 41], "English Language": [78, 82, 66, 90]}
        for subj, vals in scores.items():
            sub = ac.create_subject(school=cls.school, name=subj)
            for c in cls.classes[:2]:
                ac.assign_subject(school_class=c, subject=sub, teacher=cls.t)
                sheet = rs.get_sheet(school_class=c, subject=sub, term=cls.term)
                rs.save_scores(membership=cls.tm, sheet=sheet,
                               entries={(s.pk, comp.pk): v for s, v in zip(cls.kids[c.pk], vals)})
                rs.submit(membership=cls.tm, sheet=sheet)
                rs.approve(membership=cls.hm, sheet=sheet)
        for c in cls.classes[:2]:
            rs.publish_class(membership=cls.hm, school_class=c, term=cls.term)

        # Store
        prod = store.create_product(membership=cls.hm, name="School sweater", category="uniform",
                                    price_kobo=800_000, variants=[("Size 10", "", 50, 5)])
        book = store.create_product(membership=cls.hm, name="Maths textbook", category="textbook",
                                    price_kobo=450_000, variants=[("Standard", "", 50, 5)])
        v1, v2 = prod.variants.first(), book.variants.first()
        for k, (items, days) in enumerate([([(v1.pk, 2)], 40), ([(v2.pk, 3), (v1.pk, 1)], 5), ([(v2.pk, 1)], 0)]):
            sale = store.sell(membership=cls.hm, items=items, method="cash")
            Sale.objects.filter(pk=sale.pk).update(created_at=timezone.now() - D(days=days))

        # Parent of a JSS 1A child
        child = cls.kids[cls.classes[0].pk][0]
        g, _ = fam.find_or_create_guardian(school=cls.school, full_name="Mum", email="mum@a.ng")
        fam.link_guardian(student=child, guardian=g, relationship="mother")
        inv = acc.create_invitation(actor_membership=cls.hm, email="mum@a.ng",
                                    role=Role.objects.get(school=cls.school, key="parent"), guardian=g)
        cls.mum = user("mum@a.ng", "Mum")
        acc.accept_invitation(cls.mum, inv)
        fam.verify_guardian(guardian=g, method="in_person_id")

    def setUp(self):
        cache.clear()
        self.hm = Membership.objects.get(pk=self.hm.pk)
        self.tm = Membership.objects.get(pk=self.tm.pk)

    def make(self, role_key, email):
        u = user(email)
        acc.accept_invitation(u, acc.create_invitation(actor_membership=self.hm, email=email,
                                                       role=Role.objects.get(school=self.school, key=role_key)))
        return u, Membership.objects.get(user=u)


class DatasetTests(SeededSchool):
    def test_every_dataset_has_the_same_shape_and_renders(self):
        keys = rep.allowed(self.hm)
        self.assertEqual(set(keys), set(rep.DATASETS))
        for key in keys:
            with self.subTest(key=key):
                d = rep.get(self.hm, key)
                self.assertTrue({"title", "help", "columns", "rows", "bar"} <= set(d))
                for row in d["rows"]:
                    self.assertGreaterEqual(len(row), len(d["columns"]))
                self.assertIn("chart", d)
                html = charts.from_dataset(d)
                svgs(html)
                self.assertIn("<figure", html)
                for period in rep.PERIODS:
                    rep.get(self.hm, key, period)

    def test_finance_figures(self):
        ie = rep.get(self.hm, "income_expenses")
        self.assertEqual(len(ie["rows"]), 12)
        self.assertEqual(sum(r[1] for r in ie["rows"]), 200_000 + 80_000 + 50_000)
        self.assertEqual(sum(r[2] for r in ie["rows"]), 30_000 + 8_000 + 12_000 + 30_000)
        self.assertEqual([round(r[3], 2) for r in ie["rows"]], [round(r[1] - r[2], 2) for r in ie["rows"]])
        st = {r[0]: r for r in rep.get(self.hm, "fee_status")["rows"]}
        self.assertEqual(st["JSS 1A"][2:8], [4, 0, 0, 100, 0, 0])
        self.assertEqual(st["JSS 1B"][2:5], [0, 4, 0])
        self.assertEqual(st["JSS 2A"][2:5], [1, 0, 3])
        fees = {r[0]: r for r in rep.get(self.hm, "fees")["rows"]}
        self.assertEqual(fees["JSS 2A"][5], 25)
        cr = rep.get(self.hm, "collection_rate")["rows"]
        self.assertEqual(cr[-1][3], round(100 * 330_000 / 600_000))
        methods = rep.get(self.hm, "payment_methods")["rows"]
        self.assertEqual(sum(r[1] for r in methods), 9)
        self.assertEqual(rep.get(self.hm, "expense_categories")["rows"][0][0], "Salaries")
        growth = rep.get(self.hm, "finance_growth")["rows"]
        self.assertEqual(len(growth), 11)

    def test_attendance_results_students_store(self):
        att = {r[0]: r[3] for r in rep.get(self.hm, "attendance")["rows"]}
        self.assertLess(att["JSS 2A"], att["JSS 1A"])
        self.assertTrue(rep.get(self.hm, "attendance_trend")["rows"])
        self.assertTrue(all(r[0] in ("Mon", "Tue", "Wed", "Thu", "Fri")
                            for r in rep.get(self.hm, "attendance_weekday")["rows"]))
        absent = rep.get(self.hm, "absence")["rows"]
        self.assertEqual([(r[2], r[4]) for r in absent[:2]], [("JSS 2A", 0), ("JSS 2A", 0)])
        hist = rep.get(self.hm, "score_distribution")["rows"]
        self.assertEqual(sum(r[1] for r in hist), 16)
        subj = rep.get(self.hm, "subjects")["rows"]
        self.assertEqual(subj[-1][0], "Mathematics")
        self.assertEqual(subj[-1][2], 44.0)
        grades = rep.get(self.hm, "grades")["rows"]
        self.assertEqual(sum(r[1] for r in grades), 16)
        res = {r[0]: r for r in rep.get(self.hm, "results")["rows"]}
        self.assertEqual(res["JSS 1A"][1], 2)
        self.assertEqual(res["JSS 2A"][2], "—")
        self.assertEqual(rep.get(self.hm, "students")["rows"][-1], ["All classes", 6, 6, 12])
        self.assertEqual(sum(r[1] for r in rep.get(self.hm, "admissions")["rows"]), 12)
        self.assertEqual(rep.get(self.hm, "student_status")["rows"][0][:2], ["Active", 12])
        top = rep.get(self.hm, "store_products")["rows"]
        self.assertEqual(top[0][0], "School sweater")
        self.assertEqual(top[0][1], 3)
        self.assertEqual(sum(r[2] for r in rep.get(self.hm, "store")["rows"]), 16_000 + 13_500 + 8_000 + 4_500)
        self.assertTrue(rep.get(self.hm, "staff_roles")["rows"])

    def test_insights(self):
        lines = rep.insights(self.hm)
        text = " ".join(lines)
        self.assertIn("JSS 2A has the lowest fee collection (25%)", text)
        self.assertIn("Mathematics has the lowest average (44%)", text)
        self.assertRegex(text, r"Attendance this week is \d+%")
        self.assertIn("lowest attendance this term", text)
        self.assertIn("12 active students", text)
        self.assertIn("Fee collections in", text)
        self.assertIn("Campus Store sales this month", text)
        for line in lines:
            self.assertIsInstance(line, str)
            self.assertNotIn("None", line)
        # A teacher has no reports, so no school-wide findings at all.
        self.assertEqual(rep.insights(self.tm), [])

    def test_insights_quiet_with_no_data(self):
        other = user("h2@b.ng")
        school = acc.provision_school(name="Beta", head_user=other)
        m = Membership.objects.get(user=other, school=school)
        self.assertEqual(rep.insights(m), [])
        for t in rep.kpis(m):
            self.assertNotIn("None", str(t["value"]))
        for key in rep.allowed(m):
            charts.from_dataset(rep.get(m, key))

    def test_principal_sees_no_money(self):
        _, pm = self.make("principal", "p@a.ng")
        keys = rep.allowed(pm)
        self.assertIn("attendance_trend", keys)
        self.assertFalse({"fees", "income_expenses", "fee_status", "debtors"} & set(keys))
        self.assertNotIn("₦", " ".join(rep.insights(pm)))
        self.assertNotIn("₦", " ".join(str(t["value"]) + t["sub"] for t in rep.kpis(pm)))


class PageTests(SeededSchool):
    def test_overview_as_head_admin(self):
        self.client.force_login(self.head)
        with CaptureQueriesContext(connection) as ctx:
            r = self.client.get(reverse("reports:home"))
        self.assertEqual(r.status_code, 200)
        self.assertLess(len(ctx.captured_queries), 250)
        html = r.content.decode()
        for text in ("Analytics overview", "What the numbers say", "Fees collected this term", "Outstanding fees",
                     "Attendance this term", "Active students", "Collected vs outstanding by class",
                     "How scores are spread", "chart-svg", "sparkline", "₦"):
            self.assertIn(text, html)
        self.assertGreaterEqual(html.count('class="chart-svg"'), 8)
        svgs(html)
        for period in rep.PERIODS:
            self.assertEqual(self.client.get(reverse("reports:home") + f"?period={period}").status_code, 200)
        self.assertEqual(self.client.get(reverse("reports:home") + "?period=bogus").status_code, 200)

    def test_each_dataset_page_shows_chart_and_table(self):
        self.client.force_login(self.head)
        for key in rep.DATASETS:
            with self.subTest(key=key):
                r = self.client.get(reverse("reports:home") + f"?r={key}")
                self.assertEqual(r.status_code, 200)
                self.assertContains(r, "report-chart")
                self.assertContains(r, "Download CSV")
                svgs(r.content.decode())
        r = self.client.get(reverse("reports:export", args=["income_expenses"]) + "?period=term")
        self.assertEqual(r.status_code, 200)
        self.assertIn("Fee income ₦", r.content.decode("utf-8-sig"))

    def test_dashboard_as_head_admin(self):
        self.client.force_login(self.head)
        r = self.client.get(reverse("dashboard:home"))
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        self.assertIn("School at a glance", html)
        self.assertGreaterEqual(html.count('class="chart-svg"'), 2)
        self.assertLessEqual(html.count('class="chart-svg"'), 4)
        self.assertIn("₦", html)
        self.assertIn(reverse("reports:home"), html)

    def test_finance_home_has_chart(self):
        self.client.force_login(self.head)
        r = self.client.get(reverse("finance:home"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Fees collected by month")
        self.assertContains(r, "chart-svg")

    def test_teacher_sees_no_school_money_or_analytics(self):
        self.client.force_login(self.t)
        r = self.client.get(reverse("dashboard:home"))
        self.assertEqual(r.status_code, 200)
        html = main(r)
        self.assertNotIn("School at a glance", html)
        self.assertNotIn("chart-svg", html)
        self.assertNotIn("₦", html)
        self.assertEqual(self.client.get(reverse("reports:home")).status_code, 403)

    def test_parent_sees_no_school_money_or_analytics(self):
        self.client.force_login(self.mum)
        r = self.client.get(reverse("dashboard:home"))
        self.assertEqual(r.status_code, 200)
        html = main(r)
        self.assertNotIn("School at a glance", html)
        self.assertNotIn("chart-svg", html)
        self.assertNotIn("₦", html)
        self.assertNotIn("Fees collected", html)
        self.assertEqual(self.client.get(reverse("reports:home")).status_code, 403)

    def test_principal_dashboard_has_charts_without_money(self):
        u, _ = self.make("principal", "p@a.ng")
        self.client.force_login(u)
        html = main(self.client.get(reverse("dashboard:home")))
        self.assertIn("School at a glance", html)
        self.assertIn("chart-svg", html)
        self.assertNotIn("₦", html)
        html = main(self.client.get(reverse("reports:home")))
        self.assertIn("Attendance this term", html)
        self.assertNotIn("₦", html)

    def test_accountant_overview_is_money_only(self):
        u, _ = self.make("accountant", "acct@a.ng")
        self.client.force_login(u)
        r = self.client.get(reverse("reports:home"))
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        self.assertIn("Fees collected this term", html)
        self.assertNotIn("Attendance this term", html)
        self.assertNotIn("How scores are spread", html)
