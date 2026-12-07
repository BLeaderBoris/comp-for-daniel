"""Tests for interview uploads (session 09): the parsers, the PII gate and the upload actions.

S3 and Comprehend are small fakes; DynamoDB is the API tests' FakeScanTable and the LLM is scripted, so nothing
touches AWS. Fixtures: tests/fixtures/interview/uploads (built by make_fixtures.py there). Run from the repo root:

    python -m pytest tests/test_interview_uploads.py -q
"""
import io
import json
import unittest
from pathlib import Path
from unittest import mock

from agent import config
from backend.interview import gating, knowledge as kn, ledger, llm, pii_scan, tier, uploads
from backend.interview.parsers import ParseError, Parsed, Section, agent_exports, image, parse, split_marked
from test_interview_api import DANA, OMER, ApiTestCase

FIXTURES = Path(__file__).parent / "fixtures" / "interview" / "uploads"
CFG = {"max_pages": 20, "max_rows": 200, "approved_connectors": ["sharepoint", "outlook"]}
BUCKET = "test-uploads"


def fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def findings(parsed) -> dict:
    return {f.question_id: f.value for f in parsed.findings}


# ── Parsers ──────────────────────────────────────────────────────────────────────────────────
class DocsParserTest(unittest.TestCase):
    def test_pptx_one_section_per_slide_with_notes(self):
        p = parse("deck.pptx", fixture("deck.pptx"), CFG)
        self.assertEqual(p.kind, "deck")
        self.assertEqual([s.location for s in p.sections], ["slide 1", "slide 2", "slide 3"])
        self.assertIn("3 hours a week", p.sections[2].text)
        self.assertIn("Notes: Ask the CFO for budget", p.sections[2].text)
        self.assertEqual(p.notes, [])

    def test_big_deck_reads_first_n_slides_and_says_so(self):
        p = parse("big_deck.pptx", fixture("big_deck.pptx"), {**CFG, "max_pages": 20})
        self.assertEqual(len(p.sections), 20)
        self.assertEqual(p.sections[-1].location, "slide 20")
        self.assertTrue(p.truncated)
        self.assertEqual(p.notes, ["It has 25 slides; I read the first 20."])

    def test_docx_sections_follow_headings(self):
        p = parse("spec.docx", fixture("spec.docx"), CFG)
        self.assertEqual([s.location for s in p.sections], ["the opening", "section “Goals”", "section “Users”"])
        self.assertIn("40 supplier contracts", p.sections[1].text)

    def test_pdf_pages(self):
        p = parse("brief.pdf", fixture("brief.pdf"), CFG)
        self.assertEqual([s.location for s in p.sections], ["page 1", "page 2"])
        self.assertIn("ServiceNow", p.sections[1].text)

    def test_damaged_office_file(self):
        with self.assertRaises(ParseError):
            parse("deck.pptx", b"not a zip", CFG)

    def test_text_cap_and_split_round_trip(self):
        p = Parsed("deck", [Section("slide 1", "a" * 50), Section("slide 2", "b" * 50)])
        text = p.text(10_000)
        self.assertEqual([(s.location, s.text) for s in split_marked(text)],
                         [("slide 1", "a" * 50), ("slide 2", "b" * 50)])
        short = Parsed("deck", [Section("slide 1", "a" * 50), Section("slide 2", "b" * 500)])
        self.assertNotIn("slide 2", short.text(100))
        self.assertTrue(short.truncated)


class TabularParserTest(unittest.TestCase):
    def test_csv_weekly_hours_baseline(self):
        p = parse("baseline.csv", fixture("baseline.csv"), CFG)
        self.assertEqual(p.kind, "spreadsheet")
        # 8 rows × 30 minutes = 4 hours over 4 weeks (Oct 5 – Nov 1) = 1 hour a week.
        self.assertEqual(findings(p), {"VL2": 1.0})
        self.assertIn("8 rows", p.sections[0].text)
        self.assertIn("about 4.0 weeks", p.sections[0].text)

    def test_xlsx_matches_csv(self):
        p = parse("baseline.xlsx", fixture("baseline.xlsx"), CFG)
        self.assertEqual(findings(p), {"VL2": 1.0})
        self.assertIn("Credit note", p.sections[0].text)

    def test_no_time_column_no_finding(self):
        self.assertEqual(parse("anonymous.csv", fixture("anonymous.csv"), CFG).findings, [])

    def test_empty_sheet(self):
        with self.assertRaises(ParseError):
            parse("empty.csv", b"\n\n", CFG)


class HtmlParserTest(unittest.TestCase):
    def test_structure_and_called_urls(self):
        p = parse("prototype.html", fixture("prototype.html"), CFG)
        self.assertEqual(p.kind, "prototype")
        page = p.sections[0].text
        self.assertIn("Title: Order lookup", page)
        self.assertIn("Form fields: Order number", page)
        self.assertNotIn("csrf", page)
        calls = p.sections[1].text
        self.assertIn("contoso.my.salesforce.com", calls)
        self.assertIn("/api/orders/notes", calls)
        self.assertIn("/api/search", calls)          # the form action
        self.assertNotIn("cdnjs", calls)             # a library, not a call
        self.assertEqual(findings(p), {"M8.1": ["new_api"], "DS1": ["crm"]})

    def test_static_page_has_no_integrations(self):
        p = parse("page.html", b"<html><title>Hi</title><h1>Hello</h1><img src=x.png><p>text</p></html>", CFG)
        self.assertEqual(p.findings, [])
        self.assertIn("Headings: Hello", p.sections[0].text)


class AgentExportParserTest(unittest.TestCase):
    def test_copilot_studio_solution_exact(self):
        p = parse("copilot_studio_solution.zip", fixture("copilot_studio_solution.zip"), CFG)
        self.assertEqual(p.kind, "copilot_studio")
        f = findings(p)
        self.assertEqual(f["CP5"], "specific_people")                       # accesscontrolpolicy 2: group membership
        self.assertEqual(set(f["CP6"]), {"power_platform_connectors", "custom_connector", "writes"})
        self.assertEqual(f["CP7"], "builder_account")                       # Send an email runs as the maker
        self.assertEqual(f["CP8"], "chat_only")
        self.assertEqual(f["CP9"], ["m365_teams"])
        self.assertEqual(f["CP3"], ["sharepoint"])
        self.assertEqual(f["CP4"], "no")
        self.assertEqual((f["ST5"], f["CP1"], f["AU1"]), ("copilot_studio", "copilot_studio", "act"))
        self.assertEqual(set(f["M8.1"]), {"approved_connector", "custom_connector"})
        self.assertEqual(f["M8.6"], "builder_account")
        by_q = {x.question_id: x for x in p.findings}
        self.assertEqual(by_q["CP7"].location, "action “Send an email”")
        self.assertEqual(by_q["CP5"].location, "sharing settings")
        self.assertTrue(all(x.confidence == 1.0 for x in p.findings))

    def test_copilot_studio_invoker_only_and_triggers(self):
        import zipfile
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("bots/b/bot.xml", "<bot><accesscontrolpolicy>ChatbotReaders</accesscontrolpolicy>"
                                          "<authenticationmode>None</authenticationmode></bot>")
            zf.writestr("botcomponents/b.action.Read/data", "kind: TaskDialog\naction:\n  kind: InvokeConnectorTaskAction\n"
                                                            "  connectionReference: x\n  connectorId: /apis/shared_sharepointonline\n"
                                                            "  operationId: GetItems\n  connectionProperties:\n    mode: Invoker\n")
            zf.writestr("botcomponents/b.trigger.Daily/data", "kind: ExternalTriggerConfiguration\n")
            zf.writestr("bots/b/configuration.json", json.dumps({"channels": ["webchat"]}))
        f = findings(parse("x.zip", buf.getvalue(), CFG))
        self.assertEqual(f["CP5"], "link")              # no sign-in: anyone with the link
        self.assertEqual(f["CP6"], ["power_platform_connectors"])
        self.assertEqual(f["CP7"], "user_signin")
        self.assertEqual(f["CP8"], "autonomous_triggers")
        self.assertEqual(f["CP9"], ["website"])
        self.assertNotIn("AU1", f)

    def test_power_automate_flow(self):
        p = parse("power_automate_flow.json", fixture("power_automate_flow.json"), CFG)
        f = findings(p)
        self.assertEqual(p.kind, "power_automate")
        self.assertEqual(f["ST5"], "power_automate")
        self.assertEqual(f["M8.1"], ["approved_connector"])        # SharePoint and Outlook are approved in the pack
        self.assertEqual(f["M8.3"], "write")                        # Send an email, nested in a loop and a condition
        self.assertEqual(f["M8.6"], "builder_account")              # runtimeSource: embedded
        self.assertIn("runs on a schedule (every 1 week)", f["M8.4"])
        self.assertEqual(f["AU1"], "act")
        self.assertNotIn("CP6", f)

    def test_power_automate_invoker_connections(self):
        flow = json.loads(fixture("power_automate_flow.json"))
        for ref in flow["properties"]["connectionReferences"].values():
            ref["runtimeSource"] = "invoker"
        f = findings(parse("f.json", json.dumps(flow).encode(), CFG))
        self.assertEqual(f["M8.6"], "user_signin")

    def test_n8n_workflow(self):
        f = findings(parse("n8n_workflow.json", fixture("n8n_workflow.json"), CFG))
        self.assertEqual(f["ST5"], "n8n_make")
        self.assertEqual(set(f["M8.1"]), {"builtin_connector", "new_api"})
        self.assertEqual(f["M8.3"], "write")                        # POST + upsert
        self.assertEqual(f["M8.6"], "builder_account")              # stored credentials
        self.assertIn("runs on a schedule", f["M8.4"])

    def test_unknown_json_is_read_as_text(self):
        p = parse("gpt.json", b'{"name": "Policy bot", "instructions": "Answer HR questions"}', CFG)
        self.assertEqual(p.kind, "text")
        self.assertEqual(p.findings, [])
        self.assertIn("Answer HR questions", p.sections[0].text)
        with self.assertRaises(ParseError):
            parse("bad.json", b"{not json", CFG)

    def test_unknown_zip(self):
        import zipfile
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("readme.txt", "hi")
        with self.assertRaises(ParseError):
            parse("x.zip", buf.getvalue(), CFG)

    def test_write_operations(self):
        for op in ("SendEmailV2", "CreateItem", "PostMessageToConversation", "upsert", "DeleteFile"):
            self.assertTrue(agent_exports.WRITE_OP.match(op), op)
        for op in ("GetItems", "GetOrder", "ListRows", "getAll", "SearchUsers"):
            self.assertFalse(agent_exports.WRITE_OP.match(op), op)


class ImageParserTest(unittest.TestCase):
    def test_png(self):
        p = parse("screenshot.png", fixture("screenshot.png"), CFG)
        self.assertEqual(p.kind, "screenshot")
        self.assertEqual(p.image[0], "png")
        self.assertEqual(p.sections, [])

    def test_wrong_bytes(self):
        with self.assertRaises(ParseError):
            parse("shot.png", b"GIF89a....", CFG)

    def test_describe_uses_the_interview_model_with_an_image_block(self):
        fake = mock.MagicMock()
        fake.converse.return_value = {"output": {"message": {"content": [{"text": "Screen: SAP. Steps: retype."}]}}}
        with mock.patch.object(llm, "_client", return_value=fake):
            text = image.describe("png", fixture("screenshot.png"))
        self.assertEqual(text, "Screen: SAP. Steps: retype.")
        kwargs = fake.converse.call_args.kwargs
        self.assertEqual(kwargs["modelId"], config.INTERVIEW_MODEL_ID)
        block = kwargs["messages"][0]["content"][0]["image"]
        self.assertEqual(block["format"], "png")
        self.assertEqual(block["source"]["bytes"], fixture("screenshot.png"))

    def test_describe_never_raises(self):
        with mock.patch.object(llm, "_client", side_effect=RuntimeError("boom")):
            self.assertEqual(image.describe("png", b"x"), "")


# ── PII scan ─────────────────────────────────────────────────────────────────────────────────
class FakeComprehend:
    """contains_pii_entities: NAME when a capitalised "Noa Levi" is in the text; detect: its offsets."""

    def __init__(self, fail=False):
        self.fail = fail
        self.calls = []

    def contains_pii_entities(self, Text, LanguageCode):
        self.calls.append(("contains", Text))
        if self.fail:
            raise RuntimeError("AccessDeniedException")
        labels = [{"Name": "NAME", "Score": 0.99}] if "Noa Levi" in Text else []
        if "2026-11-17" in Text:
            labels.append({"Name": "DATE_TIME", "Score": 0.99})
        return {"Labels": labels}

    def detect_pii_entities(self, Text, LanguageCode):
        self.calls.append(("detect", Text))
        if self.fail:
            raise RuntimeError("AccessDeniedException")
        out, start = [], Text.find("Noa Levi")
        if start >= 0:
            out.append({"Type": "NAME", "BeginOffset": start, "EndOffset": start + 8, "Score": 0.99})
        return {"Entities": out}


class PiiScanTest(unittest.TestCase):
    def setUp(self):
        self.comprehend = FakeComprehend()
        p = mock.patch.object(pii_scan, "_client", return_value=self.comprehend)
        p.start()
        self.addCleanup(p.stop)

    def test_israeli_id_check_digit(self):
        self.assertTrue(pii_scan.israeli_id_ok("123456782"))
        self.assertTrue(pii_scan.israeli_id_ok("000000018"))
        self.assertFalse(pii_scan.israeli_id_ok("123456789"))
        self.assertFalse(pii_scan.israeli_id_ok("000000000"))

    def test_local_detectors(self):
        text = "Call 054-123-4567 or noa@example.com. ID 123456782, card 4111 1111 1111 1111. Revenue 1,000,000 in 2026."
        self.assertEqual({e.type for e in pii_scan.local_entities(text)},
                         {"PHONE", "EMAIL", "ISRAELI_ID", "CREDIT_DEBIT_NUMBER"})
        self.assertEqual(pii_scan.local_entities("Order 123456789 shipped; 12 people, 3 hours a week."), [])

    def test_scan_uses_comprehend_and_local(self):
        r = pii_scan.scan("Noa Levi, 123456782", {})
        self.assertEqual(r.types, ["ISRAELI_ID", "NAME"])
        self.assertEqual(r.plain(), ["ID numbers", "names"])
        self.assertEqual(r.details(), ["national_id", "name"])
        self.assertTrue(r.strong())
        self.assertEqual(self.comprehend.calls[0][0], "contains")

    def test_ignored_types_and_clean_text(self):
        r = pii_scan.scan("Meeting on 2026-11-17 about invoices", {"ignore": ["DATE_TIME"]})
        self.assertFalse(r.found)
        self.assertTrue(r.scanned)

    def test_hebrew_id_found_without_comprehend(self):
        r = pii_scan.scan("ת.ז. 123456782 של הלקוחה", {})
        self.assertEqual(r.types, ["ISRAELI_ID"])

    def test_comprehend_failure_is_unchecked(self):
        self.comprehend.fail = True
        r = pii_scan.scan("plain text", {})
        self.assertFalse(r.scanned)
        self.assertFalse(r.found)

    def test_redact(self):
        text, r = pii_scan.redact("Customer Noa Levi, ID 123456782, wants a refund", {})
        self.assertEqual(text, "Customer [PII:NAME], ID [PII:ISRAELI_ID], wants a refund")
        self.assertEqual(set(r.types), {"NAME", "ISRAELI_ID"})


# ── Upload actions ───────────────────────────────────────────────────────────────────────────
class FakeS3:
    def __init__(self):
        self.objects: dict[str, bytes] = {}
        self.deleted: list[str] = []

    def generate_presigned_url(self, op, Params, ExpiresIn):
        assert op == "put_object" and Params["Bucket"] == BUCKET
        return f"https://{BUCKET}.s3.example/{Params['Key']}?X-Amz-Signature=x"

    def head_object(self, Bucket, Key):
        if Key not in self.objects:
            raise RuntimeError("404 Not Found")
        return {"ContentLength": len(self.objects[Key])}

    def get_object(self, Bucket, Key):
        return {"Body": io.BytesIO(self.objects[Key])}

    def delete_object(self, Bucket, Key):
        self.deleted.append(Key)
        self.objects.pop(Key, None)


class UploadApiTestCase(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.s3 = FakeS3()
        self.comprehend = FakeComprehend()
        self._patch(uploads, "_s3", return_value=self.s3)
        self._patch(pii_scan, "_client", return_value=self.comprehend)
        self._patch(config, "UPLOADS_BUCKET", new=BUCKET)
        self.extract_calls = []
        self.extract_updates = []
        self._patch(llm, "extract", side_effect=self._extract)
        self.iid = self.start()["initiative_id"]

    def _extract(self, k, summary, turns, message, open_ids, asked_question_ids=None):
        self.extract_calls.append({"message": message, "open": list(open_ids), "asked": asked_question_ids})
        return llm.ExtractResult(list(self.extract_updates), "en", False)

    def put(self, name, data=None, claims=DANA):
        data = fixture(name) if data is None else data
        status, body = self.post(claims, action="interview_upload_url", initiative_id=self.iid, filename=name,
                                 size=len(data))
        self.assertEqual(status, 200, body)
        self.s3.objects[body["s3_key"]] = data
        return body["s3_key"]

    def done(self, key, claims=DANA, **extra):
        return self.post(claims, action="interview_upload_done", initiative_id=self.iid, s3_key=key, **extra)

    def rows(self):
        return ledger.get_ledger(self.iid)


class UploadUrlTest(UploadApiTestCase):
    def test_presigned_put_under_the_initiative(self):
        status, body = self.post(DANA, action="interview_upload_url", initiative_id=self.iid,
                                 filename="../My deck.pptx", size=1000)
        self.assertEqual(status, 200, body)
        self.assertTrue(body["s3_key"].startswith(f"uploads/interview/{self.iid}/"))
        self.assertTrue(body["s3_key"].endswith("/My deck.pptx"))
        self.assertIn("X-Amz-Signature", body["upload_url"])
        self.assertEqual(body["limits"]["max_mb"], 10)
        self.assertIn(".pptx", body["limits"]["accept"])

    def test_limits_only_without_a_filename(self):
        status, body = self.post(DANA, action="interview_upload_url", initiative_id=self.iid)
        self.assertEqual(status, 200)
        self.assertNotIn("upload_url", body)
        self.assertFalse(body["limits"]["keep_files"])

    def test_type_size_and_owner_checks(self):
        status, body = self.post(DANA, action="interview_upload_url", initiative_id=self.iid, filename="x.exe", size=1)
        self.assertEqual(status, 400)
        self.assertIn("can't take .exe", body["error"])
        status, _ = self.post(DANA, action="interview_upload_url", initiative_id=self.iid, filename="x.pdf",
                              size=11 * 1024 * 1024)
        self.assertEqual(status, 413)
        status, _ = self.post(OMER, action="interview_upload_url", initiative_id=self.iid, filename="x.pdf", size=1)
        self.assertEqual(status, 403)

    def test_no_bucket(self):
        with mock.patch.object(config, "UPLOADS_BUCKET", ""):
            status, _ = self.post(DANA, action="interview_upload_url", initiative_id=self.iid, filename="x.pdf", size=1)
        self.assertEqual(status, 503)


class CopilotExportUploadTest(UploadApiTestCase):
    def test_export_fills_cp5_cp6_cp7_exactly_and_the_tier_updates(self):
        before = tier.compute_tier(self.k, self.pack, self.rows()).tier
        key = self.put("copilot_studio_solution.zip")
        status, body = self.done(key)
        self.assertEqual(status, 200, body)

        rows = self.rows()
        self.assertEqual(rows["CP5"]["value"], "specific_people")
        self.assertEqual(set(rows["CP6"]["value"]), {"power_platform_connectors", "custom_connector", "writes"})
        self.assertEqual(rows["CP7"]["value"], "builder_account")
        for qid in ("CP5", "CP6", "CP7", "ST5"):
            self.assertEqual(rows[qid]["status"], gating.INFERRED, qid)
            self.assertEqual(rows[qid]["source"], "upload")
            self.assertEqual(rows[qid]["confidence"], 1.0)
            self.assertEqual(rows[qid]["evidence"]["file"], "copilot_studio_solution.zip")
        self.assertEqual(rows["CP7"]["evidence"]["location"], "action “Send an email”")

        meta = ledger.get_meta(self.iid)
        self.assertEqual(before, 1)
        self.assertEqual(meta["tier"], 3)                                 # write actions on the builder's account
        self.assertNotIn("tier", json.dumps(body).lower())                # never shown before the end

        card = body["card"]
        self.assertEqual(card["type"], "confirm")
        self.assertTrue(card["card_id"].startswith("confirm:upload:"))
        self.assertIn("your Copilot Studio export", card["title"])
        items = {i["question_id"]: i for i in card["items"]}
        self.assertTrue({"CP5", "CP6", "CP7"} <= set(items))
        self.assertEqual(items["CP7"]["evidence"], "From your Copilot Studio export, action “Send an email”")
        self.assertEqual(items["CP5"]["evidence"], "From your Copilot Studio export, sharing settings")
        self.assertLessEqual(len(card["items"]), 8)
        self.assertIn("I read your Copilot Studio export", body["reply"])
        evidence = [i.get("evidence") for s in body["summary"] for i in s["items"] if i["question_id"] == "CP7"]
        self.assertEqual(evidence, ["From your Copilot Studio export, action “Send an email”"])

        # Keep findings, not files.
        self.assertEqual(self.s3.deleted, [key])
        # The export text still goes to the extract step, but the exact questions are not asked of the LLM.
        self.assertEqual(len(self.extract_calls), 1)
        self.assertNotIn("CP7", self.extract_calls[0]["open"])
        turns = ledger.get_turns(self.iid)
        self.assertEqual((turns[-2]["role"], turns[-2]["text"]), ("user", "📎 copilot_studio_solution.zip"))

        # Confirming the card makes them confirmed; the tier stays.
        answers = {i["question_id"]: i["raw"] for i in card["items"]}
        status, body = self.post(DANA, action="interview_card_answer", initiative_id=self.iid,
                                 card_id=card["card_id"], answers=answers)
        self.assertEqual(status, 200, body)
        rows = self.rows()
        self.assertEqual(rows["CP7"]["status"], gating.CONFIRMED)
        self.assertEqual(ledger.get_meta(self.iid)["tier"], 3)

    def test_upload_never_overwrites_a_confirmed_answer(self):
        ledger.upsert_rows(self.iid, [{"question_id": "ST5", "value": "copilot_studio", "status": "confirmed",
                                       "source": "card", "confidence": 1.0},
                                      {"question_id": "CP5", "value": "only_me", "status": "confirmed",
                                       "source": "card", "confidence": 1.0}])
        status, body = self.done(self.put("copilot_studio_solution.zip"))
        self.assertEqual(status, 200, body)
        self.assertEqual(self.rows()["CP5"]["value"], "only_me")
        self.assertNotIn("CP5", body["card"]["question_ids"])


class PiiGateTest(UploadApiTestCase):
    def test_an_id_number_triggers_the_warning_before_any_llm_call(self):
        turns_before = len(ledger.get_turns(self.iid))
        key = self.put("sample_with_id.csv")
        status, body = self.done(key)
        self.assertEqual(status, 200, body)
        warning = body["pii_warning"]
        self.assertEqual(warning["reason"], "found")
        self.assertIn("ID numbers", warning["found"])
        self.assertIn("anonymized", warning["message"])
        self.assertEqual((warning["s3_key"], warning["filename"]), (key, "sample_with_id.csv"))
        self.assertEqual(self.extract_calls, [])                       # nothing reached the LLM
        self.assertEqual(self.s3.deleted, [])                          # kept until they decide
        self.assertEqual(len(ledger.get_turns(self.iid)), turns_before)
        self.assertNotIn("SN1", {q for q, r in self.rows().items() if r.get("source") == "upload"})

    def test_continue_after_confirming_redacts_before_the_llm(self):
        key = self.put("sample_with_id.csv")
        self.done(key)
        self.extract_updates = [{"question_id": "ST4", "value": "Customer requests: change of address, refunds",
                                 "confidence": 0.9, "quote": "Change of address"}]
        status, body = self.done(key, pii_confirmed=True)
        self.assertEqual(status, 200, body)
        sent = self.extract_calls[0]["message"]
        self.assertNotIn("123456782", sent)
        self.assertNotIn("Noa Levi", sent)
        self.assertIn("[PII:ISRAELI_ID]", sent)
        rows = self.rows()
        self.assertEqual((rows["SN1"]["value"], rows["SN1"]["status"]), ("yes", gating.INFERRED))
        self.assertIn("national_id", rows["M1.2"]["value"])
        self.assertEqual(rows["ST4"]["evidence"]["location"], "the sheet")
        self.assertIn("I hid the personal details", body["reply"])
        self.assertEqual(self.s3.deleted, [key])
        items = {i["question_id"]: i for i in body["card"]["items"]}
        self.assertEqual(items["SN1"]["evidence"], "From your spreadsheet, the personal-details scan")

    def test_discard_deletes_and_returns_the_current_state(self):
        key = self.put("sample_with_id.csv")
        self.done(key)
        status, body = self.done(key, discard=True)
        self.assertEqual(status, 200, body)
        self.assertEqual(self.s3.deleted, [key])
        self.assertIn("summary", body)
        self.assertFalse(body["done"])

    def test_clean_file_goes_straight_through(self):
        self.extract_updates = [{"question_id": "ST4", "value": "Requests by channel", "confidence": 0.9,
                                 "quote": "Refund request"}]
        status, body = self.done(self.put("anonymous.csv"))
        self.assertEqual(status, 200, body)
        self.assertNotIn("pii_warning", body)
        self.assertEqual(len(self.extract_calls), 1)

    def test_scanner_down_asks_first(self):
        self.comprehend.fail = True
        status, body = self.done(self.put("anonymous.csv"))
        self.assertEqual(body["pii_warning"]["reason"], "unchecked")
        self.assertEqual(self.extract_calls, [])

    def test_screenshot_always_asks_then_describes(self):
        key = self.put("screenshot.png")
        status, body = self.done(key)
        self.assertEqual(body["pii_warning"]["reason"], "image")
        with mock.patch.object(image, "describe", return_value="Screen: SAP. Steps: retype each invoice.") as d:
            self.extract_updates = [{"question_id": "BP2", "value": "manual", "confidence": 0.9,
                                     "quote": "retype each invoice"}]
            status, body = self.done(key, pii_confirmed=True)
        self.assertEqual(status, 200, body)
        d.assert_called_once()
        self.assertIn("retype each invoice", self.extract_calls[0]["message"])
        self.assertEqual(self.rows()["BP2"]["evidence"]["location"], "the screenshot")
        self.assertEqual(body["card"]["items"][0]["evidence"], "From your screenshot")


class DeckUploadTest(UploadApiTestCase):
    def test_findings_carry_the_slide(self):
        self.extract_updates = [
            {"question_id": "BP1", "value": "Invoices are retyped from PDF into SAP by hand", "confidence": 0.95,
             "quote": "Every invoice is retyped from PDF into SAP by hand."},
            {"question_id": "US2", "value": 12, "confidence": 0.9, "quote": "12 people in accounts payable"},
            {"question_id": "VL2", "value": 3, "confidence": 0.6, "quote": "about 3 hours a week each"},
            {"question_id": "ID1", "value": "Invoice helper", "confidence": 0.3, "quote": "Invoice helper"},
        ]
        status, body = self.done(self.put("deck.pptx"))
        self.assertEqual(status, 200, body)
        rows = self.rows()
        self.assertEqual(rows["BP1"]["status"], gating.INFERRED)
        self.assertEqual(rows["BP1"]["evidence"]["location"], "slide 2")
        self.assertEqual(rows["US2"]["evidence"]["location"], "slide 3")
        self.assertEqual(rows["VL2"]["status"], gating.NEEDS_CONFIRMATION)       # between the pack thresholds
        self.assertNotEqual((rows.get("ID1") or {}).get("source"), "upload")     # below confirm_min: dropped
        items = {i["question_id"]: i for i in body["card"]["items"]}
        self.assertEqual(items["US2"]["evidence"], "From your deck, slide 3")
        self.assertEqual(body["card"]["title"], "Here's what I found in your deck. Is this right?")
        self.assertEqual(ledger.get_meta(self.iid)["last_asked"], body["card"]["question_ids"])
        self.assertIn("[[slide 3]]", self.extract_calls[0]["message"])
        self.assertEqual(self.extract_calls[0]["asked"], [])

    def test_large_deck_says_so(self):
        self.extract_updates = [{"question_id": "BP1", "value": "Slides", "confidence": 0.95, "quote": "Slide 1 text"}]
        status, body = self.done(self.put("big_deck.pptx"))
        self.assertIn("It has 25 slides; I read the first 20.", body["reply"])

    def test_nothing_found_carries_on(self):
        status, body = self.done(self.put("brief.pdf"))
        self.assertEqual(status, 200, body)
        self.assertTrue(body["reply"].startswith("I read your document (brief.pdf) but found nothing new"))
        self.assertNotEqual((body["card"] or {}).get("card_id", "").split(":")[:2], ["confirm", "upload"])

    def test_keep_files_when_the_pack_says_so(self):
        real = uploads.settings
        with mock.patch.object(uploads, "settings", side_effect=lambda p: {**real(p), "keep_files": True}):
            self.done(self.put("brief.pdf"))
        self.assertEqual(self.s3.deleted, [])

    def test_parse_error_is_400_and_the_file_is_dropped(self):
        key = self.put("deck.pptx", b"not a zip")
        status, body = self.done(key)
        self.assertEqual(status, 400)
        self.assertIn("damaged", body["error"])
        self.assertEqual(self.s3.deleted, [key])

    def test_key_of_another_initiative(self):
        status, _ = self.done("uploads/interview/AIN-2026-OTHER/x/deck.pptx")
        self.assertEqual(status, 400)
        status, _ = self.done(f"uploads/interview/{self.iid}/../../x")
        self.assertEqual(status, 400)

    def test_missing_object(self):
        status, body = self.done(f"uploads/interview/{self.iid}/abc/deck.pptx")
        self.assertEqual(status, 400)
        self.assertIn("didn't arrive", body["error"])

    def test_repeated_client_turn_id(self):
        self.extract_updates = [{"question_id": "BP1", "value": "x", "confidence": 0.95, "quote": "Invoice helper"}]
        key = self.put("deck.pptx")
        status, first = self.done(key, client_turn_id="t-1")
        status, again = self.done(key, client_turn_id="t-1")
        self.assertEqual(status, 200, again)
        self.assertEqual(len(self.extract_calls), 1)
        self.assertEqual(again["card"]["card_id"], first["card"]["card_id"])

    def test_after_submit_is_409(self):
        self.post(DANA, action="interview_submit", initiative_id=self.iid)
        status, _ = self.done(self.put_raw("deck.pptx"))
        self.assertEqual(status, 409)

    def put_raw(self, name):
        key = f"uploads/interview/{self.iid}/k/{name}"
        self.s3.objects[key] = fixture(name)
        return key


class EvidenceLabelTest(unittest.TestCase):
    def test_labels(self):
        self.assertEqual(uploads.evidence_label({"file": "d.pptx", "kind": "deck", "location": "slide 3"}),
                         "From your deck, slide 3")
        self.assertEqual(uploads.evidence_label({"file": "d.pptx", "kind": "deck", "location": "slide 3"}, "he"),
                         "מתוך המצגת שלך, שקף 3")
        self.assertEqual(uploads.evidence_label({"file": "f.json", "kind": "n8n", "location": "the export"}),
                         "From your n8n workflow")
        self.assertIsNone(uploads.evidence_label({"turn": 3, "quote": "x"}))

    def test_pack_settings(self):
        kn.clear_cache()
        for pack_id in ("default", "cognyte"):
            cfg = uploads.settings(kn.load_pack(pack_id))
            self.assertFalse(cfg["keep_files"], pack_id)
            self.assertIn("pptx", cfg["allowed_types"])
            self.assertEqual(cfg["max_pages"], 20)


if __name__ == "__main__":
    unittest.main()
