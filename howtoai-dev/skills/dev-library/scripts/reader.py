"""Batch reading and deterministic checks for dev-library: `read` prints many places' lines at the indexed
commits in one call; `check` answers the routine questions about a route, setting, job, or table from the index
and the indexed commits. Both print plain text, redacted, with a cite per block."""

import fnmatch
import json
import os
import re
import subprocess

from common import Fail, glob_match, redact, route_key
import sources

CODE_MEMBER_KINDS = ("method", "constructor", "function", "task", "dbset", "component", "class", "interface",
                     "record", "struct", "enum", "table", "procedure", "resource", "gateway-route", "gateway", "row")


_SECRET_NAME = re.compile(r"(?i)[\w.-]*(pass|pwd|secret|token|api_?key|apikey|credential)[\w.-]*\s*[:=]")
_STRING = re.compile(r"(['\"])(?:(?!\1).){1,200}\1")


def mask(text):
    """`redact`, plus: on a line that assigns to a password-, secret-, token-, or key-like name
    (`super_user_pass = "..."`), every quoted string becomes "[redacted]"."""
    text, _ = redact(text)
    out = []
    for ln in text.split("\n"):
        if _SECRET_NAME.search(ln):
            ln = _STRING.sub(lambda m: m.group(1) + "[redacted]" + m.group(1)
                             if m.group(0)[1:-1] not in ("[redacted]", "") else m.group(0), ln)
        out.append(ln)
    return "\n".join(out)


class Repos:
    """The workspace's sources with their indexed commits, and cached file reads at those commits."""

    def __init__(self, ws, lib, store):
        self.ws, self.lib, self.store = ws, lib, store
        self.exclude = lib.get("exclude") or []
        self.repos = {}
        for r in lib.get("repos") or []:
            self.repos[r["name"]] = {"prefix": r["path"], "dir": sources.ws_path(ws, r["path"]),
                                     "commit": store.get(f"commit:{r['name']}") or ""}
        self.docs = {d["name"]: {"prefix": d["path"], "dir": sources.ws_path(ws, d["path"])}
                     for d in lib.get("docs") or []}
        folder = (lib.get("library_folder") or "AGENTS/library").replace("\\", "/").strip("/")
        self.docs.setdefault("library", {"prefix": folder, "dir": sources.ws_path(ws, folder)})  # concepts, cards
        self.cache = {}

    def prefixes(self):
        """(prefix, source) pairs, longest prefix first, so a doc folder inside a repository wins."""
        pairs = [(v["prefix"].replace("\\", "/").strip("/"), k) for k, v in {**self.repos, **self.docs}.items()]
        return sorted(pairs, key=lambda p: -len(p[0]))

    def lines(self, source, path):
        """The file's lines at the indexed commit (repositories) or on disk (doc folders); None if unreadable.
        Files on the exclude list are never read."""
        key = (source, path)
        if key in self.cache:
            return self.cache[key]
        text = None
        if glob_match(path, self.exclude):
            raise Fail(f"{source}:{path} is on the exclude list and is not read")
        if source in self.repos:
            r = self.repos[source]
            if r["commit"]:
                p = subprocess.run(["git", "-C", r["dir"], "show", f"{r['commit']}:{path}"],
                                           capture_output=True, timeout=60)
                if p.returncode == 0:
                    text = p.stdout.decode("utf-8", "replace")
        elif source in self.docs:
            full = os.path.join(self.docs[source]["dir"], path.replace("/", os.sep))
            if os.path.isfile(full):
                with open(full, encoding="utf-8", errors="replace") as f:
                    text = f.read()
        self.cache[key] = text.splitlines() if text is not None else None
        return self.cache[key]

    def cite(self, source, path, s=None, e=None):
        prefix = (self.repos.get(source) or self.docs.get(source) or {"prefix": source})["prefix"]
        rng = f":{s}-{e}" if s else ""
        commit = (self.repos.get(source) or {}).get("commit")
        return f"{prefix}/{path}{rng}" + (f" @ {commit[:10]}" if commit else "")

    def grep(self, source, args, pathspec=()):
        r = self.repos[source]
        if not r["commit"]:
            return []
        txt = sources.git(r["dir"], "grep", "-n", "-I", *args, r["commit"], "--", *(pathspec or ["."]),
                          check=False, timeout=300)
        out = []
        for line in txt.splitlines():
            bits = line.split(":", 3)
            if len(bits) == 4 and not glob_match(bits[1], self.exclude):
                out.append((bits[1], int(bits[2]), bits[3]))
        return out


# read ------------------------------------------------------------------------------------------------

_RANGE = re.compile(r"^(.*?):(\d+)(?:-(\d+))?$")


def _clean(t):
    t = t.strip().strip("`'\"")
    t = re.sub(r"\s+\(updated [^)]*\)$", "", t)
    return re.sub(r"\s+@\s+[0-9a-f]{6,40}.*$", "", t)


def _relativize(ws, t):
    """An absolute path inside the workspace (with an optional `:a-b`) as a workspace-relative path."""
    m = re.match(r"^(.+?)(?::(\d+(?:-\d+)?))?$", t)
    if not m or not os.path.isabs(m.group(1)):
        return t
    full, root = os.path.abspath(m.group(1)), os.path.abspath(ws)
    if not os.path.normcase(full).startswith(os.path.normcase(root) + os.sep):
        return t
    rel = os.path.relpath(full, root).replace(os.sep, "/")
    return rel + (f":{m.group(2)}" if m.group(2) else "")


def resolve(repos, t):
    """Targets for one argument: a part id, a cite (`prefix/path:a-b @ commit`), `source:path[:a-b]`, a path
    in a repository or doc folder, or a part name (`Name` or `Type.Member`). Each target is
    (source, path, start, end, label, part id or None)."""
    store = repos.store
    raw = t
    t = _clean(t)
    if t.startswith("source:"):  # the word itself, copied from the help text
        t = t[len("source:"):]
    if t.startswith("library:"):  # a concept hit id: the file in the library folder
        t = "library:" + t[len("library:"):].split("#", 1)[0]
    t = _relativize(repos.ws, t)
    row = store.db.execute("SELECT id, kind, name, source, path, line_start, line_end FROM parts WHERE id=?",
                           (t,)).fetchone()
    if row and row[3] != "hub":
        if row[1] in ("file", "settings-file", "doc-page", "module", "pipeline"):
            return [(row[3], row[4], None, None, "file", row[0])]  # a whole-file part: read the file
        return [(row[3], row[4], row[5], row[6], f"{row[1]} {row[2].strip()}", row[0])]
    rng = None
    m = _RANGE.match(t)
    if m and "/" in m.group(1) or (m and "." in m.group(1).rsplit("/", 1)[-1]):
        t, rng = m.group(1), (int(m.group(2)), int(m.group(3) or m.group(2)))
    loc = None
    for prefix, source in repos.prefixes():
        if t.replace("\\", "/").startswith(prefix + "/"):
            loc = (source, t.replace("\\", "/")[len(prefix) + 1:])
            break
    if not loc and ":" in t:
        src, _, p = t.partition(":")
        if src in repos.repos or src in repos.docs:
            loc = (src, p.lstrip("/"))
    if not loc and "/" in t:
        rows = store.db.execute("SELECT source, path FROM files WHERE path=? OR path LIKE ?",
                                (t, "%/" + t.lstrip("/"))).fetchall()
        if len(rows) == 1:
            loc = rows[0]
        elif len(rows) > 1:
            raise Fail(f"{raw!r} matches {len(rows)} files; give the repository prefix: "
                       + ", ".join(f"{s}:{p}" for s, p in rows[:5]))
    if loc:
        source, path = loc
        if rng:
            return [(source, path, rng[0], rng[1], "", None)]
        return [(source, path, None, None, "file", f"{source}:{path}")]
    # a part name: exact name first, then Type.Member, then case-insensitive; code before docs, tests last
    name = t
    q = ("SELECT id, kind, name, source, path, line_start, line_end FROM parts WHERE source<>'hub' AND "
         "kind NOT IN ('doc','doc-page','file','concept') AND ")
    rows = store.db.execute(q + "name=?", (name,)).fetchall()
    if not rows and "." in name:  # Type.Member, or a fully qualified name such as Ns.Sub.Type
        rows = store.db.execute(q + "(qual=? OR qual LIKE ? OR id LIKE ? OR id LIKE ? OR id LIKE ?)",
                                (name, "%." + name, "%." + name + "@%", "%#" + name, "%#" + name + "@%")).fetchall()
        if not rows:
            rows = store.db.execute(q + "name=?", (name.rsplit(".", 1)[-1],)).fetchall()
            rows = [r for r in rows if name.rsplit(".", 2)[-2] in (r[0] or "")] or rows[:0]
    if not rows:
        rows = store.db.execute(q + "name=? COLLATE NOCASE", (name,)).fetchall()
    if not rows:
        raise Fail(f"nothing found for {raw!r}: give a part id, a cite, source:path[:a-b], or an exact name")
    test = re.compile(r"(^|/)(tests?|__tests__|e2e|cypress)(/|$)|\.Tests?/|[Tt]ests?\.(cs|py|tsx?)$", re.I)
    rows.sort(key=lambda r: (bool(test.search(r[4] or "")), r[1] in ("method", "function", "constructor"), r[4]))
    types = [r for r in rows if r[1] not in ("method", "function", "constructor")]
    rows = [r for r in rows if not (r[1] == "constructor" and any(  # a constructor inside a type already shown
        t[3] == r[3] and t[4] == r[4] and (t[5] or 0) <= (r[5] or 0) <= (t[6] or 0) for t in types))]
    return [(r[3], r[4], r[5], r[6], f"{r[1]} {r[2].strip()}", r[0]) for r in rows[:3]]


def _outline(store, source, path, s=None, e=None, cap=40):
    rows = store.db.execute("SELECT kind, name, line_start, line_end FROM parts WHERE source=? AND path=? AND "
                            "line_start IS NOT NULL ORDER BY line_start", (source, path)).fetchall()
    keep = [r for r in rows if r[0] in CODE_MEMBER_KINDS and (s is None or (r[2] >= s and (r[3] or r[2]) <= e))]
    return [f"  {r[2]}-{r[3] or r[2]}  {r[0]} {r[1].strip()}" for r in keep[:cap]] + (
        [f"  ... {len(keep) - cap} more"] if len(keep) > cap else [])


def read(repos, targets, per=60, total=900, context=0):
    """Text blocks: per target a header with its cite, an outline when the part is longer than `per` lines,
    and up to `per` numbered lines. Stops at `total` lines and says what was left out."""
    out, used, left = [], 0, []
    for t in targets:
        try:
            found = resolve(repos, t)
        except Fail as e:
            out.append(f"== {t}\n  not read: {e}")
            continue
        for source, path, s, e, label, pid in found:
            if used >= total:
                left.append(t)
                break
            try:
                lines = repos.lines(source, path)
            except Fail as err:
                out.append(f"== {t}\n  not read: {err}")
                continue
            if lines is None:
                out.append(f"== {repos.cite(source, path)}\n  not read: no such file at the indexed commit")
                continue
            whole = s is None
            s = 1 if whole else max(1, s - context)
            e = len(lines) if whole else min(len(lines), (e or s) + context)
            head = f"== {repos.cite(source, path, s, e)}" + (f"  ({label})" if label and label != "file" else "")
            block = [head]
            span = e - s + 1
            if span > per:
                ol = _outline(repos.store, source, path, None if whole else s, None if whole else e)
                if ol:
                    block.append(f"  {span} lines; outline (read a member by its lines or name):")
                    block += ol
                block.append(f"  first {per} lines:")
                e = s + per - 1
            text = mask("\n".join(lines[s - 1:e]))
            width = len(str(e))
            block += [f"{str(i).rjust(width)}  {ln}" for i, ln in enumerate(text.split("\n"), s)]
            out.append("\n".join(block))
            used += min(span, per)
    if left:
        out.append(f"== stopped at {total} lines; not read: {', '.join(left)} (read them in another call)")
    return "\n\n".join(out)


# check -----------------------------------------------------------------------------------------------

_ATTR = re.compile(r"^\s*\[(?:[\w.]+\.)?(\w*Authorize|AllowAnonymous|Http\w+|Route|Produces\w*|"
                   r"ApiController|Area)\b[^\]]*\]")


def _decl(lines, start, is_class=False, limit=14):
    """For a part that starts at `start` (1-based; tree-sitter starts it at its first attribute), the attribute
    lines just above and inside its start, and its declaration line: (attributes, (line, text))."""
    attrs, decl = [], None
    i = start - 2
    above = []
    while i >= 0 and len(above) < limit:  # attributes above the part, past doc comments
        s = lines[i].strip()
        if s.startswith("[") and s.endswith("]"):
            above.append(f"{i + 1}: {s}")
        elif s and not s.startswith("//"):
            break
        i -= 1
    attrs = list(reversed(above))
    for j in range(start - 1, min(len(lines), start - 1 + limit)):
        s = lines[j].strip()
        if not s or s.startswith("//"):
            continue
        if s.startswith("["):
            attrs.append(f"{j + 1}: {s}")
            continue
        if not is_class or re.search(r"\b(class|record|struct)\b", s):
            decl = (j + 1, s)
            break
    return attrs, decl


def _class_of(store, source, path, line):
    return store.db.execute("SELECT name, line_start, line_end FROM parts WHERE source=? AND path=? AND "
                            "kind IN ('class','record','struct') AND line_start<=? AND line_end>=? "
                            "ORDER BY line_start DESC LIMIT 1", (source, path, line, line)).fetchone()


def _pattern_rx(pattern):
    """A URL template (`/api/x/{id}`, `{everything}` catch-all) as a regex over the lower-case path."""
    p = pattern.strip().lower().split("?", 1)[0].rstrip("/")
    parts = []
    for seg in p.split("/"):
        if re.fullmatch(r"\{\*?[^}]*(everything|catchall|\*)[^}]*\}|\*\*", seg):
            parts.append(r".*")
        elif re.fullmatch(r"\{[^}]*\}", seg):
            parts.append(r"[^/]+")
        else:
            parts.append(re.escape(seg).replace(r"\*", "[^/]*"))
    return re.compile("^" + "/".join(parts) + "/?$")


def _gateway_rules(repos):
    """URL allow-list and gateway routes in JSON files of every repository: each `UrlPattern` or
    `UpstreamPathTemplate` with the methods listed next to it, read at the indexed commit."""
    rules = []
    for source in repos.repos:
        hits = repos.grep(source, ["-E", r'"(UrlPattern|UpstreamPathTemplate)"'], ["*.json"])
        for path, ln, body in hits:
            m = re.search(r'"(UrlPattern|UpstreamPathTemplate)"\s*:\s*"([^"]+)"', body)
            if not m:
                continue
            lines = repos.lines(source, path) or []
            methods = None
            # the methods of the same JSON object: forward to its closing brace, else back to its opening one
            order = list(range(ln - 1, min(len(lines), ln + 12))) + list(range(ln - 2, max(-1, ln - 13), -1))
            for j in order:
                mm = re.search(r'"(Methods|UpstreamHttpMethod)"\s*:\s*\[([^\]]*)\]', lines[j])
                if mm:
                    methods = [x.strip().strip('"').upper() for x in mm.group(2).split(",") if x.strip()]
                    break
                if (j >= ln - 1 and "}" in lines[j]) or (j < ln - 1 and "{" in lines[j]):
                    if j >= ln - 1:
                        continue  # forward stop reached: the backward scan follows
                    break
            rules.append((source, path, ln, m.group(1), m.group(2), methods))
    return rules


def check_route(repos, url, method=None):
    store = repos.store
    url = url.strip().replace("\\", "/")
    url = re.sub(r"^[A-Za-z]:/(?:.*?/)?Git(?=/)", "", url)  # Git Bash rewrites a leading / to its install folder
    out = [f"route {url}" + (f" {method.upper()}" if method else "")]
    key = route_key(url)
    keys = [key]
    segs = key.strip("/").split("/")
    if len(segs) > 1:
        keys.append("/" + "/".join(segs[1:]))  # a gateway prefix such as /api/<service>/... dropped
    found_any = False
    cands = None
    hubs = []
    for k in keys:  # the full key first; the key without a gateway prefix only when the full one finds nothing
        if store.db.execute("SELECT 1 FROM links WHERE dst=? LIMIT 1", (f"hub:route:{k}",)).fetchone():
            hubs = [k]
        else:  # a concrete URL (`/order/Order/1`): match it against the parameterised route keys
            if cands is None:
                cands = [r[0][len("hub:route:"):] for r in store.db.execute(
                    "SELECT id FROM parts WHERE source='hub' AND kind='route'").fetchall()]
            hubs = sorted((c for c in cands if "{" in c and "{*}" not in c and _pattern_rx(c).match(k)),
                          key=lambda c: c.count("{}"))[:3]
        if hubs:
            break
    for k in hubs:
        hub = f"hub:route:{k}"
        rows = store.db.execute("SELECT src, type, path, line FROM links WHERE dst=? ORDER BY type", (hub,)).fetchall()
        if not rows:
            continue
        found_any = True
        out.append(f"\nindex route key {k}:")
        for src, typ, path, line in rows:
            prow = store.db.execute("SELECT source, path, kind, name, line_start FROM parts WHERE id=?",
                                    (src,)).fetchone()
            if not prow:
                continue
            source, ppath, kind, name, ls = prow
            at = line or ls
            out.append(f"  {typ}: {kind} {name.strip()}  {repos.cite(source, path or ppath, at, at)}")
            if typ == "serves" and ls:
                lines = repos.lines(source, ppath) or []
                attrs, decl = _decl(lines, ls)
                out += [f"      {a}" for a in attrs]
                if decl:
                    out.append(f"      {decl[0]}: {decl[1][:160]}")
                cls = _class_of(store, source, ppath, ls)
                if cls:
                    cattrs, cdecl = _decl(lines, cls[1], is_class=True)
                    out.append(f"    class {cls[0].strip()}:")
                    out += [f"      {a}" for a in cattrs]
                    if cdecl:
                        out.append(f"      {cdecl[0]}: {cdecl[1][:160]}")
                auth = [a for a in attrs if re.search(r"Authorize|AllowAnonymous|Permission", a)]
                if not auth:
                    out.append("    no permission attribute on the action; the class's and its base's apply")
    if not found_any:
        near = store.db.execute("SELECT id FROM parts WHERE source='hub' AND kind='route' AND id LIKE ? LIMIT 8",
                                ("%" + (segs[-1] if segs and "{" not in segs[-1] else segs[0]) + "%",)).fetchall()
        out.append(f"\nno index route for {key}" + (": near keys " + ", ".join(r[0][10:] for r in near) if near else ""))
    path_lc = "/" + url.strip().lower().split("?", 1)[0].strip("/")
    path_lc = re.sub(r"^[a-z]+://[^/]+", "", path_lc)
    matched = []
    for source, path, ln, kind, pattern, methods in _gateway_rules(repos):
        how = ""
        if not _pattern_rx(pattern).match(path_lc):
            # the URL as a service sees it, without the gateway's /api/<service> prefix
            m = re.match(r"^/api/([^/{}]+)(/[^/{}]+.*)$", pattern.strip())  # a literal segment must follow
            if not (m and _pattern_rx("/api" + m.group(2)).match(path_lc)):
                continue
            how = f" (the gateway prefix /api/{m.group(1)} added)"
        ok = "" if not method or methods is None else (" allows " if method.upper() in methods else " does NOT allow ") + method.upper()
        if re.search(r"\.(development|local|debug)\.", path, re.I):
            how += " (development file: check that the deployed gateway loads it)"
        matched.append(f"  {kind} {pattern} [{', '.join(methods or ['any'])}]{ok}{how}  {repos.cite(source, path, ln, ln)}")
    out.append(f"\ngateway rules matching {path_lc}:" if matched else f"\nno gateway rule (UrlPattern or UpstreamPathTemplate) matches {path_lc}")
    out += matched
    return "\n".join(out)


def _mask_value(body):
    """Keep a settings line's key and say what kind of value it has, never the literal."""
    m = re.match(r'^(\s*"?[\w:.\-]+"?\s*[:=]\s*)(.*)$', body)
    if not m:
        return mask(body.strip())[:160]
    val = m.group(2).strip().rstrip(",")
    ref = re.search(r"\$\{[^}]+\}|#\{[^}]+\}|\$\([^)]+\)|\bvar\.[\w]+|\blocal\.[\w]+", val)
    if ref:
        shown = ref.group(0)
    elif val.lower().strip('"') in ("true", "false", "null", "") or re.fullmatch(r'"?\d+"?', val):
        shown = val
    else:
        shown = "<literal value>"
    return (m.group(1).strip() + " " + shown)[:160]


def check_setting(repos, key):
    store = repos.store
    k = key.strip().lower().replace("__", ":")
    out = [f"setting {key}"]
    hub = f"hub:setting:{k}"
    rows = store.db.execute("SELECT src, type, path, line FROM links WHERE dst=? ORDER BY type, path", (hub,)).fetchall()
    if not rows:
        near = store.db.execute("SELECT id FROM parts WHERE source='hub' AND kind='setting' AND id LIKE ? LIMIT 10",
                                ("%" + k.split(":")[-1] + "%",)).fetchall()
        out.append("no index setting " + k + (": near keys " + ", ".join(r[0][12:] for r in near) if near else ""))
    for src, typ, path, line in rows:
        prow = store.db.execute("SELECT source, path, kind, name FROM parts WHERE id=?", (src,)).fetchone()
        if prow:
            out.append(f"  {typ}: {prow[2]} {prow[3].strip()}  {repos.cite(prow[0], path or prow[1], line, line) if line else repos.cite(prow[0], path or prow[1])}")
    leaf = k.split(":")[-1]
    env = "__".join(k.split(":"))
    out.append(f"\ndeploy files naming {leaf} or {env.upper()} (values masked):")
    n = 0
    for source in repos.repos:
        hits = repos.grep(source, ["-i", "-E", r"\b(" + re.escape(leaf) + "|" + re.escape(env) + r")\b"],
                          ["*.tpl", "*.tf", "*.yaml", "*.yml", "*.json", "*.env.example", "*.bicep"])
        for path, ln, body in hits:
            if fnmatch.fnmatch(path.lower(), "*appsettings*.json") and not path.lower().endswith(".tpl"):
                continue  # the index already lists the appsettings files above
            out.append(f"  {repos.cite(source, path, ln, ln)}: {_mask_value(body)}")
            n += 1
            if n >= 40:
                out.append("  ... more; use usages for the full list")
                return "\n".join(out)
    if not n:
        out.append("  none")
    return "\n".join(out)


def check_hub(repos, kind, name):
    """Every part linked to a hub (job, table, topic, process, screen, template, event, tfvar), with the line
    that makes the link."""
    store = repos.store
    k = name.strip().lower()
    hubs = [r[0] for r in store.db.execute("SELECT id FROM parts WHERE id=?", (f"hub:{kind}:{k}",)).fetchall()]
    if not hubs:
        hubs = [r[0] for r in store.db.execute("SELECT id FROM parts WHERE source='hub' AND kind=? AND id LIKE ? "
                                               "LIMIT 5", (kind, f"%{k}%")).fetchall()]
    out = [f"{kind} {name}"]
    if not hubs:
        return "\n".join(out + [f"no index {kind} like {name}; try usages {name}"])
    for hub in hubs:
        out.append(f"\n{hub}:")
        rows = store.db.execute("SELECT src, dst, type, path, line FROM links WHERE (dst=? OR src=?) "
                                "ORDER BY type, path LIMIT 80", (hub, hub)).fetchall()
        for src, dst, typ, path, line in rows:
            other = src if dst == hub else dst
            prow = store.db.execute("SELECT source, path, kind, name, line_start FROM parts WHERE id=?",
                                    (other,)).fetchone()
            if not prow:
                continue
            at = line or prow[4]
            text = ""
            if at and prow[0] in repos.repos:
                try:
                    lines = repos.lines(prow[0], path or prow[1]) or []
                    if 0 < at <= len(lines):
                        text = "  | " + mask(lines[at - 1].strip())[:140]
                except Fail:
                    text = ""
            out.append(f"  {typ}: {prow[2]} {prow[3].strip()}  {repos.cite(prow[0], path or prow[1], at, at) if at else repos.cite(prow[0], path or prow[1])}{text}")
        if kind == "table":
            out += _table_users(repos, hub)
    return "\n".join(out)


def _table_users(repos, hub_id):
    """The code that reads or writes a table through its entity class, DbSet, or repository: one step past the
    hub, so `check table` shows the readers and writers, not only the definitions."""
    store = repos.store
    via = [r[0] for r in store.db.execute(
        "SELECT src FROM links WHERE dst=? AND type IN ('maps-to', 'entity-of', 'configures') "
        "UNION SELECT dst FROM links WHERE src IN (SELECT src FROM links WHERE dst=? AND type='maps-to') "
        "AND type='maps-to' AND dst NOT LIKE 'hub:%'", (hub_id, hub_id)).fetchall()]
    out, seen = [], set()
    for v in via:
        vname = store.db.execute("SELECT name FROM parts WHERE id=?", (v,)).fetchone()
        for src, typ, path, line in store.db.execute(
                "SELECT src, type, path, line FROM links WHERE dst=? AND type IN ('reads', 'writes') "
                "ORDER BY type, path LIMIT 60", (v,)).fetchall():
            if (src, typ) in seen:
                continue
            seen.add((src, typ))
            prow = store.db.execute("SELECT source, path, kind, name, line_start FROM parts WHERE id=?",
                                    (src,)).fetchone()
            if not prow:
                continue
            at = line or prow[4]
            if not out:
                out.append("\n  through its entity, DbSet, or repository:")
            cite = repos.cite(prow[0], path or prow[1], at, at) if at else repos.cite(prow[0], path or prow[1])
            out.append(f"  {typ} (via {vname[0].strip() if vname else v}): {prow[2]} {prow[3].strip()}  {cite}")
    return out


def check(repos, what, name, method=None):
    if what == "route":
        return check_route(repos, name, method)
    if what == "setting":
        return check_setting(repos, name)
    if what in ("job", "table", "topic", "process", "screen", "template", "event", "tfvar", "field", "option",
                "api", "variable"):
        text = check_hub(repos, what, name)
        if what == "job":
            extra = []
            for source in repos.repos:
                for path, ln, body in repos.grep(source, ["-w", "-F", "-e", name], ["*.cs"])[:40]:
                    if re.search(r"RecurringJob|AddOrUpdate|Cron\.|\.Schedule\(|\.Enqueue", body):
                        extra.append(f"  {repos.cite(source, path, ln, ln)} | {mask(body.strip())[:160]}")
            text += "\n\nscheduling lines naming it:\n" + ("\n".join(extra) if extra else "  none found")
        return text
    raise Fail(f"unknown check {what!r}: use route, setting, job, table, topic, process, screen, template, event, tfvar, "
               "field, option, api, variable")
