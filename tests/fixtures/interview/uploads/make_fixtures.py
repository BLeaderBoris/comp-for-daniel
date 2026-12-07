"""Builds the small upload fixtures used by tests/test_interview_uploads.py (session 09).

The files are committed; run this only to change them:

    python tests/fixtures/interview/uploads/make_fixtures.py

Everything is fake: names, ID numbers (valid check digit, not real people), URLs and connectors.
"""
from __future__ import annotations

import json
import struct
import zipfile
import zlib
from pathlib import Path

HERE = Path(__file__).parent
FIXED_DATE = (2026, 11, 17, 0, 0, 0)   # stable zip timestamps


def _zip(path: Path, files: dict[str, str | bytes]) -> None:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, body in files.items():
            info = zipfile.ZipInfo(name, FIXED_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, body.encode("utf-8") if isinstance(body, str) else body)


# ── Deck (.pptx) ─────────────────────────────────────────────────────────────────────────────
A = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
P = 'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"'


def _slide(*paragraphs: str) -> str:
    ps = "".join(f"<a:p><a:r><a:t>{t}</a:t></a:r></a:p>" for t in paragraphs)
    return (f'<?xml version="1.0" encoding="UTF-8"?><p:sld {A} {P}><p:cSld><p:spTree><p:sp><p:txBody>{ps}'
            f"</p:txBody></p:sp></p:spTree></p:cSld></p:sld>")


def deck() -> None:
    _zip(HERE / "deck.pptx", {
        "[Content_Types].xml": "<Types/>",
        "ppt/presentation.xml": f"<p:presentation {P}/>",
        "ppt/slides/slide1.xml": _slide("Invoice helper", "Finance operations, 2026"),
        "ppt/slides/slide2.xml": _slide("The problem", "Every invoice is retyped from PDF into SAP by hand."),
        "ppt/slides/slide3.xml": _slide("Who and how much",
                                        "12 people in accounts payable spend about 3 hours a week each on it."),
        "ppt/notesSlides/notesSlide3.xml": _slide("Ask the CFO for budget", "3"),
    })


def big_deck() -> None:
    _zip(HERE / "big_deck.pptx", {f"ppt/slides/slide{i}.xml": _slide(f"Slide {i} text") for i in range(1, 26)})


# ── Document (.docx) ─────────────────────────────────────────────────────────────────────────
W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def _para(text: str, style: str | None = None) -> str:
    ppr = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
    return f"<w:p>{ppr}<w:r><w:t>{text}</w:t></w:r></w:p>"


def document() -> None:
    body = "".join([
        _para("Contract review assistant"),
        _para("Goals", "Heading1"),
        _para("Legal reviews about 40 supplier contracts a month and wants a first-pass summary."),
        _para("Users", "Heading1"),
        _para("The five people on the legal team would use it."),
    ])
    _zip(HERE / "spec.docx", {
        "[Content_Types].xml": "<Types/>",
        "word/document.xml": f'<?xml version="1.0" encoding="UTF-8"?><w:document {W}><w:body>{body}</w:body></w:document>',
    })


# ── PDF ──────────────────────────────────────────────────────────────────────────────────────
def _pdf(pages: list[str]) -> bytes:
    objs: list[bytes] = []
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(len(pages)))
    objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objs.append(f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode())
    font = 3 + 2 * len(pages)
    for i, text in enumerate(pages):
        stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {4 + 2 * i} 0 R "
                    f"/Resources << /Font << /F1 {font} 0 R >> >> >>".encode())
        objs.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for n, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{n} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def pdf() -> None:
    (HERE / "brief.pdf").write_bytes(_pdf(["Support ticket triage idea", "Tickets come from ServiceNow every day"]))


# ── Spreadsheets ─────────────────────────────────────────────────────────────────────────────
BASELINE_ROWS = [("2026-10-05", "Invoice", "30"), ("2026-10-06", "Invoice", "30"), ("2026-10-12", "Credit note", "30"),
                 ("2026-10-13", "Invoice", "30"), ("2026-10-19", "Invoice", "30"), ("2026-10-20", "Invoice", "30"),
                 ("2026-10-26", "Invoice", "30"), ("2026-11-01", "Invoice", "30")]


def csv_files() -> None:
    lines = ["Date,Document type,Handling minutes"] + [",".join(r) for r in BASELINE_ROWS]
    (HERE / "baseline.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    sample = ["Customer,ID number,Request",
              "Noa Levi,123456782,Change of address",
              "Avi Cohen,000000018,Refund request"]
    (HERE / "sample_with_id.csv").write_text("\n".join(sample) + "\n", encoding="utf-8")
    (HERE / "anonymous.csv").write_text("Request,Channel\nChange of address,Email\nRefund request,Phone\n",
                                        encoding="utf-8")


def xlsx() -> None:
    S = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    R = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
    strings = ["Date", "Document type", "Handling minutes", "Invoice", "Credit note"]
    sst = "".join(f"<si><t>{s}</t></si>" for s in strings)

    def cell(ref: str, value: str) -> str:
        if value in strings:
            return f'<c r="{ref}" t="s"><v>{strings.index(value)}</v></c>'
        return f'<c r="{ref}"><v>{value}</v></c>'

    rows = [("Date", "Document type", "Handling minutes")] + BASELINE_ROWS
    xml_rows = "".join(f'<row r="{i}">' + "".join(cell(f"{col}{i}", v) for col, v in zip("ABC", r)) + "</row>"
                       for i, r in enumerate(rows, 1))
    _zip(HERE / "baseline.xlsx", {
        "[Content_Types].xml": "<Types/>",
        "xl/workbook.xml": f'<workbook {S} {R}><sheets><sheet name="October" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": ('<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                                       '<Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>'),
        "xl/sharedStrings.xml": f"<sst {S}>{sst}</sst>",
        "xl/worksheets/sheet1.xml": f"<worksheet {S}><sheetData>{xml_rows}</sheetData></worksheet>",
    })


# ── HTML prototype ───────────────────────────────────────────────────────────────────────────
def html() -> None:
    (HERE / "prototype.html").write_text("""<!doctype html>
<html><head><title>Order lookup</title>
<script src="https://cdnjs.cloudflare.com/ajax/libs/react/18.3.1/umd/react.production.min.js"></script>
<style>body { font-family: sans-serif }</style></head>
<body>
<header><nav><a href="#">Orders</a><a href="#">Customers</a></nav></header>
<h1>Find an order</h1>
<form action="/api/search"><label>Order number</label><input name="order" placeholder="Order number">
<input type="hidden" name="csrf" value="x"><button>Search</button></form>
<script>
  fetch("https://contoso.my.salesforce.com/services/data/v60.0/query?q=SELECT+Id+FROM+Order");
  axios.post('/api/orders/notes', {note: 'x'});
</script>
</body></html>
""", encoding="utf-8")


# ── Agent and flow exports ───────────────────────────────────────────────────────────────────
def copilot_studio() -> None:
    _zip(HERE / "copilot_studio_solution.zip", {
        "solution.xml": "<ImportExportXml><SolutionManifest><UniqueName>HRHelper</UniqueName></SolutionManifest></ImportExportXml>",
        "customizations.xml": """<ImportExportXml><connectionreferences>
  <connectionreference connectionreferencelogicalname="cr_hr_office365">
    <connectionreferencedisplayname>Office 365 Outlook</connectionreferencedisplayname>
    <connectorid>/providers/Microsoft.PowerApps/apis/shared_office365</connectorid>
  </connectionreference>
  <connectionreference connectionreferencelogicalname="cr_hr_contosoorders">
    <connectorid>/providers/Microsoft.PowerApps/apis/cr123_5Fcontoso-20orders</connectorid>
  </connectionreference>
</connectionreferences></ImportExportXml>""",
        "bots/cr_hrhelper/bot.xml": """<bot schemaname="cr_hrhelper"><name>HR Helper</name>
  <authenticationmode>2</authenticationmode><accesscontrolpolicy>2</accesscontrolpolicy></bot>""",
        "bots/cr_hrhelper/configuration.json": json.dumps(
            {"channels": [{"channelId": "msteams"}, {"channelId": "Microsoft365Copilot"}]}),
        "botcomponents/cr_hrhelper.topic.Greeting/data": """kind: AdaptiveDialog
beginDialog:
  kind: OnRecognizedIntent
  id: main
  actions:
    - kind: SendActivity
      activity: Hello!
""",
        "botcomponents/cr_hrhelper.action.SendEmail/data": """kind: TaskDialog
modelDisplayName: Send an email
action:
  kind: InvokeConnectorTaskAction
  connectionReference: cr_hr_office365
  operationId: SendEmailV2
  connectionProperties:
    mode: Maker
""",
        "botcomponents/cr_hrhelper.action.GetOrders/data": """kind: TaskDialog
modelDisplayName: Look up an order
action:
  kind: InvokeConnectorTaskAction
  connectionReference: cr_hr_contosoorders
  operationId: GetOrder
  connectionProperties:
    mode: Invoker
""",
        "botcomponents/cr_hrhelper.knowledge.Policies/data": """kind: KnowledgeSourceConfiguration
modelDisplayName: HR policies site
source:
  kind: SharePointSearchSource
  site: https://contoso.sharepoint.com/sites/hr
""",
    })


def power_automate() -> None:
    flow = {
        "name": "a1b2", "properties": {
            "displayName": "Weekly overdue invoices",
            "connectionReferences": {
                "shared_sharepointonline": {"api": {"name": "shared_sharepointonline"}, "runtimeSource": "embedded"},
                "shared_office365": {"api": {"name": "shared_office365"}, "runtimeSource": "embedded"},
            },
            "definition": {
                "triggers": {"Recurrence": {"type": "Recurrence", "recurrence": {"frequency": "Week", "interval": 1}}},
                "actions": {
                    "Get_items": {"type": "OpenApiConnection", "inputs": {"host": {
                        "connectionName": "shared_sharepointonline", "operationId": "GetItems",
                        "apiId": "/providers/Microsoft.PowerApps/apis/shared_sharepointonline"}}},
                    "Apply_to_each": {"type": "Foreach", "actions": {
                        "Condition": {"type": "If", "actions": {
                            "Send_an_email": {"type": "OpenApiConnection", "inputs": {"host": {
                                "connectionName": "shared_office365", "operationId": "SendEmailV2",
                                "apiId": "/providers/Microsoft.PowerApps/apis/shared_office365"}}}},
                            "else": {"actions": {}}}}},
                },
            },
        },
    }
    (HERE / "power_automate_flow.json").write_text(json.dumps(flow, indent=2), encoding="utf-8")


def n8n() -> None:
    wf = {"name": "Lead enrichment", "nodes": [
        {"name": "Every morning", "type": "n8n-nodes-base.scheduleTrigger", "parameters": {}},
        {"name": "Get leads", "type": "n8n-nodes-base.hubspot", "parameters": {"resource": "contact", "operation": "getAll"},
         "credentials": {"hubspotApi": {"id": "1", "name": "HubSpot"}}},
        {"name": "Enrich", "type": "n8n-nodes-base.httpRequest", "parameters": {"method": "POST", "url": "https://api.example.com/enrich"}},
        {"name": "Tidy", "type": "n8n-nodes-base.set", "parameters": {}},
        {"name": "Update lead", "type": "n8n-nodes-base.hubspot", "parameters": {"resource": "contact", "operation": "upsert"},
         "credentials": {"hubspotApi": {"id": "1", "name": "HubSpot"}}},
    ], "connections": {}}
    (HERE / "n8n_workflow.json").write_text(json.dumps(wf, indent=2), encoding="utf-8")


# ── Screenshot (.png) ────────────────────────────────────────────────────────────────────────
def png() -> None:
    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)
    raw = b"\x00\xff\xff\xff"   # one white pixel
    data = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
    (HERE / "screenshot.png").write_bytes(data)


if __name__ == "__main__":
    for build in (deck, big_deck, document, pdf, csv_files, xlsx, html, copilot_studio, power_automate, n8n, png):
        build()
    print("fixtures written to", HERE)
