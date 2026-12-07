"""Tests for gating and the tier engine (backend/interview/gating.py, tier.py). Pure logic: no AWS, no LLM.

    python -m pytest tests/test_interview_tier.py -q
"""
import copy
import os
import re
import unittest
from pathlib import Path

from backend.interview import gating, knowledge as kn, tier as tr
from backend.interview.gating import applicable_questions, eval_condition, not_applicable_rows
from backend.interview.tier import compute_tier, explain
from tests.interview_fixtures import (UNSURE, dana_hr_benefits, finance_powerbi, hr_copilot_agent, hr_cv_screener,
                                      ledger_of, make_row, routed_row, sales_email_drafter, with_rows)

QID_PATTERN = re.compile(r"\b(ID|BP|US|ST|DS|SN|SH|AU|RG|VL|CR|SG|CP)\d+\b|\bM\d\.\d\b")
CTX = {"tier": None, "stage": None}


def setUpModule():
    os.environ.pop(kn.ENV_DIR, None)
    kn.clear_cache()


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.k = kn.load_knowledge()
        cls.pack = kn.load_pack("default")
        cls.cognyte = kn.load_pack("cognyte")

    def tier(self, ledger, pack=None):
        return compute_tier(self.k, pack or self.pack, ledger)

    def criterion(self, result, cid):
        return next(e for e in result.criteria if e["criterion"] == cid)


# ── Condition grammar ────────────────────────────────────────────────────────────────────────
class ConditionTests(Base):
    def test_leaves(self):
        ledger = ledger_of(SN1="yes", US1=["team", "department"], ST1=["qa_docs"], US2=30, CR4="new licence")
        self.assertTrue(eval_condition({"q": "SN1", "eq": "yes"}, ledger, CTX))
        self.assertFalse(eval_condition({"q": "SN1", "eq": "no"}, ledger, CTX))
        self.assertTrue(eval_condition({"q": "US1", "in": ["department", "bu"]}, ledger, CTX))  # any overlap
        self.assertFalse(eval_condition({"q": "US1", "in": ["all_employees"]}, ledger, CTX))
        self.assertTrue(eval_condition({"q": "ST1", "contains": "qa_docs"}, ledger, CTX))
        self.assertFalse(eval_condition({"q": "ST1", "contains": "actions"}, ledger, CTX))
        self.assertTrue(eval_condition({"q": "CR4", "filled": True}, ledger, CTX))
        self.assertTrue(eval_condition({"q": "US2", "gt": 10}, ledger, CTX))
        self.assertFalse(eval_condition({"q": "US2", "gt": 30}, ledger, CTX))

    def test_threshold_reference(self):
        ledger = ledger_of(US2=30)
        cond = {"q": "US2", "gt": "thresholds.small_team_max"}
        self.assertTrue(eval_condition(cond, ledger, {**CTX, "thresholds": {"small_team_max": 10}}))
        self.assertFalse(eval_condition(cond, ledger, {**CTX, "thresholds": {"small_team_max": 50}}))
        # A null placeholder threshold cannot fire; it is pending, not an error.
        self.assertFalse(eval_condition(cond, ledger, {**CTX, "thresholds": {"small_team_max": None}}))
        self.assertEqual(gating.evaluate(cond, ledger, {**CTX, "thresholds": {"small_team_max": None}}).kind, "threshold")

    def test_missing_and_empty_rows_are_false(self):
        empty = {"SN1": make_row("SN1", None, "empty"), "US1": make_row("US1", [])}
        for ledger in ({}, empty):
            self.assertFalse(eval_condition({"q": "SN1", "in": ["yes", "unsure"]}, ledger, CTX))
            self.assertFalse(eval_condition({"q": "US1", "in": ["me"]}, ledger, CTX))
            self.assertFalse(eval_condition({"q": "CR4", "filled": True}, ledger, CTX))
            self.assertFalse(eval_condition({"q": "US2", "gt": 0}, ledger, CTX))

    def test_unsure_status_matches_unsure_in_list(self):
        ledger = ledger_of(SN1=UNSURE)
        self.assertTrue(eval_condition({"q": "SN1", "in": ["yes", "unsure"]}, ledger, CTX))
        self.assertFalse(eval_condition({"q": "SN1", "eq": "yes"}, ledger, CTX))
        # ...but it is "pending" for a rule that only a yes would trigger (the worst-case reading)
        self.assertEqual(gating.evaluate({"q": "SN1", "eq": "yes"}, ledger, CTX).kind, "answer")

    def test_routed_and_not_applicable_rows(self):
        ledger = {"SN4": routed_row("SN4", "site_owner"), "SN1": make_row("SN1", "yes", "not_applicable")}
        self.assertFalse(eval_condition({"q": "SN4", "in": ["confidential"]}, ledger, CTX))
        self.assertIsInstance(gating.evaluate({"q": "SN4", "in": ["confidential"]}, ledger, CTX), gating.Pending)
        self.assertFalse(eval_condition({"q": "SN1", "eq": "yes"}, ledger, CTX))

    def test_any_all_tier_stage(self):
        ledger = ledger_of(SN1="no", SG1="pilot")
        yes = {"q": "SN1", "eq": "no"}
        no = {"q": "SN1", "eq": "yes"}
        self.assertTrue(eval_condition({"any": [no, yes]}, ledger, CTX))
        self.assertFalse(eval_condition({"all": [no, yes]}, ledger, CTX))
        self.assertTrue(eval_condition({"all": [yes, yes]}, ledger, CTX))
        self.assertFalse(eval_condition({"tier_at_least": 2}, ledger, CTX))
        self.assertTrue(eval_condition({"tier_at_least": 2}, ledger, {"tier": 3, "stage": None}))
        ctx = gating.make_ctx(ledger, None, self.pack)
        self.assertEqual(ctx["stage"], "pilot")
        self.assertTrue(eval_condition({"stage_in": ["pilot", "production"]}, ledger, ctx))
        self.assertFalse(eval_condition({"stage_in": ["production"]}, ledger, ctx))


# ── Gating ───────────────────────────────────────────────────────────────────────────────────
class GatingTests(Base):
    def m1(self):
        return set(self.k.modules["M1"].question_ids)

    def test_core_always_applies(self):
        applicable = applicable_questions(self.k, {}, CTX)
        self.assertEqual(applicable, set(self.k.core_ids))

    def test_m1_opens_on_yes_and_unsure(self):
        for value in ("yes", UNSURE):
            applicable = applicable_questions(self.k, ledger_of(SN1=value), CTX)
            self.assertTrue(self.m1() <= applicable, value)

    def test_m1_stays_not_applicable_on_no(self):
        ledger = ledger_of(SN1="no")
        self.assertFalse(self.m1() & applicable_questions(self.k, ledger, CTX))
        self.assertTrue(self.m1() <= set(not_applicable_rows(self.k, ledger, CTX)))
        # rows already marked not_applicable are not returned again
        marked = with_rows(ledger, *[make_row(q, None, "not_applicable") for q in self.m1()])
        self.assertFalse(self.m1() & set(not_applicable_rows(self.k, marked, CTX)))

    def test_m9_opens_on_copilot_studio(self):
        m9 = set(self.k.modules["M9"].question_ids)
        self.assertTrue(m9 <= applicable_questions(self.k, ledger_of(ST5="copilot_studio"), CTX))
        self.assertFalse(m9 & applicable_questions(self.k, ledger_of(ST5="code"), CTX))

    def test_tier_gated_modules(self):
        m5, m7 = set(self.k.modules["M5"].question_ids), set(self.k.modules["M7"].question_ids)
        self.assertFalse(m5 & applicable_questions(self.k, {}, {"tier": 1, "stage": None}))
        self.assertTrue(m5 <= applicable_questions(self.k, {}, {"tier": 2, "stage": None}))
        self.assertTrue(m7 <= applicable_questions(self.k, {}, {"tier": 3, "stage": None}))
        self.assertTrue(m7 <= applicable_questions(self.k, ledger_of(SG1="production"),
                                                   gating.make_ctx(ledger_of(SG1="production"))))

    def test_reopened_rows(self):
        ledger = with_rows(ledger_of(SN1="yes"), make_row("M1.1", None, "not_applicable"))
        self.assertEqual(gating.reopened_rows(self.k, ledger, CTX), ["M1.1"])


# ── Tier engine ──────────────────────────────────────────────────────────────────────────────
class WorkedExampleTests(Base):
    def test_sales_email_drafter_is_tier_1(self):
        r = self.tier(sales_email_drafter())
        self.assertEqual((r.tier, r.provisional, r.in_scope), (1, False, True))
        self.assertEqual(r.route["id"], "register")
        self.assertIsNone(r.safe_lane)  # the explore lane is offered only above tier 1
        self.assertEqual(explain(r), ["Tier 1: nothing in the answers calls for a review."])

    def test_finance_powerbi_is_tier_2(self):
        r = self.tier(finance_powerbi())
        self.assertEqual((r.tier, r.provisional), (2, False))
        self.assertEqual(r.route["id"], "champion")
        self.assertEqual(self.criterion(r, "data_classification")["level"], 2)
        self.assertEqual(self.criterion(r, "scope_users")["level"], 2)
        self.assertIsNotNone(r.safe_lane)
        self.assertIsNotNone(r.fast_lane)

    def test_finance_powerbi_confidential_is_tier_3(self):
        r = self.tier(finance_powerbi(sn4="confidential"))
        self.assertEqual(r.tier, 3)
        data = self.criterion(r, "data_classification")
        self.assertEqual((data["level"], data["source_question"]), (3, "SN4"))
        self.assertIn("Tier 3 because it uses confidential information.", explain(r))

    def test_hr_cv_screener_is_tier_3(self):
        r = self.tier(hr_cv_screener())
        self.assertEqual((r.tier, r.provisional), (3, False))
        self.assertEqual(r.route["id"], "coe")
        self.assertEqual(self.criterion(r, "data_classification")["level"], 3)
        self.assertEqual(self.criterion(r, "system_access")["level"], 3)
        self.assertEqual(self.criterion(r, "tools_platform")["level"], 3)

    def test_dana_hr_benefits(self):
        # All employees is level 3 only with acting or sensitive data. The site's classification is still with the
        # site owner, so it is level 3 for now, until they confirm.
        r = self.tier(dana_hr_benefits())
        self.assertEqual((r.tier, r.provisional), (3, True))
        scope = self.criterion(r, "scope_users")
        self.assertEqual((scope["level"], scope["source_question"], scope["provisional"]), (3, "SN4", True))
        owners = {(i["question_id"], i["owner"]) for i in r.open_items}
        self.assertEqual(owners, {("SN4", "site_owner"), ("CR4", "it")})
        self.assertTrue(all(i["label"] and not QID_PATTERN.search(i["label"]) for i in r.open_items))
        self.assertTrue(explain(r)[0].startswith("Tier 3 for now"))

    def test_hr_copilot_agent_progression(self):
        # Session 11: with the data-source answers filled in (SharePoint, read only), private stays tier 1.
        private = self.tier(hr_copilot_agent("private"))
        self.assertEqual((private.tier, private.provisional), (1, False))
        shared = self.tier(hr_copilot_agent("shared_hr"))
        self.assertEqual(shared.tier, 2)
        self.assertEqual(self.criterion(shared, "scope_users")["source_question"], "CP5")
        connector = self.tier(hr_copilot_agent("custom_connector"))
        self.assertEqual(connector.tier, 3)
        self.assertIn("Tier 3 because it needs a new connection to a company system.", explain(connector))


    def test_dana_answer_bot_on_internal_data_is_tier_2(self):
        # With the classification confirmed as Internal, a company-wide assistant that only answers is level 2
        # (owner decision 2026-11-29); the uploaded files still count (data level 2), an upload never lowers it.
        ledger = with_rows(dana_hr_benefits(), make_row("SN4", "internal"))
        r = self.tier(ledger)
        self.assertEqual((r.tier, r.provisional), (2, False))
        self.assertEqual(self.criterion(r, "scope_users")["level"], 2)
        self.assertEqual(self.criterion(r, "data_classification")["level"], 2)
        without_upload = self.tier(with_rows(ledger, CP4="no"))
        self.assertEqual(without_upload.tier, 2)
        # Acting by itself makes the same audience level 3.
        self.assertEqual(self.criterion(self.tier(with_rows(ledger, AU1="act")), "scope_users")["level"], 3)
        self.assertEqual(self.criterion(self.tier(with_rows(ledger, SN4="public")), "data_classification")["source_question"],
                         "CP4")


class SharePointTests(Base):
    """Session 11: SharePoint is an approved connector, so a private agent over a non-sensitive site is tier 1."""

    def test_private_sharepoint_is_tier_1(self):
        for sn4 in ("public", None):  # classified Public, or not classified at all
            r = self.tier(hr_copilot_agent("private", sn4=sn4))
            self.assertEqual((r.tier, r.provisional), (1, False), sn4)
            self.assertEqual(self.criterion(r, "system_access")["level"], 1)
            self.assertEqual(self.criterion(r, "data_classification")["level"], 1)

    def test_unclassified_sharepoint_shared_with_hr_is_tier_2(self):
        r = self.tier(hr_copilot_agent("shared_hr", sn4=None))
        self.assertEqual(r.tier, 2)
        data = self.criterion(r, "data_classification")
        self.assertEqual(data["level"], 2)
        self.assertIn("shares internal company files", data["reason"])

    def test_classified_public_sharepoint_shared_is_still_only_scope(self):
        r = self.tier(hr_copilot_agent("shared_hr"))
        self.assertEqual(self.criterion(r, "data_classification")["level"], 1)
        self.assertEqual(r.tier, 2)  # the audience, not the files

    def test_public_does_not_mask_personal_details(self):
        # Ordinary personal details are level 2; "Public" doesn't hide them.
        r = self.tier(with_rows(hr_copilot_agent("private"), SN1="yes"))
        self.assertEqual(r.tier, 2)
        self.assertEqual(self.criterion(r, "data_classification")["source_question"], "SN1")
        # Especially private details still make it level 3.
        sensitive = self.tier(with_rows(hr_copilot_agent("private"), SN1="yes", **{"M1.3": ["health"]}))
        self.assertEqual(self.criterion(sensitive, "data_classification")["level"], 3)

    def test_sales_drafter_reading_sharepoint_privately_is_tier_1(self):
        r = self.tier(with_rows(sales_email_drafter(), DS1=["sharepoint"]))
        self.assertEqual(r.tier, 1)

    def test_write_access_opens_m5_without_a_higher_tier(self):
        ledger = with_rows(hr_copilot_agent("private"), **{"M5.1": "read_write"})
        self.assertIn("M5.1", applicable_questions(self.k, ledger, gating.make_ctx(ledger, 1, self.pack)))
        self.assertEqual(self.tier(ledger).tier, 3)


class OutsideServiceTests(Base):
    def test_unapproved_outside_ai_service_is_tier_3(self):
        base = with_rows(sales_email_drafter(), SH3="yes")
        r = self.tier(with_rows(base, **{"M4.1": "Some startup's API"}))
        tools = self.criterion(r, "tools_platform")
        self.assertEqual((tools["level"], tools["source_question"]), (3, "SH3"))
        self.assertEqual(self.tier(with_rows(base, **{"M4.1": "ChatGPT Enterprise"})).tier, 1)
        self.assertEqual(self.tier(base).tier, 1)  # no service named yet: asked, not assumed

    def test_not_in_lookup_leaf(self):
        ctx = gating.make_ctx({}, None, self.pack)
        cond = {"q": "M4.1", "not_in_lookup": "approved_tools"}
        self.assertTrue(eval_condition(cond, ledger_of(**{"M4.1": "Gemini"}), ctx))
        self.assertFalse(eval_condition(cond, ledger_of(**{"M4.1": "claude enterprise"}), ctx))
        self.assertFalse(eval_condition(cond, {}, ctx))
        self.assertIsInstance(gating.evaluate(cond, ledger_of(**{"M4.1": UNSURE}), ctx), gating.Pending)

    def test_filled_false_leaf(self):
        cond = {"q": "SN4", "filled": False}
        self.assertTrue(eval_condition(cond, {}, CTX))
        self.assertFalse(eval_condition(cond, ledger_of(SN4="internal"), CTX))
        self.assertIsInstance(gating.evaluate(cond, ledger_of(SN4=UNSURE), CTX), gating.Pending)


class RuleTests(Base):
    def test_sn1_unsure_gives_provisional_higher_tier(self):
        r = self.tier(with_rows(sales_email_drafter(), SN1=UNSURE))
        self.assertEqual((r.tier, r.provisional), (2, True))   # ordinary personal details are level 2
        data = self.criterion(r, "data_classification")
        self.assertTrue(data["provisional"])
        self.assertTrue(data["reason"].startswith("to confirm: "))
        self.assertEqual(data["source_question"], "SN1")
        self.assertIn("SN1", [t["question_id"] for t in r.to_confirm])
        self.assertTrue(explain(r)[0].startswith("Tier 2 for now"))
        self.assertIn("SN1", [i["question_id"] for i in r.open_items])

    def test_routed_answer_counts_as_worst_case(self):
        r = self.tier(with_rows(sales_email_drafter(), routed_row("AU1", "champion")))
        self.assertEqual((r.tier, r.provisional), (3, True))

    def test_leftover_routed_for_review_is_not_worst_case(self):
        # Session 11: rows routed by the budget / finish step carry note "for_review" and read as empty.
        leftover = {**routed_row("AU1", "champion"), "note": gating.FOR_REVIEW}
        r = self.tier(with_rows(sales_email_drafter(), leftover))
        self.assertEqual((r.tier, r.provisional), (1, False))
        self.assertIn("AU1", [i["question_id"] for i in r.open_items])  # still an open item for the review

    def test_empty_answers_do_not_raise_the_tier(self):
        r = self.tier({})
        self.assertEqual((r.tier, r.provisional, r.in_scope), (1, False, True))

    def test_customer_facing_triggers_scope_gate(self):
        r = self.tier(with_rows(sales_email_drafter(), US3=["employees", "customers"]))
        self.assertFalse(r.in_scope)
        self.assertIsNone(r.tier)
        self.assertEqual(r.scope_gate, "customer_facing")
        self.assertEqual(r.route["route"], "out_of_scope")
        self.assertEqual(r.criteria[0]["source_question"], "US3")
        lines = explain(r)
        self.assertIn("Customer-facing AI goes to product governance.", lines)

    def test_copilot_website_channel_triggers_scope_gate(self):
        r = self.tier(with_rows(hr_copilot_agent("private"), CP9=["website"]))
        self.assertEqual((r.in_scope, r.tier, r.scope_gate), (False, None, "customer_facing"))

    def test_closed_module_rows_are_ignored(self):
        # M1.1 = candidates would be Tier 3, but SN1 = no keeps M1 closed, so the stale row does not count.
        r = self.tier(with_rows(sales_email_drafter(), **{"M1.1": ["candidates"]}))
        self.assertEqual(r.tier, 1)

    def test_tier_gated_module_can_raise_tier(self):
        # SharePoint gives tier 2 → M5 opens → read/write access raises it to 3.
        ledger = with_rows(sales_email_drafter(), DS1=["sharepoint"], **{"M5.1": "read_write"})
        r = self.tier(ledger)
        self.assertEqual(r.tier, 3)
        self.assertEqual(self.criterion(r, "system_access")["source_question"], "M5.1")

    def test_builders_credentials_flag_coe_review(self):
        r = self.tier(with_rows(hr_copilot_agent("shared_hr"), CP7="builder_account"))
        self.assertEqual(r.tier, 3)
        self.assertEqual(r.flags, ["coe_review"])

    def test_null_threshold_is_to_confirm_not_an_error(self):
        # Cognyte has no "small team" number yet: 50 users cannot be scored, so tier 1 stays but is provisional.
        r = self.tier(with_rows(sales_email_drafter(), US2=50), self.cognyte)
        self.assertEqual((r.tier, r.provisional), (1, True))
        pending = [t for t in r.to_confirm if t["kind"] == "threshold"]
        self.assertEqual([t["question_id"] for t in pending], ["US2"])
        self.assertTrue(any(line.startswith("Still to confirm") for line in explain(r)))
        # zero cost never exceeds a threshold, placeholder or not
        pending = self.tier(sales_email_drafter(), self.cognyte).to_confirm
        self.assertNotIn("CR1", [t["question_id"] for t in pending])

    def test_route_and_lanes_come_from_the_pack(self):
        r = self.tier(hr_cv_screener(), self.cognyte)
        self.assertEqual(r.route["sla_days"], 3)                 # governance policy D.5: 3 business days
        self.assertIsNone(r.route["committee"]["cadence"])       # the policy sets none
        self.assertIsNone(r.fast_lane)                            # off: the policy has no fast lane
        self.assertIn("Explore lane", r.safe_lane["text"])


# ── Market scan additions (Nov 2026) ─────────────────────────────────────────────────────────
    def test_a_guessed_customer_audience_is_asked_back_not_out_of_scope(self):
        # The model read "sales orders" as customer-facing: the interview must ask, not end on a guess.
        for status in ("inferred", "needs_confirmation"):
            r = self.tier(with_rows(sales_email_drafter(), make_row("US3", ["customers"], status)))
            self.assertTrue(r.in_scope, status)
            self.assertIsNone(r.scope_gate)
            self.assertIn("US3", [i["question_id"] for i in r.to_confirm])


class MarketScanRuleTests(Base):
    def test_restricted_use_goes_to_the_coe_with_legal(self):
        r = self.tier(with_rows(sales_email_drafter(), KO=["emotion_at_work"]))
        self.assertEqual((r.in_scope, r.tier, r.provisional), (True, 3, False))
        self.assertEqual(r.route["id"], "coe")
        self.assertIn("restricted_use", r.flags)
        self.assertEqual(self.criterion(r, "restricted_use")["source_question"], "KO")
        self.assertIsNone(r.safe_lane)   # no "start experimenting now"
        self.assertIsNone(r.fast_lane)
        self.assertTrue(any("legal" in line for line in explain(r)))

    def test_no_restricted_use_keeps_tier_1(self):
        r = self.tier(with_rows(sales_email_drafter(), KO=["none"]))
        self.assertEqual((r.in_scope, r.tier, r.provisional), (True, 1, False))

    def test_unsure_restricted_use_counts_as_tier_3_to_confirm(self):
        r = self.tier(with_rows(sales_email_drafter(), KO=UNSURE))
        self.assertEqual((r.in_scope, r.tier, r.provisional), (True, 3, True))
        self.assertIn("KO", [t["question_id"] for t in r.to_confirm])

    def test_personal_account_raises_to_tier_3(self):
        started = with_rows(sales_email_drafter(), ST2="existing_other", SG1="exploring")
        self.assertEqual(self.tier(with_rows(started, **{"M10.1": "company_account"})).tier, 1)
        r = self.tier(with_rows(started, **{"M10.1": "personal_account"}))
        self.assertEqual(r.tier, 3)
        self.assertEqual(self.criterion(r, "tools_platform")["source_question"], "M10.1")

    def test_account_question_waits_for_a_started_non_company_tool(self):
        def opened(ledger):
            return "M10.1" in applicable_questions(self.k, ledger, gating.make_ctx(ledger, 1, self.pack))
        self.assertFalse(opened(sales_email_drafter()))                                   # Claude Enterprise
        self.assertFalse(opened(with_rows(sales_email_drafter(), ST2="existing_other", SG1="idea")))
        self.assertTrue(opened(with_rows(sales_email_drafter(), ST2="existing_other")))

    def test_new_app_types(self):
        for st5, level in (("ai_browser", 3), ("notetaker", 3), ("gemini_agent", 3), ("coding_agent", 2),
                           ("chatgpt_agent", 1)):
            r = self.tier(with_rows(sales_email_drafter(), ST5=st5))
            self.assertEqual(self.criterion(r, "tools_platform")["level"], level, st5)

    def test_agent_builders_open_the_connectors_module(self):
        for st5 in ("chatgpt_agent", "gemini_agent", "coding_agent"):
            ledger = with_rows(sales_email_drafter(), ST5=st5)
            self.assertIn("M8.1", applicable_questions(self.k, ledger, gating.make_ctx(ledger, 1, self.pack)), st5)

    def test_shared_identity_is_flagged_for_the_coe(self):
        ledger = with_rows(sales_email_drafter(), AU1="act", **{"M6.6": "shared_account"})
        r = self.tier(ledger)
        self.assertEqual(r.tier, 3)
        self.assertEqual(self.criterion(r, "system_access")["source_question"], "M6.6")
        self.assertIn("coe_review", r.flags)


class ExplainTests(Base):
    LEDGERS = {
        "sales": sales_email_drafter, "finance": finance_powerbi,
        "finance_confidential": lambda: finance_powerbi("confidential"), "cv": hr_cv_screener,
        "dana": dana_hr_benefits, "private": lambda: hr_copilot_agent("private"),
        "shared": lambda: hr_copilot_agent("shared_hr"), "connector": lambda: hr_copilot_agent("custom_connector"),
        "unsure": lambda: with_rows(sales_email_drafter(), SN1=UNSURE),
        "customers": lambda: with_rows(sales_email_drafter(), US3=["customers"]),
    }

    def test_explanations_are_plain_sentences_without_ids(self):
        for name, build in self.LEDGERS.items():
            for pack in (self.pack, self.cognyte):
                lines = explain(self.tier(build(), pack))
                self.assertTrue(lines, name)
                for line in lines:
                    self.assertFalse(QID_PATTERN.search(line), f"{name}: {line}")
                    self.assertTrue(line.endswith("."), f"{name}: {line}")

    def test_compute_tier_is_pure(self):
        for name, build in self.LEDGERS.items():
            ledger = build()
            before = copy.deepcopy(ledger)
            first, second = self.tier(ledger).to_dict(), self.tier(ledger).to_dict()
            self.assertEqual(first, second, name)
            self.assertEqual(ledger, before, name)


class PurityTests(unittest.TestCase):
    def test_no_aws_or_llm_imports(self):
        root = Path(__file__).resolve().parents[1] / "backend" / "interview"
        for name in ("gating.py", "tier.py", "planner.py"):
            source = (root / name).read_text(encoding="utf-8")
            imports = [line for line in source.splitlines() if re.match(r"\s*(import|from)\s", line)]
            for line in imports:
                self.assertNotRegex(line, r"boto3|botocore|bedrock|anthropic|llm|ledger|requests", f"{name}: {line}")


if __name__ == "__main__":
    unittest.main()
