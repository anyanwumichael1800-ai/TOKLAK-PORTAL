from django.contrib import messages
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.accounts.decorators import require_perm
from apps.core.money import MoneyError, to_kobo
from apps.students.models import Student

from . import services
from .models import Product, Sale, StockMovement, Variant


def _int(v, default=0):
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


@require_perm("campus_store.view")
def home(request):
    manage = request.membership.has_perm("store.manage")
    if not manage:
        return redirect("finance:family")
    cat = request.GET.get("cat", "")
    products = Product.objects.filter(school=request.school).prefetch_related("variants")
    if cat:
        products = products.filter(category=cat)
    if request.method == "POST":
        variants = []
        for i in range(1, 7):
            label = request.POST.get(f"v{i}_label", "").strip()
            if label:
                variants.append((label, request.POST.get(f"v{i}_sku", ""), _int(request.POST.get(f"v{i}_stock")),
                                 _int(request.POST.get(f"v{i}_reorder"), 5)))
        try:
            p = services.create_product(membership=request.membership, name=request.POST.get("name", ""),
                                        category=request.POST.get("category", ""),
                                        price_kobo=to_kobo(request.POST.get("price", "")), variants=variants,
                                        description=request.POST.get("description", ""), request=request)
        except (services.StoreError, MoneyError) as exc:
            messages.error(request, str(exc))
            return redirect("store:home")
        messages.success(request, f"{p.name} added.")
        return redirect("store:product", pk=p.pk)
    return render(request, "store/home.html", {
        "products": products, "cat": cat, "categories": Product.CATEGORIES,
        "low": services.low_stock(request.school)[:20], "slots": range(1, 5),
        "today_sales": Sale.objects.filter(school=request.school, status=Sale.PAID)[:8]})


@require_perm("store.manage")
def product(request, pk):
    p = get_object_or_404(Product, pk=pk, school=request.school)
    if request.method == "POST":
        a = request.POST.get("action")
        try:
            if a in ("receive", "adjust"):
                v = get_object_or_404(Variant, pk=request.POST.get("variant"), product=p)
                if a == "receive":
                    services.receive(membership=request.membership, variant=v,
                                     quantity=_int(request.POST.get("quantity")), note=request.POST.get("note", ""),
                                     request=request)
                else:
                    services.adjust(membership=request.membership, variant=v,
                                    counted=_int(request.POST.get("counted"), -1), note=request.POST.get("note", ""),
                                    request=request)
            elif a == "toggle":
                p.is_active = not p.is_active
                p.save(update_fields=["is_active", "updated_at"])
            elif a == "price":
                p.price_kobo = to_kobo(request.POST.get("price", ""))
                if p.price_kobo <= 0:
                    raise services.StoreError("Price must be above ₦0.")
                p.save(update_fields=["price_kobo", "updated_at"])
            messages.success(request, "Saved.")
        except (services.StoreError, MoneyError) as exc:
            messages.error(request, str(exc))
        return redirect("store:product", pk=pk)
    return render(request, "store/product.html", {
        "p": p, "variants": p.variants.all(),
        "movements": StockMovement.objects.filter(variant__product=p).select_related("variant", "by")[:40]})


@require_perm("store.manage")
def pos(request):
    variants = Variant.objects.filter(school=request.school, product__is_active=True, stock__gt=0) \
        .select_related("product").order_by("product__name", "label")
    if request.method == "POST":
        items = [(v.pk, _int(request.POST.get(f"q{v.pk}"))) for v in variants if _int(request.POST.get(f"q{v.pk}")) > 0]
        student = None
        sid = request.POST.get("student", "").strip()
        if sid:
            student = Student.objects.filter(school=request.school, admission_number__iexact=sid).first()
            if student is None:
                messages.error(request, f"No student with admission number {sid}.")
                return redirect("store:pos")
        try:
            sale = services.sell(membership=request.membership, items=items, method=request.POST.get("method", ""),
                                 student=student, customer_name=request.POST.get("customer_name", ""),
                                 reference=request.POST.get("reference", ""), request=request)
        except services.StoreError as exc:
            messages.error(request, str(exc))
            return redirect("store:pos")
        messages.success(request, f"Sale {sale.number} recorded.")
        return redirect("store:sale", pk=sale.pk)
    return render(request, "store/pos.html", {"variants": variants, "methods": Sale.METHODS})


@require_perm("store.manage")
def sales(request):
    qs = Sale.objects.filter(school=request.school).select_related("student", "sold_by")
    return render(request, "store/sales.html", {"page": Paginator(qs, 40).get_page(request.GET.get("page"))})


@require_perm("campus_store.view")
def sale(request, pk):
    s = get_object_or_404(Sale.objects.select_related("student", "sold_by"), pk=pk, school=request.school)
    manage = request.membership.has_perm("store.manage")
    if not manage:
        from apps.familylink import access as fam
        own = fam.own_student_record(request.user, request.school)
        link = fam.link_for(request.user, request.school, s.student_id) if s.student_id else None
        if not s.student_id or not (fam.can_view(link, "fees") or (own and own.pk == s.student_id)):
            from django.http import Http404
            raise Http404
    return render(request, "store/sale.html", {"s": s, "lines": s.lines.select_related("variant__product"),
                                               "manage": manage})


@require_perm("store.manage")
@require_POST
def refund(request, pk):
    s = get_object_or_404(Sale, pk=pk, school=request.school)
    try:
        services.refund(membership=request.membership, sale=s, reason=request.POST.get("reason", ""), request=request)
        messages.success(request, "Refunded; stock returned to the shelf.")
    except services.StoreError as exc:
        messages.error(request, str(exc))
    return redirect("store:sale", pk=pk)
