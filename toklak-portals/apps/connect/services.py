"""School Connect: who may message whom, conversations, announcements, moderation.

Messaging rules (checked on the server every time):
* Staff (any role other than parent/student) may message anyone in the school.
* Parents may message the school office (people who can manage users or post
  announcements) and the teachers of their verified children's current classes.
* Students may message their own class and subject teachers.
* Parents never message other parents or students; students never message
  students. This protects children and families' privacy.
"""
import hashlib
import time

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.academics.access import current_year
from apps.academics.models import ClassSubject, Enrollment, SchoolClass
from apps.accounts.models import Membership, User
from apps.core import audit
from apps.familylink.access import own_student_record, visible_children
from apps.notifications.services import guardian_users, members_with_perm, notify

from .models import Announcement, Conversation, Message, MessageAttachment, MessageReport, Participant

NON_STAFF_ROLES = ("parent", "student")
OFFICE_PERMS = ("users.manage", "announcements.post")


class ConnectError(Exception):
    """A rule was broken. Message is safe to show."""


def membership_of(user, school):
    return Membership.objects.filter(user=user, school=school, status=Membership.ACTIVE).select_related("role").first()


def is_staff_member(m):
    return m is not None and m.role.key not in NON_STAFF_ROLES


def _teachers_of_classes(school, class_ids):
    ct = SchoolClass.objects.filter(school=school, pk__in=class_ids).exclude(class_teacher=None).values_list(
        "class_teacher_id", flat=True)
    st = ClassSubject.objects.filter(school=school, school_class_id__in=class_ids).exclude(teacher=None).values_list(
        "teacher_id", flat=True)
    return set(ct) | set(st)


def _current_class_ids(students, school):
    year = current_year(school)
    if year is None:
        return set()
    return set(Enrollment.objects.filter(student__in=students, academic_year=year, status=Enrollment.ACTIVE)
               .values_list("school_class_id", flat=True))


def office_user_ids(school):
    return set(Membership.objects.filter(school=school, status=Membership.ACTIVE,
                                         role__permissions__code__in=OFFICE_PERMS).values_list("user_id", flat=True))


def allowed_contact_ids(user, school):
    """Every user id this person may start a conversation with in this school."""
    m = membership_of(user, school)
    if m is None:
        return set()
    members = set(Membership.objects.filter(school=school, status=Membership.ACTIVE).values_list("user_id", flat=True))
    if is_staff_member(m):
        ids = members
    else:
        ids = set()
        children = list(visible_children(user, school))
        if children:
            ids |= office_user_ids(school)
            ids |= _teachers_of_classes(school, _current_class_ids(children, school))
        own = own_student_record(user, school)
        if own is not None:
            ids |= _teachers_of_classes(school, _current_class_ids([own], school))
        # Whatever the relationship, a non-staff member may only reach staff.
        staff = set(Membership.objects.filter(school=school, status=Membership.ACTIVE)
                    .exclude(role__key__in=NON_STAFF_ROLES).values_list("user_id", flat=True))
        ids &= staff
    ids.discard(user.pk)
    return ids & members


def contacts(user, school):
    return User.objects.filter(pk__in=allowed_contact_ids(user, school)).order_by("full_name")


# ================================================================ conversations

@transaction.atomic
def start_conversation(*, sender, school, recipient, body, subject="", request=None):
    if recipient.pk not in allowed_contact_ids(sender, school):
        raise ConnectError("You can't message this person.")
    body = (body or "").strip()
    if not body:
        raise ConnectError("Write a message.")
    # Reuse an existing one-to-one conversation between the same two people.
    convo = None
    for c in (Conversation.objects.filter(school=school, participants__user=sender)
              .filter(participants__user=recipient).distinct()):
        if set(c.participants.values_list("user_id", flat=True)) == {sender.pk, recipient.pk}:
            convo = c
            break
    if convo is None:
        convo = Conversation.objects.create(school=school, subject=subject.strip()[:160], created_by=sender)
        sm = membership_of(sender, school)
        screened = (sm is not None and not is_staff_member(sm) and chat_settings(recipient, school).message_requests)
        Participant.objects.create(school=school, conversation=convo, user=sender)
        Participant.objects.create(school=school, conversation=convo, user=recipient,
                                   request_status="pending" if screened else "")
    send_message(sender=sender, conversation=convo, body=body, request=request)
    return convo


def _participant(user, conversation):
    return Participant.objects.filter(conversation=conversation, user=user).first()


@transaction.atomic
def send_message(*, sender, conversation, body, request=None, files=(), voice=None):
    if membership_of(sender, conversation.school) is None:
        raise ConnectError("You're no longer a member of this school.")
    if conversation.kind == Conversation.CLASS_GROUP:
        if not can_post_in_group(sender, conversation):
            raise ConnectError("Only teachers can post in this class group.")
        me = _ensure_participant(sender, conversation)
        others = [u for u in group_members(conversation) if u.pk != sender.pk]
    else:
        me = _participant(sender, conversation)
        if me is None:
            raise ConnectError("You're not in this conversation.")
        other_ps = list(conversation.participants.exclude(user=sender).select_related("user"))
        others = [p.user for p in other_ps]
        if not any(membership_of(u, conversation.school) for u in others):
            raise ConnectError("The other person is no longer at this school.")
        if any(p.request_status == "declined" for p in other_ps):
            raise ConnectError("This person isn't accepting messages from you here. Please contact the school office.")
        if me.request_status == "pending":  # replying accepts the request
            me.request_status = ""
            me.save(update_fields=["request_status", "updated_at"])
    body = (body or "").strip()
    files = [f for f in files if f]
    if len(files) > 4:
        raise ConnectError("Attach up to 4 files per message.")
    if not body and not files and not voice:
        raise ConnectError("Write a message.")
    if len(body) > 4000:
        raise ConnectError("Messages can be up to 4,000 characters.")
    msg = Message.objects.create(school=conversation.school, conversation=conversation, sender=sender, body=body)
    from apps.core.files import FileRejected, store_upload
    for f in files:
        try:
            stored = store_upload(f, school=conversation.school, owner=sender, purpose="message",
                                  allowed_kinds=("image", "pdf"))
        except FileRejected as exc:
            raise ConnectError(str(exc)) from exc
        MessageAttachment.objects.create(school=conversation.school, message=msg, file=stored)
    if voice:
        try:
            stored = store_upload(voice, school=conversation.school, owner=sender, purpose="message",
                                  allowed_kinds=("audio", "video"))
        except FileRejected as exc:
            raise ConnectError(str(exc)) from exc
        if stored.size > 10 * 1024 * 1024:
            raise ConnectError("Voice notes can be up to about 5 minutes.")
        MessageAttachment.objects.create(school=conversation.school, message=msg, file=stored, is_voice=True)
    now = timezone.now()
    Conversation.objects.filter(pk=conversation.pk).update(last_message_at=now, updated_at=now)
    me.last_read_at = now
    me.save(update_fields=["last_read_at", "updated_at"])
    window = int(time.time() // 900)  # at most one notification per conversation per 15 minutes
    from django.urls import reverse
    title = (f"New post in {conversation.school_class.name} class group" if conversation.kind == Conversation.CLASS_GROUP
             else f"New message from {sender.full_name}")
    if conversation.kind != Conversation.CLASS_GROUP and any(
            p.request_status == "pending" for p in conversation.participants.exclude(user=sender)):
        title = f"Message request from {sender.full_name}"
    notify([u for u in others if membership_of(u, conversation.school)], school=conversation.school,
           category="messages", title=title, body=(body or "Sent an attachment")[:140],
           url=reverse("connect:conversation", args=[conversation.pk]),
           dedupe_key=f"msg:{conversation.pk}:{window}")
    return msg


def mark_read(user, conversation):
    if conversation.kind == Conversation.CLASS_GROUP:
        _ensure_participant(user, conversation)
    Participant.objects.filter(conversation=conversation, user=user).update(last_read_at=timezone.now())


def can_read(user, conversation):
    if conversation.kind == Conversation.CLASS_GROUP:
        return is_group_member(user, conversation)
    return _participant(user, conversation) is not None and membership_of(user, conversation.school) is not None


def inbox(user, school):
    rows = []
    for g in my_groups(user, school):
        p = _participant(user, g)
        last = g.messages.order_by("-created_at").first()
        unread = g.messages.exclude(sender=user)
        if p and p.last_read_at:
            unread = unread.filter(created_at__gt=p.last_read_at)
        rows.append({"c": g, "others": [], "group": True, "last": last, "unread": unread.count()})
    for p in Participant.objects.filter(user=user, school=school, conversation__kind=Conversation.DIRECT,
                                        request_status="").select_related("conversation") \
            .order_by("-conversation__last_message_at"):
        c = p.conversation
        others = [x.user for x in c.participants.exclude(user=user).select_related("user")]
        last = c.messages.order_by("-created_at").first()
        unread = c.messages.exclude(sender=user).filter(
            created_at__gt=p.last_read_at) if p.last_read_at else c.messages.exclude(sender=user)
        rows.append({"c": c, "others": others, "group": False, "last": last, "unread": unread.count()})
    return rows


def unread_conversations(user, school):
    return sum(1 for r in inbox(user, school) if r["unread"])


# ================================================================ moderation

@transaction.atomic
def report_message(*, reporter, message, reason, request=None):
    if not can_read(reporter, message.conversation):
        raise ConnectError("You can only report messages in your own conversations.")
    if message.sender_id == reporter.pk:
        raise ConnectError("You can't report your own message.")
    if not reason.strip():
        raise ConnectError("Say what's wrong with this message.")
    try:
        with transaction.atomic():
            rep = MessageReport.objects.create(school=message.school, message=message, reporter=reporter,
                                               reason=reason.strip()[:300])
    except IntegrityError as exc:
        raise ConnectError("You've already reported this message.") from exc
    from django.urls import reverse
    notify([u for u in members_with_perm(message.school, "connect.moderate") if u.pk != message.sender_id],
           school=message.school, category="messages", title="A message was reported",
           body="Please review it in School Connect → Reports.", url=reverse("connect:reports"),
           dedupe_key=f"report:{rep.pk}")
    audit.record("connect.message_reported", request=request, school=message.school, target=message,
                 summary="A message was reported for review")
    return rep


@transaction.atomic
def resolve_report(*, moderator_membership, report, hide, note="", request=None):
    if not moderator_membership.has_perm("connect.moderate") or report.school_id != moderator_membership.school_id:
        raise ConnectError("You can't moderate messages.")
    if report.status != MessageReport.OPEN:
        raise ConnectError("This report has already been handled.")
    now = timezone.now()
    msg = report.message
    if hide:
        msg.hidden_at, msg.hidden_by, msg.hidden_reason = now, moderator_membership.user, note.strip()[:200]
        msg.save(update_fields=["hidden_at", "hidden_by", "hidden_reason", "updated_at"])
        MessageReport.objects.filter(message=msg, status=MessageReport.OPEN).update(
            status=MessageReport.HIDDEN, resolved_by=moderator_membership.user, resolved_at=now)
    else:
        report.status, report.resolved_by, report.resolved_at = MessageReport.DISMISSED, moderator_membership.user, now
        report.save(update_fields=["status", "resolved_by", "resolved_at", "updated_at"])
    audit.record("connect.message_hidden" if hide else "connect.report_dismissed", request=request,
                 school=report.school, target=msg, summary=("Hid a reported message" if hide else
                                                            "Dismissed a message report") + (f": {note}" if note else ""))


# ================================================================ announcements

def resolve_audience(school, audience, class_ids=()):
    members = Membership.objects.filter(school=school, status=Membership.ACTIVE).select_related("user", "role")
    if audience == Announcement.EVERYONE:
        return {m.user for m in members}
    if audience == Announcement.STAFF:
        return {m.user for m in members if m.role.key not in NON_STAFF_ROLES}
    from apps.students.models import Student
    if audience == Announcement.PARENTS:
        students = Student.objects.filter(school=school, status=Student.ACTIVE)
        return set(guardian_users(students)) & {m.user for m in members}
    if audience == Announcement.STUDENTS:
        ids = Student.objects.filter(school=school, status=Student.ACTIVE).exclude(user=None).values_list("user_id",
                                                                                                         flat=True)
        return {m.user for m in members if m.user_id in set(ids)}
    if audience == Announcement.CLASSES:
        year = current_year(school)
        if year is None or not class_ids:
            return set()
        students = Student.objects.filter(school=school, status=Student.ACTIVE, enrollments__academic_year=year,
                                          enrollments__status=Enrollment.ACTIVE,
                                          enrollments__school_class_id__in=class_ids).distinct()
        users = set(guardian_users(students))
        users |= {s.user for s in students if s.user_id}
        teacher_ids = _teachers_of_classes(school, class_ids)
        users |= {m.user for m in members if m.user_id in teacher_ids}
        return users & {m.user for m in members}
    raise ConnectError("Unknown audience.")


def normalise(text):
    """Same text whether it came from a textarea (CRLF) or a hidden field (LF)."""
    return (text or "").replace("\r\n", "\n").replace("\r", "\n").strip()


def fingerprint(title, body, recipients):
    """Ties a confirmation to the exact message and recipient list shown."""
    raw = title + "\x00" + body + "\x00" + ",".join(str(u.pk) for u in sorted(recipients, key=lambda u: u.pk))
    return hashlib.sha256(raw.encode()).hexdigest()


@transaction.atomic
def send_announcement(*, membership, title, body, audience, class_ids, confirmed_fingerprint, request=None):
    if not membership.has_perm("announcements.post"):
        raise ConnectError("You can't post announcements.")
    title, body = title.strip(), normalise(body)
    if not title or not body:
        raise ConnectError("An announcement needs a title and a message.")
    school = membership.school
    class_ids = list(SchoolClass.objects.filter(school=school, pk__in=class_ids).values_list("pk", flat=True))
    recipients = resolve_audience(school, audience, class_ids)
    if not recipients:
        raise ConnectError("Nobody would receive this announcement.")
    if fingerprint(title, body, recipients) != confirmed_fingerprint:
        raise ConnectError("The message or the list of recipients changed since you reviewed it. Please check and "
                           "confirm again.")
    a = Announcement.objects.create(school=school, title=title, body=body, audience=audience,
                                    author=membership.user, sent_at=timezone.now())
    a.classes.set(class_ids)
    a.recipients.set(recipients)
    from django.urls import reverse
    notify(recipients, school=school, category="announcements", title=title, body=body[:300],
           url=reverse("connect:announcement", args=[a.pk]), dedupe_key=f"ann:{a.pk}")
    audit.record("connect.announcement_sent", request=request, school=school, target=a,
                 summary=f"Announcement “{title[:80]}” to {len(recipients)} people ({a.get_audience_display()})")
    return a


def visible_announcements(user, school):
    return Announcement.objects.filter(school=school, recipients=user).select_related("author")



# ================================================================ class groups

def _ensure_participant(user, conversation):
    p, _ = Participant.objects.get_or_create(school=conversation.school, conversation=conversation, user=user)
    return p


def class_group(school_class):
    g, _ = Conversation.objects.get_or_create(
        school=school_class.school, school_class=school_class,
        defaults={"kind": Conversation.CLASS_GROUP, "subject": f"{school_class.name} class group"})
    return g


def group_teacher_ids(conversation):
    return _teachers_of_classes(conversation.school, [conversation.school_class_id])


def group_guardian_users(conversation):
    from apps.students.models import Student
    year = current_year(conversation.school)
    if year is None:
        return []
    students = Student.objects.filter(school=conversation.school, status=Student.ACTIVE,
                                      enrollments__academic_year=year, enrollments__status=Enrollment.ACTIVE,
                                      enrollments__school_class_id=conversation.school_class_id).distinct()
    return guardian_users(students)


def group_members(conversation):
    """Teachers of the class + verified guardians of its current students (no students: they
    aren't mixed with adults in group chats). Moderators can read but aren't members."""
    ids = group_teacher_ids(conversation)
    users = {u for u in User.objects.filter(pk__in=ids)}
    users |= set(group_guardian_users(conversation))
    return [u for u in users if membership_of(u, conversation.school)]


def is_group_member(user, conversation):
    if membership_of(user, conversation.school) is None:
        return False
    if user.pk in group_teacher_ids(conversation):
        return True
    if any(u.pk == user.pk for u in group_guardian_users(conversation)):
        return True
    m = membership_of(user, conversation.school)
    return m.has_perm("connect.moderate")  # office/moderators may read and moderate


def can_post_in_group(user, conversation):
    m = membership_of(user, conversation.school)
    if m is None or not is_group_member(user, conversation):
        return False
    if is_staff_member(m):
        return True
    return conversation.parents_can_post


def my_groups(user, school):
    m = membership_of(user, school)
    if m is None:
        return []
    from apps.familylink.access import visible_children
    class_ids = set()
    if is_staff_member(m):
        from apps.academics.access import teacher_class_ids
        class_ids |= teacher_class_ids(user, school)
    children = list(visible_children(user, school))
    if children:
        class_ids |= _current_class_ids(children, school)
    classes = SchoolClass.objects.filter(school=school, pk__in=class_ids, is_active=True)
    return [class_group(c) for c in classes]


# ================================================================ attachments

def can_view_attachment(user, school, stored):
    att = MessageAttachment.objects.filter(file=stored, school=school).select_related("message__conversation").first()
    if att is None or att.message.hidden_at is not None:
        return False
    return can_read(user, att.message.conversation)



# ================================================================ 0.14: settings, requests, search
def chat_settings(user, school):
    from .models import ConnectSettings
    obj, _ = ConnectSettings.objects.get_or_create(school=school, user=user)
    return obj


def requests_for(user, school):
    return (Participant.objects.filter(user=user, school=school, request_status="pending",
                                       conversation__kind=Conversation.DIRECT)
            .select_related("conversation").order_by("-conversation__last_message_at"))


def decide_request(*, user, participant, accept, request=None):
    if participant.user_id != user.pk or participant.request_status != "pending":
        raise ConnectError("Nothing to decide.")
    participant.request_status = "" if accept else "declined"
    participant.save(update_fields=["request_status", "updated_at"])
    audit.record("connect.request_" + ("accepted" if accept else "declined"), request=request,
                 school=participant.school, target=participant.conversation, summary="Message request decided")


def search(user, school, q):
    """Messages matching q in conversations this person can read (newest first)."""
    q = (q or "").strip()
    if len(q) < 2:
        return []
    direct = Conversation.objects.filter(school=school, participants__user=user, participants__request_status="")
    groups = [g.pk for g in my_groups(user, school)]
    return list(Message.objects.filter(school=school, hidden_at__isnull=True, body__icontains=q)
                .filter(models_q(conversation__in=direct) | models_q(conversation_id__in=groups))
                .select_related("sender", "conversation__school_class").order_by("-created_at")[:60])


def models_q(**kw):
    from django.db.models import Q
    return Q(**kw)
