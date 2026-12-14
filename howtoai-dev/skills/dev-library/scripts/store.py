"""The dev-library store: one SQLite file with parts, typed links, names, keyword text, and vectors.

Every row that comes from a source file carries (source, path), so a changed or deleted file is
replaced by deleting its rows and inserting the new extraction. Links to other files' parts are kept
as pending names and resolved again after each update; hubs (route, table, topic, setting, service,
process, job keys) join parts from different files and languages.
"""

import os
import shutil
import sqlite3
import time

from common import route_key, words_text

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS files(source TEXT, path TEXT, sha TEXT, kind TEXT, parts INTEGER,
  PRIMARY KEY(source, path));
CREATE TABLE IF NOT EXISTS parts(id TEXT PRIMARY KEY, kind TEXT, name TEXT, qual TEXT, source TEXT, path TEXT,
  line_start INTEGER, line_end INTEGER, text TEXT, card TEXT, file_sha TEXT);
CREATE INDEX IF NOT EXISTS parts_file ON parts(source, path);
CREATE TABLE IF NOT EXISTS links(src TEXT, dst TEXT, type TEXT, conf TEXT, source TEXT, path TEXT, line INTEGER,
  resolved INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS links_src ON links(src);
CREATE INDEX IF NOT EXISTS links_dst ON links(dst);
CREATE INDEX IF NOT EXISTS links_file ON links(source, path);
CREATE TABLE IF NOT EXISTS pending(src TEXT, name_lc TEXT, cat TEXT, type TEXT, source TEXT, path TEXT, line INTEGER);
CREATE INDEX IF NOT EXISTS pending_file ON pending(source, path);
CREATE TABLE IF NOT EXISTS names(name_lc TEXT, cat TEXT, id TEXT, source TEXT, path TEXT);
CREATE INDEX IF NOT EXISTS names_name ON names(name_lc, cat);
CREATE INDEX IF NOT EXISTS names_file ON names(source, path);
CREATE TABLE IF NOT EXISTS vecs(id TEXT PRIMARY KEY, hash TEXT, v BLOB);
CREATE VIRTUAL TABLE IF NOT EXISTS fts USING fts5(id UNINDEXED, name, words, body, tokenize='unicode61');
"""

HUB_KINDS = ("route", "table", "topic", "setting", "service", "process", "job", "screen", "api", "field", "option", "variable")

# Name categories a pending link can ask for.
CATS = {
    "class": "type", "interface": "type", "record": "type", "struct": "type", "enum": "type", "component": "type",
    "method": "method", "function": "method", "constructor": "method",
    "dbset": "member", "resource": "resource", "tfmodule": "resource", "slice": "type", "module": "module",
}
MAX_CANDIDATES = 5  # a name with more matches is too common to link by name


class Store:
    def __init__(self, path):
        self.path = path
        self.db = sqlite3.connect(path)
        self.db.executescript(SCHEMA)
        for table in ("names", "pending"):  # added in extractor version 2
            cols = {r[1] for r in self.db.execute(f"PRAGMA table_info({table})")}
            if "lang" not in cols:
                self.db.execute(f"ALTER TABLE {table} ADD COLUMN lang TEXT")

    # transactions ----------------------------------------------------------------------------

    @classmethod
    def open_work_copy(cls, store_dir, fresh=False):
        """Open a working copy next to the live store; `commit_swap` replaces the live one on success."""
        os.makedirs(store_dir, exist_ok=True)
        live = os.path.join(store_dir, "library.db")
        work = os.path.join(store_dir, "library.work.db")
        for leftover in (work, work + "-journal"):
            if os.path.exists(leftover):
                os.remove(leftover)
        if os.path.exists(live) and not fresh:
            shutil.copyfile(live, work)
        s = cls(work)
        s.live = live
        # The work copy replaces the live store only on success, so it needs no rollback journal.
        s.db.execute("PRAGMA journal_mode=OFF")
        s.db.execute("PRAGMA synchronous=OFF")
        return s

    def clear_extracted(self):
        """Empty everything extraction writes, keeping vectors and meta, before every file is extracted again;
        one bulk delete instead of one keyword-table scan per file."""
        for table in ("files", "parts", "links", "pending", "names", "fts"):
            self.db.execute(f"DELETE FROM {table}")

    def commit_swap(self):
        self.db.commit()
        self.db.close()
        for attempt in range(10):
            try:
                os.replace(self.path, self.live)
                return
            except PermissionError:
                # On Windows a search still reading the live store blocks the swap for a moment.
                if attempt == 9:
                    raise PermissionError(f"could not replace {self.live}: another program has it open; close it "
                                          "and run the index again (the last good index is unchanged)")
                time.sleep(0.5)

    def abandon(self):
        try:
            self.db.close()
        finally:
            if os.path.exists(self.path):
                os.remove(self.path)

    # meta --------------------------------------------------------------------------------------

    def get(self, key, default=None):
        row = self.db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row[0] if row else default

    def put(self, key, value):
        self.db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)", (key, value))

    # files -------------------------------------------------------------------------------------

    def file_shas(self, source):
        return {p: s for p, s in self.db.execute("SELECT path, sha FROM files WHERE source=?", (source,))}

    def drop_file(self, source, path):
        ids = [r[0] for r in self.db.execute("SELECT id FROM parts WHERE source=? AND path=?", (source, path))]
        for chunk in _chunks(ids, 500):
            marks = ",".join("?" * len(chunk))
            self.db.execute(f"DELETE FROM fts WHERE id IN ({marks})", chunk)
            # Vectors stay: vectors.update keeps one whose card is unchanged and drops those with no part left.
        for table in ("parts", "links", "pending", "names", "files"):
            self.db.execute(f"DELETE FROM {table} WHERE source=? AND path=?", (source, path))

    def drop_source(self, source):
        for (path,) in list(self.db.execute("SELECT path FROM files WHERE source=?", (source,))):
            self.drop_file(source, path)

    def add_file(self, source, path, sha, kind, result):
        """Insert one file's extraction: parts, links (to known ids or hubs), and pending names."""
        n = 0
        lang = lang_of(path)
        # The keyword table's id has no index: one delete per file, not one full scan per part.
        for chunk in _chunks([p["id"] for p in result.parts], 500):
            self.db.execute(f"DELETE FROM fts WHERE id IN ({','.join('?' * len(chunk))})", chunk)
        last = {p["id"]: i for i, p in enumerate(result.parts)}  # a repeated id keeps its last keyword row, as parts do
        for i, p in enumerate(result.parts):
            self.db.execute(
                "INSERT OR REPLACE INTO parts(id, kind, name, qual, source, path, line_start, line_end, text, card, "
                "file_sha) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (p["id"], p["kind"], p["name"], p.get("qual") or p["name"], source, path, p.get("line_start"),
                 p.get("line_end"), p.get("text") or "", p.get("card"), sha))
            if last[p["id"]] == i:
                self.db.execute("INSERT INTO fts(id, name, words, body) VALUES(?,?,?,?)",
                                (p["id"], p["name"], words_text(p["name"], p.get("qual") or "", path),
                                 p.get("text") or ""))
            cat = CATS.get(p["kind"])
            if cat:
                for nm in {p["name"], p.get("qual") or p["name"]}:
                    self.db.execute("INSERT INTO names(name_lc, cat, id, source, path, lang) VALUES(?,?,?,?,?,?)",
                                    (nm.lower(), cat, p["id"], source, path, lang))
            n += 1
        for src, dst, typ, line in result.links:
            self.db.execute("INSERT INTO links(src, dst, type, conf, source, path, line, resolved) "
                            "VALUES(?,?,?,?,?,?,?,0)", (src, dst, typ, "exact", source, path, line))
        for src, name, cat, typ, line in result.pending:
            self.db.execute("INSERT INTO pending(src, name_lc, cat, type, source, path, line, lang) "
                            "VALUES(?,?,?,?,?,?,?,?)", (src, name.lower(), cat, typ, source, path, line, lang))
        self.db.execute("INSERT OR REPLACE INTO files(source, path, sha, kind, parts) VALUES(?,?,?,?,?)",
                        (source, path, sha, kind, n))
        return n

    # after an update ---------------------------------------------------------------------------

    def resolve(self):
        """Rebuild name-resolved links and hubs; returns counts."""
        db = self.db
        db.execute("DELETE FROM links WHERE resolved=1")
        db.execute("DROP TABLE IF EXISTS temp.nc")
        # Code links by name stay inside one repository and language (a React getType is not a C# GetType);
        # BPMN delegates and Terraform references stay inside their repository; docs may link anywhere.
        db.execute("CREATE TEMP TABLE nc AS SELECT name_lc, cat, source, lang, count(DISTINCT id) AS c FROM names "
                   "GROUP BY name_lc, cat, source, lang")
        db.execute("CREATE INDEX temp.nc_i ON nc(name_lc, cat, source, lang)")
        db.execute("DROP TABLE IF EXISTS temp.na")
        db.execute("CREATE TEMP TABLE na AS SELECT name_lc, cat, count(DISTINCT id) AS c FROM names "
                   "GROUP BY name_lc, cat")
        db.execute("CREATE INDEX temp.na_i ON na(name_lc, cat)")
        db.execute(
            "INSERT INTO links(src, dst, type, conf, source, path, line, resolved) "
            "SELECT DISTINCT p.src, n.id, p.type, 'name', p.source, p.path, p.line, 1 FROM pending p "
            "JOIN nc ON nc.name_lc = p.name_lc AND nc.cat = p.cat AND nc.source = p.source AND nc.lang = p.lang "
            "AND nc.c <= ? "
            "JOIN names n ON n.name_lc = p.name_lc AND n.cat = p.cat AND n.source = p.source AND n.lang = p.lang "
            "WHERE n.id <> p.src AND p.lang NOT IN ('md', 'bpmn', 'tf')", (MAX_CANDIDATES,))
        resolved = db.execute("SELECT changes()").fetchone()[0]
        db.execute(
            "INSERT INTO links(src, dst, type, conf, source, path, line, resolved) "
            "SELECT DISTINCT p.src, n.id, p.type, 'name', p.source, p.path, p.line, 1 FROM pending p "
            "JOIN nc ON nc.name_lc = p.name_lc AND nc.cat = p.cat AND nc.source = p.source AND nc.c <= ? "
            "JOIN names n ON n.name_lc = p.name_lc AND n.cat = p.cat AND n.source = p.source "
            "WHERE n.id <> p.src AND p.lang IN ('bpmn', 'tf')", (MAX_CANDIDATES,))
        resolved += db.execute("SELECT changes()").fetchone()[0]
        db.execute(
            "INSERT INTO links(src, dst, type, conf, source, path, line, resolved) "
            "SELECT DISTINCT p.src, n.id, p.type, 'name', p.source, p.path, p.line, 1 FROM pending p "
            "JOIN na ON na.name_lc = p.name_lc AND na.cat = p.cat AND na.c <= ? "
            "JOIN names n ON n.name_lc = p.name_lc AND n.cat = p.cat WHERE n.id <> p.src AND p.lang = 'md'",
            (MAX_CANDIDATES,))
        resolved += db.execute("SELECT changes()").fetchone()[0]
        # An entity class named like a table that a SQL file defines is that table's entity.
        db.execute(
            "INSERT INTO links(src, dst, type, conf, source, path, line, resolved) "
            "SELECT DISTINCT p.id, 'hub:table:' || lower(p.name), 'entity-of', 'name', p.source, p.path, "
            "p.line_start, 1 FROM parts p WHERE p.kind = 'class' AND p.source <> 'hub' "
            "AND (p.path LIKE '%Entit%' OR p.path LIKE '%Domain%') AND EXISTS (SELECT 1 FROM links l "
            "WHERE l.dst = 'hub:table:' || lower(p.name) AND l.type = 'defines')")
        resolved += db.execute("SELECT changes()").fetchone()[0]
        # Framework calls and attributes (cat `api`) join an `api` hub, unless the same repository defines a
        # method of that name, which makes it the repository's own code (a `calls` link covers it).
        # The repository's own method and type names, indexed: a NOT EXISTS over `names` itself scans the whole
        # repository's names for each pending api row (tens of thousands of rows: most of an index run's time).
        db.execute("DROP TABLE IF EXISTS temp.own")
        db.execute("CREATE TEMP TABLE own AS SELECT DISTINCT source, name_lc FROM names WHERE cat IN ('method', 'type')")
        db.execute("CREATE INDEX temp.own_i ON own(source, name_lc)")
        db.execute(
            "INSERT INTO links(src, dst, type, conf, source, path, line, resolved) "
            "SELECT DISTINCT p.src, 'hub:api:' || p.name_lc, p.type, 'name', p.source, p.path, p.line, 1 FROM pending p "
            "WHERE p.cat = 'api' AND NOT EXISTS (SELECT 1 FROM own o WHERE o.source = p.source "
            "AND o.name_lc IN (replace(p.name_lc, '-', ''), replace(p.name_lc, '-', '') || 'attribute'))")
        resolved += db.execute("SELECT changes()").fetchone()[0]
        # Catch-all routes (a gateway's {everything}) match every route under their prefix.
        db.execute("DELETE FROM parts WHERE source='hub'")
        db.execute("DELETE FROM fts WHERE id LIKE 'hub:%'")
        hubs = {r[0] for r in db.execute("SELECT DISTINCT dst FROM links WHERE dst LIKE 'hub:%' "
                                         "UNION SELECT DISTINCT src FROM links WHERE src LIKE 'hub:%'")}
        routes = sorted(h for h in hubs if h.startswith("hub:route:"))
        for h in routes:
            key = h[len("hub:route:"):]
            if key.endswith("/{*}"):
                prefix = key[:-len("{*}")]
                for other in routes:
                    o = other[len("hub:route:"):]
                    if other != h and o.startswith(prefix) and not o.endswith("/{*}"):
                        db.execute("INSERT INTO links(src, dst, type, conf, source, path, line, resolved) "
                                   "VALUES(?,?,?,?,?,?,?,1)", (h, other, "matches", "prefix", "hub", "", None))
        for h in hubs:
            _, kind, key = h.split(":", 2)
            db.execute("INSERT OR REPLACE INTO parts(id, kind, name, qual, source, path, line_start, line_end, text, "
                       "card, file_sha) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                       (h, kind, key, key, "hub", "", None, None, f"{kind} {key}", None, None))
            db.execute("INSERT INTO fts(id, name, words, body) VALUES(?,?,?,?)", (h, key, words_text(kind, key), ""))
        return {"name_links": resolved, "hubs": len(hubs)}

    def counts(self):
        q = lambda sql: self.db.execute(sql).fetchone()[0]
        return {"files": q("SELECT count(*) FROM files"), "parts": q("SELECT count(*) FROM parts WHERE source<>'hub'"),
                "hubs": q("SELECT count(*) FROM parts WHERE source='hub'"), "links": q("SELECT count(*) FROM links"),
                "vectors": q("SELECT count(*) FROM vecs")}


LANGS = {".cs": "cs", ".ts": "ts", ".tsx": "ts", ".js": "ts", ".jsx": "ts", ".py": "py", ".sql": "sql",
         ".tf": "tf", ".tfvars": "tf", ".bpmn": "bpmn", ".md": "md"}


def lang_of(path):
    return LANGS.get(os.path.splitext(path)[1].lower(), "cfg")


def hub(kind, key):
    """The id of a join point; routes are normalized so all sides meet."""
    if kind == "route":
        key = route_key(key)
    else:
        key = str(key).strip().lower()
    return f"hub:{kind}:{key}"


def _chunks(seq, n):
    for i in range(0, len(seq), n):
        yield seq[i:i + n]
