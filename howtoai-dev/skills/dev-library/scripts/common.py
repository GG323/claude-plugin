"""Shared helpers for dev-library: JSON output, word splitting, route keys, path globs, redaction."""

import datetime
import fnmatch
import hashlib
import json
import re
import sys


class Fail(Exception):
    """A setup or input problem: printed as {"ok": false, "error": ...} with exit code 2."""


def out(obj, code=0):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False, indent=1) + "\n")
    sys.stdout.flush()
    sys.exit(code)


def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat()


def sha1(data):
    if isinstance(data, str):
        data = data.encode("utf-8", "replace")
    return hashlib.sha1(data).hexdigest()


class Result:
    """One file's extraction: parts, links (to a known id or a hub), pending links by name, redaction count."""

    def __init__(self):
        self.parts = []
        self.links = []    # (src_id, dst_id, type, line)
        self.pending = []  # (src_id, name, category, type, line)
        self.redacted = 0
        self.warnings = []

    def part(self, pid, kind, name, line_start=None, line_end=None, qual=None, text="", card=None):
        text, n1 = redact(text or "")
        if card:
            card, n2 = redact(card)
        else:
            n2 = 0
        self.redacted += n1 + n2
        self.parts.append({"id": pid, "kind": kind, "name": name, "qual": qual or name, "line_start": line_start,
                           "line_end": line_end, "text": text, "card": card})
        return pid

    def link(self, src, dst, typ, line=None):
        if src and dst and src != dst:
            self.links.append((src, dst, typ, line))

    def pend(self, src, name, cat, typ, line=None):
        if src and name:
            self.pending.append((src, name, cat, typ, line))


# words ---------------------------------------------------------------------------------------

_CAMEL = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+")


def split_words(text):
    """Split code names into lower-case words: OrderLineService -> order line service."""
    words = []
    for token in re.findall(r"[A-Za-z0-9]+", text or ""):
        parts = _CAMEL.findall(token) or [token]
        words.extend(p.lower() for p in parts)
    return words


def words_text(*texts):
    return " ".join(w for t in texts for w in split_words(t))


# routes --------------------------------------------------------------------------------------

def route_key(path):
    """Normalize an HTTP route so callers, gateways, and controllers meet on one key.

    Lower case, no query, `{x}`, `${x}`, `:x` and numbers become `{}`, a catch-all
    (`{everything}`, `{*x}`, `**`) becomes `{*}`, leading host or `{}` segments and one
    leading `api` segment are dropped, so `${API}/api/order/${id}` and `api/order/{id}` match.
    """
    if not path:
        return ""
    p = str(path).strip().strip("'\"`")
    p = re.sub(r"^[a-z]+://[^/]+", "", p, flags=re.I)
    p = p.split("?", 1)[0].split("#", 1)[0]
    p = re.sub(r"\$\{[^}]*\}", "{}", p)
    segs = []
    for s in p.replace("\\", "/").split("/"):
        s = s.strip().lower()
        if not s:
            continue
        if s in ("**",) or re.fullmatch(r"\{\*?[^}]*(everything|catchall|\*)[^}]*\}", s) or s.startswith("{*"):
            segs.append("{*}")
        elif re.fullmatch(r"\{[^}]*\}|:[a-z_][a-z0-9_]*|\d+", s):
            segs.append("{}")
        else:
            segs.append(s)
    while segs and segs[0] == "{}":
        segs.pop(0)
    if segs and segs[0] == "api":
        segs.pop(0)
    return "/" + "/".join(segs)


# globs ---------------------------------------------------------------------------------------

def glob_match(path, patterns):
    """True when the forward-slash path matches one of the patterns; `**/x/**` also matches at the root."""
    p = "/" + path.replace("\\", "/").lstrip("/")
    for pat in patterns:
        pat = "/" + pat.replace("\\", "/").lstrip("/")
        if fnmatch.fnmatchcase(p, pat) or fnmatch.fnmatchcase(p.lower(), pat.lower()):
            return True
        if pat.startswith("/**/") and (fnmatch.fnmatchcase(p, pat[3:]) or fnmatch.fnmatchcase(p.lower(), pat[3:].lower())):
            return True
    return False


# redaction -----------------------------------------------------------------------------------

FLAG_WORDS = {"true", "false", "yes", "no", "none", "null", "n/a", "na", "required", "optional", "x", "-", "tbd",
              "string", "int", "bool", "secret", "password", "token", "value", "empty", "<secret>", "***"}

_SECRET_SHAPES = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(-----END [A-Z ]*PRIVATE KEY-----|$)"),
    re.compile(r"\bpk_[0-9]+_[A-Za-z0-9]{16,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b|\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{20,}"),
]
_URL_CRED = re.compile(r"(://[^/\s:@]+:)([^/\s@]+)(@)")
# The secret word may sit inside a key joined by _ or - (DATABASE_PASSWORD, SA_PWD, api-key-primary).
_KEY_VALUE = re.compile(
    r"(?i)(\b(?:[a-z0-9]+[_-])*(?:password|passwd|pwd|secret|client_secret|api[_-]?key|apikey|access[_-]?key|"
    r"accountkey|sharedaccesskey|token|auth[_-]?token|connection[_-]?string)(?:[_-][a-z0-9]+)*\b"
    r"\s*[\"']?\s*[:=]\s*)([\"']?)([^\s\"';,<>]{3,})")
# A value that is code, not data: a call, a member path, or a keyword, as in `token = data.access_token`.
_CODE_VALUE = re.compile(r"^(?:[A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)+|[\w.$]*\(.*|default|undefined|this|new|"
                         r"string\.empty|input|getenv|os\.environ.*|process\.env.*|env_vars.*|config.*)$", re.I)


def redact(text):
    """Replace secret-looking values with [redacted]; returns (text, count). Flag words such as yes/no stay."""
    if not text:
        return text, 0
    count = 0
    for rx in _SECRET_SHAPES:
        text, n = rx.subn("[redacted]", text)
        count += n
    text, n = _URL_CRED.subn(r"\1[redacted]\3", text)
    count += n

    def kv(m):
        nonlocal count
        value = m.group(3)
        if value.lower().strip("[]{}()") in FLAG_WORDS or value.startswith("[redacted") or value.startswith("{") \
                or value.startswith("$") or value.startswith("%") or value.startswith("<") \
                or (not m.group(2) and _CODE_VALUE.match(value)):
            return m.group(0)
        count += 1
        return m.group(1) + m.group(2) + "[redacted]"

    text = _KEY_VALUE.sub(kv, text)
    return text, count
