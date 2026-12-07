"""Tests for the AI interview orchestrator, profile builder and API actions (session 05).

DynamoDB is the in-memory FakeTable from the ledger tests (plus a Scan); the two LLM calls are scripted, so nothing
touches AWS. Run from the repo root:

    python -m pytest tests/test_interview_api.py -q
"""
import json
import re
import unittest
from unittest import mock

from boto3.dynamodb.conditions import Attr  # noqa: F401  (FakeScanTable reads Attr conditions)

from backend import api as h
from backend.interview import background, gating, knowledge as kn, ledger, llm, orchestrator, planner, profile, tier
from interview_fixtures import dana_hr_benefits, finance_powerbi, ledger_of, make_row
from test_interview_ledger import FakeTable

DANA = {"sub": "user-dana", "email": "dana@example.com", "name": "Dana Cohen", "cognito:username": "dana"}
REVIEWER = {"sub": "user-coe", "email": "coe@example.com", "name": "Cora CoE",
            "cognito:groups": "[ai-reviewers, ai-coe]"}
OMER = {"sub": "user-omer", "email": "omer@example.com", "name": "Omer Levi", "cognito:username": "omer"}
STORY = ("Employees keep asking us the same questions about benefits and leave. "
         "I want a bot that answers them from our policy documents.")
ID_LEAK = llm._ID_LEAK


class FakeScanTable(FakeTable):
    scans: list

    def scan(self, FilterExpression=None, ExclusiveStartKey=None, ProjectionExpression=None,
             ExpressionAttributeNames=None):
        self.__dict__.setdefault("scans", []).append(
            {"ProjectionExpression": ProjectionExpression, "ExpressionAttributeNames": ExpressionAttributeNames})
        items = [dict(i) for i in self.items.values()
                 if FilterExpression is None or self._matches(FilterExpression, i)]
        if ProjectionExpression:
            names = ExpressionAttributeNames or {}
            keep = {names.get(a.strip(), a.strip()) for a in ProjectionExpression.split(",")}
            items = [{key: v for key, v in i.items() if key in keep} for i in items]
        return {"Items": items}


# ── Scripted LLM ─────────────────────────────────────────────────────────────────────────────
def _u(qid, value, confidence=0.95, quote=""):
    return {"question_id": qid, "value": value, "confidence": confidence, "quote": quote}


# What Dana says, keyed on her message (lower-case substring) → updates. Order of planner moves does not matter.
DANA_CHAT = {
    "benefits and leave": [
        _u("BP1", STORY, 0.95, "Employees keep asking"), _u("ID1", "Benefits Q&A assistant", 0.6, "benefits"),
        _u("ST1", ["qa_docs"], 0.9, "answers them"), _u("US1", ["all_employees"], 0.9, "Employees"),
        _u("US3", ["employees"], 0.9, "Employees"), _u("AU1", "inform", 0.7, "answers them"),
        _u("DS1", ["sharepoint"], 0.6, "policy documents"),
    ],
}


class ScriptedLLM:
    """extract(): DANA_CHAT by message, else answers the asked question from `chat_answers`."""

    def __init__(self, chat_answers=None, correction_for=None):
        self.chat_answers = chat_answers or {}
        self.correction_for = correction_for or {}
        self.extract_calls, self.reply_calls = [], []

    def extract(self, k, summary, turns, message, open_ids, asked_question_ids=None, confirmed=None):
        self.extract_calls.append({"message": message, "asked": list(asked_question_ids or []), "summary": summary,
                                   "confirmed": dict(confirmed or {})})
        low = message.lower()
        for key, updates in self.correction_for.items():
            if key in low:
                return llm.ExtractResult(updates, "en", True)
        for key, updates in DANA_CHAT.items():
            if key in low:
                return llm.ExtractResult(updates, "en", False)
        out = []
        for qid in asked_question_ids or []:
            if qid in self.chat_answers:
                out.append(_u(qid, self.chat_answers[qid], 0.95, message[:20]))
        return llm.ExtractResult(out, llm.detect_language(message), False)

    def write_reply(self, k, move, summary, message, language, result=None, *, routed_now=None, timeout=None):
        self.reply_calls.append({"kind": move.kind, "summary": summary, "routed_now": routed_now,
                                 "timeout": timeout, "move": move})
        return llm.fallback_reply(k, move, language, result, routed_now)


# Dana's answers for whatever card or plain question the planner shows (knowledge map, *Example: 6 questions*).
DANA_ANSWERS = {
    "ST2": "existing_copilot", "ST5": "copilot_agent_builder", "CP4": "yes",
    "SN1": "no", "SN2": "no", "SN3": "no", "SN5": "no", "SN4": "__unsure__",   # the site owner knows
    "CR4": "__unsure__", "CR1": 0,                                            # IT knows the licence
    "AU1": "inform", "AU2": "yes", "SG1": "exploring", "DS3": "no",
    "KO": ["none"],                                                           # no restricted use
}


def _default_answer(k, qid):
    q = k.questions[qid]
    if qid in DANA_ANSWERS:
        return DANA_ANSWERS[qid]
    if q.answer_type == "yn_unsure":
        return "no"
    if q.answer_type == "num":
        return 0
    values = q.option_values
    if q.answer_type == "many":
        return [values[0]] if values else ["n/a"]
    if q.answer_type == "one" and values:
        return values[0]
    return "n/a"


def answer_card(k, card):
    kind, qids = card["type"], card["question_ids"]
    if kind == "confirm":
        return {item["question_id"]: item["raw"] for item in card["items"]}
    if kind == "pattern_picker":
        return {"ST1": "P19"}
    if kind == "audience_scale":
        return {qid: "company" for qid in qids}
    if kind == "system_picker":  # CONTRACT 5.1: one list of systems plus the access per system
        assert qids == [qids[0]] and k.questions[qids[0]].answer_type == "many", qids
        first = qids[0]
        systems = ["sharepoint"] if first == "DS1" else [card["systems"][0]["value"]]
        return {first: systems, f"{first}_access": {s: "read" for s in systems}}
    if kind == "data_checker":  # CONTRACT 5.1: the ticked tiles (Dana: none), plus SN4 when it is on the card
        out = {"_items": ["none"]}
        if "SN4" in qids:
            out["SN4"] = DANA_ANSWERS["SN4"]
        return out
    if kind == "autonomy_picker":
        out = {"AU1": DANA_ANSWERS["AU1"]}
        if card.get("oversight_question"):
            out[card["oversight_question"]] = DANA_ANSWERS["AU2"]
        return out
    if kind == "roi_calculator":
        people, hours = 12, 1
        value = round(people * hours * 0.3 * card["working_weeks"] * card["hourly_cost"])
        return {"US2": people, "VL2": hours, "VL3": 0.3, "VL4": value, "VL5": "medium", "VL1": "Quality"}
    return {qid: _default_answer(k, qid) for qid in qids}


# ── Base test case ───────────────────────────────────────────────────────────────────────────
def event(method, claims=None, body=None, params=None):
    ev = {"httpMethod": method, "requestContext": {}}
    if claims is not None:
        ev["requestContext"]["authorizer"] = {"claims": claims}
    if body is not None:
        ev["body"] = json.dumps(body)
    if params is not None:
        ev["queryStringParameters"] = params
    return ev


class ApiTestCase(unittest.TestCase):
    def setUp(self):
        kn.clear_cache()
        self.k = kn.load_knowledge()
        self.pack = kn.load_pack("default")
        self.table = FakeScanTable()
        self._patch(ledger, "_table", return_value=self.table)
        clock = iter(f"2026-11-17T{h_:02d}:{m:02d}:{s:02d}Z" for h_ in range(10, 24) for m in range(60) for s in range(60))
        self._patch(ledger, "_now", side_effect=lambda: next(clock))
        self.llm = ScriptedLLM(chat_answers={qid: _default_answer(self.k, qid) for qid in self.k.questions})
        self._patch(llm, "extract", side_effect=self.llm.extract)
        self._patch(llm, "write_reply", side_effect=self.llm.write_reply)
        # The platform recommendation and the Copilot prompts run after the response (an async self-invoke); tests
        # don't start them unless they ask for it (self.background_jobs lists what would have run).
        self.background_jobs = []
        self._patch(background, "run_later", side_effect=lambda job, iid: self.background_jobs.append((job, iid)) or True)

    def _patch(self, target, name, **kwargs):
        p = mock.patch.object(target, name, **kwargs)
        p.start()
        self.addCleanup(p.stop)

    def post(self, claims, auto_declare=True, **body):
        # A decision needs the employee's confirmation ("I confirm") first; most tests are about something else, so
        # the owner confirms before a decision. Pass auto_declare=False to test the rule itself.
        if auto_declare and body.get("action") == "review_decide" and body.get("decision") != "pilot":
            meta = ledger.get_meta(body.get("initiative_id")) or {}
            if meta.get("owner_sub") and meta.get("status") != "draft" and not meta.get("declaration"):
                self.post({"sub": meta["owner_sub"], "name": meta.get("owner_name")}, auto_declare=False,
                          action="interview_declare", initiative_id=body["initiative_id"])
        resp = h.handler(event("POST", claims, body=body), None)
        return resp["statusCode"], json.loads(resp["body"])

    def get(self, claims, **params):
        resp = h.handler(event("GET", claims, params=params), None)
        return resp["statusCode"], json.loads(resp["body"])

    def start(self, claims=DANA):
        status, body = self.post(claims, action="interview_start")
        self.assertEqual(status, 200, body)
        return body

    def run_dana(self, deep_dive=True):
        """start → story → answer every card/question the planner asks → the idea goes to the manager (phase 1);
        with `deep_dive`, a reviewer then opens the deep dive and Dana answers on until done (phase 2).
        Returns (iid, responses)."""
        responses = [self.start()]
        iid = responses[0]["initiative_id"]
        status, body = self.post(DANA, action="interview_turn", initiative_id=iid, message=STORY)
        self.assertEqual(status, 200, body)
        responses.append(body)
        body = self.answer_until_done(iid, body, responses)
        if deep_dive and body.get("status") == "idea_submitted":
            status, detail = self.post(REVIEWER, action="review_decide", initiative_id=iid, decision="deep_dive")
            self.assertEqual(status, 200, detail)
            status, body = self.get(DANA, interview=iid)
            self.assertEqual(status, 200, body)
            self.assertFalse(body["done"], body)
            responses.append(body)
            self.answer_until_done(iid, body, responses)
        return iid, responses

    def answer_until_done(self, iid, body, responses):
        for _ in range(25):
            if body["done"]:
                break
            card = body["card"]
            if card:
                status, body = self.post(DANA, action="interview_card_answer", initiative_id=iid,
                                         card_id=card["card_id"], answers=answer_card(self.k, card))
            else:
                status, body = self.post(DANA, action="interview_turn", initiative_id=iid, message="Here's my answer")
            self.assertEqual(status, 200, body)
            responses.append(body)
        if not body["done"]:
            status, body = self.post(DANA, action="interview_submit", initiative_id=iid)
            self.assertEqual(status, 200, body)
            responses.append(body)
        return body


# ── End to end ───────────────────────────────────────────────────────────────────────────────
class DanaEndToEndTest(ApiTestCase):
    def test_dana_flow(self):
        iid, responses = self.run_dana()
        final = responses[-1]
        self.assertTrue(final["done"])
        result = final["result"]
        self.assertEqual(result["tier"], 3)
        self.assertTrue(result["in_scope"])
        # The company-wide audience is the settled reason (the pack words it as "beyond one business unit" /
        # "anyone in the company"; the knowledge map's "all employees" is not pack text).
        # The HR site's classification is with the site owner: level 3 for now, until they confirm.
        self.assertTrue(result["explanation"][0].startswith("Tier 3 for now"), result["explanation"])
        self.assertTrue(any(re.search(r"business unit|anyone in the company", line.lower())
                            for line in result["explanation"]), result["explanation"])
        owners = {item["owner"] for item in result["open_items"]}
        self.assertIn("the SharePoint site owner", owners)
        by_owner = {item["owner"]: item["label"] for item in result["open_items"]}
        self.assertTrue(by_owner["the SharePoint site owner"].startswith("How sensitive the information is"), by_owner)
        self.assertEqual(len(owners), len(result["open_items"]))  # one line per owner
        self.assertIn("covered in the review", by_owner["the AI champion"])
        # Session 11: the leftovers handed to the review don't make the tier provisional; only the answers with a real
        # owner do (the site's classification with the site owner, the licence with IT).
        computed = tier.compute_tier(self.k, self.pack, ledger.get_ledger(iid))
        self.assertLessEqual({t["question_id"] for t in computed.to_confirm}, {"SN4", "CR4"}, computed.to_confirm)
        self.assertEqual(result["decider"], self.pack.routes[3]["decider"])
        self.assertEqual(result["sla_days"], self.pack.routes[3]["sla_days"])
        self.assertEqual(result["can_start_now"], self.pack.lanes["explore"]["text"])

        # Two phases: at most the phase-1 budget (the idea), then the deep dive's budget for tier 3.
        budget = self.pack.raw["question_budget"]["phase1"] + self.pack.raw["deep_dive_budget"][3]
        self.assertEqual(budget, 16)
        self.assertLessEqual(planner.questions_asked(ledger.get_ledger(iid)), budget)
        self.assertLessEqual(asks_shown(responses), budget + 1, [r["card"] and r["card"]["type"] for r in responses])
        turns = ledger.get_turns(iid, 200)
        self.assertLessEqual(len(turns), 2 * budget + 4, [(t["role"], t["text"][:50]) for t in turns])
        for r in responses:
            self.assertIsNone(ID_LEAK.search(r["reply"]), r["reply"])
            if not r["done"]:
                self.assertIsNone(r["result"])
                self.assertNotIn("tier", json.dumps(r).lower())

        meta = ledger.get_meta(iid)
        self.assertEqual(meta["status"], "submitted")
        self.assertEqual(meta["phase"], 2)
        self.assertEqual(meta["profile"]["assessment"]["tier"], 3)
        self.assertEqual(meta["profile"]["users"]["audience"], ["all_employees"])
        self.assertEqual(meta["title"], "Benefits Q&A assistant")

    def test_resume_and_list_after_finish(self):
        iid, responses = self.run_dana()
        status, body = self.get(DANA, interview=iid)
        self.assertEqual(status, 200)
        self.assertTrue(body["done"])
        self.assertEqual(body["result"], responses[-1]["result"])
        self.assertEqual(body["turns"][-1]["role"], "agent")
        status, listing = self.get(DANA, interviews="mine")
        self.assertEqual(status, 200)
        [item] = listing["items"]
        self.assertEqual(item["status"], "submitted")
        self.assertEqual(item["tier"], 3)
        self.assertEqual(item["holder"], self.pack.routes[3]["decider"])

    def test_submit_is_idempotent(self):
        iid, responses = self.run_dana()
        before = len(ledger.get_turns(iid, 100))
        status, body = self.post(DANA, action="interview_submit", initiative_id=iid)
        self.assertEqual(status, 200)
        self.assertEqual(body["result"], responses[-1]["result"])
        self.assertEqual(len(ledger.get_turns(iid, 100)), before)


class TwoPhaseTest(ApiTestCase):
    """Phase 1 asks only plain questions about the idea and ends with a summary for the manager; a reviewer opens
    phase 2, the deep dive, which asks the technical questions."""

    def test_phase1_is_short_and_plain(self):
        iid, responses = self.run_dana(deep_dive=False)
        final = responses[-1]
        self.assertTrue(final["done"])
        self.assertEqual(final["status"], "idea_submitted")
        self.assertEqual(final["phase"], 1)
        self.assertEqual(final["result"]["phase"], 1)
        self.assertTrue(final["result"]["deep_dive_needed"])
        topics = {t["topic"] for t in final["result"]["deep_dive"]}
        self.assertTrue(topics, final["result"])
        self.assertIn("Data sensitivity", topics)           # e.g. how sensitive it is: for the deep dive
        # Nothing technical was asked, and the budget is short.
        asked = {qid for r in responses if r.get("card") for qid in r["card"]["question_ids"]}
        phase2 = {qid for qid in asked if self.k.questions[qid].phase != 1}
        self.assertFalse(phase2, phase2)
        self.assertLessEqual(planner.questions_asked(ledger.get_ledger(iid)), self.pack.raw["question_budget"]["phase1"])
        self.assertTrue(responses[0]["examples"])
        self.assertIsNone(responses[0]["card"])              # it opens with free text, not a picker
        # The finish reply says what happens next, without the tier.
        self.assertNotIn("tier", final["reply"].lower())

    def test_review_detail_follows_the_reviewer_language(self):
        """`lang` on a review call: the labels, sections, values, evidence and criteria the server writes for the
        reviewer come back in that language; without it they stay English. Stored data doesn't change."""
        hebrew = re.compile("[֐-׿]")
        iid, _ = self.run_dana(deep_dive=False)
        _, en = self.post(REVIEWER, action="review_get", initiative_id=iid)
        status, he = self.post(REVIEWER, action="review_get", initiative_id=iid, lang="he")
        self.assertEqual(status, 200, he)
        self.assertEqual([r["question_id"] for r in he["rows"]], [r["question_id"] for r in en["rows"]])
        for row in en["rows"]:
            self.assertFalse(hebrew.search(row["label"] + row["section"]), row)
        self.assertTrue(all(hebrew.search(r["label"]) for r in he["rows"]), [r["label"] for r in he["rows"]])
        self.assertTrue(all(hebrew.search(r["section"]) for r in he["rows"]))
        cards_en = [r["evidence"]["text"] for r in en["rows"] if r["source"] == "card" and not r["evidence"].get("quote")]
        cards_he = [r["evidence"]["text"] for r in he["rows"] if r["source"] == "card" and not r["evidence"].get("quote")]
        self.assertTrue(cards_en)
        self.assertEqual(set(cards_en), {"Picked on a card"})
        self.assertEqual(set(cards_he), {"נבחר בכרטיס"})
        self.assertTrue(all(hebrew.search(c["criterion"]) for c in he["criteria"]), he["criteria"])
        self.assertIn("Scope and users", {c["criterion"] for c in en["criteria"]})
        # Display only: the employee's ledger and META are the same either way.
        self.assertEqual(he["title"], en["title"])
        self.assertEqual(he["status"], en["status"])
        # The queue takes the language too, and an unknown one means English.
        status, listing = self.post(REVIEWER, action="review_list", status="all", lang="he")
        self.assertEqual(status, 200, listing)
        status, other = self.post(REVIEWER, action="review_get", initiative_id=iid, lang="fr")
        self.assertEqual([r["label"] for r in other["rows"]], [r["label"] for r in en["rows"]])

    def test_reviewer_opens_the_deep_dive(self):
        iid, _ = self.run_dana(deep_dive=False)
        _, detail = self.post(REVIEWER, action="review_get", initiative_id=iid)
        self.assertFalse(detail["can_deep_dive"])            # not before the employee's "I confirm"
        self.post(DANA, action="interview_declare", initiative_id=iid)
        status, detail = self.post(REVIEWER, action="review_get", initiative_id=iid)
        self.assertEqual(status, 200, detail)
        self.assertEqual(detail["phase"], 1)
        self.assertTrue(detail["deep_dive_topics"])
        self.assertTrue(detail["can_deep_dive"])
        self.assertFalse(detail["can_approve"])              # tier 3: approve only after the deep dive
        status, body = self.post(REVIEWER, action="review_decide", initiative_id=iid, decision="approve")
        self.assertEqual(status, 409, body)
        status, detail = self.post(REVIEWER, action="review_decide", initiative_id=iid, decision="deep_dive",
                                   note="Looks useful, let's check the details")
        self.assertEqual(status, 200, detail)
        self.assertEqual(detail["status"], "deep_dive")
        meta = ledger.get_meta(iid)
        self.assertEqual((meta["status"], meta["phase"]), ("draft", 2))
        # The reviewer still sees it while the employee answers: the detail, and the open queue.
        status, detail = self.post(REVIEWER, action="review_get", initiative_id=iid)
        self.assertEqual(status, 200, detail)
        self.assertEqual(detail["status"], "deep_dive")
        status, listing = self.post(REVIEWER, action="review_list", status="open")
        self.assertEqual(status, 200, listing)
        [item] = [i for i in listing["items"] if i["initiative_id"] == iid]
        self.assertEqual(item["status"], "deep_dive")
        self.assertTrue(item["waiting_for_employee"])
        # The overview's facts ride along on every queue row.
        for key in ("platform", "confirmed", "pending_question", "decision", "decided_at", "sla_days", "hours_saved",
                    "value_per_year", "budget"):
            self.assertIn(key, item)
        self.assertIsNone(item["decision"])
        # No decision or level change until the deep dive is submitted.
        status, body = self.post(REVIEWER, action="review_decide", initiative_id=iid, decision="reject", note="nope")
        self.assertEqual(status, 409, body)
        status, body = self.post(REVIEWER, action="review_override_tier", initiative_id=iid, tier=2,
                                 reason="Smaller audience")
        self.assertEqual(status, 409, body)
        status, body = self.post(REVIEWER, action="review_ask", initiative_id=iid, text="Who owns the site?")
        self.assertEqual(status, 409, body)
        self.assertEqual(ledger.get_meta(iid)["status"], "draft")
        self.assertEqual(detail["deep_dive_opened"]["note"], "Looks useful, let's check the details")
        self.assertFalse(detail["can_deep_dive"])
        turns = ledger.get_turns(iid, 200)
        self.assertTrue(any("Cora CoE decided to go ahead" in t["text"] for t in turns), [t["text"] for t in turns])
        status, body = self.get(DANA, interview=iid)
        self.assertEqual(body["phase"], 2)
        self.assertFalse(body["done"])
        # The deep dive asks a phase-2 question right away.
        self.assertTrue(body["card"] or body["reply"])
        if body["card"]:
            self.assertTrue(any(self.k.questions[q].phase == 2 for q in body["card"]["question_ids"]), body["card"])
        # Progress counts against the deep dive's own budget, not the tier's 8 questions.
        self.assertGreater(body["progress"]["remaining"], 2, body["progress"])
        # An agent line without a card (an owner's answer arriving) doesn't close the open card.
        if body["card"]:
            ledger.append_turn(iid, "agent", "The IT team answered: who runs it: IT.")
            _, resumed = self.get(DANA, interview=iid)
            self.assertEqual(resumed["card"]["card_id"], body["card"]["card_id"])
        _, mine = self.get(DANA, interviews="mine")
        [item] = [i for i in mine["items"] if i["initiative_id"] == iid]
        self.assertTrue(item["deep_dive_open"])

    def test_deep_dive_closes_when_submitted(self):
        iid, _ = self.run_dana()
        meta = ledger.get_meta(iid)
        self.assertEqual(meta["status"], "submitted")
        self.assertTrue(meta["deep_dive"]["done_at"])
        status, detail = self.post(REVIEWER, action="review_get", initiative_id=iid)
        self.assertEqual(status, 200, detail)
        self.assertEqual(detail["status"], "in_review")
        self.assertTrue(detail["deep_dive_opened"]["done_at"])

    def test_deep_dive_only_from_an_idea(self):
        iid, _ = self.run_dana()                             # already through the deep dive
        status, body = self.post(REVIEWER, action="review_decide", initiative_id=iid, decision="deep_dive")
        self.assertEqual(status, 409, body)

    def test_consistency_check_asks_once(self):
        iid = self.start()["initiative_id"]
        ledger.update_meta(iid, pattern_id="P19", phase=2)   # autonomy is a deep-dive question now
        with mock.patch.object(llm, "extract", return_value=llm.ExtractResult(
                [_u("BP1", STORY), _u("AU1", "act"), _u("AU2", "no")], "en", False)):
            _, body = self.post(DANA, action="interview_turn", initiative_id=iid, message=STORY)
        self.assertEqual(body["card"]["type"], "autonomy_picker", body)
        self.assertEqual(ledger.get_meta(iid)["checked"], ["acts_unchecked"])
        self.assertEqual(self.llm.reply_calls[-1]["move"].check, "acts_unchecked")
        # Keeping the answer: the check is not asked again.
        _, body = self.post(DANA, action="interview_card_answer", initiative_id=iid, card_id=body["card"]["card_id"],
                            answers={"AU1": "act", "AU2": "no"})
        self.assertFalse(body["card"] and body["card"]["type"] == "autonomy_picker", body["card"])

    def test_where_it_runs_comes_from_the_message_that_named_the_product(self):
        # The extractor keeps "Azure OpenAI" and drops "in our own Azure subscription" (UI test, 2026-11-26).
        iid = self.start()["initiative_id"]
        # Until the product is named the vendor module is closed, so its rows are "not applicable".
        ledger.upsert_rows(iid, [{"question_id": q, "status": "not_applicable"} for q in ("M4.2", "M4.4")])
        message = "We plan Azure OpenAI, running in our own Azure subscription, data stored in the EU (Sweden Central)."
        with mock.patch.object(llm, "extract", return_value=llm.ExtractResult(
                [_u("BP1", STORY), _u("ST3", "Azure OpenAI")], "en", False)):
            self.post(DANA, action="interview_turn", initiative_id=iid, message=message)
        rows = ledger.get_ledger(iid)
        self.assertEqual(((rows.get("M4.2") or {}).get("value"), (rows.get("M4.2") or {}).get("status")),
                         ("our_cloud", "inferred"))
        self.assertEqual((rows.get("M4.4") or {}).get("value"), "EU (Sweden Central)")

    def test_level_raising_guesses_are_dropped(self):
        # "Sends to an outside AI service" and "built with: something else" read from the story raise the level on
        # their own, so they are asked, never guessed; a platform the employee names is still taken.
        iid = self.start()["initiative_id"]
        with mock.patch.object(llm, "extract", return_value=llm.ExtractResult(
                [_u("BP1", STORY), _u("SH3", "yes"), _u("ST5", "other")], "en", False)):
            self.post(DANA, action="interview_turn", initiative_id=iid, message=STORY)
        rows = ledger.get_ledger(iid)
        for qid in ("SH3", "ST5"):
            self.assertNotIn(gating.row_status(rows.get(qid)), (gating.CONFIRMED, gating.INFERRED), qid)
        self.assertTrue(orchestrator._guess_dropped({"question_id": "ST5", "value": "other"}, []))
        self.assertFalse(orchestrator._guess_dropped({"question_id": "ST5", "value": "copilot_studio"}, []))
        self.assertFalse(orchestrator._guess_dropped({"question_id": "SH3", "value": "yes"}, ["SH3"]))

    def test_restricted_uses_are_never_taken_from_a_guess(self):
        # KO is a compliance answer: a value read from the story is dropped, so the employee is asked.
        iid = self.start()["initiative_id"]
        with mock.patch.object(llm, "extract", return_value=llm.ExtractResult(
                [_u("BP1", STORY), _u("KO", ["none"])], "en", False)):
            self.post(DANA, action="interview_turn", initiative_id=iid, message=STORY)
        self.assertNotIn(gating.row_status(ledger.get_ledger(iid).get("KO")), (gating.CONFIRMED, gating.INFERRED))

    def test_an_answer_can_be_changed_from_the_summary(self):
        # UI test 2026-11-29: a wrong card answer could only be fixed by starting over.
        iid = self.start()["initiative_id"]
        ledger.upsert_rows(iid, [{"question_id": "SG1", "value": "pilot", "status": "confirmed", "source": "card",
                                  "confidence": 1.0}])
        status, body = self.post(DANA, action="interview_edit_answer", initiative_id=iid, question_id="SG1")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["card"]["question_ids"], ["SG1"])
        self.assertIn("How far along is it?", body["reply"])
        # The card starts from the current answer, and the reply names it.
        self.assertEqual(body["card"]["current"], {"SG1": "pilot"})
        self.assertIn("Right now it's", body["reply"])
        status, body = self.post(DANA, action="interview_card_answer", initiative_id=iid,
                                 card_id=body["card"]["card_id"], answers={"SG1": "idea"})
        self.assertEqual(status, 200, body)
        row = ledger.get_ledger(iid)["SG1"]
        self.assertEqual((row["value"], row["status"]), ("idea", "confirmed"))
        kinds = [h["kind"] for h in ledger.get_meta(iid).get("history") or []]
        self.assertIn("edit_answer", kinds)

    def test_changing_an_answer_needs_a_real_question(self):
        iid = self.start()["initiative_id"]
        self.assertEqual(self.post(DANA, action="interview_edit_answer", initiative_id=iid, question_id="NOPE")[0], 400)

    def test_an_answer_can_be_changed_on_the_confirmation_screen_until_i_confirm(self):
        # Owner decision 2026-11-29: after submitting, answers stay editable until "I confirm".
        iid, _ = self.run_dana(deep_dive=False)
        submitted = ledger.get_meta(iid)["status"]
        status, body = self.post(DANA, action="interview_edit_answer", initiative_id=iid, question_id="SG1")
        self.assertEqual(status, 200, body)
        self.assertFalse(body["done"])
        self.assertEqual(ledger.get_meta(iid)["status"], "draft")
        status, body = self.post(DANA, action="interview_card_answer", initiative_id=iid,
                                 card_id=body["card"]["card_id"], answers={"SG1": "exploring"})
        self.assertEqual(status, 200, body)
        self.assertTrue(body["done"], body)                     # sent again right away
        self.assertEqual(ledger.get_meta(iid)["status"], submitted)
        self.assertEqual(ledger.get_ledger(iid)["SG1"]["value"], "exploring")
        # After "I confirm", or once a reviewer decided, it can't be changed any more.
        self.post(DANA, action="interview_declare", initiative_id=iid)
        self.assertEqual(self.post(DANA, action="interview_edit_answer", initiative_id=iid, question_id="SG1")[0], 409)


def asks_shown(responses):
    """Questions the employee saw: the greeting's story question plus every later reply that was not the end."""
    return sum(1 for r in responses if not r["done"])


# An email drafter in Claude Enterprise (knowledge map, *Worked examples*): a story an extractor reads fully.
EMAIL_STORY = ("I want to draft follow-up emails to customers faster from our public product sheets. "
               "Just for me, in Claude Enterprise, no extra cost; I am already trying it.")
EMAIL_CHAT = [
    _u("BP1", EMAIL_STORY, 0.95, "draft follow-up emails"), _u("ID1", "Sales email drafter", 0.9, "follow-up emails"),
    _u("ST1", ["content"], 0.9, "draft"), _u("US1", ["me"], 0.95, "Just for me"),
    _u("US3", ["employees"], 0.9, "Just for me"), _u("ST2", "existing_claude", 0.9, "Claude Enterprise"),
    _u("DS1", ["web"], 0.9, "public product sheets"), _u("AU1", "suggest", 0.9, "draft"),
    _u("ST6", "not_shared", 0.9, "Just for me"), _u("CR1", 0, 0.9, "no extra cost"),
    _u("SG1", "exploring", 0.9, "already trying it"),
]
EMAIL_ANSWERS = {"ST5": "approved_chat", "SH3": "no", "CR4": "no", "AU2": "yes", "SN4": "public"}


def answer_email_card(k, card):
    kind, qids = card["type"], card["question_ids"]
    if kind == "data_checker":
        return {"_items": ["none"], **({"SN4": "public"} if "SN4" in qids else {})}
    if kind == "roi_calculator":
        value = round(1 * 3 * 0.3 * card["working_weeks"] * card["hourly_cost"])
        return {"US2": 1, "VL2": 3, "VL3": 0.3, "VL4": value, "VL5": "medium"}
    if kind == "audience_scale":
        return {qid: "me" for qid in qids}
    if kind == "autonomy_picker":
        return {"AU1": "suggest", **({"AU2": "yes"} if card.get("oversight_question") else {})}
    if kind == "system_picker":
        return {qids[0]: ["web"], f"{qids[0]}_access": {"web": "read"}}
    if kind == "choice" and qids[0] in EMAIL_ANSWERS:
        return {qids[0]: EMAIL_ANSWERS[qids[0]]}
    return answer_card(k, card)


class AskCountTest(ApiTestCase):
    """Session 11: count the questions the employee is asked."""

    def test_email_drafter_finishes_in_seven_asks(self):
        with mock.patch.dict(DANA_CHAT, {"follow-up emails": EMAIL_CHAT}):
            iid = self.start()["initiative_id"]
            responses = [None]
            status, body = self.post(DANA, action="interview_turn", initiative_id=iid, message=EMAIL_STORY)
            responses.append(body)
            for _ in range(12):
                if body["done"]:
                    break
                card = body["card"]
                self.assertIsNotNone(card, body["reply"])
                status, body = self.post(DANA, action="interview_card_answer", initiative_id=iid,
                                         card_id=card["card_id"], answers=answer_email_card(self.k, card))
                self.assertEqual(status, 200, body)
                responses.append(body)
        self.assertTrue(body["done"])
        self.assertEqual((body["result"]["tier"], body["result"]["open_items"]), (1, []))
        asked = planner.questions_asked(ledger.get_ledger(iid))
        self.assertLessEqual(asked, 7)  # 6 in the knowledge map, plus the restricted-uses card (Nov 2026)
        self.assertLess(asked, planner.QUESTION_BUDGET)  # finished because nothing was left, not on the budget
        self.assertEqual(asked, 1 + sum(1 for r in responses[1:] if not r["done"]))

    def test_questions_asked_counting(self):
        led = {
            # one card, three rows; one of them routed later (keeps its card_id)
            "SN1": make_row("SN1", "no", evidence={"card_id": "data_checker:SN1+SN2+SN4"}),
            "SN2": make_row("SN2", "no", evidence={"card_id": "data_checker:SN1+SN2+SN4"}),
            "SN4": {**make_row("SN4", None, "routed", routed_to="site_owner"),
                    "evidence": {"card_id": "data_checker:SN1+SN2+SN4"}},
            # a whole card answered in one chat message: one ask
            "AU1": make_row("AU1", "inform", evidence={"turn": 6, "asked": True}),
            "AU2": make_row("AU2", "yes", evidence={"turn": 6, "asked": True}),
            # "not sure" in chat to the question just asked
            "CR1": make_row("CR1", "unsure", "unsure", evidence={"turn": 8, "asked": True}),
            # volunteered in the story: not an ask
            "US1": make_row("US1", ["me"], evidence={"turn": 2, "quote": "just me"}),
        }
        self.assertEqual(planner.questions_asked(led), 3)

    def test_chat_not_sure_counts_as_asked(self):
        rows = orchestrator.extract_rows([_u("CR1", llm.UNSURE, 0.9)], {}, ["CR1"], self.pack.confidence, 7, False)
        self.assertEqual(rows[0]["status"], "unsure")
        self.assertTrue(rows[0]["evidence"]["asked"])

    def test_route_keeps_card_id(self):
        led = {"SN4": make_row("SN4", "unsure", "unsure", source="card", evidence={"card_id": "c1", "turn": 3})}
        row = orchestrator._route_row(self.k, {"question_id": "SN4", "owner": "site_owner"}, "route", led)
        self.assertEqual(row["evidence"]["card_id"], "c1")
        self.assertNotIn("note", row)


class LeftoverTierTest(ApiTestCase):
    def test_tier_2_flow_that_hits_the_budget_stays_tier_2(self):
        iid = self.start()["initiative_id"]
        rows = []
        for i, row in enumerate(finance_powerbi().values()):
            rows.append({**row, "evidence": {"card_id": f"card-{i % planner.QUESTION_BUDGET}", "turn": i}})
        ledger.upsert_rows(iid, rows)
        ledger.update_meta(iid, last_asked=[], pattern_id="P1")   # no fresh pattern match → no confirm card
        with mock.patch.object(llm, "extract", return_value=llm.ExtractResult([], "en", False)):
            status, body = self.post(DANA, action="interview_turn", initiative_id=iid, message="That's all I know")
        self.assertEqual(status, 200, body)
        self.assertTrue(body["done"])
        self.assertEqual(body["result"]["tier"], 2)
        self.assertFalse(any("for now" in line for line in body["result"]["explanation"]), body["result"])
        meta = ledger.get_meta(iid)
        self.assertEqual((meta["tier"], meta["tier_provisional"]), (2, False))
        rows = ledger.get_ledger(iid)
        leftovers = [q for q, r in rows.items() if r.get("status") == "routed"]
        self.assertTrue(leftovers)
        self.assertTrue(all(rows[q].get("note") == "for_review" for q in leftovers), leftovers)
        self.assertEqual(rows.get("M7.1", {}).get("status", "not_applicable"), "not_applicable")  # M7 never opened
        self.assertTrue(any("covered in the review" in i["label"] for i in body["result"]["open_items"]))


class IdempotencyTest(ApiTestCase):
    def test_repeated_turn_is_ignored(self):
        iid = self.start()["initiative_id"]
        status, first = self.post(DANA, action="interview_turn", initiative_id=iid, message=STORY, client_turn_id="t-1")
        self.assertEqual(status, 200)
        before = ledger.get_turns(iid, 100)
        calls = len(self.llm.extract_calls)
        status, again = self.post(DANA, action="interview_turn", initiative_id=iid, message=STORY, client_turn_id="t-1")
        self.assertEqual(status, 200, again)
        self.assertEqual(ledger.get_turns(iid, 100), before)          # nothing appended
        self.assertEqual(len(self.llm.extract_calls), calls)          # no second extract
        self.assertEqual((again["reply"], again["card"]), (first["reply"], first["card"]))
        self.assertIn("turns", again)                                 # the resume shape
        self.assertEqual(before[1]["client_turn_id"], "t-1")
        # a new id is a new turn
        self.post(DANA, action="interview_turn", initiative_id=iid, message="Something new", client_turn_id="t-2")
        self.assertEqual(len(ledger.get_turns(iid, 100)), len(before) + 2)

    def test_repeated_card_answer_is_ignored(self):
        iid = self.start()["initiative_id"]
        self.post(DANA, action="interview_turn", initiative_id=iid, message=STORY)
        card = ledger.get_turns(iid, 5)[-1]["card"]
        args = dict(action="interview_card_answer", initiative_id=iid, card_id=card["card_id"],
                    answers=answer_card(self.k, card), client_turn_id="c-1")
        status, first = self.post(DANA, **args)
        self.assertEqual(status, 200, first)
        count = len(ledger.get_turns(iid, 100))
        status, again = self.post(DANA, **args)                       # the card is no longer open, but it's a retry
        self.assertEqual(status, 200, again)
        self.assertEqual(len(ledger.get_turns(iid, 100)), count)
        self.assertEqual(again["card"], first["card"])

    def test_retry_after_finish_returns_the_result(self):
        iid = self.start()["initiative_id"]
        ledger.upsert_rows(iid, [{**r, "evidence": {"card_id": f"c{i}"}}
                                 for i, r in enumerate(finance_powerbi().values())])
        ledger.update_meta(iid, pattern_id="P1")
        with mock.patch.object(llm, "extract", return_value=llm.ExtractResult([], "en", False)):
            _, done = self.post(DANA, action="interview_turn", initiative_id=iid, message="done", client_turn_id="x")
            status, again = self.post(DANA, action="interview_turn", initiative_id=iid, message="done",
                                      client_turn_id="x")
        self.assertTrue(done["done"])
        self.assertEqual(status, 200)                                 # not 409
        self.assertEqual(again["result"], done["result"])


# ── Start, auth, listing ─────────────────────────────────────────────────────────────────────
class StartAndAuthTest(ApiTestCase):
    def test_start_greets_and_prefills_from_sign_in(self):
        body = self.start()
        self.assertTrue(body["reply"].startswith("Hi Dana."))
        self.assertIn("in your own words", body["reply"])
        self.assertIsNone(body["card"])                     # free text first; the picker only if the story is vague
        self.assertEqual(len(body["examples"]), 3)
        self.assertEqual(body["phase"], 1)
        self.assertFalse(body["done"])
        rows = ledger.get_ledger(body["initiative_id"])
        self.assertEqual(rows["ID2"]["value"], "Dana Cohen")
        self.assertEqual((rows["ID2"]["status"], rows["ID2"]["source"]), ("inferred", "sign_in"))
        self.assertNotIn("ID3", rows)  # no department claim: the planner asks it later
        meta = ledger.get_meta(body["initiative_id"])
        self.assertEqual(meta["owner_sub"], "user-dana")

    def test_department_claim_prefills_id3(self):
        body = self.start({**DANA, "custom:department": "HR"})
        self.assertEqual(ledger.get_ledger(body["initiative_id"])["ID3"]["value"], "HR")

    def test_401_without_claims(self):
        status, _ = self.post(None, action="interview_start")
        self.assertEqual(status, 401)
        status, _ = self.get(None, interviews="mine")
        self.assertEqual(status, 401)
        status, _ = self.post({"email": "x@example.com"}, action="interview_turn", initiative_id="AIN-1", message="hi")
        self.assertEqual(status, 401)

    def test_403_for_someone_elses_initiative(self):
        iid = self.start()["initiative_id"]
        status, _ = self.post(OMER, action="interview_turn", initiative_id=iid, message="hello")
        self.assertEqual(status, 403)
        status, _ = self.get(OMER, interview=iid)
        self.assertEqual(status, 403)
        status, _ = self.post(OMER, action="interview_submit", initiative_id=iid)
        self.assertEqual(status, 403)

    def test_404_and_400(self):
        self.assertEqual(self.get(DANA, interview="AIN-2026-NOPE00")[0], 404)
        iid = self.start()["initiative_id"]
        self.assertEqual(self.post(DANA, action="interview_turn", initiative_id=iid, message="  ")[0], 400)
        self.assertEqual(self.post(DANA, action="interview_bogus")[0], 400)

    def test_interviews_mine_lists_only_callers_items(self):
        a = self.start(DANA)["initiative_id"]
        b = self.start(DANA)["initiative_id"]
        self.start(OMER)
        status, body = self.get(DANA, interviews="mine")
        self.assertEqual(status, 200)
        self.assertEqual({i["initiative_id"] for i in body["items"]}, {a, b})
        for item in body["items"]:
            self.assertEqual((item["status"], item["holder"], item["tier"]), ("draft", "You", None))

    def test_resume_returns_turns_and_open_card(self):
        iid = self.start()["initiative_id"]
        _, after = self.post(DANA, action="interview_turn", initiative_id=iid, message=STORY)
        status, body = self.get(DANA, interview=iid)
        self.assertEqual(status, 200)
        self.assertEqual([t["role"] for t in body["turns"]], ["agent", "user", "agent"])
        self.assertEqual(body["card"], after["card"])
        self.assertEqual(body["reply"], after["reply"])
        self.assertFalse(body["done"])
        self.assertNotIn("tier", json.dumps(body).lower())


    def test_knowledge_error_is_500(self):
        with mock.patch.object(kn, "load_knowledge", side_effect=kn.KnowledgeError("bad yaml")):
            status, body = self.post(DANA, action="interview_start")
        self.assertEqual(status, 500)
        self.assertIn("configuration", body["error"])


# ── Turn loop details ────────────────────────────────────────────────────────────────────────
class TurnLoopTest(ApiTestCase):
    def test_story_maps_confidence_to_status_and_matches_a_pattern(self):
        iid = self.start()["initiative_id"]
        _, body = self.post(DANA, action="interview_turn", initiative_id=iid, message=STORY)
        rows = ledger.get_ledger(iid)
        self.assertEqual(rows["BP1"]["status"], "confirmed")            # the question just asked
        self.assertTrue(rows["BP1"]["evidence"]["asked"])
        self.assertEqual(rows["US1"]["status"], "inferred")             # 0.9 ≥ inferred_min
        self.assertEqual(rows["DS1"]["status"], "needs_confirmation")   # 0.6 between the thresholds
        self.assertEqual(rows["ID1"]["status"], "needs_confirmation")
        self.assertEqual(rows["US1"]["evidence"], {"turn": 2, "quote": "Employees"})
        meta = ledger.get_meta(iid)
        self.assertIn(meta["pattern_id"], ("P1", "P19"))
        self.assertIsNotNone(meta["tier"])                              # stored on META...
        self.assertEqual(body["card"]["type"], "confirm")               # ...never sent: the next move is a confirmation
        self.assertNotIn("tier", json.dumps(body).lower())
        self.assertTrue(any(r["status"] == "not_applicable" for r in rows.values()))

    def test_low_confidence_is_dropped(self):
        iid = self.start()["initiative_id"]
        with mock.patch.object(llm, "extract", return_value=llm.ExtractResult(
                [_u("BP1", STORY), _u("SN1", "yes", 0.3)], "en", False)):
            self.post(DANA, action="interview_turn", initiative_id=iid, message=STORY)
        self.assertNotIn("SN1", ledger.get_ledger(iid))

    def test_correction_updates_us1_with_history(self):
        iid = self.start()["initiative_id"]
        ledger.upsert_rows(iid, [make_row("US1", ["team"])])
        ledger.update_meta(iid, last_asked=["SG1"])
        self.llm.correction_for = {"two teams": [_u("US1", ["multi_department"], 0.9, "two teams")]}
        status, _ = self.post(DANA, action="interview_turn", initiative_id=iid,
                              message="Actually it's for two teams")
        self.assertEqual(status, 200)
        row = ledger.get_ledger(iid)["US1"]
        self.assertEqual(row["value"], ["multi_department"])
        self.assertEqual(row["status"], "confirmed")
        self.assertEqual(row["history"][-1]["value"], ["team"])

    def test_confirmed_rows_are_not_overwritten_without_correction(self):
        iid = self.start()["initiative_id"]
        ledger.upsert_rows(iid, [make_row("US1", ["team"])])
        with mock.patch.object(llm, "extract", return_value=llm.ExtractResult(
                [_u("US1", ["all_employees"], 0.95)], "en", False)):
            self.post(DANA, action="interview_turn", initiative_id=iid, message="It is for everyone I guess")
        self.assertEqual(ledger.get_ledger(iid)["US1"]["value"], ["team"])

    def test_unsure_from_chat(self):
        iid = self.start()["initiative_id"]
        ledger.update_meta(iid, last_asked=["SN1"])
        with mock.patch.object(llm, "extract", return_value=llm.ExtractResult(
                [_u("SN1", llm.UNSURE, 0.9, "not sure")], "en", False)):
            self.post(DANA, action="interview_turn", initiative_id=iid, message="not sure")
        self.assertEqual(ledger.get_ledger(iid)["SN1"]["status"], "unsure")

    def test_plain_question_never_blocks(self):
        iid = self.start()["initiative_id"]
        ledger.update_meta(iid, last_asked=["CR1"])
        with mock.patch.object(llm, "extract", return_value=llm.ExtractResult([], "en", False)):
            self.post(DANA, action="interview_turn", initiative_id=iid, message="hmm")
            self.assertNotIn("CR1", ledger.get_ledger(iid))
            ledger.update_meta(iid, last_asked=["CR1"])
            self.post(DANA, action="interview_turn", initiative_id=iid, message="hmm again")
        row = ledger.get_ledger(iid)["CR1"]
        self.assertIn(row["status"], ("unsure", "routed"))  # CR1 has an owner, so it is routed straight away

    def test_free_text_reply_is_the_answer(self):
        iid = self.start()["initiative_id"]
        ledger.update_meta(iid, last_asked=["BP4"])
        with mock.patch.object(llm, "extract", return_value=llm.ExtractResult([], "en", False)):
            self.post(DANA, action="interview_turn", initiative_id=iid, message="We keep losing hours every week")
        self.assertEqual(ledger.get_ledger(iid)["BP4"]["value"], "We keep losing hours every week")

    def test_time_budget_skips_the_llm_reply(self):
        # Under 2 s left of the 25 s turn: the template, no reply call.
        iid = self.start()["initiative_id"]
        ticks = iter([0.0])
        with mock.patch.object(orchestrator.time, "monotonic", side_effect=lambda: next(ticks, 23.5)):
            status, body = self.post(DANA, action="interview_turn", initiative_id=iid, message=STORY)
        self.assertEqual(status, 200)
        self.assertEqual(self.llm.reply_calls, [])
        self.assertTrue(body["reply"])

    def test_reply_gets_what_is_left_of_the_turn(self):
        iid = self.start()["initiative_id"]
        ticks = iter([0.0])
        with mock.patch.object(orchestrator.time, "monotonic", side_effect=lambda: next(ticks, 15.0)):
            self.post(DANA, action="interview_turn", initiative_id=iid, message=STORY)
        self.assertEqual(self.llm.reply_calls[-1]["timeout"], orchestrator.TURN_BUDGET_S - 15.0)

    def test_routed_answers_are_mentioned_in_the_reply(self):
        iid = self.start()["initiative_id"]
        # SN4 (how sensitive) belongs to the deep dive; no pattern confirm card ahead of the route.
        ledger.update_meta(iid, last_asked=["SN4"], pattern_id="P19", phase=2)
        with mock.patch.object(llm, "extract", return_value=llm.ExtractResult(
                [_u("BP1", STORY), _u("SN4", llm.UNSURE, 0.9, "not sure")], "en", False)):
            _, body = self.post(DANA, action="interview_turn", initiative_id=iid, message="Not sure. " + STORY)
        routed = self.llm.reply_calls[-1]["routed_now"]
        self.assertEqual(routed, [{"label": "How sensitive the information is", "owner": "the SharePoint site owner",
                                   "owner_id": "site_owner"}])
        self.assertIn("I'll check how sensitive the information is with the SharePoint site owner.", body["reply"])

    def test_hebrew_message_sets_language(self):
        iid = self.start()["initiative_id"]
        self.post(DANA, action="interview_turn", initiative_id=iid, message="אני רוצה בוט שעונה על שאלות")
        self.assertEqual(ledger.get_meta(iid)["language"], "he")

    def test_turn_after_submit_is_409(self):
        iid = self.start()["initiative_id"]
        self.post(DANA, action="interview_submit", initiative_id=iid)
        status, _ = self.post(DANA, action="interview_turn", initiative_id=iid, message="one more thing")
        self.assertEqual(status, 409)


# ── Card answers ─────────────────────────────────────────────────────────────────────────────
    def test_confirmed_answers_are_offered_only_for_a_likely_correction(self):
        iid = self.start()["initiative_id"]
        ledger.upsert_rows(iid, [make_row("US1", ["team"])])
        self.post(DANA, action="interview_turn", initiative_id=iid, message="It reads the HR policies")
        self.assertEqual(self.llm.extract_calls[-1]["confirmed"], {})
        self.post(DANA, action="interview_turn", initiative_id=iid,
                  message="Correction: we would build it in Power Automate, not Copilot Studio")
        self.assertIn("US1", self.llm.extract_calls[-1]["confirmed"])


class CardAnswerTest(ApiTestCase):
    def _open(self, card_type, qids, ledger_rows=None):
        iid = self.start()["initiative_id"]
        rows = ledger.get_ledger(iid)
        if ledger_rows:
            ledger.upsert_rows(iid, list(ledger_rows.values()))
            rows = ledger.get_ledger(iid)
        card = planner.build_card(card_type, self.k, self.pack, qids, rows)
        ledger.append_turn(iid, "agent", "a question", card=card)
        return iid, card

    def answer(self, iid, card, answers):
        return self.post(DANA, action="interview_card_answer", initiative_id=iid, card_id=card["card_id"],
                         answers=answers)

    def test_card_id_must_match_last_agent_card(self):
        iid, card = self._open("choice", ["ST2"])
        status, body = self.post(DANA, action="interview_card_answer", initiative_id=iid,
                                 card_id="choice:SG1", answers={"SG1": "idea"})
        self.assertEqual(status, 400, body)

    def test_card_answer_is_confirmed_with_card_id(self):
        iid, card = self._open("choice", ["ST2"])
        status, _ = self.answer(iid, card, {"ST2": "existing_copilot"})
        self.assertEqual(status, 200)
        row = ledger.get_ledger(iid)["ST2"]
        self.assertEqual((row["status"], row["source"], row["confidence"]), ("confirmed", "card", 1.0))
        self.assertEqual(row["evidence"]["card_id"], card["card_id"])
        turns = ledger.get_turns(iid, 10)
        card_turn = [t for t in turns if t["role"] == "card"][-1]
        self.assertTrue(card_turn["text"].startswith("Selected: "))
        self.assertIsNone(ID_LEAK.search(card_turn["text"]))

    def test_confirm_card_unchanged_display_value_keeps_raw(self):
        """Session 08: the confirm card sends the display text back for unchanged items."""
        rows = {"DS1": {"question_id": "DS1", "value": ["sharepoint"], "status": "needs_confirmation",
                        "source": "user_message", "confidence": 0.7},
                "ID1": {"question_id": "ID1", "value": "Benefits bot", "status": "needs_confirmation",
                        "source": "user_message", "confidence": 0.7}}
        iid, card = self._open("confirm", ["DS1", "ID1"], rows)
        shown = {i["question_id"]: i["value"] for i in card["items"]}
        self.assertNotEqual(shown["DS1"], ["sharepoint"])  # a label, not the stored value
        status, body = self.answer(iid, card, {"DS1": shown["DS1"], "ID1": "Benefits Q&A assistant"})
        self.assertEqual(status, 200, body)
        got = ledger.get_ledger(iid)
        self.assertEqual((got["DS1"]["value"], got["DS1"]["status"]), (["sharepoint"], "confirmed"))
        self.assertEqual(got["ID1"]["value"], "Benefits Q&A assistant")

    def test_unsure_and_skip(self):
        iid, card = self._open("data_checker", ["SN1", "SN2"])
        self.answer(iid, card, {"SN1": "__unsure__", "SN2": "__skip__"})
        rows = ledger.get_ledger(iid)
        self.assertEqual(rows["SN1"]["status"], "unsure")
        self.assertEqual((rows["SN2"]["status"], rows["SN2"]["note"]), ("unsure", "skipped"))

    def test_pattern_picker_applies_prefill(self):
        iid, card = self._open("pattern_picker", ["ST1"])
        status, body = self.answer(iid, card, {"ST1": "P19"})
        self.assertEqual(status, 200)
        rows = ledger.get_ledger(iid)
        self.assertEqual((rows["ST1"]["value"], rows["ST1"]["status"]), (["qa_docs"], "confirmed"))
        self.assertEqual((rows["DS1"]["status"], rows["DS1"]["source"], rows["DS1"]["confidence"]),
                         ("inferred", "pattern", 0.7))
        self.assertEqual(ledger.get_meta(iid)["pattern_id"], "P19")
        self.assertEqual(body["card"]["type"], "confirm")  # pattern_applied → show the prefill for confirmation
        self.assertIn("Selected: HR policy and benefits Q&A", [t["text"] for t in ledger.get_turns(iid, 10)])

    def test_pattern_picker_other_keeps_typed_idea(self):
        iid, card = self._open("pattern_picker", ["ST1"])
        idea = "  Check supplier invoices   against the purchase orders "
        status, body = self.answer(iid, card, {"ST1": "other", "ST1_other": idea})
        self.assertEqual(status, 200, body)
        rows = ledger.get_ledger(iid)
        clean = "Check supplier invoices against the purchase orders"
        self.assertEqual(rows["ST1"]["value"], ["other"])
        self.assertEqual(rows["ST1"]["evidence"]["other_text"], clean)
        self.assertEqual((rows["BP1"]["value"], rows["BP1"]["status"]), (clean, "confirmed"))
        card_turn = [t for t in ledger.get_turns(iid, 10) if t["role"] == "card"][-1]
        self.assertEqual(card_turn["text"], f"Selected: Something else: {clean}")

    def test_other_text_does_not_overwrite_a_told_story(self):
        rows = {"BP1": {"question_id": "BP1", "value": "Invoices take days", "status": "confirmed",
                        "source": "user_message", "confidence": 1.0}}
        iid, card = self._open("pattern_picker", ["ST1"], rows)
        self.answer(iid, card, {"ST1": "other", "ST1_other": "Invoice matching"})
        self.assertEqual(ledger.get_ledger(iid)["BP1"]["value"], "Invoices take days")

    def test_other_text_ignored_without_other_pick(self):
        iid, card = self._open("choice", ["ST2"])
        self.answer(iid, card, {"ST2": "build", "ST2_other": "something"})
        self.assertNotIn("other_text", ledger.get_ledger(iid)["ST2"]["evidence"])

    def test_every_choice_card_offers_something_else_once(self):
        card = planner.build_card("choice", self.k, self.pack, ["AU4"], {})
        self.assertEqual(card["options"][-1], {"value": "other", "label": "Something else"})
        st5 = planner.build_card("choice", self.k, self.pack, ["ST5"], {})   # the bank already has one
        self.assertEqual([o["value"] for o in st5["options"]].count("other"), 1)

    def test_choice_other_keeps_typed_text(self):
        iid, card = self._open("choice", ["AU4"])
        status, body = self.answer(iid, card, {"AU4": "other", "AU4_other": "Only the drafts, not the sent ones"})
        self.assertEqual(status, 200, body)
        row = ledger.get_ledger(iid)["AU4"]
        self.assertEqual((row["value"], row["evidence"]["other_text"]), ("other", "Only the drafts, not the sent ones"))
        card_turn = [t for t in ledger.get_turns(iid, 10) if t["role"] == "card"][-1]
        self.assertEqual(card_turn["text"], "Selected: Something else: Only the drafts, not the sent ones")

    def test_autonomy_other_keeps_typed_text(self):
        iid, card = self._open("autonomy_picker", ["AU1"])
        self.assertEqual(self.answer(iid, card, {"AU1": "other", "AU1_other": "Drafts, then waits"})[0], 200)
        row = ledger.get_ledger(iid)["AU1"]
        self.assertEqual((row["value"], row["evidence"]["other_text"]), ("other", "Drafts, then waits"))

    def test_data_checker_other_tile_keeps_typed_text(self):
        iid, card = self._open("data_checker", ["SN1", "SN2", "SN3", "SN5"])
        status, body = self.answer(iid, card, {"_items": ["other"], "_items_other": " Exam  grades "})
        self.assertEqual(status, 200, body)
        rows = ledger.get_ledger(iid)
        self.assertEqual((rows["SN1"]["status"], rows["SN1"]["evidence"]["other_text"]), ("unsure", "Exam grades"))
        self.assertEqual(rows["SN2"]["value"], "no")
        # The kinds-of-details card: a kind of its own on M1.3.
        iid, card = self._open("data_checker", ["M1.2", "M1.3"], ledger_of(SN1="yes"))
        self.answer(iid, card, {"_items": ["health", "other"], "_items_other": "Exam grades"})
        row = ledger.get_ledger(iid)["M1.3"]
        self.assertEqual((row["value"], row["evidence"]["other_text"]), (["health", "other"], "Exam grades"))

    def test_audience_scale_maps_steps(self):
        iid, card = self._open("audience_scale", ["US1", "US3", "ST6"])
        self.answer(iid, card, {"US1": "company", "US3": "company", "ST6": "company"})
        rows = ledger.get_ledger(iid)
        self.assertEqual(rows["US1"]["value"], ["all_employees"])
        self.assertEqual(rows["US3"]["value"], ["employees"])
        self.assertEqual(rows["ST6"]["value"], "org_catalog")
        self.assertEqual(self.answer(iid, card, {"US1": "galaxy"})[0], 400)

    def test_system_picker_keeps_access(self):
        iid, card = self._open("system_picker", ["DS1"])
        self.answer(iid, card, {"DS1": ["sharepoint"], "DS1_access": {"sharepoint": "read"}})
        rows = ledger.get_ledger(iid)
        self.assertEqual(rows["DS1"]["value"], ["sharepoint"])
        self.assertEqual(rows["DS1"]["evidence"]["access"], {"sharepoint": "read"})
        self.assertEqual((rows["M5.1"]["value"], rows["M5.1"]["source"]), ("read_only", "card"))

    def test_system_picker_write_access_sets_m51_read_write(self):
        iid, card = self._open("system_picker", ["DS1"])
        self.assertEqual(card["question_ids"], ["DS1"])
        status, _ = self.answer(iid, card, {"DS1": ["sharepoint", "crm"],
                                            "DS1_access": {"sharepoint": "read", "crm": "write"}})
        self.assertEqual(status, 200)
        row = ledger.get_ledger(iid)["M5.1"]
        self.assertEqual((row["value"], row["status"], row["source"]), ("read_write", "confirmed", "card"))
        self.assertEqual(row["evidence"]["card_id"], card["card_id"])

    def test_data_checker_items_are_translated(self):
        cases = [
            (["financials"], {"SN1": "no", "SN2": "yes", "SN3": "no", "SN5": "no"}),
            (["customer_contracts"], {"SN1": "no", "SN2": "no", "SN3": "no", "SN5": "yes"}),
            (["none"], {"SN1": "no", "SN2": "no", "SN3": "no", "SN5": "no"}),
            (["names", "salaries", "source_code"], {"SN1": "yes", "SN2": "no", "SN3": "yes", "SN5": "no"}),
        ]
        for picked, expected in cases:
            with self.subTest(picked=picked):
                iid, card = self._open("data_checker", ["SN1", "SN2", "SN3", "SN5"])
                status, body = self.answer(iid, card, {"_items": picked})
                self.assertEqual(status, 200, body)
                rows = ledger.get_ledger(iid)
                self.assertEqual({q: rows[q]["value"] for q in expected}, expected)
                self.assertTrue(all(rows[q]["status"] == "confirmed" for q in expected))
        rows = ledger.get_ledger(iid)  # the last case
        self.assertEqual(rows["M1.2"]["value"], ["name"])
        self.assertEqual(rows["M1.3"]["value"], ["financial"])

    def test_data_checker_classification_and_bad_items(self):
        iid, card = self._open("data_checker", ["SN1", "SN2", "SN4"])
        self.assertEqual([c["value"] for c in card["classification"]], ["public", "internal", "confidential", "restricted"])
        self.assertEqual(self.answer(iid, card, {"_items": ["names", "spaceships"]})[0], 400)
        status, _ = self.answer(iid, card, {"_items": ["none"], "SN4": "internal"})
        self.assertEqual(status, 200)
        rows = ledger.get_ledger(iid)
        self.assertEqual((rows["SN4"]["value"], rows["SN1"]["value"]), ("internal", "no"))

    def test_data_checker_fields_card_does_not_reset_answered_questions(self):
        # M1 is open (SN1 = yes); a card for the kinds of details only. "None of these" leaves SN1 alone.
        iid, card = self._open("data_checker", ["M1.2", "M1.3"], ledger_of(SN1="yes"))
        self.assertEqual({i["value"] for i in card["items"]},
                         {"names", "id_numbers", "contact_details", "salaries", "health", "other", "none"})
        self.answer(iid, card, {"_items": ["none"]})
        rows = ledger.get_ledger(iid)
        self.assertEqual(rows["SN1"]["value"], "yes")
        self.assertEqual((rows["M1.2"]["value"], rows["M1.3"]["value"]), (["none"], ["none"]))

    def test_autonomy_picker_oversight_row(self):
        iid, card = self._open("autonomy_picker", ["AU1", "AU2"])
        self.assertEqual(card["oversight_question"], "AU2")
        self.assertEqual(self.answer(iid, card, {"AU1": "suggest", "AU2": "maybe"})[0], 400)
        status, _ = self.answer(iid, card, {"AU1": "suggest", "AU2": "yes"})
        self.assertEqual(status, 200)
        rows = ledger.get_ledger(iid)
        self.assertEqual((rows["AU1"]["value"], rows["AU2"]["value"]), ("suggest", "yes"))
        iid, card = self._open("autonomy_picker", ["AU1", "AU2"])
        self.answer(iid, card, {"AU1": "inform", "AU2": "__unsure__"})
        self.assertEqual(ledger.get_ledger(iid)["AU2"]["status"], "unsure")

    def test_audience_customers_triggers_scope_gate_even_when_us3_was_filled(self):
        iid, card = self._open("audience_scale", ["US1", "ST6"], ledger_of(US3=["employees"]))
        self.assertNotIn("US3", card["question_ids"])
        status, body = self.answer(iid, card, {"US1": "customers", "ST6": "customers"})
        self.assertEqual(status, 200, body)
        self.assertEqual(ledger.get_ledger(iid)["US3"]["value"], ["employees", "customers"])
        self.assertTrue(body["done"])
        self.assertFalse(body["result"]["in_scope"])
        self.assertEqual(ledger.get_meta(iid)["status"], "out_of_scope")

    def test_roi_is_rechecked(self):
        iid, card = self._open("roi_calculator", ["VL2", "US2", "VL1", "VL3", "VL4", "VL5"])
        too_much = card["hourly_cost"] * card["working_weeks"] * 12 * 2 * 2
        status, _ = self.answer(iid, card, {"US2": 12, "VL2": 2, "VL4": too_much, "VL5": "low", "VL1": []})
        self.assertEqual(status, 400)
        value = round(12 * 2 * 0.3 * card["working_weeks"] * card["hourly_cost"])
        status, _ = self.answer(iid, card, {"US2": 12, "VL2": 2, "VL4": value, "VL5": "low", "VL1": ["quality"]})
        self.assertEqual(status, 200)
        rows = ledger.get_ledger(iid)
        self.assertEqual(rows["VL4"]["value"], value)        # stored exactly as sent
        self.assertEqual(rows["VL1"]["value"], "quality")    # VL1 is text (an older client's list is joined)
        self.assertEqual(rows["VL3"]["value"], 0.3)          # the implied share
        self.assertEqual(self.answer(iid, card, {"US2": -1, "VL2": 2, "VL4": 0})[0], 400)

    def test_roi_stores_vl3_from_the_client(self):
        # VL3 is not on the card (the review fills it at tier 3), but the ROI card always sends it.
        iid, card = self._open("roi_calculator", ["VL2", "US2"])
        value = round(4 * 2 * 0.25 * card["working_weeks"] * card["hourly_cost"])
        status, body = self.answer(iid, card, {"US2": 4, "VL2": 2, "VL3": 0.25, "VL4": value, "VL5": "high",
                                               "VL1": "Quality, Less risk"})
        self.assertEqual(status, 200, body)
        rows = ledger.get_ledger(iid)
        self.assertEqual((rows["VL3"]["value"], rows["VL3"]["source"]), (0.25, "card"))
        self.assertEqual(rows["VL1"]["value"], "Quality, Less risk")
        self.assertEqual(rows["VL5"]["value"], "high")
        self.assertEqual(self.answer(iid, card, {"US2": 4, "VL2": 2, "VL3": 1.5, "VL4": value})[0], 400)

    def test_roi_without_hourly_cost_skips_the_ceiling(self):
        iid, card = self._open("roi_calculator", ["VL2", "US2"])
        card = {**card, "hourly_cost": 0}
        ledger.append_turn(iid, "agent", "again", card=card)
        status, _ = self.answer(iid, card, {"US2": 3, "VL2": 1, "VL3": 0.5, "VL4": 25000})
        self.assertEqual(status, 200)
        self.assertEqual(ledger.get_ledger(iid)["VL4"]["value"], 25000)

    def test_confirm_card_coerces_edited_values(self):
        story = ledger_of(US1=make_row("US1", ["team"], "needs_confirmation"))
        iid, card = self._open("confirm", ["US1"], story)
        self.answer(iid, card, {"US1": "department"})
        row = ledger.get_ledger(iid)["US1"]
        self.assertEqual((row["value"], row["status"]), (["department"], "confirmed"))


# ── Profile and summary ──────────────────────────────────────────────────────────────────────
    def test_system_picker_defaults_never_downgrade_changes_things(self):
        # UI test V6: the sources card's "Only look" default overwrote an earlier "it also changes things".
        iid, card = self._open("system_picker", ["DS1"])
        ledger.upsert_rows(iid, [make_row("M5.1", "read_write")])
        self.answer(iid, card, {"DS1": ["sharepoint"], "DS1_access": {"sharepoint": "read"}})
        self.assertEqual(ledger.get_ledger(iid)["M5.1"]["value"], "read_write")

    def test_roi_without_a_chip_records_the_time_saved(self):
        # "How will you know it worked?" (VL1) on the ROI card with no chip ticked: the time saved answers it, so the
        # card does not come back (deep dive, 2026-11-26).
        iid, card = self._open("roi_calculator", ["VL1"])
        value = round(15 * 20 * 0.7 * card["working_weeks"] * card["hourly_cost"])
        status, body = self.answer(iid, card, {"US2": 15, "VL2": 20, "VL3": 0.7, "VL4": value, "VL1": ""})
        self.assertEqual(status, 200, body)
        hours = 15 * 20 * 0.7 * card["working_weeks"]
        self.assertEqual(ledger.get_ledger(iid)["VL1"]["value"], f"Time saved: about {hours:,.0f} hours a year")
        self.assertFalse(body["card"] and body["card"]["type"] == "roi_calculator" and "VL1" in body["card"]["question_ids"])


class OpenItemsTest(unittest.TestCase):
    def test_one_line_per_owner(self):
        k, pack = kn.load_knowledge(), kn.load_pack("default")
        led = dana_hr_benefits()
        led["CR1"] = make_row("CR1", None, "routed", routed_to="it")
        led["BP4"] = {**make_row("BP4", None, "routed", routed_to="champion"), "note": orchestrator.LEFTOVER_NOTE}
        result = tier.compute_tier(k, pack, led)
        items = orchestrator.open_items(k, result, led)
        self.assertEqual(items, [
            {"label": "How sensitive the information is", "owner": "the SharePoint site owner"},
            {"label": "Budget (+1 more)", "owner": "IT"},
            {"label": "1 more detail, covered in the review", "owner": "the AI champion"},
        ])
        # A leftover is never the worst case (CONTRACT 5.1): the BP4 leftover doesn't change the tier.
        self.assertEqual(tier.compute_tier(k, pack, {q: r for q, r in led.items() if q != "BP4"}).tier, result.tier)


class UnansweredBundleTest(unittest.TestCase):
    """Nov 2026: a combined ask with no answer found takes the message as its first free-text answer."""

    def setUp(self):
        kn.clear_cache()
        self.k = kn.load_knowledge()

    def test_bundle_without_hits_answers_the_first_free_text_question(self):
        rows = orchestrator.unanswered_rows(self.k, {}, ["M7.2", "M7.3"], [], "We'd fall back to the old report", 5, 0)
        self.assertEqual([(r["question_id"], r["value"], r["status"]) for r in rows],
                         [("M7.2", "We'd fall back to the old report", "confirmed")])

    def test_bundle_with_a_hit_leaves_the_rest_open(self):
        hit = [{"question_id": "M7.3", "value": "x"}]
        self.assertEqual(orchestrator.unanswered_rows(self.k, {}, ["M7.2", "M7.3"], hit, "msg", 5, 0), [])

    def test_title_falls_back_to_the_idea(self):
        self.assertEqual(orchestrator._title(ledger_of(BP1="Answer managers' sales questions from the Power BI dashboards")),
                         "Answer managers' sales questions from the…")
        self.assertEqual(orchestrator._title(ledger_of(ID1="Sales Q&A", BP1="anything")), "Sales Q&A")


class ProfileTest(unittest.TestCase):
    def setUp(self):
        kn.clear_cache()
        self.k = kn.load_knowledge()
        self.pack = kn.load_pack("default")

    def test_summary_sections(self):
        led = dana_hr_benefits()
        sections = profile.summary_sections(self.k, led)
        titles = [s["title"] for s in sections]
        self.assertEqual(titles[0], "About")
        self.assertTrue(set(titles) <= {"About", "Problem", "Users", "Data", "How it works", "Value", "Plan"})
        text = json.dumps(sections)
        self.assertNotIn("tier", text.lower())
        for s in sections:
            for item in s["items"]:
                self.assertIsNone(ID_LEAK.search(item["label"]), item)
                self.assertIsNone(ID_LEAK.search(item["value"]), item)
                self.assertLessEqual(len(item["label"]), profile.LABEL_MAX)
        users = next(s for s in sections if s["title"] == "Users")
        us1 = next(i for i in users["items"] if i["question_id"] == "US1")
        self.assertEqual(us1["label"], "Who will use it")
        data = next(s for s in sections if s["title"] == "Data")
        sn4 = next(i for i in data["items"] if i["question_id"] == "SN4")
        self.assertEqual((sn4["status"], sn4["value"]), ("routed", "Checking with the SharePoint site owner"))
        self.assertEqual(sn4["owner"], "the SharePoint site owner")   # CONTRACT 5.1
        us1 = next(i for i in users["items"] if i["question_id"] == "US1")
        self.assertNotIn("owner", us1)                                # only unsure / routed rows have one

    def test_summary_owner_for_unsure_without_route_owner(self):
        led = ledger_of(BP2=make_row("BP2", "unsure", "unsure"))
        [item] = profile.summary_sections(self.k, led)[0]["items"]
        self.assertEqual((item["value"], item["owner"]), ("Not sure yet", "the AI champion"))

    def test_build_profile(self):
        led = dana_hr_benefits()
        result = tier.compute_tier(self.k, self.pack, led)
        meta = {"initiative_id": "AIN-2026-AAAAAA", "company_id": "default", "status": "submitted"}
        prof = profile.build_profile(meta, led, result, self.pack, self.k, [{"id": "AIN-2026-BBBBBB", "title": "x"}])
        self.assertEqual(prof["identity"]["name"], "Benefits Q&A assistant")
        self.assertEqual(prof["users"]["audience"], ["all_employees"])
        self.assertFalse(prof["users"]["external"])
        self.assertFalse(prof["data"]["pii"]["present"])
        self.assertEqual(prof["assessment"]["tier"], 3)
        self.assertEqual(prof["assessment"]["route"], "coe")
        self.assertEqual({i["question"] for i in prof["assessment"]["open_items"]}, {"SN4", "CR4"})
        self.assertEqual(prof["assessment"]["similar_initiatives"], [{"id": "AIN-2026-BBBBBB", "title": "x"}])
        self.assertEqual(prof["evidence"]["US1"]["field"], "users.audience")
        self.assertEqual(prof["policy_pack"], f"default@{self.pack.version}")

    def test_extract_rows_thresholds(self):
        conf = self.pack.confidence
        rows = orchestrator.extract_rows(
            [_u("SN1", "no", 0.9), _u("SN2", "no", 0.6), _u("SN3", "no", 0.2), _u("SN5", llm.UNSURE, 0.9),
             _u("AU1", "inform", 0.6)],
            {}, ["AU1"], conf, 4, False)
        by = {r["question_id"]: r["status"] for r in rows}
        self.assertEqual(by, {"SN1": "inferred", "SN2": "needs_confirmation", "SN5": "unsure", "AU1": "confirmed"})

    def test_match_pattern_is_deterministic(self):
        led = ledger_of(BP1=STORY, ST1=["qa_docs"])
        self.assertEqual(orchestrator.match_pattern(self.k, led), orchestrator.match_pattern(self.k, led))
        self.assertIn(orchestrator.match_pattern(self.k, led), ("P1", "P19"))
        self.assertIsNone(orchestrator.match_pattern(self.k, ledger_of(ST1=["other"])))


class ClaimsTest(unittest.TestCase):
    def test_claims_rest_and_http_api(self):
        rest = {"requestContext": {"authorizer": {"claims": {"sub": "s", "email": "e", "cognito:username": "u"}}}}
        self.assertEqual(h._claims(rest), {"sub": "s", "email": "e", "name": "u", "username": "u", "department": None})
        http = {"requestContext": {"authorizer": {"jwt": {"claims": {"sub": "s2", "given_name": "Dana",
                                                                      "family_name": "Cohen"}}}}}
        self.assertEqual(h._claims(http)["name"], "Dana Cohen")
        self.assertIsNone(h._claims({})["sub"])


if __name__ == "__main__":
    unittest.main()
