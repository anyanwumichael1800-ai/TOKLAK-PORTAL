"""Tiny, safe text renderers for help articles and release notes.
Everything is HTML-escaped first; only our own tags are added."""
import re

from django.utils.html import escape
from django.utils.safestring import mark_safe

_NUM = re.compile(r"^\d+\.\s+")
_BULLET = re.compile(r"^[-*]\s+")
_BOLD = re.compile(r"\*\*(.+?)\*\*")
_CODE = re.compile(r"`([^`]+)`")
_HEADING = re.compile(r"^(#{1,3})\s+(.*)$")


def _inline(text, markdown=False):
    out = escape(text)
    if markdown:
        out = _BOLD.sub(r"<strong>\1</strong>", out)
        out = _CODE.sub(r"<code>\1</code>", out)
    return out


def _blocks(lines, markdown):
    """Turn lines into <p>/<ol>/<ul>/<h*> blocks. Consecutive list lines form one list;
    other consecutive lines form one paragraph."""
    html, para, items, kind = [], [], [], None

    def flush_para():
        if para:
            html.append("<p>" + " ".join(_inline(p, markdown) for p in para) + "</p>")
            para.clear()

    def flush_list():
        nonlocal kind
        if items:
            html.append(f"<{kind}>" + "".join(f"<li>{_inline(i, markdown)}</li>" for i in items) + f"</{kind}>")
            items.clear()
        kind = None

    for raw in lines:
        line = raw.strip()
        if not line:
            flush_para()
            flush_list()
            continue
        h = _HEADING.match(line) if markdown else None
        if h:
            flush_para()
            flush_list()
            level = len(h.group(1)) + 1  # the page already has its own <h1>
            html.append(f"<h{level}>{_inline(h.group(2), markdown)}</h{level}>")
            continue
        if _NUM.match(line):
            new_kind, text = "ol", _NUM.sub("", line, count=1)
        elif _BULLET.match(line):
            new_kind, text = "ul", _BULLET.sub("", line, count=1)
        else:
            if items and raw[:1] in (" ", "\t"):  # indented continuation of a list item
                items[-1] += " " + line
                continue
            flush_list()
            para.append(line)
            continue
        flush_para()
        if kind and kind != new_kind:
            flush_list()
        kind = new_kind
        items.append(text)
    flush_para()
    flush_list()
    return mark_safe("\n".join(html))


def render_body(text):
    """Help article body: paragraphs, numbered steps (<ol>), bullets (<ul>). No markup is trusted."""
    return _blocks((text or "").splitlines(), markdown=False)


def render_markdown(text):
    """Very small Markdown subset for release notes: #/##/### headings, bullets, numbered lists, **bold**, `code`."""
    lines = []
    in_fence = False
    for line in (text or "").splitlines():
        if line.strip().startswith("```"):
            in_fence = not in_fence
            continue
        if not in_fence and re.fullmatch(r"\|[\s:|-]*", line.strip()):
            continue  # table separator row
        if in_fence or line.strip().startswith("|"):
            # code blocks and tables: keep as plain text lines
            lines.append(line.strip(" |").replace("|", " · ") if not in_fence else line)
            lines.append("")  # one paragraph per row
            continue
        lines.append(line)
    return _blocks(lines, markdown=True)
