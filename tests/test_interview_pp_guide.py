"""The Power Platform build guide (backend/interview/pp_guide.py): written when a reviewer approves a Power Platform
initiative, ticked off by the owner, read by the reviewers; the checks on the agent's answer; and the runtime that
runs it (backend/executor.py; runtime/app.py in test_subagent_engine).

Runs through backend.api.handler with the in-memory table (test_interview_api). The classification is
scripted (classify.complete) and the agent itself (agent.pp_guide.write) is replaced: outside Lambda the job runs
inline, so the tests are deterministic and nothing touches AWS or Microsoft Learn.
"""
from __future__ import annotations

import json
import unittest
from unittest import mock

from agent import config
from agent import pp_guide as agent_guide
from backend.interview import background, classify, ledger, pp_guide
from test_interview_api import DANA, OMER, REVIEWER, ApiTestCase
from test_interview_classify import ANSWER

PP_ANSWER = {**ANSWER, "recommended_platform": "POWER_PLATFORM", "platform_option": "Canvas app + Power Automate",
             "suggested_components": ["Canvas app over a SharePoint list", "Power Automate approval flow"]}
LEARN = "https://learn.microsoft.com/en-us/power-apps/maker/canvas-apps/"
SEEN = {agent_guide.normalize_url(LEARN + "getting-started"), agent_guide.normalize_url(LEARN + "add-data-connection")}
CHECKLIST = {"phases": [
    {"id": "setup", "title": "Set up", "steps": [
        {"id": "env", "title": "Create a developer environment", "kind": "environment", "why": "A safe place",
         "how": "1. Open the admin center", "docs": [{"title": "Start", "url": LEARN + "getting-started"},
                                                     {"title": "Made up", "url": LEARN + "not-a-real-page"}]},
        {"id": "dlp", "title": "Ask for a DLP policy", "kind": "security", "depends_on": ["env", "nope"]},
    ]},
    {"id": "build", "title": "Build", "steps": [
        {"id": "app", "title": "Build the canvas app", "kind": "app", "depends_on": ["env"],
         "docs": [{"title": "Data", "url": LEARN + "add-data-connection?tabs=x#top"}]},
        {"id": "flow", "title": "Add the approval flow", "kind": "flowchart", "optional": True},
    ]},
]}


class GuideFlowTest(ApiTestCase):
    def setUp(self):
        super().setUp()
        self._patch(background, "run_later", side_effect=lambda job, iid: background._jobs()[job](iid) or True)
        self._patch(classify, "complete", return_value=json.dumps(PP_ANSWER))
        self.agent_calls = []

        def write(brief, language, parse):
            self.agent_calls.append({"brief": brief, "language": language})
            return parse(json.dumps(CHECKLIST)), SEEN

        self._patch(agent_guide, "write", side_effect=write)
        env = mock.patch.dict("os.environ", {}, clear=True)   # not in Lambda: the job runs inline
        env.start()
        self.addCleanup(env.stop)

    def approved(self, **decision):
        iid, _ = self.run_dana()
        status, detail = self.post(REVIEWER, action="review_decide", initiative_id=iid,
                                   **({"decision": "approve", "note": "ok"} | decision))
        self.assertEqual(status, 200, detail)
        return iid, detail

    def test_no_guide_before_the_approval(self):
        iid, _ = self.run_dana()
        _, body = self.get(DANA, interview=iid)
        self.assertIsNone(body["pp_guide"])
        self.assertEqual(self.agent_calls, [])
        status, body = self.post(DANA, action="interview_pp_guide", initiative_id=iid)
        self.assertEqual(status, 409, body)

    def test_the_approval_writes_the_guide_and_the_owner_ticks_it_off(self):
        iid, detail = self.approved(decision="conditional", conditions=["Keep salaries out of the app"])
        brief = self.agent_calls[0]["brief"]
        self.assertIn("Canvas app + Power Automate", brief)
        self.assertIn("Keep salaries out of the app", brief)                 # the reviewer's conditions
        self.assertIn("(BP1)", brief)                                        # the intake form
        self.assertEqual(detail["pp_guide"]["status"], "done")               # the reviewer sees it at once
        _, body = self.get(DANA, interview=iid)
        g = body["pp_guide"]
        self.assertEqual((g["status"], g["option"]), ("done", "Canvas app + Power Automate"))
        self.assertEqual(g["progress"], {"done": 0, "total": 4})
        steps = {s["id"]: s for p in g["phases"] for s in p["steps"]}
        self.assertEqual([d["title"] for d in steps["env"]["docs"]], ["Start"])   # the made-up link is dropped
        self.assertEqual(steps["dlp"]["depends_on"], ["env"])

        status, body = self.post(DANA, action="interview_pp_step", initiative_id=iid, step_id="env", done=True)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["pp_guide"]["progress"], {"done": 1, "total": 4})
        env = body["pp_guide"]["phases"][0]["steps"][0]
        self.assertEqual((env["done"], env["done_by"]), (True, "Dana Cohen"))
        self.post(DANA, action="interview_pp_step", initiative_id=iid, step_id="app", done=True)
        status, body = self.post(DANA, action="interview_pp_step", initiative_id=iid, step_id="env", done=False)
        self.assertEqual(body["pp_guide"]["progress"], {"done": 1, "total": 4})

        # The reviewers read the progress; they don't tick.
        _, detail = self.post(REVIEWER, action="review_get", initiative_id=iid)
        self.assertEqual(detail["pp_guide"]["progress"]["done"], 1)
        _, queue = self.post(REVIEWER, action="review_list", status="all")
        row = next(i for i in queue["items"] if i["initiative_id"] == iid)
        self.assertEqual(row["build_progress"], {"done": 1, "total": 4})
        status, _ = self.post(REVIEWER, action="interview_pp_step", initiative_id=iid, step_id="env", done=True)
        self.assertEqual(status, 403)
        status, _ = self.post(OMER, action="interview_pp_step", initiative_id=iid, step_id="env", done=True)
        self.assertEqual(status, 403)

    def test_unknown_steps_and_a_rewrite_that_keeps_the_ticks(self):
        iid, _ = self.approved()
        status, body = self.post(DANA, action="interview_pp_step", initiative_id=iid, step_id="nope", done=True)
        self.assertEqual(status, 400, body)
        self.post(DANA, action="interview_pp_step", initiative_id=iid, step_id="app", done=True)
        self.post(DANA, action="interview_pp_step", initiative_id=iid, step_id="flow", done=True)
        smaller = {"phases": [{"title": "Build", "steps": [{"id": "app", "title": "Build the canvas app"},
                                                            {"id": "test", "title": "Test it with two users"}]}]}
        agent_guide.write.side_effect = lambda brief, language, parse: (parse(json.dumps(smaller)), set())
        status, body = self.post(DANA, action="interview_pp_guide", initiative_id=iid)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["pp_guide"]["progress"], {"done": 1, "total": 2})   # "app" kept, "flow" is gone
        status, _ = self.post(REVIEWER, action="interview_pp_guide", initiative_id=iid)
        self.assertEqual(status, 403)

    def test_a_failed_run_can_be_tried_again_and_a_running_one_cannot(self):
        agent_guide.write.side_effect = RuntimeError("Learn is down")
        iid, _ = self.approved()
        _, body = self.get(DANA, interview=iid)
        self.assertEqual((body["pp_guide"]["status"], body["pp_guide"]["phases"]), ("failed", []))
        ledger.update_meta(iid, pp_guide={**ledger.get_meta(iid)["pp_guide"], "status": "pending",
                                          "at": ledger._now()})
        with mock.patch.object(config, "PP_GUIDE_STALE_S", 10 ** 9):
            status, body = self.post(DANA, action="interview_pp_guide", initiative_id=iid)
            self.assertEqual(status, 409, body)
        agent_guide.write.side_effect = lambda brief, language, parse: (parse(json.dumps(CHECKLIST)), SEEN)
        # "pending" since the 2026-11-17 test clock: long stale, so the employee may start it again.
        status, body = self.post(DANA, action="interview_pp_guide", initiative_id=iid)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["pp_guide"]["status"], "done")

    def test_only_power_platform_gets_one(self):
        classify.complete.return_value = json.dumps(ANSWER)              # a Copilot agent
        iid, _ = self.run_dana(deep_dive=False)
        self.post(REVIEWER, action="review_decide", initiative_id=iid, decision="approve", note="ok")
        self.assertEqual(self.agent_calls, [])
        _, body = self.get(DANA, interview=iid)
        self.assertIsNone(body["pp_guide"])

    def test_a_job_that_cannot_reach_the_runtime_fails(self):
        with mock.patch.dict("os.environ", {"AWS_LAMBDA_FUNCTION_NAME": "aws-arch-agent-backend"}), \
                mock.patch("backend.runtime_client.invoke", side_effect=RuntimeError("not deployed")) as invoke:
            iid, _ = self.approved()
        self.assertEqual(invoke.call_args.kwargs["role"], "pp_guide")
        payload = invoke.call_args.args[0]
        self.assertTrue(payload["__pp_guide__"])
        self.assertEqual(payload["run_id"], ledger.get_meta(iid)["pp_guide"]["run_id"])
        self.assertEqual(ledger.get_meta(iid)["pp_guide"]["status"], "failed")


class ValidateTest(unittest.TestCase):
    def test_shape(self):
        phases = pp_guide.validate(CHECKLIST, SEEN)
        self.assertEqual([p["id"] for p in phases], ["setup", "build"])
        flow = phases[1]["steps"][1]
        self.assertEqual((flow["kind"], flow["optional"]), ("other", True))    # an unknown kind
        self.assertEqual(phases[1]["steps"][0]["docs"][0]["url"], LEARN + "add-data-connection?tabs=x#top")

    def test_ids_are_unique_slugs(self):
        data = {"phases": [{"title": "A", "steps": [{"title": "Do It!"}, {"title": "Do it"}, {"id": "x", "title": ""}]},
                           {"title": "A", "steps": []}]}
        phases = pp_guide.validate(data, set())
        self.assertEqual([s["id"] for s in phases[0]["steps"]], ["do-it", "do-it-2"])
        self.assertEqual(len(phases), 1)                                       # a phase without steps is dropped

    def test_no_steps_is_an_error(self):
        with self.assertRaises(pp_guide.GuideError):
            pp_guide.validate({"phases": [{"title": "Empty", "steps": []}]}, set())

    def test_only_learn_links(self):
        data = {"phases": [{"title": "A", "steps": [{"title": "S", "docs": [
            {"title": "Elsewhere", "url": "https://example.com/power-apps"},
            {"title": "Plain http", "url": "http://learn.microsoft.com/en-us/power-apps/maker/canvas-apps/getting-started"},
        ]}]}]}
        self.assertEqual(pp_guide.validate(data, SEEN)[0]["steps"][0]["docs"], [])

    def test_parse(self):
        self.assertEqual(pp_guide.parse('```json\n{"phases": []}\n```'), {"phases": []})
        self.assertEqual(pp_guide.parse('Here it is: {"phases": []} done'), {"phases": []})
        for bad in ("no json", '{"steps": []}'):
            with self.assertRaises(pp_guide.GuideError):
                pp_guide.parse(bad)


class DocsTest(unittest.TestCase):
    class Client:
        def __init__(self, text, status="success"):
            self.text, self.status, self.calls = text, status, []

        def call_tool_sync(self, tool_use_id, name, arguments):
            self.calls.append((name, arguments))
            return {"status": self.status, "content": [{"text": self.text}]}

    def test_search_collects_the_urls_and_is_capped(self):
        client = self.Client('[{"title": "Start", "contentUrl": "https://learn.microsoft.com/en-us/Power-Apps/x/"}]')
        docs = agent_guide.Docs(client)
        docs.search("canvas app")
        self.assertEqual(docs.seen, {"https://learn.microsoft.com/en-us/power-apps/x"})
        for _ in range(agent_guide.MAX_SEARCHES):
            docs.search("more")
        self.assertIn("limit", docs.search("one too many"))
        self.assertEqual(len(client.calls), agent_guide.MAX_SEARCHES)

    def test_fetch_reads_learn_only(self):
        client = self.Client("# Page")
        docs = agent_guide.Docs(client)
        self.assertIn("Only", docs.fetch("https://example.com/page"))
        self.assertEqual(docs.fetch("https://learn.microsoft.com/en-us/power-automate/approvals"), "# Page")
        self.assertIn("https://learn.microsoft.com/en-us/power-automate/approvals", docs.seen)
        self.assertEqual(client.calls, [("microsoft_docs_fetch",
                                         {"url": "https://learn.microsoft.com/en-us/power-automate/approvals"})])

    def test_a_tool_error_is_text_for_the_model(self):
        docs = agent_guide.Docs(self.Client("boom", status="error"))
        self.assertIn("error", docs.search("x"))


if __name__ == "__main__":
    unittest.main()
