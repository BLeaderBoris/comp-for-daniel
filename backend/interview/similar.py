"""AI Initiative Interview: similar initiatives for reviewers, judged by one Haiku call.

    idea_text(meta, ledger) -> str             title + the "the idea" answers (BP1-BP5), as the employee wrote them
    judge(meta, ledger, others) -> list[dict]  one model call: which of the company's initiatives are the same need
    run(iid) / start(iid)                      the background job after a submit (and a reviewer's "Check again")
    python -m backend.interview.similar [--all]    stage 0: judge every submitted initiative and list the pairs

We expect few initiatives per company, so the new idea and a short brief of every other submitted one go to the
model in a single call; it answers with the ones that address the same or a closely overlapping need, and why. The
result is stored on META as `similar` = {status, at, by, error, items: [{id, strength, reason_en, reason_he}]},
written without touching `updated_at` (the queue's order stays). A match is also linked back on the other
initiative, so the older one shows the newer one too. Employees don't see any of this for now; reviewers see it in
the console (review.py).
"""
from __future__ import annotations

import argparse
import json
import logging
import re
import sys
from collections.abc import Iterable, Mapping
from typing import Any

from agent import config
from backend.interview import gating
from backend.interview import ledger as lg

log = logging.getLogger(__name__)

IDEA_QUESTIONS = ("BP1", "BP2", "BP3", "BP4", "BP5")   # the idea: problem, today, why AI, if not, goal
BRIEF_CHARS = 700                                       # per other initiative in the prompt
IDEA_CHARS = 3000                                       # the initiative being judged
MAX_OTHERS = 300                                        # a safety cap; we expect far fewer
LIMIT = 5
MAX_TOKENS = 2000
TIMEOUT_S = 60
STRENGTHS = ("strong", "likely")

SYSTEM = """You help the reviewers of AI initiative requests spot duplicates.
You get one NEW initiative and a list of the company's OTHER initiatives. Find the others that address the same or a
closely overlapping need: the same process or problem, so that one solution could serve both, or one could reuse the
other. Being in the same department, using the same technology (e.g. "a chatbot", "Copilot") or touching the same
system is not enough on its own.

Answer with JSON only, no prose and no code fence:
{"matches": [{"id": "<id from the list>", "strength": "strong" | "likely",
              "reason_en": "<one short sentence: what they share>", "reason_he": "<the same sentence in Hebrew>"}]}
- "strong": very likely the same need. "likely": a real overlap worth a reviewer's look.
- At most 5 matches, best first. Use only ids from the list. {"matches": []} when nothing overlaps.
- Texts may be in Hebrew or English; compare their meaning across languages."""

_client_cache = None


class SimilarError(ValueError):
    """The model's answer was not the JSON the prompt asks for."""


def _client():
    global _client_cache
    if _client_cache is None:
        import boto3
        from botocore.config import Config

        _client_cache = boto3.client("bedrock-runtime", region_name=config.PRIMARY_REGION,
                                     config=Config(connect_timeout=5, read_timeout=TIMEOUT_S,
                                                   retries={"total_max_attempts": 2, "mode": "standard"}))
    return _client_cache


def complete(system: str, text: str) -> str:
    """One Converse call to the similar-initiatives model (Haiku by default); returns the reply text."""
    resp = _client().converse(modelId=config.INTERVIEW_SIMILAR_MODEL_ID, system=[{"text": system}],
                              messages=[{"role": "user", "content": [{"text": text}]}],
                              inferenceConfig={"maxTokens": MAX_TOKENS})
    content = ((resp or {}).get("output") or {}).get("message", {}).get("content") or []
    return "".join(c.get("text", "") for c in content if isinstance(c, dict) and "text" in c).strip()


# ── Input ────────────────────────────────────────────────────────────────────────────────────
def idea_text(meta: Mapping, ledger: Mapping, limit: int = IDEA_CHARS) -> str:
    """What the idea is about, in the employee's words: the title and the free-text answers of "the idea"."""
    parts = [str(meta.get("title") or "")]
    for qid in IDEA_QUESTIONS:
        value = gating.row_value(ledger.get(qid))
        if isinstance(value, str) and value.strip() and value != gating.UNSURE_VALUE:
            parts.append(value.strip())
    return "\n".join(p for p in parts if p)[:limit]


def submitted(meta: Mapping) -> bool:
    """Sent to review at least once (a reopened or deep-dive initiative is back in draft but still counts)."""
    return bool(meta.get("submitted_at")) or meta.get("status") not in (None, "draft")


def candidates(meta: Mapping, others: Iterable[Mapping]) -> list[Mapping]:
    """The company's other submitted initiatives."""
    out = [o for o in others
           if o.get("initiative_id") and o.get("initiative_id") != meta.get("initiative_id")
           and o.get("company_id") == meta.get("company_id") and submitted(o)]
    return out[:MAX_OTHERS]


def prompt_text(meta: Mapping, ledger: Mapping, others: list[tuple[Mapping, str]]) -> str:
    lines = ["NEW initiative:", idea_text(meta, ledger), "", "OTHER initiatives:"]
    for other, brief in others:
        dept = other.get("department") or "-"
        lines.append(f"- id: {other['initiative_id']} | department: {dept}\n  {brief.replace(chr(10), ' / ')}")
    return "\n".join(lines)


# ── Output ───────────────────────────────────────────────────────────────────────────────────
def parse(text: str) -> Any:
    """The JSON object in the reply (tolerates a code fence or a sentence around it)."""
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        raise SimilarError("no JSON object in the answer")
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError as exc:
        raise SimilarError(f"invalid JSON: {exc}") from exc


def validate(data: Any, allowed: set[str]) -> list[dict]:
    """Keep the well-formed matches to known ids, strong ones first, at most LIMIT, one per id."""
    if not isinstance(data, Mapping) or not isinstance(data.get("matches"), list):
        raise SimilarError('expected {"matches": [...]}')
    out, seen = [], set()
    for m in data["matches"]:
        if not isinstance(m, Mapping):
            continue
        oid = str(m.get("id") or "").strip()
        if oid not in allowed or oid in seen:
            continue
        strength = m.get("strength") if m.get("strength") in STRENGTHS else "likely"
        reason_en = str(m.get("reason_en") or m.get("reason") or "").strip()[:300]
        reason_he = str(m.get("reason_he") or "").strip()[:300] or reason_en
        out.append({"id": oid, "strength": strength, "reason_en": reason_en, "reason_he": reason_he})
        seen.add(oid)
    out.sort(key=lambda m: STRENGTHS.index(m["strength"]))   # stable: the model's order within a strength
    return out[:LIMIT]


def judge(meta: Mapping, ledger: Mapping, others: Iterable[Mapping]) -> list[dict]:
    """One model call over the company's other initiatives. Raises SimilarError on a bad answer."""
    pool = candidates(meta, others)
    if not pool:
        return []
    briefs = [(o, idea_text(o, lg.get_ledger(o["initiative_id"]), BRIEF_CHARS)) for o in pool]
    answer = complete(SYSTEM, prompt_text(meta, ledger, briefs))
    return validate(parse(answer), {o["initiative_id"] for o in pool})


# ── Store ────────────────────────────────────────────────────────────────────────────────────
_SCAN_FIELDS = ("title", "status", "company_id", "department", "submitted_at")


def _store(iid: str, value: Mapping) -> None:
    """Set META.similar without bumping updated_at (the queue's order and "updated …" stay as they were)."""
    lg._table().update_item(
        Key={"initiative_id": iid, "sk": lg.META_SK},
        UpdateExpression="SET #s = :s",
        ExpressionAttributeNames={"#s": "similar"},
        ExpressionAttributeValues={":s": lg._to_ddb(dict(value))},
    )


def _state(status: str, items: list[dict] | None = None, by: Any = None, error: str | None = None) -> dict:
    return {"status": status, "at": lg._now(), "by": by, "error": error, "items": list(items or [])}


def _link_back(iid: str, matches: list[dict]) -> None:
    """Add `iid` to each match's own list (same strength and reason), so the older initiative shows it too."""
    for m in matches:
        other = lg.get_meta(m["id"])
        if other is None:
            continue
        current = dict(other.get("similar") or {})
        items = [i for i in current.get("items") or [] if i.get("id") != iid]
        items.insert(0, {**m, "id": iid})
        _store(m["id"], {**_state("done"), **{k: v for k, v in current.items() if k != "items"},
                         "items": items[:LIMIT]})


def refresh(iid: str, by: Any = None) -> dict:
    """Judge one initiative now and store the result (and the links back). Raises on a model or parse failure."""
    meta = lg.get_meta(iid)
    if meta is None:
        return _state("failed", error="not found")
    others = lg.scan_meta(_SCAN_FIELDS, company_id=meta.get("company_id"))
    matches = judge(meta, lg.get_ledger(iid), others)
    state = _state("done", matches, by=by)
    _store(iid, state)
    _link_back(iid, matches)
    return state


def run(iid: str) -> None:
    """The background job after every submit, and after a reviewer's "Check again". Never raises."""
    by = None
    try:
        by = ((lg.get_meta(iid) or {}).get("similar") or {}).get("by")
        refresh(iid, by=by)
    except Exception as exc:  # noqa: BLE001 - the model, the network or a bad answer: the reviewer can retry
        log.warning("similar: %s failed: %s", iid, exc)
        try:
            items = ((lg.get_meta(iid) or {}).get("similar") or {}).get("items")
            _store(iid, _state("failed", items, by=by, error="The check could not be completed. Try again."))
        except Exception:  # noqa: BLE001
            log.exception("similar: could not store the failure for %s", iid)


def start(iid: str, by: Mapping | None = None) -> dict:
    """Mark the check pending and run it after this request. Never raises; keeps the last items while it runs."""
    from backend.interview import background
    try:
        current = (lg.get_meta(iid) or {}).get("similar") or {}
        state = _state("pending", current.get("items"), by=dict(by) if by else None)
        _store(iid, state)
        if not background.run_later("similar", iid):
            state = _state("failed", current.get("items"), error="The check could not be started. Try again.")
            _store(iid, state)
        return state
    except Exception:  # noqa: BLE001 - submitting must never fail because of this
        log.exception("similar: could not start for %s", iid)
        return _state("failed", error="The check could not be started.")


# ── Stage 0: how many duplicates are there? ─────────────────────────────────────────────────
def report(judge_all: bool = False, out=sys.stdout) -> list[tuple[str, str, str, str]]:
    """The matches stored on every submitted initiative, as unique pairs. With `judge_all`, judge each one first
    (one model call per initiative)."""
    fields = (*_SCAN_FIELDS, "similar")
    metas = [m for m in lg.scan_meta(fields) if submitted(m)]
    if judge_all:
        for m in metas:
            try:
                refresh(m["initiative_id"])
            except Exception as exc:  # noqa: BLE001 - report the rest
                print(f"  ! {m['initiative_id']}: {exc}", file=out)
        metas = [m for m in lg.scan_meta(fields) if submitted(m)]
    by_id = {m["initiative_id"]: m for m in metas}
    pairs: dict[frozenset, tuple[str, str, str, str]] = {}
    for m in metas:
        for item in (m.get("similar") or {}).get("items") or []:
            key = frozenset((m["initiative_id"], item["id"]))
            if item["id"] in by_id and key not in pairs:
                pairs[key] = (m["initiative_id"], item["id"], item["strength"], item.get("reason_en") or "")
    checked = sum(1 for m in metas if (m.get("similar") or {}).get("status") == "done")
    print(f"{len(metas)} submitted initiative(s), {checked} checked. {len(pairs)} similar pair(s):", file=out)
    for a, b, strength, reason in sorted(pairs.values(), key=lambda p: STRENGTHS.index(p[2])):
        ma, mb = by_id[a], by_id[b]
        print(f"  [{strength}] {a} {ma.get('title')!r} ({ma.get('department') or '-'})  <->  "
              f"{b} {mb.get('title')!r} ({mb.get('department') or '-'}): {reason}", file=out)
    return list(pairs.values())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="List similar AI initiatives (stage 0).")
    parser.add_argument("--all", action="store_true", help="judge every submitted initiative first (1 call each)")
    args = parser.parse_args(argv)
    report(judge_all=args.all)
    return 0


if __name__ == "__main__":
    sys.exit(main())
