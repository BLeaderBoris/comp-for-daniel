"""Tests for backend/interview/llm.py: extract, write_reply, detect_language (Bedrock mocked)."""
import json
import os
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("AWS_REGION", "eu-west-1")
os.environ.setdefault("AWS_DEFAULT_REGION", "eu-west-1")

from botocore.exceptions import ClientError  # noqa: E402

from agent import config  # noqa: E402
from backend.interview import knowledge as kn  # noqa: E402
from backend.interview import llm  # noqa: E402

FIXTURE = Path(__file__).parent / "fixtures" / "interview" / "dana_transcript.json"


def tool_resp(data):
    return {"output": {"message": {"role": "assistant", "content": [
        {"toolUse": {"toolUseId": "t1", "name": llm.TOOL_NAME, "input": data}}]}}}


def text_resp(text):
    return {"output": {"message": {"role": "assistant", "content": [{"text": text}]}}}


def validation_error(message):
    return ClientError({"Error": {"Code": "ValidationException", "Message": message}}, "Converse")


class FakeRuntime:
    """Scripted bedrock-runtime: each converse() pops the next item (a response dict or an exception)."""

    def __init__(self, *script):
        self.script = list(script)
        self.calls = []

    def converse(self, **kwargs):
        self.calls.append(kwargs)
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        if callable(item):
            return item()
        return item


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        kn.clear_cache()
        cls.k = kn.load_knowledge()
        cls.open_ids = list(cls.k.questions)

    def setUp(self):
        llm._NO_TOOLS.clear()
        llm._NO_REASONING.clear()

    def run_extract(self, fake, message, asked=None, open_ids=None):
        with mock.patch.object(llm, "_client", return_value=fake):
            return llm.extract(self.k, "", [], message, open_ids or self.open_ids, asked_question_ids=asked)


class ExtractTests(Base):
    def test_tool_use_output_is_parsed(self):
        fake = FakeRuntime(tool_resp({"updates": [
            {"question_id": "SN1", "value": "no", "confidence": 0.9, "quote": "general policies only"}],
            "language": "en", "correction": False}))
        res = self.run_extract(fake, "No, general policies only.", asked=["SN1"])
        self.assertEqual(list(res), [{"question_id": "SN1", "value": "no", "confidence": 0.9,
                                      "quote": "general policies only"}])
        self.assertEqual((res.language, res.correction), ("en", False))
        call = fake.calls[0]
        self.assertEqual(call["toolConfig"]["toolChoice"], {"tool": {"name": "record_answers"}})
        self.assertEqual(call["modelId"], config.INTERVIEW_MODEL_ID)
        self.assertEqual(call["additionalModelRequestFields"], {"reasoning": {"effort": config.INTERVIEW_REASONING_EFFORT}})
        system = call["system"][0]["text"]
        self.assertIn("SN1 | Will it see people's details", system)
        self.assertIn("record_answers", system)
        self.assertNotIn("{{catalog}}", system)
        # the asked question comes first in the catalog and is named in the user content
        catalog = system.split("## Catalog of open questions", 1)[1]
        self.assertTrue(catalog.strip().startswith("SN1 |"))
        self.assertIn("QUESTION JUST ASKED", call["messages"][0]["content"][0]["text"])

    def test_catalog_only_lists_open_questions(self):
        fake = FakeRuntime(tool_resp({"updates": [], "language": "en", "correction": False}))
        self.run_extract(fake, "hello", open_ids=["DS1", "VL2", "NOPE"])
        system = fake.calls[0]["system"][0]["text"]
        self.assertIn("DS1 |", system)
        self.assertIn("VL2 | Roughly how much time", system)
        self.assertNotIn("SN1 |", system)
        self.assertNotIn("NOPE", system)

    def test_catalog_respects_size_cap(self):
        text = llm.build_catalog(self.k, list(self.k.questions), max_chars=500)
        self.assertLessEqual(len(text), 500)
        self.assertGreater(len(text.splitlines()), 0)

    def test_only_last_four_turns_are_sent(self):
        turns = [{"role": "user" if i % 2 else "agent", "text": f"turn-{i}"} for i in range(8)]
        fake = FakeRuntime(tool_resp({"updates": [], "language": "en", "correction": False}))
        with mock.patch.object(llm, "_client", return_value=fake):
            llm.extract(self.k, "Filled: 3 of 41", turns, "ok", self.open_ids)
        user = fake.calls[0]["messages"][0]["content"][0]["text"]
        self.assertNotIn("turn-3", user)
        self.assertIn("turn-4", user)
        self.assertIn("turn-7", user)
        self.assertIn("Filled: 3 of 41", user)

    def test_fallback_json_parse_with_retry_when_tools_rejected(self):
        good = {"updates": [{"question_id": "VL2", "value": "5 hours", "confidence": 0.9, "quote": "about 5 hours"}],
                "language": "en", "correction": False}
        fake = FakeRuntime(
            validation_error("This model doesn't support tool use in streaming mode / toolChoice."),
            text_resp("Sure! Here you go: not json"),
            text_resp("```json\n" + json.dumps(good) + "\n```"),
        )
        res = self.run_extract(fake, "It takes about 5 hours a week.", asked=["VL2"])
        self.assertEqual(list(res), [{"question_id": "VL2", "value": 5, "confidence": 0.9, "quote": "about 5 hours"}])
        self.assertEqual(len(fake.calls), 3)
        self.assertNotIn("toolConfig", fake.calls[1])
        self.assertIn("ONLY a JSON object", fake.calls[1]["system"][0]["text"])
        self.assertEqual(fake.calls[2]["messages"][1]["role"], "assistant")  # retry carries the bad reply
        self.assertIn(config.INTERVIEW_MODEL_ID, llm._NO_TOOLS)
        # the next call goes straight to JSON mode
        fake2 = FakeRuntime(text_resp(json.dumps(good)))
        self.run_extract(fake2, "It takes about 5 hours a week.")
        self.assertEqual(len(fake2.calls), 1)
        self.assertNotIn("toolConfig", fake2.calls[0])

    def test_two_bad_json_replies_return_empty_without_raising(self):
        llm._NO_TOOLS.add(config.INTERVIEW_MODEL_ID)
        fake = FakeRuntime(text_resp("nope"), text_resp("{still not json"))
        with self.assertLogs(llm.log, "WARNING"):
            res = self.run_extract(fake, "hello")
        self.assertEqual(list(res), [])
        self.assertEqual(res.language, "en")

    def test_reasoning_field_rejected_is_retried_without_it(self):
        fake = FakeRuntime(validation_error("additionalModelRequestFields: reasoning is not supported"),
                           tool_resp({"updates": [], "language": "en", "correction": False}))
        self.run_extract(fake, "hi")
        self.assertIn("additionalModelRequestFields", fake.calls[0])
        self.assertNotIn("additionalModelRequestFields", fake.calls[1])

    def test_client_error_returns_empty(self):
        fake = FakeRuntime(ClientError({"Error": {"Code": "ThrottlingException", "Message": "slow down"}}, "Converse"))
        with self.assertLogs(llm.log, "WARNING"):
            res = self.run_extract(fake, "שלום")
        self.assertEqual(list(res), [])
        self.assertEqual(res.language, "he")

    def test_garbage_tool_input_never_raises(self):
        fake = FakeRuntime(tool_resp({"updates": "lots", "language": "xx", "correction": "yes"}))
        res = self.run_extract(fake, "hi")
        self.assertEqual(list(res), [])
        self.assertFalse(res.correction)

    def test_empty_message_skips_the_call(self):
        fake = FakeRuntime()
        self.assertEqual(list(self.run_extract(fake, "   ")), [])
        self.assertEqual(fake.calls, [])

    def test_correction_flag_and_hebrew(self):
        fake = FakeRuntime(tool_resp({"updates": [
            {"question_id": "US1", "value": ["team"], "confidence": 0.9, "quote": "רק לצוות שלי"}],
            "language": "en", "correction": True}))
        res = self.run_extract(fake, "בעצם, רק לצוות שלי")
        self.assertTrue(res.correction)
        self.assertEqual(res.language, "he")  # the regex wins over the model's label
        self.assertEqual(res[0]["value"], ["team"])


    def test_catalog_lists_confirmed_answers_after_the_open_ones(self):
        text = llm.build_catalog(self.k, ["DS1"], confirmed={"US1": "My team"})
        open_part, confirmed_part = text.split(llm.CONFIRMED_HEADER)
        self.assertIn("DS1 |", open_part)
        self.assertIn("US1 |", confirmed_part)
        self.assertIn("now: My team", confirmed_part)
        self.assertNotIn(llm.CONFIRMED_HEADER, llm.build_catalog(self.k, ["DS1"]))

    def test_correction_cues(self):
        from backend.interview import orchestrator
        for msg in ("Correction: Power Automate, not Copilot Studio", "Actually it's two teams",
                    "No, not SharePoint, Teams", "בעצם זה לשני צוותים", "טעיתי, זה באקסל"):
            self.assertTrue(orchestrator.looks_like_correction(msg), msg)
        for msg in ("It reads the HR policies", "About 20 hours a week", "Not sure"):
            self.assertFalse(orchestrator.looks_like_correction(msg), msg)

    def test_a_short_reply_to_the_typed_question_is_kept_when_the_model_skips_it(self):
        """The model recorded nothing for "Do you have an AI tool in mind?" (ST3, typed) after "לא": keep the reply."""
        empty = {"updates": [], "language": "he", "correction": False}
        res = self.run_extract(FakeRuntime(tool_resp(empty)), "לא", asked=["ST3"])
        self.assertEqual([(u["question_id"], u["value"]) for u in res], [("ST3", "לא")])
        # A question back, or a long message, stays the model's to read.
        res = self.run_extract(FakeRuntime(tool_resp(empty)), "מה הכוונה?", asked=["ST3"])
        self.assertEqual(list(res), [])
        res = self.run_extract(FakeRuntime(tool_resp(empty)), "x" * 200, asked=["ST3"])
        self.assertEqual(list(res), [])
        # When the model did record the asked question, nothing is added.
        got = {"updates": [{"question_id": "ST3", "value": "Copilot", "confidence": 0.9, "quote": "Copilot"}],
               "language": "en", "correction": False}
        res = self.run_extract(FakeRuntime(tool_resp(got)), "Copilot", asked=["ST3"])
        self.assertEqual([(u["question_id"], u["value"]) for u in res], [("ST3", "Copilot")])


class ValidationTests(Base):
    def v(self, updates, text):
        return llm.validate_updates(self.k, updates, text)

    def test_unknown_ids_are_dropped(self):
        out = self.v([{"question_id": "ZZ1", "value": "x", "confidence": 1, "quote": "x"},
                      {"question_id": "sn1", "value": "no", "confidence": 1, "quote": "x"},
                      {"question_id": "SN1", "value": "no", "confidence": 1, "quote": "no"}], "no")
        self.assertEqual([u["question_id"] for u in out], ["SN1"])

    def test_not_sure_maps_to_unsure(self):
        cases = [("SN1", "not sure"), ("SN1", "unsure"), ("DS1", "I don't know"), ("ST5", "לא בטוח"),
                 ("VL2", "no idea"), ("US1", ["not sure"]), ("BP4", "__unsure__")]
        for qid, value in cases:
            with self.subTest(qid=qid, value=value):
                out = self.v([{"question_id": qid, "value": value, "confidence": 0.9, "quote": "x"}], "x")
                self.assertEqual(out[0]["value"], llm.UNSURE)

    def test_values_are_coerced_to_answer_type(self):
        out = {u["question_id"]: u["value"] for u in self.v([
            {"question_id": "SN1", "value": True, "confidence": 1, "quote": ""},
            {"question_id": "SN2", "value": "כן", "confidence": 1, "quote": ""},
            {"question_id": "US1", "value": "team, Department, nonsense", "confidence": 1, "quote": ""},
            {"question_id": "ST6", "value": "A few colleagues", "confidence": 1, "quote": ""},
            {"question_id": "AU1", "value": "launch rockets", "confidence": 1, "quote": ""},
            {"question_id": "US2", "value": "around 1,200 people", "confidence": 1, "quote": ""},
            {"question_id": "VL4", "value": "50k", "confidence": 1, "quote": ""},
            {"question_id": "ID1", "value": ["Benefits", "bot"], "confidence": 1, "quote": ""},
            {"question_id": "SH1", "value": [], "confidence": 1, "quote": ""},
        ], "")}
        self.assertEqual(out["SN1"], "yes")
        self.assertEqual(out["SN2"], "yes")
        self.assertEqual(out["US1"], ["team", "department"])  # a list for many; unknown option dropped
        self.assertEqual(out["ST6"], "specific_people")  # matched by label
        self.assertNotIn("AU1", out)  # no valid option: dropped
        self.assertEqual(out["US2"], 1200)
        self.assertEqual(out["VL4"], 50000)
        self.assertEqual(out["ID1"], "Benefits, bot")
        self.assertNotIn("SH1", out)  # empty many: dropped

    def test_confidence_is_clamped(self):
        out = {u["question_id"]: u["confidence"] for u in self.v([
            {"question_id": "SN1", "value": "no", "confidence": 7, "quote": "no"},
            {"question_id": "SN2", "value": "no", "confidence": -1, "quote": "no"},
            {"question_id": "SN3", "value": "no", "confidence": "high", "quote": "no"},
        ], "no")}
        self.assertEqual(out, {"SN1": 1.0, "SN2": 0.0, "SN3": 0.0})

    def test_missing_or_unmatched_quote_caps_confidence(self):
        text = "We use the HR SharePoint site for this."
        out = {u["question_id"]: u for u in self.v([
            {"question_id": "DS1", "value": ["sharepoint"], "confidence": 0.95, "quote": ""},
            {"question_id": "SN1", "value": "no", "confidence": 0.95, "quote": "nothing personal at all"},
            {"question_id": "ST1", "value": ["qa_docs"], "confidence": 0.95, "quote": "the hr sharepoint  site"},
            {"question_id": "ST2", "value": "build", "confidence": 0.3},
        ], text)}
        self.assertEqual((out["DS1"]["confidence"], out["DS1"]["quote"]), (0.5, ""))
        self.assertEqual((out["SN1"]["confidence"], out["SN1"]["quote"]), (0.5, ""))
        self.assertEqual(out["ST1"]["confidence"], 0.95)  # fuzzy: case and spacing ignored
        self.assertEqual(out["ST2"]["confidence"], 0.3)

    def test_fuzzy_quote_tolerates_small_differences(self):
        self.assertTrue(llm.quote_in_text("uploaded the benefit PDF", "I uploaded the benefits PDF."))
        self.assertTrue(llm.quote_in_text("רק לצוות שלי", "בעצם, רק לצוות שלי!"))
        self.assertFalse(llm.quote_in_text("customer emails", "I uploaded the benefits PDF."))

    def test_duplicates_keep_highest_confidence(self):
        out = self.v([{"question_id": "SN1", "value": "yes", "confidence": 0.6, "quote": "x"},
                      {"question_id": "SN1", "value": "no", "confidence": 0.9, "quote": "x"}], "x")
        self.assertEqual(out, [{"question_id": "SN1", "value": "no", "confidence": 0.9, "quote": "x"}])

    def test_non_list_and_non_dict_items_are_ignored(self):
        self.assertEqual(self.v(None, "x"), [])
        self.assertEqual(self.v(["SN1", 3, None], "x"), [])


class GoldenDanaTest(Base):
    def test_dana_transcript(self):
        data = json.loads(FIXTURE.read_text(encoding="utf-8"))
        turns = []
        for i, step in enumerate(data["turns"], start=1):
            with self.subTest(turn=i, message=step["message"]):
                fake = FakeRuntime(tool_resp(step["model_output"]))
                with mock.patch.object(llm, "_client", return_value=fake):
                    res = llm.extract(self.k, "", turns, step["message"], self.open_ids,
                                      asked_question_ids=step["asked"])
                exp = step["expected"]
                self.assertEqual(sorted(res, key=lambda u: u["question_id"]),
                                 sorted(exp["updates"], key=lambda u: u["question_id"]))
                self.assertEqual(res.language, exp["language"])
                self.assertEqual(res.correction, exp["correction"])
            turns += [{"role": "agent", "text": "(question)"}, {"role": "user", "text": step["message"]}]
        first = {u["question_id"] for u in data["turns"][0]["expected"]["updates"]}
        self.assertTrue({"BP1", "ST1", "US1", "DS1"} <= first)


class DeadlineTests(Base):
    """Session 11: a turn must fit in API Gateway's 29 s."""

    def test_client_has_short_timeouts_and_one_attempt(self):
        with mock.patch("boto3.client") as client:
            llm._client_cache = None
            try:
                llm._client()
            finally:
                llm._client_cache = None
        cfg = client.call_args.kwargs["config"]
        self.assertEqual((cfg.read_timeout, cfg.connect_timeout), (12, 3))
        self.assertEqual(cfg.retries, {"total_max_attempts": 1, "mode": "standard"})
        import boto3   # what botocore actually does with it: one attempt, no retry
        real = boto3.client("s3", region_name="eu-west-1", config=cfg)
        self.assertEqual(real.meta.config.retries["total_max_attempts"], 1)

    def test_slow_extract_returns_within_the_deadline(self):
        import threading
        import time
        release = threading.Event()

        def slow():
            release.wait(5)
            return tool_resp({"updates": [], "language": "en", "correction": False})

        fake = FakeRuntime(slow)
        with mock.patch.object(llm, "EXTRACT_DEADLINE_S", 0.3):
            started = time.monotonic()
            result = self.run_extract(fake, "We need a bot for HR questions")
            elapsed = time.monotonic() - started
        release.set()
        self.assertEqual(list(result), [])
        self.assertEqual(result.language, "en")
        self.assertLess(elapsed, 2.0)

    def test_no_json_fallback_without_time_left(self):
        fake = FakeRuntime(validation_error("This model doesn't support tool use"), text_resp('{"updates": []}'))
        with mock.patch.object(llm, "MIN_CALL_S", 1e9):  # never enough time for a second call
            result = self.run_extract(fake, "hello there")
        self.assertEqual(list(result), [])
        self.assertEqual(len(fake.calls), 1)

    def test_no_reasoning_retry_without_time_left(self):
        fake = FakeRuntime(validation_error("reasoning is not supported (additionalModelRequestFields)"),
                           tool_resp({"updates": [], "language": "en", "correction": False}))
        with mock.patch.object(llm, "MIN_CALL_S", 1e9):
            self.run_extract(fake, "hello there")
        self.assertEqual(len(fake.calls), 1)

    def test_reply_with_under_two_seconds_uses_the_template(self):
        fake = FakeRuntime(text_resp("never used"))
        with mock.patch.object(llm, "_client", return_value=fake):
            out = llm.write_reply(self.k, {"kind": "ask", "question_ids": ["BP2"]}, "", "hi", "en", timeout=1.5)
        self.assertEqual(fake.calls, [])
        self.assertEqual(out, llm.fallback_reply(self.k, {"kind": "ask", "question_ids": ["BP2"]}))


class ReplyTests(Base):
    def reply(self, fake, move, language="en", result=None, last="I want a benefits bot"):
        with mock.patch.object(llm, "_client", return_value=fake):
            return llm.write_reply(self.k, move, "Provisional tier: 3 (scope: all employees)\nFilled: 4 of 41",
                                   last, language, result=result)

    def test_reply_text_is_returned(self):
        fake = FakeRuntime(text_resp("Got it. Where do the policy documents live today?"))
        out = self.reply(fake, {"kind": "ask", "question_ids": ["DS1"], "card": {"type": "system_picker",
                                                                                   "title": "Where the data lives"}})
        self.assertEqual(out, "Got it. Where do the policy documents live today?")
        user = fake.calls[0]["messages"][0]["content"][0]["text"]
        self.assertIn("MOVE: ask", user)
        self.assertIn("Where is this information today?", user)
        self.assertIn("CARD: Where the data lives", user)
        self.assertNotIn("DS1", user)
        self.assertNotIn("tier", user.lower())  # tier lines are stripped from the state summary
        self.assertNotIn("toolConfig", fake.calls[0])
        system = fake.calls[0]["system"][0]["text"]
        self.assertIn("One question per message", system)
        self.assertIn("Hebrew or English", system)  # tone.md is included
        self.assertNotIn("{{tone}}", system)

    def test_move_dataclass_and_why_line(self):
        from dataclasses import dataclass, field

        @dataclass
        class Move:
            kind: str
            question_ids: list = field(default_factory=list)
            card: dict | None = None

        fake = FakeRuntime(text_resp("ok"))
        self.reply(fake, Move("ask", ["SN1"]), language="he")
        user = fake.calls[0]["messages"][0]["content"][0]["text"]
        # Session 13: the target question and its WHY are given in the conversation language.
        sn1 = kn.load_knowledge().questions["SN1"]
        self.assertIn(f"WHY: {sn1.why_he}", user)
        self.assertIn(f"- {sn1.plain_he}", user)
        self.assertIn("LANGUAGE: he", user)

    def test_fallback_template_on_exception(self):
        fake = FakeRuntime(RuntimeError("boom"))
        with self.assertLogs(llm.log, "WARNING"):
            out = self.reply(fake, {"kind": "ask", "question_ids": ["SN1"]})
        q = self.k.questions["SN1"]
        self.assertEqual(out, f"{q.plain} {q.why}")

    def test_fallback_template_on_timeout(self):
        def slow():
            time.sleep(0.5)
            return text_resp("too late")

        fake = FakeRuntime(slow)
        with mock.patch.object(config, "INTERVIEW_REPLY_TIMEOUT_S", 0.05):
            out = self.reply(fake, {"kind": "ask", "question_ids": ["VL2"]})
        self.assertEqual(out, self.k.questions["VL2"].plain)

    def test_reply_leaking_an_id_or_tier_falls_back(self):
        for bad in ("Next I need DS1 from you.", "This is Tier 3, so where is the data?", "   "):
            with self.subTest(bad=bad):
                out = self.reply(FakeRuntime(text_resp(bad)), {"kind": "ask", "question_ids": ["DS1"]})
                self.assertEqual(out, self.k.questions["DS1"].plain)

    def test_finish_passes_result_and_may_mention_tier(self):
        result = {"tier": 3, "decider": "Central AI team (CoE)", "sla_days": 10,
                  "can_start_now": "Keep testing it with your own team.", "similar": [], "open_items": []}
        fake = FakeRuntime(text_resp("Thanks, Dana. It's meant for everyone, so the central AI team reviews it (Tier 3)."))
        out = self.reply(fake, {"kind": "finish", "question_ids": []}, result=result)
        self.assertIn("Tier 3", out)
        self.assertIn("Central AI team (CoE)", fake.calls[0]["messages"][0]["content"][0]["text"])

    def test_routed_now_is_passed_and_in_the_template(self):
        routed = [{"label": "How sensitive the information is", "owner": "the SharePoint site owner",
                   "owner_id": "site_owner"}]
        move = {"kind": "ask", "question_ids": ["AU1"]}
        fake = FakeRuntime(text_resp("Sure, I'll check that. What happens with its answer?"))
        with mock.patch.object(llm, "_client", return_value=fake):
            llm.write_reply(self.k, move, "", "not sure", "en", routed_now=routed)
        user = fake.calls[0]["messages"][0]["content"][0]["text"]
        self.assertIn("ROUTED NOW", user)
        self.assertIn("How sensitive the information is → the SharePoint site owner", user)
        out = llm.fallback_reply(self.k, move, "en", routed_now=routed)
        self.assertTrue(out.startswith("I'll check how sensitive the information is with the SharePoint site owner. "))
        self.assertIn(self.k.questions["AU1"].plain, out)
        self.assertIn("מול בעל/ת אתר ה-SharePoint", llm.fallback_reply(self.k, move, "he", routed_now=routed))

    def test_confirm_fallback_uses_short_labels(self):
        out = llm.fallback_reply(self.k, {"kind": "confirm", "question_ids": ["DS1", "US1"]})
        self.assertEqual(out, "Just to check: Where the information lives · Who will use it. Right?")

    def test_fallback_templates_per_kind(self):
        k = self.k
        confirm = {"kind": "confirm", "question_ids": ["ST1", "US1"], "card": {"type": "confirm", "items": [
            {"question_id": "ST1", "label": "What it does", "value": "Answers questions from documents"},
            {"question_id": "US1", "label": "Who uses it", "value": ["All employees"]}]}}
        self.assertEqual(llm.fallback_reply(k, confirm),
                         "Just to check: What it does: Answers questions from documents · Who uses it: All employees. Right?")
        self.assertTrue(llm.fallback_reply(k, confirm, "he").startswith("רק לוודא"))
        self.assertEqual(llm.fallback_reply(k, {"kind": "route", "question_ids": ["SN4"]}),
                         "No problem, I'll check that with the SharePoint site owner.")
        fin = llm.fallback_reply(k, {"kind": "finish"}, result={"decider": "BU AI champion", "sla_days": 5,
                                                                "can_start_now": "test it with your team."})
        self.assertIn("BU AI champion", fin)
        self.assertIn("5 working days", fin)
        self.assertNotIn("tier", fin.lower())


class LanguageTests(unittest.TestCase):
    def test_detect_language(self):
        self.assertEqual(llm.detect_language("שלום, אני רוצה בוט"), "he")
        self.assertEqual(llm.detect_language("I want a bot for HR"), "en")
        self.assertEqual(llm.detect_language("Copilot בבקשה"), "he")  # any Hebrew char, like isRtlText
        self.assertEqual(llm.detect_language(""), "en")
        self.assertEqual(llm.detect_language(None), "en")


class PromptFilesTests(unittest.TestCase):
    def test_prompts_live_in_markdown(self):
        kn.clear_cache()
        for topic in ("extract_system", "reply_system", "tone"):
            with self.subTest(topic=topic):
                self.assertTrue(kn.get_guidance(topic).strip())
        self.assertIn("{{catalog}}", kn.get_guidance("extract_system"))
        self.assertIn("{{output_rule}}", kn.get_guidance("extract_system"))
        self.assertIn("{{tone}}", kn.get_guidance("reply_system"))


if __name__ == "__main__":
    unittest.main()
