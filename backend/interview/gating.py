"""AI Initiative Interview: condition evaluation and module gating (pure, no I/O, no LLM).

Evaluates the condition grammar of CONTRACT 1 (plus the session 01 extensions `filled` and `gt`) against a
ledger, and decides which questions apply to an initiative.

    eval_condition({"q": "SN1", "in": ["yes", "unsure"]}, ledger, {"tier": None, "stage": None}) -> bool
    applicable_questions(k, ledger, ctx) -> set of question ids (core + every open module)
    not_applicable_rows(k, ledger, ctx) -> module question ids to mark `not_applicable`

`ctx` holds {"tier": int | None, "stage": str | None} and, optionally, {"thresholds": pack.thresholds} so that
`gt: "thresholds.<name>"` can resolve. Use `make_ctx` to build it from a ledger and a pack.

Reading a row:
- A missing row, or one whose status is `empty` or `not_applicable`, or whose value is empty, never matches.
- A row whose status is `unsure` reads as the value "unsure", so `in: [yes, unsure]` matches it.
- A `routed` row has no usable value yet: it never matches in the strict reading.

The tier engine also needs a "worst case" reading, where an unsure or routed answer might be the one that
triggers a rule. `evaluate()` returns that as a three-valued result (True, False, or a `Pending`).
Only answers the employee was unsure about count as worst case: an `unsure` row, or a `routed` row without
`note: "for_review"`. Leftovers handed to the review at the end of the interview carry that note and read as empty.

Leaf extensions beyond CONTRACT 1: `filled: true|false`, `gt: n | "thresholds.x"`, and `not_in_lookup: <name>`
(a text answer that names none of the pack's `lookups.<name>` entries; needs `ctx["lookups"]`).
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

# Ledger statuses (CONTRACT 2)
EMPTY = "empty"
INFERRED = "inferred"
NEEDS_CONFIRMATION = "needs_confirmation"
CONFIRMED = "confirmed"
UNSURE = "unsure"
ROUTED = "routed"
NOT_APPLICABLE = "not_applicable"

UNSURE_VALUE = "unsure"
FOR_REVIEW = "for_review"   # note on rows routed by the budget or finish step (CONTRACT 5.1)
_NO_VALUE_STATUSES = frozenset({EMPTY, NOT_APPLICABLE})


@dataclass(frozen=True)
class Pending:
    """A condition that cannot be decided yet.

    kind="answer": an unsure or routed answer could make it true (count it as the worst case).
    kind="threshold": a `gt` rule whose pack threshold is a null placeholder (cannot fire; "to confirm").
    """
    kind: str
    question_id: str | None = None


# ── Ledger access ────────────────────────────────────────────────────────────────────────────
def row_status(row: Mapping | None) -> str:
    """The row's status, with a missing row (or one without a value or status) counted as `empty`."""
    if not row:
        return EMPTY
    status = row.get("status") or EMPTY
    if status in (INFERRED, NEEDS_CONFIRMATION, CONFIRMED) and is_blank(row.get("value")):
        return EMPTY
    return status


def asks_of(row: Mapping | None) -> set[str]:
    """The asks this row was answered in: its current card ("card:<id>") or chat ask ("chat:<turn>"), plus the
    earlier ones a later write replaced (`asks`, kept by ledger.upsert_rows), so re-answering a question on another
    card, or reopening it, never un-counts an ask the employee already had."""
    if not row:
        return set()
    out = set(row.get("asks") or ())
    evidence = row.get("evidence") or {}
    if evidence.get("card_id"):
        out.add(f"card:{evidence['card_id']}")
    elif evidence.get("asked"):
        turn = evidence.get("turn")
        out.add(f"chat:{turn}" if turn is not None else f"chat:{row.get('question_id')}")
    return out


def is_unknown(row: Mapping | None) -> bool:
    """The employee said "not sure": an `unsure` row, or a `routed` one that is not a leftover for the review.
    These count as the worst case in the tier."""
    status = row_status(row)
    if status == UNSURE:
        return True
    return status == ROUTED and (row or {}).get("note") != FOR_REVIEW


def is_blank(value: Any) -> bool:
    return value is None or value == "" or (isinstance(value, (list, tuple, set, dict)) and not value)


def row_value(row: Mapping | None) -> Any:
    """The value a condition reads, or None when there is none. Unsure rows read as "unsure"."""
    status = row_status(row)
    if status in _NO_VALUE_STATUSES or status == ROUTED:
        return None
    if status == UNSURE:
        return UNSURE_VALUE
    return row.get("value")


def _as_list(value: Any) -> list:
    if isinstance(value, (list, tuple, set)):
        return list(value)
    return [value]


def _as_number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.replace(",", "").strip())
        except ValueError:
            return None
    return None


# ── Context ──────────────────────────────────────────────────────────────────────────────────
def stage_of(ledger: Mapping) -> str | None:
    """The stage (SG1) if it is known, for `stage_in` conditions."""
    value = row_value(ledger.get("SG1"))
    if isinstance(value, list):
        value = value[0] if value else None
    return value if isinstance(value, str) and value != UNSURE_VALUE else None


def make_ctx(ledger: Mapping, tier: int | None = None, pack: Any = None) -> dict:
    """{"tier", "stage", "thresholds"} for eval_condition."""
    return {
        "tier": tier,
        "stage": stage_of(ledger),
        "thresholds": dict(getattr(pack, "thresholds", None) or {}),
        "lookups": dict(getattr(pack, "lookups", None) or {}),
    }


# ── Evaluation ───────────────────────────────────────────────────────────────────────────────
def _leaf(cond: Mapping, ledger: Mapping, ctx: Mapping) -> bool | Pending:
    qid = cond["q"]
    row = ledger.get(qid)
    status = row_status(row)
    value = row_value(row)
    unknown = is_unknown(row)

    if "filled" in cond:
        if unknown:
            return Pending("answer", qid)
        return (not is_blank(value)) is bool(cond["filled"])

    if "not_in_lookup" in cond:
        if unknown:
            return Pending("answer", qid)
        if is_blank(value):
            return False
        return not in_lookup(value, (ctx.get("lookups") or {}).get(cond["not_in_lookup"]) or [])

    if "gt" in cond:
        if unknown:
            return Pending("answer", qid)
        number = _as_number(value)
        if number is None:
            return False
        limit = cond["gt"]
        if isinstance(limit, str) and number <= 0:
            return False  # pack thresholds are counts and amounts: nothing (0) never exceeds one, even a placeholder
        if isinstance(limit, str):
            name = limit.removeprefix("thresholds.")
            limit = (ctx.get("thresholds") or {}).get(name)
            if limit is None:  # placeholder threshold: the rule cannot fire until the pack has a number
                return Pending("threshold", qid)
        return number > float(limit)

    if value is None:
        return Pending("answer", qid) if unknown else False

    values = _as_list(value)
    if "eq" in cond:
        hit = cond["eq"] in values
    elif "in" in cond:
        hit = any(v in cond["in"] for v in values)
    elif "contains" in cond:
        hit = cond["contains"] in values
    else:
        raise ValueError(f"unknown condition leaf {dict(cond)!r}")
    if not hit and (status == UNSURE or UNSURE_VALUE in values):
        return Pending("answer", qid)  # "not sure" could still be any answer
    return hit


def _words(text: Any) -> str:
    return " " + " ".join("".join(ch if ch.isalnum() else " " for ch in str(text).casefold()).split()) + " "


def in_lookup(value: Any, entries: list) -> bool:
    """True when every answer names an entry: "ChatGPT Enterprise" names `chatgpt_enterprise`, "M365 Copilot"
    names `copilot`. Matching is on whole words, ignoring case and punctuation."""
    values = _as_list(value)
    names = [_words(str(e).replace("_", " ")) for e in entries]
    return bool(values) and all(any(n in _words(v) for n in names) for v in values)


def evaluate(cond: Mapping, ledger: Mapping, ctx: Mapping) -> bool | Pending:
    """Three-valued evaluation: True, False, or a Pending when an unsure/routed answer or a null threshold
    decides it. `any` is true if one item is true; `all` is false if one item is false (Kleene logic)."""
    if "any" in cond or "all" in cond:
        is_any = "any" in cond
        results = [evaluate(item, ledger, ctx) for item in cond["any" if is_any else "all"]]
        decisive = is_any
        if any(r is decisive for r in results):
            return decisive
        pending = [r for r in results if isinstance(r, Pending)]
        if pending:  # an unknown answer outranks an unknown threshold: it can raise the tier
            return next((p for p in pending if p.kind == "answer"), pending[0])
        return not decisive
    if "tier_at_least" in cond:
        tier = ctx.get("tier")
        return tier is not None and tier >= cond["tier_at_least"]
    if "stage_in" in cond:
        return ctx.get("stage") in cond["stage_in"]
    if "q" in cond:
        return _leaf(cond, ledger, ctx)
    raise ValueError(f"unknown condition {dict(cond)!r}")


def eval_condition(cond: Mapping, ledger: Mapping, ctx: Mapping) -> bool:
    """Strict reading: True only when the answers so far make the condition true."""
    return evaluate(cond, ledger, ctx) is True


def condition_questions(cond: Mapping) -> list[str]:
    """Question ids a condition reads, in order of appearance."""
    if "any" in cond or "all" in cond:
        out: list[str] = []
        for item in cond.get("any") or cond.get("all") or []:
            out += [q for q in condition_questions(item) if q not in out]
        return out
    return [cond["q"]] if "q" in cond else []


def trigger_question(cond: Mapping, ledger: Mapping, ctx: Mapping) -> str | None:
    """The first question whose leaf makes the condition true (or pending)."""
    if "any" in cond or "all" in cond:
        for item in cond.get("any") or cond.get("all") or []:
            if evaluate(item, ledger, ctx) is not False:
                found = trigger_question(item, ledger, ctx)
                if found:
                    return found
        return None
    if "q" in cond and evaluate(cond, ledger, ctx) is not False:
        return cond["q"]
    return None


# ── Gating ───────────────────────────────────────────────────────────────────────────────────
def open_modules(k: Any, ledger: Mapping, ctx: Mapping) -> list[str]:
    """Ids of the modules whose `opens_when` is true, in knowledge order."""
    return [mid for mid, m in k.modules.items() if eval_condition(m.opens_when, ledger, ctx)]


def applicable_questions(k: Any, ledger: Mapping, ctx: Mapping) -> set[str]:
    """Core questions plus the questions of every open module."""
    opened = set(open_modules(k, ledger, ctx))
    return {qid for qid, q in k.questions.items() if q.module is None or q.module in opened}


def not_applicable_rows(k: Any, ledger: Mapping, ctx: Mapping) -> list[str]:
    """Module question ids that do not apply now and are not yet marked `not_applicable` (knowledge order).

    Includes questions that have no ledger row yet, and rows answered while their module was open that an
    earlier answer has since ruled out (the ledger keeps the old value in history).
    """
    applicable = applicable_questions(k, ledger, ctx)
    return [
        qid for qid, q in k.questions.items()
        if q.module is not None and qid not in applicable and row_status(ledger.get(qid)) != NOT_APPLICABLE
    ]


def reopened_rows(k: Any, ledger: Mapping, ctx: Mapping) -> list[str]:
    """Rows marked `not_applicable` whose module has opened again; reset them to `empty`."""
    applicable = applicable_questions(k, ledger, ctx)
    return [qid for qid in k.questions if qid in applicable and row_status(ledger.get(qid)) == NOT_APPLICABLE]
