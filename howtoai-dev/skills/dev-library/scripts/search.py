"""Hybrid search over the store: keyword (FTS5 BM25 with split code names and body words), meaning vectors, and
exact names, merged by reciprocal rank across every wording; then a diverse top list (at most two hits per file,
near-copies folded, code and docs both present) and a bounded walk along typed links."""

import collections
import hashlib
import posixpath
import re

from common import split_words
import vectors

RRF_K = 60
PER_LIST = 60
PER_FILE = 2
MIN_EACH = 3          # code and doc hits guaranteed in the top list when both exist
TEST_PENALTY = 0.6
SAME_FOLDER_BOOST = 1.3
CODE_KINDS = {"class", "interface", "record", "struct", "enum", "method", "constructor", "function", "component",
              "module", "dbset", "table", "procedure", "resource", "tfmodule", "process", "task", "gateway-route",
              "pipeline", "settings-file", "file", "slice", "activity", "gateway", "row"}
DOC_KINDS = {"doc", "doc-page"}
TEST_PATH = re.compile(r"(^|/)(tests?|__tests__|spec|e2e|cypress)(/|$)|\.tests?/|tests?\.(cs|py|ts|tsx|js)$|"
                       r"(^|/)test_[^/]+\.py$|\.(test|spec)\.[jt]sx?$|Tests?\.cs$", re.I)
# Link types worth following, most useful first; inherits and creates mostly add base classes and test factories.
LINK_ORDER = ["serves", "calls-api", "routes-to", "matches", "reads", "writes", "publishes", "subscribes",
              "runs-task", "waits-for", "calls", "maps-to", "defines", "references", "reads-setting", "schedules",
              "runs-job", "registers", "renders", "deploys", "uses-template", "uses-module", "describes", "imports",
              "shows", "links-to", "inherits", "creates"]
SKIP_DEEP = {"inherits", "creates", "imports", "links-to"}
LAYERS = ["wiki", "repo-docs", "backend", "frontend", "bpmn", "sql", "terraform", "pipelines", "settings", "tests",
          "other"]
# How `show` groups a part's links: (link type, the part is the target?) -> role.
ROLES = [("callers", {("calls", True)}), ("callees", {("calls", False)}),
         ("registration and scheduling", {("registers", True), ("schedules", True), ("registers", False),
                                          ("schedules", False), ("runs-job", False)}),
         ("tests", {("tests", True), ("tests", False)}),
         ("routes and screens", {("serves", False), ("calls-api", False), ("routes-to", False), ("routes-to", True),
                                 ("matches", False), ("matches", True), ("shows", False), ("serves", True),
                                 ("calls-api", True)}),
         ("data", {("reads", False), ("writes", False), ("maps-to", False), ("defines", False), ("entity-of", False),
                   ("configures", False), ("configures", True), ("maps-to", True), ("references", False),
                   ("references", True)}),
         ("settings", {("reads-setting", False), ("defines", False), ("declares", False), ("sets", False)}),
         ("events and workflow", {("publishes", False), ("subscribes", False), ("handles", False),
                                  ("runs-task", False), ("runs-task", True), ("waits-for", False),
                                  ("correlates", False), ("named", False), ("uses-template", False),
                                  ("flows-to", False), ("flows-to", True), ("reads-variable", False),
                                  ("sets-variable", False)}),
         ("docs", {("describes", True), ("describes", False), ("links-to", False), ("links-to", True)}),
         ("types", {("uses-type", False), ("uses-type", True), ("inherits", False), ("inherits", True),
                    ("creates", False), ("creates", True)}),
         ("structure", {("imports", False), ("imports", True), ("renders", False), ("renders", True),
                        ("deploys", False), ("uses-template", True), ("uses-module", False),
                        ("part-of-module", False)})]


DOC_SOURCES = set()  # the docs folders of the settings; library.py fills it
REPO_LAYERS = {}  # repository name -> the layer its settings name (`layer`); library.py fills it


def layer_of(source, path, kind=""):
    if not path:
        return "other"
    if source == "library":
        return "concepts"
    low = path.lower()
    if source in DOC_SOURCES:
        return "wiki"
    if source in REPO_LAYERS:
        return REPO_LAYERS[source]
    if TEST_PATH.search(path):
        return "tests"
    ext = low.rsplit(".", 1)[-1] if "." in low else ""
    return {"md": "repo-docs", "cs": "backend", "ts": "frontend", "tsx": "frontend", "js": "frontend",
            "jsx": "frontend", "bpmn": "bpmn", "dmn": "bpmn", "sql": "sql", "tf": "terraform", "tfvars": "terraform",
            "yml": "pipelines", "yaml": "pipelines", "json": "settings"}.get(ext, "other")


def _fts_query(q):
    words = set(split_words(q)) | {w.lower() for w in re.findall(r"[A-Za-z0-9]+", q)}
    words = [w for w in words if len(w) > 1]
    return " OR ".join(f'"{w}"' for w in sorted(words))


def keyword(store, q, kinds=None, limit=PER_LIST):
    fq = _fts_query(q)
    if not fq:
        return []
    rows = store.db.execute(
        "SELECT f.id, p.kind FROM fts f JOIN parts p ON p.id = f.id WHERE fts MATCH ? "
        "ORDER BY bm25(fts, 0.0, 6.0, 3.0, 1.0) LIMIT ?", (fq, limit * 3)).fetchall()
    return [i for i, k in rows if not kinds or k in kinds][:limit]


def exact(store, q, kinds=None):
    toks = {t.lower() for t in re.findall(r"[A-Za-z_][A-Za-z0-9_.:/{}-]{2,}", q)}
    if not toks:
        return []
    marks = ",".join("?" * len(toks))
    rows = store.db.execute(f"SELECT id, kind FROM parts WHERE lower(name) IN ({marks}) OR lower(qual) IN ({marks})",
                            list(toks) * 2).fetchall()
    return [i for i, k in rows if not kinds or k in kinds][:PER_LIST]


def search(store, queries, top=10, hops=1, kinds=None, embedder=None, ctx=None):
    scores, found = {}, {}

    def add(ids, method):
        for rank, pid in enumerate(ids):
            scores[pid] = scores.get(pid, 0.0) + 1.0 / (RRF_K + rank + 1)
            found.setdefault(pid, set()).add(method)

    vec_ids, mat = (None, None)
    if embedder is not None and embedder.ok:
        vec_ids, mat = vectors.load(store)
    for q in queries:
        add(keyword(store, q, kinds), "keyword")
        add(exact(store, q, kinds), "name")
        if vec_ids:
            qv = embedder.embed([q])[0]
            hits = [pid for pid, _ in vectors.nearest(vec_ids, mat, qv, PER_LIST * 2)]
            if kinds:
                kmap = _rows(store, hits)
                hits = [h for h in hits if kmap.get(h, (None,))[0] in kinds]
            add(hits[:PER_LIST], "meaning")
    wants_tests = any(re.search(r"\btest", q, re.I) for q in queries)
    rows = _rows(store, list(scores))
    for pid, row in rows.items():
        if not wants_tests and row[2] and TEST_PATH.search(row[2]):
            scores[pid] *= TEST_PENALTY
    ranked = sorted(scores, key=lambda p: -scores[p])
    if ranked and rows.get(ranked[0]) and rows[ranked[0]][2]:
        # Same screen first: after the top hit, parts in its folder outrank same-named parts elsewhere.
        top_src, top_dir = rows[ranked[0]][1], posixpath.dirname(rows[ranked[0]][2])
        for pid, row in rows.items():
            if pid != ranked[0] and row[1] == top_src and row[2] and posixpath.dirname(row[2]) == top_dir:
                scores[pid] *= SAME_FOLDER_BOOST
        ranked = [ranked[0]] + sorted(ranked[1:], key=lambda p: -scores[p])
    picked, also = _diverse(store, ranked, rows, top, kinds)
    hits = []
    for pid in picked:
        h = dict(describe(store, pid, ctx), score=round(scores[pid], 4), found_by=sorted(found[pid]))
        if also.get(pid):
            h["also_in"] = also[pid][:5]
        hits.append(h)
    linked = walk(store, picked, hops, ctx=ctx) if hops > 0 else []
    # Which layers the hits and their links cover, so the agent can search for the ones a question names.
    layers = collections.Counter(layer_of(h.get("source"), h.get("path")) for h in hits)
    linked_ids = {x for e in linked for x in (e["from"], e["to"]) if not x.startswith("hub:")}
    linked_layers = collections.Counter(layer_of(s, p) for (_, s, p, _) in _rows(store, list(linked_ids)).values())
    return {"hits": hits, "linked": linked, "vectors": bool(vec_ids), "wordings": len(queries),
            "layers": {"hits": dict(layers), "links": dict(linked_layers)},
            "layers_without_hits": [n for n in LAYERS[:-1] if n not in layers]}


def _rows(store, ids):
    out = {}
    for i in range(0, len(ids), 400):
        chunk = ids[i:i + 400]
        marks = ",".join("?" * len(chunk))
        for pid, kind, source, path, text in store.db.execute(
                f"SELECT id, kind, source, path, text FROM parts WHERE id IN ({marks})", chunk):
            out[pid] = (kind, source, path, text)
    return out


def _diverse(store, ranked, rows, top, kinds):
    """At most PER_FILE hits per file, near-copies folded into the first, and both code and docs present."""
    per_file, seen_text, picked, also = {}, {}, [], {}
    pool = []
    for pid in ranked:
        row = rows.get(pid)
        if not row:
            continue
        kind, source, path, text = row
        key = hashlib.sha1(re.sub(r"\s+", " ", f"{kind}|{text}").encode("utf-8", "replace")).hexdigest()
        if text and key in seen_text:
            also.setdefault(seen_text[key], []).append(f"{source}:{path}")
            continue
        seen_text[key] = pid
        fkey = (source, path)
        if path and per_file.get(fkey, 0) >= PER_FILE:
            continue
        per_file[fkey] = per_file.get(fkey, 0) + 1
        pool.append(pid)
        if len(pool) >= top * 4:
            break
    picked = pool[:top]
    if not kinds:
        for want in (CODE_KINDS, DOC_KINDS):
            have = [p for p in picked if rows[p][0] in want]
            extra = [p for p in pool[top:] if rows[p][0] in want]
            while len(have) < MIN_EACH and extra:
                # Replace the lowest-ranked hit of the other side.
                other = [p for p in picked if rows[p][0] not in want]
                if len(other) <= MIN_EACH:
                    break
                picked.remove(other[-1])
                nxt = extra.pop(0)
                picked.append(nxt)
                have.append(nxt)
    return picked, also


def where(store, row, ctx):
    """A citation: `repo/path:lines @ commit` for code, the page path with its date or commit for docs."""
    pid, kind, name, qual, source, path, ls, le = row[:8]
    if source == "hub" or not path:
        return f"{kind} {name}"
    c = (ctx or {}).get(source) or {}
    prefix = c.get("prefix", source)
    full = f"{prefix}/{path}"
    if kind in DOC_KINDS:
        page = store.db.execute("SELECT text FROM parts WHERE source=? AND path=? AND kind='doc-page'",
                                (source, path)).fetchone()
        m = re.search(r"\b(20\d\d-\d\d-\d\d)\b", page[0]) if page else None
        if m:
            return f"{full} (updated {m.group(1)})"
        if c.get("commit"):
            return f"{full} @ {c['commit'][:10]} ({c.get('date', '')})".replace(" ()", "")
        return full
    lines = f":{ls}-{le or ls}" if ls else ""
    return f"{full}{lines}" + (f" @ {c['commit'][:10]}" if c.get("commit") else "")


def describe(store, pid, ctx=None):
    row = store.db.execute("SELECT id, kind, name, qual, source, path, line_start, line_end, text FROM parts "
                           "WHERE id=?", (pid,)).fetchone()
    if not row:
        return {"id": pid}
    d = {"id": row[0], "kind": row[1], "name": row[2].strip(), "source": row[4], "path": row[5],
         "lines": [row[6], row[7]] if row[6] else None, "cite": where(store, row, ctx)}
    if row[1] in DOC_KINDS:
        d["text"] = _cut(row[8], 2500)
        m = re.search(r"\(updated (20\d\d-\d\d-\d\d)\)", d["cite"])
        if m:
            d["page_updated"] = m.group(1)
        fam = family(store, row[4], row[5])
        if any(fam.values()):
            d["family"] = fam
    elif row[1] == "concept":
        d["summary"] = _cut(row[8], 1500)
    else:
        d["summary"] = _cut(row[8].split(" uses: ")[0], 300)
        if _has_summaries(store):
            s = store.db.execute("SELECT text FROM summaries WHERE id=? AND type='card'", (pid,)).fetchone()
            if s and s[0]:
                d["business"] = _cut(s[0], 400)  # the layer 4 card: what the part does, in business words
    return d


def _has_summaries(store):
    if not hasattr(store, "_has_summaries"):
        store._has_summaries = bool(store.db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='summaries'").fetchone())
    return store._has_summaries


def _cut(text, n):
    if len(text) <= n:
        return text
    cut = text[:n].rsplit(" ", 1)[0]
    return cut + " …(more: run show)"


def walk(store, start_ids, hops=1, per_part=8, max_total=40, ctx=None):
    """Typed links around the given parts, both directions, through hubs, up to `hops` steps, useful types first."""
    order = {t: i for i, t in enumerate(LINK_ORDER)}
    seen, out, frontier = set(start_ids), [], list(start_ids)
    for depth in range(hops):
        nxt = []
        for pid in frontier:
            rows = store.db.execute(
                "SELECT src, dst, type, conf, line, path FROM links WHERE src=? AND type<>'contains' "
                "UNION SELECT src, dst, type, conf, line, path FROM links WHERE dst=? AND type<>'contains'",
                (pid, pid)).fetchall()
            rows = [r for r in rows if not (depth > 0 and r[2] in SKIP_DEEP)
                    and not (r[5] and TEST_PATH.search(r[5]) and depth > 0)]
            rows.sort(key=lambda r: order.get(r[2], 99))
            for src, dst, typ, conf, line, _ in rows[:per_part]:
                other = dst if src == pid else src
                out.append({"from": src, "type": typ, "to": dst, "conf": conf, "line": line})
                if other.startswith("hub:"):
                    # A hub is a join point: show who else meets there.
                    for s2, d2, t2 in store.db.execute(
                            "SELECT src, dst, type FROM links WHERE (dst=? OR src=?) AND src<>? AND dst<>? LIMIT ?",
                            (other, other, pid, pid, per_part)).fetchall():
                        out.append({"from": s2, "type": t2, "to": d2, "conf": "via hub", "line": None})
                        o2 = d2 if s2 == other else s2
                        if o2 not in seen:
                            seen.add(o2)
                            nxt.append(o2)
                elif other not in seen:
                    seen.add(other)
                    nxt.append(other)
            if len(out) >= max_total * 2:
                break
        frontier = nxt
    out.sort(key=lambda e: order.get(e["type"], 99))
    ids = list({x for e in out for x in (e["from"], e["to"])})
    names = {}
    for i in range(0, len(ids), 400):
        chunk = ids[i:i + 400]
        marks = ",".join("?" * len(chunk))
        for row in store.db.execute(f"SELECT id, kind, name, qual, source, path, line_start, line_end FROM parts "
                                    f"WHERE id IN ({marks})", chunk):
            names[row[0]] = (f"{row[1]} {row[2].strip()}", where(store, row, ctx))
    uniq, seen_e = [], set()
    for e in out:
        key = (e["from"], e["type"], e["to"])
        if key in seen_e:
            continue
        seen_e.add(key)
        fn, fw = names.get(e["from"], (e["from"], ""))
        tn, tw = names.get(e["to"], (e["to"], ""))
        e.update(from_name=fn, to_name=tn, from_cite=fw, to_cite=tw)
        uniq.append(e)
    return uniq[:max_total]


def family(store, source, path, max_each=12):
    """A doc page's parent, children, and siblings, by the page-folder layout (page.md with its subpages in
    page/), as title and part id, so the agent can open a neighbour page."""
    if not path.endswith(".md"):
        return {}
    folder, stem = posixpath.dirname(path), path[:-3]
    rows = store.db.execute("SELECT path, name FROM parts WHERE source=? AND kind='doc-page' AND "
                            "(path=? OR path LIKE ? OR path LIKE ?)",
                            (source, folder + ".md", stem + "/%", (folder + "/%") if folder else "%")).fetchall()
    out = {"parent": [], "children": [], "siblings": []}
    for p, title in sorted(rows):
        if p == path:
            continue
        item = {"title": title.strip(), "id": f"{source}:{p}"}
        if p == folder + ".md":
            out["parent"].append(item)
        elif posixpath.dirname(p) == stem:
            out["children"].append(item)
        elif posixpath.dirname(p) == folder:
            out["siblings"].append(item)
    return {k: v[:max_each] for k, v in out.items()}


def grouped(store, pid, ctx=None, per_role=12):
    """A part's links grouped by role (callers, callees, registration, tests, routes, data, settings, events,
    docs, types, structure), each partner with its cite; hubs are expanded to the parts that meet there."""
    role_of = {}
    for role, keys in ROLES:
        for k in keys:
            role_of.setdefault(k, role)
    rows = store.db.execute("SELECT src, dst, type FROM links WHERE (src=? OR dst=?) AND type<>'contains'",
                            (pid, pid)).fetchall()
    out = collections.OrderedDict((role, []) for role, _ in ROLES)
    seen = set()

    def add(role, other, typ, via=None):
        if (role, other) in seen or other == pid:
            return
        seen.add((role, other))
        out.setdefault(role, [])
        if len(out[role]) < per_role:
            row = store.db.execute("SELECT id, kind, name, qual, source, path, line_start, line_end FROM parts "
                                   "WHERE id=?", (other,)).fetchone()
            label = f"{row[1]} {row[2].strip()}" if row else other
            out[role].append({"id": other, "type": typ, "name": label, "cite": where(store, row, ctx) if row else "",
                              **({"via": via} if via else {})})

    for src, dst, typ in rows:
        incoming = dst == pid
        other = src if incoming else dst
        role = role_of.get((typ, incoming), "structure")
        if other.startswith("hub:"):
            add(role, other, typ)
            for s2, d2, t2 in store.db.execute("SELECT src, dst, type FROM links WHERE (src=? OR dst=?) AND "
                                               "src<>? AND dst<>? LIMIT 40", (other, other, pid, pid)).fetchall():
                add(role, d2 if s2 == other else s2, t2, via=other)
        else:
            add(role, other, typ)
    return {k: v for k, v in out.items() if v}


def related(store, start, ctx=None, cap=150, k_similar=8):
    """For parts the agent has read: their one-link neighbours, their nearest neighbours by meaning, and those
    neighbours' own links, as one short line each, grouped by layer. Not ranked by the question: the agent picks."""
    ids = []
    for s in start:
        row = _rows(store, [s]).get(s)
        if row and row[0] not in ("file", "module", "doc-page", "settings-file", "pipeline"):
            ids.append(s)
        else:  # a file or page: every part in it
            src, path = (row[1], row[2]) if row else s.partition(":")[::2]
            ids += [r[0] for r in store.db.execute("SELECT id FROM parts WHERE source=? AND path=?", (src, path))]
    start_set = set(ids)

    def neighbours(pids):
        found = set()
        for p in pids:
            for src, dst in store.db.execute("SELECT src, dst FROM links WHERE (src=? OR dst=?) AND type NOT IN "
                                             "('contains','inherits','creates')", (p, p)):
                other = dst if src == p else src
                if other.startswith("hub:"):
                    for s2, d2 in store.db.execute("SELECT src, dst FROM links WHERE (src=? OR dst=?) LIMIT 20",
                                                   (other, other)):
                        found.add(d2 if s2 == other else s2)
                else:
                    found.add(other)
        return {f for f in found if not f.startswith("hub:")} - start_set

    one = neighbours(ids)
    similar = set()
    vec_ids, mat = vectors.load(store)
    if vec_ids:
        row_of = {pid: i for i, pid in enumerate(vec_ids)}
        for p in ids:
            i = row_of.get(p)
            if i is None:
                continue
            for pid, _ in vectors.nearest(vec_ids, mat, mat[i], k_similar + 1):
                if pid != p:
                    similar.add(pid)
    similar -= start_set
    second = neighbours(similar) - one - similar
    routes = {}
    for name, group in (("link", one), ("similar", similar), ("similar+link", second)):
        for p in group:
            routes.setdefault(p, name)
    quota = {"link": cap * 2 // 5, "similar": cap * 2 // 5, "similar+link": cap // 5}
    rows = _rows(store, list(routes))
    lines = collections.defaultdict(list)
    used = collections.Counter()
    for p in sorted(routes, key=lambda x: (["link", "similar", "similar+link"].index(routes[x]), x)):
        r = rows.get(p)
        if not r or used[routes[p]] >= quota[routes[p]]:
            continue
        used[routes[p]] += 1
        full = store.db.execute("SELECT id, kind, name, qual, source, path, line_start, line_end, card, text FROM parts "
                                "WHERE id=?", (p,)).fetchone()
        blurb = re.sub(r"\s+", " ", (full[8] or full[9] or "").split(" uses: ")[0])[:90]
        lines[layer_of(r[1], r[2])].append(f"{full[1]} {full[2].strip()} | {where(store, full[:8], ctx)} | "
                                           f"{routes[p]} | {p} | {blurb}")
    return {"start": len(ids), "counts": dict(used), "by_layer": {k: v for k, v in sorted(lines.items())}}


# Resolve: who uses the touched code first ----------------------------------------------------------

# A link into a touched part, by its type: the role the other part plays.
ROLE_IN = {"calls": "caller", "renders": "rendered by", "imports": "imported by", "registers": "registered by",
           "schedules": "scheduled by", "runs-task": "run by workflow task", "tests": "tested by",
           "inherits": "subclass", "creates": "created by", "uses-type": "uses it as a type", "reads": "reads it",
           "writes": "writes it", "configures": "configures it", "maps-to": "maps to it", "shows": "shows it",
           "handles": "handles it", "references": "references it",
           "flows-to": "comes before it in the workflow"}
# A touched part's link to a hub, by its type: who else meets there, and as what.
ROLE_HUB = {"serves": "calls its route", "calls-api": "serves the route it calls", "publishes": "receives its message",
            "subscribes": "sends its message", "schedules": "same job", "runs-job": "same job",
            "uses-template": "same template", "shows": "same screen", "reads-setting": "same setting",
            "defines": "same key", "handles": "raises its event", "sets-field": "reads the same field",
            "reads-field": "sets the same field", "offers": "same option", "runs-on": "same option",
            "uses-api": None, "maps-to": None, "reads": None, "writes": None, "references": None,
            "correlates": "same message", "waits-for": "same message", "runs-task": "same task topic",
            "reads-variable": "uses the same process variable", "sets-variable": "uses the same process variable"}
ROLE_ORDER = ["caller", "rendered by", "imported by", "calls its route", "serves the route it calls",
              "receives its message", "sends its message", "raises its event", "run by workflow task",
              "same task topic", "same message", "registered by", "scheduled by", "same job", "reads the same field",
              "sets the same field", "same option", "comes before it in the workflow", "uses the same process variable", "same template", "same screen", "same setting", "same key",
              "tested by", "subclass", "created by", "handles it", "reads it", "writes it", "maps to it",
              "configures it", "shows it", "references it", "uses it as a type"]
DOC_LINKS = {"describes", "concept-of", "links-to"}
COMMON_FAN_IN = 20   # a part with more callers than this is a common helper: kept, listed last
MEMBER_KINDS = ("method", "constructor", "function", "task", "activity", "gateway")


def fan_in(store, pid, cache):
    if pid not in cache:
        cache[pid] = store.db.execute("SELECT count(*) FROM links WHERE dst=? AND type IN "
                                      "('calls','renders','imports','uses-type','inherits')", (pid,)).fetchone()[0]
    return cache[pid]


def _label(store, pid, ctx):
    row = store.db.execute("SELECT id, kind, name, qual, source, path, line_start, line_end FROM parts WHERE id=?",
                           (pid,)).fetchone()
    if not row:
        return None
    return {"id": pid, "kind": row[1], "name": row[2].strip(), "cite": where(store, row, ctx),
            "layer": layer_of(row[4], row[5]), "path": row[5]}


def resolve_view(store, touched, ctx=None, per_role=25):
    """For the parts of the files a change touches: who uses them (callers, importers, renders, routes, messages,
    jobs, tests, types), the calls made next to them (siblings), and the tables they use with every other reader
    and writer. Nothing is dropped: each list is ordered, and common helpers are marked, not removed."""
    tset = set(touched)
    names = {}
    for pid in touched:
        lab = _label(store, pid, ctx)
        if lab:
            names[pid] = lab["name"]
    cache = {}
    who, seen = [], set()

    def add(role, other, target, line=None, via=None):
        key = (role, other, target)
        if key in seen or other in tset or other.startswith("hub:"):
            return
        seen.add(key)
        lab = _label(store, other, ctx)
        if not lab:
            return
        who.append(dict(lab, role=role, of=names.get(target, target), line=line, **({"via": via} if via else {})))

    marks = ",".join("?" * len(touched))
    for src, dst, typ, line in store.db.execute(
            f"SELECT src, dst, type, line FROM links WHERE dst IN ({marks}) AND type<>'contains'", touched):
        if typ in DOC_LINKS or src.startswith("hub:"):
            continue
        add(ROLE_IN.get(typ, f"{typ} (in)"), src, dst, line)
    for src, dst, typ in store.db.execute(
            f"SELECT src, dst, type FROM links WHERE src IN ({marks}) AND dst LIKE 'hub:%'", touched):
        role = ROLE_HUB.get(typ, "same " + dst.split(":")[1])
        if role is None:
            continue
        for s2, d2, t2, l2 in store.db.execute("SELECT src, dst, type, line FROM links WHERE (dst=? OR src=?) "
                                               "LIMIT 80", (dst, dst)):
            other = d2 if s2 == dst else s2
            if other.startswith("hub:"):
                # a catch-all gateway route or a message alias: one more step
                for s3, d3, t3, l3 in store.db.execute("SELECT src, dst, type, line FROM links WHERE (dst=? OR src=?) "
                                                       "AND type NOT IN ('matches','named') LIMIT 40", (other, other)):
                    o3 = d3 if s3 == other else s3
                    if not o3.startswith("hub:"):
                        add(role, o3, src, l3, via=other)
                continue
            if t2 == typ and typ not in ("schedules", "uses-template", "reads-setting", "defines"):
                continue  # another server of the same route is not a user
            add(role, other, src, l2, via=dst)
    rank = {r: i for i, r in enumerate(ROLE_ORDER)}
    who.sort(key=lambda w: (rank.get(w["role"], 99), w["layer"], w["path"] or "", w["name"]))
    counts = collections.Counter(w["role"] for w in who)
    shown, per = [], collections.Counter()
    for w in who:
        per[w["role"]] += 1
        if per[w["role"]] <= per_role:
            shown.append(w)
    return {"who_uses": shown, "who_uses_counts": dict(counts), "siblings": siblings(store, touched, tset, ctx, cache),
            "data": data_users(store, touched, ctx)}


def siblings(store, touched, tset, ctx, cache, max_callers=40, top=25):
    """Calls made next to a touched method elsewhere: for each caller of a touched method, the other methods it
    calls. A second helper that the fix must change too often shows up here (cancel and clean, send and log)."""
    count, via = collections.Counter(), {}
    members = [p for p in touched if (store.db.execute("SELECT kind FROM parts WHERE id=?", (p,)).fetchone() or
                                      ("",))[0] in MEMBER_KINDS]
    for m in members:
        callers = [r[0] for r in store.db.execute("SELECT DISTINCT src FROM links WHERE dst=? AND type='calls' "
                                                  "LIMIT ?", (m, max_callers))]
        for c in callers:
            for (d,) in store.db.execute("SELECT DISTINCT dst FROM links WHERE src=? AND type='calls'", (c,)):
                if d in tset or d == m:
                    continue
                count[d] += 1
                via.setdefault(d, (c, m))
    out = []
    for d, n in sorted(count.items(), key=lambda kv: (-kv[1], kv[0])):
        lab = _label(store, d, ctx)
        if not lab:
            continue
        caller = _label(store, via[d][0], ctx) or {"name": via[d][0], "cite": ""}
        fi = fan_in(store, d, cache)
        out.append(dict(lab, times=n, next_to=store.db.execute("SELECT name FROM parts WHERE id=?",
                                                              (via[d][1],)).fetchone()[0].strip(),
                        in_caller=caller["name"], caller_cite=caller["cite"],
                        **({"common": f"{fi} callers"} if fi > COMMON_FAN_IN else {})))
    out.sort(key=lambda s: ("common" in s, -s["times"]))
    return out[:top]


def data_users(store, touched, ctx, per_table=30):
    """The tables the touched code uses (directly, or through a DbSet, entity class, or repository), each with
    every part that defines, maps, reads, or writes it."""
    marks = ",".join("?" * len(touched))
    tables = set()
    for (d,) in store.db.execute(f"SELECT dst FROM links WHERE src IN ({marks}) AND dst LIKE 'hub:table:%'", touched):
        tables.add(d)
    # through a DbSet or an entity class the touched code reads or writes, or is
    via_parts = {r[0] for r in store.db.execute(
        f"SELECT dst FROM links WHERE src IN ({marks}) AND type IN ('reads','writes','uses-type','maps-to')", touched)}
    via_parts |= set(touched)
    for chunk in [list(via_parts)[i:i + 400] for i in range(0, len(via_parts), 400)]:
        m2 = ",".join("?" * len(chunk))
        for (d,) in store.db.execute(f"SELECT dst FROM links WHERE src IN ({m2}) AND type IN ('maps-to','entity-of') "
                                     f"AND dst LIKE 'hub:table:%'", chunk):
            tables.add(d)
    out = []
    for t in sorted(tables):
        users, seen = [], set()
        reps = [t] + [r[0] for r in store.db.execute(
            "SELECT src FROM links WHERE dst=? AND type IN ('maps-to','entity-of','configures') "
            "UNION SELECT l2.dst FROM links l1 JOIN links l2 ON l2.src = l1.src WHERE l1.dst=? AND "
            "l1.type='maps-to' AND l2.type='maps-to' AND l2.dst NOT LIKE 'hub:%'", (t, t))]
        for rep in reps:
            for src, dst, typ, line in store.db.execute(
                    "SELECT src, dst, type, line FROM links WHERE (dst=? OR src=?) AND type IN "
                    "('reads','writes','defines','maps-to','entity-of','references','configures') LIMIT 200",
                    (rep, rep)):
                other = src if dst == rep else dst
                if other.startswith("hub:") or (other, typ) in seen:
                    continue
                seen.add((other, typ))
                lab = _label(store, other, ctx)
                if lab:
                    users.append(dict(lab, use=typ, touched=other in touched, line=line))
        order = {"writes": 0, "reads": 1, "defines": 2, "maps-to": 3, "entity-of": 3, "configures": 4,
                 "references": 5}
        users.sort(key=lambda u: (u["touched"], order.get(u["use"], 9), u["layer"], u["path"] or ""))
        out.append({"table": t.split(":", 2)[2], "users": users[:per_table], "count": len(users)})
    return out


def link_role(store, e, tset, cache):
    """Where a walked link sits in the Resolve order, and whether its far end is a common helper."""
    if e["type"] in DOC_LINKS:
        return "docs", 7
    inbound = e["to"] in tset or (e["from"] not in tset and e["to"] not in tset and e["type"] in ROLE_IN)
    far = e["from"] if e["to"] in tset else e["to"]
    if not far.startswith("hub:") and fan_in(store, far, cache) > COMMON_FAN_IN and e["type"] in (
            "calls", "renders", "imports", "uses-type", "inherits"):
        return "common helper", 9
    if e["type"] in ("calls", "renders", "imports") and inbound:
        return "who uses this", 0
    if e["type"] in ("registers", "schedules", "runs-job", "runs-task", "tests"):
        return "registration and tests", 1
    if e["type"] in ("serves", "calls-api", "routes-to", "matches", "shows", "publishes", "subscribes",
                     "handles", "correlates", "waits-for", "sets-field", "reads-field"):
        return "routes, messages, fields", 2
    if e["type"] in ("reads", "writes", "maps-to", "defines", "entity-of", "configures", "references",
                     "reads-setting"):
        return "data and settings", 3
    if e["type"] in ("calls", "renders", "imports"):
        return "outbound", 5
    return "types and structure", 6


def doc_match(text, input_names, terms):
    """`strong` when a doc names an input file's type or two of the request's words; otherwise `weak`."""
    low = (text or "").lower()
    if any(n.lower() in low for n in input_names if len(n) >= 6):
        return "strong"
    return "strong" if sum(1 for t in terms if t in low) >= 2 else "weak"


def compact(hits, linked=(), limit_links=30):
    """One line per hit: rank, kind, name, cite, the business line or summary cut short, and the id."""
    lines = []
    for i, h in enumerate(hits, 1):
        blurb = re.sub(r"\s+", " ", h.get("business") or h.get("summary") or h.get("text") or "")[:110]
        also = f" (+{len(h['also_in'])} copies)" if h.get("also_in") else ""
        lines.append(f"{i:>2}. {h.get('kind', '')} {h.get('name', '')} | {h.get('cite', '')}{also} | {blurb} | {h['id']}")
    if linked:
        lines.append(f"links ({len(linked)}):")
        for e in list(linked)[:limit_links]:
            lines.append(f"  {e.get('from_name', e['from'])} -{e['type']}-> {e.get('to_name', e['to'])} | "
                         f"{e.get('to_cite') or e.get('from_cite', '')}")
    return lines
