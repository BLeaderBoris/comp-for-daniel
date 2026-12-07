"""AI Initiative Interview: run a slow job after the response, in an async invoke of this same Lambda.

    run_later(job, iid)        hand a job to a new invocation (InvocationType=Event); False when it couldn't
    is_event(event) / handle(event)   the handler's side: recognise and run one

A thread started in a request dies once the response is sent (Lambda freezes the container), so the platform
recommendation (classify.py) and the Copilot prompts (prompts.py) each run in their own invocation, which has the
function's full timeout. Outside Lambda (tests, local runs) the job runs inline instead.
"""
from __future__ import annotations

import json
import logging
import os
from collections.abc import Callable, Mapping

from agent import config

log = logging.getLogger(__name__)

EVENT_KEY = "__interview_job__"


def _jobs() -> dict[str, Callable[[str], None]]:
    from backend.interview import classify, prompts, similar   # lazy: they import this module
    return {"classify": classify.run, "prompts": prompts.run, "similar": similar.run}


def _function_name() -> str | None:
    return os.environ.get("AWS_LAMBDA_FUNCTION_NAME") or None


def run_later(job: str, iid: str) -> bool:
    """Start `job` for `iid` after this request. Never raises; False when it couldn't be started."""
    if job not in _jobs():
        raise ValueError(f"unknown background job {job!r}")
    name = _function_name()
    if name is None:
        _jobs()[job](iid)
        return True
    try:
        import boto3

        boto3.client("lambda", region_name=config.PRIMARY_REGION).invoke(
            FunctionName=name, InvocationType="Event",
            Payload=json.dumps({EVENT_KEY: {"job": job, "initiative_id": iid}}).encode("utf-8"))
        return True
    except Exception as exc:  # e.g. no lambda:InvokeFunction before the IAM change is deployed
        log.warning("interview background: could not start %s for %s: %s", job, iid, exc)
        return False


def is_event(event: Mapping | None) -> bool:
    return isinstance(event, Mapping) and isinstance(event.get(EVENT_KEY), Mapping)


def handle(event: Mapping) -> dict:
    """Run the job named in an async event. The job stores its own result or failure on META."""
    body = event[EVENT_KEY]
    job, iid = body.get("job"), body.get("initiative_id")
    fn = _jobs().get(job)
    if fn is None or not iid:
        log.warning("interview background: bad event %r", body)
        return {"ok": False}
    fn(str(iid))
    return {"ok": True}
