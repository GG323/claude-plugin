"""Markdown pages: one page part, one chunk per heading section (levels 1 to 3), page links, and the code names a
chunk mentions."""

import posixpath
import re

from common import Result, route_key
from store import hub

HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
SPLIT_LEVEL = 3          # deeper headings stay inside their parent's chunk, so a list of subsections stays whole
LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+\.md)(?:#[^)]*)?\)")
DATE = re.compile(r"\b(20\d\d-\d\d-\d\d)\b")
CAMEL = re.compile(r"\b[A-Z][a-z0-9]+(?:[A-Z][a-z0-9]*){1,}\b")
TICKED = re.compile(r"`([A-Za-z_][A-Za-z0-9_.]{3,80})`")
ROUTE = re.compile(r"(?<![\w/])/api/[A-Za-z0-9_{}\-/.]+")
CONTENTS_LINE = re.compile(r"^\s*([-*]\s*(\[[^\]]*\]\(#[^)]*\)|No sections\.?)\s*)?$")
MAX_CHUNK = 2500
# Words too common to link a doc to code by name: they name many unrelated types.
GENERIC = {"status", "configuration", "config", "type", "types", "data", "item", "items", "result", "results",
           "model", "models", "service", "services", "base", "helper", "helpers", "settings", "options", "value",
           "values", "list", "error", "errors", "request", "response", "user", "users", "index", "page", "view",
           "table", "entity", "entities", "document", "documents", "file", "files", "message", "messages", "action"}


def extract(source, path, text, files=None):
    r = Result()
    lines = text.splitlines()
    title = posixpath.splitext(posixpath.basename(path))[0]
    page_meta = ""
    for ln in lines[:12]:
        m = HEADING.match(ln)
        if m and len(m.group(1)) == 1:
            title = m.group(2).strip()
            break
    for ln in lines[:12]:
        if ln.startswith("Source:"):
            page_meta = ln
            break
    updated = DATE.search(page_meta).group(1) if page_meta and DATE.search(page_meta) else ""
    page_id = f"{source}:{path}"
    r.part(page_id, "doc-page", title, 1, len(lines), qual=path, text=f"{title} {page_meta}".strip(), card=None)

    # Sections: a chunk starts at each heading of level 1 to 3. A "Contents" section keeps only what follows
    # its list, because some pages put their whole body under it.
    sections, crumbs = [], []
    start, head = 0, title
    for i, ln in enumerate(lines):
        m = HEADING.match(ln)
        if m and len(m.group(1)) <= SPLIT_LEVEL:
            if i > start:
                sections.append((start, i, list(crumbs), head))
            level = len(m.group(1))
            crumbs = crumbs[:level - 1] + [m.group(2).strip()]
            start, head = i, m.group(2).strip()
    sections.append((start, len(lines), list(crumbs), head))

    n = 0
    for s, e, crumb, head in sections:
        if head.lower() == "contents":
            s += 1
            while s < e and CONTENTS_LINE.match(lines[s]):
                s += 1
            head, crumb = title, [title]
        body = "\n".join(lines[s:e]).strip()
        if len(body) < 20 or body.startswith("Source:") and "\n" not in body:
            continue
        for piece_start, piece in _pieces(lines, s, e):
            if len(piece) < 20:
                continue
            n += 1
            trail = " > ".join([title] + [c for c in crumb if c != title])
            cid = f"{page_id}#{n}"
            r.part(cid, "doc", head, piece_start + 1, piece_start + piece.count("\n") + 1, qual=trail,
                   text=f"{trail}\n{piece}", card=f"{trail}. {piece[:900]}")
            r.link(page_id, cid, "contains")
            _mentions(r, cid, piece, piece_start + 1)

    folder = posixpath.dirname(path)
    for m in LINK.finditer(text):
        target = m.group(1)
        if re.match(r"^[a-z]+://", target):
            continue
        tpath = posixpath.normpath(posixpath.join(folder, target.replace("%20", " ")))
        if files is None or tpath in files:
            r.link(page_id, f"{source}:{tpath}", "links-to", _line_of(text, m.start()))
    r.page_updated = updated
    return r


def _pieces(lines, s, e):
    """Split a long section into pieces of about MAX_CHUNK characters at blank lines."""
    buf, buf_start, size = [], s, 0
    for i in range(s, e):
        ln = lines[i]
        if size + len(ln) > MAX_CHUNK and buf and not ln.strip():
            yield buf_start, "\n".join(buf).strip()
            buf, buf_start, size = [], i + 1, 0
            continue
        buf.append(ln)
        size += len(ln) + 1
    if "\n".join(buf).strip():
        yield buf_start, "\n".join(buf).strip()


def specific(name):
    """True when a name is specific enough to link a doc to code by name alone."""
    last = name.rsplit(".", 1)[-1]
    if len(last) < 4 or last.lower() in GENERIC:
        return False
    humps = len(re.findall(r"[A-Z][a-z0-9]+", last))
    return humps >= 2 or "_" in last or len(last) >= 12


def _mentions(r, cid, piece, line):
    names = set(TICKED.findall(piece)) | set(CAMEL.findall(piece))
    for nm in names:
        if specific(nm):
            last = nm.rsplit(".", 1)[-1]
            r.pend(cid, last, "type", "describes", line)
            r.pend(cid, last, "member", "describes", line)
    for m in ROUTE.finditer(piece):
        raw = m.group(0).rstrip(".,;:")
        if route_key(raw) not in ("/", "") and route_key(raw).count("/") >= 2:
            r.link(cid, hub("route", raw), "describes", line)


def _line_of(text, pos):
    return text.count("\n", 0, pos) + 1
