"""Standard-library readers for workflow and configuration files: BPMN, Ocelot routes, pipelines, appsettings keys.

Settings values are never kept: only key names, so a secret in a settings file never reaches the index.
"""

import json
import posixpath
import re
import xml.etree.ElementTree as ET

from common import Result, split_words
from store import hub

CAMUNDA = "{http://camunda.org/schema/1.0/bpmn}"


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def extract_bpmn(source, path, text):
    r = Result()
    fid = r.part(f"{source}:{path}", "file", posixpath.basename(path), 1, text.count("\n") + 1, qual=path)
    try:
        root = ET.fromstring(text.encode("utf-8"))
    except ET.ParseError as e:
        r.warnings.append(f"BPMN parse error: {str(e)[:80]}")
        return r
    lines = text.splitlines()

    def line_of(el_id):
        for i, ln in enumerate(lines):
            if f'id="{el_id}"' in ln:
                return i + 1
        return None

    for proc in root.iter():
        if _local(proc.tag) != "process":
            continue
        pid_ = proc.get("id") or "process"
        pname = proc.get("name") or pid_
        tasks = []
        pid = r.part(f"{source}:{path}#{pid_}", "process", pname, line_of(pid_), None, qual=pid_, text="")
        nodes = {}
        r.link(fid, pid, "contains", line_of(pid_))
        r.link(pid, hub("process", pid_), "defines", line_of(pid_))
        for el in proc.iter():
            tag = _local(el.tag)
            if tag.endswith("Gateway"):
                gid_ = el.get("id") or tag
                ln = line_of(gid_)
                gid = r.part(f"{source}:{path}#{pid_}.{gid_}", "gateway", el.get("name") or gid_, ln, ln,
                             qual=f"{pid_}.{gid_}", text=f"{tag} {el.get('name') or gid_} in process {pname}")
                r.link(pid, gid, "contains", ln)
                nodes[el.get("id")] = (gid, el.get("name") or gid_)
                continue
            if not tag.endswith(("Task", "task")) and tag not in ("callActivity", "subProcess", "boundaryEvent",
                                                                  "intermediateCatchEvent", "startEvent",
                                                                  "endEvent", "intermediateThrowEvent"):
                continue
            tid_ = el.get("id") or tag
            tname = el.get("name") or tid_
            ln = line_of(tid_)
            tid = r.part(f"{source}:{path}#{pid_}.{tid_}", "task", tname, ln, ln, qual=f"{pid_}.{tid_}",
                         text=f"{tag} {tname} in process {pname}")
            tasks.append(tname)
            r.link(pid, tid, "contains", ln)
            topic = el.get(CAMUNDA + "topic")
            if topic:
                r.link(tid, hub("topic", topic), "runs-task", ln)
            for attr in ("class", "delegateExpression", "expression"):
                v = el.get(CAMUNDA + attr)
                if v:
                    name = re.sub(r"^\$\{|\}$|^#\{", "", v).split(".")[-1].split("(")[0]
                    if name:
                        r.pend(tid, name[0].upper() + name[1:], "type", "runs-task", ln)
            nodes[el.get("id")] = (tid, tname)
            for f in el.iter():  # a user task's form fields are the process variables it sets
                if _local(f.tag) == "formField" and f.get("id"):
                    r.link(tid, hub("variable", f.get("id")), "sets-variable", ln)
            if tag == "callActivity" and el.get("calledElement"):
                r.link(tid, hub("process", el.get("calledElement")), "calls", ln)
            _activities(r, source, path, el, tid, f"{pid_}.{tid_}", tname, ln)
            for child in el.iter():
                ref = child.get("messageRef") or child.get("signalRef")
                if ref:
                    r.link(tid, hub("topic", ref), "waits-for", ln)
                # <camunda:inputParameter name="templateCode">CANDIDATE_SELECTED</camunda:inputParameter>
                if _local(child.tag) == "inputParameter" and "template" in (child.get("name") or "").lower():
                    code = (child.text or "").strip()
                    if re.fullmatch(r"[A-Z][A-Z0-9_]{3,}", code):
                        r.link(tid, hub("template", code), "uses-template", ln)
        _flows(r, proc, nodes, line_of, pname)
        for msg in root.iter():
            if _local(msg.tag) == "message" and msg.get("name") and msg.get("id"):
                # Message ids are what tasks refer to; code correlates by the message name.
                r.link(hub("topic", msg.get("id")), hub("topic", msg.get("name")), "named", None)
        ppart = next(x for x in r.parts if x["id"] == pid)
        ppart["text"] = f"process {pname} tasks: {', '.join(tasks)}"
        ppart["card"] = f"camunda workflow process {' '.join(split_words(pname))}. steps: " \
                                           f"{'; '.join(tasks[:40])}"
    return r


_EL_WORDS = {"true", "false", "null", "and", "or", "not", "eq", "ne", "lt", "gt", "le", "ge", "empty", "execution",
             "task", "instanceof", "div", "mod"}


def _flows(r, proc, nodes, line_of, pname):
    """Sequence flows: a flows-to link from each node to the next, the condition's variables as reads-variable links
    from the flow's source, and on each gateway part the text of its outgoing flows and whether it has a default."""
    out = {}
    for f in proc.iter():
        if _local(f.tag) != "sequenceFlow":
            continue
        src, dst = nodes.get(f.get("sourceRef")), nodes.get(f.get("targetRef"))
        ln = line_of(f.get("id")) if f.get("id") else None
        cond = ""
        for c in f:
            if _local(c.tag) == "conditionExpression":
                cond = " ".join((c.text or "").split())
        if src and dst:
            r.link(src[0], dst[0], "flows-to", ln)
        if src:
            for expr in re_findall_el(cond):
                for var in _el_variables(expr):
                    r.link(src[0], hub("variable", var), "reads-variable", ln)
            label = f.get("name") or f.get("id") or "flow"
            out.setdefault(f.get("sourceRef"), []).append(
                f"{label}" + (f" when {cond}" if cond else "") + f" to {dst[1] if dst else f.get('targetRef')}")
    for el in proc.iter():
        tag = _local(el.tag)
        if not tag.endswith("Gateway") or el.get("id") not in nodes:
            continue
        gid = nodes[el.get("id")][0]
        part = next(x for x in r.parts if x["id"] == gid)
        flows = out.get(el.get("id"), [])
        default = el.get("default")
        conds = sum(1 for x in flows if " when " in x)
        note = ""
        if tag in ("exclusiveGateway", "inclusiveGateway") and len(flows) > 1:
            note = f" default flow: {default}." if default else \
                " no default flow: when no condition holds, the engine raises an incident." if conds == len(flows) else ""
        part["text"] = f"{tag} {part['name']} in process {pname}. outgoing: {'; '.join(flows) or 'none'}.{note}"
        part["card"] = f"camunda {tag.replace('Gateway', ' gateway')} decision {' '.join(split_words(part['name']))} " \
                       f"in {pname}: {'; '.join(flows)[:400]}.{note}"


_IDENT = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]*\b")


def _el_variables(expr):
    """Variables an EL expression reads: bare names (not methods, not inside strings) and hasVariable("x") names."""
    named = set(re.findall(r"""(?:hasVariable|getVariable)\(\s*['"](\w+)""", expr))
    bare = re.sub(r"""'[^']*'|"[^"]*\"""", " ", expr)
    words = {m.group(1) for m in re.finditer(r"(?<![.\w])([A-Za-z_]\w*)\b(?!\s*\()", bare)}
    return (named | words) - _EL_WORDS


def re_findall_el(cond):
    """The ${...} and #{...} expressions of a condition, or the whole text when it has none."""
    found = re.findall(r"[$#]\{(.*?)\}", cond)
    return found or ([cond] if cond else [])


def _activities(r, source, path, el, tid, qual, tname, ln):
    """A user task's `activities` input (JSON keyed by complete option): one `activity` part per option, with its
    templates, destinations, and reason lists; the task's text names options with no activities and the reverse."""
    offered = [v.get("id") for f in el.iter() if _local(f.tag) == "formField"
               for v in f if _local(v.tag) == "value" and v.get("id")]
    for v in offered:
        r.link(tid, hub("option", v), "offers", ln)
    for child in el.iter():
        if _local(child.tag) != "inputParameter" or (child.get("name") or "").lower() != "activities":
            continue
        try:
            data = json.loads(child.text or "")
        except ValueError:
            r.warnings.append(f"activities of {tname} are not JSON")
            return
        if not isinstance(data, dict):
            return
        for opt, items in data.items():
            words, templates = [], []
            for it in items if isinstance(items, list) else []:
                var = (it or {}).get("variables") or {}
                words.append(f"type {it.get('type')}" + "".join(f" {k} {v}" for k, v in var.items()
                                                                  if isinstance(v, (str, int, bool))))
                if isinstance(var.get("templateCode"), str):
                    templates.append(var["templateCode"])
            aid = r.part(f"{source}:{path}#{qual}.activities.{opt}", "activity", f"{opt} activities of {tname}", ln, ln,
                         qual=f"{qual}.activities.{opt}",
                         text=f"activities for complete option {opt} of task {tname}: " + "; ".join(words),
                         card=f"camunda task activities {' '.join(split_words(tname))} option {opt.lower()}: "
                              + "; ".join(words)[:400])
            r.link(tid, aid, "contains", ln)
            r.link(aid, hub("option", opt), "runs-on", ln)
            for code in templates:
                r.link(aid, hub("template", code), "uses-template", ln)
        unmatched = sorted(set(data) - set(offered)) if offered else []
        missing = sorted(set(offered) - set(data)) if offered else []
        for p in r.parts:
            if p["id"] == tid:
                p["text"] += f" options: {', '.join(offered) or 'none'}; activities for: {', '.join(data)}" + \
                    (f"; activities for options the task does not offer: {', '.join(unmatched)}" if unmatched else "") + \
                    (f"; options without activities: {', '.join(missing)}" if missing else "")


def extract_ocelot(source, path, text):
    r = Result()
    fid = r.part(f"{source}:{path}", "file", posixpath.basename(path), 1, text.count("\n") + 1, qual=path)
    try:
        data = json.loads(text)
    except ValueError as e:
        r.warnings.append(f"Ocelot JSON error: {str(e)[:80]}")
        return r
    routes = data.get("Routes") or data.get("ReRoutes") or []
    lines = text.splitlines()
    for i, rt in enumerate(routes):
        if not isinstance(rt, dict):
            continue
        up = rt.get("UpstreamPathTemplate") or ""
        down = rt.get("DownstreamPathTemplate") or ""
        hosts = [h.get("Host") for h in rt.get("DownstreamHostAndPorts") or [] if isinstance(h, dict) and h.get("Host")]
        methods = rt.get("UpstreamHttpMethod") or []
        ln = next((k + 1 for k, l in enumerate(lines) if up and f'"{up}"' in l), None)
        gid = r.part(f"{source}:{path}#route{i}", "gateway-route", up or f"route {i}", ln, ln, qual=up,
                     text=f"gateway {' '.join(methods)} {up} -> {', '.join(hosts)} {down}",
                     card=f"api gateway route {' '.join(split_words(up))} to service {' '.join(hosts)}")
        r.link(fid, gid, "contains", ln)
        if up:
            r.link(hub("route", up), gid, "routes-to", ln)
        if down:
            r.link(gid, hub("route", down), "routes-to", ln)
        for h in hosts:
            r.link(gid, hub("service", h), "routes-to", ln)
    return r


def _strip_jsonc(text):
    """JSON with comments and trailing commas, as .NET reads appsettings files, turned into plain JSON."""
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
            while i < n and text[i] not in "\r\n":
                i += 1
            continue
        elif text.startswith("/*", i):
            end = text.find("*/", i + 2)
            i = n if end < 0 else end + 2
            continue
        else:
            out.append(c)
        i += 1
    return re.sub(r",(\s*[}\]])", r"\1", "".join(out))


def extract_appsettings(source, path, text):
    r = Result()
    try:
        data = json.loads(_strip_jsonc(text))
    except ValueError as e:
        r.part(f"{source}:{path}", "settings-file", posixpath.basename(path), 1, None, qual=path)
        r.warnings.append(f"settings JSON error: {str(e)[:80]}")
        return r
    keys = []

    def walk(node, prefix, depth):
        if isinstance(node, dict) and depth < 5:
            for k, v in node.items():
                key = f"{prefix}:{k}" if prefix else k
                keys.append(key)
                walk(v, key, depth + 1)

    walk(data, "", 0)
    fid = r.part(f"{source}:{path}", "settings-file", posixpath.basename(path), 1, None, qual=path,
                 text="setting keys: " + " ".join(keys[:400]),
                 card=f"configuration {posixpath.basename(path)} in {posixpath.dirname(path)}. sections: "
                      f"{' '.join(' '.join(split_words(k)) for k in keys if ':' not in k)}")
    for k in keys:
        r.link(fid, hub("setting", k), "defines", None)
    return r


PIPE_KEYS = re.compile(r"(?im)^\s*-?\s*(template|imageRepository|repository|dockerfile|containerRegistry|"
                       r"serviceName|projects?|workingDirectory|environment|dependsOn|stage|job|displayName)\s*:\s*"
                       r"['\"]?([^'\"#\n]+?)['\"]?\s*$")
SECRETISH = re.compile(r"(?i)(password|secret|token|key|connection)")


def extract_pipeline(source, path, text, files=None):
    r = Result()
    found = []
    for m in PIPE_KEYS.finditer(text):
        k, v = m.group(1), m.group(2).strip()
        if SECRETISH.search(k) or v.startswith("$("):
            continue
        found.append((k, v, text.count("\n", 0, m.start()) + 1))
    fid = r.part(f"{source}:{path}", "pipeline", posixpath.basename(path), 1, text.count("\n") + 1, qual=path,
                 text=" ".join(f"{k}: {v}" for k, v, _ in found)[:4000],
                 card=f"azure pipeline {' '.join(split_words(posixpath.splitext(posixpath.basename(path))[0]))} in "
                      f"{posixpath.dirname(path)}. " + " ".join(v for k, v, _ in found if k in
                                                               ("displayName", "stage", "imageRepository"))[:600])
    for k, v, ln in found:
        if k == "template":
            tpath = posixpath.normpath(posixpath.join(posixpath.dirname(path), v.split("@")[0]))
            if files is None or tpath in files:
                r.link(fid, f"{source}:{tpath}", "uses-template", ln)
        elif k in ("imageRepository", "serviceName"):
            r.link(fid, hub("service", v), "deploys", ln)
    return r


def is_pipeline(path, text):
    low = path.lower()
    if "pipeline" in low or low.startswith(".pipelines/") or "/.pipelines/" in low or "azure-pipelines" in low:
        return True
    return bool(re.search(r"(?m)^(stages|jobs|steps|trigger|extends)\s*:", text[:4000]))
