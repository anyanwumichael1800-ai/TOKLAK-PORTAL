"""Support-ticket rules. Views (school side and platform console) call these, so
the scoping, auditing and notifications live in one place."""
from datetime import timedelta

from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from apps.core import audit
from apps.notifications.services import notify

from .models import SupportReply, SupportTicket

DAILY_TICKET_LIMIT = 20


class SupportError(Exception):
    pass


def can_see_all(membership):
    """School managers (settings + user management) see every ticket of their school."""
    return membership.has_perm("settings.view") and membership.has_perm("users.manage")


def visible_tickets(membership):
    qs = SupportTicket.objects.for_school(membership.school).select_related("created_by")
    if not can_see_all(membership):
        qs = qs.filter(created_by=membership.user)
    return qs


def create_ticket(*, membership, subject, message, category, request=None):
    subject, message = (subject or "").strip(), (message or "").strip()
    if not subject or not message:
        raise SupportError("Please give a subject and describe what you need.")
    if category not in dict(SupportTicket.CATEGORY_CHOICES):
        raise SupportError("Please choose a category.")
    since = timezone.now() - timedelta(days=1)
    if SupportTicket.objects.filter(created_by=membership.user, created_at__gte=since).count() >= DAILY_TICKET_LIMIT:
        raise SupportError("You have sent a lot of tickets today. Please add to an existing ticket instead.")
    t = SupportTicket.objects.create(school=membership.school, created_by=membership.user, subject=subject[:160],
                                     message=message[:5000], category=category)
    audit.record("help.ticket_created", request=request, actor=membership.user, school=membership.school, target=t,
                 summary=f"Support ticket #{t.pk}: {t.subject}"[:255])
    return t


@transaction.atomic
def member_reply(*, membership, ticket, body, request=None):
    body = (body or "").strip()
    if not body:
        raise SupportError("Write a reply first.")
    if ticket.school_id != membership.school_id:
        raise SupportError("Ticket not found.")
    r = SupportReply.objects.create(ticket=ticket, author=membership.user, body=body[:5000], from_platform=False)
    ticket.status = SupportTicket.OPEN  # a member reply (re)opens it for the platform team
    ticket.save(update_fields=["status", "updated_at"])
    audit.record("help.ticket_replied", request=request, actor=membership.user, school=ticket.school, target=ticket,
                 summary=f"Reply on support ticket #{ticket.pk}")
    return r


@transaction.atomic
def platform_reply(*, user, ticket, body, request=None):
    body = (body or "").strip()
    if not body:
        raise SupportError("Write a reply first.")
    if not user.is_platform_admin:
        raise SupportError("Only the TOKLAK team can reply here.")
    r = SupportReply.objects.create(ticket=ticket, author=user, body=body[:5000], from_platform=True)
    ticket.status = SupportTicket.ANSWERED
    ticket.save(update_fields=["status", "updated_at"])
    audit.record("help.ticket_answered", request=request, actor=user, school=ticket.school, target=ticket,
                 summary=f"TOKLAK support replied on ticket #{ticket.pk}")
    if ticket.created_by_id:
        notify([ticket.created_by], school=ticket.school, category="messages",
               title=f"TOKLAK support replied: {ticket.subject}"[:160], body=body[:300],
               url=reverse("help:ticket", args=[ticket.pk]))
    return r


def close_ticket(*, ticket, actor, request=None, by_platform=False):
    if ticket.status == SupportTicket.CLOSED:
        return ticket
    ticket.status = SupportTicket.CLOSED
    ticket.save(update_fields=["status", "updated_at"])
    audit.record("help.ticket_closed", request=request, actor=actor, school=ticket.school, target=ticket,
                 summary=f"Support ticket #{ticket.pk} closed" + (" by TOKLAK support" if by_platform else ""))
    return ticket
