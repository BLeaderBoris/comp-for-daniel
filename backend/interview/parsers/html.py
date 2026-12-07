"""HTML prototypes and mock-ups → page structure plus the URLs its scripts call (session 09).

Knowledge map: "HTML is read as page structure plus the URLs its scripts call ... each URL is an integration (M8)".

Read by code:
- structure: title, headings, forms and their fields, buttons, navigation links (the text goes to the extract step);
- calls: `fetch(...)`, `axios.get/post(...)`, `XMLHttpRequest.open(...)`, `new WebSocket(...)`, `$.ajax({url})`,
  `$.get/post(...)` in inline scripts, and form `action` URLs. Script `src` URLs (libraries, CDNs) are not calls.
Exact findings:
- `M8.1` gets `new_api` when the page calls any API;
- `DS1` gets the systems recognised from the hosts it calls (Salesforce → crm, graph.microsoft.com → sharepoint …).
"""
from __future__ import annotations

import re
from html.parser import HTMLParser
from urllib.parse import urlparse

from backend.interview.parsers import Finding, Parsed, Section
from backend.interview.parsers.docs import _decode

_CALL_PATTERNS = (
    re.compile(r"""\bfetch\(\s*[`'"]([^`'"]+)[`'"]"""),
    re.compile(r"""\baxios(?:\.(?:get|post|put|patch|delete|request))?\(\s*[`'"]([^`'"]+)[`'"]"""),
    re.compile(r"""\.open\(\s*[`'"](?:GET|POST|PUT|PATCH|DELETE)[`'"]\s*,\s*[`'"]([^`'"]+)[`'"]""", re.IGNORECASE),
    re.compile(r"""\bnew\s+WebSocket\(\s*[`'"]([^`'"]+)[`'"]"""),
    re.compile(r"""\$\.(?:get|post|getJSON)\(\s*[`'"]([^`'"]+)[`'"]"""),
    re.compile(r"""\burl\s*:\s*[`'"]([^`'"]+)[`'"]"""),
)
# Host fragment → DS1 value (questions.yaml DS1 options).
HOST_SYSTEMS = (
    (("salesforce.com", "force.com", "hubspot", "dynamics.com", "crm"), "crm"),
    (("sap", "netsuite", "oracle", "priority-software", "erp"), "erp"),
    (("powerbi", "tableau", "looker", "qlik"), "bi"),
    (("sharepoint.com", "graph.microsoft.com", "onedrive"), "sharepoint"),
    (("outlook", "gmail", "mail."), "email"),
    (("slack.com", "teams.microsoft.com"), "chat"),
    (("servicenow", "atlassian.net", "jira", "zendesk", "freshdesk"), "ticketing"),
    (("github", "gitlab", "bitbucket"), "code"),
    (("workday", "bamboohr", "successfactors", "hibob"), "hr"),
)
MAX_ITEMS = 25
_VOID = frozenset({"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "wbr"})


class _Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title, self.headings, self.fields, self.buttons, self.links = "", [], [], [], []
        self.forms: list[str] = []
        self.scripts: list[str] = []
        self.text_bits: list[str] = []
        self._tag_stack: list[str] = []
        self._buf = ""

    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        if tag not in _VOID:
            self._tag_stack.append(tag)
            self._buf = ""
        if tag == "form" and a.get("action"):
            self.forms.append(a["action"])
        if tag in ("input", "select", "textarea"):
            if a.get("type") in ("hidden", "submit", "button"):
                if a.get("type") in ("submit", "button") and a.get("value"):
                    self.buttons.append(a["value"])
                return
            name = a.get("aria-label") or a.get("placeholder") or a.get("name") or a.get("id")
            if name:
                self.fields.append(name)

    def handle_endtag(self, tag):
        text = re.sub(r"\s+", " ", self._buf).strip()
        if tag == "title":
            self.title = text
        elif tag in ("h1", "h2", "h3") and text:
            self.headings.append(text)
        elif tag == "button" and text:
            self.buttons.append(text)
        elif tag == "a" and text and any(t in ("nav", "header") for t in self._tag_stack):
            self.links.append(text)
        elif tag == "label" and text:
            self.fields.append(text)
        if tag in self._tag_stack:          # pop to the matching tag (unclosed children included)
            while self._tag_stack.pop() != tag:
                pass
        self._buf = ""

    def handle_data(self, data):
        if self._tag_stack and self._tag_stack[-1] == "script":
            self.scripts.append(data)
            return
        if self._tag_stack and self._tag_stack[-1] == "style":
            return
        self._buf += data
        if data.strip():
            self.text_bits.append(data.strip())


def _unique(items: list[str]) -> list[str]:
    return list(dict.fromkeys(i for i in items if i))[:MAX_ITEMS]


def api_calls(scripts: list[str], forms: list[str]) -> list[str]:
    urls = []
    for script in scripts:
        for pattern in _CALL_PATTERNS:
            urls += [m.group(1).strip() for m in pattern.finditer(script)]
    urls += forms
    return _unique([u for u in urls if u and not u.startswith(("#", "javascript:", "mailto:"))])


def systems_for(urls: list[str]) -> list[str]:
    found = []
    for url in urls:
        host = (urlparse(url).netloc or "").lower()
        if not host:
            continue
        for fragments, system in HOST_SYSTEMS:
            if any(f in host for f in fragments) and system not in found:
                found.append(system)
    return found


def parse(data: bytes) -> Parsed:
    page = _Page()
    page.feed(_decode(data))
    page.close()
    calls = api_calls(page.scripts, page.forms)
    lines = []
    if page.title:
        lines.append(f"Title: {page.title}")
    for label, items in (("Headings", page.headings), ("Navigation", page.links), ("Form fields", page.fields),
                         ("Buttons", page.buttons)):
        if items:
            lines.append(f"{label}: {', '.join(_unique(items))}")
    visible = " ".join(page.text_bits)
    if visible:
        lines.append(f"Visible text: {visible[:3000]}")
    sections = [Section("the page", "\n".join(lines))]
    if calls:
        sections.append(Section("its scripts", "Calls these URLs: " + ", ".join(calls)))

    findings = []
    if calls:
        findings.append(Finding("M8.1", ["new_api"], "its scripts", quote=calls[0]))
        systems = systems_for(calls)
        if systems:
            findings.append(Finding("DS1", systems, "its scripts", quote=", ".join(calls[:3])))
    parsed = Parsed("prototype", sections, findings)
    if calls:
        parsed.notes.append(f"The page calls {len(calls)} address{'es' if len(calls) != 1 else ''}; "
                            "each one is a connection to check.")
    return parsed
