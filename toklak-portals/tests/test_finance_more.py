"""0.13 Finance: payment verification, plans, other income, budgets, ledger, reconciliation, imports."""
import datetime

from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone

from apps.academics.access import current_term
from apps.finance.models import (Expense, ExpenseBudget, Income, Instalment, Invoice, Payment, PaymentClaim,
                                 StatementLine)
from apps.notifications.models import Notification

from .test_learning import LearningBase, png


def csv_file(text, name="f.csv"):
    return SimpleUploadedFile(name, text.encode(), content_type="text/csv")


class FinanceMoreTests(LearningBase):
    def head(self):
        return self.school.memberships.get(is_head=True).user

    def inv(self, student=None):
        """The student's term invoice, with at least ₦50,000 still to pay."""
        from apps.accounts.models import Membership
        from apps.finance import services as fin
        inv = Invoice.objects.get(student=student or self.student, term=current_term(self.school))
        if inv.balance_kobo < 5000000:
            fin.add_line(membership=Membership.objects.get(school=self.school, is_head=True), invoice=inv,
                         kind="adjustment", description="Extra lessons", amount_kobo=5000000)
            inv.refresh_from_db()
        return inv

    def test_parent_reports_payment_bursar_verifies(self):
        inv = self.inv()
        bal = inv.balance_kobo
        self.assertGreater(bal, 0)
        self.login(self.parent)
        url = reverse("finance:invoice", args=[inv.pk])
        self.assertContains(self.client.get(url), "I've paid at the bank")
        self.client.post(url, {"action": "claim", "amount": "1000", "method": "transfer", "reference": "TRF-998877",
                               "paid_on": timezone.localdate().isoformat(), "proof": png()})
        c = PaymentClaim.objects.get(reference="TRF-998877")
        self.assertEqual(inv.payments.filter(reference="TRF-998877").count(), 0)  # nothing paid until verified
        # same reference can't be reported twice
        self.client.post(url, {"action": "claim", "amount": "1000", "method": "transfer", "reference": "trf-998877",
                               "paid_on": timezone.localdate().isoformat()})
        self.assertEqual(PaymentClaim.objects.count(), 1)
        # a parent can't record payments directly
        self.client.post(url, {"action": "payment", "amount": "1000", "method": "cash", "reference": "X"})
        self.assertFalse(Payment.objects.filter(reference="X").exists())
        self.login(self.head())
        self.assertContains(self.client.get(reverse("finance:claims")), "TRF-998877")
        self.assertEqual(self.client.get(reverse("file", args=[c.proof_id])).status_code, 200)
        self.client.post(reverse("finance:claims"), {"claim": c.pk, "action": "verify"})
        c.refresh_from_db()
        self.assertEqual(c.status, "verified")
        self.assertEqual(Invoice.objects.get(pk=inv.pk).balance_kobo, bal - 100000)
        self.assertTrue(Notification.objects.filter(user=self.parent, title__startswith="Payment received").exists())

    def test_rejected_claim_tells_parent(self):
        inv = self.inv()
        self.login(self.parent)
        self.client.post(reverse("finance:invoice", args=[inv.pk]), {
            "action": "claim", "amount": "500", "method": "bank", "reference": "TELLER-1",
            "paid_on": timezone.localdate().isoformat()})
        c = PaymentClaim.objects.get()
        self.login(self.head())
        self.client.post(reverse("finance:claims"), {"claim": c.pk, "action": "reject", "note": "Not in bank yet"})
        self.assertEqual(PaymentClaim.objects.get().status, "rejected")
        self.assertTrue(Notification.objects.filter(user=self.parent, title__startswith="Payment not confirmed").exists())

    def test_payment_plan(self):
        inv = self.inv(self.classmate)
        bal = inv.balance_kobo
        self.login(self.head())
        today = timezone.localdate()
        first = bal // 2
        self.client.post(reverse("finance:invoice", args=[inv.pk]), {
            "action": "plan", "due1": (today - datetime.timedelta(days=1)).isoformat(), "amt1": f"{first / 100:.2f}",
            "due2": (today + datetime.timedelta(days=30)).isoformat(), "amt2": f"{(bal - first) / 100:.2f}"})
        self.assertEqual(Instalment.objects.filter(invoice=inv).count(), 2)
        page = self.client.get(reverse("finance:invoice", args=[inv.pk]))
        self.assertContains(page, "Payment plan")
        # doesn't add up → refused, old plan kept
        self.client.post(reverse("finance:invoice", args=[inv.pk]), {
            "action": "plan", "due1": today.isoformat(), "amt1": "1", "due2": today.isoformat(), "amt2": "1"})
        self.assertEqual(Instalment.objects.filter(invoice=inv).count(), 2)

    def test_income_budget_ledger(self):
        self.login(self.head())
        self.client.post(reverse("finance:income"), {"category": "donation", "description": "Alumni gift",
                                                     "amount": "50000", "received_on": timezone.localdate().isoformat()})
        self.assertEqual(Income.objects.get().amount_kobo, 5000000)
        term = current_term(self.school)
        self.client.post(reverse("finance:budgets"), {"term": term.pk, "category": "supplies", "amount": "1"})
        self.assertTrue(ExpenseBudget.objects.filter(term=term, category="supplies").exists())
        page = self.client.get(reverse("finance:budgets") + f"?term={term.pk}")
        self.assertContains(page, "Supplies")
        self.client.post(reverse("finance:ledger"), {"direction": "in", "account": "Bank",
                                                     "description": "Opening balance", "amount": "100000"})
        led = self.client.get(reverse("finance:ledger"))
        self.assertContains(led, "Alumni gift")
        self.assertContains(led, "Opening balance")
        csv = self.client.get(reverse("finance:ledger") + "?export=csv").content.decode()
        self.assertIn("Running balance", csv)

    def test_reconciliation_and_imports(self):
        self.login(self.head())
        inv = self.inv(self.classmate)
        imp = csv_file(f"Invoice,Amount,Method,Reference\n{inv.number},2000,transfer,BANKREF12345\nNOPE,10,cash,R2\n")
        page = self.client.post(reverse("finance:imports"), {"kind": "payments", "file": imp})
        self.assertContains(page, "no invoice NOPE")
        p = Payment.objects.get(reference="BANKREF12345")
        today = timezone.localdate().strftime("%d/%m/%Y")
        stmt = csv_file("Date,Narration,Reference,Debit,Credit\n"
                        f"{today},TRANSFER FROM PARENT BANKREF12345,,,\"2,000.00\"\n"
                        f"{today},UNKNOWN DEPOSIT,,,7777\n{today},BANK CHARGES,,50,\n")
        self.client.post(reverse("finance:reconcile"), {"action": "upload", "file": stmt})
        self.assertEqual(StatementLine.objects.count(), 2)  # the debit is ignored
        self.assertEqual(StatementLine.objects.get(payment=p).amount_kobo, 200000)
        page = self.client.get(reverse("finance:reconcile"))
        self.assertContains(page, "UNKNOWN DEPOSIT")
        exp = csv_file("Date,Category,Description,Amount\n2026-12-01,Utilities,Diesel,45000\n")
        self.client.post(reverse("finance:imports"), {"kind": "expenses", "file": exp})
        self.assertEqual(Expense.objects.filter(description="Diesel").first().category, "utilities")

    def test_finance_pages_closed_to_non_bursars(self):
        for user in (self.teacher, self.parent, self.student_user):
            self.login(user)
            for name in ("claims", "income", "budgets", "ledger", "reconcile", "imports"):
                self.assertEqual(self.client.get(reverse(f"finance:{name}")).status_code, 403, (user, name))
