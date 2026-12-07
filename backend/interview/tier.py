"""AI Initiative Interview: the tier engine (pure, no I/O, no LLM).

    result = compute_tier(k, pack, ledger)   # TierResult
    explain(result, lang="en")               # ["Tier 3 because it sees people's personal details."]

How the tier is set (knowledge map, *Tier mapping*):
1. **Scope gate first.** If any scope-gate rule matches, the initiative is out of scope: no tier, the gate's route.
2. **Each criterion** walks its rules top-down; the first matching rule sets its level, reason and the question that
   triggered it. No match means level 1.
3. **Unsure counts as higher.** A rule that an `unsure` or `routed` answer could trigger is counted as matched
   (worst case). The criterion is marked provisional, with the reason "to confirm: ...".
   A rule whose pack threshold is a null placeholder cannot fire; it is listed under `to_confirm` instead.
   Empty answers do not raise the tier: they are still to be asked, and the planner asks first what could raise it.
4. **Combine** with the pack's rule (`highest`).

Only applicable questions count: a module question whose module is closed is ignored. Module gating can depend on
the tier (`tier_at_least`), so the tier is recomputed until it is stable.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from typing import Any

from backend.interview import gating, i18n, risk
from backend.interview.gating import Pending

DEFAULT_OWNER = "champion"
# Flags that withdraw the "start now" lanes: a possibly restricted use waits for the AI team and legal.
NO_LANE_FLAGS = frozenset({"restricted_use"})


@dataclass
class TierResult:
    tier: int | None                    # 1/2/3, or None when out of scope
    provisional: bool                   # the tier rests on an unsure/routed answer or a placeholder threshold
    in_scope: bool
    scope_gate: str | None              # e.g. "customer_facing" when out of scope
    criteria: list[dict]                # [{criterion, name, level, label, reason, source_question, provisional, flag}]
    route: dict                         # pack.routes[tier] (+ "tier"), or the scope gate's route
    flags: list[str] = field(default_factory=list)          # e.g. ["coe_review"]
    fast_lane: dict | None = None       # pack lanes.fast_lane, when enabled and tier > 1
    safe_lane: dict | None = None       # pack lanes.explore, when enabled and tier > 1
    to_confirm: list[dict] = field(default_factory=list)    # [{question_id, criterion, level, reason, kind, owner}]
    open_items: list[dict] = field(default_factory=list)    # [{question_id, label, owner, status}] routed/unsure rows
    gate_reason: str | None = None      # plain reason of the matching scope gate
    gate_reason_he: str | None = None   # the same in Hebrew (pack `reason_he`), when the pack has it
    risk: dict | None = None            # the pack's risk level L1-L8 (risk.py), when it has `risk_levels`

    def to_dict(self) -> dict:
        return asdict(self)


# ── Helpers ──────────────────────────────────────────────────────────────────────────────────
def _owner(k: Any, qid: str, row: Mapping | None) -> str:
    routed_to = (row or {}).get("routed_to")
    q = k.questions.get(qid)
    return routed_to or (q.route_owner if q else None) or DEFAULT_OWNER


def _strip_period(text: str) -> str:
    return text.strip().rstrip(".")


def _lower_first(text: str) -> str:
    if len(text) > 1 and text[1].isupper():  # keep acronyms ("AI", "HR")
        return text
    return text[:1].lower() + text[1:]


def _view(k: Any, ledger: Mapping, applicable: set[str]) -> dict:
    return {qid: row for qid, row in ledger.items() if qid in applicable and qid in k.questions}


# ── Scoring ──────────────────────────────────────────────────────────────────────────────────
def _scope_gate(pack: Any, view: Mapping, ctx: Mapping, to_confirm: list) -> tuple[dict, str | None] | None:
    for c in pack.criteria:
        for rule in c.get("rules") or []:
            if "scope_gate" not in rule:
                continue
            hit = gating.evaluate(rule["when"], view, ctx)
            if hit is True:
                qid = gating.trigger_question(rule["when"], view, ctx)
                # A scope gate ends the interview, so it fires only on what the employee said or confirmed. A value
                # the model guessed ("sales orders" read as customer-facing) is asked back first.
                if qid and gating.row_status(view.get(qid)) != gating.CONFIRMED:
                    hit = Pending("answer", qid)
                else:
                    return rule, qid
            if isinstance(hit, Pending):
                to_confirm.append({
                    "question_id": hit.question_id, "criterion": c["id"], "level": None,
                    "reason": rule["reason"], "reason_he": rule.get("reason_he"), "kind": "scope_gate", "owner": None,
                })
    return None


def _score_criterion(c: dict, view: Mapping, ctx: Mapping, to_confirm: list) -> dict:
    levels = c.get("levels") or {}
    entry = {
        "criterion": c["id"], "name": c.get("name", c["id"]), "level": 1, "label": levels.get(1),
        "reason": None, "reason_he": None, "source_question": None, "provisional": False, "flag": None,
    }
    waiting_thresholds = []
    for rule in c.get("rules") or []:
        if "scope_gate" in rule:
            continue
        hit = gating.evaluate(rule["when"], view, ctx)
        if hit is False:
            continue
        if isinstance(hit, Pending) and hit.kind == "threshold":
            waiting_thresholds.append((rule, hit))
            continue
        pending = isinstance(hit, Pending)
        entry.update(
            level=rule["level"], label=levels.get(rule["level"]),
            reason=("to confirm: " + rule["reason"]) if pending else rule["reason"], reason_he=rule.get("reason_he"),
            source_question=hit.question_id if pending else gating.trigger_question(rule["when"], view, ctx),
            provisional=pending, flag=rule.get("flag"),
        )
        if pending:
            to_confirm.append({
                "question_id": hit.question_id, "criterion": c["id"], "level": rule["level"],
                "reason": rule["reason"], "reason_he": rule.get("reason_he"), "kind": "answer", "owner": None,
            })
        break
    for rule, hit in waiting_thresholds:
        if rule["level"] > entry["level"]:
            entry["provisional"] = True
            to_confirm.append({
                "question_id": hit.question_id, "criterion": c["id"], "level": rule["level"],
                "reason": rule["reason"], "reason_he": rule.get("reason_he"), "kind": "threshold", "owner": None,
            })
    return entry


def _score(k: Any, pack: Any, view: Mapping, ctx: Mapping) -> TierResult:
    to_confirm: list[dict] = []
    gate = _scope_gate(pack, view, ctx, to_confirm)
    if gate is not None:
        rule, qid = gate
        gate_cfg = dict(pack.scope_gates.get(rule["scope_gate"]) or {})
        return TierResult(
            tier=None, provisional=False, in_scope=False, scope_gate=rule["scope_gate"],
            criteria=[{"criterion": next(c["id"] for c in pack.criteria if rule in (c.get("rules") or [])),
                       "name": None, "level": None, "label": None, "reason": rule["reason"],
                       "reason_he": rule.get("reason_he"),
                       "source_question": qid, "provisional": False, "flag": None}],
            route={"id": gate_cfg.get("route"), **gate_cfg}, gate_reason=rule["reason"],
            gate_reason_he=rule.get("reason_he"), to_confirm=to_confirm,
        )

    criteria = [_score_criterion(c, view, ctx, to_confirm) for c in pack.criteria]
    if pack.combine != "highest":  # only "highest" is implemented in the MVP (CONTRACT 1)
        raise NotImplementedError(f"combine rule {pack.combine!r} is not implemented")
    tier = max(e["level"] for e in criteria)
    certain = max((e["level"] for e in criteria if not e["provisional"]), default=1)
    raised_by_threshold = any(t["kind"] == "threshold" and t["level"] > tier for t in to_confirm)
    flags = sorted({e["flag"] for e in criteria if e["flag"]})
    lanes = pack.lanes or {}

    def lane(name: str) -> dict | None:
        cfg = lanes.get(name) or {}
        return dict(cfg) if cfg.get("enabled") and tier > 1 and not NO_LANE_FLAGS & set(flags) else None

    return TierResult(
        tier=tier, provisional=certain < tier or raised_by_threshold, in_scope=True, scope_gate=None,
        criteria=criteria, route={"tier": tier, **dict(pack.routes[tier])}, flags=flags,
        fast_lane=lane("fast_lane"), safe_lane=lane("explore"), to_confirm=to_confirm,
    )


def _open_items(k: Any, view: Mapping) -> list[dict]:
    items = []
    for qid, q in k.questions.items():
        row = view.get(qid)
        status = gating.row_status(row)
        if status in (gating.ROUTED, gating.UNSURE):
            items.append({"question_id": qid, "label": q.plain, "owner": _owner(k, qid, row), "status": status})
    return items


def compute_tier(k: Any, pack: Any, ledger: Mapping) -> TierResult:
    """The provisional tier, its reasons and route, from the ledger and the pack."""
    tier = None
    seen = set()
    while True:
        ctx = gating.make_ctx(ledger, tier, pack)
        view = _view(k, ledger, gating.applicable_questions(k, ledger, ctx))
        result = _score(k, pack, view, ctx)
        # Gating may depend on the tier (tier_at_least): repeat until the tier is stable. Opening a module only adds
        # rows, which can only raise a level, so this settles within three rounds; `seen` guards against cycles.
        if result.tier == tier or result.tier is None or result.tier in seen:
            break
        seen.add(tier)
        tier = result.tier
    for item in result.to_confirm:
        item["owner"] = _owner(k, item["question_id"], ledger.get(item["question_id"])) if item["question_id"] else None
    result.open_items = _open_items(k, view)
    if result.in_scope:
        result.risk = risk.assess(k, pack, view, ctx)
    return result


# ── Explanation ──────────────────────────────────────────────────────────────────────────────
def _reason(entry: Mapping, lang: str) -> str:
    """The pack reason in `lang`, without the "to confirm: " marker and the final period."""
    en = (entry.get("reason") or "").removeprefix("to confirm: ")
    text = i18n.pick({"reason": en, "reason_he": entry.get("reason_he")}, "reason", lang) or ""
    text = _strip_period(text)
    return _lower_first(text) if i18n.norm_lang(lang) == "en" else text


def explain(result: TierResult, lang: str = "en") -> list[str]:
    """Plain sentences for the employee, in English or Hebrew. Reasons come from the pack; question IDs are never
    shown."""
    if not result.in_scope:
        lines = [i18n.pick({"r": result.gate_reason, "r_he": result.gate_reason_he}, "r", lang) or ""]
        message = i18n.pick(result.route, "message", lang)
        if message:
            lines.append(message)
        return [line for line in lines if line]

    tier = result.tier
    if tier == 1:
        lines = [i18n.t("result.tier1", lang)]
    else:
        lines = []
        at_tier = [e for e in result.criteria if e["level"] == tier and e["reason"]]
        settled = any(not e["provisional"] for e in at_tier)
        for e in at_tier:
            if settled and e["provisional"]:
                continue  # the tier is already certain; the pending answer stays an open item
            key = "result.for_now" if e["provisional"] else "result.because"
            line = i18n.t(key, lang, tier=tier, reason=_reason(e, lang))
            if line not in lines:
                lines.append(line)
    for item in result.to_confirm:
        if item["kind"] == "threshold" and item["level"] > tier:
            line = i18n.t("result.no_number", lang, reason=_reason(item, lang))
            if line not in lines:
                lines.append(line)
    return lines
