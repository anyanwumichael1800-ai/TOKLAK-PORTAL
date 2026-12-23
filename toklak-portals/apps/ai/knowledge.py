"""What Omega knows about the app itself.

Nothing here is a hand-written list that can go stale: the answer is built at the
moment of the question from the navigation registry (every module, its status and
whether this person can open it), the Help & Documentation articles, the URL
configuration (every page) and Omega's own tool registry (everything it can do).
Add, change or remove any of those and Omega knows straight away."""
from .tools import TOOLS, ToolError, allowed, tool


def modules_for(m):
    try:
        from apps.navigation.registry import MODULES
    except ImportError:
        return []
    out = []
    for mod in MODULES:
        out.append({"module": str(mod.name), "slug": mod.slug, "group": mod.group, "status": mod.status,
                    "you_can_open": m.has_perm(mod.view_permission), "features": list(mod.features)[:20]})
    return out


def help_articles(query, limit=5):
    try:
        from apps.help import content
    except ImportError:
        return []
    try:
        hits = content.search(query, limit=limit)
    except Exception:  # noqa: BLE001 - help is optional; never break Omega
        return []
    out = []
    for a in hits or []:
        a = a if isinstance(a, dict) else getattr(a, "__dict__", {})
        out.append({k: (str(a.get(k, ""))[:1200] if k == "body" else a.get(k))
                    for k in ("slug", "title", "category", "module", "summary", "body") if a.get(k) is not None})
    return out


def capabilities(m):
    caps = []
    for name, t in TOOLS.items():
        if allowed(m, name):
            caps.append({"tool": name, "kind": "does (asks you to confirm)" if t["action"] else "reads / opens",
                         "what": t["schema"]["function"]["description"][:200]})
    return caps


def _examples(m):
    """Ready-to-use prompts (the Omega prompt guide), and the quick choices this person gets when attaching."""
    from .prompts import EXAMPLES, purposes_for
    return {"by_area": EXAMPLES, "when_attaching_a_file": [p["label"] for p in purposes_for(m)],
            "golden_rule": "Say what the file is FOR in the same message: what it is, what to do, and extra "
                           "details not on the paper (class, admission year, term)."}


@tool("app_guide", "Everything about TOKLAK PORTALS itself: how to do something, where something is, what a "
      "module/feature does, what's built, what this user can open, and what Omega can do. Always call this for "
      "how-to, where-is, what-is and 'can the app…' questions instead of guessing.",
      {"question": {"type": "string"}}, perm="dashboard.view", module="dashboard", required=("question",))
def app_guide(m, question):
    from . import pages
    q = str(question or "").strip()[:200]
    if not q:
        raise ToolError("Say what you want to know.")
    mods = modules_for(m)
    words = [w for w in q.lower().split() if len(w) > 2]
    relevant = [x for x in mods if any(w in f"{x['module']} {x['slug']} {' '.join(x['features'])}".lower()
                                       for w in words)]
    return {
        "help_articles": help_articles(q, 3),
        "matching_modules": relevant[:8],
        "all_modules": [{"module": x["module"], "status": x["status"], "you_can_open": x["you_can_open"]}
                        for x in mods],
        "matching_pages": pages.find_pages(m, q, 8),
        "omega_can_do": [f"{c['tool']} ({c['kind']})" for c in capabilities(m)],
        "example_prompts": _examples(m),
        "note": "Answer from this. To take the user to a page use open_page; to do something use the matching "
                "action tool, or read_page then fill_form.",
    }


@tool("school_insights", "Plain-language findings about how the school is doing right now (is fee income growing or "
      "falling, collection rate by class, attendance trends, results), from the live analytics.",
      {}, perm="reports.view", module="reports")
def school_insights(m):
    try:
        from apps.reports import services as rep
    except ImportError:
        raise ToolError("Analytics aren't available.") from None
    fn = getattr(rep, "insights", None)
    if fn is None:
        return {"insights": [], "note": "Use school_report with report='list' to read the figures."}
    return {"insights": list(fn(m))[:30]}
