"""0.13 Campus Store: suppliers, purchase orders, parent orders, customers, reports, settings, low-stock alerts."""
from django.urls import reverse

from apps.notifications.models import Notification
from apps.store.models import ParentOrder, PurchaseOrder, Sale, StoreSettings, StoreSupplier, Variant

from .test_learning import LearningBase


class StoreMoreTests(LearningBase):
    def head(self):
        return self.school.memberships.get(is_head=True).user

    def variant(self):
        return Variant.objects.filter(school=self.school, product__is_active=True).select_related("product").first()

    def test_purchase_order_adds_stock(self):
        self.login(self.head())
        self.client.post(reverse("store:suppliers"), {"name": "Lagos Uniforms Ltd", "phone": "0803"})
        sup = StoreSupplier.objects.get(name="Lagos Uniforms Ltd")
        v = self.variant()
        before = v.stock
        self.client.post(reverse("store:purchase_orders"), {"supplier": sup.pk, "v1": v.pk, "q1": "10", "c1": "2500"})
        po = PurchaseOrder.objects.get(supplier=sup)
        self.assertEqual(po.total_kobo, 10 * 250000)
        line = po.lines.get()
        self.client.post(reverse("store:purchase_order", args=[po.pk]), {"action": "receive", f"r{line.pk}": "4"})
        self.assertEqual(Variant.objects.get(pk=v.pk).stock, before + 4)
        self.assertEqual(PurchaseOrder.objects.get(pk=po.pk).status, "sent")
        self.client.post(reverse("store:purchase_order", args=[po.pk]), {"action": "receive", f"r{line.pk}": "99"})
        self.assertEqual(Variant.objects.get(pk=v.pk).stock, before + 10)  # capped at what was ordered
        self.assertEqual(PurchaseOrder.objects.get(pk=po.pk).status, "received")

    def test_parent_order_flow(self):
        v = self.variant()
        Variant.objects.filter(pk=v.pk).update(stock=20, reorder_level=18)
        self.login(self.parent)
        self.assertContains(self.client.get(reverse("store:shop")), "isn't taking online orders")
        StoreSettings.objects.update_or_create(school=self.school, defaults={"parent_orders": True,
                                                                            "collection_point": "Bursary"})
        self.client.post(reverse("store:shop"), {"student": self.student.pk, f"q{v.pk}": "3", "note": "Size 10"})
        o = ParentOrder.objects.get(student=self.student)
        self.assertEqual(Variant.objects.get(pk=v.pk).stock, 20)  # stock only moves when paid and collected
        # can't order for someone else's child
        self.client.post(reverse("store:shop"), {"student": self.classmate.pk, f"q{v.pk}": "1"})
        self.assertEqual(ParentOrder.objects.count(), 1)
        self.login(self.head())
        self.client.post(reverse("store:orders"), {"order": o.pk, "action": "ready"})
        self.assertTrue(Notification.objects.filter(user=self.parent, title__contains="ready").exists())
        self.client.post(reverse("store:orders"), {"order": o.pk, "action": "collected", "method": "cash"})
        o.refresh_from_db()
        self.assertEqual(o.status, "collected")
        self.assertEqual(o.sale.total_kobo, 3 * v.price_kobo)
        self.assertEqual(Variant.objects.get(pk=v.pk).stock, 17)
        # stock fell below the reorder level → managers alerted
        self.assertTrue(Notification.objects.filter(title__startswith="Low stock").exists())
        page = self.client.get(reverse("store:customers") + f"?student={self.student.pk}")
        self.assertContains(page, o.sale.number)

    def test_reports_and_settings(self):
        self.login(self.head())
        r = self.client.get(reverse("store:reports"))
        self.assertEqual(r.status_code, 200)
        self.assertIn("text/csv", self.client.get(reverse("store:reports") + "?export=csv")["Content-Type"])
        self.client.post(reverse("store:settings"), {"parent_orders": "1", "receipt_note": "Exchange within 7 days"})
        self.assertTrue(StoreSettings.objects.get(school=self.school).parent_orders)
        sale = Sale.objects.filter(school=self.school).first()
        if sale:
            self.assertContains(self.client.get(reverse("store:sale", args=[sale.pk])), "Exchange within 7 days")

    def test_store_admin_pages_closed_to_others(self):
        for u in (self.teacher, self.parent):
            self.login(u)
            for name in ("suppliers", "purchase_orders", "orders", "customers", "reports", "settings"):
                self.assertEqual(self.client.get(reverse(f"store:{name}")).status_code, 403, (u, name))
