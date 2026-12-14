"""Find and classify every target a test run could reach. Standard library only.

Usage:
  py -3 -I targets.py classify --workspace <ws> [--user-file <path>] [--environ '<json>']
                               [--ephemeral <host:port or name> ...] [--entry-point <name> ...]

It reads config files only, never a real `.env`, `.env.production`, or other secret store:
  appsettings*.json, *.runsettings, launchSettings.json (environmentVariables only), .env.test,
  .env.testing, .env.example, docker-compose*.yml / compose*.yml, and CI workflow files.
and the process environment (or --environ) for APP_ENV, NODE_ENV, RAILS_ENV, ASPNETCORE_ENVIRONMENT,
DOTNET_ENVIRONMENT, DATABASE_URL, ConnectionStrings__*, AWS_PROFILE, AZURE_CONFIG_DIR, and
GOOGLE_CLOUD_PROJECT.

A target is a URL, a connection string, or a profile. Beside these, and only adding to them, a value
that holds a deny marker is a target whatever its key (also in a variable of the process environment),
and so is the value of a host-like key (Host, Server, HostName, Endpoint, DB_HOST, ...). An allow host
item or --ephemeral may name such a value whole. For these targets only an appsettings test file overrides,
and only its own folder's appsettings.

Each target gets a class, by evidence, in this order (first match wins):
  production  - a deny marker from the settings appears in it, or an environment variable names a
                production environment (production, prod, live, staging)
  allow kind  - an item of environments.allow matches its host, database, profile, or env
                (local, dev, test, remote-test)
  ephemeral   - its host:port or name was passed with --ephemeral (a container this run created)
  local       - an in-memory or file database (SQLite, LocalDB file); no network involved
  unknown     - anything else, including localhost not on the allow list (hint given). An unknown
                target is noted in the run report; it does not stop the run.

Scope says whether a test run loads the file: test (test settings, .env.test, .runsettings, files
under a test folder), base (appsettings.json and other shared config, compose, launch settings),
other-env (files for production, prod, staging, or live), example (.env.example), ci (CI files).
A base key that a test-scope file of the same project overrides is marked used: false.

Which files the run loads (--entry-point, each a name from testing.entry_points; may repeat):
  dotnet test <.sln, .slnx, project file, or nothing>: the test projects in it (Microsoft.NET.Test.Sdk,
                IsTestProject true, or MSTest.Sdk) and every project they reference, directly or not.
                A config file is loaded when its nearest folder with a project file is one of those
                projects, or when no project folder holds it and it sits in the solution's own folder.
  any other command: the files under the entry point's cwd; with no cwd, the whole workspace.
  a dotnet test target it cannot resolve: the whole workspace, with a note.
Without --entry-point every file counts as loaded. Files no entry point loads, and their targets and
markers, decide nothing: they are left out and counted under "not_loaded". The process environment
always counts. Paths matching
testing.exempt_globs (default _sandbox/**: scratch and test-harness copies) are never read.

Verdict: "refused" when a used target in scope test or base is production, or a test-scope or base
file the run loads, or the environment, names a production environment; else "ok". Unknown used
targets and loaded files it could not check go to "notes", which the run report lists.
Values are never printed: only the key, host, port, database, and profile names.

Files it may not read (real .env files) and files it cannot read or parse are listed under "skipped"
with the reason.

Prints one JSON object: {"ok", "verdict", "reasons", "notes", "entry_points", "not_loaded", "targets",
"markers", "files", "skipped", "checks"}.
"""

import argparse
import fnmatch
import importlib.util
import json
import os
import re
import shlex
import sys
from urllib.parse import urlsplit

HERE = os.path.dirname(os.path.abspath(__file__))
DEVCORE = os.path.join(HERE, "..", "..", "dev-core", "scripts", "devcore.py")

SKIP_DIRS = {".git", "bin", "obj", "node_modules", ".venv", "venv", "__pycache__", "dist", "build",
             ".vs", ".idea", "dev-plans"}
CONFIG_GLOBS = ["appsettings*.json", "*.runsettings", "launchSettings.json", ".env.test", ".env.testing",
                ".env.example", "docker-compose*.yml", "docker-compose*.yaml", "compose*.yml", "compose*.yaml"]
CI_GLOBS = [".github/workflows/*.yml", ".github/workflows/*.yaml", "azure-pipelines.yml", ".gitlab-ci.yml"]
NEVER_READ = re.compile(r"^\.env(\.(local|production|prod|staging|live|development))?$", re.I)
PROD_ENV = re.compile(r"^(production|prod|live|staging)$", re.I)
OTHER_ENV = re.compile(r"[._-](production|prod|staging|live)[._-]", re.I)
TEST_NAME = re.compile(r"(^|[._-])(test|tests|testing)([._-]|$)", re.I)
ENV_NAMES = ["APP_ENV", "NODE_ENV", "RAILS_ENV", "ASPNETCORE_ENVIRONMENT", "DOTNET_ENVIRONMENT"]
TARGET_ENV = re.compile(r"^(DATABASE_URL|REDIS_URL|AMQP_URL|ConnectionStrings__.+|AWS_PROFILE|AZURE_CONFIG_DIR|GOOGLE_CLOUD_PROJECT)$")
LOOPBACK = {"localhost", "127.0.0.1", "::1", "[::1]", "host.docker.internal"}
KV_HOST = re.compile(r"(?:^|;)\s*(?:host|server|data source|address|addr|hostname)\s*=\s*([^;]+)", re.I)
KV_DB = re.compile(r"(?:^|;)\s*(?:database|initial catalog|dbname)\s*=\s*([^;]+)", re.I)
SCHEME_KIND = {"postgres": "database", "postgresql": "database", "mysql": "database", "mariadb": "database",
               "sqlserver": "database", "mssql": "database", "mongodb": "database", "mongodb+srv": "database",
               "redis": "cache", "rediss": "cache", "amqp": "queue", "amqps": "queue", "sb": "queue",
               "kafka": "queue", "nats": "queue", "http": "api", "https": "api", "ws": "api", "wss": "api",
               "ssh": "server", "sftp": "server", "ftp": "server", "smtp": "api"}
HOST_WORDS = {"host", "hosts", "hostname", "server", "servers", "servername", "endpoint", "endpoints", "addr",
              "address", "addresses", "hostaddress", "dbhost", "pghost", "smtphost", "mailhost", "redishost"}
HOST_VALUE = re.compile(r"^(?:tcp:)?(\[[0-9a-f:.]{2,45}\]|[a-z0-9_](?:[a-z0-9_.-]{0,251}[a-z0-9_])?)"
                        r"(?:,(\d{1,5})|:(\d{1,5})(?:/\d+)?|\\[\w$-]+)?$", re.I)
NOT_A_HOST = {"true", "false", "none", "null", "on", "off", "yes", "no", "enabled", "disabled", "kestrel", "iis",
              "0.0.0.0", "::", "[::]", "*", "+", "[]", "{}", "|", ">"}
LINE_PAIR = re.compile(r"^(?:-\s{0,20})?[\"']?(?:export\s{1,20})?([A-Za-z_][\w.]{0,120})[\"']?\s{0,20}[=:](.*)$")
XML_PAIRS = (re.compile(r"<([A-Za-z_][\w.]{0,120})(?:\s[^<>]{0,400})?>([^<]*)</\1>"),
             re.compile(r"<\w{1,40}\s{1,20}name=\"([^\"<]{1,120})\"\s{1,20}value=\"([^\"<]*)\"", re.I))
COMPOSE_OWN_NAMES = {"hostname", "extra_hosts", "ipv4_address", "ipv6_address", "mac_address"}
SHELL_VARIABLES = {"_", "path", "pwd", "oldpwd", "cd", "cwd", "init_cwd", "psmodulepath", "pythonpath", "virtual_env"}
PROJECT_EXT = (".csproj", ".fsproj", ".vbproj")
DOTNET_TEST = re.compile(r"^\s*dotnet(?:\.exe)?\s+test\b(.*)$", re.I)
TEST_PROJECT = re.compile(r"Microsoft\.NET\.Test\.Sdk|<IsTestProject>\s*true\s*</IsTestProject>|Sdk=\"MSTest\.Sdk", re.I)
PROJECT_REF = re.compile(r"<ProjectReference\s+Include=\"([^\"]+)\"", re.I)
SLN_PROJECT = re.compile(r'^Project\("\{[^}]*\}"\)\s*=\s*"[^"]*",\s*"([^"]+)"', re.M)
SLNX_PROJECT = re.compile(r'<Project\s+Path="([^"]+)"', re.I)
SKIP_KEYS = re.compile(r"(^\$schema$|applicationUrl|launchUrl|^Logging|^Serilog|Url$.*docs|homepage)", re.I)


def strip_jsonc(text):
    """JSON with comments (// and /* */, outside strings) and trailing commas, as .NET's configuration reads it."""
    out, i, n, in_str = [], 0, len(text), False
    while i < n:
        c = text[i]
        if in_str:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 1
            elif c == '"':
                in_str = False
        elif c == '"':
            in_str = True
            out.append(c)
        elif text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
            continue
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        else:
            out.append(c)
        i += 1
    return re.sub(r",(\s*[}\]])", r"\1", "".join(out))


class Fail(Exception):
    pass


def out(obj, code=0):
    print(json.dumps(obj, indent=1))  # ASCII, because a path can fall outside the console's code page
    sys.exit(code)


def load_devcore():
    sys.dont_write_bytecode = True  # no __pycache__ in the plugin's dev-core folder, even without -B
    spec = importlib.util.spec_from_file_location("devcore", os.path.abspath(DEVCORE))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def exempt(rel, globs):
    """True for a path (file, or folder with a trailing slash) under testing.exempt_globs."""
    return any(fnmatch.fnmatch(rel, g) or fnmatch.fnmatch(rel + "x", g) for g in globs)


def walk_files(ws, exempt_globs=()):
    for root, dirs, files in os.walk(ws):
        here = os.path.relpath(root, ws).replace("\\", "/")
        here = "" if here == "." else here + "/"
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not (root == ws and d.lower() == "agents")
                   and not exempt(here + d + "/", exempt_globs)]
        for f in files:
            if not exempt(here + f, exempt_globs):
                yield here + f, f


def scope_of(rel, name, test_globs):
    low = name.lower()
    if rel.startswith(".github/") or name in ("azure-pipelines.yml", ".gitlab-ci.yml"):
        return "ci"
    if low == ".env.example":
        return "example"
    if OTHER_ENV.search("." + low.replace("appsettings", "") + "."):
        return "other-env"
    if low in (".env.test", ".env.testing") or low.endswith(".runsettings") or TEST_NAME.search(low.rsplit(".", 1)[0]):
        return "test"
    if any(fnmatch.fnmatch(rel, g) for g in test_globs):
        return "test"
    return "base"


def flatten_json(node, prefix=""):
    if isinstance(node, dict):
        for k, v in node.items():
            yield from flatten_json(v, f"{prefix}:{k}" if prefix else str(k))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from flatten_json(v, f"{prefix}:{i}")
    elif isinstance(node, str):
        yield prefix, node


def line_of(text, needle):
    i = text.find(needle)
    return text.count("\n", 0, i) + 1 if i >= 0 else 0


def parse_value(key, value):
    """Return a target dict (without class) or None when the value is not a target."""
    v = value.strip().strip('"').strip("'")
    if not v or SKIP_KEYS.search(key):
        return None
    m = re.match(r"^([a-z][a-z0-9+.-]*)://", v, re.I)
    if m:
        scheme = m.group(1).lower()
        if scheme not in SCHEME_KIND:
            return None
        try:
            u = urlsplit(v)
            host, port = (u.hostname or ""), u.port
        except ValueError:
            return None
        if not host:
            return None
        db = u.path.strip("/").split("/")[0] if SCHEME_KIND[scheme] == "database" else ""
        return {"kind": SCHEME_KIND[scheme], "host": host.lower(), "port": port, "database": db or None}
    if re.search(r"(^|;)\s*(data source|server|host)\s*=", v, re.I) and ";" in v + ";":
        hm, dm = KV_HOST.search(v), KV_DB.search(v)
        host = hm.group(1).strip() if hm else ""
        db = dm.group(1).strip() if dm else None
        low = host.lower()
        if low in (":memory:",) or "mode=memory" in v.lower() or re.search(r"\.(db|sqlite3?|mdf)$", low):
            return {"kind": "database", "host": None, "port": None, "database": db, "db_file": host}
        port = None
        if "," in host:
            host, p = host.split(",", 1)
            port = int(p) if p.strip().isdigit() else None
        elif re.match(r"^[^:\\]+:\d+$", host):
            host, p = host.rsplit(":", 1)
            port = int(p)
        host = re.sub(r"^tcp:", "", host.strip(), flags=re.I).lower()
        if host.startswith("(localdb)"):
            return {"kind": "database", "host": None, "port": None, "database": db, "db_file": host}
        return {"kind": "database", "host": host, "port": port, "database": db}
    if re.search(r"profile$", key, re.I) or key.upper() == "AWS_PROFILE":
        return {"kind": "cloud", "host": None, "port": None, "database": None, "profile": v}
    return None


def scan_text_pairs(text):
    """KEY=VALUE and KEY: VALUE lines (env files, compose, CI)."""
    for m in re.finditer(r"^\s*-?\s*([A-Za-z_][A-Za-z0-9_.:]*)\s*[=:]\s*(.+?)\s*$", text, re.M):
        yield m.group(1), m.group(2)


def find_targets(ws, test_globs, exempt_globs=()):
    targets, files, markers, skipped, configs, project_dirs = [], [], [], [], [], set()
    for rel, name in walk_files(ws, exempt_globs):
        if name.lower().endswith(PROJECT_EXT):
            project_dirs.add(os.path.dirname(rel))
            continue
        if NEVER_READ.match(name):
            skipped.append({"file": rel, "reason": "secret store, never read"})
            continue
        is_cfg = any(fnmatch.fnmatch(name, g) for g in CONFIG_GLOBS)
        is_ci = any(fnmatch.fnmatch(rel, g) or fnmatch.fnmatch(rel, "*/" + g) for g in CI_GLOBS)
        if not (is_cfg or is_ci):
            continue
        try:
            with open(os.path.join(ws, rel), encoding="utf-8-sig") as f:
                text = f.read()
        except (OSError, UnicodeDecodeError) as e:
            scope = scope_of(rel, name, test_globs)
            skipped.append({"file": rel, "scope": scope, "reason": f"unreadable: {type(e).__name__}"})
            continue
        scope = scope_of(rel, name, test_globs)
        files.append({"file": rel, "scope": scope})
        pairs, data = [], None
        if name.lower().endswith(".json"):
            try:
                data = json.loads(text)
            except ValueError:
                try:  # .NET reads appsettings files with comments and trailing commas
                    data = json.loads(strip_jsonc(text))
                except ValueError:
                    data = None
            if data is None:
                skipped.append({"file": rel, "scope": scope, "reason": "not valid JSON; values not checked"})
            if name == "launchSettings.json" and isinstance(data, dict):
                for prof in (data.get("profiles") or {}).values():
                    for k, v in ((prof or {}).get("environmentVariables") or {}).items():
                        pairs.append((k, str(v)))
            elif data is not None:
                pairs = list(flatten_json(data))
        else:
            pairs = list(scan_text_pairs(text))
        configs.append({"file": rel, "name": name, "scope": scope, "text": text, "data": data})
        for key, value in pairs:
            short = key.split(":")[-1]
            if short in ENV_NAMES and PROD_ENV.match(value.strip().strip('"\'')):
                markers.append({"file": rel, "line": line_of(text, short), "key": short, "scope": scope,
                                "reason": f"{short} names a production environment"})
                continue
            t = parse_value(key, value)
            if t:
                t.update({"file": rel, "line": line_of(text, value.strip()), "key": key, "scope": scope,
                          "_raw": value})
                targets.append(t)
    return targets, files, markers, skipped, configs, project_dirs


def project_of(rel):
    return os.path.dirname(rel)


def mark_overrides(targets):
    test_keys = {(project_of(t["file"]), t["key"]) for t in targets if t["scope"] == "test"}
    for t in targets:
        t["used"] = not (t["scope"] == "base" and (project_of(t["file"]), t["key"]) in test_keys)
        if t["scope"] in ("other-env", "example", "ci"):
            t["used"] = False


def path_key(path):
    """A workspace-relative path as a comparison key: Windows paths ignore case."""
    return path.lower() if os.name == "nt" else path


def read_text(path):
    try:
        with open(path, encoding="utf-8-sig") as f:
            return f.read()
    except (OSError, UnicodeDecodeError):
        return None


def norm_rel(ws, path):
    """The path relative to the workspace with forward slashes, or None when it lies outside it."""
    rel = os.path.relpath(os.path.normpath(path), ws).replace("\\", "/")
    if rel == ".." or rel.startswith("../"):
        return None
    return "" if rel == "." else rel


def dotnet_target(ws, cwd, args):
    """The solution or project file `dotnet test` runs: the first argument naming one, else the only
    one in the working folder. Returns (workspace-relative path or None, reason when None)."""
    try:
        words = shlex.split(args, posix=True)
    except ValueError:
        return None, "its arguments could not be read"
    folder = os.path.join(ws, cwd)
    kinds = (".sln", ".slnx") + PROJECT_EXT
    for word in words:
        if not word.startswith("-") and word.lower().endswith(kinds):
            path = os.path.join(folder, word)
            rel = norm_rel(ws, path)
            if rel is None or not os.path.isfile(path):
                return None, f"{word} was not found"
            return rel, None
    try:
        names = [n for n in os.listdir(folder) if n.lower().endswith(kinds)]
    except OSError:
        return None, f"the folder {cwd or '.'} was not found"
    if len(names) != 1:
        return None, f"{len(names)} solution or project files in {cwd or '.'}"
    return norm_rel(ws, os.path.join(folder, names[0])), None


def solution_projects(ws, rel):
    """The project files a solution lists (or the project itself), workspace-relative, that exist."""
    if rel.lower().endswith(PROJECT_EXT):
        return [rel]
    text = read_text(os.path.join(ws, rel)) or ""
    base = os.path.dirname(os.path.join(ws, rel))
    found = (SLNX_PROJECT if rel.lower().endswith(".slnx") else SLN_PROJECT).findall(text)
    paths = [norm_rel(ws, os.path.join(base, p.replace("\\", "/"))) for p in found if p.lower().endswith(PROJECT_EXT)]
    return [p for p in paths if p is not None and os.path.isfile(os.path.join(ws, p))]


def referenced_closure(ws, projects):
    """The projects and every project they reference through ProjectReference, directly or not."""
    seen, todo = {}, list(projects)
    while todo:
        rel = todo.pop()
        if path_key(rel) in seen:
            continue
        seen[path_key(rel)] = rel
        base = os.path.dirname(os.path.join(ws, rel))
        for include in PROJECT_REF.findall(read_text(os.path.join(ws, rel)) or ""):
            if "$(" in include:
                continue
            ref = norm_rel(ws, os.path.join(base, include.replace("\\", "/")))
            if ref is not None and os.path.isfile(os.path.join(ws, ref)):
                todo.append(ref)
    return list(seen.values())


def entry_scopes(ws, settings, names):
    """For each named entry point, which files its test run loads (see the module docstring)."""
    configured = {e.get("name"): e for e in settings.get("testing", {}).get("entry_points", []) if isinstance(e, dict)}
    scopes = []
    for name in names:
        ep = configured.get(name)
        if ep is None:
            known = ", ".join(sorted(str(n) for n in configured)) or "none configured"
            raise Fail(f"entry point {name!r} is not in testing.entry_points ({known})")
        cwd = norm_rel(ws, os.path.join(ws, ep.get("cwd") or ""))
        if cwd is None:
            raise Fail(f"entry point {name!r} has a cwd outside the workspace")
        m = DOTNET_TEST.match(ep.get("command") or "")
        if not m:
            scopes.append({"name": name, "scope": "folder" if cwd else "workspace", "root": cwd})
            continue
        target, why = dotnet_target(ws, cwd, m.group(1))
        if target is None:
            scopes.append({"name": name, "scope": "workspace", "root": "",
                           "note": f"dotnet test target not resolved ({why}); every file counts as loaded"})
            continue
        tests = [p for p in solution_projects(ws, target) if TEST_PROJECT.search(read_text(os.path.join(ws, p)) or "")]
        loaded = referenced_closure(ws, tests)
        scopes.append({"name": name, "scope": "dotnet", "root": os.path.dirname(target), "target": target,
                       "test_projects": len(tests), "projects": len(loaded),
                       "_dirs": {path_key(os.path.dirname(p)) for p in loaded}})
    return scopes


def loaded_by(rel, scopes, project_dirs):
    """True when an entry point's test run loads this config file; every file without --entry-point."""
    if not scopes or rel == "environment":
        return True
    folder = os.path.dirname(rel)
    nearest, d = None, folder
    while True:
        if path_key(d) in project_dirs:
            nearest = path_key(d)
            break
        if not d:
            break
        d = os.path.dirname(d)
    for s in scopes:
        if s["scope"] == "workspace":
            return True
        if s["scope"] == "folder" and rel.startswith(s["root"] + "/"):
            return True
        if s["scope"] == "dotnet" and ((nearest is not None and nearest in s["_dirs"])
                                       or (nearest is None and path_key(folder) == path_key(s["root"]))):
            return True
    return False


def host_key(key):
    """True when the key's last word says it holds a host: Host, DB_HOST, RedisAddr, BootstrapServers."""
    short = next((part for part in reversed(key.split(":")) if not part.isdigit()), "")
    words = [word.lower() for word in re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+", short)]
    if not words or "allowed" in words:
        return False
    return words[-1] in HOST_WORDS or words[-2:] in (["host", "name"], ["server", "name"])


def host_targets(key, value):
    """The hosts in a host-like key's value. A host is named only when the whole value is hosts, so
    a password in it is never printed; any other value is one target without a host, which asks."""
    v = re.sub(r"\s#.*$", "", value.strip()).strip(" \"',;")
    whole = v.lower()  # what an allow host item or --ephemeral can name; never printed
    default = re.match(r"^\$\{\w+:?-([^{}$]+)\}(:\d{1,5})?$", v)
    if default:
        v = default.group(1) + (default.group(2) or "")
    if not v or v.lower() in NOT_A_HOST or v.isdigit():
        return []
    if v.startswith(("/", "./", "../", "~/")) and not v.startswith("//"):
        return []  # a path
    address = re.search(r"addr(ess(es)?)?$", key, re.I)
    if " " in v and not re.search(r"[:;=]" if address else r"[.:@,;=]", v):
        return []  # a sentence, or a street address
    if "@" in v and "://" not in v and address:
        return []  # an email address
    unnamed = [{"kind": "server", "host": None, "port": None, "database": None, "_whole": whole}]
    if re.match(r"^\(localdb\)\\[\w.$-]+$", v, re.I):
        return [{"kind": "database", "host": None, "port": None, "database": None, "db_file": "(localdb)"}]
    if re.match(r"^(\.|\(local\))(\\[\w$-]+)?$", v, re.I) or v == "::1":
        host = "::1" if v == "::1" else "localhost"
        return [{"kind": "server", "host": host, "port": None, "database": None, "_whole": whole}]
    if "://" in v:
        if "," in v or ";" in v:
            return unnamed
        try:
            url = urlsplit(v)
            hosts = [(url.hostname or "", url.port)]
        except ValueError:
            return unnamed
        if not HOST_VALUE.match(hosts[0][0]) or "@" in url.path + url.query + url.fragment:
            return unnamed
    else:
        hosts, parts = [], [v] if re.search(r",\d{1,5}$", v) else re.split(r"[,;]\s*", v)
        for part in parts:
            m = HOST_VALUE.match(part)
            if not m:
                return unnamed
            host, port = m.group(1).lower(), m.group(2) or m.group(3)
            named = "." in host or host in LOOPBACK
            if len(parts) > 1 and (not named or (";" in v and not port and host not in LOOPBACK)):
                return unnamed  # a bare word in a list, or a part of a ; list, can be a password
            hosts.append((host, int(port) if port and named else None))
    named = [{"kind": "server", "host": host.lower(), "port": port, "database": None}
             for host, port in hosts if host.lower() not in NOT_A_HOST]
    for target in named:
        target["_whole"] = whole
    return named


def json_scalars(node, prefix=""):
    if isinstance(node, dict):
        for k, v in node.items():
            yield from json_scalars(v, f"{prefix}:{k}" if prefix else str(k))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from json_scalars(v, f"{prefix}:{i}")
    elif node is not None:
        yield prefix, node


def without_xml_comments(text):
    kept, at = [], 0
    while True:
        start = text.find("<!--", at)
        end = text.find("-->", start + 4) if start >= 0 else -1
        if end < 0:
            return "".join(kept) + text[at:]
        kept += [text[at:start], "\n" * text.count("\n", start, end)]
        at = end + 3


def plain_values_below(rows, i):
    """The plain values directly under a YAML `key:`; none when anything there is a mapping or a pair."""
    line, found = rows[i][1], []
    indent = len(line) - len(line.lstrip())
    for j in range(i + 1, len(rows)):
        number, below, bare = rows[j]
        deeper = len(below) - len(below.lstrip())
        item = bare.startswith("- ")
        if deeper < indent or (deeper == indent and not item):
            break
        value = bare[2:].strip() if item else bare
        if re.match(r"^([\"']?[\w.<-]+[\"']?\s*:(\s|$)|[\"']?\w+=)", value):
            return []
        value = re.sub(r"\s#.*$", "", value).strip(" \"'")
        if value:
            found.append((value, number))
    return found


def config_values(name, text, data):
    """Two lists of (key, value, line): every value, for the deny markers, and the host-like keys' values."""
    values, hosts = [], []
    low = name.lower()
    if data is not None:
        for key, v in json_scalars(data):
            if ":environmentVariables:" in key:
                key = key.rsplit(":", 1)[-1]
            if isinstance(v, bool):
                continue
            values.append((key, str(v), None))
            if isinstance(v, str) and not SKIP_KEYS.search(key) and host_key(key):
                hosts.append((key, v, None))
        return values, hosts
    xml, yml = low.endswith(".runsettings"), low.endswith((".yml", ".yaml"))
    comment = ("#", "//") if low.endswith(".json") else ("#",)
    body = without_xml_comments(text) if xml else text
    rows = [(n, line, line.strip()) for n, line in enumerate(body.split("\n"), 1)]
    rows = [row for row in rows if row[2] and not row[2].startswith(comment)]
    for i, (number, line, bare) in enumerate(rows):
        # The key is never taken from a denied line: the first word of one can itself be a secret.
        values.append((f"line {number}", bare, number))
        m = LINE_PAIR.match(bare)
        if not m or SKIP_KEYS.search(m.group(1)) or not host_key(m.group(1)):
            continue
        key, value = m.group(1), m.group(2).strip()
        if yml and key in COMPOSE_OWN_NAMES:
            continue
        if value and not value.startswith("#"):
            hosts.append((key, value, number))
        elif yml and not bare.startswith("-") and re.match(r"^[\"']?[\w.]+[\"']?\s*:", bare):
            below = plain_values_below(rows, i)
            if below:
                # joined, so the rule for lists decides what may be named
                hosts.append((key, ",".join(v for v, _ in below), below[0][1]))
    if xml:
        for pattern in XML_PAIRS:
            at, number = 0, 1
            for m in pattern.finditer(body):
                number += body.count("\n", at, m.start())
                at = m.start()
                if host_key(m.group(1)):
                    hosts.append((m.group(1), m.group(2), number))
    return values, hosts


def extra_targets(configs, known, deny, variables):
    """Targets parse_value cannot see: a value holding a deny marker, whatever its key, and a host in a
    host-like key. They only add: they never switch off a target parse_value found. An appsettings
    test file overrides the same key of its own folder's appsettings here, and nothing else does."""
    marks = [m.lower() for m in deny if m]
    denied = lambda value: any(m in value.lower() for m in marks)
    appsettings = lambda c: c["data"] is not None and c["name"].lower().startswith("appsettings")
    overridden = {(project_of(c["file"]), key) for c in configs if c["scope"] == "test" and appsettings(c)
                  for key, _ in json_scalars(c["data"])}
    seen = {(t["file"], t["key"], t.get("_raw")) for t in known}
    found = []
    for c in configs:
        values, hosts = config_values(c["name"], c["text"], c["data"])
        rows = [(key, v, n, [{"kind": "value"}]) for key, v, n in values if denied(v)]
        rows += [(key, v, n, host_targets(key, v)) for key, v, n in hosts if not denied(v)]
        for key, value, number, targets in rows:
            if (c["file"], key, value) in seen:
                continue
            used = c["scope"] in ("test", "base") and not (
                c["scope"] == "base" and appsettings(c) and (project_of(c["file"]), key) in overridden)
            for t in targets:
                t.update({"file": c["file"], "line": number or line_of(c["text"], value.strip()), "key": key,
                          "scope": c["scope"], "used": used, "_raw": value})
                found.append(t)
    named = {t["key"] for t in known if t["file"] == "environment"}
    for key, value in variables.items():
        if key not in named and key.lower() not in SHELL_VARIABLES and denied(value):
            found.append({"kind": "value", "file": "environment", "line": 0, "key": key, "scope": "test",
                          "used": True, "_raw": value})
    return found


def classify_one(t, allow, deny, ephemeral, environ):
    raw = (t.pop("_raw", "") or "").lower()
    whole = t.pop("_whole", None)
    probe = " ".join(str(x) for x in (raw, t.get("host"), t.get("database"), t.get("profile")) if x).lower()
    for m in deny:
        if m and m.lower() in probe:
            return "production", f"matches deny marker {m!r}"
    for item in allow:
        match = item.get("match") or {}
        for k, val in match.items():
            val = str(val).lower()
            if k == "host" and ((t.get("host") and t["host"] == val) or (whole and whole == val)):
                return item.get("kind", "local"), f"allow list: {item.get('name', 'unnamed item')} (host)"
            if k == "database" and t.get("database") and t["database"].lower() == val:
                return item.get("kind", "local"), f"allow list: {item.get('name', val)} (database)"
            if k == "profile" and t.get("profile") and t["profile"].lower() == val:
                return item.get("kind", "local"), f"allow list: {item.get('name', val)} (profile)"
            if k == "env" and "=" in val:
                name, want = val.split("=", 1)
                got = {kk.lower(): vv for kk, vv in environ.items()}.get(name.strip())
                if got is not None and got.lower() == want.strip():
                    return item.get("kind", "local"), f"allow list: {item.get('name', val)} (env)"
    hp = f"{t.get('host')}:{t.get('port')}" if t.get("host") else None
    for e in ephemeral:
        e = e.lower()
        if whole and e == whole and e not in LOOPBACK:
            return "ephemeral", "created by this run"
        if hp and (e == hp or (t.get("port") and e.endswith(f":{t['port']}") and t["host"] in LOOPBACK)):
            return "ephemeral", "created by this run"
        if t.get("host") and e == t["host"] and e not in LOOPBACK:
            return "ephemeral", "created by this run"
    if t.get("db_file"):
        return "local", "in-memory or file database"
    if t.get("host") in LOOPBACK:
        return "unknown", "loopback host not on the allow list; add it if it is a local service"
    if whole and not t.get("host"):
        return "unknown", "not on the allow list; a host item equal to the whole value allows it"
    return "unknown", "not on the allow list"


def classify(ws, user_file, environ, ephemeral, variables, entry_points=()):
    dc = load_devcore()
    try:
        settings, _ = dc.load_settings(ws, user_file)
    except dc.Fail as e:
        raise Fail(str(e))
    env = settings.get("environments", {})
    allow, deny = env.get("allow", []), env.get("deny", [])
    bad = [x for x in allow if not isinstance(x, dict) or not isinstance(x.get("match"), dict)]
    if bad:
        raise Fail('environments.allow must hold objects like {"name": "loopback", "kind": "local", '
                   '"match": {"host": "localhost"}} (one match key: host, database, profile, or env); '
                   f"{len(bad)} item(s) are in another form, such as {json.dumps(bad[0])}. Fix the settings, then run again")
    testing = settings.get("testing", {})
    test_globs = testing.get("test_globs", [])
    exempt_globs = testing.get("exempt_globs", ["_sandbox/**"])
    targets, files, markers, skipped, configs, project_dirs = find_targets(ws, test_globs, exempt_globs)
    scopes = entry_scopes(ws, settings, entry_points)
    project_keys = {path_key(d) for d in project_dirs}
    loaded = {}
    is_loaded = lambda rel: loaded.setdefault(rel, loaded_by(rel, scopes, project_keys))
    for k, v in environ.items():
        if k in ENV_NAMES and PROD_ENV.match(v or ""):
            markers.append({"file": "environment", "line": 0, "key": k, "scope": "test",
                            "reason": f"{k} names a production environment"})
        elif TARGET_ENV.match(k):
            t = parse_value(k, v) or ({"kind": "cloud", "host": None, "port": None, "database": None,
                                       "profile": v} if k in ("AWS_PROFILE", "GOOGLE_CLOUD_PROJECT") else None)
            if t:
                t.update({"file": "environment", "line": 0, "key": k, "scope": "test", "_raw": v})
                targets.append(t)
    mark_overrides(targets)
    targets += extra_targets(configs, targets, deny, variables)
    for t in targets:
        t["class"], t["why"] = classify_one(t, allow, deny, ephemeral, environ)
        for k in [k for k, v in t.items() if v is None]:
            del t[k]
    # Files no entry point loads decide nothing: they are counted, not listed.
    not_loaded = {"files": sum(1 for f in files if not is_loaded(f["file"])),
                  "targets": sum(1 for t in targets if not is_loaded(t["file"]))}
    files = [f for f in files if is_loaded(f["file"])]
    targets = [t for t in targets if is_loaded(t["file"])]
    markers = [m for m in markers if is_loaded(m["file"])]
    skipped = [s for s in skipped if is_loaded(s["file"])]
    reasons, notes, verdict = [], [s["note"] for s in scopes if s.get("note")], "ok"
    for m in markers:
        if m["scope"] in ("test", "base"):
            reasons.append(f"{m['file']}:{m['line']} {m['reason']}")
            verdict = "refused"
    for s in skipped:
        if s.get("scope") in ("test", "base"):
            notes.append(f"{s['file']} could not be checked ({s['reason']})")
    for t in targets:
        if not t["used"] or t["scope"] not in ("test", "base"):
            continue
        where = f"{t['file']}:{t['line']} {t['key']}"
        if t["class"] == "production":
            reasons.append(f"{where} is production ({t['why']})")
            verdict = "refused"
        elif t["class"] == "unknown":
            notes.append(f"{where} is unknown ({t['why']})")
    entry = [{k: v for k, v in s.items() if not k.startswith("_")} for s in scopes]
    return {"ok": True, "verdict": verdict, "reasons": reasons, "notes": notes, "entry_points": entry,
            "not_loaded": not_loaded, "targets": targets, "markers": markers, "files": files, "skipped": skipped,
            "checks": ["deny markers", "host-like keys", "allow list (host, database, profile, env)", "run-created containers",
                       "file and in-memory databases", "production environment names in files and the environment",
                       "test-scope overrides of base keys", "files the entry points load", "exempt folders skipped"]}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Classify the targets a test run could reach.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("classify")
    c.add_argument("--workspace", required=True)
    c.add_argument("--user-file")
    c.add_argument("--environ", help="JSON object used instead of the process environment")
    c.add_argument("--ephemeral", nargs="*", default=[])
    c.add_argument("--entry-point", action="append", default=[], dest="entry_points",
                   help="a testing.entry_points name whose test run is classified; may repeat")
    a = ap.parse_args(argv)
    try:
        ws = os.path.abspath(a.workspace)
        if not os.path.isdir(ws):
            raise Fail(f"workspace not found: {ws}")
        environ = json.loads(a.environ) if a.environ else dict(os.environ)
        if not isinstance(environ, dict):
            raise Fail("--environ must be a JSON object")
        variables = {k: str(v) for k, v in environ.items()}
        environ = {k: v for k, v in variables.items() if k in ENV_NAMES or TARGET_ENV.match(k)}
        out(classify(ws, a.user_file, environ, a.ephemeral, variables, a.entry_points))
    except (Fail, ValueError) as e:
        out({"ok": False, "error": str(e)}, 1)


if __name__ == "__main__":
    main()
