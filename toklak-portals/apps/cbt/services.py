"""CBT rules.

* Teachers manage banks/tests for subjects they teach (or anyone with academics.manage).
* A student may only take published tests for their current class, inside the open window,
  within their attempt limit. Each attempt gets its own random question set and option order.
* The deadline is fixed on the server when the attempt starts (duration, capped by closing time);
  answers after it are ignored and the attempt is submitted automatically.
* Scores can be sent to the linked CA/exam column on the results sheet (scaled), while the sheet
  is still editable.
"""
import csv
import io
import random
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from apps.academics.access import active_enrollment
from apps.academics.models import ClassSubject
from apps.core import audit

from .models import LETTERS, Attempt, Question, QuestionBank, Test


class CBTError(Exception):
    pass


def can_manage_subject(m, subject, school_class=None):
    if m.has_perm("academics.manage"):
        return True
    qs = ClassSubject.objects.filter(subject=subject, teacher=m.user, school=m.school)
    if school_class is not None:
        qs = qs.filter(school_class=school_class)
    return qs.exists()


def _need(m, subject, school_class=None):
    if not can_manage_subject(m, subject, school_class):
        raise CBTError("You can only manage CBT for subjects you teach.")


# ---------------------------------------------------------------- banks & questions

def create_bank(*, membership, subject, name, request=None):
    _need(membership, subject)
    b = QuestionBank.objects.create(school=membership.school, subject=subject, name=name.strip()[:120] or str(subject),
                                    created_by=membership.user)
    audit.record("cbt.bank_created", request=request, school=b.school, target=b, summary=f"Question bank {b}")
    return b


def add_question(*, membership, bank, text, options, correct, marks=1, topic="", explanation="", ai=False):
    _need(membership, bank.subject)
    options = [str(o).strip()[:500] for o in options if str(o).strip()]
    if not str(text).strip() or not 2 <= len(options) <= 5:
        raise CBTError("A question needs text and 2 to 5 options.")
    if not 0 <= int(correct) < len(options):
        raise CBTError("Choose which option is correct.")
    if not 1 <= int(marks) <= 20:
        raise CBTError("Marks must be between 1 and 20.")
    return Question.objects.create(school=bank.school, bank=bank, text=str(text).strip()[:3000], options=options,
                                   correct=int(correct), marks=int(marks), topic=str(topic)[:120],
                                   explanation=str(explanation)[:2000], ai_generated=ai)


def import_questions(*, membership, bank, upload, request=None):
    """CSV columns: question, A, B, C, D, E (optional), answer (letter), marks, topic, explanation."""
    _need(membership, bank.subject)
    if upload.size > 1024 * 1024 or not upload.name.lower().endswith(".csv"):
        raise CBTError("Upload a .csv file under 1 MB.")
    raw = upload.read()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    rows = list(csv.DictReader(io.StringIO(text)))
    if not rows:
        raise CBTError("The file has no questions.")
    added, errors = 0, []
    norm = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items()} for r in rows[:1000]]
    with transaction.atomic():
        for i, r in enumerate(norm, start=2):
            opts = [r.get(x.lower(), "") for x in LETTERS]
            while opts and not opts[-1]:
                opts.pop()
            ans = r.get("answer", "").upper()[:1]
            try:
                add_question(membership=membership, bank=bank, text=r.get("question", ""), options=opts,
                             correct=LETTERS.index(ans) if ans in LETTERS else -1,
                             marks=int(r.get("marks") or 1), topic=r.get("topic", ""),
                             explanation=r.get("explanation", ""))
                added += 1
            except (CBTError, ValueError) as exc:
                errors.append(f"Row {i}: {exc}")
    audit.record("cbt.questions_imported", request=request, school=bank.school, target=bank,
                 summary=f"Imported {added} question(s) into {bank}")
    return added, errors


# ---------------------------------------------------------------- tests

def save_test(*, membership, data, instance=None, request=None):
    bank, cls = data["bank"], data["school_class"]
    if bank.school_id != membership.school_id or cls.school_id != membership.school_id:
        raise CBTError("Unknown bank or class.")
    _need(membership, bank.subject, cls)
    if data["closes_at"] <= data["opens_at"]:
        raise CBTError("The test must close after it opens.")
    available = bank.questions.filter(is_active=True).count()
    if not 1 <= data["number_of_questions"] <= available:
        raise CBTError(f"The bank has {available} question(s); choose between 1 and {available}.")
    comp = data.get("component")
    if comp is not None and comp.school_id != membership.school_id:
        raise CBTError("Unknown assessment column.")
    t = instance or Test(school=membership.school, created_by=membership.user)
    if instance is not None and instance.attempts.exists():
        raise CBTError("Students have already taken this test; create a new one instead.")
    for f in ("title", "kind", "bank", "school_class", "number_of_questions", "duration_minutes", "opens_at",
              "closes_at", "attempts_allowed", "show_results", "component"):
        setattr(t, f, data.get(f))
    t.save()
    audit.record("cbt.test_saved", request=request, school=t.school, target=t, summary=f"CBT test {t}")
    return t


def set_status(*, membership, test, status, request=None):
    _need(membership, test.bank.subject, test.school_class)
    if status not in (Test.DRAFT, Test.PUBLISHED, Test.CLOSED):
        raise CBTError("Unknown status.")
    test.status = status
    test.save(update_fields=["status", "updated_at"])
    if status == Test.PUBLISHED:
        from apps.academics.models import Enrollment
        from apps.notifications.services import notify
        students = [e.student for e in Enrollment.objects.filter(school_class=test.school_class, status="active")
                    .select_related("student") if e.student.user_id]
        notify([s.user for s in students], school=test.school, category="events",
               title=f"New CBT: {test.title}",
               body=f"Opens {timezone.localtime(test.opens_at):%a %d %b %H:%M}, {test.duration_minutes} minutes.",
               url=reverse("cbt:student_home"), dedupe_key=f"cbt:{test.pk}:published")
    audit.record("cbt.test_status", request=request, school=test.school, target=test, summary=f"{test}: {status}")


def is_open(test, now=None):
    now = now or timezone.now()
    return test.status == Test.PUBLISHED and test.opens_at <= now < test.closes_at


def tests_for_student(student):
    e = active_enrollment(student)
    if e is None:
        return Test.objects.none()
    return Test.objects.filter(school_class=e.school_class, status__in=[Test.PUBLISHED, Test.CLOSED]) \
        .select_related("bank__subject")


# ---------------------------------------------------------------- attempts

@transaction.atomic
def start(*, student, test):
    test = Test.objects.select_for_update().get(pk=test.pk)
    if test.school_id != student.school_id or test not in tests_for_student(student):
        raise CBTError("This test isn't for your class.")
    current = Attempt.objects.filter(test=test, student=student, status=Attempt.IN_PROGRESS).first()
    if current:
        return finish_if_expired(current)
    if not is_open(test):
        raise CBTError("This test isn't open now.")
    if Attempt.objects.filter(test=test, student=student).count() >= test.attempts_allowed:
        raise CBTError("You have used all your attempts for this test.")
    pool = list(test.bank.questions.filter(is_active=True).values_list("pk", "options"))
    rng = random.SystemRandom()
    chosen = rng.sample(pool, test.number_of_questions)
    orders = {}
    for qid, opts in chosen:
        order = list(range(len(opts)))
        rng.shuffle(order)
        orders[str(qid)] = order
    now = timezone.now()
    deadline = min(now + timezone.timedelta(minutes=test.duration_minutes), test.closes_at)
    return Attempt.objects.create(school=test.school, test=test, student=student, started_at=now, deadline=deadline,
                                  question_ids=[q for q, _ in chosen], option_orders=orders)


def paper(attempt):
    """Questions as the student sees them: shuffled options, no answers."""
    qs = {q.pk: q for q in Question.objects.filter(pk__in=attempt.question_ids)}
    out = []
    for n, qid in enumerate(attempt.question_ids, start=1):
        q = qs[qid]
        order = attempt.option_orders[str(qid)]
        chosen = attempt.answers.get(str(qid))
        out.append({"n": n, "id": qid, "text": q.text, "marks": q.marks,
                    "options": [{"pos": pos, "letter": LETTERS[pos], "text": q.options[orig], "chosen": orig == chosen}
                                for pos, orig in enumerate(order)]})
    return out


def answer(*, attempt, question_id, position, focus_lost=None):
    if finish_if_expired(Attempt.objects.get(pk=attempt.pk)).status == Attempt.SUBMITTED \
            and timezone.now() >= attempt.deadline:
        raise CBTError("Time is up. Your answers were submitted.")
    return _answer(attempt, question_id, position, focus_lost)


@transaction.atomic
def _answer(attempt, question_id, position, focus_lost):
    a = Attempt.objects.select_for_update().get(pk=attempt.pk)
    if a.status != Attempt.IN_PROGRESS or timezone.now() >= a.deadline:
        raise CBTError("This attempt has been submitted.")
    order = a.option_orders.get(str(question_id))
    if order is None or not 0 <= int(position) < len(order):
        raise CBTError("Unknown question or option.")
    a.answers[str(question_id)] = order[int(position)]
    fields = ["answers", "updated_at"]
    if focus_lost is not None and int(focus_lost) > a.focus_lost:
        a.focus_lost = int(focus_lost)
        fields.append("focus_lost")
    a.save(update_fields=fields)
    return a


def _score(a, auto=False):
    qs = {q.pk: q for q in Question.objects.filter(pk__in=a.question_ids)}
    a.max_score = sum(q.marks for q in qs.values())
    a.score = sum(q.marks for qid, q in qs.items() if a.answers.get(str(qid)) == q.correct)
    a.status, a.submitted_at, a.auto_submitted = Attempt.SUBMITTED, min(timezone.now(), a.deadline), auto
    a.save(update_fields=["max_score", "score", "status", "submitted_at", "auto_submitted", "updated_at"])
    return a


@transaction.atomic
def submit(*, attempt):
    a = Attempt.objects.select_for_update().get(pk=attempt.pk)
    if a.status == Attempt.SUBMITTED:
        return a
    return _score(a, auto=timezone.now() >= a.deadline)


def finish_if_expired(a):
    if a.status == Attempt.IN_PROGRESS and timezone.now() >= a.deadline:
        with transaction.atomic():
            a = Attempt.objects.select_for_update().get(pk=a.pk)
            if a.status == Attempt.IN_PROGRESS:
                _score(a, auto=True)
    return a


def results_visible(attempt, now=None):
    t = attempt.test
    if attempt.status != Attempt.SUBMITTED or t.show_results == "never":
        return False
    return t.show_results == "immediately" or (now or timezone.now()) >= t.closes_at or t.status == Test.CLOSED


def review(attempt):
    qs = {q.pk: q for q in Question.objects.filter(pk__in=attempt.question_ids)}
    return [{"n": n, "text": qs[qid].text, "options": qs[qid].options, "correct": qs[qid].correct,
             "chosen": attempt.answers.get(str(qid)), "explanation": qs[qid].explanation,
             "right": attempt.answers.get(str(qid)) == qs[qid].correct}
            for n, qid in enumerate(attempt.question_ids, start=1)]


# ---------------------------------------------------------------- teacher views of results

def best_attempts(test):
    for a in Attempt.objects.filter(test=test, status=Attempt.IN_PROGRESS, deadline__lte=timezone.now()):
        finish_if_expired(a)
    best = {}
    for a in Attempt.objects.filter(test=test, status=Attempt.SUBMITTED).select_related("student"):
        if a.student_id not in best or a.score > best[a.student_id].score:
            best[a.student_id] = a
    return sorted(best.values(), key=lambda a: (-a.score, a.student.last_name))


def item_analysis(test):
    """% of students who got each question right (hardest first)."""
    attempts = list(Attempt.objects.filter(test=test, status=Attempt.SUBMITTED))
    ids = {qid for a in attempts for qid in a.question_ids}
    qs = {q.pk: q for q in Question.objects.filter(pk__in=ids)}
    stats = {qid: [0, 0] for qid in ids}
    for a in attempts:
        for qid in a.question_ids:
            stats[qid][0] += 1
            stats[qid][1] += a.answers.get(str(qid)) == qs[qid].correct
    return sorted([{"question": qs[k].text[:120], "seen": v[0], "correct_pct": round(100 * v[1] / v[0]) if v[0] else 0}
                   for k, v in stats.items()], key=lambda r: r["correct_pct"])


def send_to_results(*, membership, test, request=None):
    from apps.results import services as rs
    _need(membership, test.bank.subject, test.school_class)
    comp = test.component
    if comp is None:
        raise CBTError("Choose which CA/exam column this test feeds first.")
    sheet = rs.get_sheet(school_class=test.school_class, subject=test.bank.subject, term=comp.term)
    entries = {}
    for a in best_attempts(test):
        if a.max_score:
            scaled = (Decimal(a.score) / Decimal(a.max_score) * comp.max_score).quantize(Decimal("0.5"),
                                                                                       rounding=ROUND_HALF_UP)
            entries[(a.student_id, comp.pk)] = str(scaled)
    if not entries:
        raise CBTError("No submitted attempts yet.")
    try:
        rs.save_scores(membership=membership, sheet=sheet, entries=entries, request=request)
    except rs.ResultsError as exc:
        raise CBTError(str(exc)) from exc
    audit.record("cbt.sent_to_results", request=request, school=test.school, target=test,
                 summary=f"{test}: {len(entries)} score(s) sent to {comp.name}")
    return len(entries)
