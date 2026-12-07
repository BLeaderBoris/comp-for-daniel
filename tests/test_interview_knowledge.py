"""Tests for the interview knowledge config and its loader (backend/interview/knowledge.py). No AWS.

    python -m pytest tests/test_interview_knowledge.py -q
"""
import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

from backend.interview import knowledge as kn
from backend.interview.knowledge import KnowledgeError, load_knowledge, load_pack

CORE_IDS = (
    [f"ID{i}" for i in range(1, 5)] + [f"BP{i}" for i in range(1, 6)] + [f"US{i}" for i in range(1, 6)]
    + [f"ST{i}" for i in range(1, 8)] + ["KO"] + [f"DS{i}" for i in range(1, 7)] + [f"SN{i}" for i in range(1, 6)]
    + [f"SH{i}" for i in range(1, 6)] + [f"AU{i}" for i in range(1, 5)] + [f"RG{i}" for i in range(1, 5)]
    + [f"VL{i}" for i in range(1, 6)] + [f"CR{i}" for i in range(1, 5)] + [f"SG{i}" for i in range(1, 5)]
    + ["CP0"]
)
MODULE_SIZES = {"M1": 7, "M2": 7, "M3": 5, "M4": 5, "M5": 6, "M6": 6, "M7": 4, "M8": 8, "M9": 11, "M10": 1}
BANNED_PLAIN = re.compile(r"\b(PII|RAG)\b|classification|integration|autonomy", re.IGNORECASE)


class RealKnowledgeTests(unittest.TestCase):
    def setUp(self):
        os.environ.pop(kn.ENV_DIR, None)
        kn.clear_cache()

    def test_loads_and_validates(self):
        k = load_knowledge()
        self.assertIs(k, load_knowledge())  # cached
        self.assertGreater(len(k.questions), 57)
        self.assertTrue(k.integrations)
        self.assertTrue(k.copilot_surfaces)

    def test_exactly_60_core_questions(self):
        core = [q for q in load_knowledge().questions.values() if q.module is None]
        self.assertEqual(len(core), 60)  # 57 + KO and ST7 (market scan, Nov 2026) + CP0 (two phases)
        self.assertEqual(sorted(q.id for q in core), sorted(CORE_IDS))

    def test_phases(self):
        k = load_knowledge()
        phase1 = {q.id for q in k.questions.values() if q.phase == 1}
        # The idea in plain words is phase 1 (for non-technical people); platform, permissions, autonomy, sharing,
        # licences and classification wait for the deep dive.
        self.assertTrue({"BP1", "ST1", "US1", "DS1", "SN1", "VL2", "KO"} <= phase1)
        self.assertFalse({"CP0", "CP1", "CP2", "M6.2", "M8.6", "SN4", "M5.1", "AU1", "AU2", "ST2", "ST3", "SN2", "SN3",
                          "SN5", "SH1", "SH2", "VL1", "VL4"} & phase1)
        self.assertEqual({q.phase for q in k.questions.values()}, {1, 2})

    def test_module_questions(self):
        k = load_knowledge()
        self.assertEqual({m: len(k.modules[m].question_ids) for m in k.modules}, MODULE_SIZES)
        self.assertEqual(k.modules["M9"].question_ids, tuple(f"CP{i}" for i in range(1, 12)))
        review_filled = {f"M5.{i}" for i in range(2, 7)} | {f"M7.{i}" for i in range(1, 5)}  # session 11
        for mid, module in k.modules.items():
            for qid in module.question_ids:
                expected = (2,) if qid in review_filled else (2, 3)
                self.assertEqual(k.questions[qid].required_for_tier, expected, qid)

    def test_every_module_condition_is_valid(self):
        k = load_knowledge()
        for module in k.modules.values():
            kn.check_condition(module.opens_when, k.questions, module.id)
        self.assertEqual(k.modules["M1"].opens_when, {"any": [{"q": "SN1", "in": ["yes", "unsure"]}]})

    def test_yes_no_stay_strings(self):
        # PyYAML 1.1 would read bare `yes` as True; the loader must keep answer values as strings.
        cond = load_knowledge().modules["M1"].opens_when["any"][0]
        self.assertEqual(cond["in"], ["yes", "unsure"])

    def test_25_patterns_and_p19_prefill(self):
        k = load_knowledge()
        self.assertEqual(len(k.patterns), 25)
        self.assertEqual(sorted(k.patterns, key=lambda p: int(p[1:])), [f"P{i}" for i in range(1, 26)])
        self.assertEqual(kn.get_pattern("P19").prefill,
                         {"ST1": ["qa_docs"], "DS1": ["sharepoint"], "US1": ["all_employees"]})

    def test_plain_wording_has_no_jargon(self):
        for q in load_knowledge().questions.values():
            self.assertIsNone(BANNED_PLAIN.search(q.plain), f"{q.id}: {q.plain}")

    def test_affects_tier_rule(self):
        for q in load_knowledge().questions.values():
            self.assertEqual(q.affects_tier, bool(q.criteria) or q.id == "US3", q.id)

    def test_inputs_that_feed_no_rule_do_not_affect_the_tier(self):
        # Session 11: these were listed as tier inputs, but no default-pack rule reads them.
        q = load_knowledge().questions
        for qid in ("ID3", "ST3", "AU2", "M8.4", "CR2", "CR3", "M1.2", "RG1"):
            self.assertFalse(q[qid].affects_tier, qid)
            self.assertEqual(q[qid].criteria, (), qid)

    def test_questions_the_review_fills_are_not_required_at_tier_3(self):
        q = load_knowledge().questions
        review = ["ID4", "BP4", "BP5", "US4", "US5", "ST4", "DS2", "DS4", "DS5", "DS6", "SH4", "SH5", "AU3", "AU4",
                  "RG2", "RG3", "RG4", "VL3", "VL5", "CR4", "SG2", "SG3",
                  *(f"M5.{i}" for i in range(2, 7)), *(f"M7.{i}" for i in range(1, 5))]
        for qid in review:
            self.assertNotIn(3, q[qid].required_for_tier, qid)
        for qid in ("ID1", "BP1", "BP3", "ST2", "ST5", "SH2", "SH3", "RG1", "CR1", "SG1"):
            self.assertIn(3, q[qid].required_for_tier, qid)

    def test_tier1_minimum_set(self):
        k = load_knowledge()
        for qid in ("ID1", "BP1", "ST1", "US1", "US3", "DS1", "SN1", "AU1", "ST2", "SG1", "VL2"):
            self.assertIn(1, k.questions[qid].required_for_tier, qid)
        for qid in ("SN4", "SH1", "AU2", "CR1", "VL1"):
            self.assertEqual(k.questions[qid].required_for_tier, (2, 3), qid)
        self.assertEqual(k.questions["DS2"].required_for_tier, (2,))  # tier 3: filled in the review

    def test_cards_routes_and_prefill(self):
        q = load_knowledge().questions
        self.assertEqual(q["SN1"].card, "data_checker")
        self.assertEqual(q["DS1"].card, "system_picker")
        self.assertEqual(q["AU1"].card, "autonomy_picker")
        self.assertEqual(q["ST1"].card, "pattern_picker")
        self.assertEqual(q["VL2"].card, "roi_calculator")
        self.assertEqual(q["US1"].card, "audience_scale")
        self.assertEqual(q["SN4"].route_owner, "site_owner")
        self.assertEqual(q["CR1"].route_owner, "budget_owner")
        self.assertEqual(q["CR4"].route_owner, "it")
        self.assertEqual((q["ID2"].prefill_from, q["ID3"].prefill_from), ("sign_in", "sign_in"))

    def test_default_pack(self):
        pack = load_pack()
        self.assertEqual(sorted(pack.routes), [1, 2, 3])
        self.assertEqual(pack.confidence, {"inferred_min": 0.85, "confirm_min": 0.5})
        self.assertEqual(pack.thresholds["working_weeks"], 46)
        self.assertEqual(pack.cost_per_use, 0.02)
        self.assertEqual([c["id"] for c in pack.criteria],
                         ["scope_users", "data_classification", "system_access", "tools_platform", "cost", "restricted_use"])
        self.assertIn("customer_facing", pack.scope_gates)
        self.assertTrue(pack.lanes["explore"]["enabled"])
        self.assertEqual(pack.lanes["fast_lane"]["max_it_days"], 10)
        flagged = [r for c in pack.criteria for r in c["rules"] if r.get("flag") == "coe_review"]
        self.assertTrue(flagged)

    def test_pack_fed_by_matches_question_criteria(self):
        k, pack = load_knowledge(), load_pack()
        for c in pack.criteria:
            from_questions = {q.id for q in k.questions.values() if c["id"] in q.criteria}
            self.assertEqual(set(c["fed_by"]), from_questions, c["id"])

    def test_rules_ordered_highest_first(self):
        # Level-1 rules are overrides ("public information needs no review") and may sit above level-2 rules;
        # the others must go highest first.
        for c in load_pack().criteria:
            levels = [r.get("level", 4) for r in c["rules"] if r.get("level") != 1]  # scope gates first
            self.assertEqual(levels, sorted(levels, reverse=True), c["id"])

    def test_reasons_never_show_question_ids(self):
        ids = set(load_knowledge().questions)
        for c in load_pack().criteria:
            for r in c["rules"]:
                words = set(re.findall(r"[A-Z]{1,2}\d+(?:\.\d+)?", r["reason"]))
                self.assertFalse(words & ids, r["reason"])

    def test_copilot_answer_rules_are_mirrored_in_default_pack(self):
        pack_rules = [r for c in load_pack().criteria for r in c["rules"]]
        for rule in load_knowledge().copilot_answer_rules:
            if rule.get("tier") == 1:
                continue  # level 1 is the default, no rule needed
            match = [r for r in pack_rules if r["when"] == rule["when"]]
            self.assertTrue(match, f"no pack rule for {rule['text']}")
            if "scope_gate" in rule:
                self.assertEqual(match[0].get("scope_gate"), rule["scope_gate"])
            else:
                self.assertEqual(match[0]["level"], rule["tier"], rule["text"])

    def test_cognyte_pack_merges_over_default(self):
        pack = load_pack("cognyte")
        self.assertEqual(pack.id, "cognyte")
        # Governance policy D.5: every reviewer responds within 3 business days; the policy sets no Committee cadence.
        self.assertEqual([pack.routes[t]["sla_days"] for t in (1, 2, 3)], [3, 3, 3])
        self.assertIsNone(pack.routes[3]["committee"]["cadence"])
        self.assertIn("Committee", pack.routes[3]["decider"])
        self.assertEqual(pack.routes[3]["docs"], "full_lifecycle")  # inherited from default
        self.assertEqual(pack.classification_labels["confidential"], "Confidential")
        self.assertIn("Explore lane", pack.lanes["explore"]["text"])
        self.assertFalse(pack.lanes["fast_lane"]["enabled"])  # not in the policy: Steering prioritizes (B.4)
        self.assertIsNone(pack.thresholds["small_team_max"])  # placeholder, not invented
        self.assertIsNone(pack.thresholds["coe_cost_threshold"])
        self.assertEqual(pack.thresholds["working_weeks"], 46)
        self.assertEqual(len(pack.criteria), 6)  # inherited
        self.assertEqual(len(pack.todo), 10)
        self.assertNotIn("extends", pack.raw)

    def test_lookups(self):
        self.assertEqual(kn.get_module("M1").name, "Personal data")
        with self.assertRaises(KnowledgeError):
            kn.get_module("M99")
        with self.assertRaises(KnowledgeError):
            kn.get_pattern("P99")
        with self.assertRaises(KnowledgeError):
            load_pack("../default")
        self.assertEqual(kn.get_guidance("no-such-topic"), "")
        self.assertEqual(kn.get_guidance("../questions"), "")

    def test_deep_merge(self):
        base = {"a": {"x": 1, "y": 2}, "l": [1, 2], "c": [{"id": "s", "v": 1}, {"id": "t", "v": 2}]}
        over = {"a": {"y": 3}, "l": [9], "c": [{"id": "t", "v": 5}, {"id": "u", "v": 6}]}
        self.assertEqual(kn._deep_merge(base, over), {
            "a": {"x": 1, "y": 3}, "l": [9],
            "c": [{"id": "s", "v": 1}, {"id": "t", "v": 5}, {"id": "u", "v": 6}],
        })


class BrokenKnowledgeTests(unittest.TestCase):
    """Copy the real folder to a temp dir, break one thing, expect KnowledgeError."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.dir = self.tmp / "interview"
        kn.clear_cache()
        shutil.copytree(kn.base_dir(), self.dir)
        patcher = mock.patch.dict(os.environ, {kn.ENV_DIR: str(self.dir)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(kn.clear_cache)
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def _edit(self, name, fn):
        path = self.dir / name
        data = yaml.load(path.read_text(encoding="utf-8"), Loader=kn._Loader)
        fn(data)
        path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")

    def assertBroken(self, pattern, loader=load_knowledge):
        kn.clear_cache()
        with self.assertRaisesRegex(KnowledgeError, pattern):
            loader()

    def test_copy_is_valid(self):
        self.assertEqual(len(load_knowledge().core_ids), 60)
        self.assertEqual(load_pack("cognyte").routes[2]["sla_days"], 3)

    def test_bad_phase(self):
        self._edit("questions.yaml", lambda d: d["questions"][0].update(phase=3))
        self.assertBroken("phase must be one of")

    def test_duplicate_question_id(self):
        self._edit("questions.yaml", lambda d: d["questions"].append(dict(d["questions"][0])))
        self.assertBroken("duplicate question id")

    def test_unknown_answer_type(self):
        self._edit("questions.yaml", lambda d: d["questions"][0].update(answer_type="essay"))
        self.assertBroken("unknown answer_type")

    def test_module_condition_unknown_question(self):
        self._edit("modules.yaml", lambda d: d["modules"][0].update(opens_when={"q": "ZZ9", "eq": "yes"}))
        self.assertBroken("unknown question 'ZZ9'")

    def test_module_condition_unknown_option(self):
        self._edit("modules.yaml", lambda d: d["modules"][5].update(opens_when={"q": "AU1", "eq": "fly"}))
        self.assertBroken("no option")

    def test_pattern_prefill_unknown_question(self):
        self._edit("patterns.yaml", lambda d: d["patterns"][0]["prefill"].update(ZZ1="x"))
        self.assertBroken("prefill uses unknown question")

    def test_pack_criterion_unknown_question(self):
        self._edit("packs/default.yaml", lambda d: d["criteria"][0]["fed_by"].append("ZZ1"))
        self.assertBroken("unknown question", lambda: load_pack())

    def test_pack_missing_route(self):
        self._edit("packs/default.yaml", lambda d: d["routes"].pop(2))
        self.assertBroken(r"missing route\(s\) for tier \[2\]", lambda: load_pack())

    def test_rule_reads_question_outside_fed_by(self):
        self._edit("packs/default.yaml",
                   lambda d: d["criteria"][4]["rules"].insert(0, {"when": {"q": "SN1", "eq": "yes"},
                                                                  "level": 3, "reason": "x"}))
        self.assertBroken("not in the criterion's fed_by", lambda: load_pack())

    def test_guidance_file_is_read(self):
        (self.dir / "guidance").mkdir(exist_ok=True)  # session 04 ships guidance/
        (self.dir / "guidance" / "tone.md").write_text("Be brief.", encoding="utf-8")
        self.assertEqual(kn.get_guidance("tone"), "Be brief.")


class HebrewKnowledgeTests(unittest.TestCase):
    """Session 13: every employee-facing text in the knowledge has Hebrew, and the i18n tables match."""

    def setUp(self):
        os.environ.pop(kn.ENV_DIR, None)
        kn.clear_cache()

    def test_questions_and_options_have_hebrew(self):
        k = load_knowledge()
        missing = [q.id for q in k.questions.values() if not (q.plain_he or "").strip()]
        missing += [f"{q.id}.why" for q in k.questions.values() if q.why and not q.why_he]
        missing += [f"{q.id}:{o['value']}" for q in k.questions.values() for o in q.options if not o.get("label_he")]
        self.assertEqual(missing, [])

    def test_patterns_have_hebrew(self):
        self.assertEqual([p.id for p in load_knowledge().patterns.values() if not p.title_he], [])

    def test_packs_have_hebrew(self):
        for pack_id in ("default", "cognyte"):
            pack = load_pack(pack_id)
            missing = [f"{c['id']}[{i}]" for c in pack.criteria for i, r in enumerate(c["rules"]) if not r.get("reason_he")]
            missing += [f"route {t}" for t, r in pack.routes.items() if not r.get("decider_he")]
            missing += [f"lane {n}" for n, lane in pack.lanes.items() if lane.get("text") and not lane.get("text_he")]
            missing += [f"gate {n}" for n, g in pack.scope_gates.items() if g.get("message") and not g.get("message_he")]
            missing += [f"reassess {n}" for n, r in ((pack.raw or {}).get("reassess") or {}).items()
                        if not r.get("label_he")]
            self.assertEqual(missing, [], pack_id)

    def test_i18n_tables_match(self):
        from backend.interview import i18n
        en, he = i18n.strings("en"), i18n.strings("he")
        self.assertEqual(sorted(set(en) ^ set(he)), [])
        fields = re.compile(r"{(\w+)}")
        for key in en:
            self.assertEqual(sorted(fields.findall(en[key])), sorted(fields.findall(he[key])), key)
            self.assertTrue(he[key].strip(), key)
        # A short label for every core question.
        self.assertEqual([q for q in CORE_IDS if q not in ("RG1", "RG2", "RG3", "RG4") and f"label.{q}" not in en], [])


if __name__ == "__main__":
    unittest.main()
