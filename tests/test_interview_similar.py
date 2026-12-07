"""Similar initiatives for reviewers (backend/interview/similar.py): one model call judges the new idea against the
company's other initiatives; the review detail lists the matches. The Bedrock call (similar.complete) is scripted."""
from __future__ import annotations

import io
import json
import unittest
from unittest import mock

from backend.interview import background, ledger, similar
from test_interview_api import DANA, REVIEWER, ApiTestCase

DEPT_REVIEWER = {"sub": "user-fin", "email": "fin@example.com", "name": "Fina Finance",
                 "cognito:groups": "[ai-reviewers]", "custom:department": "Finance"}


def answer(*matches):
    return json.dumps({"matches": [dict(m) for m in matches]})


def match(oid, strength="strong", en="Both answer benefits questions", he="שתיהן עונות על שאלות הטבות"):
    return {"id": oid, "strength": strength, "reason_en": en, "reason_he": he}


class ParseTest(unittest.TestCase):
    def test_validate_keeps_known_ids_strong_first(self):
        data = {"matches": [match("B", "likely"), match("X"), match("C"), match("C", "likely"), "junk",
                            {"id": "D", "strength": "maybe", "reason": "old shape"}]}
        got = similar.validate(data, {"B", "C", "D"})
        self.assertEqual([(m["id"], m["strength"]) for m in got], [("C", "strong"), ("B", "likely"), ("D", "likely")])
        self.assertEqual(got[2]["reason_he"], "old shape")            # no Hebrew: the English reason stands in

    def test_parse_tolerates_a_fence_and_rejects_prose(self):
        self.assertEqual(similar.parse('```json\n{"matches": []}\n```'), {"matches": []})
        with self.assertRaises(similar.SimilarError):
            similar.parse("No overlaps found.")
        with self.assertRaises(similar.SimilarError):
            similar.validate({"items": []}, set())

    def test_idea_text_uses_the_idea_answers(self):
        led = {"BP1": {"value": "People wait days for answers", "status": "confirmed"},
               "BP3": {"value": "unsure", "status": "unsure"}}
        self.assertEqual(similar.idea_text({"title": "Benefits Q&A"}, led), "Benefits Q&A\nPeople wait days for answers")

    def test_candidates_are_the_companys_submitted_initiatives(self):
        me = {"initiative_id": "A", "company_id": "c1"}
        others = [
            {"initiative_id": "A", "company_id": "c1", "status": "submitted"},                    # itself
            {"initiative_id": "B", "company_id": "c1", "status": "approved"},
            {"initiative_id": "C", "company_id": "c1", "status": "draft", "submitted_at": "x"},   # reopened
            {"initiative_id": "D", "company_id": "c1", "status": "draft"},                        # private draft
            {"initiative_id": "E", "company_id": "c2", "status": "approved"},                     # another company
        ]
        self.assertEqual([o["initiative_id"] for o in similar.candidates(me, others)], ["B", "C"])


class ReviewSimilarTest(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.answers: list[str] = []
        self.prompts: list[str] = []

        def complete(system, text):
            self.prompts.append(text)
            return self.answers.pop(0) if self.answers else answer()
        self._patch(similar, "complete", side_effect=complete)

    def _submit(self, department=None):
        iid, _ = self.run_dana(deep_dive=False)
        self.assertIn(("similar", iid), self.background_jobs)          # every submit starts the check
        self.assertEqual(ledger.get_meta(iid)["similar"]["status"], "pending")
        if department:
            ledger.update_meta(iid, department=department)
        return iid

    def _check(self, iid, reply):
        before = ledger.get_meta(iid)["updated_at"]
        self.answers.append(reply)
        similar.run(iid)
        self.assertEqual(ledger.get_meta(iid)["updated_at"], before)   # the check never reorders the queue

    def test_job_is_registered(self):
        self.assertIs(background._jobs()["similar"], similar.run)

    def test_detail_lists_matches_both_ways_for_reviewers_only(self):
        a = self._submit()
        similar.run(a)                                                 # nothing else submitted yet: no call
        self.assertEqual(self.prompts, [])
        self.assertEqual(ledger.get_meta(a)["similar"]["status"], "done")
        b = self._submit()
        self._check(b, answer(match(a)))
        self.assertIn(a, self.prompts[-1])                             # the other initiative was in the one call

        _, detail = self.post(REVIEWER, action="review_get", initiative_id=b)
        self.assertEqual(detail["similar"]["status"], "done")
        [m] = detail["similar"]["items"]
        self.assertEqual((m["initiative_id"], m["strength"], m["reason"]), (a, "strong", "Both answer benefits questions"))
        self.assertTrue(m["in_scope"])
        self.assertEqual(m["owner_name"], "Dana Cohen")
        # Linked back: the older initiative lists the newer one; Hebrew reason for a Hebrew console.
        _, older = self.post(REVIEWER, action="review_get", initiative_id=a, lang="he")
        self.assertEqual([(i["initiative_id"], i["reason"]) for i in older["similar"]["items"]],
                         [(b, "שתיהן עונות על שאלות הטבות")])
        # The employee sees none of it.
        _, mine = self.get(DANA, interview=b)
        self.assertEqual((mine.get("result") or {}).get("similar", []), [])

    def test_failure_is_stored_and_check_again_restarts_it(self):
        a = self._submit()
        b = self._submit()
        self._check(b, "sorry, no JSON")
        _, detail = self.post(REVIEWER, action="review_get", initiative_id=b)
        self.assertEqual(detail["similar"]["status"], "failed")
        status, detail = self.post(REVIEWER, action="review_similar", initiative_id=b)
        self.assertEqual(status, 200, detail)
        self.assertEqual(detail["similar"]["status"], "pending")
        status, again = self.post(REVIEWER, action="review_similar", initiative_id=b)
        self.assertEqual(status, 409, again)                           # already running
        self._check(b, answer(match(a, "likely")))
        _, detail = self.post(REVIEWER, action="review_get", initiative_id=b)
        self.assertEqual([(i["initiative_id"], i["strength"]) for i in detail["similar"]["items"]], [(a, "likely")])

    def test_outside_the_reviewers_unit_is_listed_without_the_owner(self):
        a = self._submit(department="HR")
        b = self._submit(department="Finance")
        self._check(b, answer(match(a)))
        status, detail = self.post(DEPT_REVIEWER, action="review_get", initiative_id=b)
        self.assertEqual(status, 200, detail)
        [m] = detail["similar"]["items"]
        self.assertEqual((m["initiative_id"], m["department"], m["owner_name"], m["in_scope"]), (a, "HR", "", False))


class ReportTest(ApiTestCase):
    def test_report_judges_all_and_lists_unique_pairs(self):
        a, _ = self.run_dana(deep_dive=False)
        b, _ = self.run_dana(deep_dive=False)
        replies = {a: answer(match(b)), b: answer(match(a))}
        self._patch(similar, "complete", side_effect=lambda system, text: replies[a if f"id: {b}" in text else b])
        out = io.StringIO()
        pairs = similar.report(judge_all=True, out=out)
        self.assertEqual(len(pairs), 1)
        self.assertIn("1 similar pair(s)", out.getvalue())


if __name__ == "__main__":
    unittest.main()
