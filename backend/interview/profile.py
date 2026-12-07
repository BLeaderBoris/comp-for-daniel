"""AI Initiative Interview: the initiative profile and the live summary panel (pure, no I/O).

    build_profile(meta, ledger, tier_result, pack, k, similar=()) -> dict   # knowledge map, *Output: initiative profile*
    summary_sections(k, ledger, applicable=None, lang="en") -> list[SummarySection]   # CONTRACT 4 / 5.1, side panel

The profile is a view of the ledger: every filled field comes from one question's row, and the employee's own words
behind it are kept under `evidence` so a reviewer can see why a value was set. Nothing here talks to the store or the LLM.
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

from backend.interview import gating, i18n, planner

# Statuses that carry something worth showing (an answer, or a pending one).
SHOWN = frozenset({gating.INFERRED, gating.NEEDS_CONFIRMATION, gating.CONFIRMED, gating.UNSURE, gating.ROUTED})
FILLED = frozenset({gating.INFERRED, gating.NEEDS_CONFIRMATION, gating.CONFIRMED})
LABEL_MAX = planner.LABEL_MAX

# ── Summary panel ────────────────────────────────────────────────────────────────────────────
# Sections in display order, keyed on Question.domain. Tier-related data never appears: only answers are shown.
SECTIONS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("About", ("identity_ownership",)),
    ("Problem", ("business_problem",)),
    ("Users", ("users_affected",)),
    ("Data", ("data_sources", "data_sensitivity", "sharing_flows")),
    ("How it works", ("solution_type", "autonomy_oversight", "integration_architecture", "models_vendors",
                      "security_access", "regulatory", "operations_lifecycle")),
    ("Value", ("value_metrics", "cost_resources")),
    ("Plan", ("stage_timeline",)),
)

# English section title -> i18n key `section.<key>` (SECTIONS keeps English titles for the reviewer screens).
_SECTION_KEY = {"About": "about", "Problem": "problem", "Users": "users", "Data": "data",
                "How it works": "how_it_works", "Value": "value", "Plan": "plan"}


def _owner_text(owner: str | None, lang: str = "en") -> str:
    """A route owner in plain words ("the SharePoint site owner")."""
    owner = owner or planner.DEFAULT_OWNER
    key = f"owner.{owner}"
    return i18n.t(key, lang) if i18n.has(key) else owner.replace("_", " ")


def owner_of(k: Any, qid: str, row: Mapping | None, lang: str = "en") -> str:
    """Who answers an unsure / routed row: whoever it was routed to, else the question's owner, else the champion."""
    return _owner_text((row or {}).get("routed_to") or k.questions[qid].route_owner, lang)


def label_of(k: Any, qid: str, lang: str = "en") -> str:
    return planner.label_of(k, qid, lang)


def value_text(k: Any, qid: str, row: Mapping, lang: str = "en") -> str:
    status = gating.row_status(row)
    if status == gating.UNSURE:
        return i18n.t("status.unsure", lang)
    if status == gating.ROUTED:
        return i18n.t("status.routed", lang, owner=owner_of(k, qid, row, lang))
    return planner.display_value(k.questions[qid], row.get("value"), lang)


def summary_sections(k: Any, ledger: Mapping, applicable: Iterable[str] | None = None,
                     lang: str = "en") -> list[dict]:
    """The live panel: non-empty, applicable rows grouped into plain sections. Empty sections are left out."""
    allowed = set(applicable) if applicable is not None else None
    by_domain: dict[str, list[dict]] = {}
    for qid, q in k.questions.items():
        row = ledger.get(qid)
        if row is None or gating.row_status(row) not in SHOWN:
            continue
        if allowed is not None and qid not in allowed:
            continue
        if gating.row_status(row) in FILLED and gating.is_blank(row.get("value")):
            continue
        item = {
            "question_id": qid,
            "label": label_of(k, qid, lang),
            "value": value_text(k, qid, row, lang),
            "status": gating.row_status(row),
        }
        if item["status"] in (gating.UNSURE, gating.ROUTED):
            item["owner"] = owner_of(k, qid, row, lang)   # CONTRACT 5.1: who will answer it
        by_domain.setdefault(q.domain, []).append(item)
    out = []
    for title, domains in SECTIONS:
        items = [item for d in domains for item in by_domain.get(d, [])]
        if items:
            out.append({"title": i18n.t(f"section.{_SECTION_KEY[title]}", lang), "items": items})
    return out


# ── Initiative profile ───────────────────────────────────────────────────────────────────────
# "dotted.path": question id. Lists of sources/vendors are kept as the raw answers (the reviewer's screen expands them).
FIELD_MAP: dict[str, str] = {
    "identity.name": "ID1", "identity.owner": "ID2", "identity.business_unit": "ID3", "identity.similar_known": "ID4",
    "problem.statement": "BP1", "problem.current_process": "BP2", "problem.why_ai": "BP3",
    "problem.cost_of_inaction": "BP4", "problem.strategic_goal": "BP5",
    "users.audience": "US1", "users.count_launch": "US2", "users.external": "US3", "users.affected_people": "US4",
    "users.ai_disclosed": "US5",
    "solution.archetypes": "ST1", "solution.build_or_buy": "ST2", "solution.tool_in_mind": "ST3",
    "solution.example_io": "ST4", "solution.built_in": "ST5", "solution.shared_with": "ST6",
    "data.sources": "DS1", "data.source_owners": "DS2", "data.bi.used": "DS3", "data.volume_freshness": "DS4",
    "data.types": "DS5", "data.quality_issues": "DS6",
    "data.pii.present": "SN1", "data.pii.subjects": "M1.1", "data.pii.identifiers": "M1.2",
    "data.pii.sensitive_categories": "M1.3", "data.financial": "SN2", "data.ip": "SN3",
    "data.highest_classification": "SN4", "data.customer_contract": "SN5",
    "sharing.output_audience": "SH1", "sharing.leaves_company": "SH2", "sharing.external_ai_service": "SH3",
    "sharing.retention": "SH4", "sharing.used_for_training": "SH5",
    "autonomy.level": "AU1", "autonomy.human_review": "AU2", "autonomy.worst_case": "AU3", "autonomy.reversible": "AU4",
    "regulatory.high_risk_uses": "RG1", "regulatory.regulator": "RG2", "regulatory.cross_border": "RG3",
    "regulatory.contract_limits": "RG4",
    "value.kpis": "VL1", "value.baseline": "VL2", "value.target": "VL3", "value.annual_value": "VL4",
    "value.confidence": "VL5",
    "cost.budget": "CR1", "cost.usage": "CR2", "cost.builders": "CR3", "cost.licences": "CR4",
    "stage.current": "SG1", "stage.tools_in_use": "SG2", "stage.target_date": "SG3", "stage.dependencies": "SG4",
}
_YN_BOOL = {"yes": True, "no": False}


def _set(out: dict, path: str, value: Any) -> None:
    node = out
    *parents, leaf = path.split(".")
    for p in parents:
        node = node.setdefault(p, {})
    node[leaf] = value


def _profile_value(q: Any, value: Any) -> Any:
    if q.answer_type == "yn_unsure" and value in _YN_BOOL:
        return _YN_BOOL[value]
    return value


def build_profile(meta: Mapping, ledger: Mapping, tier_result: Any, pack: Any, k: Any,
                  similar: Iterable[Mapping] = ()) -> dict:
    """The *Output: initiative profile* record, built from the ledger and the tier result."""
    out: dict = {
        "initiative_id": meta.get("initiative_id"),
        "company_id": meta.get("company_id"),
        "policy_pack": f"{pack.id}@{pack.version}",
        "status": meta.get("status"),
        "pattern_id": meta.get("pattern_id"),
    }
    evidence: dict[str, dict] = {}
    for path, qid in FIELD_MAP.items():
        row = ledger.get(qid)
        q = k.questions.get(qid)
        if q is None or row is None or gating.row_status(row) not in FILLED or gating.is_blank(row.get("value")):
            continue
        _set(out, path, _profile_value(q, row["value"]))
        ev = row.get("evidence") or {}
        evidence[qid] = {"field": path, "status": gating.row_status(row), "source": row.get("source"),
                         "quote": ev.get("quote") or "", "confidence": row.get("confidence")}
    if "users" in out and isinstance(out["users"].get("external"), list):
        out["users"]["external"] = any(v != "employees" for v in out["users"]["external"])

    open_items = []
    for qid, q in k.questions.items():
        row = ledger.get(qid)
        status = gating.row_status(row)
        if status in (gating.ROUTED, gating.UNSURE):
            open_items.append({
                "question": qid,
                "owner": _owner_text((row or {}).get("routed_to") or q.route_owner),
                "note": (row or {}).get("note") or ("" if status == gating.ROUTED else "not sure"),
            })
    route = tier_result.route or {}
    out["assessment"] = {
        "in_scope": tier_result.in_scope,
        "tier": tier_result.tier,
        "tier_provisional": tier_result.provisional,
        "criteria": [{"criterion": c["criterion"], "level": c["level"], "reason": c["reason"],
                      "source_question": c["source_question"]} for c in tier_result.criteria],
        "route": route.get("id") or route.get("route"),
        "flags": list(tier_result.flags),
        "risk_level": getattr(tier_result, "risk", None),         # policy L1-L8 (risk.py), or None
        "fast_lane": bool(tier_result.fast_lane),
        "recommended_platform": "",
        "similar_initiatives": [dict(s) for s in similar],
        "open_items": open_items,
    }
    out["evidence"] = evidence
    return out


# ── Words of a title or story (pattern matching) ─────────────────────────────────────────────
_WORD = re.compile(r"[\w']+", re.UNICODE)
_STOP = frozenset({"a", "an", "and", "the", "of", "for", "to", "in", "on", "my", "our", "with", "or", "me", "it",
                   "this", "that", "from", "by", "we", "us", "is", "be", "at", "as", "ai", "bot", "assistant"})


def keywords(text: Any) -> set[str]:
    if not isinstance(text, str):
        return set()
    return {w for w in (m.group(0).lower() for m in _WORD.finditer(text)) if len(w) > 2 and w not in _STOP}
