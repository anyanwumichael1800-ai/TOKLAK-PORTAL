"""Send an invitation link by the best channel: email if the invitation has an
email address, otherwise WhatsApp, then SMS. Tells the inviter what happened."""
from django.contrib import messages
from django.urls import reverse

from apps.core.email import send_email
from apps.notifications import channels


def deliver_invitation(request, inv, what):
    link = request.build_absolute_uri(reverse("accounts:accept_invite", args=[inv.token]))
    school = inv.school.name
    via = None
    if getattr(inv.school, "is_demo", False):
        messages.info(request, f"Demo school: nothing is sent. Share this link yourself: {link}")
        return None
    if inv.email:
        if send_email(inv.email, f"You're invited to {school} on TOKLAK PORTALS",
                      f"{school} has invited you to {what} on TOKLAK PORTALS.\n\n"
                      f"Create your account here (valid 7 days): {link}"):
            via = f"emailed to {inv.email}"
    elif inv.phone:
        ok, _ = channels.send_whatsapp(inv.phone, f"{school} invited you to TOKLAK PORTALS",
                                       f"Create your account to {what} (valid 7 days): {link}")
        if ok:
            via = f"sent by WhatsApp to {inv.phone}"
        else:
            ok, _ = channels.send_sms(inv.phone, f"{school} invited you to TOKLAK PORTALS. Create your account "
                                                 f"(valid 7 days): {link}")
            via = f"sent by SMS to {inv.phone}" if ok else None
    if via:
        messages.success(request, f"Invitation {via}.")
    else:
        messages.warning(request, f"Invitation created, but it couldn't be sent automatically. Share this link "
                                  f"with {inv.contact} yourself: {link}")
    return via
