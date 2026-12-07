"""AI Initiative Interview: the policy's risk level, L1 to L8 (pure, no I/O, no LLM).

    assess(k, pack, view, ctx) -> dict | None

A company pack may refine the three governance tiers into risk levels (Cognyte policy, Appendix C.2/C.3). The level
decides which specialists must approve (for example IT Apps for anything that reads a protected operational system).
It does NOT change the tier: the mapping between Tier 1-3 and L1-L8 is still open (policy O.3), so the reviewer sees
both, and the pack's proposed tier for the level.

Pack section `risk_levels` (none in the default pack: then `assess` returns None):

    protected_systems: [erp, crm, ...]    # DS1 values of the Protected Operational Systems (policy H.1)
    writes: <condition>                   # fallback "it changes data", used when the system card gave no access
    levels:                               # the decision tree, in order; the first level that matches wins
      - id: L8
        protected: write | read           # matches a protected system it writes to / reads
        when: <condition>                 # or a condition (modules.yaml grammar)
        unless: <condition>               # optional: does not match when this is true
        default: true                     # the level when nothing above matched (exactly one)
        tier, name, reason, approvals, requirements, champion (the BU AI Champion may approve it)
    approvers: {id: {label, label_he}}    # who `approvals` names
    requirements: {id: {label, label_he}}

As in the tier engine, "not sure" counts as the worst case: a level that an unsure answer could trigger is chosen,
marked provisional, and the question is listed under `to_confirm` (policy C.3: "not sure: ask the AI CoE").
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from backend.interview import gating, i18n

SYSTEMS_QUESTION = "DS1"
WRITE = "write"


def config(pack: Any) -> dict | None:
    cfg = (getattr(pack, "raw", None) or {}).get("risk_levels")
    return cfg if cfg and cfg.get("levels") else None


def _protected(cfg: Mapping, view: Mapping, ctx: Mapping, mode: str) -> tuple[bool | gating.Pending, list[str]]:
    """Does it read (mode "read") or write (mode "write") a protected system? Returns (hit, the systems it touches).
    Per-system access comes from the system card (DS1 evidence `access`); without it, the pack's `writes` condition."""
    row = view.get(SYSTEMS_QUESTION)
    protected = set(cfg.get("protected_systems") or [])
    if gating.is_unknown(row):
        return gating.Pending("answer", SYSTEMS_QUESTION), []
    picked = [v for v in gating._as_list(gating.row_value(row)) if v in protected]
    if not picked:
        return False, []
    if mode != WRITE:
        return True, picked
    access = ((row or {}).get("evidence") or {}).get("access")
    if isinstance(access, Mapping) and any(s in access for s in picked):
        written = [s for s in picked if access.get(s) == WRITE]
        return bool(written), written
    hit = gating.evaluate(cfg["writes"], view, ctx) if cfg.get("writes") else False
    return hit, picked if hit is not False else []


def _matches(level: Mapping, cfg: Mapping, view: Mapping, ctx: Mapping) -> tuple[bool | gating.Pending, list[str]]:
    systems: list[str] = []
    if "protected" in level:
        hit, systems = _protected(cfg, view, ctx, level["protected"])
    elif "when" in level:
        hit = gating.evaluate(level["when"], view, ctx)
    else:
        return False, []
    if hit is not False and level.get("unless") is not None:
        # Only a definite "yes" rules the level out; an unsure answer leaves the worse reading standing.
        if gating.evaluate(level["unless"], view, ctx) is True:
            return False, []
    return hit, systems


def _labels(ids: list[str], table: Mapping, lang: str) -> list[str]:
    out = []
    for i in ids or []:
        entry = table.get(i) or {}
        out.append(i18n.pick(entry, "label", lang) or i)
    return out


def _system_labels(k: Any, values: list[str], lang: str) -> list[str]:
    q = k.questions.get(SYSTEMS_QUESTION)
    by_value = {o["value"]: o for o in (q.options if q else ())}
    return [i18n.option_label(by_value[v], lang) if v in by_value else v for v in values]


def assess(k: Any, pack: Any, view: Mapping, ctx: Mapping, lang: str = "en") -> dict | None:
    """The first level of the pack's decision tree that applies, with who must approve it and why."""
    cfg = config(pack)
    if cfg is None:
        return None
    to_confirm: list[str] = []
    chosen, systems, pending = None, [], None
    for level in cfg["levels"]:
        if level.get("default"):
            continue
        hit, found = _matches(level, cfg, view, ctx)
        if hit is False:
            continue
        chosen, systems = level, found
        if isinstance(hit, gating.Pending):
            pending = hit
            to_confirm.append(hit.question_id)
        break
    if chosen is None:
        chosen = next(lv for lv in cfg["levels"] if lv.get("default"))
    return render(k, cfg, chosen, systems, provisional=pending is not None, to_confirm=to_confirm, lang=lang)


def render(k: Any, cfg: Mapping, level: Mapping, systems: list[str], *, provisional: bool, to_confirm: list[str],
           lang: str = "en") -> dict:
    approvers, requirements = cfg.get("approvers") or {}, cfg.get("requirements") or {}
    reason = i18n.pick(level, "reason", lang) or ""
    return {
        "level": level["id"],
        "name": i18n.pick(level, "name", lang) or level["id"],
        "tier": level.get("tier"),                                   # the pack's proposed tier (policy O.3, open)
        "reason": ("to confirm: " + reason) if provisional and lang == "en" else reason,
        "provisional": provisional,
        "to_confirm": to_confirm,
        "champion": bool(level.get("champion")),                     # the BU AI Champion may approve it
        "approvals": list(level.get("approvals") or []),
        "approval_labels": _labels(level.get("approvals"), approvers, lang),
        "requirements": list(level.get("requirements") or []),
        "requirement_labels": _labels(level.get("requirements"), requirements, lang),
        "systems": list(systems),
        "system_labels": _system_labels(k, systems, lang),
    }


def localize(k: Any, pack: Any, result: Mapping | None, lang: str) -> dict | None:
    """A stored or computed level (English) in another language, from the pack's texts."""
    cfg = config(pack)
    if not result or cfg is None or i18n.norm_lang(lang) == "en":
        return dict(result) if result else None
    level = next((lv for lv in cfg["levels"] if lv["id"] == result.get("level")), None)
    if level is None:
        return dict(result)
    return render(k, cfg, level, list(result.get("systems") or []), provisional=bool(result.get("provisional")),
                  to_confirm=list(result.get("to_confirm") or []), lang=lang)


def check_config(raw: Mapping, questions: Mapping, where: str, check_condition: Any) -> None:
    """Pack loader hook: the decision tree reads known questions, names known approvers, and has one default."""
    cfg = raw.get("risk_levels")
    if not cfg:
        return
    levels = cfg.get("levels") or []
    if not levels:
        raise ValueError(f"{where} risk_levels: no levels")
    defaults = [lv for lv in levels if lv.get("default")]
    if len(defaults) != 1:
        raise ValueError(f"{where} risk_levels: needs exactly one default level, found {len(defaults)}")
    ids = [lv.get("id") for lv in levels]
    if len(set(ids)) != len(ids) or None in ids:
        raise ValueError(f"{where} risk_levels: level ids must be present and unique")
    approvers = set(cfg.get("approvers") or {})
    requirements = set(cfg.get("requirements") or {})
    thresholds, lookups = raw.get("thresholds") or {}, raw.get("lookups") or {}
    if cfg.get("writes"):
        check_condition(cfg["writes"], questions, f"{where} risk_levels.writes", thresholds, lookups)
    for lv in levels:
        lwhere = f"{where} risk_levels {lv['id']}"
        if not lv.get("default") and ("protected" in lv) == ("when" in lv):
            raise ValueError(f"{lwhere}: needs exactly one of 'protected' or 'when'")
        if lv.get("protected") not in (None, "read", WRITE):
            raise ValueError(f"{lwhere}: protected must be read or write")
        for key in ("when", "unless"):
            if lv.get(key) is not None:
                check_condition(lv[key], questions, f"{lwhere}.{key}", thresholds, lookups)
        unknown = sorted(set(lv.get("approvals") or []) - approvers)
        if unknown:
            raise ValueError(f"{lwhere}: unknown approver(s) {unknown}")
        unknown = sorted(set(lv.get("requirements") or []) - requirements)
        if unknown:
            raise ValueError(f"{lwhere}: unknown requirement(s) {unknown}")
        if lv.get("tier") is not None and lv["tier"] not in (1, 2, 3):
            raise ValueError(f"{lwhere}: bad tier {lv['tier']!r}")
    unknown = sorted(set(cfg.get("protected_systems") or [])
                     - {o["value"] for o in getattr(questions.get(SYSTEMS_QUESTION), "options", ())})
    if unknown:
        raise ValueError(f"{where} risk_levels: protected_systems not in {SYSTEMS_QUESTION} options: {unknown}")
