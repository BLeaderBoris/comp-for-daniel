"""AI Initiative Interview: reviewer console, employee follow-ups, re-assessment and the PDF (session 10).

Reviewer actions (Cognito group INTERVIEW_REVIEWER_GROUP or INTERVIEW_COE_GROUP, from the `cognito:groups` claim):
    review_list(claims, status="open")             queue of submitted initiatives in the reviewer's scope
    review_get(claims, iid)                        profile with every value's evidence and row history
    review_decide(claims, iid, decision, conditions, note, record)   approve | conditional | reject | defer
                                                   | deep_dive | pilot (building) | refer | limited_pilot
                                                   | to_committee | committee_changes. A BU champion lets only tier 1
                                                   go ahead and refers the rest to the CoE (governance policy D.2);
                                                   the CoE decides (D.3) or refers to the AI Committee, whose
                                                   outcome the CoE records (D.4). `record`: the decision record.
    review_prioritize(claims, iid, priority, quarter, note)  the Strategic Steering Committee's priority (B.4)
    review_signoff(claims, iid, op, approver, ...)  specialist sign-offs (signoff.py): request a link, record an
                                                   outcome received elsewhere, add or remove an optional specialist
    review_override_tier(claims, iid, tier, reason)          reason required; logged to META history
    review_ask(claims, iid, text)                  an agent turn the employee sees on resume
    review_request_link(claims, iid, request_id)   a fresh owner link to send by hand (POC: no email)
    review_classify(claims, iid)                   run the platform recommendation again (classify.py)

Employee (owner) actions:
    reply(claims, iid, message)                    answer the reviewer's open question
    reassess(claims, iid, changes)                 "Update this initiative": re-open only the affected criteria
    prompts.rewrite(claims, iid)                   write the Copilot prompts again (prompts.py)
    pp_guide.rewrite / tick(claims, iid, ...)      the Power Platform build guide, written on approval (pp_guide.py)
    pdf_link(claims, iid)                          one-page PDF summary → presigned S3 URL (owner or reviewer)

Scope: the central AI team (CoE group) sees every submitted initiative. A BU champion (reviewer group only) sees the
initiatives of their own department (`custom:department` claim vs the initiative's ID3); without a department claim,
all of them. Only the CoE may lower a tier 3 (open decision in the knowledge map: who may override the tier).
"""
from __future__ import annotations

import logging
import re
from typing import Any, Iterable, Mapping

from agent import config
from backend.interview import (assessment, classify, gating, i18n, knowledge as kn, ledger as lg, notify, orchestrator,
                               planner, pp_guide, profile, prompts, risk, router, signoff, similar,
                               tier as tiers)
from backend.interview.orchestrator import InterviewError

log = logging.getLogger(__name__)

# `pilot` is "mark as building" (kept for stored data). The policy's limited pilot or POC (D.3 / D.4) is
# `limited_pilot` -> `pilot_approved`: an approval with an agreed scope, duration, users, data boundary and success
# criteria, which is not an approval for production. `to_committee`: the CoE refers it to the AI Committee (status
# `committee`); `committee_changes`: the Committee returns it to the CoE (status `referred`).
DECISIONS = {"approve": "approved", "conditional": "conditional", "reject": "rejected", "defer": "deferred",
             "deep_dive": "deep_dive", "pilot": "pilot", "refer": "referred", "limited_pilot": "pilot_approved",
             "to_committee": "committee", "committee_changes": "referred"}
APPROVED_STATUSES = frozenset({"approved", "conditional", "pilot_approved"})   # what "Mark as building" can follow
# The decisions that let an initiative go ahead. Governance policy C.2 / D.2: a BU AI Champion takes them only for
# Tier 1 (L1 personal, L2 team); Tier 2 and 3 go to the AI CoE ("refer").
GO_AHEAD_STATUSES = frozenset({"approved", "conditional", "pilot", "pilot_approved"})
# What the CoE records for the AI Committee (D.4); the Committee has no role of its own in the app.
COMMITTEE_DECISIONS = frozenset({"approve", "conditional", "limited_pilot", "committee_changes", "defer", "reject"})
# The decision record (D.4: "the AI CoE records the decision and rationale, approved scope and priority, owners,
# delivery model, conditions and additional approvals, next stage, and any review or expiry date").
DELIVERY_MODELS = ("bu_led", "champion_led", "coe_led")          # D.3: return to the BU / Champion-led / CoE-led
NEXT_STAGES = ("research", "design", "development", "testing", "launch")   # lifecycle stages (Appendix E.2)
PILOT_FIELDS = ("scope", "duration", "users", "data_boundary", "success_criteria")
PRIORITIES = ("high", "medium", "low")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
# `idea_submitted`: phase 1 (the idea) is done and waits for a manager; `submitted`: the full assessment is done.
SUBMITTED_STATUSES = frozenset({"submitted", "idea_submitted"})
# `referred`: the BU AI Champion handed it to the AI CoE (policy D.2); it stays open until the CoE decides.
# `committee`: the CoE referred it to the AI Committee; it stays open until the CoE records the outcome.
OPEN_STATUSES = frozenset({"submitted", "idea_submitted", "in_review", "referred", "committee"})
DECIDED_STATUSES = frozenset({"approved", "conditional", "rejected", "deferred", "pilot", "pilot_approved"})
TEXT_MAX = 2000
REASON_MIN = 5
DEEP_DIVE_BUDGET = {1: 8, 2: 10, 3: 10}   # phase-2 asks per tier (at most 10), unless the pack sets `deep_dive_budget`
# Phase 1's "where would you use it" → the Copilot product to confirm in the deep dive (when Copilot is the tool).
CP0_TO_CP1 = {"outlook": "copilot_chat", "teams": "copilot_chat", "word_excel": "copilot_chat",
              "copilot_chat": "copilot_chat"}
REASSESS_BUDGET = 5      # questions the re-assessment may ask on top of those already asked
CONTINUE_BUDGET = 10     # asks one "Continue" round may add, at most (a combined ask or a card counts once)

# What changed → the pack criteria to re-ask. A pack may override it with a top-level `reassess:` map.
DEFAULT_REASSESS = {
    "sharing": {"label": "It is shared with more people", "criteria": ["scope_users"]},
    "connector": {"label": "A new connector, API or integration", "criteria": ["system_access", "tools_platform"]},
    "source": {"label": "A new knowledge or data source", "criteria": ["data_classification", "system_access"]},
    "action": {"label": "It now takes actions (sends, writes, updates)", "criteria": ["system_access"]},
}
_LIST_FIELDS = ("initiative_id", "sk", "title", "status", "tier", "tier_computed", "tier_provisional", "owner_name",
                "owner_email", "department", "updated_at", "submitted_at", "company_id", "tier_override",
                "pending_question", "review", "policy_pack", "phase", "deep_dive",
                # the overview's facts (_queue_facts): platform, "I confirm", review deadline
                "classification", "declaration", "result",
                # the build checklist's progress (approved Power Platform initiatives)
                "pp_guide", "pp_progress")


# ── Reviewer identity and scope ──────────────────────────────────────────────────────────────
def groups_of(claims: Mapping | None) -> set[str]:
    """`cognito:groups` as a set: a list (HTTP API), or a string like "a,b" / "[a b]" (REST authorizer)."""
    raw = (claims or {}).get("groups")
    if raw is None:
        raw = (claims or {}).get("cognito:groups")
    if isinstance(raw, (list, tuple, set)):
        return {str(g).strip() for g in raw if str(g).strip()}
    return {g for g in re.split(r"[\s,\[\]]+", str(raw or "")) if g}


def reviewer(claims: Mapping | None) -> dict:
    if not (claims or {}).get("sub"):
        raise InterviewError(401, "Sign in to use the review console.")
    groups = groups_of(claims)
    if config.INTERVIEW_COE_GROUP in groups:
        role = "coe"
    elif config.INTERVIEW_REVIEWER_GROUP in groups:
        role = "champion"
    else:
        raise InterviewError(403, "Only AI reviewers can open the review console.")
    return {**assessment.actor(claims), "role": role, "department": (claims or {}).get("department"),
            # The review console's language: what the server writes for the reviewer (labels, evidence) follows it.
            "lang": i18n.norm_lang((claims or {}).get("review_lang"))}


def _norm(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip().casefold()


def in_scope(rev: Mapping, meta: Mapping) -> bool:
    if rev["role"] == "coe" or not rev.get("department"):
        return True
    return _norm(rev["department"]) == _norm(meta.get("department"))


def _deep_dive_running(meta: Mapping) -> bool:
    """A reviewer opened the deep dive and the employee is still answering it (the initiative is back in draft)."""
    return orchestrator.deep_dive_open(meta)


def _reopened(meta: Mapping) -> bool:
    """Submitted before, now back in draft while the employee updates it (Continue or "Update this initiative")."""
    return meta.get("status") == "draft" and bool(meta.get("submitted_at")) and not _deep_dive_running(meta)


def _employee_round(meta: Mapping) -> bool:
    """The employee is answering again (deep dive or update): reviewers can read it but not change it."""
    return _deep_dive_running(meta) or _reopened(meta)


def _review_status(meta: Mapping) -> str | None:
    """The status reviewers see: `deep_dive` / `reopened` instead of `draft` while the employee answers again."""
    if _deep_dive_running(meta):
        return "deep_dive"
    if _reopened(meta):
        return "reopened"
    return meta.get("status")


DEEP_DIVE_RUNNING = "The deep dive is still running; you can decide once the employee submits it."
REOPENED = "The employee is updating this initiative; you can act once they submit it again."


def _busy(meta: Mapping) -> str:
    return DEEP_DIVE_RUNNING if _deep_dive_running(meta) else REOPENED


def _for_review(claims: Mapping, iid: str) -> tuple[dict, dict, Any, Any]:
    rev = reviewer(claims)
    if not iid:
        raise InterviewError(400, "initiative_id is required.")
    meta = lg.get_meta(iid)
    if meta is None or (meta.get("status") == "draft" and not _employee_round(meta)):
        raise InterviewError(404, "Initiative not found, or not submitted yet.")
    if not in_scope(rev, meta):
        raise InterviewError(403, "This initiative belongs to another business unit.")
    planner.use_phase(meta.get("phase"))
    return rev, meta, kn.load_knowledge(), kn.load_pack(meta.get("policy_pack") or "default")


def _who(by: Mapping) -> dict:
    return {k: by.get(k) for k in ("sub", "name", "email") if by.get(k)}


# ── Queue ────────────────────────────────────────────────────────────────────────────────────
def _scan_meta() -> list[dict]:
    return lg.scan_meta(_LIST_FIELDS)


def _status_group(status: str) -> str:
    if status in OPEN_STATUSES or status in ("deep_dive", "reopened"):
        return "open"
    # Out of scope goes to another process: nothing left to review here, so it sits with the decided ones.
    return "decided" if status in DECIDED_STATUSES or status == "out_of_scope" else "other"


WORKING_WEEKS = 46   # the default pack's working weeks a year (the ROI card's default)


def _number(ledger: Mapping, qid: str) -> float | None:
    """An answered (confirmed or inferred) number, else None: typed answers are free text and don't count."""
    row = ledger.get(qid)
    if gating.row_status(row) not in (gating.CONFIRMED, gating.INFERRED):
        return None
    value = gating.row_value(row)
    if isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _queue_facts(meta: Mapping) -> dict:
    """What the reviewers' overview needs per initiative, beyond the queue row: the platform, whether the employee
    confirmed, the decision, the review deadline and the employee's value estimates."""
    c = meta.get("classification") or {}
    result = c.get("result") if _has_classification(meta) and c.get("status") == "done" else None
    review = meta.get("review") or {}
    ledger = lg.get_ledger(meta["initiative_id"])
    people, hours, share = (_number(ledger, q) for q in ("US2", "VL2", "VL3"))
    if share is not None and share > 1:
        share /= 100
    return {
        "platform": (result or {}).get("recommended_platform"),
        "confirmed": bool(meta.get("declaration")),
        "pending_question": bool(meta.get("pending_question")),
        "decision": review.get("status"),
        "decided_at": review.get("at"),
        "decided_by": (review.get("by") or {}).get("name"),
        "sla_days": (meta.get("result") or {}).get("sla_days"),
        "hours_saved": people * hours * share * WORKING_WEEKS if people and hours and share else None,
        "value_per_year": _number(ledger, "VL4"),
        "budget": _number(ledger, "CR1"),
        # Approved Power Platform initiatives: how far the build checklist is ticked off ({done, total}).
        "build_progress": pp_guide.progress(meta),
    }


def review_list(claims: Mapping, status: str | None = "open") -> dict:
    rev = reviewer(claims)
    status = status or "open"
    if status not in ("open", "decided", "all"):
        raise InterviewError(400, "status must be open, decided or all.")
    items = []
    for meta in _scan_meta():
        st = _review_status(meta) or "draft"
        if st == "draft" or not in_scope(rev, meta):
            continue
        if status != "all" and _status_group(st) != status:
            continue
        items.append({
            "initiative_id": meta["initiative_id"],
            "title": meta.get("title") or i18n.t("review.untitled", rev["lang"]),
            "status": st,
            "tier": meta.get("tier"),
            "tier_overridden": bool(meta.get("tier_override")),
            "tier_provisional": bool(meta.get("tier_provisional")),
            "owner_name": meta.get("owner_name") or meta.get("owner_email") or "",
            "department": meta.get("department"),
            "submitted_at": meta.get("submitted_at"),
            "updated_at": meta.get("updated_at"),
            "waiting_for_employee": bool(meta.get("pending_question")) or st in ("deep_dive", "reopened"),
            "phase": meta.get("phase"),
            **_queue_facts(meta),
        })
    items.sort(key=lambda i: i.get("updated_at") or "", reverse=True)
    return {"items": items, "role": rev["role"]}


# ── Profile with evidence ────────────────────────────────────────────────────────────────────
_SECTION_OF = {d: title for title, domains in profile.SECTIONS for d in domains}


def _display(k: Any, qid: str, value: Any, lang: str = "en") -> str:
    if value is None:
        return ""
    if value == "unsure":
        return i18n.t("value.unsure", lang)
    try:
        return planner.display_value(k.questions[qid], value, lang)
    except Exception:
        return str(value)


def _pattern_name(k: Any, pattern_id: Any, lang: str) -> str:
    p = (getattr(k, "patterns", None) or {}).get(pattern_id)
    return i18n.pattern_title(p, lang) if p else str(pattern_id or i18n.t("review.evidence.pattern_unknown", lang))


def _evidence(row: Mapping, k: Any = None, lang: str = "en") -> dict:
    ev = dict(row.get("evidence") or {})
    source = row.get("source")
    if ev.get("quote"):
        text = f"“{ev['quote']}”"
    elif source == "card":
        text = i18n.t("review.evidence.card", lang)
    elif source == "pattern":
        text = i18n.t("review.evidence.pattern", lang, pattern=_pattern_name(k, ev.get("pattern"), lang))
    elif source == "sign_in":
        text = i18n.t("review.evidence.sign_in", lang)
    elif source == "other_person":
        text = i18n.t("review.evidence.other_person", lang,
                      by=ev.get("by") or i18n.t("review.evidence.another_person", lang))
    elif source == "reviewer":
        text = i18n.t("review.evidence.reviewer", lang)
    else:
        text = ""
    return {"text": text, **{k: v for k, v in ev.items() if k in ("quote", "turn", "card_id", "pattern", "by",
                                                                       "request_id", "asked")}}


def _section(domain: str, lang: str) -> str:
    title = _SECTION_OF.get(domain)
    if title is None:
        return i18n.t("review.section_other", lang)
    key = f"section.{profile._SECTION_KEY.get(title, '')}"
    return i18n.t(key, lang) if i18n.has(key) else title


def _rows(k: Any, ledger: Mapping, lang: str = "en") -> list[dict]:
    out = []
    for qid, q in k.questions.items():
        row = ledger.get(qid)
        status = gating.row_status(row)
        if row is None or status in (gating.EMPTY, gating.NOT_APPLICABLE):
            continue
        out.append({
            "question_id": qid,
            "section": _section(q.domain, lang),
            "label": profile.label_of(k, qid, lang),
            "question": i18n.q_text(q, lang) if lang != "en" else q.text,
            "value": profile.value_text(k, qid, row, lang),
            "status": status,
            "source": row.get("source"),
            "confidence": row.get("confidence"),
            "evidence": _evidence(row, k, lang),
            "owner": profile.owner_of(k, qid, row, lang) if status in (gating.UNSURE, gating.ROUTED) else None,
            "note": row.get("note"),
            "affects_tier": bool(q.affects_tier),
            "updated_at": row.get("updated_at"),
            "history": [{"value": _display(k, qid, h.get("value"), lang), "status": h.get("status"),
                         "source": h.get("source"), "at": h.get("at")} for h in (row.get("history") or [])],
        })
    return out


def _similar(rev: Mapping | None, meta: Mapping) -> dict:
    """The stored check (similar.py) with what a reviewer needs per match, read fresh: title, status, unit, platform.
    One outside the reviewer's business unit is listed without its owner and is not openable (`in_scope` false)."""
    state = dict(meta.get("similar") or {})
    lang = (rev or {}).get("lang") or "en"
    items = []
    for m in state.get("items") or []:
        other = lg.get_meta(m.get("id") or "")
        if other is None or not similar.submitted(other) or other.get("company_id") != meta.get("company_id"):
            continue
        c = other.get("classification") or {}
        result = c.get("result") if c.get("status") == "done" else None
        visible = bool(rev) and in_scope(rev, other)
        items.append({
            "initiative_id": other["initiative_id"],
            "title": other.get("title") or i18n.t("review.untitled", lang),
            "status": _review_status(other),
            "department": other.get("department"),
            "owner_name": (other.get("owner_name") or other.get("owner_email") or "") if visible else "",
            "platform": (result or {}).get("recommended_platform"),
            "decision": (other.get("review") or {}).get("status"),
            "strength": m.get("strength") or "likely",
            "reason": (m.get("reason_he") if lang == "he" else m.get("reason_en")) or m.get("reason_en") or "",
            "in_scope": visible,
        })
    return {"status": state.get("status"), "at": state.get("at"), "error": state.get("error"), "items": items}


def _detail(rev: Mapping | None, meta: Mapping, k: Any, pack: Any, ledger: Mapping) -> dict:
    result = tiers.compute_tier(k, pack, ledger)
    turns = lg.get_turns(meta["initiative_id"], 200)
    lang = i18n.norm_lang((rev or {}).get("lang"))
    return {
        "initiative_id": meta["initiative_id"],
        "title": meta.get("title") or i18n.t("review.untitled", lang),
        "status": _review_status(meta),
        "owner": {"name": meta.get("owner_name"), "email": meta.get("owner_email")},
        "department": meta.get("department"),
        "submitted_at": meta.get("submitted_at"),
        "updated_at": meta.get("updated_at"),
        "tier": meta.get("tier"),
        "tier_computed": meta.get("tier_computed", result.tier),
        "tier_provisional": result.provisional,
        "tier_override": meta.get("tier_override"),
        "criteria": [_criterion(c, lang) for c in result.criteria],
        # Policy risk level L1-L8 (risk.py) from the answers as they are now: who must approve it and why. Null for a
        # pack without risk levels. Decision rights read META `risk` (as submitted), like the tier.
        "risk": risk.localize(k, pack, result.risk, lang),
        "result": meta.get("result"),
        "review": meta.get("review"),
        # The Champion's "refer to the AI CoE" (policy D.2): {note, by, at, from_status}, else null.
        "referral": meta.get("referral") or None,
        "pending_question": meta.get("pending_question"),
        "rows": _rows(k, ledger, lang),
        # Question owners' requests; a specialist's sign-off link is listed under `signoffs` instead.
        "requests": [r for r in router.list_requests(meta["initiative_id"]) if r.get("kind") != router.SIGNOFF],
        # Specialist sign-offs (policy sections 3 and 7): the mandatory ones from the risk level, plus any the CoE
        # added. An approval waits for them (conditional, review.pending_signoffs); building waits too.
        "signoffs": signoff.view(meta, pack, lang),
        "signoff_options": signoff.options(meta, pack, lang) if _is_coe(rev) else [],
        "can_signoff": _is_coe(rev) and _signoff_open(meta),
        "history": list(meta.get("history") or []),
        "turns": [{"role": t.get("role"), "text": t.get("text") or "", "at": t.get("at")} for t in turns],
        "can_lower_tier_3": bool(rev and rev.get("role") == "coe"),
        "flags": list(result.flags),                       # e.g. restricted_use, coe_review
        "declaration": meta.get("declaration"),            # {at, by, version} once the employee confirmed it
        # Phase 1 (the idea): the reviewer can open the deep dive; approving outright is for low tiers only.
        "phase": meta.get("phase"),
        "deep_dive_topics": (meta.get("result") or {}).get("deep_dive") or [],
        # Who opened the deep dive, when, and their note: {at, by, note, from_tier, done_at?}.
        "deep_dive_opened": meta.get("deep_dive") or None,
        # The employee's confirmation (the declaration) must come before an approval, and a Champion approves Tier 1 only.
        "can_approve": can_approve(meta, pack) and bool(meta.get("declaration")) and role_may_approve(rev, meta),
        # Policy D.2: the Champion records "proceed within the BU" (an approval, Tier 1) or "refer to the AI CoE".
        "can_refer": can_refer(rev, meta),
        # Where it is in the approval procedure (Appendix D, B.4): champion | coe | committee | steering | decided.
        "stage": review_stage(meta),
        # The CoE refers to the AI Committee (D.3) and records its outcome (D.4): {at, by, note, returned?}.
        "committee": meta.get("committee") or None,
        "can_committee": _is_coe(rev) and bool(meta.get("declaration")) and meta.get("status") in OPEN_STATUSES
        and meta.get("status") != "committee",
        # B.4: an approval that needs IT or CoE resources waits for the Strategic Steering Committee's priority
        # (recorded by the CoE) before Design: {status: waiting | prioritized, since, priority?, quarter?, note?}.
        "steering": meta.get("steering") or None,
        "can_prioritize": _is_coe(rev) and bool(meta.get("steering")),
        # True when only the AI CoE may let it go ahead (this reviewer is a Champion and it is above Tier 1).
        "champion_limit": not role_may_approve(rev, meta),
        # False while the AI CoE owns the decision and this reviewer is a Champion (Tier 2+, or already referred).
        "can_decide": can_decide(rev, meta),
        "awaiting_declaration": not meta.get("declaration"),
        # A Copilot recommendation needs no deep dive; Power Platform / AWS ones do before approval.
        "can_deep_dive": (meta.get("phase") == 1 and meta.get("status") in OPEN_STATUSES - {"committee"}
                          and not prompts.is_copilot(meta)
                          and bool(meta.get("declaration"))),
        "copilot_prompts": prompts.view(meta),
        # Approved Power Platform initiatives: the build checklist and its ticks (pp_guide.py), read-only here.
        "pp_guide": pp_guide.view(meta),
        # Where to build it (classify.py): {status, at, by, error, result}. Reviewers only.
        "classification": (meta.get("classification") or None) if _has_classification(meta) else None,
        # Initiatives of the company that look like the same need (similar.py). Reviewers only, for now.
        "similar": _similar(rev, meta),
    }


def _criterion(c: Mapping, lang: str) -> dict:
    """One tier criterion for the reviewer: its name and reason in the console's language (pack `reason_he`)."""
    key = f"criterion.{c['criterion']}"
    name = i18n.t(key, lang) if lang != "en" and i18n.has(key) else (c.get("name") or c["criterion"])
    reason = c.get("reason")
    if lang != "en" and c.get("reason_he"):
        reason = c["reason_he"]
    return {"criterion": name, "level": c["level"], "reason": reason, "provisional": bool(c.get("provisional"))}


def deep_dive_from_tier(pack: Any) -> int:
    try:
        return int((pack.raw or {}).get("deep_dive_required_from_tier") or 2)
    except (TypeError, ValueError):
        return 2


def _policy_tier(meta: Mapping) -> int | None:
    """The level that decides whether an idea needs the deep dive. Only the central AI team's override counts on its
    own; otherwise the higher of the computed and the current level, so lowering a level never skips the deep dive."""
    override = meta.get("tier_override") or {}
    if override.get("role") == "coe" and override.get("tier") is not None:
        return int(override["tier"])
    levels = [int(t) for t in (meta.get("tier"), meta.get("tier_computed")) if t is not None]
    return max(levels) if levels else None


def _is_coe(rev: Mapping | None) -> bool:
    return (rev or {}).get("role") == "coe"


def role_may_approve(rev: Mapping | None, meta: Mapping) -> bool:
    """Governance policy C.2 / D.2: the BU AI Champion lets only Tier 1 (L1 personal, L2 team) go ahead in the BU.
    Tier 2 and 3, or an unknown tier, are decided by the AI CoE (Tier 3 then by the Committee, recorded by the CoE).
    With the pack's risk levels (META `risk`, set on submit), a Tier 1 at L3 or above (say a regulated process, L5)
    goes to the AI CoE too. Initiatives submitted before the risk levels have no `risk`: the tier alone decides."""
    if _is_coe(rev):
        return True
    level = meta.get("risk") or {}
    return _policy_tier(meta) == 1 and (not level or bool(level.get("champion")))


def can_decide(rev: Mapping | None, meta: Mapping) -> bool:
    """Whether this reviewer takes any decision on it. Once a Champion referred it (META `referral`, kept even when the
    employee answers more questions and submits again), or it went to the AI Committee, the AI CoE decides."""
    return _is_coe(rev) or not (meta.get("referral") or meta.get("committee"))


def review_stage(meta: Mapping) -> str | None:
    """The step of the approval procedure it is at: champion (D.2), coe (D.3), committee (D.4), steering (B.4), or
    decided. None for a draft or an initiative that goes to another process."""
    status = meta.get("status")
    if status == "committee":
        return "committee"
    if (meta.get("steering") or {}).get("status") == "waiting" and status in APPROVED_STATUSES:
        return "steering"
    if status in OPEN_STATUSES or status in ("deep_dive", "reopened"):
        return "coe" if (status == "referred" or meta.get("referral") or meta.get("committee")) else "champion"
    if status in DECIDED_STATUSES:
        return "decided"
    return None


def can_refer(rev: Mapping | None, meta: Mapping) -> bool:
    """Only a Champion refers, and only an open initiative not referred yet (the CoE refers to the Committee later)."""
    return (not _is_coe(rev) and rev is not None and meta.get("status") in OPEN_STATUSES
            and not meta.get("referral") and not meta.get("review") and not meta.get("committee"))


def can_approve(meta: Mapping, pack: Any) -> bool:
    """The platform recommendation decides: a Copilot agent is approved without a deep dive; Power Platform / AWS need
    the deep dive first. Without a recommendation, an idea from phase 1 can be approved without a deep dive only below
    `deep_dive_required_from_tier`."""
    if meta.get("phase") != 1:
        return True
    c = meta.get("classification") or {}
    if c.get("status") == "done" and c.get("result"):
        return prompts.is_copilot(meta)
    tier = _policy_tier(meta)
    return tier is not None and tier < deep_dive_from_tier(pack)


def review_get(claims: Mapping, iid: str) -> dict:
    rev, meta, k, pack = _for_review(claims, iid)
    if meta.get("status") in SUBMITTED_STATUSES:   # first look by a reviewer: the employee sees "In review"
        meta = lg.update_meta(iid, status="in_review",
                              history=assessment.history_with(meta, "status", _who(rev), status="in_review"))
    return _detail(rev, meta, k, pack, lg.get_ledger(iid))


# ── Decisions ────────────────────────────────────────────────────────────────────────────────
def _text(value: Any, what: str, *, required: bool = True, minimum: int = 1) -> str | None:
    text = str(value or "").strip()
    if not text:
        if required:
            raise InterviewError(400, f"{what} is required.")
        return None
    if len(text) < minimum:
        raise InterviewError(400, f"{what} is too short.")
    return text[:TEXT_MAX]


def _conditions(value: Any) -> list[str]:
    if isinstance(value, str):
        value = [line for line in value.splitlines()]
    if not isinstance(value, (list, tuple)):
        return []
    return [str(c).strip()[:TEXT_MAX] for c in value if str(c).strip()][:20]


def _date(value: Any, what: str, *, required: bool = False) -> str | None:
    text = str(value or "").strip()
    if not text:
        if required:
            raise InterviewError(400, f"{what} is required.")
        return None
    if not _DATE.match(text):
        raise InterviewError(400, f"{what} must be a date (YYYY-MM-DD).")
    return text


def _record(rev: Mapping, status: str, record: Any, *, at_committee: bool) -> dict:
    """The decision record fields for this decision (D.4), validated. Only what applies is kept."""
    record = record if isinstance(record, Mapping) else {}
    out: dict = {"body": "committee" if at_committee else ("coe" if _is_coe(rev) else "champion")}
    if at_committee:
        out["meeting_date"] = _date(record.get("meeting_date"), "The Committee meeting date", required=True)
    if status in APPROVED_STATUSES:
        if not _is_coe(rev):
            out["delivery_model"] = "bu_led"           # D.2: a Champion's approval is "proceed within the BU"
        elif record.get("delivery_model") is not None:
            if record["delivery_model"] not in DELIVERY_MODELS:
                raise InterviewError(400, f"delivery_model must be one of {', '.join(DELIVERY_MODELS)}.")
            out["delivery_model"] = record["delivery_model"]
        if record.get("next_stage") is not None:
            if record["next_stage"] not in NEXT_STAGES:
                raise InterviewError(400, f"next_stage must be one of {', '.join(NEXT_STAGES)}.")
            out["next_stage"] = record["next_stage"]
        out["scope"] = _text(record.get("scope"), "The approved scope", required=False)
        out["review_date"] = _date(record.get("review_date"), "The review or expiry date")
        out["needs_resources"] = bool(record.get("needs_resources"))
    if status == "pilot_approved":
        pilot = record.get("pilot") if isinstance(record.get("pilot"), Mapping) else {}
        out["pilot"] = {f: _text(pilot.get(f), f"The pilot's {f.replace('_', ' ')}") for f in PILOT_FIELDS}
    return {key: value for key, value in out.items() if value is not None}


def _inform_champion(meta: Mapping, who: Mapping, *, iid: str, status: str, conditions: list, note: str | None) -> None:
    """D.4: the CoE informs the Owner and the Champion. The Champion is the one who referred it, if any."""
    champion = ((meta.get("referral") or {}).get("by") or {}).get("email")
    if champion and champion not in (who.get("email"), meta.get("owner_email")):
        notify.decision(champion, iid=iid, title=meta.get("title") or "an initiative", status=status,
                        reviewer=who.get("name") or "The AI CoE", conditions=conditions, note=note)


def review_decide(claims: Mapping, iid: str, decision: Any, conditions: Any = None, note: Any = None,
                  record: Any = None) -> dict:
    rev, meta, k, pack = _for_review(claims, iid)
    status = DECISIONS.get(str(decision or ""))
    if status is None:
        raise InterviewError(400, f"decision must be one of {', '.join(DECISIONS)}.")
    if _employee_round(meta):
        raise InterviewError(409, _busy(meta))
    if meta.get("status") == "out_of_scope":
        raise InterviewError(409, "This initiative goes to another process; it can't be decided here.")
    if not can_decide(rev, meta):
        raise InterviewError(403, "This initiative was referred to the AI CoE; the CoE decides it now.")
    at_committee = meta.get("status") == "committee"
    if at_committee and decision not in COMMITTEE_DECISIONS:
        raise InterviewError(409, "It is with the AI Committee: record the Committee's outcome (approve, approve "
                                  "with conditions, a pilot, request changes, defer or reject).")
    if decision == "committee_changes" and not at_committee:
        raise InterviewError(409, "Only an initiative with the AI Committee can be returned to the AI CoE.")
    if decision in ("limited_pilot", "to_committee", "committee_changes") and not _is_coe(rev):
        raise InterviewError(403, "Only the AI CoE approves a pilot, refers to the AI Committee or records its "
                                  "decisions.")
    if status == "committee":
        return _to_committee(rev, meta, k, pack, iid, note)
    if decision == "committee_changes":
        return _committee_changes(rev, meta, k, pack, iid, note, record)
    if status == "referred":
        return _refer(rev, meta, k, pack, iid, note)
    if status in GO_AHEAD_STATUSES and not role_may_approve(rev, meta):
        raise InterviewError(403, "Tier 2 and 3 initiatives, and risk levels L3 to L8, are decided by the AI CoE. "
                                  "Refer it to the AI CoE.")
    # The employee's confirmation comes first: until they click "I confirm" they may still change answers, so the
    # reviewer decides nothing yet, not even the deep dive. "Building" follows an approval.
    if status != "pilot" and not meta.get("declaration"):
        raise InterviewError(409, "The employee hasn't confirmed the details yet; decide once they have.")
    if status == "deep_dive":
        return start_deep_dive(claims, iid, note)
    if status in ("approved", "conditional", "pilot_approved") and not can_approve(meta, pack):
        raise InterviewError(409, "This idea needs the deep dive before it can be approved.")
    if status in APPROVED_STATUSES and signoff.rejected(meta, pack):
        names = ", ".join(signoff.label(pack, a) for a in signoff.rejected(meta, pack))
        raise InterviewError(409, f"{names} did not sign it off. Ask again once it changed, or reject it.")
    if status == "pilot" and signoff.pending(meta, pack):
        names = ", ".join(signoff.label(pack, a) for a in signoff.pending(meta, pack))
        raise InterviewError(409, f"It waits for the specialist sign-offs ({names}) before it is built.")
    if status == "pilot" and meta.get("status") not in APPROVED_STATUSES:
        raise InterviewError(409, "Only an approved initiative can be marked as building.")
    if status == "pilot" and (meta.get("steering") or {}).get("status") == "waiting":
        raise InterviewError(409, "It needs IT or AI CoE resources, so the Strategic Steering Committee prioritizes it "
                                  "before Design. Record the priority first.")
    conds = _conditions(conditions)
    if status == "pilot" and not conds:
        conds = list((meta.get("review") or {}).get("conditions") or [])   # the approval's conditions still apply
    if status == "conditional" and not conds:
        raise InterviewError(400, "Add at least one condition.")
    # The Committee's rationale is always recorded (D.4); a rejection or deferral always says why.
    note = _text(note, "A note", required=status in ("rejected", "deferred") or at_committee)
    who = _who(rev)
    if status == "pilot":       # building: the approval's record (delivery model, scope, pilot terms...) still holds
        fields_kept = {key: value for key, value in (meta.get("review") or {}).items()
                       if key not in ("decision", "status", "conditions", "note", "by", "at")}
    else:
        fields_kept = _record(rev, status, record, at_committee=at_committee)
    review = {**fields_kept, "decision": decision, "status": status, "conditions": conds, "note": note, "by": who,
              "at": lg._now()}
    told = conds
    if status in APPROVED_STATUSES:
        # Approved while specialist sign-offs are open: conditional until they are in (signoff.apply).
        status, review = signoff.review_fields(meta, pack, review)
        told = conds + [f"Sign-off from {signoff.label(pack, a)}" for a in review["pending_signoffs"]]
    extra: dict = {}
    if status in APPROVED_STATUSES:
        # B.4: IT or CoE resources (a CoE-led delivery always needs them) -> the Steering Committee prioritizes first.
        needs = review.get("needs_resources") or review.get("delivery_model") == "coe_led"
        kept = meta.get("steering") if (meta.get("steering") or {}).get("status") == "prioritized" else None
        extra["steering"] = (kept or {"status": "waiting", "since": review["at"]}) if needs else None
    elif status in ("rejected", "deferred"):
        extra["steering"] = None
    if at_committee:
        extra["committee"] = {**(meta.get("committee") or {}), "decided_at": review["at"]}
    record_log = {key: value for key, value in fields_kept.items() if key != "body"}
    meta = lg.update_meta(iid, status=status, review=review, **extra,
                          history=assessment.history_with(meta, "decision", who, decision=decision, status=status,
                                                          conditions=conds or None, note=note,
                                                          body=fields_kept.get("body"), **record_log))
    notify.decision(meta.get("owner_email"), iid=iid, title=meta.get("title") or "your request", status=status,
                    reviewer=who.get("name") or "The AI team", conditions=told, note=note)
    _inform_champion(meta, who, iid=iid, status=status, conditions=told, note=note)
    # Approved for Power Platform: the agent writes the build checklist (once; the owner can ask again). Never raises.
    if status in APPROVED_STATUSES and not meta.get("pp_guide"):
        pp_guide.start(iid)
        meta = lg.get_meta(iid) or meta
    return _detail(rev, meta, k, pack, lg.get_ledger(iid))


def _refer(rev: Mapping, meta: Mapping, k: Any, pack: Any, iid: str, note: Any) -> dict:
    """Policy D.2: the Champion records "refer to the AI CoE". The initiative stays open, in the CoE's queue.
    No declaration is needed: the CoE waits for it before its own decision."""
    if not can_refer(rev, meta):
        if _is_coe(rev):
            raise InterviewError(403, "Only a BU AI Champion refers an initiative to the AI CoE.")
        raise InterviewError(409, "Only an open initiative that wasn't referred yet can be referred.")
    note = _text(note, "A note", required=False)
    who = _who(rev)
    # Kept apart from `review` (the final decision): the CoE still opens the deep dive, asks, approves or rejects.
    referral = {"note": note, "by": who, "at": lg._now(), "from_status": meta.get("status")}
    meta = lg.update_meta(iid, status="referred", referral=referral,
                          history=assessment.history_with(meta, "decision", who, decision="refer", status="referred",
                                                          note=note))
    notify.decision(meta.get("owner_email"), iid=iid, title=meta.get("title") or "your request", status="referred",
                    reviewer=who.get("name") or "Your BU AI Champion", conditions=[], note=note)
    return _detail(rev, meta, k, pack, lg.get_ledger(iid))


def _to_committee(rev: Mapping, meta: Mapping, k: Any, pack: Any, iid: str, note: Any) -> dict:
    """D.3: the CoE refers it to the AI Committee (strategic, high-risk, high-cost, cross-BU, a new platform, or beyond
    its delegated authority). It stays open, at the Committee, until the CoE records the Committee's outcome."""
    if meta.get("status") not in OPEN_STATUSES or meta.get("status") == "committee":
        raise InterviewError(409, "Only an open initiative can be referred to the AI Committee.")
    if not meta.get("declaration"):
        raise InterviewError(409, "The employee hasn't confirmed the details yet; refer it once they have.")
    note = _text(note, "A note", required=False)
    who = _who(rev)
    committee = {"at": lg._now(), "by": who, "note": note}
    meta = lg.update_meta(iid, status="committee", committee=committee,
                          history=assessment.history_with(meta, "decision", who, decision="to_committee",
                                                          status="committee", note=note))
    notify.decision(meta.get("owner_email"), iid=iid, title=meta.get("title") or "your request", status="committee",
                    reviewer=who.get("name") or "The AI CoE", conditions=[], note=note)
    _inform_champion(meta, who, iid=iid, status="committee", conditions=[], note=note)
    return _detail(rev, meta, k, pack, lg.get_ledger(iid))


def _committee_changes(rev: Mapping, meta: Mapping, k: Any, pack: Any, iid: str, note: Any, record: Any) -> dict:
    """D.4 "request changes": the Committee returns it to the CoE for clarification or revision. Recorded by the CoE,
    with what to change and the meeting date."""
    note = _text(note, "What the Committee asks to change")
    meeting = _date((record if isinstance(record, Mapping) else {}).get("meeting_date"),
                    "The Committee meeting date", required=True)
    who = _who(rev)
    committee = {**(meta.get("committee") or {}), "returned_at": lg._now(), "returned_note": note,
                 "meeting_date": meeting}
    meta = lg.update_meta(iid, status="referred", committee=committee,
                          history=assessment.history_with(meta, "decision", who, decision="committee_changes",
                                                          status="referred", note=note, body="committee",
                                                          meeting_date=meeting))
    notify.decision(meta.get("owner_email"), iid=iid, title=meta.get("title") or "your request",
                    status="committee_changes", reviewer=who.get("name") or "The AI CoE", conditions=[], note=note)
    _inform_champion(meta, who, iid=iid, status="committee_changes", conditions=[], note=note)
    return _detail(rev, meta, k, pack, lg.get_ledger(iid))


def review_prioritize(claims: Mapping, iid: str, priority: Any, quarter: Any = None, note: Any = None) -> dict:
    """B.4: an approved initiative that needs IT or CoE resources is prioritized by the Strategic Steering Committee
    before Design. The CoE records the priority (and the planning quarter); it can record it again later."""
    rev, meta, k, pack = _for_review(claims, iid)
    if not _is_coe(rev):
        raise InterviewError(403, "Only the AI CoE records the Strategic Steering Committee's priority.")
    steering = meta.get("steering") or {}
    if not steering or meta.get("status") not in APPROVED_STATUSES | {"pilot"}:
        raise InterviewError(409, "Only an approved initiative that needs IT or AI CoE resources is prioritized.")
    if priority not in PRIORITIES:
        raise InterviewError(400, f"priority must be one of {', '.join(PRIORITIES)}.")
    quarter = _text(quarter, "The quarter", required=False)
    note = _text(note, "A note", required=False)
    who = _who(rev)
    steering = {**steering, "status": "prioritized", "priority": priority, "quarter": quarter, "note": note,
                "by": who, "at": lg._now()}
    meta = lg.update_meta(iid, steering=steering,
                          history=assessment.history_with(meta, "prioritized", who, priority=priority,
                                                          quarter=quarter, note=note))
    notify.decision(meta.get("owner_email"), iid=iid, title=meta.get("title") or "your request",
                    status="prioritized", reviewer=who.get("name") or "The AI CoE", conditions=[], note=note)
    return _detail(rev, meta, k, pack, lg.get_ledger(iid))


SIGNOFF_OPS = ("request", "record", "add", "remove")


def _signoff_open(meta: Mapping) -> bool:
    """Sign-offs are asked while it is open or approved; not once it was rejected, deferred or sent elsewhere."""
    return not _employee_round(meta) and meta.get("status") in OPEN_STATUSES | APPROVED_STATUSES | {"pilot"}


def review_signoff(claims: Mapping, iid: str, op: Any, approver: Any, outcome: Any = None, note: Any = None,
                   conditions: Any = None) -> dict:
    """The CoE involves the specialists (policy D.3): `request` a sign-off link (returned as `signoff_link`, and
    emailed when the pack has the address), `record` an outcome given elsewhere (ServiceNow, email), `add` an optional
    specialist (Privacy, Legal...) or `remove` one it added that hasn't answered."""
    rev, meta, k, pack = _for_review(claims, iid)
    if not _is_coe(rev):
        raise InterviewError(403, "Only the AI CoE involves the specialists.")
    if op not in SIGNOFF_OPS:
        raise InterviewError(400, f"op must be one of {', '.join(SIGNOFF_OPS)}.")
    if approver not in signoff.specialists(pack):
        raise InterviewError(400, "Unknown specialist.")
    if not _signoff_open(meta):
        if _employee_round(meta):
            raise InterviewError(409, _busy(meta))
        raise InterviewError(409, "Sign-offs are asked while the initiative is open or approved.")
    who = _who(rev)
    listed = approver in signoff.listed(meta, pack)
    link = None
    if op == "add":
        if listed:
            raise InterviewError(409, "This specialist is already on the list.")
        meta = signoff.add(iid, meta, approver, who)
    elif op == "remove":
        if approver in signoff.required(meta, pack):
            raise InterviewError(409, "The risk level makes this sign-off mandatory.")
        if not listed or signoff.state(meta, approver).get("status") in signoff.OUTCOMES:
            raise InterviewError(409, "Only a specialist you added who hasn't answered can be removed.")
        meta = signoff.remove(iid, meta, approver, who)
    elif op == "request":
        _item, token = router.request_signoff(iid, meta, pack, approver, title=meta.get("title") or "an initiative",
                                              requester=who.get("name") or "The AI CoE")
        meta = signoff.mark_requested(iid, meta, approver, request_id=_item["request_id"], who=who,
                                      added=not listed)
        link = {"approver": approver, "path": f"/interview/answer/{token}", "emailed": bool(_item.get("emailed"))}
    else:
        if outcome not in signoff.OUTCOMES:
            raise InterviewError(400, f"outcome must be one of {', '.join(signoff.OUTCOMES)}.")
        conds = signoff.conditions(conditions)
        if outcome == signoff.CONDITIONAL and not conds:
            raise InterviewError(400, "Add at least one condition.")
        # Where it was given (a ServiceNow ticket, an email) and who gave it.
        note = _text(note, "Who signed it off and where", minimum=REASON_MIN)
        if not listed:
            meta = signoff.add(iid, meta, approver, who)
        rid = signoff.state(meta, approver).get("request_id")
        meta = signoff.apply(iid, meta, pack, approver, outcome, by=who, via="recorded", note=note, conditions=conds)
        if rid:
            router.close_open(iid, rid)
    out = _detail(rev, meta, k, pack, lg.get_ledger(iid))
    if link:
        out["signoff_link"] = link
    return out


def review_override_tier(claims: Mapping, iid: str, tier: Any, reason: Any) -> dict:
    rev, meta, k, pack = _for_review(claims, iid)
    if _employee_round(meta):
        raise InterviewError(409, _busy(meta))
    try:
        new = int(tier)
    except (TypeError, ValueError):
        new = 0
    if new not in (1, 2, 3):
        raise InterviewError(400, "tier must be 1, 2 or 3.")
    reason = _text(reason, "A reason for the change", minimum=REASON_MIN)
    if meta.get("tier") is None:
        raise InterviewError(409, "This initiative is out of scope; it has no tier to change.")
    current = int(meta["tier"])
    if new == current:
        raise InterviewError(400, f"The review level is already {current}.")
    if current == 3 and new < 3 and rev["role"] != "coe":
        raise InterviewError(403, "Only the central AI team can lower a tier 3 initiative.")
    # Policy section 4: the owner or Champion proposes the tier; only the AI CoE (or the Committee) changes it.
    # A Champion may raise it (one aspect of a higher tier is enough), never lower it.
    if new < current and rev["role"] != "coe":
        raise InterviewError(403, "Only the AI CoE can lower a tier. A BU AI Champion can only raise it.")
    who = _who(rev)
    # `role`: only the central AI team's override decides whether an idea still needs the deep dive (_policy_tier).
    override = {"tier": new, "reason": reason, "by": who, "role": rev["role"], "at": lg._now(), "from": current}
    meta = {**meta, "tier_override": override}
    ledger, fields = assessment.recompute(iid, meta, k, pack, lg.get_ledger(iid))
    fields["history"] = assessment.history_with(meta, "tier_override", who, **{"from": current, "to": new},
                                                computed=fields.get("tier_computed"), reason=reason)
    meta = lg.update_meta(iid, tier_override=override, **fields)
    if new != current and meta.get("phase") != 1:      # phase 1 never shows the employee a review level
        notify.tier_changed(meta.get("owner_email"), iid=iid, title=meta.get("title") or "your request", tier=new,
                            reason=reason, reviewer=who.get("name") or "The AI team")
    return _detail(rev, meta, k, pack, ledger)


def review_ask(claims: Mapping, iid: str, text: Any) -> dict:
    rev, meta, k, pack = _for_review(claims, iid)
    if _employee_round(meta):
        raise InterviewError(409, _busy(meta))
    text = _text(text, "The question")
    who = _who(rev)
    name = who.get("name") or "The reviewer"
    turn = lg.append_turn(iid, "agent", f"**{name} (reviewer) asks:** {text}")
    fields = {"pending_question": {"text": text, "by": who, "at": lg._now(), "turn": turn},
              "history": assessment.history_with(meta, "question", who, text=text)}
    if meta.get("status") in SUBMITTED_STATUSES:
        fields["status"] = "in_review"
    meta = lg.update_meta(iid, **fields)
    notify.question(meta.get("owner_email"), iid=iid, title=meta.get("title") or "your request", reviewer=name,
                    text=text)
    return _detail(rev, meta, k, pack, lg.get_ledger(iid))


def _has_classification(meta: Mapping) -> bool:
    return meta.get("status") != "draft" or classify.deep_dive_done(meta) or bool(meta.get("deep_dive"))


def review_similar(claims: Mapping, iid: str) -> dict:
    """Check for similar initiatives again (after this request; the detail comes back "pending")."""
    rev, meta, k, pack = _for_review(claims, iid)
    if not similar.submitted(meta):
        raise InterviewError(409, "Similar initiatives are checked once the employee submits.")
    if (meta.get("similar") or {}).get("status") == "pending":
        raise InterviewError(409, "The check is already running.")
    similar.start(iid, by=_who(rev))
    return _detail(rev, lg.get_meta(iid) or meta, k, pack, lg.get_ledger(iid))


def review_classify(claims: Mapping, iid: str) -> dict:
    """Run the platform recommendation again (after this request)."""
    rev, meta, k, pack = _for_review(claims, iid)
    if not _has_classification(meta):
        raise InterviewError(409, "The platform recommendation is available once the employee submits.")
    if _employee_round(meta):
        raise InterviewError(409, _busy(meta))
    if (meta.get("classification") or {}).get("status") == "pending":
        raise InterviewError(409, "The recommendation is already running.")
    classify.start(iid, by=_who(rev))
    return _detail(rev, lg.get_meta(iid) or meta, k, pack, lg.get_ledger(iid))


def review_request_link(claims: Mapping, iid: str, request_id: Any) -> dict:
    """POC routing without email: the reviewer copies the owner's link and sends it themselves."""
    rev, meta, _k, _pack = _for_review(claims, iid)
    try:
        token = router.new_link(iid, str(request_id or ""))
    except router.RequestError as exc:
        raise InterviewError(exc.status, exc.message)
    lg.update_meta(iid, history=assessment.history_with(meta, "link", _who(rev), request_id=request_id))
    return {"path": f"/interview/answer/{token}"}


# ── Employee follow-ups ──────────────────────────────────────────────────────────────────────
def reply(claims: Mapping, iid: str, message: Any) -> dict:
    """The employee answers the reviewer's open question. Returns the resume TurnResponse."""
    meta, k, pack = orchestrator._load(claims, iid)
    pending = meta.get("pending_question")
    if not pending:
        raise InterviewError(409, "There is no open question from the reviewer.")
    message = _text(message, "message")
    lg.append_turn(iid, "user", message)
    who = assessment.actor(claims)
    meta = lg.update_meta(iid, pending_question=None,
                          history=assessment.history_with(meta, "reply", who, text=message,
                                                          question=pending.get("text")))
    to = (pending.get("by") or {}).get("email")
    notify.reply(to, iid=iid, title=meta.get("title") or "an initiative", employee=who.get("name") or "The employee",
                 text=message)
    return orchestrator._current(iid, meta, k, pack)


# Market scan (Nov 2026): the employee's one-tap declaration on the end screen. The wording lives in the frontend
# (i18n `result.declaration*`); bump the version when it changes, so reviewers know which text was confirmed.
DECLARATION_VERSION = "2026-11"


def declare(claims: Mapping, iid: str) -> dict:
    """The employee confirms the details are accurate, no production data or credentials were used, and they are
    accountable for the initiative. Idempotent: a second call keeps the first confirmation."""
    meta, k, pack = orchestrator._load(claims, iid)
    if meta.get("status") == "draft":
        raise InterviewError(409, "Submit the request before confirming the declaration.")
    if not meta.get("declaration"):
        who = assessment.actor(claims)
        meta = lg.update_meta(iid, declaration={"at": lg._now(), "by": who, "version": DECLARATION_VERSION},
                              history=assessment.history_with(meta, "declaration", who,
                                                              version=DECLARATION_VERSION))
    return orchestrator._current(iid, meta, k, pack)


def reassess_options(pack: Any) -> dict:
    custom = (pack.raw or {}).get("reassess")
    return dict(custom) if isinstance(custom, Mapping) and custom else DEFAULT_REASSESS


def _criteria_questions(pack: Any, criteria: Iterable[str]) -> list[str]:
    out: list[str] = []
    for cid in criteria:
        try:
            # `reassess` names the questions to re-ask when a criterion only reads some of its `fed_by` as a
            # qualifier (scope_users reads acting / sensitive data; "shared wider" re-asks the audience).
            c = pack.criterion(cid)
            out += list(c.get("reassess") or c.get("fed_by") or [])
        except kn.KnowledgeError:
            log.warning("interview: reassess names unknown criterion %r", cid)
    return list(dict.fromkeys(out))


def reassess(claims: Mapping, iid: str, changes: Any) -> dict:
    """Re-open a submitted initiative for what changed: only the affected criteria's answers go back to
    "needs confirmation" (the planner re-asks them, typically one confirm card), new modules open as usual, and the
    tier is recomputed when it finishes. A reviewer's override and decision are cleared (kept in history)."""
    meta, k, pack = orchestrator._load(claims, iid)
    if meta.get("status") == "draft":
        raise InterviewError(409, "This initiative is still open; just keep answering.")
    options = reassess_options(pack)
    if isinstance(changes, str):
        changes = [changes]
    changes = [c for c in dict.fromkeys(changes or []) if isinstance(c, str)]
    unknown = [c for c in changes if c not in options]
    if not changes or unknown:
        raise InterviewError(400, f"changes must be some of: {', '.join(options)}.")

    ledger = lg.get_ledger(iid)
    qids = _criteria_questions(pack, [c for ch in changes for c in options[ch].get("criteria") or []])
    applicable = orchestrator._applicable(k, pack, ledger, meta.get("tier"))
    turn_no = int(meta.get("turn_count") or 0) + 1
    rows = [{"question_id": q, "status": gating.NEEDS_CONFIRMATION, "source": "user_message",
             "evidence": {"reassess": changes, "turn": turn_no, "quote": ""}}
            for q in qids if q in k.questions and q in applicable
            and gating.row_status(ledger.get(q)) in profile.FILLED]
    ledger = orchestrator._write(iid, ledger, rows)

    who = assessment.actor(claims)
    language = i18n.norm_lang(meta.get("language"))
    labels = [i18n.pick(options[c], "label", language) or c for c in changes]
    fields = {
        "status": "draft", "last_asked": [], "unanswered": 0, "pending_question": None,
        "tier_override": None, "review": None,
        "budget": planner.questions_asked(ledger) + REASSESS_BUDGET,
        "reassessment": {"changes": changes, "at": lg._now(), "from_status": meta.get("status"),
                         "from_tier": meta.get("tier")},
        "history": assessment.history_with(meta, "reassess", who, changes=changes, reopened=[r["question_id"] for r in rows],
                                           from_status=meta.get("status"), from_tier=meta.get("tier"),
                                           dropped_override=meta.get("tier_override")),
    }
    meta = lg.update_meta(iid, **fields)
    changed = "; ".join(labels)
    lg.append_turn(iid, "agent", i18n.t("reassess.intro", language,
                                        changes=changed.lower() if language == "en" else changed))
    return orchestrator._advance(iid, meta, k, pack, ledger, message=changed, language=language, started=None)


def continue_interview(claims: Mapping, iid: str) -> dict:
    """The employee answers the questions the interview handed to the review when it stopped on its budget.
    Only those leftovers reopen (rows routed to a real owner stay with them); answers already given, the reviewer's
    level override and open question are kept. The initiative goes back to draft for the round and is submitted
    again when it finishes; anything still left goes back to the review, and "Continue" is offered again."""
    meta, k, pack = orchestrator._load(claims, iid)
    if meta.get("status") not in OPEN_STATUSES:
        raise InterviewError(409, "Only a submitted request that has no decision yet can be continued.")
    if meta.get("review"):
        raise InterviewError(409, "A reviewer already decided on this request.")
    ledger = lg.get_ledger(iid)
    leftovers = orchestrator.leftover_ids(ledger)
    if not leftovers:
        raise InterviewError(409, "There are no open questions left to answer.")
    rows = [{"question_id": q, "status": gating.EMPTY, "value": None, "note": None, "routed_to": None,
             "source": "user_message", "confidence": None, "evidence": None} for q in leftovers]
    ledger = orchestrator._write(iid, ledger, rows)

    who = assessment.actor(claims)
    language = i18n.norm_lang(meta.get("language"))
    meta = lg.update_meta(
        iid, status="draft", last_asked=[], unanswered=0, leftovers=0,
        budget=planner.questions_asked(ledger) + CONTINUE_BUDGET,
        continued={"at": lg._now(), "from_status": meta.get("status"), "open": len(leftovers)},
        history=assessment.history_with(meta, "continue", who, reopened=len(leftovers),
                                        from_status=meta.get("status")))
    lg.append_turn(iid, "agent", i18n.t("continue.intro", language, n=len(leftovers)))
    return orchestrator._advance(iid, meta, k, pack, ledger, message="", language=language, started=None)


# ── Phase 2: the deep dive ───────────────────────────────────────────────────────────────────
def _deep_dive_budget(pack: Any, tier: int | None) -> int:
    table = (pack.raw or {}).get("deep_dive_budget") or DEEP_DIVE_BUDGET
    value = table.get(tier) if tier is not None else None
    if value is None and tier is not None:
        value = table.get(str(tier))
    try:
        return int(value) if value is not None else DEEP_DIVE_BUDGET[3]
    except (TypeError, ValueError):
        return DEEP_DIVE_BUDGET[3]


def _phase1_hints(k: Any, ledger: Mapping) -> list[dict]:
    """Rows the deep dive can start from instead of asking cold: where the employee said they'd use it (CP0) becomes
    the Copilot product to confirm (CP1), when Copilot is the tool and CP1 is still empty."""
    cp0 = gating.row_value(ledger.get("CP0"))
    st2 = gating.row_value(ledger.get("ST2"))
    guess = CP0_TO_CP1.get(cp0) if isinstance(cp0, str) else None
    if not guess or st2 != "existing_copilot" or "CP1" not in k.questions:
        return []
    if gating.row_status(ledger.get("CP1")) != gating.EMPTY:
        return []
    return [{"question_id": "CP1", "value": guess, "status": gating.NEEDS_CONFIRMATION, "source": "pattern",
             "confidence": 0.6, "evidence": {"quote": "", "from": "CP0"}}]


def start_deep_dive(claims: Mapping, iid: str, note: Any = None) -> dict:
    """The reviewer read the idea (phase 1) and decided to go ahead: reopen the same initiative as phase 2, the deep
    dive. Every question now counts; the planner asks what is still open (platform, permissions, classification,
    operations...), and "not sure" answers go to their owners (IT, security, the site owner) as usual. When it
    finishes, the initiative is submitted again for the final decision."""
    rev, meta, k, pack = _for_review(claims, iid)
    if meta.get("phase") != 1 or meta.get("status") not in OPEN_STATUSES:
        raise InterviewError(409, "Only an idea waiting for a decision can move on to the deep dive.")
    note = _text(note, "A note", required=False)
    who = _who(rev)
    planner.use_phase(2)
    ledger = lg.get_ledger(iid)
    ledger = orchestrator._write(iid, ledger, _phase1_hints(k, ledger))
    language = i18n.norm_lang(meta.get("language"))
    tier = meta.get("tier")
    fields = {
        "status": "draft", "phase": 2, "last_asked": [], "unanswered": 0, "leftovers": 0,
        "budget": planner.questions_asked(ledger) + _deep_dive_budget(pack, tier),
        "review": None, "pending_question": None,
        # The idea-stage confirmation covered phase-1 answers only: the employee confirms again after the deep dive
        # (the old one stays in the history).
        "declaration": None,
        "deep_dive": {"at": lg._now(), "by": who, "note": note, "from_tier": tier},
        "history": assessment.history_with(meta, "deep_dive", who, note=note, from_tier=tier),
    }
    # Leftovers handed to the champion at the end of phase 1 are asked again now.
    reopen = [{"question_id": q, "status": gating.EMPTY, "value": None, "note": None, "routed_to": None,
               "source": "user_message", "confidence": None, "evidence": None}
              for q in orchestrator.leftover_ids(ledger)]
    ledger = orchestrator._write(iid, ledger, reopen)
    meta = lg.update_meta(iid, **fields)
    name = who.get("name") or i18n.t("phase.reviewer", language)
    intro = i18n.t("phase.intro", language, name=name)
    if note:
        intro = f"{intro}\n\n> {note}"
    lg.append_turn(iid, "agent", intro)
    notify.decision(meta.get("owner_email"), iid=iid, title=meta.get("title") or "your request", status="deep_dive",
                    reviewer=who.get("name") or "The AI team", conditions=[], note=note)
    orchestrator._advance(iid, meta, k, pack, ledger, message="", language=language, started=None)
    return _detail(rev, lg.get_meta(iid), k, pack, lg.get_ledger(iid))


# ── PDF ──────────────────────────────────────────────────────────────────────────────────────
PDF_URL_SECONDS = 300


def pdf_link(claims: Mapping, iid: str) -> dict:
    """The owner, or a reviewer in scope, gets a presigned link to a fresh one-page PDF."""
    from backend.interview import pdf

    sub = orchestrator._sub(claims)
    if not iid:
        raise InterviewError(400, "initiative_id is required.")
    meta = lg.get_meta(iid)
    if meta is None:
        raise InterviewError(404, "Initiative not found.")
    if meta.get("owner_sub") != sub:
        rev = reviewer(claims)
        if (meta.get("status") == "draft" and not _employee_round(meta)) or not in_scope(rev, meta):
            raise InterviewError(403, "This initiative belongs to someone else.")
    if not config.UPLOADS_BUCKET:
        raise InterviewError(500, "PDF storage is not configured (UPLOADS_BUCKET).")
    k = kn.load_knowledge()
    pack = kn.load_pack(meta.get("policy_pack") or "default")
    ledger = lg.get_ledger(iid)
    body = pdf.render(meta, ledger, k, pack, status=_review_status(meta))
    key = f"{config.INTERVIEW_PDF_PREFIX}{iid}/{iid}-{lg._now().replace(':', '')}.pdf"
    s3 = pdf.s3_client()
    s3.put_object(Bucket=config.UPLOADS_BUCKET, Key=key, Body=body, ContentType="application/pdf")
    url = s3.generate_presigned_url(
        "get_object",
        Params={"Bucket": config.UPLOADS_BUCKET, "Key": key,
                "ResponseContentDisposition": f'attachment; filename="{iid}.pdf"'},
        ExpiresIn=PDF_URL_SECONDS,
    )
    return {"url": url, "expires_in": PDF_URL_SECONDS}
