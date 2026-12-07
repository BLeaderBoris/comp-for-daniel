"""Session 10 (phase 2): routing to owners, reviewer console, PDF, re-assessment.

Runs through backend.api.handler with the in-memory FakeScanTable and a scripted LLM (test_interview_api).
SES, S3 and the owner address map are patched; no AWS is called.
"""
import importlib.util
import json
import re
import unittest
from datetime import timedelta
from unittest import mock

from agent import config
from backend.interview import ledger, notify, pdf, review, router
from interview_fixtures import hr_copilot_agent, make_row, routed_row
from test_interview_api import DANA, OMER, ApiTestCase, answer_card, event
from backend import api as h

CHAMPION_HR = {"sub": "user-rina", "email": "rina@example.com", "name": "Rina Champion",
               "cognito:groups": "ai-reviewers", "custom:department": "HR"}
CHAMPION_FIN = {**CHAMPION_HR, "sub": "user-fin", "name": "Fin Champion", "custom:department": "Finance"}
COE = {"sub": "user-coe", "email": "coe@example.com", "name": "Cora CoE", "cognito:groups": "[ai-reviewers, ai-coe]"}
TOKEN_IN_LINK = re.compile(r"/interview/answer/(\S+)")


def public(method, *, body=None, params=None):
    ev = event(method, None, body=body, params=params)
    ev["resource"] = "/api-public"
    resp = h.handler(ev, None)
    return resp["statusCode"], json.loads(resp["body"])


class RoutingTestCase(ApiTestCase):
    def setUp(self):
        super().setUp()
        # POC: email is off (no INTERVIEW_SENDER_EMAIL). Anything that would be sent is recorded here.
        self.emails = []
        self._patch(notify, "send", side_effect=lambda to, subject, body: self.emails.append(
            {"to": to, "subject": subject, "body": body}) or bool(to))
        self._patch(notify, "app_url", return_value="https://app.example")

    def with_email(self):
        """Turn email on: a sender, and owner addresses in the pack."""
        self._patch(config, "INTERVIEW_SENDER_EMAIL", new="ai@corp.example")
        self._patch(router, "owner_email",
                    side_effect=lambda pack, role: None if role in (None, "champion") else f"{role}@corp.example")

    def seed(self, rows, claims=DANA, title="HR policy helper", department="HR"):
        """A started initiative with these ledger rows written (as if the employee had answered them)."""
        iid = self.start(claims)["initiative_id"]
        ledger.update_meta(iid, phase=2)   # the full assessment: as after the deep dive (phase 2)
        rows = {**rows, "ID1": make_row("ID1", title), "ID3": make_row("ID3", department)}
        ledger.upsert_rows(iid, list(rows.values()))
        return iid

    def submit(self, iid, claims=DANA):
        status, body = self.post(claims, action="interview_submit", initiative_id=iid)
        self.assertEqual(status, 200, body)
        self.assertTrue(body["done"])
        return body

    def token_for(self, iid, qid="SN4"):
        """The owner's link, copied from the review console (POC: no email)."""
        req = [r for r in router.list_requests(iid) if r["question_id"] == qid]
        self.assertEqual(len(req), 1, req)
        status, body = self.post(COE, action="review_request_link", initiative_id=iid,
                                 request_id=req[0]["request_id"])
        self.assertEqual(status, 200, body)
        self.assertTrue(body["path"].startswith("/interview/answer/"))
        return body["path"].rsplit("/", 1)[1]

    def meta(self, iid):
        return ledger.get_meta(iid)

    def review(self, claims, action, **body):
        return self.post(claims, action=action, **body)


# ── Router ───────────────────────────────────────────────────────────────────────────────────
class OwnerRequestTest(RoutingTestCase):
    def submitted_with_unsure_classification(self, *, for_review=False):
        sn4 = routed_row("SN4", "site_owner")
        if for_review:
            sn4["note"] = "for_review"
        iid = self.seed(hr_copilot_agent("private", sn4=sn4))
        final = self.submit(iid)
        return iid, final

    def test_submit_creates_one_question_for_the_site_owner_without_email(self):
        iid, _ = self.submitted_with_unsure_classification()
        self.assertEqual(self.emails, [])                      # POC: nothing is emailed
        reqs = router.list_requests(iid)
        sn4 = [r for r in reqs if r["question_id"] == "SN4"]
        self.assertEqual(len(sn4), 1)
        self.assertEqual((sn4[0]["status"], sn4[0]["owner_role"]), ("open", "site_owner"))
        self.assertFalse(sn4[0].get("emailed"))
        self.assertIsNone(sn4[0]["owner_email"])
        self.assertNotIn("token_hash", sn4[0])
        # The stored item has only the hash of the secret, never the link itself.
        raw = self.table.items[(iid, f"REQ#{sn4[0]['request_id']}")]
        self.assertNotIn(self.token_for(iid).split(".")[-1], json.dumps(raw, default=str))
        self.assertEqual(ledger.get_ledger(iid)["SN4"]["request_id"], sn4[0]["request_id"])
        # META is stamped for the review queue.
        meta = self.meta(iid)
        self.assertEqual(meta["department"], "HR")
        self.assertTrue(meta["submitted_at"])
        self.assertIn("submitted", [e["kind"] for e in meta["history"]])

    def test_champion_rows_get_no_request_and_dispatch_is_idempotent(self):
        iid, _ = self.submitted_with_unsure_classification()
        self.assertNotIn("champion", {r["owner_role"] for r in router.list_requests(iid)})
        before = len(router.list_requests(iid))
        k, pack = self.k, self.pack
        router.dispatch(iid, self.meta(iid), k, pack, ledger.get_ledger(iid))
        self.assertEqual(len(router.list_requests(iid)), before)

    def test_owner_page_and_answer_keep_or_raise_the_tier(self):
        iid, final = self.submitted_with_unsure_classification()
        self.assertEqual(final["result"]["tier"], 3)          # "not sure" counts as confidential for now
        token = self.token_for(iid)

        status, view = public("GET", params={"owner_request": token})
        self.assertEqual(status, 200, view)
        self.assertEqual(view["initiative_title"], "HR policy helper")
        self.assertIn("confidential", [o["value"] for o in view["question"]["options"]])
        self.assertNotIn("SN4", json.dumps(view))              # no question IDs on the owner's page

        status, body = public("POST", body={"action": "interview_owner_answer", "token": token,
                                            "value": "Confidential", "comment": "HR site, restricted group"})
        self.assertEqual(status, 200, body)
        row = ledger.get_ledger(iid)["SN4"]
        self.assertEqual((row["value"], row["status"], row["source"]), ("confidential", "confirmed", "other_person"))
        self.assertEqual(row["evidence"]["by"], "the SharePoint site owner")
        self.assertEqual(row["history"][-1]["status"], "routed")
        meta = self.meta(iid)
        self.assertEqual(meta["tier"], 3)
        self.assertFalse(meta["tier_provisional"])
        self.assertEqual(meta["result"]["explanation"], ["Tier 3 because it uses confidential information."])
        self.assertEqual(meta["history"][-1]["kind"], "owner_answer")
        self.assertEqual(self.emails, [])
        # The employee sees it on resume.
        _, resumed = self.get(DANA, interview=iid)
        self.assertIn("answered", resumed["turns"][-1]["text"])
        self.assertNotRegex(resumed["turns"][-1]["text"], r"\bSN4\b")

    def test_an_owner_answer_that_raises_the_tier(self):
        iid, final = self.submitted_with_unsure_classification(for_review=True)
        self.assertEqual(final["result"]["tier"], 1)           # a leftover for the review is not the worst case
        token = self.token_for(iid)
        status, _ = public("POST", body={"action": "interview_owner_answer", "token": token, "value": "restricted"})
        self.assertEqual(status, 200)
        meta = self.meta(iid)
        self.assertEqual(meta["tier"], 3)
        self.assertEqual(meta["result"]["tier"], 3)
        _, mine = self.get(DANA, interviews="mine")
        self.assertEqual(mine["items"][0]["holder"], "Central AI team (CoE)")

    def test_token_misuse(self):
        iid, _ = self.submitted_with_unsure_classification()
        token = self.token_for(iid)
        bad_secret = token[:-4] + ("AAAA" if not token.endswith("AAAA") else "BBBB")
        for bad in (bad_secret, "nonsense", "", token.replace(iid, "AIN-2026-ZZZZZZ")):
            status, body = public("POST", body={"action": "interview_owner_answer", "token": bad, "value": "public"})
            self.assertEqual(status, 403, (bad, body))
            status, _ = public("GET", params={"owner_request": bad or "x"})
            self.assertEqual(status, 403)
        status, body = public("POST", body={"action": "interview_owner_answer", "token": token, "value": "purple"})
        self.assertEqual(status, 400, body)                    # not one of the options
        status, _ = public("POST", body={"action": "interview_owner_answer", "token": token, "value": "public"})
        self.assertEqual(status, 200)
        status, body = public("POST", body={"action": "interview_owner_answer", "token": token, "value": "restricted"})
        self.assertEqual(status, 409, body)                    # used once only
        self.assertEqual(ledger.get_ledger(iid)["SN4"]["value"], "public")

    def test_an_answer_settled_meanwhile_closes_the_request(self):
        iid, _ = self.submitted_with_unsure_classification()
        token = self.token_for(iid)
        ledger.upsert_rows(iid, [make_row("SN4", "internal", source="card")])
        status, body = public("POST", body={"action": "interview_owner_answer", "token": token, "value": "public"})
        self.assertEqual(status, 409, body)
        self.assertEqual(ledger.get_ledger(iid)["SN4"]["value"], "internal")
        req = [r for r in router.list_requests(iid) if r["question_id"] == "SN4"][0]
        self.assertEqual(req["status"], "superseded")
        status, _ = public("GET", params={"owner_request": token})
        self.assertEqual(status, 409)

    def test_token_expiry(self):
        iid, _ = self.submitted_with_unsure_classification()
        token = self.token_for(iid)
        later = router._now_dt() + timedelta(days=config.INTERVIEW_REQUEST_DAYS, minutes=1)
        with mock.patch.object(router, "_now_dt", return_value=later):
            status, body = public("POST", body={"action": "interview_owner_answer", "token": token, "value": "public"})
        self.assertEqual(status, 410, body)
        status, _ = public("GET", params={"owner_request": token})
        self.assertEqual(status, 200)                          # still valid before expiry

    def test_copying_a_new_link_retires_the_old_one(self):
        iid, _ = self.submitted_with_unsure_classification()
        first = self.token_for(iid)
        second = self.token_for(iid)
        self.assertNotEqual(first, second)
        self.assertEqual(public("GET", params={"owner_request": first})[0], 403)
        self.assertEqual(public("GET", params={"owner_request": second})[0], 200)
        req = router.list_requests(iid)[0]
        status, _ = self.post(DANA, action="review_request_link", initiative_id=iid, request_id=req["request_id"])
        self.assertEqual(status, 403)                          # reviewers only
        status, _ = self.post(COE, action="review_request_link", initiative_id=iid, request_id="nope")
        self.assertEqual(status, 404)
        self.assertEqual(self.meta(iid)["history"][-1]["kind"], "link")

    def test_with_a_sender_configured_the_owner_and_employee_get_emails(self):
        self.with_email()
        iid, _ = self.submitted_with_unsure_classification()
        plain = self.k.questions["SN4"].plain
        mails = [m for m in self.emails if m["to"] == "site_owner@corp.example" and plain in m["body"]]
        self.assertEqual(len(mails), 1)
        token = TOKEN_IN_LINK.search(mails[0]["body"]).group(1)
        self.emails.clear()
        status, _ = public("POST", body={"action": "interview_owner_answer", "token": token, "value": "confidential"})
        self.assertEqual(status, 200)
        self.assertEqual([m["to"] for m in self.emails], ["dana@example.com"])
        self.assertIn("stays 3", self.emails[0]["body"])

    def test_public_resource_only_serves_owner_calls(self):
        status, _ = public("POST", body={"action": "interview_start"})
        self.assertEqual(status, 404)
        status, _ = public("POST", body={"action": "review_list"})
        self.assertEqual(status, 404)
        status, _ = public("GET", params={"interviews": "mine"})
        self.assertEqual(status, 404)
        status, _ = public("POST", body={"prompt": "deploy something"})
        self.assertEqual(status, 404)


# ── Reviewer console ─────────────────────────────────────────────────────────────────────────
class ReviewConsoleTest(RoutingTestCase):
    def submitted(self, **kw):
        iid = self.seed(hr_copilot_agent("shared_hr"), **kw)   # tier 2
        self.submit(iid)
        return iid

    def test_non_reviewer_gets_403(self):
        iid = self.submitted()
        for action, extra in (("review_list", {}), ("review_get", {"initiative_id": iid}),
                              ("review_decide", {"initiative_id": iid, "decision": "approve"}),
                              ("review_override_tier", {"initiative_id": iid, "tier": 3, "reason": "because"}),
                              ("review_ask", {"initiative_id": iid, "text": "why?"})):
            status, body = self.review(DANA, action, **extra)
            self.assertEqual(status, 403, (action, body))
        status, _ = self.post(None, action="review_list")
        self.assertEqual(status, 401)

    def test_queue_is_scoped_by_business_unit(self):
        iid = self.submitted()
        draft = self.start(OMER)["initiative_id"]
        _, hr = self.review(CHAMPION_HR, "review_list")
        self.assertEqual([i["initiative_id"] for i in hr["items"]], [iid])
        self.assertEqual(hr["items"][0]["owner_name"], "Dana Cohen")
        self.assertNotIn(draft, [i["initiative_id"] for i in hr["items"]])
        _, fin = self.review(CHAMPION_FIN, "review_list")
        self.assertEqual(fin["items"], [])
        status, _ = self.review(CHAMPION_FIN, "review_get", initiative_id=iid)
        self.assertEqual(status, 403)
        _, coe = self.review(COE, "review_list")
        self.assertEqual(coe["role"], "coe")
        self.assertIn(iid, [i["initiative_id"] for i in coe["items"]])
        status, _ = self.review(COE, "review_get", initiative_id=draft)
        self.assertEqual(status, 404)                          # drafts are not reviewable

    def test_profile_shows_evidence_and_history_and_marks_in_review(self):
        iid = self.start()["initiative_id"]
        self.post(DANA, action="interview_turn", initiative_id=iid,
                  message="Employees keep asking us the same questions about benefits and leave. "
                          "I want a bot that answers them from our policy documents.")
        ledger.upsert_rows(iid, [make_row("ID3", "HR")])
        self.submit(iid)
        status, detail = self.review(CHAMPION_HR, "review_get", initiative_id=iid)
        self.assertEqual(status, 200, detail)
        self.assertEqual(detail["status"], "in_review")
        rows = {r["question_id"]: r for r in detail["rows"]}
        self.assertEqual(rows["BP1"]["evidence"]["quote"], "Employees keep asking")
        self.assertTrue(rows["BP1"]["evidence"]["text"].startswith("“"))
        self.assertEqual(rows["ID2"]["evidence"]["text"], "From sign-in")
        self.assertIn("history", rows["ID1"])
        self.assertTrue(detail["turns"])
        self.assertTrue(detail["criteria"])
        _, mine = self.get(DANA, interviews="mine")
        self.assertEqual(mine["items"][0]["status"], "in_review")

    def test_override_requires_a_reason_and_is_logged(self):
        iid = self.submitted()
        for reason in (None, "", "   ", "ok"):
            status, body = self.review(CHAMPION_HR, "review_override_tier", initiative_id=iid, tier=3, reason=reason)
            self.assertEqual(status, 400, (reason, body))
        status, body = self.review(CHAMPION_HR, "review_override_tier", initiative_id=iid, tier=5, reason="too high")
        self.assertEqual(status, 400)
        self.assertNotIn("tier_override", self.meta(iid) or {})

        self.emails.clear()
        status, detail = self.review(CHAMPION_HR, "review_override_tier", initiative_id=iid, tier=3,
                                     reason="Payroll data will be added next quarter")
        self.assertEqual(status, 200, detail)
        meta = self.meta(iid)
        self.assertEqual((meta["tier"], meta["tier_computed"]), (3, 2))
        self.assertEqual(meta["tier_override"]["by"]["sub"], "user-rina")
        event_ = meta["history"][-1]
        self.assertEqual((event_["kind"], event_["from"], event_["to"]), ("tier_override", 2, 3))
        self.assertEqual(event_["by"], {"sub": "user-rina", "name": "Rina Champion", "email": "rina@example.com"})
        self.assertEqual(event_["reason"], "Payroll data will be added next quarter")
        self.assertEqual(detail["history"][-1]["kind"], "tier_override")
        # The employee's result follows the override, with the reason first.
        _, resumed = self.get(DANA, interview=iid)
        self.assertEqual(resumed["result"]["tier"], 3)
        self.assertEqual(resumed["result"]["decider"], "Central AI team (CoE)")
        self.assertIn("Payroll data", resumed["result"]["explanation"][0])
        self.assertEqual(self.emails, [])

    def test_only_the_coe_lowers_a_tier_3(self):
        iid = self.submitted()
        self.review(CHAMPION_HR, "review_override_tier", initiative_id=iid, tier=3, reason="Payroll data later")
        status, body = self.review(CHAMPION_HR, "review_override_tier", initiative_id=iid, tier=1,
                                   reason="Actually tiny scope")
        self.assertEqual(status, 403, body)
        status, _ = self.review(COE, "review_override_tier", initiative_id=iid, tier=1, reason="Actually tiny scope")
        self.assertEqual(status, 200)
        meta = self.meta(iid)
        self.assertEqual(meta["tier"], 1)
        self.assertEqual([e["kind"] for e in meta["history"]].count("tier_override"), 2)

    def test_decisions(self):
        iid = self.submitted()                                 # tier 2: the central AI team decides (policy C.2)
        status, body = self.review(COE, "review_decide", initiative_id=iid, decision="conditional")
        self.assertEqual(status, 400, body)                    # conditions required
        status, body = self.review(CHAMPION_HR, "review_decide", initiative_id=iid, decision="reject")
        self.assertEqual(status, 400, body)                    # a note is required to reject
        status, body = self.review(CHAMPION_HR, "review_decide", initiative_id=iid, decision="maybe")
        self.assertEqual(status, 400)
        self.emails.clear()
        status, detail = self.review(COE, "review_decide", initiative_id=iid, decision="conditional",
                                     conditions=["Only the HR policy site", "Review again before sharing wider"])
        self.assertEqual(status, 200, detail)
        self.assertEqual(detail["status"], "conditional")
        self.assertEqual(self.emails, [])
        status, _ = self.review(COE, "review_decide", initiative_id=iid, decision="approve")
        self.assertEqual(status, 200)
        _, mine = self.get(DANA, interviews="mine")
        self.assertEqual((mine["items"][0]["status"], mine["items"][0]["holder"]), ("approved", "You"))
        _, resumed = self.get(DANA, interview=iid)
        self.assertEqual(resumed["status"], "approved")
        self.assertEqual(resumed["review"]["by"], "Cora CoE")
        self.assertNotIn("email", json.dumps(resumed["review"]))
        kinds = [e["kind"] for e in self.meta(iid)["history"]]
        self.assertEqual(kinds.count("decision"), 2)

    # ── Governance policy C.2 / D.2: the Champion lets only tier 1 go ahead and refers the rest ──
    def test_a_champion_cannot_approve_tier_2_or_3(self):
        for step in ("shared_hr", "custom_connector"):
            with self.subTest(step=step):
                iid = self.seed(hr_copilot_agent(step))
                self.submit(iid)
                self.assertGreaterEqual(self.meta(iid)["tier"], 2)
                _, detail = self.review(CHAMPION_HR, "review_get", initiative_id=iid)
                self.assertFalse(detail["can_approve"])
                self.assertTrue(detail["champion_limit"])
                self.assertTrue(detail["can_refer"])
                for decision, extra in (("approve", {}), ("conditional", {"conditions": ["Only HR"]}),
                                        ("pilot", {})):
                    status, body = self.review(CHAMPION_HR, "review_decide", initiative_id=iid,
                                               decision=decision, **extra)
                    self.assertEqual(status, 403, (decision, body))
                self.assertNotIn(self.meta(iid)["status"], review.DECIDED_STATUSES)
                # The central AI team can.
                _, detail = self.review(COE, "review_get", initiative_id=iid)
                self.assertFalse(detail["champion_limit"])
                self.assertFalse(detail["can_refer"])            # the CoE refers to the Committee (later step)
                status, body = self.review(COE, "review_decide", initiative_id=iid, decision="approve")
                self.assertEqual(status, 200, body)

    def test_a_champion_approves_tier_1(self):
        iid = self.seed(hr_copilot_agent("private"))
        self.submit(iid)
        self.assertEqual(self.meta(iid)["tier"], 1)
        _, detail = self.review(CHAMPION_HR, "review_get", initiative_id=iid)
        self.assertFalse(detail["champion_limit"])
        status, body = self.review(CHAMPION_HR, "review_decide", initiative_id=iid, decision="approve")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["status"], "approved")

    def test_a_champion_approves_only_l1_and_l2(self):
        # Policy D.2: with the pack's risk levels (META `risk`), a Tier 1 at L3 or above goes to the AI CoE too.
        champion, coe = {"role": "champion"}, {"role": "coe"}
        tier1 = {"tier": 1, "tier_computed": 1}
        self.assertTrue(review.role_may_approve(champion, tier1))                      # no risk levels: tier decides
        self.assertTrue(review.role_may_approve(champion, {**tier1, "risk": {"level": "L2", "champion": True}}))
        regulated = {**tier1, "risk": {"level": "L5", "champion": False}}
        self.assertFalse(review.role_may_approve(champion, regulated))
        self.assertTrue(review.role_may_approve(coe, regulated))
        self.assertFalse(review.role_may_approve(champion, {"tier": 2, "risk": {"level": "L2", "champion": True}}))

    def test_a_champion_still_rejects_or_defers_in_the_bu(self):
        iid = self.submitted()
        status, body = self.review(CHAMPION_HR, "review_decide", initiative_id=iid, decision="defer",
                                   note="Not this quarter")
        self.assertEqual(status, 200, body)

    def test_refer_to_the_coe(self):
        iid = self.submitted()
        status, body = self.review(COE, "review_decide", initiative_id=iid, decision="refer")
        self.assertEqual(status, 403, body)                    # only a Champion refers to the CoE
        status, detail = self.review(CHAMPION_HR, "review_decide", initiative_id=iid, decision="refer",
                                     note="Shared with the whole department")
        self.assertEqual(status, 200, detail)
        self.assertEqual(detail["status"], "referred")
        self.assertIsNone(detail["review"])                    # not a final decision
        self.assertEqual(detail["referral"]["by"]["name"], "Rina Champion")
        self.assertFalse(detail["can_decide"])
        self.assertFalse(detail["can_refer"])
        meta = self.meta(iid)
        self.assertEqual(meta["history"][-1]["decision"], "refer")
        # Still open, in both queues; the Champion can't decide it any more, not even reject.
        for who in (COE, CHAMPION_HR):
            _, queue = self.review(who, "review_list", status="open")
            self.assertIn(iid, [i["initiative_id"] for i in queue["items"]])
        status, body = self.review(CHAMPION_HR, "review_decide", initiative_id=iid, decision="reject", note="No")
        self.assertEqual(status, 403, body)
        status, body = self.review(CHAMPION_HR, "review_decide", initiative_id=iid, decision="refer")
        self.assertEqual(status, 403, body)
        # A referral fixes the answers, like a decision.
        status, _ = self.post(DANA, action="interview_edit_answer", initiative_id=iid, question_id="US2")
        self.assertEqual(status, 409)
        # The central AI team decides.
        _, detail = self.review(COE, "review_get", initiative_id=iid)
        self.assertTrue(detail["can_decide"])
        status, detail = self.review(COE, "review_decide", initiative_id=iid, decision="approve")
        self.assertEqual(status, 200, detail)
        self.assertEqual(detail["status"], "approved")
        self.assertEqual(detail["referral"]["note"], "Shared with the whole department")

    def test_the_stage_follows_the_procedure(self):
        iid = self.submitted()
        _, detail = self.review(COE, "review_get", initiative_id=iid)
        self.assertEqual(detail["stage"], "champion")
        self.review(CHAMPION_HR, "review_decide", initiative_id=iid, decision="refer")
        _, detail = self.review(COE, "review_get", initiative_id=iid)
        self.assertEqual(detail["stage"], "coe")

    def test_a_coe_approval_records_the_decision_and_informs_the_champion(self):
        self.with_email()
        iid = self.submitted()
        self.review(CHAMPION_HR, "review_decide", initiative_id=iid, decision="refer")
        self.emails.clear()
        record = {"delivery_model": "champion_led", "scope": "HR team only", "next_stage": "design",
                  "review_date": "2027-06-30"}
        status, detail = self.review(COE, "review_decide", initiative_id=iid, decision="approve",
                                     note="Good value", record=record)
        self.assertEqual(status, 200, detail)
        rec = detail["review"]
        self.assertEqual((rec["body"], rec["delivery_model"], rec["scope"], rec["next_stage"], rec["review_date"]),
                         ("coe", "champion_led", "HR team only", "design", "2027-06-30"))
        self.assertIsNone(detail["steering"])                  # no IT or CoE resources: no prioritization
        self.assertEqual(detail["stage"], "decided")
        self.assertEqual(self.meta(iid)["history"][-1]["delivery_model"], "champion_led")
        # D.4: the Champion who referred it is informed too.
        self.assertIn(CHAMPION_HR["email"], [e["to"] for e in self.emails])
        for bad in ({"delivery_model": "outsourced"}, {"next_stage": "someday"}, {"review_date": "next year"}):
            status, body = self.review(COE, "review_decide", initiative_id=iid, decision="approve", record=bad)
            self.assertEqual(status, 400, (bad, body))

    def test_a_champion_approval_is_bu_led(self):
        iid = self.seed(hr_copilot_agent("private"))
        self.submit(iid)
        status, detail = self.review(CHAMPION_HR, "review_decide", initiative_id=iid, decision="approve",
                                     record={"delivery_model": "coe_led"})
        self.assertEqual(status, 200, detail)
        self.assertEqual(detail["review"]["delivery_model"], "bu_led")   # D.2: "proceed within the BU"
        self.assertEqual(detail["review"]["body"], "champion")

    def test_a_limited_pilot_needs_its_terms_and_is_coe_only(self):
        iid = self.submitted()
        terms = {"scope": "Benefits FAQ", "duration": "6 weeks", "users": "10 HR partners",
                 "data_boundary": "Public HR policies only", "success_criteria": "80% answered without a ticket"}
        status, body = self.review(CHAMPION_HR, "review_decide", initiative_id=iid, decision="limited_pilot",
                                   record={"pilot": terms})
        self.assertEqual(status, 403, body)
        status, body = self.review(COE, "review_decide", initiative_id=iid, decision="limited_pilot",
                                   record={"pilot": {**terms, "data_boundary": ""}})
        self.assertEqual(status, 400, body)
        status, detail = self.review(COE, "review_decide", initiative_id=iid, decision="limited_pilot",
                                     record={"pilot": terms})
        self.assertEqual(status, 200, detail)
        self.assertEqual(detail["status"], "pilot_approved")
        self.assertEqual(detail["review"]["pilot"], terms)
        # A pilot approval can be marked as building; the terms stay on the record.
        status, detail = self.review(COE, "review_decide", initiative_id=iid, decision="pilot")
        self.assertEqual(status, 200, detail)
        self.assertEqual(detail["review"]["pilot"], terms)

    def test_the_coe_records_the_committee(self):
        iid = self.submitted()
        status, body = self.review(CHAMPION_HR, "review_decide", initiative_id=iid, decision="to_committee")
        self.assertEqual(status, 403, body)
        status, detail = self.review(COE, "review_decide", initiative_id=iid, decision="to_committee",
                                     note="Cross-BU and a new platform")
        self.assertEqual(status, 200, detail)
        self.assertEqual((detail["status"], detail["stage"]), ("committee", "committee"))
        self.assertFalse(detail["can_committee"])
        _, queue = self.review(COE, "review_list", status="open")
        self.assertIn(iid, [i["initiative_id"] for i in queue["items"]])
        # At the Committee: only its outcomes, with the meeting date and the rationale; the Champion can't decide.
        status, body = self.review(COE, "review_decide", initiative_id=iid, decision="deep_dive")
        self.assertEqual(status, 409, body)
        status, body = self.review(CHAMPION_HR, "review_decide", initiative_id=iid, decision="reject", note="No")
        self.assertEqual(status, 403, body)
        status, body = self.review(COE, "review_decide", initiative_id=iid, decision="approve", note="Strategic")
        self.assertEqual(status, 400, body)                    # no meeting date
        status, body = self.review(COE, "review_decide", initiative_id=iid, decision="approve",
                                   record={"meeting_date": "2026-12-10"})
        self.assertEqual(status, 400, body)                    # no rationale
        # Request changes: back to the CoE.
        status, detail = self.review(COE, "review_decide", initiative_id=iid, decision="committee_changes",
                                     note="Show the cost forecast", record={"meeting_date": "2026-12-10"})
        self.assertEqual(status, 200, detail)
        self.assertEqual((detail["status"], detail["stage"]), ("referred", "coe"))
        self.assertEqual(detail["committee"]["returned_note"], "Show the cost forecast")
        # Back to the Committee, which approves with CoE-led delivery: the Steering Committee prioritizes it.
        self.review(COE, "review_decide", initiative_id=iid, decision="to_committee")
        status, detail = self.review(COE, "review_decide", initiative_id=iid, decision="approve",
                                     note="Strategic fit", record={"meeting_date": "2027-01-14",
                                                                   "delivery_model": "coe_led"})
        self.assertEqual(status, 200, detail)
        self.assertEqual((detail["review"]["body"], detail["review"]["meeting_date"]), ("committee", "2027-01-14"))
        self.assertEqual(detail["steering"]["status"], "waiting")
        self.assertEqual(detail["stage"], "steering")

    def test_steering_prioritizes_before_building(self):
        iid = self.submitted()
        status, detail = self.review(COE, "review_decide", initiative_id=iid, decision="approve",
                                     record={"delivery_model": "bu_led", "needs_resources": True})
        self.assertEqual(status, 200, detail)
        self.assertEqual(detail["steering"]["status"], "waiting")
        self.assertTrue(detail["can_prioritize"])
        status, body = self.review(COE, "review_decide", initiative_id=iid, decision="pilot")
        self.assertEqual(status, 409, body)                    # B.4: prioritized before Design
        status, body = self.review(CHAMPION_HR, "review_prioritize", initiative_id=iid, priority="high")
        self.assertEqual(status, 403, body)
        status, body = self.review(COE, "review_prioritize", initiative_id=iid, priority="urgent")
        self.assertEqual(status, 400, body)
        status, detail = self.review(COE, "review_prioritize", initiative_id=iid, priority="high",
                                     quarter="2027-Q1")
        self.assertEqual(status, 200, detail)
        self.assertEqual((detail["steering"]["status"], detail["steering"]["priority"]), ("prioritized", "high"))
        self.assertEqual(detail["stage"], "decided")
        status, detail = self.review(COE, "review_decide", initiative_id=iid, decision="pilot")
        self.assertEqual(status, 200, detail)

    def test_a_champion_can_only_raise_the_level(self):
        iid = self.submitted()                                 # tier 2
        status, body = self.review(CHAMPION_HR, "review_override_tier", initiative_id=iid, tier=1,
                                   reason="Small scope really")
        self.assertEqual(status, 403, body)
        status, body = self.review(CHAMPION_HR, "review_override_tier", initiative_id=iid, tier=3,
                                   reason="It reads confidential HR files")
        self.assertEqual(status, 200, body)
        self.assertEqual(self.meta(iid)["tier"], 3)

    def test_ask_and_reply(self):
        iid = self.submitted()
        status, body = self.post(DANA, action="interview_reply", initiative_id=iid, message="hi")
        self.assertEqual(status, 409, body)                    # nothing asked yet
        self.emails.clear()
        status, _ = self.review(CHAMPION_HR, "review_ask", initiative_id=iid, text="Which SharePoint site exactly?")
        self.assertEqual(status, 200)
        _, resumed = self.get(DANA, interview=iid)
        self.assertEqual(resumed["pending_question"]["text"], "Which SharePoint site exactly?")
        self.assertEqual(resumed["pending_question"]["by"], "Rina Champion")
        self.assertIn("Which SharePoint site exactly?", resumed["turns"][-1]["text"])
        self.assertEqual(resumed["status"], "in_review")
        status, _ = self.post(OMER, action="interview_reply", initiative_id=iid, message="mine")
        self.assertEqual(status, 403)
        status, body = self.post(DANA, action="interview_reply", initiative_id=iid, message="The HR Policies site.")
        self.assertEqual(status, 200, body)
        self.assertIsNone(body["pending_question"])
        self.assertEqual(body["turns"][-1], {"role": "user", "text": "The HR Policies site."})
        self.assertEqual(self.emails, [])
        self.assertEqual(self.meta(iid)["history"][-1]["kind"], "reply")

    def test_declaration(self):
        draft = self.start()["initiative_id"]
        status, body = self.post(DANA, action="interview_declare", initiative_id=draft)
        self.assertEqual(status, 409, body)                    # only after submit
        iid = self.submitted()
        _, resumed = self.get(DANA, interview=iid)
        self.assertIsNone(resumed["declared_at"])
        status, _ = self.post(OMER, action="interview_declare", initiative_id=iid)
        self.assertEqual(status, 403)
        status, body = self.post(DANA, action="interview_declare", initiative_id=iid)
        self.assertEqual(status, 200, body)
        first = body["declared_at"]
        self.assertTrue(first)
        _, again = self.post(DANA, action="interview_declare", initiative_id=iid)
        self.assertEqual(again["declared_at"], first)          # idempotent
        self.assertEqual([e["kind"] for e in self.meta(iid)["history"]].count("declaration"), 1)
        _, detail = self.review(CHAMPION_HR, "review_get", initiative_id=iid)
        self.assertEqual(detail["declaration"]["by"]["name"], "Dana Cohen")
        self.assertIn("flags", detail)


# ── Continue: answer the leftovers ───────────────────────────────────────────────────────────
# ── Specialist sign-offs (policy sections 3 and 7) ───────────────────────────────────────────
class SignoffTest(RoutingTestCase):
    def submitted(self):
        """A Cognyte initiative at L3 (sensitive): IT Apps and IT Security must sign off."""
        iid = self.seed(hr_copilot_agent("shared_hr"))
        ledger.update_meta(iid, policy_pack="cognyte")
        self.submit(iid)
        ledger.update_meta(iid, risk={"level": "L3", "tier": 2, "champion": False,
                                      "approvals": ["coe", "it_apps", "it_security", "committee"]})
        return iid

    def signoff(self, iid, op, approver, claims=COE, **kw):
        return self.review(claims, "review_signoff", initiative_id=iid, op=op, approver=approver, **kw)

    def link(self, iid, approver):
        status, detail = self.signoff(iid, "request", approver)
        self.assertEqual(status, 200, detail)
        self.assertEqual(detail["signoff_link"]["approver"], approver)
        return detail["signoff_link"]["path"].rsplit("/", 1)[1]

    def test_the_risk_level_names_the_sign_offs_and_an_approval_waits_for_them(self):
        self.with_email()
        iid = self.submitted()
        _, detail = self.review(COE, "review_get", initiative_id=iid)
        self.assertEqual([(x["approver"], x["required"], x["status"]) for x in detail["signoffs"]],
                         [("it_apps", True, "not_requested"), ("it_security", True, "not_requested")])
        self.assertIn("privacy", [o["approver"] for o in detail["signoff_options"]])
        self.assertTrue(detail["can_signoff"])
        status, body = self.signoff(iid, "request", "it_apps", claims=CHAMPION_HR)
        self.assertEqual(status, 403, body)                    # the CoE involves the specialists
        _, champ = self.review(CHAMPION_HR, "review_get", initiative_id=iid)
        self.assertFalse(champ["can_signoff"])
        self.assertEqual(champ["signoff_options"], [])

        token = self.link(iid, "it_apps")
        mail = [m for m in self.emails if m["to"] == "it_apps@corp.example"]
        self.assertEqual(len(mail), 1)
        self.assertIn("IT Apps sign-off", mail[0]["body"])
        _, detail = self.review(COE, "review_get", initiative_id=iid)
        self.assertEqual(detail["signoffs"][0]["status"], "requested")
        self.assertNotIn("signoff", [r.get("kind") for r in detail["requests"]])   # not an owner's question
        # The specialist's page: what it is, the risk level, the answers. Not a question.
        status, view = public("GET", params={"owner_request": token})
        self.assertEqual(status, 200, view)
        self.assertEqual((view["kind"], view["specialist"]), ("signoff", "IT Apps"))
        self.assertEqual(view["requested_by"], "Cora CoE")
        self.assertTrue(view["sections"])
        status, body = public("POST", body={"action": "interview_owner_answer", "token": token, "value": "x"})
        self.assertEqual(status, 400, body)

        # The CoE approves: conditional until both sign-offs are in, and it can't be built yet.
        self.emails.clear()
        status, detail = self.review(COE, "review_decide", initiative_id=iid, decision="approve")
        self.assertEqual(status, 200, detail)
        self.assertEqual((detail["status"], detail["review"]["decision"]), ("conditional", "approve"))
        self.assertEqual(detail["review"]["pending_signoffs"], ["it_apps", "it_security"])
        self.assertIn("Sign-off from IT Security", self.emails[0]["body"])
        status, body = self.review(COE, "review_decide", initiative_id=iid, decision="pilot")
        self.assertEqual(status, 409, body)

        status, body = public("POST", body={"action": "interview_signoff", "token": token, "outcome": "maybe"})
        self.assertEqual(status, 400, body)
        status, body = public("POST", body={"action": "interview_signoff", "token": token, "outcome": "approved",
                                            "name": "Ian IT Apps"})
        self.assertEqual(status, 200, body)
        status, body = public("POST", body={"action": "interview_signoff", "token": token, "outcome": "rejected",
                                            "note": "changed my mind"})
        self.assertEqual(status, 409, body)                    # one answer per link
        meta = self.meta(iid)
        self.assertEqual(meta["signoffs"]["it_apps"]["by"]["name"], "Ian IT Apps")
        self.assertEqual((meta["status"], meta["review"]["pending_signoffs"]), ("conditional", ["it_security"]))

        # IT Security signed off in ServiceNow: the CoE records it, with where it came from. Then it is approved.
        status, body = self.signoff(iid, "record", "it_security", outcome="approved")
        self.assertEqual(status, 400, body)
        self.emails.clear()
        status, detail = self.signoff(iid, "record", "it_security", outcome="approved",
                                      note="ServiceNow RITM0012345, Sam Security")
        self.assertEqual(status, 200, detail)
        self.assertEqual((detail["status"], detail["review"]["pending_signoffs"]), ("approved", []))
        self.assertEqual(detail["signoffs"][1]["via"], "recorded")
        self.assertIn("was approved", self.emails[0]["body"])
        self.assertEqual(self.meta(iid)["history"][-1]["kind"], "signoff")
        status, detail = self.review(COE, "review_decide", initiative_id=iid, decision="pilot")
        self.assertEqual(status, 200, detail)

    def test_conditions_from_a_specialist_keep_it_conditional(self):
        iid = self.submitted()
        self.review(COE, "review_decide", initiative_id=iid, decision="approve")
        token = self.link(iid, "it_apps")
        status, body = public("POST", body={"action": "interview_signoff", "token": token, "outcome": "conditional"})
        self.assertEqual(status, 400, body)                    # conditions are required
        status, body = public("POST", body={"action": "interview_signoff", "token": token, "outcome": "conditional",
                                            "conditions": ["At most 10 queries a minute"]})
        self.assertEqual(status, 200, body)
        status, detail = self.signoff(iid, "record", "it_security", outcome="approved", note="Email from Sam, 2 Dec")
        self.assertEqual(status, 200, detail)
        self.assertEqual(detail["status"], "conditional")
        self.assertEqual(detail["review"]["conditions"], ["IT Apps: At most 10 queries a minute"])
        self.assertEqual(detail["review"]["pending_signoffs"], [])

    def test_a_rejection_blocks_the_approval_until_asked_again(self):
        iid = self.submitted()
        token = self.link(iid, "it_security")
        status, body = public("POST", body={"action": "interview_signoff", "token": token, "outcome": "rejected"})
        self.assertEqual(status, 400, body)                    # a reason is required
        status, body = public("POST", body={"action": "interview_signoff", "token": token, "outcome": "rejected",
                                            "note": "Hardcoded credentials in the flow"})
        self.assertEqual(status, 200, body)
        status, body = self.review(COE, "review_decide", initiative_id=iid, decision="approve")
        self.assertEqual(status, 409, body)
        self.assertIn("IT Security", body["error"])
        # Fixed: the CoE asks again. A newer link retires the previous one.
        first = self.link(iid, "it_security")
        second = self.link(iid, "it_security")
        self.assertEqual(public("GET", params={"owner_request": first})[0], 409)
        self.assertEqual(public("GET", params={"owner_request": second})[0], 200)
        status, body = self.review(COE, "review_decide", initiative_id=iid, decision="approve")
        self.assertEqual(status, 200, body)

    def test_the_coe_adds_and_removes_optional_specialists(self):
        iid = self.submitted()
        status, body = self.signoff(iid, "add", "cfo")
        self.assertEqual(status, 400, body)
        status, body = self.signoff(iid, "add", "it_apps")
        self.assertEqual(status, 409, body)                    # already on the list
        status, detail = self.signoff(iid, "add", "legal")
        self.assertEqual(status, 200, detail)
        self.assertEqual([(x["approver"], x["required"]) for x in detail["signoffs"]][-1], ("legal", False))
        self.assertNotIn("legal", [o["approver"] for o in detail["signoff_options"]])
        status, body = self.signoff(iid, "remove", "it_apps")
        self.assertEqual(status, 409, body)                    # mandatory for the risk level
        status, detail = self.signoff(iid, "remove", "legal")
        self.assertEqual(status, 200, detail)
        self.assertNotIn("legal", [x["approver"] for x in detail["signoffs"]])
        status, body = self.signoff(iid, "sign", "legal")
        self.assertEqual(status, 400, body)

    def test_a_pack_without_risk_levels_has_no_sign_offs(self):
        iid = self.seed(hr_copilot_agent("shared_hr"))
        self.submit(iid)
        _, detail = self.review(COE, "review_get", initiative_id=iid)
        self.assertEqual((detail["signoffs"], detail["signoff_options"]), ([], []))
        status, detail = self.review(COE, "review_decide", initiative_id=iid, decision="approve")
        self.assertEqual((status, detail["status"]), (200, "approved"))


class ContinueTest(RoutingTestCase):
    def answer_round(self, body, iid):
        """Answer every card or plain question until the round finishes."""
        for _ in range(40):
            if body["done"]:
                return body
            card = body["card"]
            if card:
                status, body = self.post(DANA, action="interview_card_answer", initiative_id=iid,
                                         card_id=card["card_id"], answers=answer_card(self.k, card))
            else:
                status, body = self.post(DANA, action="interview_turn", initiative_id=iid, message="Here's my answer")
            self.assertEqual(status, 200, body)
        self.fail("the round never finished")

    def test_continue_answers_every_leftover(self):
        draft = self.start()["initiative_id"]
        status, _ = self.post(DANA, action="interview_continue", initiative_id=draft)
        self.assertEqual(status, 409)                                  # still a draft: just keep answering
        iid = self.seed(hr_copilot_agent("shared_hr"))
        first = self.submit(iid)                                       # submitted early: leftovers go to the review
        self.assertGreater(first["leftovers"], 0)
        owner_routed = {q for q, r in ledger.get_ledger(iid).items()
                        if r.get("status") == "routed" and r.get("routed_to") not in (None, "champion")}

        status, _ = self.post(OMER, action="interview_continue", initiative_id=iid)
        self.assertEqual(status, 403)
        left = first["leftovers"]
        for _ in range(6):
            status, body = self.post(DANA, action="interview_continue", initiative_id=iid)
            self.assertEqual(status, 200, body)
            self.assertFalse(body["done"])
            self.assertEqual(self.meta(iid)["status"], "draft")
            done = self.answer_round(body, iid)
            self.assertLess(done["leftovers"], left)                   # every round answers something
            left = done["leftovers"]
            if not left:
                break
        self.assertEqual(left, 0)
        self.assertEqual(self.meta(iid)["status"], "submitted")
        rows = ledger.get_ledger(iid)
        for q in owner_routed:                                         # real owners keep their questions
            self.assertEqual(rows[q]["status"], "routed", q)
        self.assertIn("continue", [e["kind"] for e in self.meta(iid)["history"]])
        status, _ = self.post(DANA, action="interview_continue", initiative_id=iid)
        self.assertEqual(status, 409)                                  # nothing left

    def test_a_continue_round_asks_ten_at_most(self):
        # Owner decision 2026-11-30: like the deep dive, one Continue round asks at most 10 times, confirm cards
        # and double-checks included; what is still open stays a leftover for the next round.
        iid = self.seed(hr_copilot_agent("custom_connector"))
        first = self.submit(iid)
        self.assertGreater(first["leftovers"], 10)
        status, body = self.post(DANA, action="interview_continue", initiative_id=iid)
        self.assertEqual(status, 200, body)
        asks = 0
        for _ in range(40):
            if body["done"]:
                break
            asks += 1
            card = body["card"]
            if card:
                status, body = self.post(DANA, action="interview_card_answer", initiative_id=iid,
                                         card_id=card["card_id"], answers=answer_card(self.k, card))
            else:
                status, body = self.post(DANA, action="interview_turn", initiative_id=iid, message="Here's my answer")
            self.assertEqual(status, 200, body)
        self.assertTrue(body["done"])
        self.assertLessEqual(asks, review.CONTINUE_BUDGET)
        self.assertEqual(review.CONTINUE_BUDGET, 10)

    def test_no_continue_after_a_decision(self):
        iid = self.seed(hr_copilot_agent("shared_hr"))
        self.submit(iid)
        status, _ = self.review(COE, "review_decide", initiative_id=iid, decision="approve")
        self.assertEqual(status, 200)
        _, resumed = self.get(DANA, interview=iid)
        self.assertEqual(resumed["leftovers"], 0)
        status, _ = self.post(DANA, action="interview_continue", initiative_id=iid)
        self.assertEqual(status, 409)

# ── Re-assessment ────────────────────────────────────────────────────────────────────────────
class ReassessTest(RoutingTestCase):
    def test_sharing_wider_reopens_only_scope_questions(self):
        iid = self.seed(hr_copilot_agent("private"))
        final = self.submit(iid)
        self.assertEqual(final["result"]["tier"], 1)
        status, body = self.post(DANA, action="interview_reassess", initiative_id=iid, changes=["sharing"])
        self.assertEqual(status, 200, body)
        self.assertFalse(body["done"])
        self.assertNotIn("tier", json.dumps({k: v for k, v in body.items() if k != "summary"}).lower())
        rows = ledger.get_ledger(iid)
        self.assertEqual(rows["US1"]["status"], "needs_confirmation")
        self.assertEqual(rows["US1"]["value"], ["me"])
        self.assertEqual(rows["DS1"]["status"], "confirmed")    # not a scope question
        meta = self.meta(iid)
        self.assertEqual(meta["status"], "draft")
        self.assertEqual(meta["history"][-1]["kind"], "reassess")
        self.assertIn("US1", meta["history"][-1]["reopened"])

        # The employee widens the audience on the card(s); the tier is recomputed when it finishes.
        for _ in range(12):
            if body["done"]:
                break
            card = body["card"]
            if card:
                answers = answer_card(self.k, card)
                if card["type"] == "confirm":
                    answers = {q: (["department"] if q == "US1" else "specific_people" if q in ("ST6", "CP5") else v)
                               for q, v in answers.items()}
                status, body = self.post(DANA, action="interview_card_answer", initiative_id=iid,
                                         card_id=card["card_id"], answers=answers)
            else:
                status, body = self.post(DANA, action="interview_turn", initiative_id=iid, message="Here's my answer")
            self.assertEqual(status, 200, body)
        if not body["done"]:
            body = self.submit(iid)
        self.assertEqual(body["result"]["tier"], 2)
        self.assertEqual(self.meta(iid)["status"], "submitted")

    def test_reassess_rules(self):
        iid = self.seed(hr_copilot_agent("private"))
        status, _ = self.post(DANA, action="interview_reassess", initiative_id=iid, changes=["sharing"])
        self.assertEqual(status, 409)                          # still a draft
        self.submit(iid)
        for bad in ([], ["teleport"], None):
            status, _ = self.post(DANA, action="interview_reassess", initiative_id=iid, changes=bad)
            self.assertEqual(status, 400, bad)
        status, _ = self.post(OMER, action="interview_reassess", initiative_id=iid, changes=["sharing"])
        self.assertEqual(status, 403)

    def test_reassess_clears_the_override_into_history(self):
        iid = self.seed(hr_copilot_agent("shared_hr"))
        self.submit(iid)
        self.review(COE, "review_override_tier", initiative_id=iid, tier=3, reason="Watch this one closely")
        status, _ = self.post(DANA, action="interview_reassess", initiative_id=iid, changes=["connector"])
        self.assertEqual(status, 200)
        meta = self.meta(iid)
        self.assertIsNone(meta["tier_override"])
        self.assertEqual(meta["history"][-1]["dropped_override"]["tier"], 3)


class EmployeeRoundTest(ContinueTest):
    """While the employee answers again after a submit, reviewers still see it, read-only."""

    def test_reassess_shows_as_reopened_to_reviewers(self):
        iid = self.seed(hr_copilot_agent("private"))
        self.submit(iid)
        status, _ = self.post(DANA, action="interview_reassess", initiative_id=iid, changes=["sharing"])
        self.assertEqual(status, 200)
        status, detail = self.review(COE, "review_get", initiative_id=iid)
        self.assertEqual(status, 200, detail)
        self.assertEqual(detail["status"], "reopened")
        _, listing = self.review(COE, "review_list", status="open")
        [item] = [i for i in listing["items"] if i["initiative_id"] == iid]
        self.assertEqual(item["status"], "reopened")
        self.assertTrue(item["waiting_for_employee"])
        for action, extra in (("review_decide", {"decision": "approve"}),
                              ("review_override_tier", {"tier": 3, "reason": "Watch this one"}),
                              ("review_ask", {"text": "Who maintains it?"})):
            status, body = self.review(COE, action, initiative_id=iid, **extra)
            self.assertEqual(status, 409, (action, body))

    def test_override_survives_a_continue_round(self):
        iid = self.seed(hr_copilot_agent("shared_hr"))
        first = self.submit(iid)
        self.assertGreater(first["leftovers"], 0)
        status, _ = self.review(COE, "review_override_tier", initiative_id=iid, tier=3, reason="Watch this one closely")
        self.assertEqual(status, 200)
        status, body = self.post(DANA, action="interview_continue", initiative_id=iid)
        self.assertEqual(status, 200, body)
        self.answer_round(body, iid)
        meta = self.meta(iid)
        self.assertEqual(meta["tier_override"]["tier"], 3)
        self.assertEqual((meta["tier"], meta["result"]["tier"]), (3, 3))

    def test_phase1_owner_answer_keeps_the_idea_result(self):
        iid = self.seed(hr_copilot_agent("private", sn4=routed_row("SN4", "site_owner")))
        ledger.update_meta(iid, phase=1)
        self.submit(iid)
        meta = self.meta(iid)
        self.assertEqual(meta["status"], "idea_submitted")
        self.assertEqual(meta["result"]["phase"], 1)
        _, mine = self.get(DANA, interviews="mine")
        self.assertEqual(mine["items"][0]["holder"], "your AI champion")
        self.assertEqual(mine["items"][0]["phase"], 1)
        reqs = [r for r in router.list_requests(iid) if r["question_id"] == "SN4"]
        if not reqs:
            self.skipTest("phase 1 sent no owner question for SN4")
        status, _ = public("POST", body={"action": "interview_owner_answer", "token": self.token_for(iid),
                                         "value": "Confidential"})
        self.assertEqual(status, 200)
        meta = self.meta(iid)
        self.assertEqual(meta["result"]["phase"], 1)
        self.assertIn("deep_dive", meta["result"])
        self.assertEqual(meta["result_he"]["phase"], 1)
        self.assertFalse(any("review level" in e["body"] for e in self.emails))


class ReviewPolicyTest(RoutingTestCase):
    def idea(self, rows):
        """A phase-1 idea waiting for a reviewer."""
        iid = self.seed(rows)
        ledger.update_meta(iid, phase=1)
        self.submit(iid)
        self.assertEqual(self.meta(iid)["status"], "idea_submitted")
        return iid

    def test_the_idea_declaration_does_not_carry_into_the_deep_dive(self):
        iid = self.idea(hr_copilot_agent("shared_hr"))
        status, body = self.post(DANA, action="interview_declare", initiative_id=iid)
        self.assertEqual(status, 200, body)
        self.assertTrue(body["declared_at"])
        status, body = self.review(CHAMPION_HR, "review_decide", initiative_id=iid, decision="deep_dive")
        self.assertEqual(status, 200, body)
        self.assertIsNone(self.meta(iid).get("declaration"))
        status, body = self.post(DANA, action="interview_declare", initiative_id=iid)
        self.assertEqual(status, 409)                                    # still a draft: submit first
        self.assertEqual([e["kind"] for e in self.meta(iid)["history"]].count("declaration"), 1)  # history kept

    def test_a_champion_cant_skip_the_deep_dive_by_lowering_the_level(self):
        iid = self.idea(hr_copilot_agent("shared_hr"))
        tier = self.meta(iid)["tier"]
        if tier is None or tier < 2:
            self.skipTest(f"this idea computes as level {tier}; it needs no deep dive anyway")
        # Policy section 4: only the central AI team lowers a level.
        status, body = self.review(CHAMPION_HR, "review_override_tier", initiative_id=iid, tier=1,
                                   reason="Small scope really")
        self.assertEqual(status, 403, body)
        self.post(DANA, action="interview_declare", initiative_id=iid)
        status, detail = self.review(CHAMPION_HR, "review_get", initiative_id=iid)
        self.assertFalse(detail["can_approve"])
        # The central AI team's change does count.
        status, _ = self.review(COE, "review_override_tier", initiative_id=iid, tier=1, reason="Tiny scope, CoE")
        self.assertEqual(status, 200)
        _, detail = self.review(COE, "review_get", initiative_id=iid)
        self.assertTrue(detail["can_approve"])

    def test_same_level_is_not_a_change(self):
        iid = self.seed(hr_copilot_agent("shared_hr"))
        self.submit(iid)
        tier = self.meta(iid)["tier"]
        status, body = self.review(COE, "review_override_tier", initiative_id=iid, tier=tier, reason="Same again")
        self.assertEqual(status, 400, body)
        self.assertIsNone(self.meta(iid).get("tier_override"))

    def test_mark_as_building_only_after_approval(self):
        iid = self.seed(hr_copilot_agent("shared_hr"))
        self.submit(iid)
        status, _ = self.review(COE, "review_decide", initiative_id=iid, decision="pilot")
        self.assertEqual(status, 409)
        status, _ = self.review(COE, "review_decide", initiative_id=iid, decision="conditional",
                                conditions=["Only the HR site"])
        self.assertEqual(status, 200)
        status, detail = self.review(COE, "review_decide", initiative_id=iid, decision="pilot")
        self.assertEqual(status, 200, detail)
        self.assertEqual(detail["status"], "pilot")
        self.assertEqual(detail["review"]["conditions"], ["Only the HR site"])
        _, listing = self.review(COE, "review_list", status="decided")
        self.assertIn(iid, [i["initiative_id"] for i in listing["items"]])

    def test_decisions_wait_for_the_employees_confirmation(self):
        # Until the employee clicks "I confirm" they may still change answers, so nothing is decided yet, not even
        # the deep dive. "Mark as building" follows an approval, so the gate doesn't apply to it.
        idea = self.idea(hr_copilot_agent("shared_hr"))
        _, detail = self.review(COE, "review_get", initiative_id=idea)
        self.assertTrue(detail["awaiting_declaration"])
        self.assertFalse(detail["can_deep_dive"])
        status, body = self.post(COE, auto_declare=False, action="review_decide", initiative_id=idea,
                                 decision="deep_dive")
        self.assertEqual(status, 409, body)
        self.assertIn("confirmed", body["error"])

        iid = self.seed(hr_copilot_agent("shared_hr"))
        self.submit(iid)
        for decision in ("approve", "reject", "defer"):
            status, body = self.post(COE, auto_declare=False, action="review_decide", initiative_id=iid,
                                     decision=decision, note="A note for the employee")
            self.assertEqual(status, 409, (decision, body))
        status, body = self.post(COE, auto_declare=False, action="review_decide", initiative_id=iid, decision="pilot")
        self.assertEqual(status, 409, body)
        self.assertIn("approved", body["error"])                 # the approval rule, not the declaration gate
        self.assertIsNone(self.meta(iid).get("review"))

        self.post(DANA, action="interview_declare", initiative_id=iid)
        _, detail = self.review(COE, "review_get", initiative_id=iid)
        self.assertFalse(detail["awaiting_declaration"])
        status, body = self.post(COE, auto_declare=False, action="review_decide", initiative_id=iid, decision="approve")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["status"], "approved")

    def classified(self, platform):
        """A confirmed phase-1 idea whose platform recommendation is done."""
        iid = self.idea(hr_copilot_agent("shared_hr"))
        ledger.update_meta(iid, classification={
            "status": "done", "at": "2026-11-17T10:00:00Z", "by": None, "error": None,
            "result": {"recommended_platform": platform, "platform_option": "Copilot Studio agent",
                       "confidence": "high", "summary": "Fits.", "aws_services": []}})
        self.post(DANA, action="interview_declare", initiative_id=iid)
        return iid

    def test_a_copilot_idea_is_approved_without_a_deep_dive(self):
        iid = self.classified("COPILOT_AGENT")
        _, detail = self.review(COE, "review_get", initiative_id=iid)
        self.assertEqual(detail["phase"], 1)
        self.assertTrue(detail["can_approve"])
        self.assertFalse(detail["can_deep_dive"])
        self.assertEqual(detail["classification"]["result"]["recommended_platform"], "COPILOT_AGENT")
        status, body = self.review(COE, "review_decide", initiative_id=iid, decision="approve")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["status"], "approved")

    def test_power_platform_and_aws_ideas_need_the_deep_dive(self):
        for platform in ("POWER_PLATFORM", "AWS_CUSTOM_APP"):
            iid = self.classified(platform)
            _, detail = self.review(COE, "review_get", initiative_id=iid)
            self.assertFalse(detail["can_approve"], platform)
            self.assertTrue(detail["can_deep_dive"], platform)
            status, body = self.review(COE, "review_decide", initiative_id=iid, decision="approve")
            self.assertEqual(status, 409, (platform, body))
            status, body = self.review(COE, "review_decide", initiative_id=iid, decision="deep_dive")
            self.assertEqual(status, 200, (platform, body))

    def test_out_of_scope_sits_with_the_decided(self):
        from backend.interview import review as rv
        self.assertEqual(rv._status_group("out_of_scope"), "decided")


# ── PDF ──────────────────────────────────────────────────────────────────────────────────────
class PdfTest(RoutingTestCase):
    def setUp(self):
        super().setUp()
        self._patch(config, "UPLOADS_BUCKET", new="uploads-bucket")
        self.s3 = mock.Mock()
        self.s3.generate_presigned_url.return_value = "https://s3.example/x.pdf?sig"
        self._patch(pdf, "s3_client", return_value=self.s3)
        self._patch(pdf, "render", return_value=b"%PDF-1.4 fake")

    def test_owner_and_reviewer_get_a_presigned_link(self):
        iid = self.seed(hr_copilot_agent("shared_hr"))
        self.submit(iid)
        status, body = self.post(DANA, action="interview_pdf", initiative_id=iid)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["url"], "https://s3.example/x.pdf?sig")
        put = self.s3.put_object.call_args.kwargs
        self.assertEqual((put["Bucket"], put["ContentType"]), ("uploads-bucket", "application/pdf"))
        self.assertTrue(put["Key"].startswith(f"interview-pdf/{iid}/"))
        status, _ = self.post(CHAMPION_HR, action="interview_pdf", initiative_id=iid)
        self.assertEqual(status, 200)
        status, _ = self.post(OMER, action="interview_pdf", initiative_id=iid)
        self.assertEqual(status, 403)
        status, _ = self.post(CHAMPION_FIN, action="interview_pdf", initiative_id=iid)
        self.assertEqual(status, 403)

    def test_a_running_deep_dive_is_not_printed_as_draft(self):
        iid = self.seed(hr_copilot_agent("shared_hr"))
        ledger.update_meta(iid, phase=1)
        self.submit(iid)
        status, body = self.review(CHAMPION_HR, "review_decide", initiative_id=iid, decision="deep_dive")
        self.assertEqual(status, 200, body)
        self.assertEqual(self.meta(iid)["status"], "draft")
        for who in (DANA, CHAMPION_HR):
            status, _ = self.post(who, action="interview_pdf", initiative_id=iid)
            self.assertEqual(status, 200)
            self.assertEqual(pdf.render.call_args.kwargs["status"], "deep_dive")
        self.assertEqual(pdf.STATUS_LABEL["deep_dive"], "Deep dive in progress")

    def test_headline_for_an_idea(self):
        idea = {"phase": 1, "in_scope": True, "tier": 2, "idea_reviewer": "your AI champion", "decider": "AI committee"}
        self.assertIn("Your AI champion reads the idea", pdf._headline({}, idea))
        self.assertIn("opened the deep dive", pdf._headline({"deep_dive": {"by": {}}}, idea))
        self.assertIn("Review level 2 of 3", pdf._headline({}, {**idea, "phase": None}))


@unittest.skipUnless(importlib.util.find_spec("fpdf"), "fpdf2 is not installed (it ships in the Lambda image)")
class PdfRenderTest(RoutingTestCase):
    def test_render_is_a_pdf_with_hebrew(self):
        iid = self.seed(hr_copilot_agent("shared_hr"), title="עוזר מדיניות משאבי אנוש")
        self.submit(iid)
        self.review(CHAMPION_HR, "review_decide", initiative_id=iid, decision="conditional",
                    conditions=["Only the HR policy site"])
        data = pdf.render(ledger.get_meta(iid), ledger.get_ledger(iid), self.k, self.pack)
        self.assertTrue(data.startswith(b"%PDF"))
        self.assertGreater(len(data), 1000)


# ── Small pieces ─────────────────────────────────────────────────────────────────────────────
class PiecesTest(unittest.TestCase):
    def test_groups_claim_shapes(self):
        for raw in ("ai-reviewers", "[ai-reviewers, ai-coe]", "ai-reviewers,ai-coe", ["ai-reviewers"], "[ai-reviewers ai-coe]"):
            self.assertIn("ai-reviewers", review.groups_of({"groups": raw}), raw)
        self.assertEqual(review.groups_of({}), set())


    def test_notify_without_sender_does_not_send(self):
        with mock.patch.object(config, "INTERVIEW_SENDER_EMAIL", ""), \
                mock.patch.dict("os.environ", {"INTERVIEW_SENDER_EMAIL": ""}), \
                mock.patch.object(notify, "_client") as client:
            self.assertFalse(notify.send("a@example.com", "s", "b"))
            client.assert_not_called()


if __name__ == "__main__":
    unittest.main()
