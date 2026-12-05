"""Phase F: Finance, Paystack, subscriptions/entitlements, Campus Store."""
import datetime
import hashlib
import hmac
import json
import os
from unittest import mock

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.academics import services as ac
from apps.accounts import services as acc
from apps.accounts.models import Membership, Role, User
from apps.billing import services as bill
from apps.billing.models import IndividualSubscription, Plan, SchoolSubscription
from apps.core.money import MoneyError, to_kobo
from apps.familylink import services as fam
from apps.familylink.models import GuardianRelationship
from apps.finance import services as fin
from apps.finance.models import Invoice, Payment, PaystackTransaction, WebhookEvent
from apps.store import services as store
from apps.store.models import Sale, Variant
from apps.students import services as stu

PW = "Str0ng-Passw0rd!"
TODAY = timezone.localdate()
D = datetime.timedelta
PAYSTACK_ENV = {"PAYSTACK_PUBLIC_KEY": "pk_test_x", "PAYSTACK_SECRET_KEY": "sk_test_secret"}


def user(email, name="U"):
    return User.objects.create_user(email=email, password=PW, full_name=name)


class Base(TestCase):
    def setUp(self):
        cache.clear()
        self.head = user("head@a.ng", "Head")
        self.school = acc.provision_school(name="Alpha", head_user=self.head)
        self.head_m = Membership.objects.get(user=self.head)
        self.year = ac.create_year(school=self.school, name="Y", start_date=TODAY - D(30), end_date=TODAY + D(300),
                                   make_current=True)
        self.term = ac.create_term(year=self.year, name="First", order=1, start_date=TODAY - D(30),
                                   end_date=TODAY + D(60), make_current=True)
        self.c1 = ac.save_class(school=self.school, data={"name": "JSS 1A"})
        self.c2 = ac.save_class(school=self.school, data={"name": "SS 1A"})
        self.ada = self.kid("Ada", self.c1)
        self.bola = self.kid("Bola", self.c2)
        self.mum = self.parent("mum@a.ng", self.ada)

    def kid(self, first, cls):
        s = stu.register_student(school=self.school, data={"first_name": first, "last_name": "T", "gender": "female"})
        ac.enroll(student=s, school_class=cls, year=self.year)
        return s

    def parent(self, email, child):
        g, _ = fam.find_or_create_guardian(school=self.school, full_name="Mum", email=email)
        fam.link_guardian(student=child, guardian=g, relationship="mother")
        inv = acc.create_invitation(actor_membership=self.head_m, email=email,
                                    role=Role.objects.get(school=self.school, key="parent"), guardian=g)
        u = user(email, "Mum")
        acc.accept_invitation(u, inv)
        fam.verify_guardian(guardian=g, method="in_person_id")
        return u

    def staff(self, email, role_key):
        u = user(email)
        inv = acc.create_invitation(actor_membership=self.head_m, email=email,
                                    role=Role.objects.get(school=self.school, key=role_key))
        acc.accept_invitation(u, inv)
        return u, Membership.objects.get(user=u, school=self.school)

    def fees(self):
        fin.add_fee_item(membership=self.head_m, term=self.term, name="Tuition", amount_kobo=8_500_000)
        fin.add_fee_item(membership=self.head_m, term=self.term, name="Lab", amount_kobo=1_000_050, classes=[self.c2])
        fin.add_fee_item(membership=self.head_m, term=self.term, name="Bus", amount_kobo=500_000, is_optional=True)
        fin.generate_invoices(membership=self.head_m, term=self.term)
        return Invoice.objects.get(student=self.ada), Invoice.objects.get(student=self.bola)

    def login(self, u):
        self.client.force_login(u)


# ------------------------------------------------------------------ money & invoices

class MoneyTests(TestCase):
    def test_to_kobo(self):
        self.assertEqual(to_kobo("12,500"), 1_250_000)
        self.assertEqual(to_kobo("₦12500.5"), 1_250_050)
        self.assertEqual(to_kobo("0.01"), 1)
        for bad in ("-5", "abc", "1.234", ""):
            with self.assertRaises(MoneyError):
                to_kobo(bad)

    def test_naira_filter(self):
        from apps.core.templatetags.money import naira
        self.assertEqual(naira(1_250_000), "₦12,500")
        self.assertEqual(naira(1_250_050), "₦12,500.50")


class InvoiceTests(Base):
    def test_generate_by_class_and_idempotent(self):
        a, b = self.fees()
        self.assertEqual(a.total_kobo, 8_500_000)  # optional bus excluded, lab not for JSS
        self.assertEqual(b.total_kobo, 9_500_050)
        self.assertTrue(a.number.startswith("INV/"))
        self.assertNotEqual(a.number, b.number)
        self.assertEqual(fin.generate_invoices(membership=self.head_m, term=self.term), 0)
        self.assertEqual(Invoice.objects.count(), 2)

    def test_part_payment_overpay_and_duplicate_reference(self):
        a, _ = self.fees()
        fin.record_payment(membership=self.head_m, invoice=a, amount_kobo=3_000_000, method="transfer", reference="T1")
        a.refresh_from_db()
        self.assertEqual((a.status, a.balance_kobo), (Invoice.PART_PAID, 5_500_000))
        with self.assertRaises(fin.FinanceError):
            fin.record_payment(membership=self.head_m, invoice=a, amount_kobo=5_500_001, method="cash", reference="C1")
        with self.assertRaises(fin.FinanceError):
            fin.record_payment(membership=self.head_m, invoice=a, amount_kobo=100, method="cash", reference="T1")
        with self.assertRaises(fin.FinanceError):  # staff can't fake an online payment
            fin.record_payment(membership=self.head_m, invoice=a, amount_kobo=100, method="paystack", reference="P1")
        fin.record_payment(membership=self.head_m, invoice=a, amount_kobo=5_500_000, method="cash", reference="C2")
        a.refresh_from_db()
        self.assertEqual(a.status, Invoice.PAID)

    def test_reversal_and_void_rules(self):
        a, _ = self.fees()
        p = fin.record_payment(membership=self.head_m, invoice=a, amount_kobo=1_000_000, method="pos", reference="X")
        with self.assertRaises(fin.FinanceError):
            fin.void_invoice(membership=self.head_m, invoice=a, reason="dup")
        fin.reverse_payment(membership=self.head_m, payment=p, reason="Bounced")
        a.refresh_from_db()
        p.refresh_from_db()
        self.assertEqual((a.paid_kobo, a.status, p.status), (0, Invoice.ISSUED, Payment.REVERSED))
        fin.void_invoice(membership=self.head_m, invoice=a, reason="dup")
        a.refresh_from_db()
        self.assertEqual(a.status, Invoice.VOID)

    def test_discount_cannot_undercut_paid(self):
        a, _ = self.fees()
        fin.record_payment(membership=self.head_m, invoice=a, amount_kobo=8_000_000, method="cash", reference="R")
        with self.assertRaises(fin.FinanceError):
            fin.add_line(membership=self.head_m, invoice=a, kind="scholarship", description="50%", amount_kobo=4_250_000)
        fin.add_line(membership=self.head_m, invoice=a, kind="discount", description="Sibling", amount_kobo=500_000)
        a.refresh_from_db()
        self.assertEqual((a.total_kobo, a.status), (8_000_000, Invoice.PAID))

    def test_teacher_cannot_manage_finance(self):
        t = user("t@a.ng")
        tm = acc.join_with_teacher_code(t, self.school.teacher_join_code)
        with self.assertRaises(fin.FinanceError):
            fin.add_fee_item(membership=tm, term=self.term, name="X", amount_kobo=100)
        self.login(t)
        self.assertEqual(self.client.get(reverse("finance:invoices")).status_code, 403)

    def test_accountant_role(self):
        acct, _ = self.staff("acct@a.ng", "accountant")
        self.login(acct)
        self.assertEqual(self.client.get(reverse("finance:home")).status_code, 200)
        r = self.client.post(reverse("finance:fees"), {"term": self.term.pk, "name": "Tuition", "amount": "50,000"})
        self.assertEqual(r.status_code, 302)
        from apps.finance.models import FeeItem
        self.assertEqual(FeeItem.objects.filter(term=self.term, amount_kobo=5_000_000).count(), 1)


class ParentAccessTests(Base):
    def test_parent_sees_own_child_invoice_only_with_fees_permission(self):
        a, b = self.fees()
        self.login(self.mum)
        self.assertEqual(self.client.get(reverse("finance:invoice", args=[a.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("finance:invoice", args=[b.pk])).status_code, 404)
        r = self.client.get(reverse("finance:family"))
        self.assertContains(r, a.number)
        self.assertNotContains(r, b.number)
        GuardianRelationship.objects.filter(student=self.ada).update(can_view_fees=False)
        self.assertEqual(self.client.get(reverse("finance:invoice", args=[a.pk])).status_code, 404)
        self.assertNotContains(self.client.get(reverse("finance:family")), a.number)

    def test_parent_cannot_post_payments(self):
        a, _ = self.fees()
        self.login(self.mum)
        r = self.client.post(reverse("finance:invoice", args=[a.pk]),
                             {"action": "payment", "amount": "85000", "method": "cash", "reference": "fake"})
        self.assertEqual(r.status_code, 403)
        self.assertFalse(Payment.objects.exists())

    def test_payment_notifies_guardian(self):
        from apps.notifications.models import Notification
        a, _ = self.fees()
        fin.record_payment(membership=self.head_m, invoice=a, amount_kobo=100_000, method="cash", reference="N1")
        self.assertTrue(Notification.objects.filter(user=self.mum, title__contains="Payment received").exists())


class CrossSchoolTests(Base):
    def test_other_school_cannot_see_or_pay(self):
        a, _ = self.fees()
        other = user("h2@b.ng")
        school2 = acc.provision_school(name="Beta", head_user=other)
        m2 = Membership.objects.get(user=other, school=school2)
        self.login(other)
        self.assertEqual(self.client.get(reverse("finance:invoice", args=[a.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("finance:receipt", args=[1])).status_code, 404)
        with self.assertRaises(fin.FinanceError):
            fin.add_line(membership=m2, invoice=a, kind="fee", description="x", amount_kobo=100)


# ------------------------------------------------------------------ Paystack

def fake_verify(amount, status="success", currency="NGN"):
    return mock.patch("apps.finance.paystack.verify",
                      return_value={"status": status, "amount": amount, "currency": currency,
                                    "gateway_response": "Approved"})


@mock.patch.dict(os.environ, PAYSTACK_ENV)
class PaystackTests(Base):
    """Paystack is used ONLY for subscriptions; school fees are never paid online."""

    def start(self, code="professional"):
        plan = Plan.objects.get(code=code)
        with mock.patch("apps.finance.paystack.initialize", return_value="https://checkout.paystack.com/abc") as init:
            url = bill.start_checkout(membership_or_user=self.head_m, plan=plan, period="monthly", school=self.school,
                                      callback_url="https://x/cb")
        self.assertEqual(url, "https://checkout.paystack.com/abc")
        self.assertEqual(init.call_args.kwargs["amount_kobo"], plan.price_monthly_kobo)
        return PaystackTransaction.objects.get(purpose="subscription")

    def test_no_online_fee_payment_route(self):
        from django.urls import NoReverseMatch
        a, _ = self.fees()
        with self.assertRaises(NoReverseMatch):
            reverse("finance:pay", args=[a.pk])
        self.assertFalse(hasattr(fin, "start_invoice_checkout"))
        self.login(self.mum)
        page = self.client.get(reverse("finance:family"))
        self.assertNotContains(page, "Pay online")
        self.assertContains(page, "How to pay")

    def test_fee_transaction_is_never_applied(self):
        a, _ = self.fees()
        PaystackTransaction.objects.create(school=self.school, user=self.mum, reference="INV-x", purpose="invoice",
                                           object_id=str(a.pk), amount_kobo=a.balance_kobo, email="m@x.ng")
        with fake_verify(a.balance_kobo):
            self.assertEqual(fin.settle("INV-x").status, "rejected")
        self.assertFalse(Payment.objects.exists())

    def test_settle_success_is_idempotent(self):
        txn = self.start()
        with fake_verify(txn.amount_kobo) as v:
            fin.settle(txn.reference)
            fin.settle(txn.reference)
            self.assertEqual(v.call_count, 1)
        sub = SchoolSubscription.objects.get(school=self.school)
        self.assertEqual((sub.plan.code, sub.status, sub.period_end), ("professional", "active", TODAY + D(30)))

    def test_amount_mismatch_not_applied(self):
        txn = self.start()
        with fake_verify(100):
            txn = fin.settle(txn.reference)
        self.assertEqual(txn.status, "mismatch")
        self.assertEqual(SchoolSubscription.objects.get(school=self.school).status, "trial")
        with fake_verify(txn.amount_kobo, currency="USD"):
            self.assertEqual(fin.settle(txn.reference).status, "mismatch")

    def test_failed_payment_not_applied(self):
        txn = self.start()
        with fake_verify(txn.amount_kobo, status="failed"):
            self.assertEqual(fin.settle(txn.reference).status, "failed")
        self.assertEqual(SchoolSubscription.objects.get(school=self.school).status, "trial")

    def sign(self, body):
        return hmac.new(b"sk_test_secret", body, hashlib.sha512).hexdigest()

    def test_webhook_signature_and_replay(self):
        txn = self.start()
        body = json.dumps({"event": "charge.success", "data": {"reference": txn.reference, "amount": 1}}).encode()
        url = reverse("paystack_webhook")
        r = self.client.post(url, body, content_type="application/json", HTTP_X_PAYSTACK_SIGNATURE="bad")
        self.assertEqual(r.status_code, 400)
        with fake_verify(txn.amount_kobo) as v:
            for _ in range(2):
                r = self.client.post(url, body, content_type="application/json",
                                     HTTP_X_PAYSTACK_SIGNATURE=self.sign(body))
                self.assertEqual(r.status_code, 200)
            self.assertEqual(v.call_count, 1)  # replay ignored
        self.assertEqual(WebhookEvent.objects.count(), 1)
        self.assertEqual(SchoolSubscription.objects.get(school=self.school).status, "active")

    def test_only_admins_pay_school_plan(self):
        pro = Plan.objects.get(code="professional")
        pm = Membership.objects.get(user=self.mum)
        with self.assertRaises(bill.BillingError):
            bill.start_checkout(membership_or_user=pm, plan=pro, period="monthly", school=self.school,
                                callback_url="https://x")

    def test_individual_plan(self):
        plus = Plan.objects.filter(scope=Plan.INDIVIDUAL, price_monthly_kobo__gt=0).first()
        with mock.patch("apps.finance.paystack.initialize", return_value="https://checkout.paystack.com/i"):
            bill.start_checkout(membership_or_user=self.mum, plan=plus, period="monthly", callback_url="https://x")
        txn = PaystackTransaction.objects.get(purpose="individual")
        with fake_verify(txn.amount_kobo):
            fin.settle(txn.reference)
        self.assertEqual(IndividualSubscription.objects.get(user=self.mum).plan, plus)

    def test_callback_view(self):
        txn = self.start()
        self.login(self.head)
        with fake_verify(txn.amount_kobo):
            r = self.client.get(reverse("finance:callback") + f"?reference={txn.reference}")
        self.assertRedirects(r, reverse("billing:home"))


# ------------------------------------------------------------------ entitlements

class EntitlementTests(Base):
    def test_new_school_gets_trial_with_everything(self):
        st = bill.state(self.school)
        self.assertEqual(st["status"], "trial")
        self.assertTrue(bill.entitled(self.school, "hr"))

    def test_starter_plan_locks_finance(self):
        sub = SchoolSubscription.objects.get(school=self.school)
        sub.plan, sub.status = Plan.objects.get(code="starter"), SchoolSubscription.ACTIVE
        sub.save()
        self.login(self.head)
        r = self.client.get(reverse("finance:home"))
        self.assertEqual(r.status_code, 403)
        self.assertContains(r, "isn't in your school's current plan", status_code=403)
        self.assertEqual(self.client.get(reverse("students:list")).status_code, 200)
        nav = self.client.get(reverse("dashboard:home")).context["nav_groups"]
        locked = {i["module"].slug for g in nav for i in g["items"] if i.get("locked")}
        self.assertIn("finance", locked)
        self.assertNotIn("students", locked)

    def test_grace_then_expired_core_only(self):
        sub = SchoolSubscription.objects.get(school=self.school)
        sub.status, sub.period_end = SchoolSubscription.ACTIVE, TODAY - D(2)
        sub.save()
        self.assertEqual(bill.state(self.school)["status"], "grace")
        self.assertTrue(bill.entitled(self.school, "students"))
        sub.period_end = TODAY - D(30)
        sub.save()
        self.assertEqual(bill.state(self.school)["status"], "expired")
        self.assertFalse(bill.entitled(self.school, "students"))
        self.assertTrue(bill.entitled(self.school, "dashboard"))
        self.login(self.head)
        self.assertEqual(self.client.get(reverse("students:list")).status_code, 403)
        self.assertEqual(self.client.get(reverse("billing:home")).status_code, 200)
        self.assertContains(self.client.get(reverse("dashboard:home")), "subscription has ended")

    def test_super_admin_set_requires_platform_admin(self):
        with self.assertRaises(bill.BillingError):
            bill.admin_set(actor=self.head, school=self.school, plan=Plan.objects.get(code="starter"),
                           period_end=TODAY, status="active")

    def test_ai_credits_school_first_then_personal(self):
        from apps.ai.models import AIUsage
        c = bill.credits_status(self.head, self.school)
        self.assertEqual(c["school_left"], Plan.objects.get(code="enterprise").ai_credits_monthly)
        self.assertEqual(bill.charge_ai_credit(self.head, self.school), "school")
        sub = SchoolSubscription.objects.get(school=self.school)
        sub.plan = Plan.objects.get(code="starter")
        sub.save()
        Plan.objects.filter(code="starter").update(ai_credits_monthly=1)
        AIUsage.objects.create(school=self.school, user=self.head, model="m", charged_to="school")
        self.assertEqual(bill.charge_ai_credit(self.head, self.school), "personal")
        Plan.objects.filter(scope=Plan.INDIVIDUAL).update(ai_credits_monthly=0)
        with self.assertRaises(bill.BillingError):
            bill.charge_ai_credit(self.head, self.school)

    def test_billing_pages_render(self):
        self.login(self.head)
        self.assertContains(self.client.get(reverse("billing:home")), "Professional")
        self.assertEqual(self.client.get(reverse("billing:me")).status_code, 200)


@override_settings()
class SuperAdminPlanTests(Base):
    def test_plan_edit_needs_platform_admin_with_2fa(self):
        self.login(self.head)
        self.assertEqual(self.client.get(reverse("billing:admin_plans")).status_code, 403)


# ------------------------------------------------------------------ Campus Store

class StoreTests(Base):
    def setUp(self):
        super().setUp()
        self.p = store.create_product(membership=self.head_m, name="Shirt", category="uniform", price_kobo=450_000,
                                      variants=[("Size 8", "SH8", 3, 1), ("Size 10", "SH10", 0, 1)])
        self.v8 = Variant.objects.get(sku="SH8")
        self.v10 = Variant.objects.get(sku="SH10")

    def test_sell_reduces_stock_and_blocks_oversell(self):
        sale = store.sell(membership=self.head_m, items=[(self.v8.pk, 2)], method="cash", student=self.ada)
        self.v8.refresh_from_db()
        self.assertEqual((self.v8.stock, sale.total_kobo), (1, 900_000))
        with self.assertRaises(store.StoreError):
            store.sell(membership=self.head_m, items=[(self.v8.pk, 2)], method="cash")
        with self.assertRaises(store.StoreError):  # all-or-nothing
            store.sell(membership=self.head_m, items=[(self.v8.pk, 1), (self.v10.pk, 1)], method="cash")
        self.v8.refresh_from_db()
        self.assertEqual(self.v8.stock, 1)

    def test_pos_reference_required(self):
        with self.assertRaises(store.StoreError):
            store.sell(membership=self.head_m, items=[(self.v8.pk, 1)], method="pos")

    def test_refund_restores_stock_once(self):
        sale = store.sell(membership=self.head_m, items=[(self.v8.pk, 3)], method="cash")
        store.refund(membership=self.head_m, sale=sale, reason="Wrong size")
        self.v8.refresh_from_db()
        self.assertEqual(self.v8.stock, 3)
        with self.assertRaises(store.StoreError):
            store.refund(membership=self.head_m, sale=sale, reason="again")

    def test_adjust_needs_reason_and_low_stock(self):
        with self.assertRaises(store.StoreError):
            store.adjust(membership=self.head_m, variant=self.v8, counted=1, note="")
        store.adjust(membership=self.head_m, variant=self.v8, counted=1, note="Count")
        self.assertIn(self.v8, list(store.low_stock(self.school)))

    def test_permissions_and_store_manager(self):
        t = user("t@a.ng")
        tm = acc.join_with_teacher_code(t, self.school.teacher_join_code)
        with self.assertRaises(store.StoreError):
            store.sell(membership=tm, items=[(self.v8.pk, 1)], method="cash")
        sm, _ = self.staff("store@a.ng", "store_manager")
        self.login(sm)
        r = self.client.post(reverse("store:pos"), {f"q{self.v8.pk}": "1", "method": "cash"})
        sale = Sale.objects.get()
        self.assertRedirects(r, reverse("store:sale", args=[sale.pk]))

    def test_parent_sees_child_receipt_only(self):
        mine = store.sell(membership=self.head_m, items=[(self.v8.pk, 1)], method="cash", student=self.ada)
        other = store.sell(membership=self.head_m, items=[(self.v8.pk, 1)], method="cash", student=self.bola)
        self.login(self.mum)
        self.assertEqual(self.client.get(reverse("store:sale", args=[mine.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("store:sale", args=[other.pk])).status_code, 404)

    def test_pages_render(self):
        self.login(self.head)
        for name in ("store:home", "store:pos", "store:sales"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)
        self.assertContains(self.client.get(reverse("store:product", args=[self.p.pk])), "SH10")
        self.fees()
        for name in ("finance:home", "finance:fees", "finance:invoices", "finance:expenses"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)
        inv = Invoice.objects.first()
        p = fin.record_payment(membership=self.head_m, invoice=inv, amount_kobo=100, method="cash", reference="Z")
        self.assertContains(self.client.get(reverse("finance:invoice", args=[inv.pk])), inv.number)
        self.assertContains(self.client.get(reverse("finance:receipt", args=[p.pk])), p.receipt_number)
