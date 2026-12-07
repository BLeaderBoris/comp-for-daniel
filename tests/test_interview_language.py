"""Session 13: the interview answers in the employee's language (Hebrew or English) everywhere.

    python -m pytest tests/test_interview_language.py -q
"""
import json
import unittest
from unittest import mock

from backend.interview import i18n, knowledge as kn, ledger, llm, planner, tier
from test_interview_api import DANA, DANA_CHAT, STORY, ApiTestCase, _u, answer_card

HE_STORY = "אני רוצה ליצור אפליקציה שטוענת קובץ אקסל ויוצרת דשבורד ולשלוח לחברי הצוות"
HE_CHAT = {
    "אקסל": [
        _u("BP1", HE_STORY, 0.95, "אני רוצה"), _u("ID1", "דשבורד מאקסל", 0.6, "דשבורד"),
        _u("ST1", ["analysis"], 0.6, "דשבורד"), _u("DS1", ["sharepoint"], 0.6, "קובץ אקסל"),
        _u("US1", ["team"], 0.6, "חברי הצוות"),
    ],
}
HEBREW = __import__("re").compile("[֐-׿]")


def he(key, **fmt):
    return i18n.t(key, "he", **fmt)


class LanguageApiTest(ApiTestCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(DANA_CHAT, HE_CHAT)
        patcher.start()
        self.addCleanup(patcher.stop)

    def turn(self, iid, message):
        status, body = self.post(DANA, action="interview_turn", initiative_id=iid, message=message)
        self.assertEqual(status, 200, body)
        return body

    def set_lang(self, iid, mode):
        status, body = self.post(DANA, action="interview_set_language", initiative_id=iid, language_mode=mode)
        self.assertEqual(status, 200, body)
        return body

    def hebrew_first(self):
        start = self.start()
        return start["initiative_id"], self.turn(start["initiative_id"], HE_STORY)

    # ── Hebrew first message ──────────────────────────────────────────────────────────────────
    def test_hebrew_first_message_renders_everything_in_hebrew(self):
        iid, body = self.hebrew_first()
        self.assertEqual(body["language"], "he")
        self.assertEqual(body["language_mode"], "auto")
        card = body["card"]
        self.assertEqual(card["type"], "confirm")
        self.assertEqual(card["title"], he("card.confirm"))
        for item in card["items"]:
            self.assertEqual(item["label"], he(f"label.{item['question_id']}"))
            self.assertRegex(item["value"], HEBREW, item)
            bank = {o["value"]: o.get("label_he") for o in self.k.questions[item["question_id"]].options}
            for option in item.get("options") or []:   # product names (CRM, Teams) may stay English
                expected = bank.get(option["value"]) or he(f"value.{option['value']}")
                self.assertEqual(option["label"], expected, option)
        self.assertRegex(body["progress"]["label"], HEBREW)
        titles = {s["title"] for s in body["summary"]}
        self.assertTrue(titles <= {he(f"section.{k}") for k in
                                   ("about", "problem", "users", "data", "how_it_works", "value", "plan")}, titles)
        self.assertRegex(body["reply"], HEBREW)
        self.assertEqual(ledger.get_meta(iid)["language"], "he")

    def test_card_answer_keeps_hebrew(self):
        iid, body = self.hebrew_first()
        status, body = self.post(DANA, action="interview_card_answer", initiative_id=iid,
                                 card_id=body["card"]["card_id"], answers=answer_card(self.k, body["card"]))
        self.assertEqual(status, 200, body)
        self.assertEqual(body["language"], "he")
        if body["card"]:
            self.assertRegex(body["card"]["title"], HEBREW)
        card_turn = [t for t in ledger.get_turns(iid, 20) if t["role"] == "card"][-1]
        self.assertRegex(card_turn["text"], HEBREW)

    def test_english_message_stays_english(self):
        start = self.start()
        body = self.turn(start["initiative_id"], STORY)
        self.assertEqual(body["language"], "en")
        self.assertIsNone(HEBREW.search(json.dumps(body, ensure_ascii=False)))

    def test_excel_alone_does_not_flip_hebrew(self):
        iid, _ = self.hebrew_first()
        body = self.turn(iid, "Excel")
        self.assertEqual(body["language"], "he")
        body = self.turn(iid, "Power BI")
        self.assertEqual(body["language"], "he")

    def test_english_reply_switches_in_auto(self):
        iid, _ = self.hebrew_first()
        body = self.turn(iid, "We use it every single week")
        self.assertEqual(body["language"], "en")
        self.assertIsNone(HEBREW.search(body["progress"]["label"]))

    # ── Choosing the language in the UI ───────────────────────────────────────────────────────
    def test_start_with_pinned_or_hinted_language(self):
        status, body = self.post(DANA, action="interview_start", language_mode="he")
        self.assertEqual(status, 200, body)
        self.assertEqual((body["language"], body["language_mode"]), ("he", "he"))
        self.assertTrue(body["reply"].startswith(he("greeting.named", name="Dana")), body["reply"])
        self.assertIn(he("greeting.open"), body["reply"])
        self.assertIsNone(body["card"])                       # free text first
        self.assertEqual(body["examples"][0], he("examples.1"))
        status, body = self.post(DANA, action="interview_start", language="he")   # auto + browser hint
        self.assertEqual((body["language"], body["language_mode"]), ("he", "auto"))

    def test_switching_mid_interview_rerenders_the_open_card(self):
        iid, body = self.hebrew_first()
        card_id = body["card"]["card_id"]
        body = self.set_lang(iid, "en")
        self.assertEqual((body["language"], body["language_mode"]), ("en", "en"))
        self.assertEqual(body["card"]["card_id"], card_id)
        self.assertEqual(body["card"]["title"], i18n.t("card.confirm", "en"))
        for section in body["summary"]:   # values may be the employee's own Hebrew words; the labels are English
            self.assertIsNone(HEBREW.search(section["title"]), section)
            for item in section["items"]:
                self.assertIsNone(HEBREW.search(item["label"]), item)
        self.assertEqual(body["reply"], i18n.t("language.switched", "en"))
        # The re-rendered card can still be answered.
        status, after = self.post(DANA, action="interview_card_answer", initiative_id=iid, card_id=card_id,
                                  answers=answer_card(self.k, body["card"]))
        self.assertEqual(status, 200, after)
        self.assertEqual(after["language"], "en")

    def test_pinned_language_ignores_what_is_typed(self):
        iid, _ = self.hebrew_first()
        self.set_lang(iid, "en")
        calls = len(self.llm.reply_calls)
        body = self.turn(iid, "מה זה אומר בעצם?")
        self.assertEqual(body["language"], "en")
        self.assertGreater(len(self.llm.reply_calls), calls)
        self.assertIsNone(HEBREW.search(body["reply"]), body["reply"])
        # Back to auto: the next free-text message decides again.
        body = self.set_lang(iid, "auto")
        self.assertEqual((body["language"], body["language_mode"]), ("en", "auto"))
        body = self.turn(iid, "כן, זה נכון")
        self.assertEqual(body["language"], "he")

    def test_same_language_switch_adds_no_turn(self):
        iid, _ = self.hebrew_first()
        before = len(ledger.get_turns(iid, 100))
        body = self.set_lang(iid, "he")
        self.assertEqual(body["language_mode"], "he")
        self.assertEqual(len(ledger.get_turns(iid, 100)), before)

    def test_bad_mode_is_400(self):
        iid, _ = self.hebrew_first()
        status, _ = self.post(DANA, action="interview_set_language", initiative_id=iid, language_mode="fr")
        self.assertEqual(status, 400)

    # ── The result ────────────────────────────────────────────────────────────────────────────
    def test_finished_interview_result_in_hebrew(self):
        iid, responses = self.run_dana()
        self.assertTrue(responses[-1]["done"])
        self.assertTrue(responses[-1]["result"]["explanation"][0].startswith("Tier 3 for now"))
        body = self.set_lang(iid, "he")
        result = body["result"]
        self.assertEqual(body["language"], "he")
        self.assertTrue(result["explanation"][0].startswith("רמה 3 בינתיים"), result["explanation"])
        self.assertEqual(result["decider"], self.pack.routes[3]["decider_he"])
        self.assertEqual(result["can_start_now"], self.pack.lanes["explore"]["text_he"])
        owners_he = {v for key, v in i18n.strings("he").items() if key.startswith("owner.")}
        for item in result["open_items"]:
            self.assertIn(item["owner"], owners_he, item)
            self.assertRegex(item["label"], HEBREW, item)
        # The stored result stays English for the reviewer.
        meta = ledger.get_meta(iid)
        self.assertTrue(meta["result"]["explanation"][0].startswith("Tier 3 for now"))
        status, mine = self.get(DANA, interviews="mine", lang="he")
        self.assertEqual(status, 200)
        self.assertEqual(mine["items"][0]["holder"], self.pack.routes[3]["decider_he"])


class LanguageUnitTest(unittest.TestCase):
    def setUp(self):
        kn.clear_cache()
        self.k = kn.load_knowledge()

    def test_resolve_language(self):
        r = i18n.resolve_language
        self.assertEqual(r("אני רוצה דוח ב-Excel וב-SharePoint", "en"), "he")   # English names in Hebrew
        self.assertEqual(r("Excel", "he"), "he")
        self.assertEqual(r("Power BI", "he"), "he")
        self.assertEqual(r("12", "he"), "he")
        self.assertEqual(r("we use it daily", "he"), "en")
        self.assertEqual(r("כן", "en"), "he")
        self.assertEqual(r("we use it daily", "he", "he"), "he")   # pinned
        self.assertEqual(r("כן בטח", "en", "en"), "en")

    def test_fallback_reply_uses_plain_he(self):
        move = planner.Move("ask", ["BP2"])
        reply = llm.fallback_reply(self.k, move, "he")
        self.assertIn(self.k.questions["BP2"].plain_he, reply)
        self.assertNotIn(self.k.questions["BP2"].plain, reply)

    def test_explain_in_hebrew(self):
        from interview_fixtures import hr_cv_screener
        pack = kn.load_pack("default")
        result = tier.compute_tier(self.k, pack, hr_cv_screener())
        en, he_lines = tier.explain(result), tier.explain(result, "he")
        self.assertEqual(len(en), len(he_lines))
        for line in he_lines:
            self.assertRegex(line, HEBREW)
            self.assertTrue(line.startswith(f"רמה {result.tier}"), line)

    def test_progress_labels(self):
        for n in range(0, 8):
            self.assertRegex(planner.progress_label(n, "he"), HEBREW)
        self.assertEqual(planner.progress_label(2), "Two quick questions left")

    def test_missing_hebrew_falls_back_to_english(self):
        q = self.k.questions["BP2"]
        import dataclasses
        bare = dataclasses.replace(q, plain_he=None)
        with self.assertLogs("backend.interview.i18n", "WARNING"):
            self.assertEqual(i18n.q_text(bare, "he"), q.plain)
        self.assertEqual(i18n.t("no.such.key", "he"), "no.such.key")


if __name__ == "__main__":
    unittest.main()
