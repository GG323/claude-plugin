"""Where the library reads from: the settings, git repositories (read from objects, never checked out), and
doc folders; and which extractor handles which file."""

import os
import posixpath
import subprocess
import sys

from common import Fail, glob_match

HERE = os.path.dirname(os.path.realpath(__file__))
CORE = os.path.join(os.path.dirname(os.path.dirname(HERE)), "dev-core", "scripts")

CODE_EXT = {".cs": "csharp", ".ts": "typescript", ".tsx": "typescript", ".js": "typescript", ".jsx": "typescript",
            ".py": "python", ".sql": "sql", ".tf": "terraform", ".tfvars": "tfvars", ".bpmn": "bpmn", ".md": "markdown",
            ".yml": "yaml", ".yaml": "yaml", ".json": "json"}


def load_settings(workspace=None, user_file=None):
    """(workspace, library settings) through dev-core, so the schema and its defaults apply."""
    if CORE not in sys.path:
        sys.path.insert(0, CORE)
    try:
        import devcore
    except ImportError as e:
        raise Fail(f"dev-core is missing next to this skill ({CORE}): {e}")
    try:
        ws = os.path.abspath(workspace) if workspace else devcore.find_root(os.getcwd())
        settings, _ = devcore.load_settings(ws, user_file)
    except devcore.Fail as e:
        raise Fail(str(e))
    lib = settings.get("library") or {}
    return ws, lib


def ws_path(ws, rel):
    return os.path.normpath(os.path.join(ws, rel.replace("/", os.sep)))


# git ----------------------------------------------------------------------------------------------

def git(repo, *args, timeout=120, check=True):
    p = subprocess.run(["git", "-C", repo, *args], capture_output=True, timeout=timeout)
    if check and p.returncode != 0:
        raise Fail(f"git {' '.join(args[:3])} in {repo}: {p.stderr.decode('utf-8', 'replace').strip()[:300]}")
    return p.stdout.decode("utf-8", "replace").strip()


def fetch(repo):
    p = subprocess.run(["git", "-C", repo, "fetch", "--quiet", "--prune", "origin"], capture_output=True, timeout=600)
    return p.returncode == 0, p.stderr.decode("utf-8", "replace").strip()[:300]


def resolve_ref(repo, branch):
    """The ref and commit to index; `origin/HEAD` follows the remote's default branch."""
    ref = branch or "origin/HEAD"
    if ref == "origin/HEAD":
        target = git(repo, "symbolic-ref", "--quiet", "refs/remotes/origin/HEAD", check=False)
        if not target:
            raise Fail(f"{repo} has no origin/HEAD; run `git remote set-head origin --auto` there, or set a branch")
        ref = target.replace("refs/remotes/", "")
    commit = git(repo, "rev-parse", "--verify", f"{ref}^{{commit}}")
    return ref, commit


def tree_files(repo, commit):
    """{path: (sha, size)} of regular files in the commit; links and submodules are left out."""
    raw = subprocess.run(["git", "-C", repo, "ls-tree", "-r", "-z", "--long", commit], capture_output=True,
                         timeout=300)
    if raw.returncode != 0:
        raise Fail(f"git ls-tree failed in {repo}")
    files = {}
    for entry in raw.stdout.split(b"\0"):
        if not entry:
            continue
        meta, path = entry.split(b"\t", 1)
        mode, typ, sha, size = meta.split()
        if typ != b"blob" or mode in (b"120000", b"160000"):
            continue
        files[path.decode("utf-8", "replace")] = (sha.decode(), int(size) if size != b"-" else 0)
    return files


class BlobReader:
    """Reads many blobs through one `git cat-file --batch` process."""

    def __init__(self, repo):
        self.p = subprocess.Popen(["git", "-C", repo, "cat-file", "--batch"], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)

    def read(self, sha):
        self.p.stdin.write(sha.encode() + b"\n")
        self.p.stdin.flush()
        header = self.p.stdout.readline().split()
        if len(header) < 3 or header[1] == b"missing":
            return None
        size = int(header[2])
        data = self.p.stdout.read(size)
        self.p.stdout.read(1)
        return data

    def close(self):
        try:
            self.p.stdin.close()
            self.p.wait(timeout=30)
        except Exception:  # noqa: BLE001
            self.p.kill()


def behind(repo, indexed, current):
    if not indexed or not current:
        return None  # never indexed: there is nothing to be behind
    if indexed == current:
        return 0
    out = git(repo, "rev-list", "--count", f"{indexed}..{current}", check=False)
    return int(out) if out.isdigit() else None


# docs folders ---------------------------------------------------------------------------------------

def doc_files(folder):
    found = {}
    for root, dirs, names in os.walk(folder):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for n in names:
            if n.lower().endswith(".md"):
                full = os.path.join(root, n)
                found[os.path.relpath(full, folder).replace(os.sep, "/")] = full
    return found


# which extractor ------------------------------------------------------------------------------------

def kind_of(path, size, settings):
    """The extractor for a file, or None with the reason it is skipped."""
    if glob_match(path, settings.get("exclude") or []):
        return None, "excluded"
    ext = posixpath.splitext(path)[1].lower()
    kind = CODE_EXT.get(ext)
    base = posixpath.basename(path).lower()
    if kind is None:
        return None, "type"
    if size > int(settings.get("max_file_kb") or 512) * 1024:
        return None, "large"
    if kind == "json":
        if base.startswith("ocelot"):
            return "ocelot", None
        if base.startswith("appsettings"):
            return "appsettings", None
        return None, "type"
    if kind == "yaml":
        return "pipeline?", None
    return kind, None


def extract(kind, source, path, text, files):
    import extract_code
    import extract_config
    import extract_docs
    if kind == "csharp":
        return extract_code.extract_csharp(source, path, text)
    if kind == "typescript":
        return extract_code.extract_typescript(source, path, text, files)
    if kind == "python":
        return extract_code.extract_python(source, path, text, files)
    if kind == "sql":
        return extract_code.extract_sql(source, path, text)
    if kind == "tfvars":
        return extract_code.extract_tfvars(source, path, text)
    if kind == "terraform":
        return extract_code.extract_terraform(source, path, text, files)
    if kind == "bpmn":
        return extract_config.extract_bpmn(source, path, text)
    if kind == "ocelot":
        return extract_config.extract_ocelot(source, path, text)
    if kind == "appsettings":
        return extract_config.extract_appsettings(source, path, text)
    if kind == "pipeline?":
        if extract_config.is_pipeline(path, text):
            return extract_config.extract_pipeline(source, path, text, files)
        return None
    if kind == "markdown":
        return extract_docs.extract(source, path, text, files)
    return None
