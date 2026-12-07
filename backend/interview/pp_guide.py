"""AI Initiative: the Power Platform build guide, a checklist the employee ticks off while they build.

Once a reviewer approves an initiative whose platform recommendation (classify.py) is Power Platform, an agent writes
the steps from the intake form, the recommendation and the reviewer's conditions, reading Microsoft Learn as it goes
(agent/pp_guide.py). It runs on its own AgentCore runtime, aws_arch_agent_pp_guide: `start` (the facade Lambda) marks
the guide pending and hands the runtime the brief; `run_job` (the runtime) writes the result back. Outside Lambda
(tests, local runs) the job runs inline.

META `pp_guide`:    {"status": pending|done|failed, "at", "run_id", "error", "phases": [{id, title, steps: [...]}]}
META `pp_progress`: {step id: {"at", "by"}}, the ticked steps. Kept apart from the guide, so a rewritten guide keeps
                    the ticks of the steps it still has (same id).

Whoever may open the initiative's conversation (its owner) ticks the steps; reviewers read the guide and the progress.
"""
from __future__ import annotations

import json
import logging
import os
import re
import uuid
from collections.abc import Mapping
from datetime import datetime, timezone
from typing import Any

from agent import config
from backend.interview import ledger as lg
from backend.interview.orchestrator import InterviewError

log = logging.getLogger(__name__)

POWER_PLATFORM = "POWER_PLATFORM"
BUILD_STATUSES = frozenset({"approved", "conditional", "pilot", "pilot_approved"})   # approved, or already being built
JOB_KEY = "__pp_guide__"
KINDS = ("environment", "data", "app", "flow", "ai", "security", "alm", "test", "other")
MAX_PHASES = 10
MAX_STEPS = 50
MAX_STEPS_PER_PHASE = 15
MAX_DOCS = 3


class GuideError(ValueError):
    """The agent's answer was not a usable checklist."""


# ── Who gets one ─────────────────────────────────────────────────────────────────────────────
def is_power_platform(meta: Mapping) -> bool:
    c = meta.get("classification") or {}
    return c.get("status") == "done" and (c.get("result") or {}).get("recommended_platform") == POWER_PLATFORM


def eligible(meta: Mapping) -> bool:
    """An approved (or building) Power Platform initiative."""
    return meta.get("status") in BUILD_STATUSES and is_power_platform(meta)


def _stale(guide: Mapping) -> bool:
    try:
        at = datetime.strptime(guide.get("at") or "", "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return True
    return (datetime.now(timezone.utc) - at).total_seconds() > config.PP_GUIDE_STALE_S


def _running(meta: Mapping) -> bool:
    guide = meta.get("pp_guide") or {}
    return guide.get("status") == "pending" and not _stale(guide)


# ── The brief the agent reads ────────────────────────────────────────────────────────────────
def brief(meta: Mapping) -> str:
    """The intake form, the platform recommendation and the reviewer's conditions, as the agent reads them."""
    from backend.interview import classify
    from backend.interview import knowledge as kn

    k = kn.load_knowledge()
    pack = kn.load_pack(meta.get("policy_pack") or "default")
    result = (meta.get("classification") or {}).get("result") or {}
    review = meta.get("review") or {}
    lines = [classify.form_text(meta, lg.get_ledger(meta["initiative_id"]), k, pack), "",
             "## Platform recommendation", f"Power Platform: {result.get('platform_option') or 'not specified'}"]
    if result.get("summary"):
        lines.append(f"Why: {result['summary']}")
    if result.get("hybrid_option"):
        lines.append(f"Combined approach: {result['hybrid_option']}")
    for title, field in (("Suggested components", "suggested_components"),
                         ("Risks and governance", "risks_and_governance"),
                         ("Missing information", "missing_information")):
        items = [i.get("text") if isinstance(i, Mapping) else i for i in result.get(field) or []]
        items = [str(i) for i in items if i]
        if items:
            lines += ["", f"{title}:"] + [f"- {i}" for i in items]
    if review.get("conditions"):
        lines += ["", "## The reviewer's conditions for the approval"] + [f"- {c}" for c in review["conditions"]]
    if review.get("note"):
        lines += ["", f"Reviewer's note: {review['note']}"]
    return "\n".join(lines).strip()


# ── Checking the agent's answer ──────────────────────────────────────────────────────────────
def parse(text: str) -> dict:
    """The agent's JSON; a fence or text around it is tolerated. Raises GuideError."""
    text = (text or "").strip()
    if text.startswith("```"):
        text = text.strip("`").removeprefix("json").strip()
    start, end = text.find("{"), text.rfind("}")
    try:
        data = json.loads(text[start:end + 1] if start >= 0 and end > start else text)
    except json.JSONDecodeError as exc:
        raise GuideError(f"not valid JSON: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("phases"), list):
        raise GuideError('no "phases" list')
    return data


def _text(value: Any, limit: int) -> str:
    return str(value).strip()[:limit] if isinstance(value, (str, int, float)) else ""


def _slug(value: Any, fallback: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", str(value or "").lower()).strip("-")[:48]
    return slug or fallback


def _unique(slug: str, taken: set[str]) -> str:
    out, n = slug, 2
    while out in taken:
        out, n = f"{slug}-{n}", n + 1
    taken.add(out)
    return out


def _docs(value: Any, seen: set[str]) -> list[dict]:
    from agent.pp_guide import is_learn_url, normalize_url

    out, urls = [], set()
    for d in value if isinstance(value, list) else []:
        url = _text(d.get("url"), 500) if isinstance(d, Mapping) else ""
        key = normalize_url(url)
        # Only pages the docs tools returned: a link the model made up is dropped.
        if not is_learn_url(url) or key not in seen or key in urls:
            continue
        urls.add(key)
        out.append({"title": _text(d.get("title"), 200) or url, "url": url})
    return out[:MAX_DOCS]


def validate(data: Mapping, seen: set[str]) -> list[dict]:
    """The checklist as stored: unique ids, known kinds, bounded texts, Learn links the agent actually saw, and
    dependencies on steps that exist. Raises GuideError when no step is left."""
    taken_phases: set[str] = set()
    taken_steps: set[str] = set()
    phases, total = [], 0
    raw_ids: dict[str, str] = {}     # the model's step id → the stored one, for depends_on
    for p in (data.get("phases") or [])[:MAX_PHASES]:
        if not isinstance(p, Mapping):
            continue
        steps = []
        for s in (p.get("steps") or [])[:MAX_STEPS_PER_PHASE]:
            title = _text(s.get("title"), 200) if isinstance(s, Mapping) else ""
            if not title or total >= MAX_STEPS:
                continue
            sid = _unique(_slug(s.get("id") or title, f"step-{total + 1}"), taken_steps)
            raw_ids.setdefault(str(s.get("id") or ""), sid)
            kind = str(s.get("kind") or "").strip().lower()
            steps.append({"id": sid, "title": title, "kind": kind if kind in KINDS else "other",
                          "why": _text(s.get("why"), 600), "how": _text(s.get("how"), 3000),
                          "docs": _docs(s.get("docs"), seen), "optional": s.get("optional") is True,
                          "depends_on": [str(d) for d in s.get("depends_on") or [] if isinstance(d, str)][:10]})
            total += 1
        if steps:
            title = _text(p.get("title"), 200) or f"Phase {len(phases) + 1}"
            phases.append({"id": _unique(_slug(p.get("id") or title, f"phase-{len(phases) + 1}"), taken_phases),
                           "title": title, "steps": steps})
    if not phases:
        raise GuideError("no steps in the checklist")
    for phase in phases:
        for step in phase["steps"]:
            deps = [raw_ids.get(d) or (d if d in taken_steps else None) for d in step["depends_on"]]
            step["depends_on"] = [d for d in dict.fromkeys(deps) if d and d != step["id"]]
    return phases


# ── Running it ───────────────────────────────────────────────────────────────────────────────
def _store(iid: str, **fields: Any) -> None:
    meta = lg.get_meta(iid) or {}
    current = dict(meta.get("pp_guide") or {})
    lg.update_meta(iid, pp_guide={**current, **fields, "at": lg._now()})


def run_job(payload: Mapping) -> None:
    """The runtime's job: write the checklist and store it. A run that was replaced (a newer run_id) stores nothing.
    Never raises."""
    iid, run_id = str(payload.get("initiative_id") or ""), payload.get("run_id")
    if not iid:
        return

    def current() -> bool:
        return ((lg.get_meta(iid) or {}).get("pp_guide") or {}).get("run_id") == run_id

    try:
        from agent import pp_guide as agent_guide

        data, seen = agent_guide.write(str(payload.get("brief") or ""), payload.get("language") or "en", parse)
        phases = validate(data, seen)
        if current():
            _store(iid, status="done", error=None, phases=phases)
    except Exception as exc:  # noqa: BLE001 - the employee can try again
        log.warning("pp_guide: %s failed: %s", iid, exc)
        try:
            if current():
                _store(iid, status="failed", error="The build guide could not be written.")
        except Exception:  # noqa: BLE001
            log.exception("pp_guide: could not store the failure for %s", iid)


def _dispatch(payload: dict) -> bool:
    """Hand the job to the guide's runtime; outside Lambda run it here. False when it couldn't be started."""
    if not os.environ.get("AWS_LAMBDA_FUNCTION_NAME"):
        run_job(payload)
        return True
    try:
        from backend import runtime_client

        reply = runtime_client.invoke(payload, f"pp-guide-{payload['initiative_id']}-{payload['run_id']}",
                                      role=config.PP_GUIDE_ROLE)
        return bool(reply.get("accepted"))
    except Exception as exc:  # e.g. the runtime is not deployed yet
        log.warning("pp_guide: could not start for %s: %s", payload["initiative_id"], exc)
        return False


def start(iid: str) -> None:
    """Write (or rewrite) the guide for an approved Power Platform initiative. Never raises."""
    try:
        meta = lg.get_meta(iid)
        if not meta or not eligible(meta):
            return
        run_id = uuid.uuid4().hex
        payload = {JOB_KEY: True, "initiative_id": iid, "run_id": run_id, "brief": brief(meta),
                   "language": meta.get("language") or "en"}
        _store(iid, status="pending", error=None, run_id=run_id)
        if not _dispatch(payload) and ((lg.get_meta(iid) or {}).get("pp_guide") or {}).get("run_id") == run_id:
            _store(iid, status="failed", error="The build guide could not be started.")
    except Exception:  # noqa: BLE001
        log.exception("pp_guide: could not start for %s", iid)


# ── The view, the ticks and the owner's rewrite ──────────────────────────────────────────────
def view(meta: Mapping) -> dict | None:
    """The checklist with its ticks and progress, for the employee and the reviewer; None unless the initiative is
    an approved Power Platform one. status "none": approved before there were guides, the employee can ask for one."""
    if not eligible(meta):
        return None
    guide = meta.get("pp_guide") or {}
    status = guide.get("status") or "none"
    if status == "pending" and _stale(guide):
        status = "failed"
    ticks = meta.get("pp_progress") or {}
    phases = [{"id": p["id"], "title": p["title"],
               "steps": [{**s, "done": s["id"] in ticks, "done_at": (ticks.get(s["id"]) or {}).get("at"),
                          "done_by": (ticks.get(s["id"]) or {}).get("by")} for s in p.get("steps") or []]}
              for p in guide.get("phases") or []]
    steps = [s for p in phases for s in p["steps"]]
    return {"status": status, "at": guide.get("at"),
            "option": ((meta.get("classification") or {}).get("result") or {}).get("platform_option"),
            "phases": phases, "progress": {"done": sum(s["done"] for s in steps), "total": len(steps)}}


def progress(meta: Mapping) -> dict | None:
    """{done, total} for the reviewers' overview, once there is a checklist."""
    v = view(meta)
    return v["progress"] if v and v["progress"]["total"] else None


def rewrite(claims: Mapping, iid: str) -> dict:
    """The owner asks for the guide (again). Returns the current done-response."""
    from backend.interview import orchestrator

    meta, _k, _pack = orchestrator._load(claims, iid)
    if not eligible(meta):
        raise InterviewError(409, "The build guide is for approved Power Platform initiatives.")
    if _running(meta):
        raise InterviewError(409, "The build guide is already being written.")
    start(iid)
    return orchestrator.get(claims, iid)


def tick(claims: Mapping, iid: str, step_id: Any, done: Any) -> dict:
    """Tick (done=True) or untick a step. Returns {"pp_guide": view}."""
    from backend.interview import orchestrator

    meta, _k, _pack = orchestrator._load(claims, iid)
    v = view(meta)
    if not v or not v["phases"]:
        raise InterviewError(409, "There is no build guide to tick off yet.")
    step_id = str(step_id or "")
    if step_id not in {s["id"] for p in v["phases"] for s in p["steps"]}:
        raise InterviewError(400, "Unknown step.")
    ticks = dict(meta.get("pp_progress") or {})
    if done is True:
        ticks.setdefault(step_id, {"at": lg._now(), "by": claims.get("name") or claims.get("email")})
    else:
        ticks.pop(step_id, None)
    return {"pp_guide": view(lg.update_meta(iid, pp_progress=ticks))}
