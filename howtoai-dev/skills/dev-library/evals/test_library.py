"""Script tests for dev-library on a made-up mini workspace (evals/fixtures/mini).

Run with the skill's packages, so the C# and TypeScript checks run too:
  uv run --no-project --quiet --python 3.13 --with tree-sitter==0.25.2 --with tree-sitter-c-sharp==0.23.5 \
    --with tree-sitter-typescript==0.23.2 python -I -B -m unittest discover -s evals -v
Without the grammars those checks are skipped, and say so. Vectors use the word-hash test embedder.
"""

import datetime
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
SKILL = os.path.dirname(HERE)
SCRIPTS = os.path.join(SKILL, "scripts")
FIXTURE = os.path.join(HERE, "fixtures", "mini")
sys.path.insert(0, SCRIPTS)

import common  # noqa: E402
import extract_code  # noqa: E402

GOOD_CARD = ("Handles the zebracrossing approval for customers. It runs when a supplier sends the request, "
             "and records the decision.")
GOOD_TERMS = ["zebracrossing", "approval", "customer request", "supplier", "decision"]
GRAMMARS = all(extract_code.parsers_available().values())
PARTIAL = [] if GRAMMARS else ["--partial"]  # without the grammars, index stops unless told to build without them
SECRETS = ["plain-text-pw-111", "conn-pw-222", "env-file-pw-333", "wiki-pw-444", "plantedfixturekeyonly",
           "ghp_abcdefghijklmnopqrstuvwxyz0123456789", "tfvars-pw-777"]


def git(repo, *args):
    subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True)


def make_workspace(root):
    ws = os.path.join(root, "ws")
    shutil.copytree(FIXTURE, ws)
    app = os.path.join(ws, "app")
    git(app, "init", "-q", "-b", "main")
    git(app, "-c", "user.email=t@example.test", "-c", "user.name=t", "add", "-A")
    git(app, "-c", "user.email=t@example.test", "-c", "user.name=t", "commit", "-q", "-m", "fixture")
    git(app, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(app, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
    with open(os.path.join(ws, "AGENTS.md"), "w", encoding="utf-8") as f:
        f.write("# Test workspace\n")
    os.makedirs(os.path.join(ws, "AGENTS", "state"))
    with open(os.path.join(ws, "AGENTS", "state", "wiki-stamp.json"), "w", encoding="utf-8") as f:
        f.write("{}")
    settings = {"howtoai-dev": {"library": {
        "repos": [{"name": "app", "path": "app"}],
        "docs": [{"name": "wiki", "path": "wiki",
                  "refresh": {"skill": "clickup-docs", "stamp": "AGENTS/state/wiki-stamp.json"}}],
        "fetch": False}}}
    with open(os.path.join(ws, "AGENTS", "settings.json"), "w", encoding="utf-8") as f:
        json.dump(settings, f)
    return ws


def commit_all(app, msg):
    git(app, "-c", "user.email=t@example.test", "-c", "user.name=t", "add", "-A")
    git(app, "-c", "user.email=t@example.test", "-c", "user.name=t", "commit", "-q", "-m", msg)
    git(app, "update-ref", "refs/remotes/origin/main", "HEAD")


class Workspace(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="devlib-")
        cls.ws = make_workspace(cls.tmp)
        cls.user = os.path.join(cls.tmp, "no-user-settings.json")
        cls.first = cls.run_lib("index", *PARTIAL)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    @classmethod
    def run_lib(cls, *args, expect=0):
        env = dict(os.environ, DEV_LIBRARY_EMBEDDER="hash")
        p = subprocess.run([sys.executable, "-I", "-B", os.path.join(SCRIPTS, "library.py"), *args,
                            "--workspace", cls.ws, "--user-file", cls.user], capture_output=True, env=env)
        out = p.stdout.decode("utf-8")
        assert p.returncode == expect, f"exit {p.returncode}: {out} {p.stderr.decode('utf-8')[-800:]}"
        return json.loads(out)

    @classmethod
    def run_text(cls, *args, expect=0):
        env = dict(os.environ, DEV_LIBRARY_EMBEDDER="hash")
        p = subprocess.run([sys.executable, "-I", "-B", os.path.join(SCRIPTS, "library.py"), *args,
                            "--workspace", cls.ws, "--user-file", cls.user], capture_output=True, env=env)
        out = p.stdout.decode("utf-8")
        assert p.returncode == expect, f"exit {p.returncode}: {out} {p.stderr.decode('utf-8')[-800:]}"
        return out

    def db(self):
        c = sqlite3.connect(os.path.join(self.ws, "AGENTS", "state", "dev-library", "library.db"))
        self.addCleanup(c.close)  # an open handle on Windows blocks the next index's swap
        return c

    def links(self, sql_where, params=()):
        return self.db().execute(f"SELECT src, dst, type FROM links WHERE {sql_where}", params).fetchall()

    # index -------------------------------------------------------------------------------------

    def test_01_index_ok_and_counts(self):
        r = self.first
        self.assertTrue(r["ok"], r)
        names = {s["name"]: s for s in r["sources"]}
        self.assertGreater(names["app"]["parts"], 10)
        self.assertEqual(names["wiki"]["files"], 3)
        self.assertGreater(r["counts"]["vectors"], 5)

    def test_02_excluded_and_secret_files_not_indexed(self):
        paths = {p for (p,) in self.db().execute("SELECT path FROM files")}
        for bad in ("env/qa.env", "certs/key.key", "src/Api/bin/Generated.cs"):
            self.assertNotIn(bad, paths)
        self.assertIn("src/Api/appsettings.json", paths)

    def test_03_no_secret_values_in_store(self):
        with open(os.path.join(self.ws, "AGENTS", "state", "dev-library", "library.db"), "rb") as f:
            blob = f.read()
        for s in SECRETS:
            self.assertNotIn(s.encode(), blob, s)
        # Flag words stay: the yes/no flag after "Secret?" is not redacted away.
        text = " ".join(t for (t,) in self.db().execute("SELECT text FROM parts WHERE kind='doc'"))
        self.assertIn("[redacted]", text)
        self.assertIn("is yes", text)

    def test_04_settings_keys_without_values(self):
        hubs = {d for _, d, _ in self.links("type='defines' AND dst LIKE 'hub:setting:%'")}
        self.assertIn("hub:setting:mail:host", hubs)
        self.assertIn("hub:setting:connectionstrings:db", hubs)

    @unittest.skipUnless(GRAMMARS, "tree-sitter grammars not installed")
    def test_05_route_chain_frontend_gateway_controller(self):
        key = "hub:route:/order/{}"
        types = {t for _, _, t in self.links("dst=?", (key,))}
        self.assertIn("calls-api", types)   # OrderList.tsx
        self.assertIn("serves", types)      # OrderController.Get
        self.assertIn("describes", types)   # docs/architecture.md mentions /api/order/{id}
        self.assertTrue(self.links("src='hub:route:/order/{*}' AND dst=? AND type='matches'", (key,)))

    @unittest.skipUnless(GRAMMARS, "tree-sitter grammars not installed")
    def test_06_topic_table_job_joins(self):
        topic = {t for _, _, t in self.links("dst='hub:topic:order-approved'")}
        self.assertEqual({"publishes", "runs-task"} - topic, set())
        table = {t for _, _, t in self.links("dst='hub:table:orders'")}
        self.assertEqual({"maps-to", "defines", "reads"} - table, set())
        writes = self.links("type='writes' AND src LIKE '%OrderService.ApproveOrder%'")
        self.assertTrue(writes)
        self.assertTrue(self.links("dst='hub:job:order-cleanup'"))
        self.assertTrue(self.links("type='reads-setting' AND dst='hub:setting:mail:host'"))

    @unittest.skipUnless(GRAMMARS, "tree-sitter grammars not installed")
    def test_07_name_links_resolved(self):
        reg = self.links("type='registers' AND dst LIKE '%#Mini.Api.Services.OrderService'")
        self.assertTrue(reg)
        calls = self.links("type='calls' AND src LIKE '%OrderController.Approve%' AND dst LIKE '%OrderService.ApproveOrder%'")
        self.assertTrue(calls)
        renders = self.links("type='renders' AND dst LIKE '%OrderCard.tsx#OrderCard%'")
        self.assertTrue(renders)

    def test_08_docs_links_and_mentions(self):
        self.assertTrue(self.links("type='links-to' AND src='wiki:home.md' AND dst='wiki:sub/approvals.md'"))
        if GRAMMARS:
            self.assertTrue(self.links("type='describes' AND src LIKE 'wiki:sub/approvals.md#%' "
                                       "AND dst LIKE '%Controllers.OrderController'"))
        updated = self.db().execute("SELECT text FROM parts WHERE id='wiki:sub/approvals.md'").fetchone()[0]
        self.assertIn("2026-11-21", updated)

    def test_09_bpmn_python_sql_terraform_pipeline(self):
        kinds = {k for (k,) in self.db().execute("SELECT DISTINCT kind FROM parts")}
        for k in ("process", "task", "function", "table", "procedure", "resource", "pipeline", "gateway-route"):
            self.assertIn(k, kinds)
        self.assertTrue(self.links("type='serves' AND dst='hub:route:/keyword-search'"))
        self.assertTrue(self.links("type='writes' AND dst='hub:table:orderarchive'"))
        self.assertTrue(self.links("type='references' AND dst LIKE '%#azurerm_servicebus_namespace.main'"))
        self.assertTrue(self.links("type='uses-template' AND dst='app:.pipelines/templates/build.yml'"))
        self.assertTrue(self.links("type='deploys' AND dst='hub:service:order-api'"))

    # search, resolve, status ---------------------------------------------------------------------

    def test_10_search_keyword_with_split_names(self):
        r = self.run_lib("search", "order service approve", "--format", "json")
        ids = [h["id"] for h in r["hits"]]
        self.assertTrue(any("OrderService" in i for i in ids), ids)
        self.assertTrue(r["vectors"])

    @unittest.skipUnless(GRAMMARS, "tree-sitter grammars not installed")
    def test_11_search_snippet_redacted_and_cited(self):
        r = self.run_lib("search", "ApproveOrder", "--kinds", "code", "--format", "json")
        hit = next(h for h in r["hits"] if h.get("name") == "ApproveOrder")
        self.assertIn("code", hit)
        self.assertNotIn("ghp_", hit["code"])
        self.assertIn("@", hit["cite"])
        self.assertTrue(r["linked"])

    def test_12_resolve_gives_parts_links_docs_receipt(self):
        out_file = os.path.join(self.tmp, "resolve.json")
        r = self.run_lib("resolve", "--paths", "app/src/Api/Services/OrderService.cs", "--query",
                         "approve a Order", "--out", out_file)
        self.assertTrue(r["ok"])
        with open(out_file, encoding="utf-8") as f:
            data = json.load(f)
        names = {p.get("name") for p in data["parts"]}
        self.assertIn("OrderService.cs", names)
        if GRAMMARS:  # without the C# grammar a file has only its file part
            self.assertIn("OrderService", names)
        self.assertTrue(data["docs"])
        self.assertEqual(data["receipt"]["unknown_paths"], [])
        self.assertIn("app", data["receipt"]["commits"])

    def test_13_status_reports_refresh_and_behind(self):
        r = self.run_lib("status")
        src = {s["name"]: s for s in r["sources"]}
        self.assertEqual(src["app"]["behind"], 0)
        self.assertFalse(src["wiki"]["refresh"]["offer"])
        later = (datetime.date.today() + datetime.timedelta(days=9)).isoformat()
        r = self.run_lib("status", "--as-of", later)
        self.assertTrue({s["name"]: s for s in r["sources"]}["wiki"]["refresh"]["offer"])

    def test_14_unknown_kind_is_refused(self):
        r = self.run_lib("search", "order", "--kinds", "clas", "--format", "json", expect=2)
        self.assertIn("unknown kind", r["error"])

    def test_16_body_under_contents_is_indexed(self):
        text = " ".join(t for (t,) in self.db().execute(
            "SELECT text FROM parts WHERE path='sub/generated-documents.md' AND kind='doc'"))
        self.assertIn("tax letter", text)

    @unittest.skipUnless(GRAMMARS, "tree-sitter grammars not installed")
    def test_17_no_bare_route_and_no_cross_language_names(self):
        self.assertFalse(self.links("dst LIKE 'hub:route:/ai-enabled%'"))
        cross = self.links("type='calls' AND src LIKE 'app:front/%' AND dst LIKE 'app:src/%'")
        self.assertEqual(cross, [])

    @unittest.skipUnless(GRAMMARS, "tree-sitter grammars not installed")
    def test_18_search_is_diverse_cited_and_finds_body_words(self):
        body = self.run_lib("search", "CreateSender", "--kinds", "method", "--format", "json")
        self.assertTrue(any(h.get("name") == "ApproveOrder" for h in body["hits"]), [h["name"] for h in body["hits"]])
        r = self.run_lib("search", "order service approve", "--kinds", "code", "--hops", "1", "--format", "json")
        per_file = {}
        for h in r["hits"]:
            per_file[h["path"]] = per_file.get(h["path"], 0) + 1
        self.assertLessEqual(max(per_file.values()), 2, per_file)
        code_links = [e for e in r["linked"] if e["to_cite"].startswith("app/") and ".cs" in e["to_cite"]]
        self.assertTrue(code_links and all(" @ " in e["to_cite"] for e in code_links))
        docs = self.run_lib("search", "contract letter tax letter", "--kinds", "doc", "--format", "json")
        self.assertIn("(updated 2026-11-22)", docs["hits"][0]["cite"])

    def test_19_changed_extractors_extract_everything_again(self):
        db = self.db()
        db.execute("UPDATE meta SET value='0' WHERE key='extractor_version'")
        db.commit()
        db.close()
        r = self.run_lib("index", *PARTIAL)
        self.assertTrue(any("extractors changed" in w for w in r["warnings"]), r["warnings"])
        self.assertEqual(r["sources"][0]["changed"], r["sources"][0]["files"])
        self.assertEqual(r["vectors"]["embedded"], 0)  # unchanged cards keep their vectors

    @unittest.skipUnless(GRAMMARS, "tree-sitter grammars not installed")
    def test_21_new_link_types(self):
        L = self.links
        self.assertTrue(L("type='configures' AND dst LIKE '%#Mini.Api.Data.Order'"))
        self.assertTrue(L("type='maps-to' AND dst='hub:table:orders' AND src LIKE '%OrderConfiguration.Configure%'"))
        self.assertTrue(L("type='entity-of' AND dst='hub:table:supplier' AND src LIKE '%Entities/Supplier.cs%'"))
        self.assertTrue(L("type='uses-type' AND src LIKE '%OrderController.Post%' AND dst LIKE '%OrderCreationModel'"))
        self.assertTrue(L("type='tests' AND src LIKE '%OrderServiceTests' AND dst LIKE '%Services.OrderService'"))
        self.assertTrue(L("type='calls-api' AND src LIKE 'app:front/src/api/order-client.ts%' AND dst='hub:route:/order/{}'"))
        self.assertTrue(L("type='shows' AND dst='hub:screen:/order/:id'"))
        self.assertTrue(L("type='renders' AND src='app:front/src/routes.tsx' AND dst LIKE '%OrderList%'"))
        self.assertTrue(L("type='publishes' AND dst='hub:event:orderapprovedevent'"))
        self.assertTrue(L("type='handles' AND dst='hub:event:orderapprovedevent'"))
        self.assertEqual({t for _, _, t in L("dst='hub:template:order_approved'")}, {"uses-template"})
        self.assertEqual(len(L("dst='hub:template:order_approved'")), 2)  # BPMN task and C# sender
        self.assertTrue(L("type='sets' AND dst='hub:tfvar:sku'") and L("type='declares' AND dst='hub:tfvar:sku'"))
        self.assertTrue(L("type='tests' AND src='app:ai/test_search.py' AND dst='app:ai/search.py'"))

    def test_22_usages_by_exact_name(self):
        r = self.run_lib("usages", "Orders")
        cites = [e["cite"] for items in r["by_layer"].values() for e in items]
        self.assertTrue(any("db/Tables/Orders.sql" in c for c in cites), cites)
        self.assertTrue(any("AppDbContext.cs" in c for c in cites), cites)
        self.assertTrue(all("@ " in c for c in cites if c.startswith("app/")))
        self.assertIn("sql", r["counts"])
        none = self.run_lib("usages", "admin_password")
        lines = " ".join(l for items in none["by_layer"].values() for e in items for l in e["lines"])
        self.assertNotIn("tfvars-pw-777", lines)

    def test_23_related_and_grouped_show_and_family(self):
        page = self.run_lib("related", "wiki:sub/approvals.md")
        self.assertTrue(any("wiki:home.md" in line for line in page["by_layer"].get("wiki", [])), page)
        if GRAMMARS:  # without the C# grammar a code file has no parts to relate
            r = self.run_lib("related", "app:src/Api/Services/OrderService.cs")
            self.assertGreater(r["counts"].get("link", 0), 0)
            self.assertTrue(all(" | " in line for lines in r["by_layer"].values() for line in lines))
        if GRAMMARS:
            show = self.run_lib("show", "app:src/Api/Services/OrderService.cs#Mini.Api.Services.OrderService")
            self.assertIn("tests", show["links"])
            self.assertIn("registration and scheduling", show["links"])
        doc = self.run_lib("search", "manager signs off the purchase order", "--kinds", "doc",
                           "--format", "json")
        fam = next(h["family"] for h in doc["hits"] if h.get("path") == "sub/approvals.md")
        self.assertTrue(any(s["id"] == "wiki:sub/generated-documents.md" for s in fam["siblings"]))
        self.assertIn("layers_without_hits", doc)

    @unittest.skipUnless(GRAMMARS, "tree-sitter grammars not installed")
    def test_24_read_many_targets_in_one_call(self):
        out = self.run_text("read", "OrderController", "app:src/Api/appsettings.json", "app/src/Api/Startup.cs:3-6",
                            "app:certs/key.key", "NoSuchPartAnywhere", "--lines", "12")
        self.assertIn("== app/src/Api/Controllers/OrderController.cs:", out)
        self.assertIn("(class OrderController)", out)
        self.assertIn("outline", out)                       # longer than 12 lines: members with their lines
        self.assertRegex(out, r"\d+-\d+  method Approve")
        self.assertIn("== app/src/Api/Startup.cs:3-6", out)
        self.assertRegex(out, r"\n6\s+\{")                 # numbered lines of the range
        self.assertIn("exclude list", out)                  # certs/key.key is never read
        self.assertIn("nothing found for 'NoSuchPartAnywhere'", out)
        for s in SECRETS:
            self.assertNotIn(s, out)
        self.assertIn("[redacted]", out)

    def test_25_check_route_setting_table(self):
        out = self.run_text("check", "route", "/api/order/5/approve", "--method", "DELETE")
        self.assertIn("serves: method Approve", out)
        self.assertIn('[HttpPost("{id}/approve")]', out)
        self.assertIn("UpstreamPathTemplate /api/order/{everything} [GET, POST] does NOT allow DELETE", out)
        self.assertIn("ocelot.json:4-4", out)
        git_bash = self.run_text("check", "route", "C:/Program Files/Git/api/order/5/approve")
        self.assertIn("route /api/order/5/approve", git_bash)
        out = self.run_text("check", "setting", "Mail:Password")
        self.assertIn("defines: settings-file appsettings.json", out)
        for s in SECRETS:
            self.assertNotIn(s, out)
        out = self.run_text("check", "table", "Orders")
        self.assertIn("hub:table:orders", out)
        self.assertIn("defines: table", out)
        evidence = os.path.join(self.ws, "evidence.md")
        self.run_text("check", "route", "/api/order/5", "--save", evidence)
        self.run_text("read", "OrderController.Get", "--save", evidence)
        with open(evidence, encoding="utf-8") as f:
            saved = f.read()
        self.assertIn("### check route /api/order/5", saved)
        self.assertIn("### read OrderController.Get", saved)
        self.assertIn("method Get", saved)

    def test_15_failed_fetch_is_a_warning(self):
        path = os.path.join(self.ws, "AGENTS", "settings.json")
        with open(path, encoding="utf-8") as f:
            saved = f.read()
        data = json.loads(saved)
        data["howtoai-dev"]["library"]["fetch"] = True
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f)
            r = self.run_lib("index", *PARTIAL)  # the fixture repository has no origin remote to fetch from
            self.assertTrue(any("git fetch failed" in w for w in r["warnings"]), r["warnings"])
        finally:
            with open(path, "w", encoding="utf-8") as f:
                f.write(saved)

    def test_31_empty_doc_folder_keeps_old_entries(self):
        wiki = os.path.join(self.ws, "wiki")
        aside = os.path.join(self.tmp, "wiki-aside")
        def wiki_files():
            c = sqlite3.connect(os.path.join(self.ws, "AGENTS", "state", "dev-library", "library.db"))
            try:
                return c.execute("SELECT count(*) FROM files WHERE source='wiki'").fetchone()[0]
            finally:
                c.close()  # closed before the index runs, or Windows blocks its swap

        before = wiki_files()
        self.assertGreater(before, 0)
        shutil.move(wiki, aside)
        os.makedirs(wiki)
        try:
            r = self.run_lib("index", *PARTIAL)
            self.assertEqual({s["name"]: s for s in r["sources"]}["wiki"].get("skipped"), "folder empty")
            self.assertTrue(any("has no .md files" in w for w in r["warnings"]), r["warnings"])
            self.assertEqual(wiki_files(), before)
        finally:
            shutil.rmtree(wiki)
            shutil.move(aside, wiki)

    # updates -------------------------------------------------------------------------------------

    def test_20_rerun_changes_nothing_then_one_change(self):
        r = self.run_lib("index", *PARTIAL)
        self.assertEqual([s.get("changed") for s in r["sources"]], [0, 0])
        app = os.path.join(self.ws, "app")
        with open(os.path.join(app, "ai", "search.py"), "a", encoding="utf-8") as f:
            f.write("\n\ndef extra_helper():\n    return 1\n")
        os.remove(os.path.join(app, "front", "src", "pages", "OrderCard.tsx"))
        commit_all(app, "change")
        st = self.run_lib("status")
        self.assertEqual({s["name"]: s for s in st["sources"]}["app"]["behind"], 1)
        dry = self.run_lib("index", "--dry-run", *PARTIAL)
        self.assertEqual(dry["sources"][0]["changed"], 1)
        self.assertEqual(dry["sources"][0]["removed"], 1)
        r = self.run_lib("index", *PARTIAL)
        self.assertEqual(r["sources"][0]["changed"], 1)
        self.assertEqual(r["sources"][0]["removed"], 1)
        db = self.db()
        self.assertFalse(db.execute("SELECT 1 FROM parts WHERE path='front/src/pages/OrderCard.tsx'").fetchone())
        self.assertTrue(db.execute("SELECT 1 FROM parts WHERE name='extra_helper'").fetchone())
        self.assertFalse(db.execute("SELECT 1 FROM vecs v LEFT JOIN parts p ON p.id=v.id WHERE p.id IS NULL").fetchone())

    # layer 4 summaries ----------------------------------------------------------------------------

    def test_40_card_summaries_export_import_attach(self):
        work = os.path.join(self.tmp, "work")
        ex = self.run_lib("summarize", "export", "--work", work)
        self.assertGreater(ex["parts_needing"], 2, ex)
        idx = json.load(open(os.path.join(work, "batches.json"), encoding="utf-8"))["batches"]
        name, members = sorted(idx.items())[0]
        with open(os.path.join(work, "in", name + ".md"), encoding="utf-8") as f:
            self.assertIn("## " + members[0]["id"], f.read())
        self.assertGreaterEqual(len(members), 2, members)
        lines = [json.dumps({"id": m["id"], "summary": GOOD_CARD, "terms": GOOD_TERMS}) for m in members[:-1]]
        lines.append(json.dumps({"id": "app:not/in/batch.cs#X", "summary": GOOD_CARD, "terms": GOOD_TERMS}))
        lines.append("not json")
        # Each of these breaks one part of the card rule, so the last part gets no card in this round.
        weak = members[-1]["id"]
        lines.append(json.dumps({"id": weak, "summary": "Handles the zebracrossing approval for customers and "
                                 "their suppliers in one single long sentence", "terms": GOOD_TERMS}))
        lines.append(json.dumps({"id": weak, "summary": "Approves crossings. Short.", "terms": GOOD_TERMS}))
        lines.append(json.dumps({"id": weak, "summary": GOOD_CARD, "terms": ["zebracrossing", "approval"]}))
        lines.append(json.dumps({"id": weak, "summary": GOOD_CARD, "terms": [f"term {i}" for i in range(13)]}))
        with open(os.path.join(work, "out", name + ".jsonl"), "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        r = self.run_lib("summarize", "import", "--work", work)
        self.assertEqual(r["imported"], len(members) - 1, r)
        text = " ".join(r["problems"])
        for why in ("unknown id", "not JSON", "under 2 sentences", "under 80 characters", "2 terms, not 5 to 12",
                    "13 terms, not 5 to 12", "1 of %d parts have no result" % len(members)):
            self.assertIn(why, text, r["problems"])
        # A second export lists exactly the part still without a good card: the retry wave.
        retry = self.run_lib("summarize", "export", "--work", work)
        self.assertEqual(retry["parts_needing"], ex["parts_needing"] - len(members) + 1, retry)
        ridx = json.load(open(os.path.join(work, "batches.json"), encoding="utf-8"))["batches"]
        rname = next(n for n, ms in ridx.items() if any(m["id"] == weak for m in ms))
        with open(os.path.join(work, "out", rname + ".jsonl"), "w", encoding="utf-8") as f:
            f.write(json.dumps({"id": weak, "summary": GOOD_CARD, "terms": GOOD_TERMS}) + "\n")
        self.run_lib("summarize", "import", "--work", work)
        shared = os.path.join(self.ws, "AGENTS", "library", "summaries", "cards", "app.jsonl")
        rows = [json.loads(x) for x in open(shared, encoding="utf-8")]
        self.assertEqual(sorted(x["id"] for x in rows), sorted(m["id"] for m in members))
        self.assertTrue(os.path.exists(os.path.join(self.ws, "AGENTS", "library", "summaries", "manifest.json")))
        s = self.run_lib("search", "zebracrossing", "--hops", "0", "--format", "json")
        self.assertIn(s["hits"][0]["id"], {m["id"] for m in members})  # found only by its business words
        again = self.run_lib("summarize", "export", "--work", work)
        self.assertEqual(again["parts_needing"], ex["parts_needing"] - len(members))
        # A person's correction is locked: a new model result never replaces it.
        rows[0]["locked"] = True
        rows[0]["summary"] = "Corrected by a person: approves the crossing."
        with open(shared, "w", encoding="utf-8") as f:
            f.write("".join(json.dumps(x) + "\n" for x in rows))
        self.run_lib("summarize", "export", "--work", work, "--kinds", members[0]["kind"])
        r = self.run_lib("summarize", "status", "--work", work)
        self.assertEqual(r["cards_shared"], len(members))
        kept = {json.loads(x)["id"]: json.loads(x) for x in open(shared, encoding="utf-8")}
        self.assertTrue(kept[rows[0]["id"]]["summary"].startswith("Corrected by a person"))
        # An index run keeps the summaries attached.
        ix = self.run_lib("index", *PARTIAL)
        self.assertEqual(ix["summaries"]["fresh"], len(members), ix["summaries"])

    def test_40b_short_old_cards_redone_and_orphans_removed(self):
        work = os.path.join(self.tmp, "work-orphans")
        shared = os.path.join(self.ws, "AGENTS", "library", "summaries", "cards", "app.jsonl")
        ghost = os.path.join(os.path.dirname(shared), "ghost.jsonl")
        with open(shared, encoding="utf-8") as f:
            original = f.read()

        def restore():
            with open(shared, "w", encoding="utf-8") as f:
                f.write(original)
        self.addCleanup(restore)
        self.addCleanup(lambda: os.path.exists(ghost) and os.remove(ghost))
        rows = [json.loads(x) for x in original.splitlines() if x.strip()]
        self.assertGreaterEqual(len(rows), 2, "test_40 leaves cards behind")
        u = next(i for i, x in enumerate(rows) if not x.get("locked"))  # test_40 locked one of them
        base = self.run_lib("summarize", "export", "--work", work)["parts_needing"]

        def write(extra, ghost_rows=()):
            with open(shared, "w", encoding="utf-8") as f:
                f.write("".join(json.dumps(x) + "\n" for x in rows + extra))
            if ghost_rows:
                with open(ghost, "w", encoding="utf-8") as f:
                    f.write("".join(json.dumps(x) + "\n" for x in ghost_rows))

        def orphan(i, **more):
            return dict(rows[u], id=f"app:gone/Old{i}.cs#Old{i}", name=f"Old{i}", path=f"gone/Old{i}.cs", **more)

        # An old card that breaks the rule is exported again; a locked one is not.
        keep = rows[u]
        rows[u] = dict(keep, summary="Approves crossings.", terms=["crossing"])
        write([])
        self.assertEqual(self.run_lib("summarize", "export", "--work", work)["parts_needing"], base + 1)
        rows[u] = dict(rows[u], locked=True)
        write([])
        self.assertEqual(self.run_lib("summarize", "export", "--work", work)["parts_needing"], base)
        rows[u] = keep
        # One orphan, one locked orphan, and a source the index does not hold.
        write([orphan(1), orphan(2, locked=True)], [dict(rows[0], id="ghost:x.cs#X", source="ghost")])
        r = self.run_lib("summarize", "import", "--work", work)["orphans"]
        self.assertEqual(r["removed"], 1, r)
        self.assertEqual(r["locked_kept_count"], 1, r)
        self.assertIn("no parts in the index", r["skipped"]["ghost"], r)
        with open(shared, encoding="utf-8") as f:
            ids = {json.loads(x)["id"] for x in f}
        self.assertNotIn("app:gone/Old1.cs#Old1", ids)
        self.assertIn("app:gone/Old2.cs#Old2", ids)
        self.assertTrue(os.path.exists(ghost))
        # Guard: when over 20% of a source's cards would go, none of them do.
        many = [orphan(i) for i in range(10, 10 + len(rows))]
        write(many)
        os.remove(ghost)
        r = self.run_lib("summarize", "import", "--work", work)["orphans"]
        self.assertEqual(r["removed"], 0, r)
        self.assertIn("failed or partial index", r["skipped"]["app"], r)
        with open(shared, encoding="utf-8") as f:
            self.assertEqual(len(f.readlines()), len(rows) + len(many))

    def test_41_concepts_keep_only_known_ids(self):
        work = os.path.join(self.tmp, "work2")
        db = self.db()
        known = db.execute("SELECT id FROM parts WHERE kind IN ('class','table') LIMIT 2").fetchall()
        db.close()
        self.assertEqual(len(known), 2)
        os.makedirs(os.path.join(work, "concepts", "out"))
        with open(os.path.join(work, "concepts", "out", "crossing.md"), "w", encoding="utf-8") as f:
            f.write("# Crossing approval\n\n- slug: crossing\n- aliases: zebra; pedestrian ok\n\n## Summary\n\n"
                    "How a crossing is approved, from the screen to the table.\n\n## Identifiers\n\n"
                    f"- `{known[0][0]}` - the service\n- `{known[1][0]}` - the table\n- `app:made/up.cs#Nope` - invented\n")
        r = self.run_lib("summarize", "concept-import", "--work", work)
        self.assertEqual((r["concepts"], r["ids_dropped"]), (1, 1), r)
        self.assertEqual(r["concepts_attached"]["links"], 2)
        dest = os.path.join(self.ws, "AGENTS", "library", "summaries", "concepts", "crossing.md")
        self.assertNotIn("Nope", open(dest, encoding="utf-8").read())
        s = self.run_lib("search", "pedestrian ok", "--hops", "1", "--format", "json")
        concept = [h for h in s["hits"] if h["kind"] == "concept"]
        self.assertTrue(concept, s["hits"])
        self.assertTrue({known[0][0], known[1][0]} & {x for e in s["linked"] for x in (e["from"], e["to"])})

    # bug run 1b gaps: tables, jobs, API use, fields, callbacks, activities; Resolve and search output ----------

    @unittest.skipUnless(GRAMMARS, "tree-sitter grammars not installed")
    def test_26_table_readers_jobs_api_fields_callbacks(self):
        # A repository's generic call reads the entity; check table shows it through the entity.
        self.assertTrue(self.links("type='reads' AND src LIKE '%SupplierRepository.GetSupplierName%' "
                                   "AND dst LIKE '%Entities/Supplier.cs#%Supplier'"))
        table = self.run_text("check", "table", "supplier")
        self.assertIn("through its entity", table)
        self.assertIn("GetSupplierName", table)
        # A post-deploy script outside any CREATE writes the table, and names a job's cron row.
        self.assertTrue(self.links("src='app:db/PostDeploy/Scripts/fix-supplier.sql' AND dst='hub:table:supplier' "
                                   "AND type='writes'"))
        self.assertTrue(self.links("src='app:db/PostDeploy/Scripts/fix-supplier.sql' AND dst='hub:job:suppliercleanupjob'"))
        # A lambda-registered recurring job: the job hub by class, and the method it runs.
        self.assertTrue(self.links("dst='hub:job:suppliercleanupjob' AND src LIKE '%Program.RegisterJobs%'"))
        self.assertTrue(self.links("type='schedules' AND dst LIKE '%SupplierCleanupJob.CleanSuppliers%'"))
        job = self.run_text("check", "job", "SupplierCleanupJob")
        self.assertIn("RegisterJobs", job)
        # Attributes and framework calls are API hubs; the repository's own methods are not.
        api = {d for _, d, _ in self.links("type='uses-api'")}
        for key in ("hub:api:disable-concurrent-execution", "hub:api:as-split-query", "hub:api:change-tracker.clear"):
            self.assertIn(key, api)
        self.assertNotIn("hub:api:approve-order", api)
        self.assertNotIn("hub:api:write-audit-trail", api)
        # A filter field joins the frontend filter and the backend branch that reads it.
        field = {t for _, _, t in self.links("dst='hub:field:fundingtype'")}
        self.assertEqual({"sets-field", "reads-field"} - field, set())
        # A useCallback inside a component is a part, contained by the component.
        self.assertTrue(self.links("type='contains' AND src LIKE '%OrderFilters.tsx#FilterPanel%' "
                                   "AND dst LIKE '%OrderFilters.tsx#applyFilters%'"))

    def test_27_bpmn_activities_per_option(self):
        db = self.db()
        row = db.execute("SELECT text FROM parts WHERE kind='activity' AND name LIKE 'MGR_COMPLETE%'").fetchone()
        self.assertIsNotNone(row)
        self.assertIn("FinanceUsers", row[0])
        task = db.execute("SELECT text FROM parts WHERE id LIKE '%order-review.bpmn#OrderReview.UserTask_ReviewRefund'"
                          ).fetchone()[0]
        self.assertIn("activities for options the task does not offer: MGR_COMPLETE", task)
        self.assertTrue(self.links("type='uses-template' AND dst='hub:template:refundrejectedfinal'"))
        self.assertTrue(self.links("type='offers' AND dst='hub:option:mgr_reject'"))

    @unittest.skipUnless(GRAMMARS, "tree-sitter grammars not installed")
    def test_28_resolve_who_uses_siblings_data_first(self):
        out_file = os.path.join(self.tmp, "resolve-view.json")
        r = self.run_lib("resolve", "--paths", "app/src/Api/Services/OrderService.cs", "--query", "approve a Order",
                         "--out", out_file)
        self.assertTrue(any("caller" in line and "Approve" in line for line in r["summary"]), r["summary"])
        with open(out_file, encoding="utf-8") as f:
            data = json.load(f)
        keys = list(data)
        self.assertLess(keys.index("who_uses"), keys.index("linked"))
        callers = {(w["role"], w["name"]) for w in data["who_uses"]}
        self.assertIn(("caller", "Approve"), callers)
        self.assertIn(("caller", "ApplyFilters"), callers)
        self.assertTrue(any(s["name"] == "WriteAuditTrail" for s in data["siblings"]), data["siblings"])
        tables = {t["table"]: t for t in data["data"]}
        self.assertIn("orders", tables)
        self.assertTrue(any(u["use"] == "defines" for u in tables["orders"]["users"]))
        # Every walked link is kept and carries its role; inbound ones come before outbound ones.
        roles = [e["role"] for e in data["linked"]]
        self.assertTrue(roles)
        if "outbound" in roles and "who uses this" in roles:
            self.assertLess(roles.index("who uses this"), roles.index("outbound"))
        self.assertIn(data["docs"][0]["match"], ("strong", "weak"))

    def test_29_compact_search_and_near_names(self):
        text = self.run_text("search", "order service approve")
        lines = text.splitlines()
        self.assertTrue(lines[0].startswith(tuple("0123456789")), lines[0])
        self.assertTrue(lines[1].lstrip().startswith("1."), lines[1])
        self.assertIn(" | ", lines[1])
        none = self.run_lib("usages", "OrderServ")
        self.assertEqual(none["files"], 0)
        self.assertIn("OrderService", none["near_names"])

    def test_30_bad_settings_stop_with_json(self):
        bad_ws = os.path.join(self.tmp, "bad")
        os.makedirs(os.path.join(bad_ws, "AGENTS"))
        with open(os.path.join(bad_ws, "AGENTS.md"), "w") as f:
            f.write("# x\n")
        with open(os.path.join(bad_ws, "AGENTS", "settings.json"), "w") as f:
            json.dump({"howtoai-dev": {"library": {"repoz": []}}}, f)
        p = subprocess.run([sys.executable, "-I", "-B", os.path.join(SCRIPTS, "library.py"), "status",
                            "--workspace", bad_ws, "--user-file", self.user], capture_output=True)
        self.assertEqual(p.returncode, 2)
        self.assertIn("unknown key library.repoz", json.loads(p.stdout)["error"])


class Helpers(unittest.TestCase):
    def test_route_key(self):
        rk = common.route_key
        self.assertEqual(rk("${API_URL}/api/order/${id}"), "/order/{}")
        self.assertEqual(rk("api/Order/{id}/approve"), "/order/{}/approve")
        self.assertEqual(rk("/api/order/{everything}"), "/order/{*}")
        self.assertEqual(rk("https://host.example.test/api/x?y=1"), "/x")

    def test_split_words(self):
        self.assertEqual(common.split_words("OrderLineService"), ["order", "line", "service"])
        self.assertEqual(common.split_words("get_HTTPClient2"), ["get", "http", "client", "2"])

    def test_redact_keeps_flags(self):
        text, n = common.redact("password: hunter22 and Secret? yes and token = none and url https://u:pw9@h.test")
        self.assertNotIn("hunter22", text)
        self.assertNotIn("pw9", text)
        self.assertIn("none", text)
        self.assertEqual(n, 2)

    def test_redact_joined_keys_but_not_code(self):
        text, n = common.redact('DATABASE_PASSWORD = "sample-pw-555" and SA_PWD=other-pw-666')
        self.assertNotIn("sample-pw-555", text)
        self.assertNotIn("other-pw-666", text)
        self.assertEqual(n, 2)
        for code in ("let token = data.access_token;", "password=env_vars.super_user",
                     "CancellationToken token = default", "var token = GetToken(user);"):
            self.assertEqual(common.redact(code), (code, 0), code)

    def test_jsonc_settings(self):
        import extract_config
        r = extract_config.extract_appsettings("s", "appsettings.json",
                                               '{\n  // a comment\n  "A": { "B": 1, }, /* x */ "C": "http://x//y"\n}')
        self.assertFalse(r.warnings)
        self.assertIn("A:B", r.parts[0]["text"])

    def test_glob(self):
        self.assertTrue(common.glob_match("bin/x.cs", ["**/bin/**"]))
        self.assertTrue(common.glob_match("a/env/qa.env", ["**/*.env"]))
        self.assertFalse(common.glob_match("src/binder.cs", ["**/bin/**"]))


if __name__ == "__main__":
    unittest.main()
