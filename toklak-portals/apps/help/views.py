"""Help & Documentation (module "help"): help centre, articles, release notes,
system status and support tickets. Every view needs help.view."""
from django.conf import settings
from django.contrib import messages
from django.core.paginator import Paginator
from django.db import connection
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import NoReverseMatch, reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from apps.accounts.decorators import require_perm
from apps.core.integrations import is_configured
from apps.navigation.registry import MODULES, MODULES_BY_SLUG

from . import content, services
from .models import SupportReply, SupportTicket
from .render import render_body, render_markdown

PERM = "help.view"

CATEGORY_SLUGS = {  # URL slug -> content category
    "getting-started": "getting-started", "guides": "guide", "tutorials": "tutorial", "faqs": "faq",
}
CATEGORY_URL = {v: k for k, v in CATEGORY_SLUGS.items()}


def _module_url(membership, slug):
    module = MODULES_BY_SLUG.get(slug)
    if not module or not module.url_name or not membership.has_perm(module.view_permission):
        return ""
    try:
        return reverse(module.url_name)
    except NoReverseMatch:
        return ""


def _for_member(membership, articles):
    """Articles meant for this role (empty roles = everyone)."""
    key = membership.role.key
    return [a for a in articles if not a["roles"] or key in a["roles"]]


@require_perm(PERM)
def home(request):
    m = request.membership
    q = request.GET.get("q", "").strip()[:200]
    results = content.search(q, limit=12) if q else []
    mine = content.for_role(m.role.key)
    other_started = [a for a in content.by_category("getting-started") if a["slug"] != mine["slug"]]
    my_guides = [a for a in content.by_category("guide") if m.has_perm(f"{a['module']}.view")]
    return render(request, "help/home.html", {
        "q": q, "results": results, "mine": mine, "other_started": other_started,
        "my_guides": my_guides,
        "tutorials": _for_member(m, content.by_category("tutorial"))[:6],
        "faqs": _for_member(m, content.by_category("faq"))[:6],
        "counts": {c.replace("-", "_"): len(content.by_category(c)) for c in content.CATEGORIES},
        "open_tickets": services.visible_tickets(m).exclude(status=SupportTicket.CLOSED).count(),
    })


@require_perm(PERM)
def category(request, cat):
    key = CATEGORY_SLUGS.get(cat)
    if key is None:
        raise Http404
    m = request.membership
    articles = content.by_category(key)
    if key == "guide":
        order = {mod.slug: i for i, mod in enumerate(MODULES)}
        articles = sorted(articles, key=lambda a: order.get(a["module"], 999))
    rows = [{"a": a, "for_you": (not a["roles"] or m.role.key in a["roles"]),
             "can_open": bool(a["module"]) and m.has_perm(f"{a['module']}.view")} for a in articles]
    return render(request, "help/category.html", {
        "cat": cat, "title": content.CATEGORIES[key], "rows": rows, "is_guides": key == "guide",
    })


@require_perm(PERM)
def article(request, slug):
    a = content.get(slug)
    if a is None:
        raise Http404
    m = request.membership
    module = MODULES_BY_SLUG.get(a["module"])
    related = [r for r in content.for_module(a["module"]) if r["slug"] != slug] if a["module"] else []
    for r in content.search(a["title"], limit=6):
        if r["slug"] != slug and r not in related:
            related.append(r)
    return render(request, "help/article.html", {
        "a": a, "body": render_body(a["body"]), "module": module,
        "module_url": _module_url(m, a["module"]) if module else "",
        "related": related[:5], "category_url": CATEGORY_URL[a["category"]],
        "category_name": content.CATEGORIES[a["category"]],
        "omega": m.has_perm("ai_workspace.view"),
    })


def _read_doc(relative):
    path = settings.BASE_DIR / relative
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    return render_markdown(text)


@require_perm(PERM)
def release_notes(request):
    docs = [
        {"title": _("Release notes"), "html": _read_doc("RELEASE_NOTES.md")},
        {"title": _("Changelog"), "html": _read_doc("docs/CHANGELOG.md")},
    ]
    return render(request, "help/release_notes.html", {"docs": docs})


def _database_ok():
    try:
        with connection.cursor() as cur:
            cur.execute("SELECT 1")
            return cur.fetchone()[0] == 1
    except Exception:  # noqa: BLE001 - the page must report, never crash
        return False


def _service_checks():
    """(name, ok, on_text, off_text). Presence of credentials only: never values."""
    from apps.ai import llm
    from apps.notifications import channels, push

    def safe(fn):
        try:
            return bool(fn())
        except Exception:  # noqa: BLE001
            return False

    return [
        (_("Database"), _database_ok(), _("Working: your school's records are reachable."),
         _("Not reachable right now. Please try again in a minute, then contact support.")),
        (_("Omega AI"), safe(llm.enabled), _("Switched on."),
         _("Not set up yet: Omega can't answer. Spreadsheet import still works.")),
        (_("Email"), safe(lambda: is_configured("resend")), _("Switched on: invitations and notices can be emailed."),
         _("Not set up yet: notices appear in the app only.")),
        (_("SMS"), safe(channels.sms_enabled), _("Switched on."), _("Not set up yet: no text messages are sent.")),
        (_("WhatsApp"), safe(channels.whatsapp_enabled), _("Switched on."),
         _("Not set up yet: no WhatsApp messages are sent.")),
        (_("Push notifications"), safe(push.enabled), _("Switched on: phones and computers can get alerts."),
         _("Not set up yet.")),
        (_("File storage (photos, PDFs)"),
         safe(lambda: getattr(settings, "FILE_STORAGE", "local") == "supabase" and is_configured("supabase")),
         _("Switched on: files are kept in private cloud storage."),
         _("Files are kept on the server's own disk, not in cloud storage yet.")),
        (_("Subscription payments (Paystack)"), safe(lambda: is_configured("paystack")),
         _("Switched on. Paystack is only for TOKLAK subscriptions, never school fees."),
         _("Not set up yet: contact support to pay for your plan by transfer.")),
        (_("Video calls"), safe(lambda: is_configured("daily")), _("Switched on."), _("Not set up yet.")),
        (_("Bus route maps"), True,
         _("Switched on: Google Maps.") if safe(lambda: is_configured("google_maps"))
         else _("Switched on: free OpenStreetMap maps (add a Google Maps key to use Google Maps instead)."), ""),
    ]


@require_perm(PERM)
def status(request):
    checks = [{"name": n, "ok": ok, "text": on if ok else off} for n, ok, on, off in _service_checks()]
    return render(request, "help/status.html", {
        "checks": checks, "checked_at": timezone.now(), "db_ok": checks[0]["ok"],
        "all_ok": all(c["ok"] for c in checks),
    })


@require_perm(PERM)
def contact(request):
    m = request.membership
    form = {"subject": "", "message": "", "category": SupportTicket.QUESTION}
    if request.method == "POST":
        form = {k: request.POST.get(k, "") for k in form}
        try:
            t = services.create_ticket(membership=m, subject=form["subject"], message=form["message"],
                                       category=form["category"], request=request)
        except services.SupportError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, _("Thank you. Your ticket has been sent to the TOKLAK team."))
            return redirect("help:ticket", pk=t.pk)
    return render(request, "help/contact.html", {
        "form": form, "categories": SupportTicket.CATEGORY_CHOICES,
        "support_email": getattr(settings, "SUPPORT_EMAIL", "") or "",
        "recent": services.visible_tickets(m).filter(created_by=request.user)[:5],
    })


@require_perm(PERM)
def tickets(request):
    m = request.membership
    qs = services.visible_tickets(m)
    st = request.GET.get("status", "")
    if st in dict(SupportTicket.STATUS_CHOICES):
        qs = qs.filter(status=st)
    page = Paginator(qs, 25).get_page(request.GET.get("page"))
    return render(request, "help/tickets.html", {
        "page": page, "status": st, "statuses": SupportTicket.STATUS_CHOICES,
        "see_all": services.can_see_all(m),
    })


@require_perm(PERM)
def ticket(request, pk):
    m = request.membership
    t = get_object_or_404(services.visible_tickets(m), pk=pk)
    return render(request, "help/ticket.html", {
        "t": t, "replies": SupportReply.objects.filter(ticket=t).select_related("author"),
        "can_close": t.status != SupportTicket.CLOSED,
    })


@require_perm(PERM)
@require_POST
def ticket_reply(request, pk):
    m = request.membership
    t = get_object_or_404(services.visible_tickets(m), pk=pk)
    try:
        services.member_reply(membership=m, ticket=t, body=request.POST.get("body", ""), request=request)
        messages.success(request, _("Reply sent."))
    except services.SupportError as exc:
        messages.error(request, str(exc))
    return redirect("help:ticket", pk=t.pk)


@require_perm(PERM)
@require_POST
def ticket_close(request, pk):
    m = request.membership
    t = get_object_or_404(services.visible_tickets(m), pk=pk)
    services.close_ticket(ticket=t, actor=request.user, request=request)
    messages.success(request, _("Ticket closed. Reply any time to reopen it."))
    return redirect("help:ticket", pk=t.pk)
