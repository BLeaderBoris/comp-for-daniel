"""Tests for the next-move planner (backend/interview/planner.py). Pure logic: no AWS, no LLM.

    python -m pytest tests/test_interview_planner.py -q
"""
import copy
import os
import re
import unittest

from backend.interview import gating, knowledge as kn, planner as pl
from backend.interview.planner import next_move, progress, progress_label, remaining_required, state_summary
from backend.interview.tier import compute_tier
from tests.interview_fixtures import (UNSURE, dana_hr_benefits, finance_powerbi, hr_copilot_agent, hr_cv_screener,
                                      ledger_of, make_row, routed_row, sales_email_drafter, with_rows)

CARD_BASE = {"card_id", "type", "title", "why", "question_ids", "allow_unsure", "allow_skip"}
CARD_FIELDS = {
    "choice": {"options", "multi"},
    "pattern_picker": {"patterns"},
    "roi_calculator": {"defaults", "hourly_cost", "working_weeks", "value_chips"},
    "data_checker": {"items"},
    "system_picker": {"systems"},
    "audience_scale": {"steps"},
    "autonomy_picker": {"levels"},
    "confirm": {"items"},
}


def setUpModule():
    os.environ.pop(kn.ENV_DIR, None)
    kn.clear_cache()


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.k = kn.load_knowledge()
        cls.pack = kn.load_pack("default")

    def move(self, ledger, **kwargs):
        return next_move(self.k, self.pack, ledger, compute_tier(self.k, self.pack, ledger), **kwargs)

    def answer(self, qid):
        """A plain, non-escalating answer for the simulation."""
        q = self.k.questions[qid]
        if q.answer_type == "yn_unsure":
            return "no"
        if q.answer_type in ("one", "many") and q.options:
            first = q.options[0]["value"]
            return [first] if q.answer_type == "many" else first
        if q.answer_type == "num":
            return 1
        return "something"

    def run_interview(self, ledger, budget=pl.QUESTION_BUDGET, limit=80):
        """Answer every move like the orchestrator would, until `finish`. Returns (moves, final ledger)."""
        ledger = dict(ledger)
        moves, checked = [], []
        for _ in range(limit):
            move = self.move(ledger, budget=budget, checked=checked)
            moves.append(move)
            if move.check:            # a consistency check re-asks an answered question, once; the employee keeps it
                self.assertNotIn(move.check, checked)
                checked.append(move.check)
                continue
            for qid in move.question_ids:
                self.assertNotEqual(gating.row_status(ledger.get(qid)), "confirmed", f"{move.kind} {qid}")
            if move.kind == "finish":
                return moves, ledger
            if move.kind == "route":
                for r in move.routes:
                    ledger[r["question_id"]] = routed_row(r["question_id"], r["owner"])
            elif move.kind == "confirm":
                for qid in move.question_ids:
                    ledger[qid] = {**ledger[qid], "status": "confirmed", "confidence": 1.0, "source": "card"}
            else:
                card_id = (move.card or {}).get("card_id", move.question_ids[0])
                for qid in move.question_ids:
                    source = "card" if move.card else "user_message"
                    ledger[qid] = make_row(qid, self.answer(qid), source=source,
                                           evidence={"card_id": card_id, "asked": True})
        self.fail("the interview never finished")


# ── remaining_required ───────────────────────────────────────────────────────────────────────
class RemainingTests(Base):
    def test_settled_statuses_are_not_remaining(self):
        ledger = ledger_of(US1=["me"])
        ledger["SN1"] = make_row("SN1", "no", "inferred")
        ledger["DS1"] = routed_row("DS1", "it")
        ledger["ID1"] = make_row("ID1", "x", "not_applicable")
        remaining = remaining_required(self.k, self.pack, ledger, 1)
        for qid in ("US1", "SN1", "DS1", "ID1"):
            self.assertNotIn(qid, remaining)
        self.assertIn("AU1", remaining)  # empty
        ledger["AU1"] = make_row("AU1", "inform", "needs_confirmation")
        self.assertIn("AU1", remaining_required(self.k, self.pack, ledger, 1))

    def test_unsure_is_remaining_only_without_route_owner(self):
        ledger = ledger_of(SN1=UNSURE, SN4=UNSURE)  # SN1 has no owner; SN4 → site owner
        remaining = remaining_required(self.k, self.pack, ledger, 3)
        self.assertIn("SN1", remaining)
        self.assertNotIn("SN4", remaining)

    def test_only_the_current_tier_is_required(self):
        self.assertNotIn("SN2", remaining_required(self.k, self.pack, {}, 1))     # required for tier 3 only
        self.assertIn("SN2", remaining_required(self.k, self.pack, {}, 3))
        self.assertNotIn("M1.1", remaining_required(self.k, self.pack, {}, 3))   # module closed
        self.assertEqual(remaining_required(self.k, self.pack, {}, None), [])    # out of scope


# ── next_move ────────────────────────────────────────────────────────────────────────────────
class NextMoveTests(Base):
    def test_never_asks_a_confirmed_question_and_finishes(self):
        for build in (lambda: {}, sales_email_drafter, finance_powerbi, hr_cv_screener, dana_hr_benefits,
                      lambda: hr_copilot_agent("private")):
            moves, ledger = self.run_interview(build(), budget=1000)
            final = moves[-1]
            self.assertEqual(final.kind, "finish")
            tier = compute_tier(self.k, self.pack, ledger).tier
            self.assertEqual(final.routes, [{"question_id": q, "owner": "champion"}
                                            for q in remaining_required(self.k, self.pack, ledger, tier)])

    def test_finish_when_nothing_remains(self):
        _, ledger = self.run_interview({}, budget=1000)
        tier = compute_tier(self.k, self.pack, ledger).tier
        self.assertEqual(remaining_required(self.k, self.pack, ledger, tier), [])
        move = self.move(ledger, budget=1000)
        self.assertEqual((move.kind, move.question_ids, move.card), ("finish", [], None))

    def test_question_budget(self):
        moves, _ = self.run_interview({})
        asks = [m for m in moves if m.kind == "ask"]
        self.assertLessEqual(len(asks), pl.QUESTION_BUDGET)
        final = moves[-1]
        self.assertEqual(final.kind, "finish")
        self.assertIn("budget", final.reason)
        self.assertTrue(final.routes)
        self.assertTrue(all(r["owner"] == "champion" for r in final.routes))

    def test_budget_by_tier(self):
        self.assertEqual([pl.budget_for(self.pack, t) for t in (1, 2, 3)], [8, 8, 15])
        self.assertEqual(pl.budget_for(self.pack, None), pl.QUESTION_BUDGET)
        moves, _ = self.run_interview(ledger_of(SN1="yes"), budget=None)   # personal data: tier 3, up to 15 asks
        asks = [m for m in moves if m.kind == "ask"]
        self.assertGreater(len(asks), pl.QUESTION_BUDGET)
        self.assertLessEqual(len(asks), 15)

    def test_bundle_combines_free_answers_of_one_module(self):
        ranked = ["M7.1", "AU3", "M7.2", "M7.3", "M7.4", "SG4"]
        self.assertEqual(pl._bundle(self.k, "M7.1", ranked), ["M7.1", "M7.2", "M7.3"])     # at most 3, same module
        self.assertEqual(pl._bundle(self.k, "SG4", ["SG4", "SG1", "SG3", "M7.2"]), ["SG4", "SG3"])  # core: same domain
        self.assertEqual(pl._bundle(self.k, "SG1", ["SG1", "SG3", "SG4"]), ["SG1"])           # a choice stays alone

    def test_bundled_ask_counts_once(self):
        ledger = {q: make_row(q, "x", evidence={"turn": 4, "asked": True}) for q in ("M7.1", "M7.2", "M7.3")}
        self.assertEqual(pl.questions_asked(ledger), 1)

    def test_asked_count(self):
        ledger = ledger_of(SN1="no")  # volunteered in the story: not asked
        ledger["US1"] = make_row("US1", ["me"], source="card", evidence={"card_id": "audience_scale:US1+US3"})
        ledger["US3"] = make_row("US3", ["employees"], source="card", evidence={"card_id": "audience_scale:US1+US3"})
        ledger["AU1"] = make_row("AU1", "inform", evidence={"asked": True})
        self.assertEqual(pl.questions_asked(ledger), 2)
        self.assertEqual(self.move(ledger, asked=10).kind, "finish")

    def test_prefers_tier_changing_question(self):
        tier = 1
        # SN2 (could raise the tier to 3, not required at tier 1) beats ID1 (required, cannot change the tier)
        self.assertGreater(pl.score(self.k, self.pack, {}, "SN2", tier), pl.score(self.k, self.pack, {}, "ID1", tier))
        self.assertTrue(pl.could_change_tier(self.k, self.pack, "SN1", 1))
        self.assertFalse(pl.could_change_tier(self.k, self.pack, "ID1", 1))
        self.assertFalse(pl.could_change_tier(self.k, self.pack, "SN4", 3))   # nothing above tier 3
        self.assertTrue(pl.could_change_tier(self.k, self.pack, "US3", 3))    # ...except the scope gate
        # Only a non-tier question (ID1) and a tier question (ST5) are open: the planner asks the tier question.
        ledger = {qid: row for qid, row in sales_email_drafter().items() if qid != "ID1"}
        move = self.move(ledger)
        self.assertEqual(move.kind, "ask")
        self.assertTrue(self.k.questions[move.question_ids[0]].affects_tier)

    def test_first_move_on_empty_ledger_is_a_tier_question(self):
        move = self.move({})
        self.assertEqual(move.kind, "ask")
        self.assertTrue(self.k.questions[move.question_ids[0]].affects_tier)
        self.assertIsNotNone(move.card)

    def test_confirm_card_for_three_needs_confirmation(self):
        ledger = ledger_of(US1=["me"])
        for qid, value in (("SN1", "no"), ("DS1", ["sharepoint"]), ("AU1", "inform"), ("ST2", "existing_copilot"),
                           ("SG1", "idea"), ("VL2", 4), ("ID1", "Benefits bot")):
            ledger[qid] = make_row(qid, value, "needs_confirmation")
        move = self.move(ledger)
        self.assertEqual(move.kind, "confirm")
        self.assertEqual(len(move.question_ids), pl.CONFIRM_MAX_ITEMS)
        self.assertEqual(move.card["type"], "confirm")
        two = {qid: row for qid, row in ledger.items() if qid in ("US1", "SN1", "DS1")}
        self.assertNotEqual(self.move(two).kind, "confirm")

    def test_confirm_card_after_pattern_prefill(self):
        ledger = ledger_of(US1=["me"])
        ledger["ST1"] = make_row("ST1", ["qa_docs"], "inferred", source="pattern")
        ledger["DS1"] = make_row("DS1", ["sharepoint"], "inferred", source="pattern")
        move = self.move(ledger, pattern_applied=True)
        self.assertEqual((move.kind, move.question_ids), ("confirm", ["ST1", "DS1"]))
        self.assertNotEqual(self.move(ledger).kind, "confirm")

    def test_route_unsure_rows_with_owner(self):
        ledger = with_rows(sales_email_drafter(), SN4=UNSURE)
        move = self.move(ledger)
        self.assertEqual(move.kind, "route")
        self.assertEqual(move.routes, [{"question_id": "SN4", "owner": "site_owner"}])
        # Without an owner, "not sure" is not routed and not asked again; it is handed over at finish.
        ledger = with_rows(sales_email_drafter(), SN1=UNSURE)
        move = self.move(ledger)
        self.assertNotEqual(move.kind, "route")
        self.assertNotIn("SN1", move.question_ids)

    def test_out_of_scope_finishes(self):
        move = self.move(with_rows(sales_email_drafter(), US3=["customers"]))
        self.assertEqual(move.kind, "finish")

    def test_card_folds_the_questions_it_covers(self):
        applicable = pl._applicable_ordered(self.k, {}, self.pack, 3)
        move = pl._ask(self.k, self.pack, {}, "VL2", applicable, "")
        self.assertEqual(move.card["type"], "roi_calculator")
        self.assertEqual(set(move.question_ids), {"US2", "VL1", "VL2", "VL3", "VL4", "VL5"})
        self.assertEqual(move.question_ids[0], "VL2")
        # an answered question is not folded in again
        move = pl._ask(self.k, self.pack, ledger_of(US2=12), "VL2", applicable, "")
        self.assertNotIn("US2", move.question_ids)

    def test_plain_and_choice_questions(self):
        applicable = pl._applicable_ordered(self.k, {}, self.pack, 3)
        self.assertIsNone(pl._ask(self.k, self.pack, {}, "ID1", applicable, "").card)       # text
        choice = pl._ask(self.k, self.pack, {}, "SN2", applicable, "").card
        self.assertEqual(choice["type"], "data_checker")
        yn = pl._ask(self.k, self.pack, {}, "AU4", applicable, "").card
        self.assertEqual((yn["type"], yn["multi"]), ("choice", False))
        self.assertEqual([o["value"] for o in yn["options"]], ["yes", "no", "other"])   # every choice: "Something else"
        many = pl._ask(self.k, self.pack, {}, "RG1", applicable, "").card
        self.assertTrue(many["multi"])

    def test_next_move_is_pure(self):
        for build in (sales_email_drafter, dana_hr_benefits, lambda: {}):
            ledger = build()
            before = copy.deepcopy(ledger)
            self.assertEqual(self.move(ledger).to_dict(), self.move(ledger).to_dict())
            self.assertEqual(ledger, before)


# ── The deep dive: at most 10 asks, the most important first (owner decision 2026-11-30) ──────────
class DeepDiveBudgetTests(Base):
    def setUp(self):
        pl.use_phase(2)
        self.addCleanup(pl.use_phase, None)

    def deep_dive(self, ledger, limit=80):
        """Run a deep dive like the orchestrator: every ask, confirm card and double-check is answered on a card (so
        it counts as asked). Returns (employee-facing moves, final move)."""
        ledger = dict(ledger)
        budget = pl.questions_asked(ledger) + 10
        shown, checked = [], []
        for n in range(limit):
            move = self.move(ledger, budget=budget, checked=checked)
            if move.kind == "finish":
                return shown, move
            if move.kind == "route":
                for r in move.routes:
                    ledger[r["question_id"]] = routed_row(r["question_id"], r["owner"])
                continue
            shown.append(move)
            if move.check:
                checked.append(move.check)
            for qid in move.question_ids:
                ledger[qid] = make_row(qid, self.answer(qid), source="card", evidence={"card_id": f"c{n}"})
        self.fail("the deep dive never finished")

    def test_never_more_than_ten_asks(self):
        for name, fixture in (("cv screener", hr_cv_screener), ("email drafter", sales_email_drafter),
                              ("finance BI", finance_powerbi), ("copilot agent", lambda: hr_copilot_agent("custom_connector")),
                              ("benefits", dana_hr_benefits)):
            with self.subTest(name):
                shown, final = self.deep_dive(fixture())
                self.assertLessEqual(len(shown), 10)
                if len(shown) == 10:
                    self.assertIn("budget", final.reason)
                    self.assertTrue(all(r["owner"] == "champion" for r in final.routes))

    def test_pack_budget_is_ten_at_most(self):
        self.assertLessEqual(max(int(v) for v in self.pack.raw["deep_dive_budget"].values()), 10)

    def test_no_confirm_card_or_double_check_past_the_budget(self):
        ledger = with_rows(hr_cv_screener(), *(make_row(q, self.answer(q), "needs_confirmation", confidence=0.6)
                                               for q in ("SH1", "VL1", "CR1")))
        self.assertEqual(self.move(ledger, asked=3, budget=10).kind, "confirm")
        self.assertEqual(self.move(ledger, asked=10, budget=10).kind, "finish")
        pl.use_phase(None)   # outside the deep dive nothing changed: the confirm card still comes first
        self.assertEqual(self.move(ledger, asked=10, budget=10).kind, "confirm")

    def test_ties_go_to_the_most_important(self):
        order = self.pack.raw["deep_dive_priority"]
        self.assertLess(order.index("M6.1"), order.index("M7.1"))
        ledger = hr_cv_screener()
        tier = compute_tier(self.k, self.pack, ledger).tier
        applicable = pl._applicable_ordered(self.k, ledger, self.pack, tier)
        rank = {q: i for i, q in enumerate(applicable)}
        cands = [q for q in pl._candidates(self.k, self.pack, ledger, tier, applicable)]
        self.assertTrue(cands)
        best = max(cands, key=lambda q: pl._priority(self.k, self.pack, ledger, q, tier, rank))
        top = max(pl.score(self.k, self.pack, ledger, q, tier) for q in cands)
        tied = [q for q in cands if pl.score(self.k, self.pack, ledger, q, tier) == top]
        listed = [q for q in order if q in tied]
        if listed:   # the best of the tied questions is the one the pack lists first
            self.assertEqual(best, listed[0])


# ── Card builders ────────────────────────────────────────────────────────────────────────────
    def test_a_guessed_customer_audience_is_confirmed_first(self):
        # Only a guess: the interview asks it back instead of ending as out of scope.
        move = self.move(with_rows(sales_email_drafter(), make_row("US3", ["customers"], "inferred")))
        self.assertEqual((move.kind, move.question_ids), ("confirm", ["US3"]))
        self.assertEqual(move.card["type"], "confirm")


class CardBuilderTests(Base):
    QIDS = {
        "choice": ["AU4"], "pattern_picker": ["ST1"], "roi_calculator": ["VL2", "US2"],
        "data_checker": ["SN1", "SN2", "SN3", "SN4", "SN5"], "system_picker": ["DS1"],
        "audience_scale": ["US1", "US3", "ST6"], "autonomy_picker": ["AU1", "AU2"], "confirm": ["DS1"],
    }

    def test_every_card_matches_contract_5(self):
        ledger = ledger_of(DS1=["sharepoint", "email"])
        for card_type, fields in CARD_FIELDS.items():
            card = pl.build_card(card_type, self.k, self.pack, self.QIDS[card_type], ledger)
            self.assertEqual(card["type"], card_type)
            self.assertTrue(CARD_BASE | fields <= set(card), f"{card_type}: {set(card)}")
            self.assertEqual(card["question_ids"], self.QIDS[card_type])
            self.assertTrue(card["allow_unsure"] and card["allow_skip"])
            self.assertTrue(card["title"])
            self.assertFalse(re.search(r"\b(SN|DS|US|AU|VL|ST)\d\b", card["title"]), card["title"])

    def test_pattern_picker_has_top_8(self):
        card = pl.build_card("pattern_picker", self.k, self.pack, ["ST1"], {})
        self.assertEqual([p["id"] for p in card["patterns"]], list(self.k.patterns)[:8])
        self.assertTrue(card["allow_other"])

    def test_roi_uses_pack_values(self):
        card = pl.build_card("roi_calculator", self.k, self.pack, ["VL2"], ledger_of(US2=30, VL2=5))
        self.assertEqual((card["hourly_cost"], card["working_weeks"]), (60, 46))
        self.assertEqual(card["defaults"]["people"], 30)
        self.assertEqual(card["defaults"]["hours_per_week"], 5)
        hr = pl.build_card("roi_calculator", self.k, self.pack, ["VL2"], ledger_of(ID3="HR"))
        self.assertEqual(hr["hourly_cost"], 50)

    def test_system_picker_uses_integration_categories(self):
        card = pl.build_card("system_picker", self.k, self.pack, ["DS1"], {})
        by_value = {s["value"]: s["category"] for s in card["systems"]}
        self.assertEqual(set(by_value), set(self.k.questions["DS1"].option_values))
        self.assertEqual(by_value["sharepoint"], "documents")
        self.assertEqual(by_value["email"], by_value["chat"])

    def test_data_checker_items(self):
        card = pl.build_card("data_checker", self.k, self.pack, ["SN1", "SN4"], {})
        self.assertEqual({i["question_id"] for i in card["items"]}, {"SN1", None})
        self.assertEqual(card["items"][-1]["value"], "none")
        self.assertEqual([c["value"] for c in card["classification"]], ["public", "internal", "confidential", "restricted"])

    def test_confirm_items_show_labels(self):
        ledger = {"DS1": make_row("DS1", ["sharepoint"], "needs_confirmation")}
        item = pl.build_card("confirm", self.k, self.pack, ["DS1"], ledger)["items"][0]
        self.assertEqual(item["question_id"], "DS1")
        self.assertEqual(item["label"], "Where the information lives")  # the short label, not the full question
        self.assertEqual(item["raw"], ["sharepoint"])
        self.assertNotIn("sharepoint", item["value"])  # the label, not the code
        self.assertTrue(item["options"])


# ── Card folding by answer shape (session 11, CONTRACT 5.1) ─────────────────────────────────
class FoldingTests(Base):
    def ask(self, qid, ledger=None, tier=2):
        ledger = ledger or {}
        return pl._ask(self.k, self.pack, ledger, qid, pl._applicable_ordered(self.k, ledger, self.pack, tier), "")

    def test_system_picker_carries_only_a_list_of_systems(self):
        ledger = ledger_of(ST1=["actions"])  # M5 open: M5.1 is askable too
        move = self.ask("DS1", ledger)
        self.assertEqual((move.card["type"], move.question_ids), ("system_picker", ["DS1"]))
        self.assertIsNone(self.k.questions["DS2"].card)                 # a person: its own question
        m51 = self.ask("M5.1", ledger)
        self.assertEqual((m51.card["type"], m51.question_ids), ("choice", ["M5.1"]))

    def test_system_picker_for_copilot_sources(self):
        ledger = ledger_of(ST5="copilot_agent_builder")  # M9 open
        move = self.ask("CP3", ledger)
        self.assertEqual((move.card["type"], move.question_ids), ("system_picker", ["CP3"]))
        self.assertEqual({s["value"] for s in move.card["systems"]}, set(self.k.questions["CP3"].option_values))

    def test_data_checker_folds_its_questions_and_sn4(self):
        move = self.ask("SN1")
        self.assertEqual(move.card["type"], "data_checker")
        self.assertEqual(move.question_ids, ["SN1", "SN2", "SN3", "SN5", "SN4"])
        self.assertIn("classification", move.card)
        self.assertNotIn("M1.1", move.question_ids)
        no_sn4 = self.ask("SN1", ledger_of(SN4="internal"))
        self.assertNotIn("SN4", no_sn4.question_ids)
        self.assertNotIn("classification", no_sn4.card)

    def test_data_checker_module_questions(self):
        ledger = ledger_of(SN1="yes", SN2="no", SN3="no", SN4="internal", SN5="no")  # M1 open
        move = self.ask("M1.2", ledger)
        self.assertEqual((move.card["type"], move.question_ids), ("data_checker", ["M1.2", "M1.3"]))
        m11 = self.ask("M1.1", ledger)
        self.assertEqual((m11.card["type"], m11.card["multi"]), ("choice", True))

    def test_sn4_alone_is_a_choice(self):
        ledger = ledger_of(SN1="no", SN2="no", SN3="no", SN5="no")
        move = self.ask("SN4", ledger)
        self.assertEqual((move.card["type"], move.question_ids), ("choice", ["SN4"]))

    def test_autonomy_picker_with_oversight_row(self):
        move = self.ask("AU1")
        self.assertEqual(move.question_ids, ["AU1", "AU2"])
        self.assertEqual(move.card["oversight_question"], "AU2")
        self.assertEqual(move.card["labels"]["inform"], "Shows information")
        alone = self.ask("AU1", ledger_of(AU2="yes"))
        self.assertEqual(alone.question_ids, ["AU1"])
        self.assertNotIn("oversight_question", alone.card)
        au2 = self.ask("AU2", ledger_of(AU1="inform"))
        self.assertEqual((au2.card["type"], au2.question_ids), ("choice", ["AU2"]))

    def test_no_card_repeats_after_it_is_answered(self):
        # The old folding put DS2 / M5.1 on the system picker; answering it left them open and the card came back.
        ledger = with_rows(finance_powerbi(), **{"DS1": ["sharepoint"]})
        moves, _ = self.run_interview(ledger, budget=50)
        seen = [m.card["card_id"] for m in moves if m.card]
        self.assertEqual(len(seen), len(set(seen)), seen)

    def test_finish_routes_carry_for_review(self):
        move = self.move(finance_powerbi(), budget=0)
        self.assertEqual(move.kind, "finish")
        self.assertTrue(move.routes)
        self.assertTrue(all(r["note"] == gating.FOR_REVIEW for r in move.routes))


# ── Summary and progress ─────────────────────────────────────────────────────────────────────
class SummaryTests(Base):
    def test_state_summary_shape(self):
        ledger = with_rows(dana_hr_benefits(), make_row("DS2", "Site owner", "needs_confirmation", confidence=0.7))
        result = compute_tier(self.k, self.pack, ledger)
        lines = state_summary(self.k, self.pack, ledger, result).splitlines()
        prefixes = ["Provisional tier: 3 (", "Filled: ", "Needs confirmation: ", "Required, still empty: ",
                    "Routed, pending: ", "Not applicable: "]
        self.assertEqual(len(lines), len(prefixes))
        for line, prefix in zip(lines, prefixes):
            self.assertTrue(line.startswith(prefix), line)
        self.assertIn("scope and users", lines[0])
        self.assertRegex(lines[1], r"^Filled: \d+ of \d+ applicable  \|  confirmed \d+ · inferred \d+ · routed 2$")
        self.assertIn("DS2 (Site owner, 0.7)", lines[2])
        self.assertIn("SN4 → site owner", lines[4])
        self.assertIn("CR4 → IT", lines[4])
        self.assertRegex(lines[5], r"^Not applicable: (M\d+, )*M\d+ \(\d+ questions\)$")

    def test_state_summary_out_of_scope(self):
        ledger = with_rows(sales_email_drafter(), US3=["customers"])
        summary = state_summary(self.k, self.pack, ledger, compute_tier(self.k, self.pack, ledger))
        self.assertTrue(summary.startswith("Out of scope: customer_facing"))

    def test_progress(self):
        empty = progress(self.k, self.pack, {}, 1)
        self.assertEqual(empty["answered"], 0)
        self.assertGreater(empty["remaining"], 0)
        self.assertLessEqual(empty["remaining"], pl.QUESTION_BUDGET)
        _, done = self.run_interview({}, budget=1000)
        tier = compute_tier(self.k, self.pack, done).tier
        self.assertEqual(progress(self.k, self.pack, done, tier, budget=1000)["remaining"], 0)
        dana = progress(self.k, self.pack, dana_hr_benefits(), 3)
        self.assertEqual(dana["answered"], len(dana_hr_benefits()))

    def test_progress_label(self):
        self.assertEqual(progress_label(0), "All done")
        self.assertEqual(progress_label(1), "One last question")
        self.assertEqual(progress_label(2), "Two quick questions left")
        self.assertEqual(progress_label(3), "Three quick questions left")
        self.assertEqual(progress_label(5), "Five questions left")
        self.assertEqual(progress_label(9), "A few more questions")


if __name__ == "__main__":
    unittest.main()
