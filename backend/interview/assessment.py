"""AI Initiative Interview: re-computing a submitted initiative, and its audit history (session 10).

    actor(claims) -> {sub, name, email}
    history_with(meta, kind, by, **details) -> list        # META `history` plus one event (caller writes it)
    recompute(iid, meta, k, pack, ledger) -> (ledger, fields)   # tier, route, result and profile for update_meta

After submit, answers still change: an owner answers a routed question, or a reviewer overrides the tier. Both go
through `recompute`, so the stored `result` the employee sees, the tier and the route always agree with the ledger.

A reviewer's tier override (META `tier_override: {tier, reason, by, at}`) wins over the computed tier; the computed
one is kept as `tier_computed`. Every change is an event on META `history`: {at, kind, by, ...details}.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from typing import Any

from backend.interview import gating, profile
from backend.interview import ledger as lg
from backend.interview import tier as tiers

HISTORY_MAX = 200


def actor(claims: Mapping | None) -> dict:
    c = claims or {}
    return {"sub": c.get("sub"), "name": c.get("name") or c.get("email") or c.get("username"), "email": c.get("email")}


def history_with(meta: Mapping, kind: str, by: Mapping | None, **details: Any) -> list[dict]:
    event = {"at": lg._now(), "kind": kind, "by": dict(by or {}), **{k: v for k, v in details.items() if v is not None}}
    return (list(meta.get("history") or []) + [event])[-HISTORY_MAX:]


def _lower_first(text: str) -> str:
    return text[:1].lower() + text[1:] if text[:1].isupper() and not text[1:2].isupper() else text


def apply_override(result: Any, pack: Any, override: Mapping | None) -> Any:
    """The tier result with the reviewer's tier and that tier's route, or the result itself."""
    if not override or not result.in_scope:
        return result
    t = int(override["tier"])
    return dataclasses.replace(result, tier=t, route={**(pack.routes.get(t) or {}), "tier": t})


def build_final(k: Any, pack: Any, meta: Mapping, ledger: Mapping, result: Any, lang: str = "en") -> dict:
    """CONTRACT 4 InterviewResult in `lang`, with the override explained first when there is one."""
    from backend.interview import i18n, orchestrator  # lazy: orchestrator imports this module's callers

    override = meta.get("tier_override")
    similar = list((meta.get("result") or {}).get("similar") or [])
    effective = apply_override(result, pack, override)
    final = orchestrator.build_result(k, effective, similar, ledger, lang)
    if override and result.in_scope:
        # The reviewer's reason is their own words; it is not translated.
        lines = [i18n.t("result.override", lang, tier=override["tier"],
                        reason=override["reason"].strip().rstrip("."))]
        if result.tier != override["tier"]:
            lines += [i18n.t("result.based_on", lang, line=_lower_first(line) if lang == "en" else line)
                      for line in tiers.explain(result, lang)]
        final["explanation"] = lines
    if meta.get("phase") == 1 and result.in_scope and meta.get("status") not in (None, "draft"):
        # Still only the idea: keep phase 1's fields (what the deep dive will cover, who reads it), so an owner's
        # answer or a level change never turns the "idea sent" screen into the full assessment.
        final.update(orchestrator.idea_summary(k, pack, ledger, result, lang))
    return final


def recompute(iid: str, meta: Mapping, k: Any, pack: Any, ledger: dict) -> tuple[dict, dict]:
    """Gate and re-tier a submitted initiative. Returns (ledger, META fields to write)."""
    result = tiers.compute_tier(k, pack, ledger)
    ctx = gating.make_ctx(ledger, result.tier, pack)
    rows = [{"question_id": q, "status": gating.NOT_APPLICABLE} for q in gating.not_applicable_rows(k, ledger, ctx)]
    if rows:
        ledger = {**ledger, **lg.upsert_rows(iid, rows, ledger=ledger)}
        result = tiers.compute_tier(k, pack, ledger)

    override = meta.get("tier_override")
    effective = apply_override(result, pack, override)
    final = build_final(k, pack, meta, ledger, result)
    similar = final.get("similar") or []
    prof = profile.build_profile(meta, ledger, effective, pack, k, similar)
    if override:
        prof["assessment"]["tier_override"] = dict(override)
        prof["assessment"]["tier_computed"] = result.tier
    route = effective.route or {}
    fields = {
        "tier": effective.tier,
        "tier_computed": result.tier,
        "tier_provisional": result.provisional,
        "risk": result.risk,                                      # policy L1-L8 (risk.py), or None
        "route": route.get("id") or route.get("route"),
        "result": final,                                          # English: the reviewer's screens and the PDF
        "result_he": build_final(k, pack, meta, ledger, result, "he"),   # the employee's end screen in Hebrew
        "profile": prof,
    }
    return ledger, fields
