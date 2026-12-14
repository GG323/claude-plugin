"""Code extractors: C# and TypeScript/TSX through tree-sitter, Python through `ast`, SQL and Terraform by pattern.

Each returns a Result: parts (file, types, members), links to hubs (routes, tables, topics, settings, jobs),
and pending links by name (calls, inherits, creates, registers, renders), resolved after the update.
"""

import ast
import posixpath
import re

from common import Result, redact, route_key, split_words
from store import hub

# Very common method names: linking them by name would join unrelated code.
STOP_CALLS = {
    "add", "get", "set", "tostring", "equals", "gethashcode", "select", "where", "first", "firstordefault", "any",
    "all", "count", "tolist", "toarray", "todictionary", "orderby", "orderbydescending", "include", "theninclude",
    "single", "singleordefault", "sum", "max", "min", "contains", "remove", "clear", "map", "filter", "reduce",
    "foreach", "push", "pop", "join", "split", "format", "parse", "tryparse", "log", "logerror", "loginformation",
    "logwarning", "logdebug", "info", "error", "warn", "debug", "print", "len", "str", "int", "dict", "list", "append",
    "extend", "keys", "values", "items", "update", "copy", "trim", "replace", "substring", "startswith", "endswith",
    "tolower", "toupper", "isnullorempty", "isnullorwhitespace", "concat", "then", "catch", "resolve", "reject",
    "usestate", "useeffect", "usememo", "usecallback", "useref", "usecontext", "useselector", "usedispatch",
    "setstate", "dispatch", "configureawait", "fromresult", "run", "wait", "delay", "assert", "isinstance",
    "ok", "badrequest", "notfound", "nocontent", "created", "unauthorized", "forbid", "json", "stringify",
    "includes", "indexof", "slice", "splice", "keys", "entries", "assign", "freeze", "now", "date", "string", "number",
}
WRITE_CALLS = {"add", "addrange", "addasync", "addrangeasync", "remove", "removerange", "update", "updaterange",
               "attach", "executedelete", "executeupdate", "executedeleteasync", "executeupdateasync"}
HTTP_ATTRS = {"httpget", "httppost", "httpput", "httpdelete", "httppatch", "route"}
DI_CALLS = {"addscoped", "addtransient", "addsingleton", "addhostedservice", "addhttpclient", "tryaddscoped",
            "tryaddtransient", "tryaddsingleton"}
PUBLISH_CALLS = {"createsender", "sendmessageasync", "sendmessagesasync", "publish", "publishasync", "schedulemessageasync"}
SUBSCRIBE_CALLS = {"createprocessor", "createreceiver", "createsessionprocessor", "subscribe", "subscribeasync"}
CONFIG_CALLS = {"getsection", "getvalue", "getconnectionstring", "getrequiredsection", "bind", "configure"}
JOB_CALLS = {"addorupdate", "enqueue", "schedule", "continuejobwith"}
SIGNATURE_SKIP = {
    "Task", "ValueTask", "IActionResult", "ActionResult", "List", "IList", "IEnumerable", "ICollection",
    "IReadOnlyList", "IReadOnlyCollection", "Dictionary", "IDictionary", "CancellationToken", "Guid", "DateTime",
    "DateTimeOffset", "TimeSpan", "String", "Int32", "Int64", "Boolean", "Decimal", "Nullable", "Expression", "Func",
    "Action", "IQueryable", "HttpResponseMessage", "JsonResult", "FromBody", "FromQuery", "FromRoute", "FromForm",
    "FromHeader", "FromServices", "Delta", "Object", "IFormFile", "Stream", "Exception", "Type", "Uri", "Byte",
}
EVENT_CALLS = {"publish", "publishasync", "send", "sendasync", "raise", "raiseasync", "dispatch", "dispatchasync",
               "publishevent", "raiseevent", "sendevent", "publishmessage"}
TEMPLATE_CODE = re.compile(r"^[A-Z][A-Z0-9_]{3,}$")
HTTP_CLIENT_CALLS = {"get", "post", "put", "delete", "patch", "request", "getasync", "postasync", "putasync",
                     "deleteasync", "getfromjsonasync", "postasjsonasync", "putasjsonasync", "sendasync"}
# Generic data calls through a repository or context: this.Where<Entity>(...), repo.GetAllAsync<Entity>().
DATA_READ = re.compile(r"^(where|query|set|get|find|first|single|last|any|all|count|list|exists|select|search|load|"
                       r"read|fetch|asqueryable|include)")
DATA_WRITE = re.compile(r"^(add|insert|update|delete|remove|save|upsert|attach|bulk|executedelete|executeupdate|"
                        r"create|patch|merge)")
JOB_PREFIXES = ("addorupdate", "enqueue", "schedule", "continuejobwith")
# Frontend filter and form fields: Filters['fundingType'] = ..., hookFieldProps('fundingType', ...), register('x').
FIELD_CALL = re.compile(r"(field|register|filter|controller)", re.I)
FIELD_OWNER = re.compile(r"(field|filter|column|sort)", re.I)
FIELD_KEY = re.compile(r"^[a-z][A-Za-z0-9]{2,}$")
REACT_WRAPPERS = {"usecallback", "usememo", "memo", "forwardref", "debounce", "throttle", "useeffect"}


def api_key(name):
    """A framework call or attribute as an `api` hub key: AsSplitQuery -> as-split-query."""
    return ".".join("-".join(split_words(seg)) for seg in name.split(".") if seg)

_TS = {}


def _ts(lang):
    """Load a tree-sitter parser once; None when the packages are missing."""
    if lang not in _TS:
        try:
            import tree_sitter
            if lang == "csharp":
                import tree_sitter_c_sharp as g
                language = g.language()
            elif lang == "tsx":
                import tree_sitter_typescript as g
                language = g.language_tsx()
            else:
                import tree_sitter_typescript as g
                language = g.language_typescript()
            _TS[lang] = tree_sitter.Parser(tree_sitter.Language(language))
        except Exception:  # noqa: BLE001 - a missing grammar is reported by the caller
            _TS[lang] = None
    return _TS[lang]


def parsers_available():
    return {"csharp": _ts("csharp") is not None, "typescript": _ts("typescript") is not None}


def _t(node):
    return node.text.decode("utf-8", "replace") if node is not None else ""


def _line(node):
    return node.start_point[0] + 1


def _end(node):
    return node.end_point[0] + 1


def _walk(node):
    stack = [node]
    while stack:
        n = stack.pop()
        yield n
        stack.extend(reversed(n.children))


KEYWORDS = {
    "the", "and", "for", "var", "let", "const", "new", "return", "await", "async", "public", "private", "protected",
    "internal", "static", "void", "string", "int", "bool", "true", "false", "null", "this", "base", "if", "else",
    "foreach", "while", "using", "throw", "catch", "try", "finally", "case", "switch", "break", "continue", "default",
    "typeof", "nameof", "out", "ref", "params", "readonly", "override", "virtual", "class", "interface", "import",
    "from", "export", "function", "undefined", "def", "self", "none", "elif", "lambda", "yield", "pass", "with",
    "not", "is", "in", "of", "get", "set", "value", "task", "list", "dict", "object", "any", "number", "boolean",
}


def body_words(text, max_idents=120, max_strings=25):
    """The identifiers and short string literals of a body, once each, so code is findable by what it does."""
    idents, strings, seen = [], [], set()
    for s in re.findall(r"\"([^\"\n]{3,60})\"|'([^'\n]{3,60})'", text):
        s = (s[0] or s[1]).strip()
        if s and s not in seen and not s.startswith(("http://", "https://")):
            seen.add(s)
            strings.append(s)
    for w in re.findall(r"[A-Za-z_][A-Za-z0-9_]{2,}", text):
        lw = w.lower()
        if lw not in KEYWORDS and w not in seen:
            seen.add(w)
            idents.append(w)
    return " uses: " + " ".join(idents[:max_idents]) + (" strings: " + " | ".join(strings[:max_strings])
                                                        if strings else "")


def _strings(node):
    """String literal contents under a node, in order."""
    found = []
    for n in _walk(node):
        if n.type in ("string_literal", "verbatim_string_literal", "raw_string_literal", "string"):
            found.append(re.sub(r'^[@$]*"+|"+$', "", _t(n)).strip("'\""))
        elif n.type in ("interpolated_string_expression", "template_string"):
            found.append(re.sub(r"\{[^}]*\}", "{}", _t(n)).lstrip("$@").strip("`\""))
    return found


# C# -----------------------------------------------------------------------------------------

def extract_csharp(source, path, text):
    r = Result()
    parser = _ts("csharp")
    fid = r.part(f"{source}:{path}", "file", posixpath.basename(path), 1, text.count("\n") + 1, qual=path)
    if parser is None:
        r.warnings.append("C# grammar missing")
        return r
    tree = parser.parse(text.encode("utf-8"))
    ns = ""
    for n in tree.root_node.children:
        if n.type == "file_scoped_namespace_declaration":
            ns = _t(n.child_by_field_name("name"))
    _cs_members(r, source, path, tree.root_node, ns, fid, None, text)
    return r


def _attrs(node):
    """[(name, [string args])] for the attribute lists directly on a declaration."""
    out = []
    for c in node.children:
        if c.type == "attribute_list":
            for a in c.children:
                if a.type == "attribute":
                    out.append((_t(a.child_by_field_name("name")).split(".")[-1], _strings(a)))
    return out


def _doc_comment(node, text_lines):
    """The /// lines just above a declaration."""
    i = node.start_point[0] - 1
    doc = []
    while i >= 0 and text_lines[i].strip().startswith("///"):
        doc.insert(0, re.sub(r"<[^>]+>", " ", text_lines[i].strip()[3:]).strip())
        i -= 1
    return " ".join(d for d in doc if d)


def _cs_members(r, source, path, node, ns, parent_id, type_ctx, text):
    lines = text.splitlines()
    for n in node.children:
        t = n.type
        if t in ("namespace_declaration",):
            inner = _t(n.child_by_field_name("name"))
            body = n.child_by_field_name("body")
            if body is not None:
                _cs_members(r, source, path, body, f"{ns}.{inner}".strip("."), parent_id, None, text)
        elif t in ("declaration_list",):
            _cs_members(r, source, path, n, ns, parent_id, type_ctx, text)
        elif t in ("class_declaration", "interface_declaration", "record_declaration", "struct_declaration",
                   "enum_declaration"):
            _cs_type(r, source, path, n, ns, parent_id, text, lines)
        elif t in ("method_declaration", "constructor_declaration", "local_function_statement") and type_ctx:
            _cs_method(r, source, path, n, type_ctx, lines)
        elif t == "property_declaration" and type_ctx:
            _cs_property(r, source, path, n, type_ctx)
        elif t == "field_declaration" and type_ctx:
            pass


def _cs_type(r, source, path, n, ns, parent_id, text, lines):
    kind = n.type.replace("_declaration", "")
    name = _t(n.child_by_field_name("name"))
    qual = f"{ns}.{name}".strip(".")
    attrs = _attrs(n)
    bases, raw_bases = [], []
    for c in n.children:
        if c.type == "base_list":
            raw_bases = [_t(b) for b in c.children if b.type not in (":", ",")]
            bases = [b.split("<")[0].split(".")[-1] for b in raw_bases]
    members = []
    body = n.child_by_field_name("body")
    if body is not None:
        for m in body.children:
            nm = m.child_by_field_name("name")
            if nm is not None and m.type in ("method_declaration", "property_declaration", "constructor_declaration"):
                members.append(_t(nm))
    doc = _doc_comment(n, lines)
    is_controller = name.endswith("Controller") or any(a[0] == "ApiController" for a in attrs)
    kind_word = "controller" if is_controller else kind
    route_prefix = ""
    for a, args in attrs:
        if a.lower() == "route" and args:
            route_prefix = args[0].replace("[controller]", name[:-len("Controller")] if name.endswith("Controller") else name)
    attr_text = " ".join(f"[{a}{'(' + ', '.join(args) + ')' if args else ''}]" for a, args in attrs)
    sig = f"{kind_word} {name}" + (f" : {', '.join(bases)}" if bases else "")
    tid = r.part(f"{source}:{path}#{qual}", kind, name, _line(n), _end(n), qual=qual,
                 text=f"{sig} {attr_text} {doc} members: {' '.join(members)}",
                 card=f"{kind_word} {' '.join(split_words(name))}. {doc} in {path}. members: "
                      f"{' '.join(' '.join(split_words(m)) for m in members[:40])}")
    r.link(parent_id, tid, "contains", _line(n))
    for b in bases:
        r.pend(tid, b, "type", "inherits", _line(n))
    for rb in raw_bases:
        # IIntegrationEventHandler<SendEmailEvent>, IConsumer<T>: the class handles that event type.
        m = re.match(r"I?\w*(Handler|Consumer|Subscriber)\w*<\s*([\w.]+)", rb)
        if m:
            r.link(tid, hub("event", m.group(2).split(".")[-1]), "handles", _line(n))
        m = re.match(r"IEntityTypeConfiguration<\s*([\w.]+)\s*>", rb)
        if m:
            r.pend(tid, m.group(1).split(".")[-1], "type", "configures", _line(n))
    subject = re.sub(r"(Unit|Integration)?Tests?$", "", name)
    if subject != name and len(subject) >= 4:
        r.pend(tid, subject, "type", "tests", _line(n))
    for rb in raw_bases:
        # class XRepository : MapperRepository<Entity>: the repository reads and writes that entity's table.
        m = re.match(r"I?\w*Repository\w*<\s*([\w.]+)", rb)
        if m:
            r.pend(tid, m.group(1).split(".")[-1], "type", "reads", _line(n))
    for a, args in attrs:
        r.pend(tid, api_key(a), "api", "uses-api", _line(n))
        if a.lower() == "table" and args:
            r.link(tid, hub("table", args[0].split(".")[-1]), "maps-to", _line(n))
        if "topic" in a.lower() and args:
            r.link(tid, hub("topic", args[0]), "subscribes", _line(n))
    ctx = {"id": tid, "name": name, "qual": qual, "route": route_prefix}
    if body is not None:
        _cs_members(r, source, path, body, ns, tid, ctx, text)


def _cs_method(r, source, path, n, ctx, lines):
    name_node = n.child_by_field_name("name")
    name = _t(name_node) if name_node is not None else ctx["name"]
    params = _t(n.child_by_field_name("parameters"))
    ret = _t(n.child_by_field_name("returns") or n.child_by_field_name("type"))
    attrs = _attrs(n)
    doc = _doc_comment(n, lines)
    qual = f"{ctx['qual']}.{name}"
    attr_text = " ".join(f"[{a}{'(' + ', '.join(args) + ')' if args else ''}]" for a, args in attrs)
    body = n.child_by_field_name("body")
    mid = r.part(f"{source}:{path}#{qual}{'' if n.type != 'constructor_declaration' else '.ctor'}@{_line(n)}",
                 "constructor" if n.type == "constructor_declaration" else "method", name, _line(n), _end(n),
                 qual=qual, text=f"{ret} {name}{params} {attr_text} {doc}" + (body_words(_t(body)) if body else ""))
    r.link(ctx["id"], mid, "contains", _line(n))
    # Request and response models: the types in the signature, without framework wrappers.
    for tname in sorted(set(re.findall(r"\b([A-Z][A-Za-z0-9]{2,})\b", f"{params} {ret}")) - SIGNATURE_SKIP):
        r.pend(mid, tname, "type", "uses-type", _line(n))
    for a, args in attrs:
        al = a.lower()
        if al not in HTTP_ATTRS:
            r.pend(mid, api_key(a), "api", "uses-api", _line(n))
        if al in HTTP_ATTRS:
            tmpl = args[0] if args else ""
            if tmpl.startswith("~/") or tmpl.startswith("/"):
                full = tmpl.lstrip("~")
            elif ctx["route"]:
                full = f"{ctx['route']}/{tmpl}" if tmpl else ctx["route"]
            else:
                # Without the controller's own route prefix the full route is unknown (it may come from a base
                # class or conventions); a bare template would join unrelated endpoints of other services.
                full = ""
            if full:
                r.link(mid, hub("route", full), "serves", _line(n))
        elif ("topic" in al or "trigger" in al and "servicebus" in al) and args:
            r.link(mid, hub("topic", args[0]), "subscribes", _line(n))
        elif al in ("automaticretry", "recurringjob") and args:
            r.link(mid, hub("job", args[0]), "runs-job", _line(n))
    if body is not None:
        _cs_body(r, mid, body)


def _cs_property(r, source, path, n, ctx):
    typ = n.child_by_field_name("type")
    name = _t(n.child_by_field_name("name"))
    if typ is not None and typ.type == "generic_name" and _t(typ).startswith(("DbSet<", "IDbSet<")):
        entity = re.sub(r"^I?DbSet<|>$", "", _t(typ)).split(".")[-1]
        pid = r.part(f"{source}:{path}#{ctx['qual']}.{name}", "dbset", name, _line(n), _end(n),
                     qual=f"{ctx['qual']}.{name}", text=f"DbSet<{entity}> {name} table",
                     card=f"database table {' '.join(split_words(name))} of {' '.join(split_words(entity))} in {ctx['name']}")
        r.link(ctx["id"], pid, "contains", _line(n))
        r.link(pid, hub("table", name), "maps-to", _line(n))
        r.pend(pid, entity, "type", "maps-to", _line(n))


def _call_name(fn):
    """(member name, receiver text) of an invocation's function node."""
    if fn is None:
        return "", ""
    if fn.type == "member_access_expression":
        nm = fn.child_by_field_name("name")
        return _t(nm).split("<")[0], _t(fn.child_by_field_name("expression"))
    if fn.type == "generic_name":
        return _t(fn).split("<")[0], ""
    if fn.type == "identifier":
        return _t(fn), ""
    return "", ""


def _generic_args(fn):
    for n in _walk(fn):
        if n.type == "type_argument_list":
            return [_t(c).split(".")[-1] for c in n.children if c.type not in ("<", ">", ",")]
    return []


def _cs_body(r, mid, body):
    for n in _walk(body):
        if n.type == "invocation_expression":
            fn = n.child_by_field_name("function")
            name, recv = _call_name(fn)
            low = name.lower()
            line = _line(n)
            args = n.child_by_field_name("arguments")
            strs = _strings(args) if args is not None else []
            if low in DI_CALLS:
                for g in _generic_args(fn):
                    r.pend(mid, g, "type", "registers", line)
            elif (low in JOB_CALLS or low.startswith(JOB_PREFIXES)) and ("job" in recv.lower() or _generic_args(fn)):
                for g in _generic_args(fn):
                    r.pend(mid, g, "type", "schedules", line)
                    if not (low.startswith("addorupdate") and strs):
                        # AddOrUpdateRecurringJob<CleanerJob>(job => job.Clean()) and the on-demand
                        # BackgroundJob.Enqueue<IMailSender>(x => x.Send(id)): the job is known by its class.
                        r.link(mid, hub("job", g), "schedules", line)
                if low.startswith("addorupdate") and strs:
                    r.link(mid, hub("job", strs[0]), "schedules", line)
                for c in _walk(args) if args is not None else ():
                    if c.type == "lambda_expression":
                        for inv in _walk(c):
                            if inv.type == "invocation_expression":
                                mname, _ = _call_name(inv.child_by_field_name("function"))
                                if mname and mname[0].isupper() and mname.lower() not in STOP_CALLS:
                                    r.pend(mid, mname, "method", "schedules", line)
                        break
            elif low in PUBLISH_CALLS and strs:
                r.link(mid, hub("topic", strs[0]), "publishes", line)
            elif low in SUBSCRIBE_CALLS and strs:
                r.link(mid, hub("topic", strs[0]), "subscribes", line)
            elif low in CONFIG_CALLS and strs and re.fullmatch(r"[A-Za-z0-9_.:-]+", strs[0]):
                r.link(mid, hub("setting", strs[0]), "reads-setting", line)
            elif low in HTTP_CLIENT_CALLS and strs and ("/" in strs[0]):
                r.link(mid, hub("route", strs[0]), "calls-api", line)
            elif low == "totable" and strs:
                r.link(mid, hub("table", strs[0].split(".")[-1]), "maps-to", line)
            elif name and low not in STOP_CALLS and name[0].isupper():
                r.pend(mid, name, "method", "calls", line)
            # Framework calls by name (AsSplitQuery, ExecuteDeleteAsync, ChangeTracker.Clear): `api` hubs, kept
            # at resolve time only when no part of the repository defines a method of that name.
            if name and name[0].isupper():
                recv_last = recv.split(".")[-1] if recv else ""
                if len(split_words(name)) >= 2:
                    r.pend(mid, api_key(name), "api", "uses-api", line)
                elif recv_last[:1].isupper() and len(split_words(recv_last)) >= 2 and "(" not in recv_last:
                    r.pend(mid, api_key(f"{recv_last}.{name}"), "api", "uses-api", line)
            gargs = _generic_args(fn) if fn is not None and fn.type in ("member_access_expression", "generic_name") else []
            if gargs and low not in DI_CALLS and not low.startswith(JOB_PREFIXES):
                typ = "writes" if DATA_WRITE.match(low) else "reads" if DATA_READ.match(low) else None
                if typ:
                    for g in gargs:
                        if g[:1].isupper() and not re.match(r"I[A-Z]", g):
                            r.pend(mid, g, "type", typ, line)
            # filter.Member.Equals("FundingType"), field == "FundingType": a filter or form field by its key.
            if low == "equals" and strs and FIELD_OWNER.search(recv or "") and FIELD_KEY.match(strs[0][:1].lower() + strs[0][1:]):
                r.link(mid, hub("field", strs[0]), "reads-field", line)
            if low in EVENT_CALLS and args is not None:
                # Publish(new SendEmailEvent(...)): the method publishes that event type.
                for c in _walk(args):
                    if c.type == "object_creation_expression":
                        ev = _t(c.child_by_field_name("type")).split("<")[0].split(".")[-1]
                        if ev[:1].isupper():
                            r.link(mid, hub("event", ev), "publishes", line)
            if "template" in low:
                for s in strs:
                    if TEMPLATE_CODE.match(s):
                        r.link(mid, hub("template", s), "uses-template", line)
            if "correlat" in low and strs and re.fullmatch(r"[A-Za-z][\w-]{3,}", strs[0]):
                # CorrelateMessage("EarthmedClearanceReceived"): the BPMN message the code sends to Camunda.
                r.link(mid, hub("topic", strs[0]), "correlates", line)
            # db.Things.Add(...) / _context.Things.Where(...): a DbSet used through a context.
            if fn is not None and fn.type == "member_access_expression":
                inner = fn.child_by_field_name("expression")
                if inner is not None and inner.type == "member_access_expression":
                    owner = _t(inner.child_by_field_name("expression")).lower()
                    member = _t(inner.child_by_field_name("name"))
                    if member[:1].isupper() and ("context" in owner or "db" in owner or owner.startswith("_")):
                        r.pend(mid, member, "member", "writes" if low in WRITE_CALLS else "reads", line)
        elif n.type == "object_creation_expression":
            typ = n.child_by_field_name("type")
            nm = _t(typ).split("<")[0].split(".")[-1]
            if nm and nm[0].isupper():
                r.pend(mid, nm, "type", "creates", _line(n))
        elif n.type == "element_access_expression":
            expr = _t(n.child_by_field_name("expression")).lower()
            if "config" in expr:
                for s in _strings(n):
                    if re.fullmatch(r"[A-Za-z0-9_.:-]+", s):
                        r.link(mid, hub("setting", s), "reads-setting", _line(n))
        elif n.type == "binary_expression" and _t(n.child_by_field_name("operator")) in ("==", "!="):
            left = _t(n.child_by_field_name("left"))
            right = n.child_by_field_name("right")
            if right is not None and right.type == "string_literal" and FIELD_OWNER.search(left):
                key = _t(right).strip('"@$')
                if FIELD_KEY.match(key[:1].lower() + key[1:]):
                    r.link(mid, hub("field", key), "reads-field", _line(n))
        if n.type in ("assignment_expression", "variable_declarator"):
            # TemplateCode = "CANDIDATE_SELECTED": an e-mail or document template by its code.
            left = _t(n.child_by_field_name("left") or n.child_by_field_name("name")).lower()
            if "template" in left:
                for s in _strings(n):
                    if TEMPLATE_CODE.match(s):
                        r.link(mid, hub("template", s), "uses-template", _line(n))


# TypeScript and TSX ----------------------------------------------------------------------------

def extract_typescript(source, path, text, files=None):
    r = Result()
    lang = "tsx" if path.endswith((".tsx", ".jsx")) else "typescript"
    parser = _ts(lang)
    fid = r.part(f"{source}:{path}", "module", posixpath.splitext(posixpath.basename(path))[0], 1,
                 text.count("\n") + 1, qual=path)
    if parser is None:
        r.warnings.append("TypeScript grammar missing")
        return r
    tree = parser.parse(text.encode("utf-8"))
    exported = []
    for n in _walk(tree.root_node):
        t = n.type
        if t == "import_statement":
            src = n.child_by_field_name("source")
            target = _resolve_module(path, _t(src).strip("'\""), files)
            if target:
                r.link(fid, f"{source}:{target}", "imports", _line(n))
        elif t in ("function_declaration", "class_declaration", "interface_declaration", "type_alias_declaration"):
            nm = _t(n.child_by_field_name("name"))
            if nm:
                _ts_part(r, source, path, fid, n, nm, t, exported)
        elif t == "variable_declarator":
            val = n.child_by_field_name("value")
            nm = _t(n.child_by_field_name("name"))
            if val is not None and val.type in ("arrow_function", "function_expression", "function") and nm:
                _ts_part(r, source, path, fid, n, nm, "function_declaration", exported, body=val)
            elif val is not None and val.type == "call_expression" and nm and re.fullmatch(r"[A-Za-z_$][\w$]*", nm) \
                    and _t(val.child_by_field_name("function")).split(".")[-1].lower() in REACT_WRAPPERS:
                # const onSubmit = useCallback(() => ..., []), const Card = memo((props) => ...): a function part.
                fn_arg = next((c for c in (val.child_by_field_name("arguments") or val).children
                               if c.type in ("arrow_function", "function_expression", "function")), None)
                if fn_arg is not None:
                    _ts_part(r, source, path, fid, n, nm, "function_declaration", exported, body=fn_arg)
            elif val is not None and val.type == "call_expression" and _t(val.child_by_field_name("function")) == "createSlice":
                sl = _strings(val)
                r.part(f"{source}:{path}#{nm}", "slice", sl[0] if sl else nm, _line(n), _end(n), qual=nm,
                       text=f"redux slice {sl[0] if sl else nm}", card=f"redux state slice {' '.join(split_words(nm))} in {path}")
        elif t == "assignment_expression":
            # Filters['fundingType'] = ...: a filter or form field by its key.
            left = n.child_by_field_name("left")
            if left is not None and left.type == "subscript_expression" and FIELD_OWNER.search(
                    _t(left.child_by_field_name("object"))):
                key = _t(left.child_by_field_name("index")).strip("'\"`")
                if FIELD_KEY.match(key):
                    r.link(fid, hub("field", key), "sets-field", _line(n))
        elif t == "object":
            # A route configuration object: { path: "/order/:id", component: OrderView } or element: <OrderView/>.
            pairs = {}
            for c in n.children:
                if c.type == "pair":
                    k = _t(c.child_by_field_name("key")).strip("'\"")
                    pairs[k] = c.child_by_field_name("value")
            pv = pairs.get("path")
            if pv is not None and pv.type in ("string", "template_string"):
                route = _t(pv).strip("'\"`")
                if route.startswith("/"):
                    r.link(fid, hub("screen", route), "shows", _line(n))
                    comp = pairs.get("component") or pairs.get("element") or pairs.get("Component")
                    if comp is not None:
                        m = re.search(r"[A-Z]\w+", _t(comp))
                        if m:
                            r.pend(fid, m.group(0), "type", "renders", _line(n))
    subject = re.sub(r"\.(test|spec)$", "", posixpath.splitext(posixpath.basename(path))[0])
    if subject != posixpath.splitext(posixpath.basename(path))[0]:
        r.pend(fid, subject, "type", "tests", 1)
    # A function defined inside a component or function (a callback, a helper) is contained by it.
    fns = [p for p in r.parts if p["kind"] in ("function", "component", "class") and p.get("line_start")]
    for p in fns:
        owners = [o for o in fns if o is not p and o["line_start"] <= p["line_start"]
                  and (o.get("line_end") or 0) >= (p.get("line_end") or 0)
                  and (o["line_start"], o.get("line_end")) != (p["line_start"], p.get("line_end"))]
        if owners:
            owner = max(owners, key=lambda o: o["line_start"])
            r.link(owner["id"], p["id"], "contains", p["line_start"])
    r.parts[0]["card"] = f"module {' '.join(split_words(r.parts[0]['name']))} in {path}. exports: " \
                         f"{' '.join(' '.join(split_words(e)) for e in exported[:40])}"
    return r


def _ts_part(r, source, path, fid, n, nm, t, exported, body=None):
    is_component = nm[:1].isupper() and path.endswith((".tsx", ".jsx")) and t == "function_declaration"
    kind = "component" if is_component else {"function_declaration": "function", "class_declaration": "class",
                                             "interface_declaration": "interface",
                                             "type_alias_declaration": "interface"}[t]
    pid = r.part(f"{source}:{path}#{nm}@{_line(n)}", kind, nm, _line(n), _end(n), qual=f"{path}#{nm}",
                 text=f"{kind} {nm} {_t(n)[:200]}" + (body_words(_t(body or n)) if kind != "interface" else ""),
                 card=(f"{'react component' if is_component else kind} {' '.join(split_words(nm))} in {path}")
                 if kind in ("component", "class") else None)
    r.link(fid, pid, "contains", _line(n))
    exported.append(nm)
    if kind == "interface":
        return
    for c in _walk(body or n):
        if c.type == "call_expression":
            fn = c.child_by_field_name("function")
            fname = _t(fn)
            last = fname.split(".")[-1]
            args = c.child_by_field_name("arguments")
            strs = _strings(args) if args is not None else []
            if (last.lower() in HTTP_CLIENT_CALLS or fname == "fetch") and strs and "/" in strs[0]:
                r.link(pid, hub("route", strs[0]), "calls-api", _line(c))
            elif FIELD_CALL.search(last) and strs and FIELD_KEY.match(strs[0]) and args is not None \
                    and args.named_children and args.named_children[0].type == "string":
                r.link(pid, hub("field", strs[0]), "sets-field", _line(c))
            elif last and last.lower() not in STOP_CALLS and re.fullmatch(r"[A-Za-z_]\w*", last):
                r.pend(pid, last, "method", "calls", _line(c))
        elif c.type in ("string", "template_string") and c.parent is not None and c.parent.type != "arguments":
            # Generated API clients build URLs as strings: let url_ = this.baseUrl + "/api/Order/{id}".
            s = re.sub(r"\$\{[^}]*\}", "{}", _t(c)).strip("'\"`")
            if s.startswith("/api/") and len(s) > 6:
                r.link(pid, hub("route", s), "calls-api", _line(c))
        elif c.type in ("jsx_opening_element", "jsx_self_closing_element"):
            tag = _t(c.child_by_field_name("name"))
            if tag[:1].isupper():
                r.pend(pid, tag.split(".")[-1], "type", "renders", _line(c))
                if tag == "Route":
                    for s in _strings(c)[:1]:
                        if s.startswith("/"):
                            r.link(pid, hub("screen", s), "shows", _line(c))


def _resolve_module(path, spec, files):
    if not spec.startswith("."):
        return None
    base = posixpath.normpath(posixpath.join(posixpath.dirname(path), spec))
    for cand in (base, base + ".ts", base + ".tsx", base + ".js", base + ".jsx", base + "/index.ts",
                 base + "/index.tsx", base + "/index.js"):
        if files is None or cand in files:
            return cand if files is not None else None
    return None


# Python -----------------------------------------------------------------------------------------

ROUTE_DECOS = {"route", "get", "post", "put", "delete", "patch", "api_route", "websocket"}


def extract_python(source, path, text, files=None):
    r = Result()
    fid = r.part(f"{source}:{path}", "module", posixpath.splitext(posixpath.basename(path))[0], 1,
                 text.count("\n") + 1, qual=path)
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError) as e:
        r.warnings.append(f"Python parse error: {str(e)[:80]}")
        return r
    names = []
    lines = text.splitlines()
    doc = (ast.get_docstring(tree) or "")[:300]

    def visit(node, parent, qual):
        for n in ast.iter_child_nodes(node):
            if isinstance(n, ast.ClassDef):
                q = f"{qual}.{n.name}".strip(".")
                cdoc = (ast.get_docstring(n) or "")[:300]
                members = [m.name for m in n.body if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef))]
                cid = r.part(f"{source}:{path}#{q}", "class", n.name, n.lineno, getattr(n, "end_lineno", n.lineno),
                             qual=q, text=f"class {n.name} {cdoc} members: {' '.join(members)}",
                             card=f"class {' '.join(split_words(n.name))}. {cdoc} in {path}. members: "
                                  f"{' '.join(' '.join(split_words(m)) for m in members[:40])}")
                r.link(parent, cid, "contains", n.lineno)
                for b in n.bases:
                    bn = _py_name(b)
                    if bn:
                        r.pend(cid, bn, "type", "inherits", n.lineno)
                names.append(n.name)
                visit(n, cid, q)
            elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                q = f"{qual}.{n.name}".strip(".")
                fdoc = (ast.get_docstring(n) or "")[:300]
                args = ", ".join(a.arg for a in n.args.args)
                src = "\n".join(lines[n.lineno - 1:getattr(n, "end_lineno", n.lineno)])
                pid = r.part(f"{source}:{path}#{q}@{n.lineno}", "function", n.name, n.lineno,
                             getattr(n, "end_lineno", n.lineno), qual=q,
                             text=f"def {n.name}({args}) {fdoc}" + body_words(src))
                r.link(parent, pid, "contains", n.lineno)
                names.append(n.name)
                for d in n.decorator_list:
                    target = d.func if isinstance(d, ast.Call) else d
                    dname = _py_name(target).split(".")[-1].lower()
                    if dname in ROUTE_DECOS and isinstance(d, ast.Call):
                        route = None
                        if d.args and isinstance(d.args[0], ast.Constant) and isinstance(d.args[0].value, str):
                            route = d.args[0].value
                        for kw in d.keywords:
                            if kw.arg in ("route", "path") and isinstance(kw.value, ast.Constant):
                                route = str(kw.value.value)
                        if route is not None:
                            r.link(pid, hub("route", route), "serves", n.lineno)
                for c in ast.walk(n):
                    if isinstance(c, ast.Call):
                        cn = _py_name(c.func).split(".")[-1]
                        if cn and cn.lower() not in STOP_CALLS:
                            r.pend(pid, cn, "method", "calls", getattr(c, "lineno", None))
                visit(n, pid, q)

    visit(tree, fid, "")
    stem = posixpath.splitext(posixpath.basename(path))[0]
    m = re.match(r"^test_(.+)$|^(.+)_test$", stem)
    if m:
        # test_search.py tests search.py; test names such as test_search_regression are matched too.
        subject = m.group(1) or m.group(2)
        r.pend(fid, subject, "module", "tests", 1)
        r.pend(fid, re.sub(r"_(unit|regression|integration)$", "", subject), "module", "tests", 1)
    for n in ast.walk(tree):
        if isinstance(n, (ast.Import, ast.ImportFrom)):
            mods = [a.name for a in n.names] if isinstance(n, ast.Import) else [n.module or ""]
            for m in mods:
                target = _resolve_py(path, m, getattr(n, "level", 0), files)
                if target:
                    r.link(fid, f"{source}:{target}", "imports", n.lineno)
    r.parts[0]["text"] = doc
    r.parts[0]["card"] = f"python module {' '.join(split_words(r.parts[0]['name']))} in {path}. {doc[:200]} " \
                         f"defines: {' '.join(' '.join(split_words(x)) for x in names[:40])}"
    return r


def _py_name(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        inner = _py_name(node.value)
        return f"{inner}.{node.attr}" if inner else node.attr
    return ""


def _resolve_py(path, module, level, files):
    if files is None or not module and not level:
        return None
    base = posixpath.dirname(path)
    for _ in range(max(level - 1, 0)):
        base = posixpath.dirname(base)
    rel = module.replace(".", "/") if module else ""
    roots = [base] if level else [base, ""]
    for root in roots:
        stem = posixpath.join(root, rel) if rel else root
        for cand in (stem + ".py", stem + "/__init__.py"):
            if cand.lstrip("/") in files:
                return cand.lstrip("/")
    return None


# SQL ---------------------------------------------------------------------------------------------

SQL_OBJ = re.compile(r"(?im)^\s*CREATE\s+(?:OR\s+ALTER\s+)?(TABLE|PROCEDURE|PROC|VIEW|FUNCTION|TRIGGER)\s+"
                     r"((?:\[?\w+\]?\.)?\[?(\w+)\]?)")
SQL_READ = re.compile(r"(?i)\b(?:FROM|JOIN)\s+((?:\[?\w+\]?\.)?\[?(\w+)\]?)")
SQL_WRITE = re.compile(r"(?i)\b(?:INSERT\s+INTO|UPDATE|DELETE\s+FROM|MERGE\s+INTO|TRUNCATE\s+TABLE)\s+((?:\[?\w+\]?\.)?\[?(\w+)\]?)")
SQL_FK = re.compile(r"(?i)\bREFERENCES\s+((?:\[?\w+\]?\.)?\[?(\w+)\]?)")
SQL_SKIP = {"inserted", "deleted", "select", "set", "where", "values", "openjson", "string_split"}
# A recurring job's cron row names the job id Hangfire computes: 'SendClearCheckRequestJobjob.SendClearCheckRequest()'.
SQL_JOB_ROW = re.compile(r"'([A-Z]\w*Job)\w*\.\w+\(")


def extract_sql(source, path, text):
    r = Result()
    fid = r.part(f"{source}:{path}", "file", posixpath.basename(path), 1, text.count("\n") + 1, qual=path)
    objs = list(SQL_OBJ.finditer(text))
    for i, m in enumerate(objs):
        kind = {"proc": "procedure"}.get(m.group(1).lower(), m.group(1).lower())
        name = m.group(3)
        start = text.count("\n", 0, m.start()) + 1
        body = text[m.end(): objs[i + 1].start() if i + 1 < len(objs) else len(text)]
        end = start + body.count("\n")
        cols = []
        if kind == "table":
            for ln in body.splitlines()[1:]:
                cm = re.match(r"\s*\[?(\w+)\]?\s+\[?(\w+)", ln)
                if cm and cm.group(1).upper() not in ("CONSTRAINT", "PRIMARY", "FOREIGN", "INDEX", "UNIQUE", "CHECK"):
                    cols.append(cm.group(1))
        pid = r.part(f"{source}:{path}#{m.group(2)}", "table" if kind == "table" else "procedure", name, start, end,
                     qual=m.group(2), text=f"{kind} {m.group(2)} columns: {' '.join(cols)}",
                     card=f"sql {kind} {' '.join(split_words(name))} columns {' '.join(' '.join(split_words(c)) for c in cols[:40])}")
        r.link(fid, pid, "contains", start)
        if kind == "table":
            r.link(pid, hub("table", name), "defines", start)
            for fk in SQL_FK.finditer(body):
                r.link(pid, hub("table", fk.group(2)), "references", start + body.count("\n", 0, fk.start()))
        else:
            for rm in SQL_READ.finditer(body):
                if rm.group(2).lower() not in SQL_SKIP:
                    r.link(pid, hub("table", rm.group(2)), "reads", start + body.count("\n", 0, rm.start()))
            for wm in SQL_WRITE.finditer(body):
                if wm.group(2).lower() not in SQL_SKIP:
                    r.link(pid, hub("table", wm.group(2)), "writes", start + body.count("\n", 0, wm.start()))
    # Statements outside any object (post-deploy and seed scripts): the file itself reads and writes the tables.
    spans = [(m.start(), objs[i + 1].start() if i + 1 < len(objs) else len(text)) for i, m in enumerate(objs)]
    loose = list(text)
    for a, b in spans:
        loose[a:b] = " " * (b - a)
    loose = "".join(loose)
    seen = set()
    for rx, typ in ((SQL_WRITE, "writes"), (SQL_READ, "reads")):
        for m in rx.finditer(loose):
            name = m.group(2)
            if name.lower() in SQL_SKIP or name.startswith("@") or (name.lower(), typ) in seen:
                continue
            seen.add((name.lower(), typ))
            r.link(fid, hub("table", name), typ, text.count("\n", 0, m.start()) + 1)
    for m in SQL_JOB_ROW.finditer(text):
        r.link(fid, hub("job", m.group(1)), "schedules", text.count("\n", 0, m.start()) + 1)
    if not objs:
        _sql_rows(r, source, path, fid, text)
    return r


# Data rows that seed and post-deploy scripts write: configuration rows hold behaviour (tab and action rules, cron
# rows, feature values) that no code file shows, so each row becomes a part a search can find by its values.
SQL_INSERT = re.compile(r"(?is)\bINSERT\s+INTO\s+(?:\[?\w+\]?\.)?\[?(\w+)\]?\s*\(([^)]*)\)\s*VALUES\s*")
SQL_UPDATE = re.compile(r"(?is)\bUPDATE\s+(?:\[?\w+\]?\.)?\[?(\w+)\]?\s+SET\s+([^;]*?)\bWHERE\b(.*?)(?=;|\bEND\b|\bGO\b|"
                        r"\bIF\b|\bINSERT\b|\bUPDATE\b|\bDELETE\b|\bELSE\b|\bBEGIN\b|\Z)")
SQL_ROW_KEYS = ("concept", "entity", "name", "code", "key", "type", "description", "title")
SQL_ROWS_MAX = 150
SQL_SECRET_COL = re.compile(r"(?i)pass|secret|token|apikey|api_key|connection|credential|private")


def _sql_values(s, i):
    """Split one parenthesised VALUES tuple starting at s[i] == '('; returns (values, index after it)."""
    vals, cur, depth, j = [], [], 0, i
    while j < len(s):
        ch = s[j]
        if ch == "'":
            k = j + 1
            while k < len(s):
                if s[k] == "'" and s[k + 1:k + 2] == "'":
                    k += 2
                    continue
                if s[k] == "'":
                    break
                k += 1
            cur.append(s[j:k + 1])
            j = k + 1
            continue
        if ch == "(":
            depth += 1
            if depth > 1:
                cur.append(ch)
        elif ch == ")":
            depth -= 1
            if depth == 0:
                vals.append("".join(cur).strip())
                return vals, j + 1
            cur.append(ch)
        elif ch == "," and depth == 1:
            vals.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
        j += 1
    return vals, j


def _sql_lit(v):
    m = re.fullmatch(r"(?s)N?'(.*)'", v.strip())
    return m.group(1).replace("''", "'") if m else v.strip()


def _sql_row(r, source, path, fid, table, pairs, line, verb, n):
    # A secret-named column, or a row whose key names a secret (Name = 'SmtpPassword'), keeps no values.
    keyed = any(k.lower() in SQL_ROW_KEYS and SQL_SECRET_COL.search(v or "") for k, v in pairs)
    pairs = [(k, "[redacted]" if SQL_SECRET_COL.search(k) or (keyed and k.lower() not in SQL_ROW_KEYS) else v)
             for k, v in pairs]
    ident = [f"{k}={v}" for k, v in pairs if k.lower() in SQL_ROW_KEYS and v and len(v) < 120][:3]
    if not ident:
        ident = [f"{k}={v}" for k, v in pairs if v and len(v) < 80][:2]
    name = redact(f"{table} " + ", ".join(ident))[0]
    body = "; ".join(f"{k}={v[:1500]}" for k, v in pairs)
    words = " ".join(split_words(" ".join(v for _, v in pairs if len(v) < 200 and not re.fullmatch(
        r"(?i)null|\d+|getu?t?c?date\(\)|convert\(.*|'?script'?|system", v))))
    actions = " ".join(sorted(set(re.findall(r'"(?:action|name|key|code)"\s*:\s*"(\w+)"', body))))[:600]
    pid = r.part(f"{source}:{path}#row{line}.{n}", "row", name[:200], line, line, qual=f"{table}@{line}",
                 text=f"{verb} {table} row: {body}",
                 card=f"sql data row {verb} {' '.join(split_words(table))}: {words[:400]} {actions}".strip())
    r.link(fid, pid, "contains", line)
    r.link(pid, hub("table", table), "writes", line)


def _sql_rows(r, source, path, fid, text):
    count = 0
    for m in SQL_INSERT.finditer(text):
        cols = [c.strip().strip("[]") for c in m.group(2).split(",")]
        i = m.end()
        n = 0
        while i < len(text) and text[i] == "(" and count < SQL_ROWS_MAX:
            vals, end = _sql_values(text, i)
            line = text.count("\n", 0, i) + 1
            if len(vals) == len(cols):
                _sql_row(r, source, path, fid, m.group(1), [(c, _sql_lit(v)) for c, v in zip(cols, vals)], line,
                         "insert", n)
                count += 1
            n += 1
            i = end
            while i < len(text) and text[i] in " \t\r\n,":
                i += 1
    for m in SQL_UPDATE.finditer(text):
        if count >= SQL_ROWS_MAX:
            break
        sets = re.findall(r"(?s)\[?(\w+)\]?\s*=\s*(N?'(?:[^']|'')*'|[^,]+?)\s*(?:,|$)", m.group(2).strip())
        where = re.findall(r"\[?(\w+)\]?\s*=\s*(N?'(?:[^']|'')*'|\d+)", m.group(3))
        pairs = [(k, _sql_lit(v)) for k, v in where] + [(k, _sql_lit(v)) for k, v in sets]
        if where:
            _sql_row(r, source, path, fid, m.group(1), pairs, text.count("\n", 0, m.start()) + 1, "update", 0)
            count += 1


# Terraform ----------------------------------------------------------------------------------------

TF_BLOCK = re.compile(r'(?m)^\s*(resource|data|module)\s+"([^"]+)"(?:\s+"([^"]+)")?\s*\{')
TF_VARIABLE = re.compile(r'(?m)^\s*variable\s+"([^"]+)"')
TF_REF = re.compile(r"\b((?:azurerm|azuread|azapi|kubernetes|helm|random|null|local|time|tls)_[a-z0-9_]+)\.([a-z0-9_-]+)\b")
TF_MODREF = re.compile(r"\bmodule\.([a-zA-Z0-9_-]+)\b")
TF_SOURCE = re.compile(r'(?m)^\s*source\s*=\s*"([^"]+)"')


def extract_terraform(source, path, text, files=None):
    r = Result()
    fid = r.part(f"{source}:{path}", "file", posixpath.basename(path), 1, text.count("\n") + 1, qual=path)
    blocks = list(TF_BLOCK.finditer(text))
    for i, m in enumerate(blocks):
        start = text.count("\n", 0, m.start()) + 1
        body = text[m.end(): blocks[i + 1].start() if i + 1 < len(blocks) else len(text)]
        if m.group(1) == "module":
            name = m.group(2)
            pid = r.part(f"{source}:{path}#module.{name}", "tfmodule", name, start, start + body.count("\n"),
                         qual=f"module.{name}", text=f"terraform module {name}",
                         card=f"terraform module {' '.join(split_words(name))} in {path}")
            sm = TF_SOURCE.search(body)
            if sm and sm.group(1).startswith("."):
                r.link(pid, hub("folder", posixpath.normpath(posixpath.join(posixpath.dirname(path), sm.group(1)))),
                       "uses-module", start)
        else:
            typ, name = m.group(2), m.group(3) or ""
            prefix = "data." if m.group(1) == "data" else ""
            pid = r.part(f"{source}:{path}#{prefix}{typ}.{name}", "resource", name, start, start + body.count("\n"),
                         qual=f"{prefix}{typ}.{name}", text=f"terraform {m.group(1)} {typ} {name}",
                         card=f"azure resource {' '.join(split_words(typ))} named {' '.join(split_words(name))} in {path}")
        r.link(fid, pid, "contains", start)
        for ref in TF_REF.finditer(body):
            r.pend(pid, f"{ref.group(1)}.{ref.group(2)}", "resource", "references",
                   start + body.count("\n", 0, ref.start()))
        for ref in TF_MODREF.finditer(body):
            r.pend(pid, f"module.{ref.group(1)}", "resource", "references", start + body.count("\n", 0, ref.start()))
    for m in TF_VARIABLE.finditer(text):
        # A variable joins the tfvars files that set it (key names only, values never stored).
        r.link(fid, hub("tfvar", m.group(1)), "declares", text.count("\n", 0, m.start()) + 1)
    if path.endswith("main.tf") or blocks:
        folder = posixpath.dirname(path)
        r.link(fid, hub("folder", folder), "part-of-module", 1)
    return r


TFVARS_KEY = re.compile(r"(?m)^([A-Za-z_][A-Za-z0-9_-]*)\s*=")


def extract_tfvars(source, path, text):
    """A tfvars file: its top-level variable names only, so a secret value never reaches the index."""
    r = Result()
    keys = list(dict.fromkeys(m.group(1) for m in TFVARS_KEY.finditer(text)))
    fid = r.part(f"{source}:{path}", "settings-file", posixpath.basename(path), 1, None, qual=path,
                 text="terraform variables set: " + " ".join(keys[:400]),
                 card=f"terraform variable values {posixpath.basename(path)} in {posixpath.dirname(path)}: "
                      f"{' '.join(' '.join(split_words(k)) for k in keys[:60])}")
    for k in keys:
        r.link(fid, hub("tfvar", k), "sets", None)
    return r
