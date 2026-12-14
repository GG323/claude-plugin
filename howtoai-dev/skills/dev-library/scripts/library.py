"""dev-library: a local index of a workspace's docs and code, with typed links and hybrid search.

Usage (prints one JSON object; exit 0 on success, 1 on an unexpected error, 2 on a setup problem):
  library.py status  [--workspace W] [--user-file F]
  library.py index   [--workspace W] [--user-file F] [--source NAME ...] [--no-fetch] [--full] [--dry-run]
  library.py search  "wording 1" ["wording 2" ...] [--top 10] [--hops 1] [--kinds doc,code] [--workspace W]
  library.py resolve --paths P [P ...] [--query "request"] [--top 12] [--out FILE] [--workspace W]
  library.py show    ID [--context 0] [--workspace W]
  library.py read    TARGET [TARGET ...] [--lines 60] [--max-lines 900]   (plain text)
  library.py check   route|setting|job|table|... NAME [--method POST]     (plain text)

status needs only the standard library. index and search use tree-sitter and chromadb when present;
without them the summary names what was skipped. The store is replaced only when an index run succeeds.
"""

import argparse
import json
import os
import sys
import time

sys.dont_write_bytecode = True  # no __pycache__ in the plugin folders, even without -B
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))  # -I leaves the script's folder off sys.path

from common import Fail, Result, glob_match, now_iso, out, redact, sha1  # noqa: E402
import sources  # noqa: E402
from store import Store  # noqa: E402

LOG_KEEP = 20
EXTRACTOR_VERSION = "4"  # raise when an extractor changes what it emits: every file is extracted again
DEFAULT_STORE = "AGENTS/state/dev-library"


def _store_dir(ws, lib):
    return sources.ws_path(ws, lib.get("store") or DEFAULT_STORE)


def _configured(lib):
    repos = [dict(r, type="repo") for r in lib.get("repos") or []]
    docs = [dict(d, type="docs") for d in lib.get("docs") or []]
    names = [s.get("name") for s in repos + docs]
    if not repos and not docs:
        raise Fail("no sources: add repos or docs under howtoai-dev.library in AGENTS/settings.json")
    bad = [s for s in repos + docs if not s.get("name") or not s.get("path")]
    if bad or len(set(names)) != len(names):
        raise Fail("every library source needs a unique name and a path (howtoai-dev.library.repos/docs)")
    return repos + docs


def _now(lib):
    """Seconds since the epoch: now, or the --as-of date (YYYY-MM-DD, end of day UTC), so tests can fix it."""
    as_of = lib.get("_as_of")
    if not as_of:
        return time.time()
    import datetime
    try:
        d = datetime.datetime.strptime(as_of, "%Y-%m-%d").replace(tzinfo=datetime.timezone.utc)
    except ValueError:
        raise Fail(f"--as-of must be a date as YYYY-MM-DD, got {as_of!r}")
    return d.timestamp() + 86399


def _refresh_state(ws, src, lib):
    """Age of a docs copy made by another tool, from the stamp file the settings name."""
    ref = src.get("refresh") or {}
    stamp = ref.get("stamp")
    if not stamp:
        return None
    p = sources.ws_path(ws, stamp)
    if not os.path.exists(p):
        return {"skill": ref.get("skill"), "age_days": None, "offer": True, "note": "stamp file missing"}
    age = (_now(lib) - os.path.getmtime(p)) / 86400
    limit = int(lib.get("refresh_after_days") or 7)
    return {"skill": ref.get("skill"), "age_days": round(age, 1), "offer": age > limit, "limit_days": limit}


# status ---------------------------------------------------------------------------------------------

def cmd_status(a):
    ws, lib = sources.load_settings(a.workspace, a.user_file)
    lib["_as_of"] = a.as_of
    srcs = _configured(lib)
    sdir = _store_dir(ws, lib)
    live = os.path.join(sdir, "library.db")
    res = {"ok": True, "workspace": ws, "store": os.path.relpath(live, ws).replace(os.sep, "/"),
           "exists": os.path.exists(live), "sources": []}
    store = Store(live) if os.path.exists(live) else None
    if store:
        res["indexed_at"] = store.get("indexed_at")
        res["counts"] = store.counts()
        res["size_mb"] = round(os.path.getsize(live) / 1e6, 1)
    for s in srcs:
        entry = {"name": s["name"], "type": s["type"], "path": s["path"]}
        full = sources.ws_path(ws, s["path"])
        if not os.path.exists(full):
            entry["missing"] = True
        elif s["type"] == "repo":
            indexed = store.get(f"commit:{s['name']}") if store else None
            try:
                ref, current = sources.resolve_ref(full, s.get("branch"))
                entry.update(ref=ref, current=current[:10], indexed=(indexed or "")[:10] or None,
                             behind=sources.behind(full, indexed, current))
            except Fail as e:
                entry["error"] = str(e)
        if s["type"] == "docs":
            entry["refresh"] = _refresh_state(ws, s, lib)
        if store:
            entry["files"] = store.db.execute("SELECT count(*) FROM files WHERE source=?", (s["name"],)).fetchone()[0]
        res["sources"].append(entry)
    log = os.path.join(sdir, "index-log.jsonl")
    if os.path.exists(log):
        with open(log, encoding="utf-8") as f:
            lines = [ln for ln in f.read().splitlines() if ln.strip()]
        res["last_run"] = json.loads(lines[-1]) if lines else None
    out(res)


# index ----------------------------------------------------------------------------------------------

def cmd_index(a):
    t0 = time.time()
    ws, lib = sources.load_settings(a.workspace, a.user_file)
    lib["_as_of"] = a.as_of
    srcs = _configured(lib)
    if a.source:
        unknown = [n for n in a.source if n not in {s["name"] for s in srcs}]
        if unknown:
            raise Fail(f"unknown source {unknown}; configured: {[s['name'] for s in srcs]}")
    sdir = _store_dir(ws, lib)
    summary = {"ok": True, "dry_run": a.dry_run, "sources": [], "warnings": []}
    import extract_code
    import vectors
    parsers = extract_code.parsers_available()
    embedder = vectors.Embedder()
    missing = [f"grammar {k}" for k, v in parsers.items() if not v] + ([] if embedder.ok else ["chromadb"])
    if missing and not a.partial:
        raise Fail(f"missing {', '.join(missing)}: run index through the uv command in the skill's Before you start, "
                   "or pass --partial to build without them")
    if missing:
        summary["warnings"].append(f"built without {', '.join(missing)} (--partial): code files of those languages "
                                   "get only a file part, and search uses keywords and names only")
    if not a.dry_run:
        try:
            os.makedirs(sdir, exist_ok=True)
            probe = os.path.join(sdir, ".write-test")
            with open(probe, "w") as f:
                f.write("ok")
            os.remove(probe)
        except OSError as e:
            raise Fail(f"the store folder {sdir} is not writable: {e}")
    store = None
    live = os.path.join(sdir, "library.db")
    a.peek = Store(live) if a.dry_run and os.path.exists(live) else None  # dry run compares with the live store
    if not a.dry_run:
        store = Store.open_work_copy(sdir, fresh=a.full)
    known = store or a.peek
    current = known.get("extractor_version") if known else None
    a.reextract = bool(known) and current != EXTRACTOR_VERSION and known.counts()["files"] > 0
    if a.reextract:
        summary["warnings"].append(f"extractors changed (version {current or 1} to {EXTRACTOR_VERSION}): every file "
                                   "is extracted again; unchanged meaning vectors are reused")
        if store:
            store.clear_extracted()
    try:
        # A docs folder inside an indexed repository is read from git with that repository.
        repo_paths = [os.path.normcase(sources.ws_path(ws, s["path"])) + os.sep for s in srcs if s["type"] == "repo"]
        for s in srcs:
            if a.source and s["name"] not in a.source:
                continue
            full = sources.ws_path(ws, s["path"])
            entry = {"name": s["name"], "type": s["type"]}
            summary["sources"].append(entry)
            if not os.path.exists(full):
                entry["skipped"] = "folder missing"
                summary["warnings"].append(f"{s['name']}: {s['path']} is missing; its old entries are kept")
                continue
            if s["type"] == "docs" and not sources.doc_files(full):
                # an empty folder is a failed or interrupted refresh, not every page deleted
                entry["skipped"] = "folder empty"
                summary["warnings"].append(f"{s['name']}: {s['path']} has no .md files; its old entries are kept")
                continue
            if s["type"] == "docs" and any(os.path.normcase(full + os.sep).startswith(rp) for rp in repo_paths):
                entry["skipped"] = "inside an indexed repository; read from git with it"
                continue
            if s["type"] == "repo":
                _index_repo(s, full, lib, store, entry, a)
            else:
                _index_docs(ws, s, full, lib, store, entry, a)
        for s in summary["sources"]:
            if str(s.get("fetch", "")).startswith("failed"):
                summary["warnings"].append(f"{s['name']}: git fetch {s['fetch']}; indexed origin/ as last fetched")
        if store:
            import summarize
            summary["links"] = store.resolve()
            summary["summaries"] = summarize.attach(store, summarize.folder(ws, lib))
            summary["summaries"]["concepts"] = summarize.attach_concepts(store, summarize.folder(ws, lib))
            summary["vectors"] = vectors.update(store, embedder)
            if summary["vectors"].get("error"):
                summary["warnings"].append("meaning vectors skipped: " + summary["vectors"]["error"])
            store.put("indexed_at", now_iso())
            store.put("extractor_version", EXTRACTOR_VERSION)
            summary["counts"] = store.counts()
            store.commit_swap()
            store = None
    except BaseException:
        if store:
            store.abandon()
        raise
    summary["seconds"] = round(time.time() - t0, 1)
    if not a.dry_run:
        _log(sdir, summary)
    out(summary)


def _diff(old, new_shas, full):
    changed = [p for p, sha in new_shas.items() if full or old.get(p) != sha]
    removed = [p for p in old if p not in new_shas]
    return changed, removed


def _index_repo(s, full, lib, store, entry, a):
    name = s["name"]
    if lib.get("fetch", True) and not a.no_fetch and not a.dry_run:
        ok, err = sources.fetch(full)
        entry["fetch"] = "ok" if ok else f"failed: {err}"
    ref, commit = sources.resolve_ref(full, s.get("branch"))
    entry.update(ref=ref, commit=commit[:10])
    tree = sources.tree_files(full, commit)
    wanted, skipped = {}, {}
    for path, (sha, size) in tree.items():
        kind, why = sources.kind_of(path, size, lib)
        if kind:
            wanted[path] = (sha, kind)
        elif why != "type":
            skipped[why] = skipped.get(why, 0) + 1
    entry["files"] = len(wanted)
    entry["skipped"] = skipped
    old = (store or a.peek).file_shas(name) if (store or a.peek) else {}
    changed, removed = _diff(old, {p: v[0] for p, v in wanted.items()}, a.full or a.reextract)
    if getattr(a, "redo_kind", None):  # extract these kinds again, as after a change to their extractor
        changed = sorted(set(changed) | {p for p, v in wanted.items() if v[1] in a.redo_kind})
    entry.update(changed=len(changed), removed=len(removed))
    if a.dry_run:
        return
    files = set(tree)
    reader = sources.BlobReader(full)
    stats = {"parts": 0, "redacted": 0, "warnings": 0}
    warn_list = []
    try:
        for p in removed:
            store.drop_file(name, p)
        for p in changed:
            sha, kind = wanted[p]
            store.drop_file(name, p)
            data = reader.read(sha)
            if data is None:
                warn_list.append(f"{p}: blob missing")
                continue
            text = data.decode("utf-8", "replace").lstrip("﻿")
            try:
                res = sources.extract(kind, name, p, text, files)
            except Exception as e:  # noqa: BLE001 - one bad file is a warning, not a failed run
                res = None
                warn_list.append(f"{p}: {type(e).__name__}: {str(e)[:100]}")
            res = res or Result()
            stats["parts"] += store.add_file(name, p, sha, kind, res)
            stats["redacted"] += res.redacted
            for w in res.warnings:
                warn_list.append(f"{p}: {w}")
    finally:
        reader.close()
    store.put(f"commit:{name}", commit)
    store.put(f"date:{name}", sources.git(full, "log", "-1", "--format=%cs", commit, check=False))
    store.put(f"ref:{name}", ref)
    stats["warnings"] = len(warn_list)
    entry.update(stats)
    if warn_list:
        entry["warning_samples"] = warn_list[:15]


def _index_docs(ws, s, full, lib, store, entry, a):
    name = s["name"]
    found = sources.doc_files(full)
    shas = {}
    texts = {}
    for rel, fpath in found.items():
        if glob_match(rel, lib.get("exclude") or []):
            continue
        with open(fpath, "rb") as f:
            data = f.read()
        shas[rel] = sha1(data)
        texts[rel] = data
    entry["files"] = len(shas)
    entry["refresh"] = _refresh_state(ws, s, lib)
    old = (store or a.peek).file_shas(name) if (store or a.peek) else {}
    changed, removed = _diff(old, shas, a.full or a.reextract)
    entry.update(changed=len(changed), removed=len(removed))
    if a.dry_run:
        return
    stats = {"parts": 0, "redacted": 0}
    for p in removed:
        store.drop_file(name, p)
    files = set(shas)
    for p in changed:
        store.drop_file(name, p)
        text = texts[p].decode("utf-8", "replace").lstrip("﻿")
        res = sources.extract("markdown", name, p, text, files) or Result()
        stats["parts"] += store.add_file(name, p, shas[p], "markdown", res)
        stats["redacted"] += res.redacted
    store.put(f"commit:{name}", now_iso())
    entry.update(stats)


def _log(sdir, summary):
    os.makedirs(sdir, exist_ok=True)
    path = os.path.join(sdir, "index-log.jsonl")
    line = {"at": now_iso(), "ok": summary.get("ok"), "seconds": summary.get("seconds"),
            "sources": {s["name"]: {k: s.get(k) for k in ("commit", "changed", "removed", "parts", "warnings")
                                    if s.get(k) is not None} for s in summary["sources"]},
            "counts": summary.get("counts"), "warnings": len(summary.get("warnings") or [])}
    lines = []
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            lines = [ln for ln in f.read().splitlines() if ln.strip()]
    lines = (lines + [json.dumps(line, ensure_ascii=False)])[-LOG_KEEP:]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


# search, resolve, show ---------------------------------------------------------------------------

def _open_live(ws, lib):
    live = os.path.join(_store_dir(ws, lib), "library.db")
    if not os.path.exists(live):
        raise Fail("no index yet: run `index` first")
    return Store(live)


def _freshness(ws, lib, store):
    stale = []
    for s in lib.get("repos") or []:
        full = sources.ws_path(ws, s["path"])
        indexed = store.get(f"commit:{s['name']}")
        try:
            _, current = sources.resolve_ref(full, s.get("branch"))
        except Fail:
            continue
        n = sources.behind(full, indexed, current)
        if n:
            stale.append({"source": s["name"], "behind_commits": n})
    return {"indexed_at": store.get("indexed_at"), "behind": stale}


def _kinds_arg(value):
    import search
    if not value:
        return None
    out_kinds = set()
    known = search.DOC_KINDS | search.CODE_KINDS | {"concept"}
    for k in value.split(","):
        k = k.strip()
        if k == "doc":
            out_kinds |= search.DOC_KINDS
        elif k == "code":
            out_kinds |= search.CODE_KINDS
        elif k in known:
            out_kinds.add(k)
        elif k:
            raise Fail(f"unknown kind {k!r} in --kinds; use doc, code, or one of {sorted(known)}")
    return out_kinds


def _ctx(ws, lib, store):
    """Per source: the path prefix, indexed commit, and commit date that citations name."""
    import search
    search.DOC_SOURCES = {d["name"] for d in lib.get("docs") or []}
    search.REPO_LAYERS = {r["name"]: r["layer"] for r in lib.get("repos") or [] if r.get("name") and r.get("layer")}
    ctx = {}
    for r in lib.get("repos") or []:
        ctx[r["name"]] = {"prefix": r["path"], "commit": store.get(f"commit:{r['name']}") or "",
                          "date": store.get(f"date:{r['name']}") or ""}
    for d in lib.get("docs") or []:
        ctx[d["name"]] = {"prefix": d["path"]}
    return ctx


def _snippet(ws, lib, store, hit, context, max_lines=25):
    """The part's first lines at the indexed commit, read from git and redacted; `shown` names the range."""
    if hit.get("kind") in ("doc", "doc-page") or not hit.get("lines") or not hit.get("source"):
        return
    repo = next((r for r in lib.get("repos") or [] if r.get("name") == hit["source"]), None)
    row = store.db.execute("SELECT file_sha FROM parts WHERE id=?", (hit["id"],)).fetchone()
    if not repo or not row or not row[0]:
        return
    reader = sources.BlobReader(sources.ws_path(ws, repo["path"]))
    try:
        data = reader.read(row[0])
    finally:
        reader.close()
    if data is None:
        return
    lines = data.decode("utf-8", "replace").splitlines()
    s, e = hit["lines"]
    e = e or s
    s, e = max(1, s - context), min(len(lines), min(e, s + max_lines - 1) + context)
    from reader import mask
    text = mask("\n".join(lines[s - 1:e]))
    hit["code"] = text
    hit["shown"] = f"{s}-{e}"


def cmd_search(a):
    import search
    import vectors
    ws, lib = sources.load_settings(a.workspace, a.user_file)
    store = _open_live(ws, lib)
    ctx = _ctx(ws, lib, store)
    emb = vectors.Embedder()
    res = search.search(store, a.queries, top=a.top, hops=a.hops, kinds=_kinds_arg(a.kinds), embedder=emb, ctx=ctx)
    shown = 0
    for h in res["hits"]:
        if h.get("kind") not in search.DOC_KINDS and h.get("lines") and shown < a.snippets:
            _snippet(ws, lib, store, h, a.context)
            shown += 1 if "code" in h else 0
    res.update(ok=True, freshness=_freshness(ws, lib, store))
    if not res["vectors"]:
        res["note"] = "keyword and name search only: " + (emb.error or "no vectors in the index")
    if a.format == "json":
        out(res)
    # Compact: every hit on one line first, so a cut-off output still shows the whole ranking.
    head = [f"{len(res['hits'])} hits for {len(a.queries)} wordings; layers without hits: "
            f"{', '.join(res['layers_without_hits']) or 'none'}"]
    if res["freshness"].get("behind"):
        head.append("index behind: " + ", ".join(f"{b['source']} {b['behind_commits']} commits"
                                                  for b in res["freshness"]["behind"]))
    if res.get("note"):
        head.append(res["note"])
    body = search.compact(res["hits"], res["linked"])
    snips = []
    for h in res["hits"]:
        if "code" in h:
            code = h["code"].splitlines()[:12]
            snips.append(f"--- {h['name']} {h['cite']} (lines {h['shown']})")
            snips += code
    print("\n".join(head + body + (["code of the first hits:"] + snips if snips else [])))
    sys.exit(0)


def cmd_resolve(a):
    import search
    import vectors
    from common import split_words
    ws, lib = sources.load_settings(a.workspace, a.user_file)
    store = _open_live(ws, lib)
    ctx = _ctx(ws, lib, store)
    touched, members, unknown = [], [], []
    repos = {r["name"]: sources.ws_path(ws, r["path"]) for r in lib.get("repos") or []}
    for p in a.paths:
        full = os.path.abspath(sources.ws_path(ws, p))
        hit = None
        for name, rp in repos.items():
            if os.path.normcase(full).startswith(os.path.normcase(rp) + os.sep):
                hit = (name, os.path.relpath(full, rp).replace(os.sep, "/"))
        if not hit:
            unknown.append(p)
            continue
        rows = store.db.execute("SELECT id, kind FROM parts WHERE source=? AND (path=? COLLATE NOCASE OR path LIKE ?)",
                                (hit[0], hit[1], hit[1].rstrip("/") + "/%")).fetchall()
        if not rows:
            unknown.append(p)
        touched.extend(r[0] for r in rows if r[1] not in search.MEMBER_KINDS)
        members.extend(r[0] for r in rows if r[1] in search.MEMBER_KINDS)
    touched, members = touched[:200], members[:400]
    every = touched + members
    parts = [search.describe(store, pid, ctx) for pid in touched[:60]]
    view = search.resolve_view(store, every, ctx) if every else {"who_uses": [], "who_uses_counts": {},
                                                                  "siblings": [], "data": []}
    linked = search.walk(store, touched, hops=a.hops, per_part=12, max_total=300, ctx=ctx) if touched else []
    tset, cache = set(every), {}
    for e in linked:
        e["role"], e["_rank"] = search.link_role(store, e, tset, cache)
    linked.sort(key=lambda e: e.pop("_rank"))
    doc_ids = {e["from"] for e in linked if e["type"] == "describes"}
    if a.query:
        emb = vectors.Embedder()
        found = search.search(store, [a.query] + [p.get("name", "") for p in parts[:5]], top=a.top, hops=0,
                              kinds=search.DOC_KINDS, embedder=emb, ctx=ctx)
        doc_ids |= {h["id"] for h in found["hits"]}
    input_names = {p.get("name", "") for p in parts if p.get("kind") not in ("file", "module")}
    terms = {w for w in split_words(a.query or "") if len(w) > 3}
    docs = [search.describe(store, d, ctx) for d in sorted(doc_ids)]
    for d in docs:
        d["match"] = search.doc_match(d.get("text", "") + " " + d.get("name", ""), input_names, terms)
    docs.sort(key=lambda d: d["match"] != "strong")
    receipt = {"generated": now_iso(), "paths": a.paths, "query": a.query, "unknown_paths": unknown,
               "commits": {r["name"]: (store.get(f"commit:{r['name']}") or "")[:10] for r in lib.get("repos") or []},
               "freshness": _freshness(ws, lib, store),
               "counts": {"parts": len(parts), "members": len(members), "who_uses": len(view["who_uses"]),
                          "siblings": len(view["siblings"]), "tables": len(view["data"]), "links": len(linked),
                          "docs": len(docs), "docs_strong": sum(d["match"] == "strong" for d in docs)}}
    res = {"ok": True, "receipt": receipt, "who_uses": view["who_uses"], "who_uses_counts": view["who_uses_counts"],
           "siblings": view["siblings"], "data": view["data"], "parts": parts, "linked": linked, "docs": docs}
    if a.out:
        os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=1)
        res = {"ok": True, "out": a.out, "receipt": receipt, "summary": _resolve_lines(view, docs)}
    out(res)


def _resolve_lines(view, docs, max_who=40):
    """The short block printed in chat with --out: who uses this, siblings, tables, strong docs."""
    lines = [f"who uses this ({sum(view['who_uses_counts'].values())}; by role: "
             + ", ".join(f"{k} {v}" for k, v in view["who_uses_counts"].items()) + "):"]
    for w in view["who_uses"][:max_who]:
        lines.append(f"  {w['role']}: {w['kind']} {w['name']} -> {w['of']} | {w['cite']}")
    if view["siblings"]:
        lines.append("called next to the touched methods elsewhere (siblings):")
        for s in view["siblings"][:10]:
            lines.append(f"  {s['kind']} {s['name']} x{s['times']} next to {s['next_to']} in {s['in_caller']} | "
                         f"{s['cite']}" + (f" (common: {s['common']})" if s.get("common") else ""))
    for t in view["data"][:8]:
        lines.append(f"table {t['table']} ({t['count']} users):")
        for u in t["users"][:8]:
            lines.append(f"  {u['use']}: {u['kind']} {u['name']} | {u['cite']}" + (" (touched)" if u["touched"] else ""))
    strong = [d for d in docs if d.get("match") == "strong"][:6]
    if strong:
        lines.append("docs that name the touched code or the request:")
        lines += [f"  {d.get('name', '')} | {d.get('cite', '')}" for d in strong]
    return lines


def cmd_show(a):
    import search
    ws, lib = sources.load_settings(a.workspace, a.user_file)
    store = _open_live(ws, lib)
    ctx = _ctx(ws, lib, store)
    hit = search.describe(store, a.id, ctx)
    if "kind" not in hit:
        raise Fail(f"no part {a.id}")
    if hit["kind"] in search.DOC_KINDS or hit["kind"] == "concept":
        row = store.db.execute("SELECT text FROM parts WHERE id=?", (a.id,)).fetchone()
        hit["text"] = row[0] if row else hit.get("text")
    _snippet(ws, lib, store, hit, a.context, max_lines=a.lines)
    hit["links"] = search.grouped(store, a.id, ctx=ctx)
    out(dict(ok=True, **hit))


def cmd_related(a):
    import search
    ws, lib = sources.load_settings(a.workspace, a.user_file)
    store = _open_live(ws, lib)
    res = search.related(store, a.start, ctx=_ctx(ws, lib, store), cap=a.cap)
    res["format"] = "kind name | cite | route (link, similar, similar+link) | id | first words"
    out(dict(ok=True, **res))


def cmd_usages(a):
    """Every file that names one of the identifiers, read with git grep at each repository's indexed commit and
    from the doc folders, grouped by layer; secret files on the exclude list are skipped and lines are redacted."""
    import re as _re
    import search
    from reader import mask
    ws, lib = sources.load_settings(a.workspace, a.user_file)
    store = _open_live(ws, lib)
    _ctx(ws, lib, store)  # sets the docs folders the layers use
    exclude = lib.get("exclude") or []
    found = {}
    for r in lib.get("repos") or []:
        commit = store.get(f"commit:{r['name']}")
        if not commit:
            continue
        cmd = ["grep", "-n", "-I", "-F", "-w"] + (["-i"] if a.ignore_case else [])
        for nm in a.names:
            cmd += ["-e", nm]
        txt = sources.git(sources.ws_path(ws, r["path"]), *cmd, commit, "--", ".", check=False, timeout=300)
        for line in txt.splitlines():
            parts = line.split(":", 3)
            if len(parts) < 4:
                continue
            _, path, ln, body = parts
            if glob_match(path, exclude):
                continue
            key = (r["name"], path)
            entry = found.setdefault(key, {"cite": f"{r['path']}/{path} @ {commit[:10]}", "lines": []})
            if len(entry["lines"]) < 2:
                entry["lines"].append(f"{ln}: {mask(body.strip())[:160]}")
    flags = _re.I if a.ignore_case else 0
    rx = _re.compile(r"\b(" + "|".join(_re.escape(n) for n in a.names) + r")\b", flags)
    for d in lib.get("docs") or []:
        folder = sources.ws_path(ws, d["path"])
        for rel, full in sources.doc_files(folder).items():
            with open(full, encoding="utf-8", errors="replace") as f:
                for i, ln in enumerate(f, 1):
                    if rx.search(ln):
                        entry = found.setdefault((d["name"], rel), {"cite": f"{d['path']}/{rel}", "lines": []})
                        if len(entry["lines"]) < 2:
                            entry["lines"].append(f"{i}: {mask(ln.strip())[:160]}")
                        else:
                            break
    by_layer = {}
    for (src, path), entry in sorted(found.items()):
        by_layer.setdefault(search.layer_of(src, path), []).append(entry)
    total = len(found)
    shown, capped = 0, {}
    for layer, items in by_layer.items():
        room = max(5, a.max_files * len(items) // max(total, 1))
        capped[layer] = items[:room]
        shown += len(capped[layer])
    res = {"ok": True, "names": a.names, "files": total, "shown": shown,
           "counts": {k: len(v) for k, v in by_layer.items()}, "by_layer": capped}
    if not total:
        res["near_names"] = _near_names(store, a.names)
        res["hint"] = ("usages matches whole names only; " + ("try the near names listed" if res["near_names"]
                                                               else "try a shorter or other spelling, or search"))
    out(res)


def _near_names(store, names, limit=15):
    """Part and hub names that contain, or start with, one of the names: TravelRefundRejected leads to
    TravelRefundRejectedFinal."""
    found = []
    for nm in names:
        low = nm.lower()
        if len(low) < 4:
            continue
        for (name,) in store.db.execute(
                "SELECT DISTINCT name FROM parts WHERE lower(name) LIKE ? ORDER BY length(name) LIMIT ?",
                (f"%{low}%", limit)):
            if name.strip() not in found:
                found.append(name.strip())
    return found[:limit]


def _repos(a):
    import reader
    ws, lib = sources.load_settings(a.workspace, a.user_file)
    store = _open_live(ws, lib)
    _ctx(ws, lib, store)
    return reader, reader.Repos(ws, lib, store)


def _emit(text, save, title):
    """Print the text; with --save, also append it to an evidence file the review passes read first."""
    print(text)
    if save:
        os.makedirs(os.path.dirname(os.path.abspath(save)) or ".", exist_ok=True)
        with open(save, "a", encoding="utf-8") as f:
            f.write(f"\n### {title} ({now_iso()})\n\n{text}\n")


def cmd_read(a):
    """Many places' lines in one call, at the indexed commits; plain text, redacted, one cite per block."""
    reader, repos = _repos(a)
    _emit(reader.read(repos, a.targets, per=a.lines, total=a.max_lines, context=a.context), a.save,
          "read " + " ".join(a.targets)[:200])


def cmd_check(a):
    """The routine checks as one call: a route's actions, permissions, callers and gateway rules; a setting's
    files, readers and deploy sources; the parts linked to a job, table, topic, process, or screen."""
    reader, repos = _repos(a)
    name = " ".join(a.name)
    _emit(reader.check(repos, a.what, name, a.method), a.save, f"check {a.what} {name}")



BRIEF_HUBS = ("route", "setting", "job", "table", "topic", "process", "screen", "template", "event", "field", "option",
              "variable")
BRIEF_NAME_KINDS = {"class", "interface", "record", "enum", "method", "function", "component", "table", "procedure",
                    "slice", "dbset", "gateway", "process", "task"}


def cmd_brief(a):
    """The whole Ask route in one call, so an agent that would run one search gets the evidence of a full Ask:
    every wording at once, the code of the first hits, the usages of their names, a check of each hub they link
    to, a resolve of their files, and the workbook pitfalls for those files. Writes a Markdown evidence file that
    ends with the Commands list, and prints it."""
    import re as _re
    import shlex
    import subprocess
    import search
    me = [sys.executable, "-I", "-B", os.path.abspath(__file__)]
    wsarg = ["--workspace", a.workspace] if a.workspace else []
    cmds, sections = [], []

    def run(args, cap=160):
        cmds.append("library.py " + " ".join(shlex.quote(x) for x in args))
        p = subprocess.run(me + args + wsarg, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=900)
        text = (p.stdout or "").strip() or (p.stderr or "").strip()[-600:]
        lines = text.splitlines()
        return "\n".join(lines[:cap] + ([f"... {len(lines) - cap} more lines: run the command above"]
                                        if len(lines) > cap else []))

    # 1. Search, every wording in one call.
    args = ["search", *a.wordings, "--top", str(a.top), "--format", "json"]
    cmds.append("library.py " + " ".join(shlex.quote(x) for x in args[:-2]))
    p = subprocess.run(me + args + wsarg, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=900)
    try:
        res = json.loads(p.stdout)
    except ValueError:
        raise Fail("search failed: " + ((p.stdout or "") + (p.stderr or "")).strip()[-600:])
    if not res.get("ok"):
        raise Fail("search failed: " + str(res.get("error")))
    hits, linked = res.get("hits") or [], res.get("linked") or []
    body = search.compact(hits, linked)
    for h in hits:
        if "code" in h:
            body.append(f"--- {h['name']} {h['cite']} (lines {h.get('shown')})")
            body += h["code"].splitlines()[:14]
    sections.append(("Search", "\n".join(body)))
    code_hits = [h for h in hits if h.get("kind") not in search.DOC_KINDS and h.get("kind") != "concept"]

    # 2. Usages of the names the request and the first code hits give.
    names = list(a.names or [])
    for h in code_hits:
        if h.get("kind") not in BRIEF_NAME_KINDS:
            continue
        # A specific name only: camelCase, PascalCase with two words, or with _ or -; else the id's last segment.
        for n in ((h.get("name") or "").strip(), (h.get("id") or "").split("#")[-1].split(".")[-1]):
            if _re.fullmatch(r"[A-Za-z_][\w-]{5,}", n) and _re.search(r"[a-z][A-Z]|[_-]\w", n):
                if n not in names:
                    names.append(n)
                break
    names = names[:a.max_names]
    if names:
        sections.append(("Usages of " + ", ".join(names), run(["usages", *names, "--max-files", "60"])))

    # 3. A check of every hub the hits link to (job, table, setting, route, process, variable, ...).
    hubs = []
    for e in linked:
        for end in (e.get("to") or "", e.get("from") or ""):
            m = _re.match(r"hub:(\w+):(.+)$", end)
            if m and m.group(1) in BRIEF_HUBS and (m.group(1), m.group(2)) not in hubs:
                hubs.append((m.group(1), m.group(2)))
    for kind, key in a.check or []:
        if (kind, key) not in hubs:
            hubs.insert(0, (kind, key))
    for kind, key in hubs[:a.max_checks]:
        sections.append((f"check {kind} {key}", run(["check", kind, key], cap=60)))

    # 4. Resolve the files of the first code hits, with the request as the query.
    files = list(a.paths or [])
    for h in code_hits:
        f = _re.split(r":\d|\s@\s", h.get("cite") or "")[0].strip()
        if f and not f.startswith(("C:", "/")) and f not in files:
            files.append(f)
    files = files[:a.max_files]
    if files:
        rout = a.resolve_out or os.path.join(os.path.dirname(os.path.abspath(a.out)) if a.out else ".",
                                             "library-resolve.json")
        text = run(["resolve", "--paths", *files, "--query", a.wordings[0], "--out", rout], cap=400)
        try:
            summary = "\n".join(json.loads(text).get("summary") or [])
        except ValueError:
            summary = text
        sections.append((f"Resolve (full result in {rout})", summary))

    # 5. Workbook pitfalls for the same files.
    wb = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "dev-workbook", "scripts", "workbook.py")
    if files and os.path.exists(wb):
        wargs = ["resolve", "--workspace", a.workspace or os.getcwd(), "--stage", "plan", "--paths", *files,
                 "--tags", "pitfalls", "--markdown"]
        cmds.append("workbook.py " + " ".join(shlex.quote(x) for x in wargs))
        p = subprocess.run([sys.executable, "-I", "-B", wb, *wargs], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=300)
        sections.append(("Workbook pitfalls", ((p.stdout or "").strip() or (p.stderr or "").strip()[-400:])
                         [:6000] or "none"))

    doc = [f"# Library brief ({now_iso()})", "",
           "Wordings: " + " | ".join(a.wordings), "",
           "Evidence, not an answer: read the cited lines before relying on a hit. Follow up with `show`, `read`, "
           "`related`, or a `check` the brief did not run.", ""]
    for title, text in sections:
        doc += [f"## {title}", "", "```", text.replace("```", "'''"), "```", ""]
    doc += ["## Commands", ""] + [f"- `{c}`" for c in cmds]
    text = redact("\n".join(doc))[0]
    if a.out:
        os.makedirs(os.path.dirname(os.path.abspath(a.out)) or ".", exist_ok=True)
        with open(a.out, "w", encoding="utf-8", newline="\n") as f:
            f.write(text + "\n")
    print(text)
    sys.exit(0)


DEFAULT_WORK = "AGENTS/state/dev-library/summarize"


def cmd_summarize(a):
    """Layer 4 card summaries: export batches, import the model's results, or show progress."""
    import summarize
    ws, lib = sources.load_settings(a.workspace, a.user_file)
    live = os.path.join(_store_dir(ws, lib), "library.db")
    if not os.path.exists(live):
        raise Fail("no index yet: run index first")
    work = os.path.abspath(a.work) if a.work else sources.ws_path(ws, lib.get("summary_work") or DEFAULT_WORK)
    if a.action in ("concept-seed", "concept-packs"):
        store = Store(live)
        try:
            summarize.ensure(store)
            if a.action == "concept-seed":
                res = summarize.concept_seed(store, work)
            else:
                import vectors
                res = summarize.concept_packs(store, work, vectors.Embedder(), _ctx(ws, lib, store))
        finally:
            store.db.close()
        out(dict({"ok": True, "action": a.action}, **res))
        return
    if a.action in ("export", "status"):
        store = Store(live)
        try:
            if a.action == "export":
                kinds = tuple(k.strip() for k in a.kinds.split(",")) if a.kinds else None
                res = summarize.export(ws, lib, store, work, kinds=kinds, limit=a.limit, batch_kb=a.batch_kb,
                                       sample=a.sample)
            else:
                res = summarize.status(ws, lib, store, work)
            store.db.commit()
        finally:
            store.db.close()
        out(dict({"ok": True, "action": a.action}, **res))
        return
    import vectors
    store = Store.open_work_copy(_store_dir(ws, lib))
    try:
        if a.action == "concept-import":
            res = summarize.concept_import(store, ws, lib, work)
        else:
            res = summarize.import_results(ws, lib, store, work, a.model)
        res["concepts_attached"] = summarize.attach_concepts(store, summarize.folder(ws, lib))
        res["vectors"] = vectors.update(store, vectors.Embedder())
        store.commit_swap()
    except BaseException:
        store.abandon()
        raise
    out(dict({"ok": True, "action": "import"}, **res))


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(prog="library.py")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("--workspace")
        p.add_argument("--user-file", help="dev settings user file (tests point it at a temporary file)")
        return p

    p = common(sub.add_parser("status"))
    p.add_argument("--as-of", help="YYYY-MM-DD to compute ages from, for tests")
    p = common(sub.add_parser("index"))
    p.add_argument("--source", nargs="*")
    p.add_argument("--no-fetch", action="store_true")
    p.add_argument("--full", action="store_true")
    p.add_argument("--redo-kind", action="append", default=[],
                   help="extract the files of this extractor kind again (bpmn, sql, ...), after a change to that extractor")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--partial", action="store_true", help="build even when grammars or chromadb are missing")
    p.add_argument("--as-of", help="YYYY-MM-DD to compute ages from, for tests")
    p = common(sub.add_parser("search"))
    p.add_argument("queries", nargs="+")
    p.add_argument("--top", type=int, default=10)
    p.add_argument("--hops", type=int, default=1)
    p.add_argument("--kinds")
    p.add_argument("--snippets", type=int, default=5, help="how many code hits get their first lines")
    p.add_argument("--format", choices=["compact", "json"], default="compact",
                   help="compact: one line per hit and link, then the code of the first hits; json: everything")
    p.add_argument("--context", type=int, default=0)
    p = common(sub.add_parser("resolve"))
    p.add_argument("--paths", nargs="+", required=True)
    p.add_argument("--query")
    p.add_argument("--top", type=int, default=12)
    p.add_argument("--hops", type=int, default=2)
    p.add_argument("--out")
    p = common(sub.add_parser("show"))
    p.add_argument("id")
    p.add_argument("--context", type=int, default=0)
    p.add_argument("--lines", type=int, default=80, help="how many code lines to show")
    p = common(sub.add_parser("related"))
    p.add_argument("start", nargs="+", help="part ids or source:path of files already read")
    p.add_argument("--cap", type=int, default=150)
    p = common(sub.add_parser("usages"))
    p.add_argument("names", nargs="+", help="exact identifiers: a column, template code, setting, job, class")
    p.add_argument("--ignore-case", action="store_true")
    p.add_argument("--max-files", type=int, default=200)
    p = common(sub.add_parser("read"))
    p.add_argument("targets", nargs="+", help="part ids, cites, source:path[:a-b], paths, or exact part names")
    p.add_argument("--lines", type=int, default=60, help="lines per target; longer parts get an outline")
    p.add_argument("--max-lines", type=int, default=900, help="lines in all")
    p.add_argument("--context", type=int, default=0)
    p.add_argument("--save", help="also append the output to this evidence file")
    p = common(sub.add_parser("check"))
    p.add_argument("what", choices=["route", "setting", "job", "table", "topic", "process", "screen", "template",
                                    "event", "tfvar", "field", "option", "api", "variable"])
    p.add_argument("name", nargs="+", help="the URL, setting key, or name")
    p.add_argument("--method", help="for route: the HTTP method to check against the gateway rules")
    p.add_argument("--save", help="also append the output to this evidence file")
    p = common(sub.add_parser("brief", help="the whole Ask route in one call, written to an evidence file"))
    p.add_argument("wordings", nargs="+", help="4 to 6 wordings of the request: business words, code names, symptoms")
    p.add_argument("--names", nargs="*", help="exact identifiers to run usages on, besides the hits' names")
    p.add_argument("--check", nargs=2, action="append", metavar=("KIND", "NAME"),
                   help="a check to run besides the hubs the hits link to, for example --check job MyJob")
    p.add_argument("--paths", nargs="*", help="files to resolve besides the hits' files (entry points)")
    p.add_argument("--top", type=int, default=12)
    p.add_argument("--max-names", type=int, default=8)
    p.add_argument("--max-checks", type=int, default=6)
    p.add_argument("--max-files", type=int, default=8)
    p.add_argument("--out", help="the evidence file to write, for example <change folder>/library-ask.md")
    p.add_argument("--resolve-out", help="where resolve writes its JSON (default: library-resolve.json next to --out)")
    p = common(sub.add_parser("summarize"))
    p.add_argument("action", choices=["export", "import", "status", "concept-seed", "concept-packs", "concept-import"])
    p.add_argument("--work", help="the build's work folder (default AGENTS/state/dev-library/summarize)")
    p.add_argument("--kinds", help="comma-separated part kinds (default: every card kind)")
    p.add_argument("--limit", type=int)
    p.add_argument("--sample", action="store_true", help="with --limit: spread the parts over the whole index")
    p.add_argument("--batch-kb", type=int, default=110)
    p.add_argument("--model", default="haiku", help="the model that wrote the results, recorded per summary")
    a = ap.parse_args()
    try:
        {"status": cmd_status, "index": cmd_index, "search": cmd_search, "resolve": cmd_resolve,
         "show": cmd_show, "related": cmd_related, "usages": cmd_usages, "read": cmd_read, "check": cmd_check,
         "summarize": cmd_summarize, "brief": cmd_brief}[a.cmd](a)
    except Fail as e:
        out({"ok": False, "error": str(e)}, 2)
    except SystemExit:
        raise
    except Exception as e:  # noqa: BLE001 - always answer with JSON
        out({"ok": False, "error": f"{type(e).__name__}: {e}"}, 1)


if __name__ == "__main__":
    main()
