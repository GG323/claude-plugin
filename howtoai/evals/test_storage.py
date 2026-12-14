"""skill-audit's storage checks and records folder. Run: py -3 -I -B <this file>.

Tool folders keep no state (K1), AGENTS/.gitignore leaves out what is private
(K3), and skill-audit's own records are read from AGENTS/state/skill-audit/ in
the main development workspace that ~/.claude/howtoai/install.json names, or
from --records.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest

HOWTOAI = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(HOWTOAI, "skills", "skill-audit", "scripts")

SKILL = ("---\nname: demo\ndescription: Says hello.\n---\n\n# Demo\n\nSay hello.\n\n"
         "## Feedback\n\nSend changes to `skill-builder`.\n")


def put(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.t = os.path.realpath(tmp.name)
        self.user = os.path.join(self.t, "user")          # the fake home folder
        self.claude = os.path.join(self.t, "claude")      # the audited .claude folder
        self.ws = os.path.join(self.t, "ws")              # the main development workspace
        os.makedirs(self.user)
        self.env = dict(os.environ, USERPROFILE=self.user, HOME=self.user)

    def run_script(self, script, *args, ok=True):
        p = subprocess.run([sys.executable, "-I", "-B", os.path.join(SCRIPTS, script), *args],
                           capture_output=True, text=True, encoding="utf-8", timeout=120, env=self.env)
        if ok and p.returncode != 0:
            raise AssertionError(p.stdout[-500:] + p.stderr[-500:])
        return json.loads(p.stdout) if p.stdout.strip().startswith("{") else p

    def pointer(self):
        put(os.path.join(self.user, ".claude", "howtoai", "install.json"), json.dumps({"workspace": self.ws}))

    def check_md(self, *args):
        return self.run_script("check_md.py", "--root", self.claude, "--no-web", *args)


class StateInToolFolder(Base):
    def test_a_state_folder_in_a_skill_is_k1(self):
        put(os.path.join(self.claude, "skills", "demo", "SKILL.md"), SKILL)
        put(os.path.join(self.claude, "skills", "demo", "state", "log.md"), "# Log\n")
        got = self.check_md()
        self.assertIn("K1", got["checks_run"])
        self.assertEqual([f["file"] for f in got["findings"] if f["check"] == "K1"],
                         [got["root"] + "/skills/demo/state"])

    def test_a_skill_without_state_has_no_k1(self):
        put(os.path.join(self.claude, "skills", "demo", "SKILL.md"), SKILL)
        got = self.check_md()
        self.assertEqual([f for f in got["findings"] if f["check"] == "K1"], [])


class Records(Base):
    def setUp(self):
        super().setUp()
        put(os.path.join(self.claude, "skills", "demo", "SKILL.md"), SKILL)
        put(os.path.join(self.claude, "skills", "other", "SKILL.md"), SKILL.replace("demo", "other"))
        self.exclusions = "# Exclusions\n\n- `~/.claude/skills/other/*` - not mine\n"

    def excluded(self, got):
        return [e for e in got["excluded"] if "/other/" in e]

    def test_without_a_pointer_there_are_no_records(self):
        got = self.check_md()
        self.assertIsNone(got["records"])
        self.assertEqual(got["excluded"], [])

    def test_records_come_from_the_main_workspace(self):
        self.pointer()
        put(os.path.join(self.ws, "AGENTS", "state", "skill-audit", "exclusions.md"),
            self.exclusions.replace("~/.claude", self.claude.replace(os.sep, "/")))
        got = self.check_md()
        self.assertEqual(got["records"], os.path.join(self.ws, "AGENTS", "state", "skill-audit").replace(os.sep, "/"))
        self.assertTrue(self.excluded(got))

    def test_records_flag_wins_over_the_pointer(self):
        self.pointer()
        elsewhere = os.path.join(self.t, "elsewhere")
        put(os.path.join(elsewhere, "exclusions.md"), self.exclusions.replace("~/.claude", self.claude.replace(os.sep, "/")))
        got = self.check_md("--records", elsewhere)
        self.assertEqual(got["records"], elsewhere.replace(os.sep, "/"))
        self.assertTrue(self.excluded(got))

    def test_a_candidate_reads_no_records(self):
        self.pointer()
        cand = os.path.join(self.t, "cand")
        put(os.path.join(cand, "SKILL.md"), SKILL)
        got = self.run_script("check_md.py", "--candidate", cand, "--no-web")
        self.assertIsNone(got["records"])

    def test_find_workspaces_reads_the_same_exclusions(self):
        self.pointer()
        other_temp = os.path.join(self.user, "tmp")  # the test folders sit in the real temp folder, which is skipped first
        os.makedirs(other_temp)
        self.env.update(TEMP=other_temp, TMP=other_temp, TMPDIR=other_temp)
        hist = os.path.join(self.claude, "projects", "p1")
        work = os.path.join(self.t, "work")
        os.makedirs(work)
        put(os.path.join(hist, "s.jsonl"), json.dumps({"cwd": work}) + "\n")
        put(os.path.join(self.ws, "AGENTS", "state", "skill-audit", "exclusions.md"),
            "# Exclusions\n\n- `%s` - not mine\n" % work.replace(os.sep, "/"))
        got = self.run_script("find_workspaces.py", "--global-dir", self.claude)
        self.assertEqual([s["reason"] for s in got["skipped"] if s["path"] == work.replace(os.sep, "/")],
                         ["listed in the exclusions record"])


class RunLog(Base):
    def test_the_first_log_write_creates_the_file(self):
        report = os.path.join(self.t, "report.json")
        put(report, json.dumps({"date": "2026-12-07", "mode": "on request",
                                "targets": [{"id": "global", "name": "Global folder", "kind": "global", "path": "x",
                                             "files": {"audited": 1, "exempt": 0, "excluded": 0}, "not_run": [], "notes": []}],
                                "skipped_targets": [], "findings": [], "recurring": []}))
        log = os.path.join(self.ws, "AGENTS", "state", "skill-audit", "run-log.md")
        p = subprocess.run([sys.executable, "-I", "-B", os.path.join(SCRIPTS, "render_report.py"), "log", report,
                            "--log", log, "--report", "report.html"], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        with open(log, encoding="utf-8") as f:
            rows = [l for l in f.read().splitlines() if l.startswith("| 2026-12-07")]
        self.assertEqual(len(rows), 1)


class Gitignore(Base):
    AGENTS_MD = "# W\n\n## Contents\n\n- [A](#a)\n\n## A\n\nText.\n"

    def git_init(self, folder):
        subprocess.run(["git", "init", "-q", folder], check=True, capture_output=True)

    def audit(self, ignore, template=False, repo="agents", agents_md=True):
        agents = os.path.join(self.ws, "AGENTS")
        os.makedirs(agents, exist_ok=True)
        if agents_md:
            put(os.path.join(self.ws, "AGENTS.md"), self.AGENTS_MD)
        if repo == "agents":
            self.git_init(agents)
        elif repo == "workspace":
            self.git_init(self.ws)
        if ignore is not None:
            put(os.path.join(agents if repo != "workspace" else self.ws, ".gitignore"), ignore)
        if template:
            put(os.path.join(agents, "settings.template.json"), "{}")
        got = self.run_script("check_agents.py", "--workspace", self.ws, "--global-dir", self.claude, "--no-web")
        return got, [f["message"] for f in got["findings"] if f["check"] == "K3"]

    def test_missing_gitignore(self):
        got, k3 = self.audit(None, template=True)
        self.assertIn("K3", got["checks_run"])
        self.assertEqual(len(k3), 2)

    def test_template_needs_settings_json_left_out(self):
        _, k3 = self.audit("state/\n", template=True)
        self.assertEqual(len(k3), 1)
        self.assertIn("settings.json", k3[0])

    def test_good_gitignore(self):
        _, k3 = self.audit("/state/\nsettings.json\n", template=True)
        self.assertEqual(k3, [])

    def test_any_pattern_counts(self):
        _, k3 = self.audit("**/state/\n")
        self.assertEqual(k3, [])

    def test_a_rule_in_the_workspace_repository_counts(self):
        _, k3 = self.audit("AGENTS/state/\nAGENTS/settings.json\n", template=True, repo="workspace")
        self.assertEqual(k3, [])

    def test_no_repository_skips_k3_with_a_reason(self):
        got, k3 = self.audit(None, repo=None)
        if "K3" in got["checks_run"]:
            self.skipTest("the temp folder is inside a Git repository")
        self.assertEqual(k3, [])
        self.assertTrue(any(s.startswith("K3:") for s in got["skipped_checks"]))

    def test_no_agents_folder_skips_k3_with_a_reason(self):
        put(os.path.join(self.ws, "AGENTS.md"), self.AGENTS_MD)
        got = self.run_script("check_agents.py", "--workspace", self.ws, "--global-dir", self.claude, "--no-web")
        self.assertNotIn("K3", got["checks_run"])
        self.assertTrue(any(s.startswith("K3:") for s in got["skipped_checks"]))

    def test_k3_runs_without_agents_md(self):
        got, k3 = self.audit(None, agents_md=False)
        self.assertIsNone(got["agents_md"])
        self.assertEqual((got["checks_run"], len(k3)), (["K3"], 1))


class StatusPaths(Base):
    def test_status_prints_the_state_folder(self):
        p = subprocess.run([sys.executable, "-I", "-B", os.path.join(HOWTOAI, "scripts", "devmode.py"), "status"],
                           capture_output=True, text=True, encoding="utf-8")
        got = json.loads(p.stdout)
        if got.get("paths"):
            self.assertEqual(os.path.basename(got["paths"]["state"]), "state")
            self.assertEqual(os.path.dirname(got["paths"]["state"]), os.path.dirname(got["settings_file"]))


if __name__ == "__main__":
    unittest.main()
