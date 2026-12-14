"""Layer 4: business-language summaries written by a model at index time, shared as files.

The script does the deterministic parts; a model (subagents started by the session that runs the build)
writes the text. Flow:

  export   choose the parts that need a summary (new, input changed, or card breaks the card rule), and
           write batch files of about --batch-kb each to <work>/in/, with the brief the model follows
  (model)  one subagent per batch reads in/batch-NNNN.md and writes out/batch-NNNN.jsonl
  import   check every result line (only ids from that batch, and the card rule: 2 or more sentences, 80 to 700
           characters, 5 to 12 terms), redact it, merge it into the shared summary files, remove the cards of
           parts that left the index (guarded), and attach the summaries to the store
  attach   run by every index: attach each shared summary to its part when the part's input hash still
           matches; the rest are kept but marked stale until the next build

Summary files live in <library_folder>/summaries/ (shared in Git): cards/<source>.jsonl, one JSON object per
line sorted by id, and manifest.json. A line with "locked": true was corrected by a person and is never
replaced by the model, and never removed. Export also picks every unlocked card that fails the card rule, so a
second export right after an import lists exactly the parts still to (re)do.
"""

import glob
import json
import os
import re

from common import Fail, now_iso, redact, sha1, words_text

CARD_KINDS = ("class", "component", "module", "table", "procedure", "pipeline", "resource", "process", "gateway",
              "file")
# Of the file parts only SQL scripts get a card: seed and post-deploy scripts hold behaviour no other part shows.
CARD_FILTER = "(kind <> 'file' OR lower(path) LIKE '%.sql')"
MIN_TEXT, MAX_TEXT, MAX_TERMS, MAX_TERM = 20, 700, 12, 48  # MIN_TEXT: a concept summary's minimum
# The card rule, stated the same way in the card brief: enough words for a business question to find the part.
MIN_CARD, MIN_SENTENCES, MIN_TERMS = 80, 2, 5
_SENTENCE_END = re.compile(r"[.!?](?=\s|$)")
# Orphaned cards are removed per source unless that would remove more than this share of its cards: a source that
# suddenly loses many parts is far more often a failed or partial index than deleted code.
PRUNE_MAX_SHARE = 0.2
HEAD_LINES, HEAD_CHARS = 40, 1800
LINK_NAMES = 14

SCHEMA = """
CREATE TABLE IF NOT EXISTS summaries(id TEXT, type TEXT, text TEXT, terms TEXT, in_hash TEXT, model TEXT,
  built TEXT, stale INTEGER DEFAULT 0, PRIMARY KEY(id, type));
"""


def ensure(store):
    store.db.executescript(SCHEMA)


def folder(ws, lib):
    import sources
    return os.path.join(sources.ws_path(ws, lib.get("library_folder") or "AGENTS/library"), "summaries")


def in_hash(kind, name, source, path, file_sha, card):
    """What a card summary depends on: the part's own file content and its code-built card."""
    return sha1("|".join(str(x or "") for x in (kind, name, source, path, file_sha, card)))[:16]


def clean_terms(terms):
    """The terms as they are stored: whitespace squeezed, cut to MAX_TERM, empty and repeated ones dropped."""
    out = []
    for t in terms or []:
        t = re.sub(r"\s+", " ", t).strip()[:MAX_TERM]
        if t and t.lower() not in {x.lower() for x in out}:
            out.append(t)
    return out


def card_problem(summary, terms):
    """Why a card falls short of the card rule, or None when it meets it."""
    if not isinstance(summary, str) or not summary.strip():
        return "summary missing"
    t = re.sub(r"\s+", " ", summary).strip()
    if len(t) < MIN_CARD:
        return f"summary under {MIN_CARD} characters"
    if len(t) > MAX_TEXT:
        return f"summary over {MAX_TEXT} characters"
    if len(_SENTENCE_END.findall(t)) < MIN_SENTENCES:
        return f"summary under {MIN_SENTENCES} sentences"
    if not isinstance(terms, list) or not all(isinstance(x, str) for x in terms):
        return "terms not a list of strings"
    n = len(clean_terms(terms))
    if not MIN_TERMS <= n <= MAX_TERMS:
        return f"{n} terms, not {MIN_TERMS} to {MAX_TERMS}"
    return None


# shared files ---------------------------------------------------------------------------------------------------

def load_cards(sdir):
    cards = {}
    for f in sorted(glob.glob(os.path.join(sdir, "cards", "*.jsonl"))):
        with open(f, encoding="utf-8") as fh:
            for n, line in enumerate(fh, 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    e = json.loads(line)
                except ValueError:
                    raise Fail(f"{f}:{n} is not valid JSON; fix or remove that line")
                if e.get("id"):
                    cards[e["id"]] = e
    return cards


def save_cards(sdir, cards):
    by_source = {}
    for e in cards.values():
        by_source.setdefault(e.get("source") or "other", []).append(e)
    os.makedirs(os.path.join(sdir, "cards"), exist_ok=True)
    for f in glob.glob(os.path.join(sdir, "cards", "*.jsonl")):
        if os.path.splitext(os.path.basename(f))[0] not in by_source:
            os.remove(f)
    for src, rows in by_source.items():
        tmp = os.path.join(sdir, "cards", f"{src}.jsonl.tmp")
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            for e in sorted(rows, key=lambda r: r["id"]):
                fh.write(json.dumps(e, ensure_ascii=False, sort_keys=True) + "\n")
        os.replace(tmp, os.path.join(sdir, "cards", f"{src}.jsonl"))


def write_manifest(sdir, store, cards, lib):
    m = {"built": now_iso(), "cards": len(cards),
         "models": sorted({e.get("model") or "" for e in cards.values()} - {""}),
         "commits": {r["name"]: (store.get(f"commit:{r['name']}") or "")[:10] for r in lib.get("repos") or []}}
    with open(os.path.join(sdir, "manifest.json"), "w", encoding="utf-8", newline="\n") as fh:
        json.dump(m, fh, indent=1, sort_keys=True)
        fh.write("\n")
    return m


# attach ---------------------------------------------------------------------------------------------------------

def attach(store, sdir):
    """Attach shared card summaries to the store; returns counts. Safe to run on every index."""
    ensure(store)
    db = store.db
    cards = load_cards(sdir) if os.path.isdir(sdir) else {}
    db.execute("DELETE FROM summaries WHERE type='card'")
    parts = {r[0]: r for r in db.execute(
        f"SELECT id, kind, name, source, path, file_sha, card, text, qual FROM parts WHERE kind IN "
        f"({','.join('?' * len(CARD_KINDS))}) AND {CARD_FILTER}", CARD_KINDS)}
    fresh = stale = orphan = 0
    # One pass over the keyword table for every card: its id column has no index, so a delete per card would scan
    # the whole table each time (most of an index run's time).
    db.execute("DROP TABLE IF EXISTS temp.attach_ids")
    db.execute("CREATE TEMP TABLE attach_ids(id TEXT PRIMARY KEY)")
    db.executemany("INSERT OR IGNORE INTO attach_ids(id) VALUES(?)", [(pid,) for pid in cards if pid in parts])
    db.execute("DELETE FROM fts WHERE id IN (SELECT id FROM attach_ids)")
    for pid, e in cards.items():
        p = parts.get(pid)
        if not p:
            orphan += 1
            continue
        ok = e.get("in_hash") == in_hash(p[1], p[2], p[3], p[4], p[5], p[6])
        fresh += ok
        stale += not ok
        db.execute("INSERT OR REPLACE INTO summaries(id, type, text, terms, in_hash, model, built, stale) "
                   "VALUES(?,?,?,?,?,?,?,?)", (pid, "card", e.get("summary") or "", " ; ".join(e.get("terms") or []),
                                                e.get("in_hash"), e.get("model"), e.get("built"), 0 if ok else 1))
        # The keyword row carries the business words too, so a question in business words finds the part.
        extra = (e.get("summary") or "") + "\n" + " ".join(e.get("terms") or [])
        db.execute("INSERT INTO fts(id, name, words, body) VALUES(?,?,?,?)",
                   (pid, p[2], words_text(p[2], p[8] or "", p[4]) + " " + " ".join(e.get("terms") or []),
                    (p[7] or "") + "\n" + extra))
    return {"cards": len(cards), "fresh": fresh, "stale": stale, "orphaned": orphan}


# export ---------------------------------------------------------------------------------------------------------

def _links(db, pid):
    out_l, in_l = {}, {}
    for typ, name in db.execute("SELECT l.type, p.name FROM links l JOIN parts p ON p.id = l.dst WHERE l.src=? "
                                "AND l.type NOT IN ('contains') LIMIT 60", (pid,)):
        out_l.setdefault(typ, []).append(name)
    for typ, name in db.execute("SELECT l.type, p.name FROM links l JOIN parts p ON p.id = l.src WHERE l.dst=? "
                                "AND l.type NOT IN ('contains') LIMIT 60", (pid,)):
        in_l.setdefault(typ, []).append(name)
    parts = []
    for label, d in (("uses", out_l), ("used by", in_l)):
        for typ, names in sorted(d.items()):
            names = sorted(set(n for n in names if n))[:LINK_NAMES]
            if names:
                parts.append(f"{label} ({typ}): {', '.join(names)}")
    return parts


def _head(reader, file_sha, start, end):
    if not reader or not file_sha:
        return ""
    data = reader.read(file_sha)
    if data is None:
        return ""
    lines = data.decode("utf-8", "replace").splitlines()
    s = max(1, start or 1)
    e = min(len(lines), (end or s + HEAD_LINES) , s + HEAD_LINES - 1)
    text = "\n".join(lines[s - 1:e])[:HEAD_CHARS]
    return redact(text)[0]


def export(ws, lib, store, work, kinds=None, limit=None, batch_kb=110, sample=False):
    """Write batch files for every part whose card is missing, stale, or fails the card rule; returns counts."""
    import sources
    ensure(store)
    db = store.db
    kinds = kinds or CARD_KINDS
    sdir = folder(ws, lib)
    have = load_cards(sdir) if os.path.isdir(sdir) else {}
    rows = db.execute(
        f"SELECT id, kind, name, source, path, file_sha, card, line_start, line_end FROM parts WHERE kind IN "
        f"({','.join('?' * len(kinds))}) AND source <> 'hub' AND {CARD_FILTER} ORDER BY source, path, line_start", kinds).fetchall()
    todo = []
    for r in rows:
        h = in_hash(r[1], r[2], r[3], r[4], r[5], r[6])
        e = have.get(r[0])
        if e and (e.get("locked") or (e.get("in_hash") == h and not card_problem(e.get("summary"), e.get("terms")))):
            continue
        todo.append((r, h))
    if sample and limit:  # a pilot: spread over kinds and folders instead of the first files
        step = max(1, len(todo) // limit)
        todo = todo[::step][:limit]
    elif limit:
        todo = todo[:limit]
    for sub in ("in", "out"):
        os.makedirs(os.path.join(work, sub), exist_ok=True)
    for f in glob.glob(os.path.join(work, "in", "batch-*.md")):
        os.remove(f)
    # Results of an earlier export would match the new batch numbers: keep them apart, never mix them in.
    old = glob.glob(os.path.join(work, "out", "batch-*.jsonl"))
    if old:
        arch = os.path.join(work, "out", "archive-" + now_iso().replace(":", "")[:15])
        os.makedirs(arch, exist_ok=True)
        for f in old:
            os.replace(f, os.path.join(arch, os.path.basename(f)))
    repos = {r["name"]: sources.ws_path(ws, r["path"]) for r in lib.get("repos") or []}
    readers = {}
    batches, cur, size, index = [], [], 0, {}
    try:
        for r, h in todo:
            pid, kind, name, source, path, file_sha, card, s, e = r
            if source in repos and source not in readers:
                readers[source] = sources.BlobReader(repos[source])
            rec = [f"## {pid}", f"kind: {kind} | name: {name} | file: {source}/{path}:{s or ''}-{e or ''}"]
            if card:
                rec.append("card: " + redact(card)[0].replace("\n", " ")[:900])
            rec += _links(db, pid)
            head = _head(readers.get(source), file_sha, s, e)
            if head:
                rec += ["```", head.replace("```", "'''"), "```"]
            text = "\n".join(rec) + "\n"
            if cur and size + len(text) > batch_kb * 1024:
                batches.append(cur)
                cur, size = [], 0
            cur.append((pid, h, kind, name, source, path, text))
            size += len(text)
        if cur:
            batches.append(cur)
    finally:
        for rd in readers.values():
            rd.close()
    for n, b in enumerate(batches, 1):
        name = f"batch-{n:04d}"
        with open(os.path.join(work, "in", name + ".md"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(f"# {name}: {len(b)} parts\n\n")
            fh.write("".join(x[6] for x in b))
        index[name] = [{"id": x[0], "in_hash": x[1], "kind": x[2], "name": x[3], "source": x[4], "path": x[5]}
                       for x in b]
    with open(os.path.join(work, "batches.json"), "w", encoding="utf-8") as fh:
        json.dump({"created": now_iso(), "batches": index}, fh)
    return {"parts_needing": len(todo), "batches": len(batches), "work": work,
            "bytes": sum(len(x[6]) for b in batches for x in b)}


# import ---------------------------------------------------------------------------------------------------------

def _check_line(e, allowed):
    if not isinstance(e, dict) or e.get("id") not in allowed:
        return "unknown id"
    return card_problem(e.get("summary"), e.get("terms") or [])


def prune(store, cards):
    """Remove, in place, the cards whose part is no longer in the index, per source, with a guard."""
    parts = {}
    for pid, src in store.db.execute(
            f"SELECT id, source FROM parts WHERE source <> 'hub' AND kind IN ({','.join('?' * len(CARD_KINDS))}) "
            f"AND {CARD_FILTER}", CARD_KINDS):
        parts.setdefault(src, set()).add(pid)
    by_source = {}
    for pid, e in cards.items():
        by_source.setdefault(e.get("source") or "other", []).append(pid)
    removed, locked, skipped = 0, [], {}
    for src, ids in sorted(by_source.items()):
        have = parts.get(src)
        gone = [pid for pid in ids if not have or pid not in have]
        if not gone:
            continue
        if not have:
            skipped[src] = f"{len(gone)} orphaned card(s) kept: the source has no parts in the index"
            continue
        if len(gone) > PRUNE_MAX_SHARE * len(ids):
            skipped[src] = (f"{len(gone)} of {len(ids)} cards orphaned, all kept: over {int(PRUNE_MAX_SHARE * 100)}% would go, "
                            "which looks like a failed or partial index")
            continue
        for pid in gone:
            if cards[pid].get("locked"):
                locked.append(pid)
            else:
                del cards[pid]
                removed += 1
    return {"removed": removed, "locked_kept": locked[:20], "locked_kept_count": len(locked), "skipped": skipped}


def import_results(ws, lib, store, work, model):
    """Check and merge every out/batch-*.jsonl into the shared files; returns counts and problems."""
    ensure(store)
    idx_file = os.path.join(work, "batches.json")
    if not os.path.exists(idx_file):
        raise Fail(f"no batches.json in {work}: run summarize export first")
    index = json.load(open(idx_file, encoding="utf-8"))["batches"]
    sdir = folder(ws, lib)
    cards = load_cards(sdir) if os.path.isdir(sdir) else {}
    done, problems, missing, redacted = 0, [], [], 0
    for name, members in sorted(index.items()):
        f = os.path.join(work, "out", name + ".jsonl")
        if not os.path.exists(f):
            missing.append(name)
            continue
        allowed = {m["id"]: m for m in members}
        seen = set()
        with open(f, encoding="utf-8") as fh:
            for n, line in enumerate(fh, 1):
                line = line.strip().strip(",")
                if not line or line in ("[", "]"):
                    continue
                try:
                    e = json.loads(line)
                except ValueError:
                    problems.append(f"{name}:{n} not JSON")
                    continue
                why = _check_line(e, allowed)
                if why:
                    problems.append(f"{name}:{n} {why}")
                    continue
                m = allowed[e["id"]]
                old = cards.get(m["id"])
                if old and old.get("locked"):
                    continue
                text, c1 = redact(re.sub(r"\s+", " ", e["summary"]).strip())
                terms = [redact(t)[0] for t in clean_terms(e.get("terms"))]
                redacted += c1
                cards[m["id"]] = {"id": m["id"], "kind": m["kind"], "name": m["name"], "source": m["source"],
                                  "path": m["path"], "in_hash": m["in_hash"], "summary": text, "terms": terms,
                                  "model": model, "built": now_iso()[:10]}
                seen.add(m["id"])
                done += 1
        lost = [m["id"] for m in members if m["id"] not in seen]
        if lost:
            problems.append(f"{name}: {len(lost)} of {len(members)} parts have no result")
    pruned = prune(store, cards)
    save_cards(sdir, cards)
    manifest = write_manifest(sdir, store, cards, lib)
    att = attach(store, sdir)
    return {"imported": done, "missing_batches": missing, "problems": problems[:50], "problem_count": len(problems),
            "redacted": redacted, "orphans": pruned, "attached": att, "manifest": manifest}


def status(ws, lib, store, work=None):
    ensure(store)
    sdir = folder(ws, lib)
    cards = load_cards(sdir) if os.path.isdir(sdir) else {}
    total = store.db.execute(f"SELECT count(*) FROM parts WHERE source <> 'hub' AND kind IN "
                             f"({','.join('?' * len(CARD_KINDS))}) AND {CARD_FILTER}", CARD_KINDS).fetchone()[0]
    att = dict(store.db.execute("SELECT stale, count(*) FROM summaries WHERE type='card' GROUP BY stale").fetchall())
    res = {"folder": sdir, "card_parts": total, "cards_shared": len(cards), "attached_fresh": att.get(0, 0),
           "attached_stale": att.get(1, 0)}
    if work and os.path.exists(os.path.join(work, "batches.json")):
        idx = json.load(open(os.path.join(work, "batches.json"), encoding="utf-8"))["batches"]
        res["batches"] = len(idx)
        res["batches_done"] = sum(os.path.exists(os.path.join(work, "out", n + ".jsonl")) for n in idx)
        res["batches_open"] = sorted(n for n in idx if not os.path.exists(os.path.join(work, "out", n + ".jsonl")))[:40]
    return res


# concept catalogue ----------------------------------------------------------------------------------------------
# Flow: concept-seed (names the model proposes concepts from) -> model writes <work>/concepts/list.json ->
# concept-packs (candidate parts per concept, from search) -> model writes <work>/concepts/out/<slug>.md ->
# concept-import (keeps only ids that exist; a locked file is never replaced) -> attach_concepts on every index.

CONCEPT_SOURCE = "library"
_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,60}$")
_ID_LINE = re.compile(r"^\s*-\s*`([^`]+)`\s*(?:[-:–—]\s*(.*))?$")


def concept_seed(store, work):
    """Write the names a model proposes business concepts from: wiki pages, tables, processes, jobs, screens."""
    db = store.db
    out_dir = os.path.join(work, "concepts")
    os.makedirs(out_dir, exist_ok=True)
    lines = ["# Concept seed", ""]

    def section(title, rows, cap=900):
        names = sorted({r for r in rows if r})[:cap]
        lines.extend([f"## {title} ({len(names)})", "", "; ".join(names), ""])

    section("Wiki and repo doc pages", [p for (p,) in db.execute("SELECT path FROM parts WHERE kind='doc-page'")])
    section("Tables", [n for (n,) in db.execute("SELECT DISTINCT name FROM parts WHERE kind='table' AND source<>'hub'")])
    section("Processes (BPMN)", [n for (n,) in db.execute("SELECT name FROM parts WHERE kind='process'")])
    section("Jobs, screens, events", [n for (n,) in db.execute(
        "SELECT name FROM parts WHERE kind IN ('job','screen','event')")])
    section("Pipelines", [n for (n,) in db.execute("SELECT name FROM parts WHERE kind='pipeline'")])
    folders = set()
    for s, p in db.execute("SELECT source, path FROM files WHERE source <> 'library'"):
        segs = p.split("/")[:-1]
        for depth in (2, 4, 6):
            if len(segs) >= depth:
                folders.add(f"{s}/" + "/".join(segs[:depth]))
    section("Folders", folders, cap=1500)
    f = os.path.join(out_dir, "seed.md")
    with open(f, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(redact("\n".join(lines))[0])
    return {"seed": f, "bytes": os.path.getsize(f)}


def concept_packs(store, work, embedder, ctx, per_pack=4, top=45):
    """For each concept in <work>/concepts/list.json, gather candidate parts and pages from the index."""
    import search
    cdir = os.path.join(work, "concepts")
    items = json.load(open(os.path.join(cdir, "list.json"), encoding="utf-8"))
    bad = [c for c in items if not _SLUG.match(str(c.get("slug", "")))]
    if bad:
        raise Fail(f"list.json: bad slugs {[c.get('slug') for c in bad][:5]}")
    pdir = os.path.join(cdir, "packs")
    os.makedirs(pdir, exist_ok=True)
    os.makedirs(os.path.join(cdir, "out"), exist_ok=True)
    for f in glob.glob(os.path.join(pdir, "pack-*.md")):
        os.remove(f)
    summ = dict(store.db.execute("SELECT id, text FROM summaries WHERE type='card'").fetchall())
    code_kinds = set(search.CODE_KINDS) | {"table", "procedure", "pipeline", "resource", "process", "module"}
    packs, cur = [], []
    for c in items:
        words = [c.get("title") or c["slug"]] + list(c.get("aliases") or []) + list(c.get("look_for") or [])
        res = {}
        for kinds, n in ((None, top), (code_kinds, top // 2), (set(search.DOC_KINDS), top // 3)):
            r = search.search(store, words[:10], top=n, hops=0, kinds=kinds, embedder=embedder, ctx=ctx)
            for h in r["hits"]:
                res.setdefault(h["id"], h)
        rec = [f"## concept: {c['slug']}", f"title: {c.get('title')}", "aliases: " + "; ".join(c.get("aliases") or []),
               "", "candidates (id | kind | layer | what):"]
        for pid, h in res.items():
            what = summ.get(pid) or h.get("card") or h.get("text") or h.get("title") or ""
            what = re.sub(r"\s+", " ", str(what))[:260]
            rec.append(f"- `{pid}` | {h.get('kind')} | {search.layer_of(h.get('source'), h.get('path'))} | {what}")
        cur.append(redact("\n".join(rec))[0] + "\n")
        if len(cur) == per_pack:
            packs.append(cur)
            cur = []
    if cur:
        packs.append(cur)
    for n, p in enumerate(packs, 1):
        with open(os.path.join(pdir, f"pack-{n:03d}.md"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(f"# pack-{n:03d}\n\n" + "\n".join(p))
    return {"concepts": len(items), "packs": len(packs), "folder": pdir}


def parse_concept(text):
    """A concept file: '# <title>', then '- slug:', '- aliases:' (separated by ;), '- locked:', '## Summary',
    '## Identifiers' and '## Pages' with one '- `id` - role' line each, and optional '## Related'."""
    c = {"title": "", "slug": "", "aliases": [], "locked": False, "summary": "", "ids": [], "related": []}
    sec = None
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("# ") and not c["title"]:
            c["title"] = s[2:].strip()
        elif s.startswith("## "):
            sec = s[3:].strip().lower()
        elif sec is None and ":" in s:
            k, v = s.split(":", 1)
            k = k.strip("-* ").lower()
            if k == "slug":
                c["slug"] = v.strip()
            elif k == "aliases":
                c["aliases"] = [x.strip() for x in v.split(";") if x.strip()]
            elif k == "locked":
                c["locked"] = v.strip().lower() == "true"
        elif sec == "summary" and s:
            c["summary"] = (c["summary"] + " " + s).strip()
        elif sec in ("identifiers", "pages"):
            m = _ID_LINE.match(line)
            if m:
                c["ids"].append((m.group(1), (m.group(2) or "").strip()))
        elif sec == "related" and s.startswith("-"):
            c["related"].append(s.lstrip("- ").strip())
    return c


def _is_doc(store, pid):
    row = store.db.execute("SELECT kind FROM parts WHERE id=?", (pid,)).fetchone()
    return bool(row) and row[0] in ("doc", "doc-page")


def concept_import(store, ws, lib, work):
    """Check each <work>/concepts/out/<slug>.md and write it to the shared concepts folder."""
    cdir = os.path.join(folder(ws, lib), "concepts")
    os.makedirs(cdir, exist_ok=True)
    known = lambda pid: store.db.execute("SELECT 1 FROM parts WHERE id=?", (pid,)).fetchone() is not None
    done, dropped, kept_locked, problems = 0, 0, 0, []
    for f in sorted(glob.glob(os.path.join(work, "concepts", "out", "*.md"))):
        c = parse_concept(open(f, encoding="utf-8").read())
        if not _SLUG.match(c["slug"]) or not c["title"] or len(c["summary"]) < MIN_TEXT:
            problems.append(f"{os.path.basename(f)}: missing slug, title, or summary")
            continue
        dest = os.path.join(cdir, c["slug"] + ".md")
        if os.path.exists(dest) and parse_concept(open(dest, encoding="utf-8").read())["locked"]:
            kept_locked += 1
            continue
        good = [(i, r) for i, r in c["ids"] if known(i)]
        dropped += len(c["ids"]) - len(good)
        if not good:
            problems.append(f"{c['slug']}: no identifier exists in the index")
            continue
        code = [(i, r) for i, r in good if not _is_doc(store, i)]
        pages = [(i, r) for i, r in good if _is_doc(store, i)]
        line = lambda i, r: f"- `{i}` - {r}" if r else f"- `{i}`"
        body = [f"# {c['title']}", "", f"- slug: {c['slug']}", "- aliases: " + "; ".join(c["aliases"]),
                "- locked: false", "", "## Summary", "", c["summary"], "", "## Identifiers", ""]
        body += [line(i, r) for i, r in code] or ["- none"]
        body += ["", "## Pages", ""] + ([line(i, r) for i, r in pages] or ["- none"])
        if c["related"]:
            body += ["", "## Related", ""] + [f"- {x}" for x in c["related"]]
        with open(dest, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(redact("\n".join(body))[0] + "\n")
        done += 1
    return {"concepts": done, "ids_dropped": dropped, "locked_kept": kept_locked, "problems": problems[:40],
            "folder": cdir}


def attach_concepts(store, sdir):
    """Load every shared concept file as a 'concept' part linked to its identifiers; returns counts."""
    from common import Result
    store.drop_source(CONCEPT_SOURCE)
    n = links = 0
    for f in sorted(glob.glob(os.path.join(sdir, "concepts", "*.md"))):
        text = open(f, encoding="utf-8").read()
        c = parse_concept(text)
        if not c["slug"]:
            continue
        rel = "summaries/concepts/" + os.path.basename(f)
        pid = f"{CONCEPT_SOURCE}:{rel}#{c['slug']}"
        r = Result()
        card = f"{c['title']}. Also called: {'; '.join(c['aliases'])}. {c['summary']}"
        names = " ".join(i.split("#")[-1].split("/")[-1] for i, _ in c["ids"])
        r.part(pid, "concept", c["title"], 1, len(text.splitlines()), qual=c["slug"], text=card + "\n" + names,
               card=card)
        for i, _ in c["ids"]:
            r.link(pid, i, "concept-of")
        links += len(r.links)
        store.add_file(CONCEPT_SOURCE, rel, sha1(text)[:16], "concept", r)
        n += 1
    return {"concepts": n, "links": links}
