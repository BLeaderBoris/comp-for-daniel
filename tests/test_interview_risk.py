"""Tests for the policy risk levels L1-L8 (backend/interview/risk.py, Cognyte pack `risk_levels`). Pure logic.

    python -m pytest tests/test_interview_risk.py -q
"""
import copy
import os
import unittest

from backend.interview import knowledge as kn, risk
from backend.interview.tier import compute_tier
from tests.interview_fixtures import UNSURE, ledger_of, make_row, sales_email_drafter, with_rows


def setUpModule():
    os.environ.pop(kn.ENV_DIR, None)
    kn.clear_cache()


class RiskLevelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.k = kn.load_knowledge()
        cls.pack = kn.load_pack("cognyte")

    def level(self, ledger):
        return compute_tier(self.k, self.pack, ledger).risk

    def test_the_default_pack_has_no_risk_levels(self):
        self.assertIsNone(compute_tier(self.k, kn.load_pack("default"), sales_email_drafter()).risk)

    def test_personal_use_with_nothing_else_is_l1(self):
        r = self.level(ledger_of(US1=["me"], SN1="no", DS1=["web"]))
        self.assertEqual(r["level"], "L1")
        self.assertTrue(r["champion"])
        self.assertEqual(r["approvals"], [])
        self.assertEqual(r["tier"], 1)

    def test_a_team_tool_is_l2_approved_by_the_champion(self):
        r = self.level(ledger_of(US1=["me", "team"], SN1="no", DS1=["web"]))
        self.assertEqual(r["level"], "L2")
        self.assertEqual(r["approval_labels"], ["BU AI Champion"])

    def test_reading_a_protected_system_is_l7_and_names_it(self):
        r = self.level(ledger_of(US1=["team"], DS1=["sharepoint", "erp"]))
        self.assertEqual(r["level"], "L7")
        self.assertEqual(r["systems"], ["erp"])                  # SharePoint is not a protected system
        self.assertEqual(r["system_labels"], ["Finance or ordering system"])
        self.assertIn("it_apps", r["approvals"])
        self.assertIn("system_owner", r["approvals"])
        self.assertIn("rate_limits", r["requirements"])
        self.assertFalse(r["champion"])

    def test_the_new_protected_systems_count(self):
        for system in ("identity", "wiki", "travel", "internal_app", "cloud"):
            with self.subTest(system=system):
                self.assertEqual(self.level(ledger_of(US1=["team"], DS1=[system]))["level"], "L7")

    def test_writing_to_a_protected_system_per_the_system_card_is_l8(self):
        ds1 = make_row("DS1", ["erp", "email"], evidence={"access": {"erp": "write", "email": "read"}})
        r = self.level(ledger_of(US1=["team"], DS1=ds1))
        self.assertEqual(r["level"], "L8")
        self.assertEqual(r["systems"], ["erp"])
        self.assertIn("write_gate", r["requirements"])

    def test_writing_to_an_ordinary_system_only_is_not_l8(self):
        # The card says it writes to email only; the protected system is only read.
        ds1 = make_row("DS1", ["crm", "email"], evidence={"access": {"crm": "read", "email": "write"}})
        ledger = with_rows(ledger_of(US1=["team"], DS1=ds1), make_row("M5.1", "read_write"))
        self.assertEqual(self.level(ledger)["level"], "L7")

    def test_without_per_system_access_a_general_write_counts_for_protected_systems(self):
        ledger = with_rows(ledger_of(US1=["team"], DS1=["crm"]), make_row("M5.1", "read_write"))
        self.assertEqual(self.level(ledger)["level"], "L8")

    def test_a_regulated_process_is_l5(self):
        r = self.level(ledger_of(US1=["team"], DS1=["web"], RG2="yes"))
        self.assertEqual(r["level"], "L5")
        self.assertEqual(r["requirements"], ["audit_log"])
        self.assertEqual(r["tier"], 3)

    def test_not_sure_about_a_regulator_counts_as_l5_to_confirm(self):
        r = self.level(ledger_of(US1=["team"], DS1=["web"], RG2=UNSURE))
        self.assertEqual(r["level"], "L5")
        self.assertTrue(r["provisional"])
        self.assertEqual(r["to_confirm"], ["RG2"])
        self.assertTrue(r["reason"].startswith("to confirm: "))

    def test_an_unlisted_system_is_l6(self):
        self.assertEqual(self.level(ledger_of(US1=["team"], DS1=["other"]))["level"], "L6")

    def test_organization_wide_use_is_l4_with_steering(self):
        r = self.level(ledger_of(US1=["all_employees"], DS1=["web"], SN1="no"))
        self.assertEqual(r["level"], "L4")
        self.assertIn("steering", r["approvals"])

    def test_personal_data_is_l3(self):
        self.assertEqual(self.level(ledger_of(US1=["team"], DS1=["web"], SN1="yes"))["level"], "L3")

    def test_higher_rows_win(self):
        # Protected system + regulated + organization-wide + personal data: the tree stops at the first yes (L7).
        r = self.level(ledger_of(US1=["all_employees"], DS1=["hr"], RG2="yes", SN1="yes"))
        self.assertEqual(r["level"], "L7")

    def test_personal_use_that_changes_things_is_not_l1(self):
        ledger = with_rows(ledger_of(US1=["me"], DS1=["email"]), make_row("AU1", "act"))
        self.assertEqual(self.level(ledger)["level"], "L2")

    def test_the_level_never_changes_the_tier(self):
        ledger = ledger_of(US1=["all_employees"], DS1=["web"], SN1="no")   # L4, proposed Tier 3
        result = compute_tier(self.k, self.pack, ledger)
        self.assertEqual(result.risk["level"], "L4")
        self.assertLess(result.tier, 3)

    def test_out_of_scope_has_no_level(self):
        result = compute_tier(self.k, self.pack, ledger_of(US3=["customers"]))
        self.assertFalse(result.in_scope)
        self.assertIsNone(result.risk)

    def test_hebrew(self):
        r = self.level(ledger_of(US1=["team"], DS1=["erp"]))
        he = risk.localize(self.k, self.pack, r, "he")
        self.assertEqual(he["level"], "L7")
        self.assertEqual(he["name"], "קריאה ממערכת תפעולית")
        self.assertIn("IT Apps", he["approval_labels"])
        self.assertEqual(he["system_labels"], ["מערכת כספים או הזמנות"])


class RiskConfigTests(unittest.TestCase):
    def setUp(self):
        self.k = kn.load_knowledge()
        self.raw = copy.deepcopy(kn.load_pack("cognyte").raw)

    def check(self):
        risk.check_config(self.raw, self.k.questions, "pack", kn.check_condition)

    def test_the_cognyte_tree_is_valid(self):
        self.check()

    def test_exactly_one_default(self):
        self.raw["risk_levels"]["levels"][0]["default"] = True
        with self.assertRaisesRegex(ValueError, "exactly one default"):
            self.check()

    def test_unknown_approver(self):
        self.raw["risk_levels"]["levels"][0]["approvals"].append("cfo")
        with self.assertRaisesRegex(ValueError, "unknown approver"):
            self.check()

    def test_protected_systems_must_be_ds1_options(self):
        self.raw["risk_levels"]["protected_systems"].append("mainframe")
        with self.assertRaisesRegex(ValueError, "mainframe"):
            self.check()

    def test_conditions_read_known_questions(self):
        self.raw["risk_levels"]["levels"][2]["when"] = {"q": "NOPE", "eq": "yes"}
        with self.assertRaises(ValueError):
            self.check()


if __name__ == "__main__":
    unittest.main()
