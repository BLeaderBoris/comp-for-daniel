"""Agent and flow exports → connectors, actions, triggers and sharing, read **by code** (session 09).

Knowledge map: "Agent and flow exports are parsed by code, so connectors and actions are exact." These findings
never go through the LLM; they land as inferred rows with confidence 1.0 and the employee confirms them on a card.

Supported:
- **Copilot Studio solution** (.zip with `bots/` or `botcomponents/`):
  - `customizations.xml` connection references (`connectorid` …/apis/shared_x = a Power Platform connector, any other
    id = a custom connector);
  - `bots/*/bot.xml` `accesscontrolpolicy` (who can use it) and `authenticationmode`;
  - `bots/*/configuration.json` channels (where people reach it);
  - `botcomponents/*/data` YAML: connector actions (`InvokeConnectorAction` / `InvokeConnectorTaskAction` with
    `connectionProperties.mode: Maker | Invoker`), `HttpRequestAction`, flow calls, MCP, computer use, knowledge
    sources, and external / scheduled triggers;
  - `Workflows/*.json` agent flows (read like Power Automate).
- **Power Automate** flow JSON, or an export package (.zip with `Microsoft.Flow/flows/*/definition.json`): triggers,
  actions (nested scopes, conditions, switches and loops included), and connection references
  (`runtimeSource: invoker` = each user's own sign-in, otherwise the builder's).
- **n8n** workflow JSON (`nodes` + `connections`): trigger nodes, HTTP request, MCP and app nodes, credentials.

Copilot Studio fills ST5, CP1, CP3–CP9, M8.1/M8.3/M8.6 and AU1; Power Automate and n8n fill ST5, M8.1, M8.3, M8.4,
M8.6 and AU1. Sharing is filled only when the export says it (flow and n8n exports don't).
"""
from __future__ import annotations

import io
import json
import re
import zipfile
from dataclasses import dataclass, field
from typing import Any, Iterable

import yaml

from backend.interview.parsers import Finding, Parsed, ParseError, Section

WRITE_OP = re.compile(r"^(send|create|update|delete|post|add|set|patch|insert|upsert|remove|move|copy|start|approve|"
                      r"reply|forward|assign|invite|share|upload|write|put|submit|cancel|close|run|execute|append|"
                      r"publish|mark|flag|archive)", re.IGNORECASE)
WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
API_ID = re.compile(r"/apis/([^/\s\"']+)")

# Connector API names → the names the pack's `lookups.approved_connectors` uses.
CANONICAL = {
    "shared_sharepointonline": "sharepoint", "microsoftsharepoint": "sharepoint", "sharepoint": "sharepoint",
    "shared_office365": "outlook", "microsoftoutlook": "outlook", "outlook": "outlook",
    "shared_teams": "teams", "microsoftteams": "teams",
    "shared_onedriveforbusiness": "onedrive", "microsoftonedrive": "onedrive",
    "shared_office365users": "office365users", "shared_excelonlinebusiness": "excel", "microsoftexcel": "excel",
    "shared_commondataserviceforapps": "dataverse", "shared_salesforce": "salesforce", "salesforce": "salesforce",
}

# Copilot Studio: bot.xml accesscontrolpolicy (number or name) → CP5.
ACCESS_POLICY = {"0": "link", "any": "link", "1": "specific_people", "chatbotreaders": "specific_people",
                 "copilotreaders": "specific_people", "2": "specific_people", "groupmembership": "specific_people",
                 "3": "link", "anymultitenant": "link"}
NO_AUTH = {"1", "none", "noauthentication"}
# Channel ids → CP9.
CHANNELS = (
    (("msteams", "teams", "microsoft365copilot", "m365copilot", "copilot"), "m365_teams"),
    (("sharepoint",), "sharepoint_page"),
    (("webchat", "directline", "customwebsite", "website", "demowebsite", "web"), "website"),
    (("facebook", "slack", "telegram", "twilio", "whatsapp", "line", "email", "omnichannel", "genesys", "kik",
      "groupme", "skype", "dynamics365customerservice"), "external_channel"),
)
KNOWLEDGE = (
    ("sharepoint", "sharepoint"), ("onedrive", "onedrive"), ("teams", "teams"), ("mailbox", "mailboxes"),
    ("outlook", "mailboxes"), ("graphconnector", "copilot_connectors"), ("connector", "copilot_connectors"),
    ("publicsite", "public_web"), ("website", "public_web"), ("bingsearch", "public_web"), ("web", "public_web"),
)
FILE_KNOWLEDGE = re.compile(r"file", re.IGNORECASE)
AUTONOMOUS_KIND = re.compile(r"externaltrigger|recurrence|schedule|ontimer", re.IGNORECASE)

N8N_INTERNAL = {"code", "function", "functionitem", "set", "if", "switch", "merge", "noop", "splitinbatches", "wait",
                "filter", "sort", "aggregate", "limit", "removeduplicates", "splitout", "summarize", "itemlists",
                "datetime", "crypto", "html", "xml", "markdown", "renamekeys", "comparedatasets", "stickynote",
                "executeworkflow", "respondtowebhook", "converttofile", "extractfromfile", "editimage"}
N8N_AI = re.compile(r"langchain\.(agent|lmchat|chainllm|embeddings|memory|vectorstore|outputparser|textsplitter|"
                    r"documentdefaultdataloader|toolcode|toolworkflow|toolthink)", re.IGNORECASE)


@dataclass
class Action:
    name: str
    connector: str              # canonical connector, or "http" / "mcp" / "flow" / "computer_use"
    custom: bool = False
    write: bool = False
    maker: bool | None = None   # True: the builder's account; False: each user's own sign-in; None: unknown
    location: str = ""


@dataclass
class Export:
    product: str                                    # copilot_studio | power_automate | n8n
    name: str = ""
    actions: list[Action] = field(default_factory=list)
    knowledge: list[tuple[str, str]] = field(default_factory=list)   # (CP3 value, location)
    uploaded_files: bool = False
    access: tuple[str, str] | None = None           # (CP5 value, location)
    channels: list[str] = field(default_factory=list)
    triggers: list[tuple[str, bool, str]] = field(default_factory=list)   # (description, autonomous, location)
    credentials: bool = False                       # n8n: nodes run with stored credentials
    notes: list[str] = field(default_factory=list)


# ── Entry point ──────────────────────────────────────────────────────────────────────────────
def parse(ext: str, data: bytes, approved: Iterable[str] = ()) -> Parsed:
    export = _read_zip(data) if ext == "zip" else _read_json(data)
    if export is None and ext == "json":
        # Not a format read by code (a custom GPT or Claude Project export, a config file…): read it as text,
        # so the extract step can still use it; nothing is "exact" then.
        doc = json.loads(data.decode("utf-8-sig"))
        return Parsed("text", [Section("the file", json.dumps(doc, indent=1, ensure_ascii=False)[:20_000])])
    if export is None:
        raise ParseError("I couldn't recognise this export. I can read Copilot Studio solutions, "
                         "Power Automate flows and n8n workflows.")
    parsed = Parsed(export.product, [Section("the export", describe(export))], findings(export, set(approved)))
    parsed.notes += export.notes
    return parsed


def _read_json(data: bytes) -> Export | None:
    try:
        doc = json.loads(data.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ParseError("This JSON file can't be read. It may be damaged.") from exc
    if isinstance(doc, list) and doc and isinstance(doc[0], dict) and "nodes" in doc[0]:
        doc = doc[0]
    if isinstance(doc, dict) and isinstance(doc.get("nodes"), list):
        return n8n(doc)
    if isinstance(doc, dict) and _flow_definition(doc) is not None:
        return power_automate([doc])
    return None


def _read_zip(data: bytes) -> Export | None:
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise ParseError("The file looks damaged, or it isn't a zip export.") from exc
    with zf:
        names = [n for n in zf.namelist() if not n.endswith("/")]
        lower = [n.lower() for n in names]
        if any(n.startswith(("bots/", "botcomponents/")) for n in lower):
            return copilot_studio(zf, names)
        flows = [n for n in names if re.search(r"(^|/)microsoft\.flow/flows/[^/]+/definition\.json$", n, re.I)
                 or re.match(r"^workflows/.+\.json$", n, re.I)]
        if flows:
            return power_automate([_json(zf, n) for n in flows])
        for n in names:
            if n.lower().endswith(".json"):
                doc = _json(zf, n)
                if isinstance(doc, dict) and isinstance(doc.get("nodes"), list):
                    return n8n(doc)
    return None


def _json(zf: zipfile.ZipFile, name: str) -> Any:
    try:
        return json.loads(zf.read(name).decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None


# ── Copilot Studio ───────────────────────────────────────────────────────────────────────────
_CONN_REF = re.compile(r'connectionreferencelogicalname="([^"]+)"[\s\S]*?<connectorid>([^<]+)</connectorid>', re.I)


def _xml_tag(text: str, tag: str) -> str | None:
    m = re.search(rf"<{tag}>\s*([^<]*?)\s*</{tag}>", text, re.IGNORECASE)
    return m.group(1) if m else None


def _walk(node: Any) -> Iterable[dict]:
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from _walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from _walk(v)


def _component_name(path: str) -> str:
    folder = path.split("/")[1] if "/" in path else path
    return folder.rsplit(".", 1)[-1] if "." in folder else folder


def _connector_of(connector_id: str) -> tuple[str, bool]:
    """'/providers/Microsoft.PowerApps/apis/shared_office365' → ('outlook', False); a non-shared id is custom."""
    m = API_ID.search(connector_id or "")
    api = (m.group(1) if m else connector_id or "").strip().lower()
    custom = not api.startswith("shared_")
    return CANONICAL.get(api, api.removeprefix("shared_")), custom


def copilot_studio(zf: zipfile.ZipFile, names: list[str]) -> Export:
    ex = Export("copilot_studio")
    refs: dict[str, tuple[str, bool]] = {}
    for n in names:
        low = n.lower()
        if low.endswith("customizations.xml"):
            text = zf.read(n).decode("utf-8", errors="replace")
            for logical, connector_id in _CONN_REF.findall(text):
                refs[logical.lower()] = _connector_of(connector_id)
    for n in names:
        low = n.lower()
        if low.startswith("bots/") and low.endswith("bot.xml"):
            text = zf.read(n).decode("utf-8", errors="replace")
            ex.name = ex.name or (_xml_tag(text, "name") or "")
            policy = (_xml_tag(text, "accesscontrolpolicy") or "").lower()
            auth = (_xml_tag(text, "authenticationmode") or "").lower()
            if policy in ACCESS_POLICY:
                ex.access = (ACCESS_POLICY[policy], "sharing settings")
            if auth in NO_AUTH:
                ex.access = ("link", "sign-in settings")
                ex.notes.append("It doesn't ask people to sign in, so anyone with the link can use it.")
        elif low.startswith("bots/") and low.endswith("configuration.json"):
            cfg = _json(zf, n) or {}
            ex.channels += _channels(cfg)
    for n in names:
        low = n.lower()
        if low.startswith("botcomponents/") and low.rsplit("/", 1)[-1] in ("data", "data.yaml", "data.yml"):
            _component(ex, n, zf.read(n).decode("utf-8", errors="replace"), refs)
        elif re.match(r"^workflows/.+\.json$", low):
            flow = power_automate([_json(zf, n)])
            label = flow.name or _component_name(n)
            for a in flow.actions:
                a.location = f"agent flow “{label}”, {a.location}"
            ex.actions += flow.actions
            ex.triggers += [(d, auto, f"agent flow “{label}”") for d, auto, _loc in flow.triggers]
            if flow.actions or flow.triggers:
                ex.actions.append(Action(label, "flow", location=f"agent flow “{label}”"))
    ex.channels = list(dict.fromkeys(ex.channels))
    return ex


def _channels(cfg: Any) -> list[str]:
    raw = []
    for d in _walk(cfg):
        for key in ("channels", "publishedChannels", "enabledChannels"):
            val = d.get(key)
            if isinstance(val, list):
                for c in val:
                    raw.append(c if isinstance(c, str) else (c.get("id") or c.get("channelId") or c.get("name") or "")
                               if isinstance(c, dict) else "")
            elif isinstance(val, dict):
                raw += [k for k, v in val.items() if v not in (False, None) and not (isinstance(v, dict) and
                                                                                      v.get("enabled") is False)]
    out = []
    for c in raw:
        cid = re.sub(r"[^a-z0-9]", "", str(c).lower())
        for ids, value in CHANNELS:
            if cid in ids or any(cid.startswith(i) for i in ids if len(i) > 4):
                out.append(value)
                break
    return out


def _component(ex: Export, path: str, text: str, refs: dict) -> None:
    try:
        doc = yaml.safe_load(text)
    except yaml.YAMLError:
        doc = None
    name = _component_name(path)
    for d in _walk(doc):
        kind = str(d.get("kind") or "")
        if not kind:
            continue
        top = doc if isinstance(doc, dict) else {}
        label = str(d.get("modelDisplayName") or d.get("displayName") or top.get("modelDisplayName") or name)
        where = f"action “{label}”"
        low = kind.lower()
        if low in ("invokeconnectoraction", "invokeconnectortaskaction"):
            ref = str(d.get("connectionReference") or "").lower()
            connector, custom = refs.get(ref) or _connector_of(str(d.get("connectorId") or ref))
            op = str(d.get("operationId") or "")
            mode = str((d.get("connectionProperties") or {}).get("mode") or "").lower()
            ex.actions.append(Action(label, connector, custom, bool(WRITE_OP.match(op)),
                                     {"maker": True, "invoker": False}.get(mode), where))
        elif low == "httprequestaction":
            method = str(d.get("method") or "GET").upper()
            ex.actions.append(Action(label, "http", True, method in WRITE_METHODS, None, where))
        elif low in ("invokeflowaction", "invokeflowtaskaction", "beginflowaction"):
            ex.actions.append(Action(label, "flow", location=where))
        elif "modelcontextprotocol" in low or "mcp" in low:
            ex.actions.append(Action(label, "mcp", True, location=where))
        elif "computeruse" in low:
            ex.actions.append(Action(label, "computer_use", write=True, location=where))
        elif "knowledgesource" in low:
            source = str((d.get("source") or {}).get("kind") or "") if isinstance(d.get("source"), dict) else ""
            src = source.lower()
            if FILE_KNOWLEDGE.search(src):
                ex.uploaded_files = True
                continue
            for needle, value in KNOWLEDGE:
                if needle in src:
                    ex.knowledge.append((value, f"knowledge source “{label}”"))
                    break
        elif AUTONOMOUS_KIND.search(low):
            ex.triggers.append((f"starts on its own ({kind})", True, f"trigger “{label}”"))
    if re.search(r"\bkind:\s*\w*File\w*Knowledge|\bkind:\s*FileAttachment", text):
        ex.uploaded_files = True


# ── Power Automate ───────────────────────────────────────────────────────────────────────────
def _flow_definition(doc: dict) -> dict | None:
    props = doc.get("properties") if isinstance(doc.get("properties"), dict) else doc
    definition = props.get("definition") if isinstance(props, dict) else None
    if isinstance(definition, dict) and ("triggers" in definition or "actions" in definition):
        return definition
    if "triggers" in doc and "actions" in doc:
        return doc
    return None


def _flow_actions(actions: dict) -> Iterable[tuple[str, dict]]:
    for name, a in (actions or {}).items():
        if not isinstance(a, dict):
            continue
        yield name, a
        yield from _flow_actions(a.get("actions") or {})
        yield from _flow_actions((a.get("else") or {}).get("actions") or {})
        yield from _flow_actions((a.get("default") or {}).get("actions") or {})
        for case in (a.get("cases") or {}).values():
            yield from _flow_actions((case or {}).get("actions") or {})


def _trigger_text(name: str, t: dict) -> tuple[str, bool]:
    kind = str(t.get("type") or "")
    sub = str(t.get("kind") or "").lower()
    if kind.lower() == "recurrence":
        rec = t.get("recurrence") or {}
        every = f" (every {rec.get('interval', 1)} {str(rec.get('frequency', '')).lower()})" if rec else ""
        return f"runs on a schedule{every}", True
    if kind.lower() == "request":
        if sub == "http":
            return "starts when another system calls its web address", True
        return "starts when someone runs it", False
    readable = name.replace("_", " ")
    return f"starts by itself: “{readable}”", True


def power_automate(docs: list[Any]) -> Export:
    ex = Export("power_automate")
    for doc in docs:
        if not isinstance(doc, dict):
            continue
        definition = _flow_definition(doc)
        if definition is None:
            continue
        props = doc.get("properties") if isinstance(doc.get("properties"), dict) else doc
        ex.name = ex.name or str(props.get("displayName") or "")
        refs = props.get("connectionReferences") or {}
        for name, t in (definition.get("triggers") or {}).items():
            if isinstance(t, dict):
                text, auto = _trigger_text(name, t)
                ex.triggers.append((text, auto, f"trigger “{name.replace('_', ' ')}”"))
        for name, a in _flow_actions(definition.get("actions") or {}):
            kind = str(a.get("type") or "").lower()
            inputs = a.get("inputs") if isinstance(a.get("inputs"), dict) else {}
            where = f"step “{name.replace('_', ' ')}”"
            if kind in ("openapiconnection", "apiconnection", "openapiconnectionwebhook"):
                host = inputs.get("host") or {}
                ref = refs.get(host.get("connectionName") or host.get("connection", {}).get("referenceName")
                               or host.get("connectionReferenceName") or "") or {}
                api_id = str(host.get("apiId") or (ref.get("api") or {}).get("name") or ref.get("id") or "")
                connector, custom = _connector_of(api_id if "/apis/" in api_id else f"/apis/{api_id}")
                op = str(host.get("operationId") or "")
                if not op and kind == "apiconnection":
                    op = str(inputs.get("method") or "get")
                runtime = str(ref.get("runtimeSource") or "").lower()
                ex.actions.append(Action(name, connector, custom, bool(WRITE_OP.match(op)) or op.upper() in
                                         WRITE_METHODS, runtime != "invoker", where))
            elif kind == "http":
                method = str(inputs.get("method") or "GET").upper()
                ex.actions.append(Action(name, "http", True, method in WRITE_METHODS, None, where))
            elif kind == "workflow":
                ex.actions.append(Action(name, "flow", location=where))
    return ex


# ── n8n ──────────────────────────────────────────────────────────────────────────────────────
def n8n(doc: dict) -> Export:
    ex = Export("n8n", name=str(doc.get("name") or ""))
    for node in doc.get("nodes") or []:
        if not isinstance(node, dict) or node.get("disabled"):
            continue
        ntype = str(node.get("type") or "")
        short = ntype.rsplit(".", 1)[-1]
        low = short.lower()
        name = str(node.get("name") or short)
        params = node.get("parameters") if isinstance(node.get("parameters"), dict) else {}
        where = f"node “{name}”"
        if node.get("credentials"):
            ex.credentials = True
        if low.endswith("trigger") or low in ("webhook", "cron", "interval"):
            if low in ("manualtrigger", "chattrigger", "executeworkflowtrigger"):
                ex.triggers.append(("starts when someone runs it or chats with it", False, where))
            elif low in ("scheduletrigger", "cron", "interval"):
                ex.triggers.append(("runs on a schedule", True, where))
            elif low == "webhook":
                ex.triggers.append(("starts when another system calls its web address", True, where))
            else:
                ex.triggers.append((f"starts by itself: “{name}”", True, where))
            continue
        if low in N8N_INTERNAL or N8N_AI.search(ntype):
            continue
        if low in ("httprequest", "httprequesttool"):
            method = str(params.get("method") or params.get("requestMethod") or "GET").upper()
            ex.actions.append(Action(name, "http", True, method in WRITE_METHODS, None, where))
        elif "mcp" in low:
            ex.actions.append(Action(name, "mcp", True, location=where))
        else:
            op = str(params.get("operation") or "")
            connector = CANONICAL.get(low.removesuffix("tool"), low.removesuffix("tool"))
            ex.actions.append(Action(name, connector, False, bool(WRITE_OP.match(op)), None, where))
    return ex


# ── Findings ─────────────────────────────────────────────────────────────────────────────────
ST5 = {"copilot_studio": "copilot_studio", "power_automate": "power_automate", "n8n": "n8n_make"}
PRODUCT_NAMES = {"copilot_studio": "Copilot Studio", "power_automate": "Power Automate", "n8n": "n8n"}


def _first(actions: list[Action], pred) -> Action | None:
    return next((a for a in actions if pred(a)), None)


def _m81(actions: list[Action], approved: set[str]) -> list[tuple[str, Action]]:
    out: dict[str, Action] = {}
    for a in actions:
        if a.connector == "http":
            value = "new_api"
        elif a.connector == "mcp":
            value = "mcp_server"
        elif a.connector in ("flow", "computer_use"):
            continue
        elif a.custom:
            value = "custom_connector"
        elif a.connector in approved:
            value = "approved_connector"
        else:
            value = "builtin_connector"
        out.setdefault(value, a)
    return list(out.items())


def findings(ex: Export, approved: set[str]) -> list[Finding]:
    """Exact ledger values, most important first (the confirmation card shows the first few)."""
    out: list[Finding] = []
    acts = ex.actions
    connectors = [a for a in acts if a.connector not in ("flow",)]
    writes = [a for a in acts if a.write]
    with_auth = [a for a in acts if a.maker is not None]

    if ex.product == "copilot_studio":
        if ex.access:
            out.append(Finding("CP5", ex.access[0], ex.access[1]))
        cp6: dict[str, Action | None] = {}
        for a in acts:
            key = {"http": "http_request", "mcp": "mcp_server", "flow": "agent_flow",
                   "computer_use": "computer_use"}.get(a.connector) or (
                "custom_connector" if a.custom else "power_platform_connectors")
            cp6.setdefault(key, a)
        if writes:
            cp6.setdefault("writes", writes[0])
        if cp6:
            first = next(iter(cp6.values()))
            out.append(Finding("CP6", list(cp6), first.location if first else "the export"))
        else:
            out.append(Finding("CP6", ["none"], "the export"))
        if with_auth:
            maker = _first(with_auth, lambda a: a.maker)
            out.append(Finding("CP7", "builder_account" if maker else "user_signin",
                               (maker or with_auth[0]).location))
        auto = [t for t in ex.triggers if t[1]]
        out.append(Finding("CP8", "autonomous_triggers" if auto else "chat_only",
                           auto[0][2] if auto else "the export"))
        if ex.channels:
            out.append(Finding("CP9", ex.channels, "channels"))
        if ex.knowledge:
            out.append(Finding("CP3", list(dict.fromkeys(v for v, _ in ex.knowledge)), ex.knowledge[0][1]))
        out.append(Finding("CP4", "yes" if ex.uploaded_files else "no", "knowledge sources"))
    if writes:
        out.append(Finding("AU1", "act", writes[0].location))
    out.append(Finding("ST5", ST5[ex.product], "the export"))
    if ex.product == "copilot_studio":
        out.append(Finding("CP1", "copilot_studio", "the export"))

    m81 = _m81(connectors, approved)
    if m81:
        out.append(Finding("M8.1", [v for v, _ in m81], m81[0][1].location))
    if connectors:
        out.append(Finding("M8.3", "write" if writes else "read", (writes or connectors)[0].location))
    if ex.product != "copilot_studio" and (acts or ex.triggers):
        out.append(Finding("M8.4", summary_line(ex), "the export"))
    if with_auth:
        maker = _first(with_auth, lambda a: a.maker)
        out.append(Finding("M8.6", "builder_account" if maker else "user_signin", (maker or with_auth[0]).location))
    elif ex.product == "n8n" and ex.credentials:
        out.append(Finding("M8.6", "builder_account", "stored credentials"))
    return out


def summary_line(ex: Export) -> str:
    parts = [t[0] for t in ex.triggers[:2]]
    write_names = list(dict.fromkeys(f"{a.name.replace('_', ' ')} ({a.connector})" for a in ex.actions if a.write))
    if write_names:
        parts.append("changes things through " + ", ".join(write_names[:4]))
    return "; ".join(parts) or "No triggers or actions found"


def describe(ex: Export) -> str:
    """The export as plain text for the extract step (no secrets: only names, connectors and settings)."""
    lines = [f"{PRODUCT_NAMES[ex.product]} export" + (f": {ex.name}" if ex.name else "")]
    for text, _auto, where in ex.triggers:
        lines.append(f"Trigger ({where}): {text}")
    for a in ex.actions:
        mode = {True: "builder's account", False: "user's own sign-in", None: "unknown sign-in"}[a.maker]
        lines.append(f"Action ({a.location}): {a.connector}{' (custom)' if a.custom else ''}, "
                     f"{'changes data' if a.write else 'reads'}, {mode}")
    for value, where in ex.knowledge:
        lines.append(f"Knowledge ({where}): {value}")
    if ex.access:
        lines.append(f"Who can use it: {ex.access[0]}")
    if ex.channels:
        lines.append("Channels: " + ", ".join(ex.channels))
    return "\n".join(lines)
