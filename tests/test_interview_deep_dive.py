"""Deep-dive fixes from the order-intake UI test (owner decision 2026-11-26): no repeated questions, no Copilot
question for an idea built in code, the sharing question with its own options, a clear reason for custom code.

    python -m pytest tests/test_interview_deep_dive.py -q
"""
import unittest

from interview_fixtures import finance_powerbi, make_row, with_rows

from backend.interview import gating
from backend.interview import knowledge as kn
from backend.interview import orchestrator as orch
from backend.interview import planner as pl
from backend.interview.tier import compute_tier


class DeepDiveTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.k = kn.load_knowledge()
        cls.pack = kn.load_pack("default")

    def test_one_answer_fills_the_same_fact_elsewhere(self):
        # "Acts in systems" → it changes things in the systems (M5.1) and through the connections (M8.3); the AI tool
        # in mind (ST3) is the AI product (M4.1). All inferred, so the reviewer sees they were not asked.
        ledger = with_rows(finance_powerbi(), make_row("AU1", "act", source="card"),
                           make_row("ST3", "Azure OpenAI"), make_row("M5.1", None, "empty"),
                           make_row("M8.3", None, "empty"), make_row("M4.1", None, "empty"))
        rows = {r["question_id"]: r for r in orch.derived_rows(self.k, ledger, self.k.questions)}
        self.assertEqual(rows["M5.1"]["value"], "read_write")
        self.assertEqual(rows["M8.3"]["value"], "write")
        self.assertEqual(rows["M4.1"]["value"], "Azure OpenAI")
        self.assertTrue(all(r["status"] == gating.INFERRED and r["source"] == "derived" for r in rows.values()))

    def test_second_pass_carry_overs(self):
        # Run 3 of the UI test: the product answered first fills "AI tool in mind" and, when it says so plainly,
        # "where would it run"; the sharing answer fills the connections' sharing; "changes things" fills
        # "can it start anything through them".
        ledger = with_rows(finance_powerbi(), make_row("AU1", "act", source="card"),
                           make_row("M4.1", "Azure OpenAI, running in our own Azure subscription"),
                           make_row("ST6", "specific_people"),
                           *(make_row(q, None, "empty") for q in ("ST3", "M4.2", "M8.5", "M8.4", "M5.1")))
        rows = {r["question_id"]: r["value"] for r in orch.derived_rows(self.k, ledger, self.k.questions)}
        self.assertEqual(rows["ST3"], "Azure OpenAI, running in our own Azure subscription")
        self.assertEqual(rows["M4.2"], "our_cloud")
        self.assertEqual(rows["M8.5"], "named_people")
        self.assertTrue(rows["M8.4"].startswith("Yes"))
        self.assertIsNone(orch._where_it_runs("Azure OpenAI"))           # not said: still asked
        self.assertEqual(orch._where_it_runs("on-prem GPU servers"), "on_prem")
        # The same on AWS: the account and an AWS region code are read from the message.
        self.assertEqual(orch._where_it_runs("Amazon Bedrock in our own AWS account"), "our_cloud")
        self.assertEqual(orch._region("Bedrock, data stays in eu-west-1"), "eu-west-1")

    def test_their_access_or_yours_is_skipped_for_a_service_account(self):
        ledger = finance_powerbi()
        q = self.k.questions["M8.6"]
        ctx = gating.make_ctx(ledger, 3, self.pack)
        self.assertFalse(pl.skipped(q, ledger, ctx))
        self.assertTrue(pl.skipped(q, with_rows(ledger, make_row("M6.6", "service_account")), ctx))
        self.assertIsNone(self.k.questions["M8.5"].card)

    def test_access_sharing_and_connections_are_asked_once(self):
        # UI test V7/V8, 2026-11-29 (Copilot section): whose access it uses was asked three times (M6.6, M8.6, CP7),
        # who can use it twice (CP5, ST6) and what it connects to twice (CP6, M8.1).
        empty = [make_row(q, None, "empty") for q in ("M6.6", "M8.6", "CP7", "ST6", "M8.5", "M8.1")]
        ledger = with_rows(finance_powerbi(), *empty, make_row("M6.6", "user_account"),
                           make_row("CP5", "teams_channel"),
                           make_row("CP6", ["custom_connector", "agent_flow", "mcp_server"]))
        rows = {r["question_id"]: r["value"] for r in orch.derived_rows(self.k, ledger, self.k.questions)}
        self.assertEqual((rows["M8.6"], rows["CP7"]), ("user_signin", "user_signin"))
        self.assertEqual(rows["ST6"], "team_channel")
        self.assertEqual(rows["M8.5"], "teams_channel")                 # the chain goes on through ST6
        self.assertEqual(rows["M8.1"], ["custom_connector", "mcp_server"])
        # The other way round: the Copilot answer fills the general one; "my account" says nothing about M6.6.
        ledger = with_rows(finance_powerbi(), *empty, make_row("CP7", "builder_account"))
        rows = {r["question_id"]: r["value"] for r in orch.derived_rows(self.k, ledger, self.k.questions)}
        self.assertEqual(rows["M8.6"], "builder_account")
        self.assertNotIn("M6.6", rows)
        # No tools at all: the connections question is not asked.
        ctx = gating.make_ctx(ledger, 3, self.pack)
        m81 = self.k.questions["M8.1"]
        self.assertFalse(pl.skipped(m81, ledger, ctx))
        self.assertTrue(pl.skipped(m81, with_rows(ledger, make_row("CP6", ["none"])), ctx))

    def test_derived_never_overwrites_an_answer_or_guesses(self):
        ledger = with_rows(finance_powerbi(), make_row("AU1", "suggest"), make_row("M5.1", "read_only"),
                           make_row("M8.3", None, "empty"), make_row("M4.1", None, "empty"))
        rows = {r["question_id"]: r for r in orch.derived_rows(self.k, ledger, self.k.questions)}
        self.assertNotIn("M5.1", rows)                       # already answered
        self.assertEqual(rows["M8.3"]["value"], "read")       # from the answer that is there
        self.assertNotIn("M4.1", rows)                        # nothing to copy (no ST3)

    def test_the_double_check_is_not_asked_after_the_card(self):
        base = with_rows(finance_powerbi(), make_row("AU2", "no"))
        tier = compute_tier(self.k, self.pack, base).tier
        applicable = pl._applicable_ordered(self.k, base, self.pack, tier)
        picked = with_rows(base, make_row("AU1", "act", source="card"))
        typed = with_rows(base, make_row("AU1", "act", source="user_message"))
        self.assertIsNone(pl.consistency_check(self.k, self.pack, picked, tier, applicable))
        self.assertEqual(pl.consistency_check(self.k, self.pack, typed, tier, applicable)["id"], "acts_unchecked")

    def test_ai_tool_in_mind_is_skipped_when_the_platform_names_it(self):
        # UI test 2026-11-29, 5 of 5 runs: "Do you have an AI tool in mind?" after "Where are you building it?".
        ledger = {q: r for q, r in finance_powerbi().items() if q not in ("ST3", "ST5")}
        tier = compute_tier(self.k, self.pack, ledger).tier
        for platform, asked in (("power_automate", False), ("copilot_studio", False), ("code", True)):
            applicable = pl._applicable_ordered(self.k, with_rows(ledger, make_row("ST5", platform)), self.pack, tier)
            self.assertEqual("ST3" in applicable, asked, platform)

    def test_ai_tool_in_mind_is_never_tacked_onto_another_question(self):
        # Bundled with "anything it should never do?" it went unanswered and came back as a second ask.
        self.assertEqual(pl._bundle(self.k, "ST3", ["ST7", "ST4"]), ["ST3"])
        self.assertNotIn("ST3", pl._bundle(self.k, "ST7", ["ST3", "ST4"]))

    def test_leaves_the_company_and_regulated_uses_come_from_earlier_answers(self):
        ledger = with_rows(finance_powerbi(), make_row("SH3", "no", source="card"), make_row("US3", ["employees"]),
                           make_row("KO", ["none"], source="card"),
                           make_row("SH2", None, "empty"), make_row("RG1", None, "empty"))
        rows = {r["question_id"]: r for r in orch.derived_rows(self.k, ledger, self.k.questions)}
        self.assertEqual((rows["SH2"]["value"], rows["SH2"]["status"]), ("no", gating.INFERRED))
        self.assertEqual(rows["RG1"]["value"], ["none"])
        # Not when it reaches customers, the vendor keeps the data, or a restricted use was ticked.
        for extra in (make_row("US3", ["employees", "customers"]), make_row("M4.3", "yes"),
                      make_row("KO", ["legal_decisions"])):
            got = {r["question_id"] for r in orch.derived_rows(self.k, with_rows(ledger, extra), self.k.questions)}
            self.assertFalse({"SH2", "RG1"} <= got, extra["question_id"])

    def test_carry_overs_also_fill_leftovers_handed_on_at_submit(self):
        # Asked again in "Let's finish the open details" although earlier answers settle them.
        leftover = {"value": None, "status": gating.ROUTED, "note": orch.LEFTOVER_NOTE, "routed_to": "champion"}
        ledger = with_rows(finance_powerbi(), make_row("SH3", "no"), make_row("US3", ["employees"]),
                           {**leftover, "question_id": "SH2"})
        rows = {r["question_id"]: r for r in orch.derived_rows(self.k, ledger, self.k.questions)}
        self.assertEqual((rows["SH2"]["value"], rows["SH2"]["routed_to"]), ("no", None))

    def test_the_double_check_does_not_re_ask_what_was_just_answered(self):
        # "Acts in systems" only guessed, "a person checks it: no" answered by the employee: the check asks the
        # autonomy level again, without the oversight row the employee has just answered.
        ledger = with_rows(finance_powerbi(), make_row("AU1", "act", "inferred"), make_row("AU2", "no", source="card"))
        move = pl.next_move(self.k, self.pack, ledger, compute_tier(self.k, self.pack, ledger))
        self.assertEqual(move.check, "acts_unchecked")
        self.assertEqual(move.question_ids, ["AU1"])
        self.assertNotIn("oversight_question", move.card)

    def test_no_copilot_surface_question_for_an_idea_built_in_code(self):
        # No phase set: every phase's questions count (the deep dive).
        ledger = {q: row for q, row in finance_powerbi().items() if q not in ("ST2", "ST5")}
        tier = compute_tier(self.k, self.pack, ledger).tier
        self.assertIn("CP0", pl._applicable_ordered(self.k, ledger, self.pack, tier))
        for row in (make_row("ST5", "code"), make_row("ST2", "build")):
            built = with_rows(ledger, row)
            self.assertNotIn("CP0", pl._applicable_ordered(self.k, built, self.pack, tier), row["question_id"])

    def test_the_roi_card_starts_from_the_share_already_given(self):
        ledger = with_rows(finance_powerbi(), make_row("VL3", 0.7))
        card = pl.build_roi_calculator(self.k, self.pack, ["VL1"], ledger)
        self.assertEqual(card["defaults"]["share_saved"], 0.7)

    def test_sharing_is_asked_with_its_own_options(self):
        q = self.k.questions["ST6"]
        self.assertIsNone(q.card)
        self.assertIn("specific_people", q.option_values)

    def test_custom_code_reason(self):
        r = compute_tier(self.k, self.pack, with_rows(finance_powerbi(), ST5="code"))
        reasons = [c["reason"] for c in r.criteria if c["reason"]]
        self.assertIn("It is custom-built in code, so it needs a full review.", reasons)


if __name__ == "__main__":
    unittest.main()
