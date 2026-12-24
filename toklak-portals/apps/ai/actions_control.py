"""Omega tools for multi-step jobs (plans) and for remembering things for the school."""
from django.urls import reverse

from .tools import TOOLS, ToolError, allowed, tool

MAX_STEPS = 12


def _clean_args(name, raw):
    props = TOOLS[name]["schema"]["function"]["parameters"]["properties"]
    return {k: v for k, v in (raw or {}).items() if k in props}


@tool("propose_plan", "Do a job with several steps in one go (e.g. 'set up second term': create the term, make it "
      "current, add fees, announce resumption). List each step as an action tool you have and its arguments, in "
      "order. The user approves the whole plan once; steps run in order; steps about money, results, roles, student "
      "status or announcements pause for their own Confirm. Use this whenever a request needs 2+ changes.",
      {"title": {"type": "string"},
       "steps": {"type": "array", "items": {"type": "object", "properties": {
           "tool": {"type": "string", "description": "an action tool name, e.g. create_term"},
           "arguments": {"type": "object", "description": "that tool's arguments"},
           "why": {"type": "string", "description": "one short line for the user"}},
           "required": ["tool"]}}},
      perm="ai_workspace.view", module="dashboard", action=True, required=("title", "steps"))
def propose_plan(m, title, steps):
    from .control import RISKY
    if not isinstance(steps, list) or not steps:
        raise ToolError("A plan needs at least one step.")
    if len(steps) > MAX_STEPS:
        raise ToolError(f"Keep a plan to {MAX_STEPS} steps or fewer; split the job.")
    out, lines = [], []
    for i, st in enumerate(steps, 1):
        name = str((st or {}).get("tool", "")).strip()
        t = TOOLS.get(name)
        if t is None or not t["action"] or name in ("propose_plan",):
            raise ToolError(f"Step {i}: '{name}' isn't an action Omega can do.")
        if not allowed(m, name):
            raise ToolError(f"Step {i}: you don't have permission for '{name}'.")
        raw = _clean_args(name, st.get("arguments") if isinstance(st.get("arguments"), dict) else {})
        why = str(st.get("why") or "").strip()[:200]
        try:
            p = t["fn"](m, **raw)
            ready, summary = p["args"], p["summary"]
        except ToolError as exc:
            if i == 1:
                raise ToolError(f"Step 1: {exc}") from exc
            ready, summary = None, f"{why or name.replace('_', ' ')} (checked when it runs, after the steps before it)"
        except TypeError:
            raise ToolError(f"Step {i}: missing or invalid arguments for {name}.") from None
        risky = name in RISKY
        out.append({"tool": name, "raw": raw, "args": ready, "summary": summary, "risky": risky})
        lines.append(f"{i}. {summary.splitlines()[0]}" + ("  [asks for its own Confirm]" if risky else ""))
    title = str(title or "Plan").strip()[:120]
    return {"args": {"title": title, "steps": out},
            "summary": f"Plan: {title}\n" + "\n".join(lines),
            "steps": []}


def run_plan(m, args, request=None):
    from .tools import RUNNERS
    done, follow = [], []
    steps = args.get("steps") or []
    for i, st in enumerate(steps, 1):
        name = st["tool"]
        if not allowed(m, name):
            raise ToolError(f"Step {i}: you no longer have permission for {name}. Nothing was changed.")
        try:
            p = TOOLS[name]["fn"](m, **st["raw"]) if st.get("args") is None or st.get("risky") else \
                {"args": st["args"], "summary": st["summary"], "steps": []}
        except (ToolError, TypeError) as exc:
            raise ToolError(f"Step {i} ({name}) couldn't be prepared: {exc}. Nothing was changed.") from exc
        if st.get("risky"):
            follow.append({"tool": name, "args": p["args"], "summary": p["summary"], "steps": p.get("steps", [])})
            rest = steps[i:]
            if rest:
                follow.append({"tool": "propose_plan", "args": {"title": f"{args.get('title', 'Plan')} (continued)",
                                                                "steps": rest},
                               "summary": f"Plan: {args.get('title', 'Plan')} (continued)\n" + "\n".join(
                                   f"{k}. {s['summary'].splitlines()[0]}" for k, s in enumerate(rest, i + 1)),
                               "steps": []})
            break
        try:
            r = RUNNERS[name](m, p["args"], request=request)
        except Exception as exc:  # noqa: BLE001 - the whole plan is one transaction: nothing is half-done
            raise ToolError(f"Step {i} ({name}) failed: {exc}. Nothing was changed.") from exc
        done.append(f"{i}. ✓ " + str((r or {}).get("message", "Done.") if isinstance(r, dict) else r))
    msg = "\n".join(done) if done else "Nothing ran yet."
    if follow:
        msg += f"\nPaused: step {len(done) + 1} needs your own Confirm (shown next)."
    return {"message": msg, "_follow_up": follow}


@tool("remember_for_school", "Remember a lesson for this school so you get it right next time, e.g. after a correction "
      "('on our admission forms the emergency number is the father's', 'this teacher writes 7 with a line', 'CA is "
      "out of 20'). Offer this when the user corrects something that will come up again. Short, one fact.",
      {"lesson": {"type": "string"}}, perm="school.settings", module="dashboard", action=True, required=("lesson",))
def remember_for_school(m, lesson):
    text = " ".join(str(lesson or "").split())[:300]
    if len(text) < 5:
        raise ToolError("Say what to remember.")
    return {"args": {"lesson": text}, "summary": f"Remember for {m.school.name}: “{text}”", "steps": []}


def run_remember_for_school(m, args, request=None):
    from apps.core import audit

    from .models import OmegaLesson
    lesson = OmegaLesson.objects.create(school=m.school, text=args["lesson"], created_by=m.user)
    audit.record("ai.lesson_added", request=request, school=m.school, target=lesson, summary=f"Omega will remember: "
                                                                                             f"{lesson.text[:100]}")
    return {"message": "Got it. I'll remember that for the school.", "url": reverse("ai:settings"),
            "_created": {"model": "ai.OmegaLesson", "pk": lesson.pk}}


RUNNERS = {"propose_plan": run_plan, "remember_for_school": run_remember_for_school}
