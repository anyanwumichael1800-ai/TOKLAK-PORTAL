"""Omega on WhatsApp for staff (when the school switches it on in Omega settings).

Same Omega, same permissions as in the app: the linked number acts as that staff member. Proposals are confirmed
by replying YES (or cancelled with NO). Anything about money, results, roles, student status or announcements
must still be confirmed in the app, never by a WhatsApp reply. Configured, not verified live until tested with a
real WhatsApp Business number."""
from apps.accounts.models import Membership

YES = {"YES", "Y", "OK", "CONFIRM", "BẸẸNI", "EE", "EH"}
NO = {"NO", "N", "CANCEL", "RARA", "MBA", "A'A"}
TITLE = "WhatsApp chat"


def staff_membership(user):
    """The member record Omega acts as on WhatsApp, or None."""
    from apps.ai.control import settings_for
    from apps.connect.services import is_staff_member
    for m in (Membership.objects.filter(user=user, status=Membership.ACTIVE).select_related("school", "role")
              .order_by("-updated_at")):
        if is_staff_member(m) and m.has_perm("ai_workspace.view") and settings_for(m.school).whatsapp_staff:
            return m
    return None


def _conversation(m):
    from apps.ai.models import AIConversation
    conv = AIConversation.objects.filter(school=m.school, user=m.user, title=TITLE).first()
    return conv or AIConversation.objects.create(school=m.school, user=m.user, title=TITLE)


def _describe(a):
    from apps.ai.control import RISKY
    if a.tool in RISKY:
        return (f"Omega prepared this, but it must be confirmed in the TOKLAK PORTALS app (Omega → "
                f"{TITLE}):\n{a.summary[:700]}")
    return f"Omega wants to do this:\n{a.summary[:900]}\n\nReply YES to do it, or NO to cancel."


def handle(m, text):
    from apps.ai import services
    from apps.ai.control import RISKY
    from apps.ai.models import AIAction
    conv = _conversation(m)
    word = text.strip().upper().strip(" .!")
    pending = list(AIAction.objects.filter(conversation=conv, status=AIAction.PROPOSED).order_by("created_at"))
    if word in YES and pending:
        a = next((x for x in pending if x.tool not in RISKY), None)
        if a is None:
            return "That one has to be confirmed in the TOKLAK PORTALS app, not on WhatsApp."
        try:
            done = services.confirm_action(membership=m, action_id=a.pk)
        except services.AIError as exc:
            return f"⚠ {exc}"
        reply = "✓ " + str((done.result or {}).get("message", "Done."))
        if done.can_undo:
            reply += "\nYou can undo this in the app (Omega) for a few minutes."
        nxt = AIAction.objects.filter(conversation=conv, status=AIAction.PROPOSED).order_by("created_at").first()
        return reply + ("\n\n" + _describe(nxt) if nxt else "")
    if word in NO and pending:
        for a in pending:
            services.reject_action(membership=m, action_id=a.pk)
        return "Cancelled. Nothing was changed."
    try:
        reply, actions = services.ask(membership=m, conversation=conv, text=text)
    except services.AIError as exc:
        return f"⚠ {exc}"
    out = reply.content.strip()[:1500]
    first = next((a for a in actions if a.status == AIAction.PROPOSED), None)
    auto = [a for a in actions if a.status == AIAction.EXECUTED]
    for a in auto:
        out += f"\n✓ Done automatically: {a.summary.splitlines()[0][:200]}"
    if first:
        out += "\n\n" + _describe(first)
    return out[:3800]
