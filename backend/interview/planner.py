"""AI Initiative Interview: the next-move planner (pure, no I/O, no LLM).

    move = next_move(k, pack, ledger, tier_result)     # Move(kind="ask"|"confirm"|"route"|"finish", ...)
    state_summary(k, pack, ledger, tier_result)        # compact text for the reply LLM
    progress(k, pack, ledger, tier) / progress_label(n, lang)
    build_card(card_type, k, pack, qids, ledger, lang="en")   # employee-facing text in "en" or "he" (session 13)

The order of `next_move` (knowledge map, *What happens on every turn*, step 5):
1. Three or more rows need confirmation, or a pattern prefill was just applied: show a `confirm` card (at most 6 items).
2. `unsure` rows that have a `route_owner`: route them (the orchestrator marks them `routed` and asks again).
3. Score every candidate question:
   (3 if it affects the tier and could change it, else 1) × uncertainty × (2 if required for the current tier, else 1).
4. Ask the best one, with its card. A card folds in only the other open questions it can answer with the same
   answer shape (CONTRACT 5.1): a data checker takes the yes/no data questions answered through its tiles, a system
   picker one list of systems, an autonomy picker AU1 plus the AU2 check. Anything else becomes its own question.
5. Nothing left (or the question budget is spent): `finish`, routing leftovers to the AI champion with
   `note: "for_review"` (they never raise the tier).

Two phases (`use_phase`): phase 1 asks only the plain `phase: 1` questions (the idea, for a manager to read);
phase 2, the deep dive a reviewer opens, asks everything. With no phase set (older initiatives) every question counts.
In phase 2, and in any round with its own budget (`strict`: Continue, a re-assessment, an edit), the budget is a hard
limit (owner decision 2026-11-30: at most 10 asks): confirm cards and consistency checks count and stop with it, and ties in the score go to the pack's `deep_dive_priority` (most important first), so the
few asks there are cover what the reviewer needs; the rest go to the champion as leftovers.
Between routing and asking, a pack `consistency_checks` entry whose condition holds re-asks one question, once
("Just to be sure: will it send by itself, or prepare a draft you send?").
"""
from __future__ import annotations

import contextvars
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, field
from typing import Any

from backend.interview import gating, i18n
from backend.interview.gating import (
    CONFIRMED,
    EMPTY,
    FOR_REVIEW,
    INFERRED,
    NEEDS_CONFIRMATION,
    NOT_APPLICABLE,
    ROUTED,
    UNSURE,
    row_status,
)

# The interview phase for this request: 1 (the idea), 2 (the deep dive) or None (no phases: every question).
# The orchestrator sets it from META whenever it loads an initiative (`use_phase`).
_PHASE: contextvars.ContextVar[int | None] = contextvars.ContextVar("interview_phase", default=None)
PHASE1_BUDGET = 6                 # default asks in phase 1; packs set `question_budget.phase1`

QUESTION_BUDGET = 8               # default asks before the planner finishes; packs set one per tier (question_budget)
BUNDLE_MAX = 3                    # questions one plain ask may combine ("Who looks after it, and what if it's down?")
FREE_ANSWERS = frozenset({"text", "num", "person", "date"})   # answer types a bundle can combine
# Asked on their own: tacked onto another question ("…? Also, do you have an AI tool in mind?") they went unanswered
# and came back as a second ask (UI test, 2026-11-29).
NO_BUNDLE = frozenset({"ST3"})
CONFIRM_MIN_ROWS = 3              # rows needing confirmation that trigger a confirm card
CONFIRM_MAX_ITEMS = 6
PATTERN_PICKER_SIZE = 8
SUMMARY_LIST_MAX = 8              # items per line in state_summary before "(+N more)"
DEFAULT_OWNER = "champion"
ASKABLE = frozenset({EMPTY, NEEDS_CONFIRMATION})
SETTLED = frozenset({CONFIRMED, INFERRED, ROUTED, NOT_APPLICABLE})

ROI_VALUE_CHIPS = ("quality", "risk", "revenue", "customer_experience")
ROI_DEFAULTS = {"people": 1, "hours_per_week": 2, "share_saved": 0.3}
AUDIENCE_STEPS = ("me", "team", "department", "multi_department", "company", "customers")
# Data checker tiles (session 07, DataCheckerCard). The English `label` is the reference; the card shows
# i18n `data_item.<value>` in the conversation language. `question_id` is the question a tick answers "yes";
# `fields` adds values to multi-choice module answers (M1.2 kinds of personal details, M1.3 special categories).
DATA_ITEMS = (
    {"value": "names", "label": "Names", "icon": "user", "sensitive": True, "question_id": "SN1",
     "fields": {"M1.2": ["name"]}},
    {"value": "id_numbers", "label": "ID numbers", "icon": "id-card", "sensitive": True, "question_id": "SN1",
     "fields": {"M1.2": ["national_id"]}},
    {"value": "contact_details", "label": "Phone numbers, emails or addresses", "icon": "phone", "sensitive": True,
     "question_id": "SN1", "fields": {"M1.2": ["phone", "email", "address"]}},
    {"value": "salaries", "label": "Salaries", "icon": "wallet", "sensitive": True, "question_id": "SN1",
     "fields": {"M1.3": ["financial"]}},
    {"value": "health", "label": "Health details", "icon": "heart-pulse", "sensitive": True, "question_id": "SN1",
     "fields": {"M1.3": ["health"]}},
    {"value": "financials", "label": "Financials, prices or board material", "icon": "banknote", "sensitive": True,
     "question_id": "SN2", "fields": {}},
    {"value": "customer_contracts", "label": "Customer information under a contract", "icon": "file-lock",
     "sensitive": True, "question_id": "SN5", "fields": {}},
    {"value": "source_code", "label": "Source code or company know-how", "icon": "code", "sensitive": True,
     "question_id": "SN3", "fields": {}},
    # "Something else": what they type goes along as `_items_other` (orchestrator._data_checker_other).
    {"value": "other", "label": "Something else sensitive", "icon": "lightbulb", "sensitive": True,
     "question_id": None, "fields": {}},
    {"value": "none", "label": "None of these", "icon": "check", "sensitive": False, "question_id": None,
     "fields": {}},
)
DATA_ITEM_QUESTIONS = ("SN1", "SN2", "SN3", "SN5")    # yes/no questions a data checker tile answers
DATA_ITEM_FIELDS = ("M1.2", "M1.3")                   # list answers the tiles add to
DATA_CHECKER_QUESTIONS = (*DATA_ITEM_QUESTIONS, *DATA_ITEM_FIELDS)   # SN4 rides along as `classification`
SYSTEM_LIST_QUESTIONS = ("DS1", "CP3")                # list-of-systems questions the system picker answers
OVERSIGHT_QUESTION = "AU2"


@dataclass
class Move:
    kind: str                                   # ask | confirm | route | finish
    question_ids: list[str] = field(default_factory=list)
    card: dict | None = None                    # CONTRACT 5 card spec, or None for a plain question
    routes: list[dict] = field(default_factory=list)  # [{question_id, owner}] for route and finish
    reason: str = ""                            # why the planner chose this move (logs and tests; not for the employee)
    check: str | None = None                    # the consistency check behind a re-ask, if any
    note: str | None = None                     # its "just to be sure" lead-in (pack wording, English)
    note_he: str | None = None                  # the same in Hebrew

    def to_dict(self) -> dict:
        return asdict(self)


# ── Phase ────────────────────────────────────────────────────────────────────────────────────
def use_phase(phase: Any) -> None:
    """Set the interview phase for the rest of this request (1, 2, or None for no phases)."""
    try:
        value = int(phase) if phase is not None else None
    except (TypeError, ValueError):
        value = None
    _PHASE.set(value if value in (1, 2) else None)


def current_phase() -> int | None:
    return _PHASE.get()


def in_phase(q: Any, phase: int | None = None) -> bool:
    """A question can be asked in `phase` (default: the current one)."""
    phase = current_phase() if phase is None else phase
    return phase is None or getattr(q, "phase", 2) <= phase


def deep_dive_questions(k: Any, pack: Any, ledger: Mapping, tier: int | None) -> list[str]:
    """Phase-2 questions that apply, that the tier needs or that could change it, and that are still open: what
    the deep dive will cover (knowledge order)."""
    if tier is None:
        return []
    applicable = gating.applicable_questions(k, ledger, _ctx(ledger, pack, tier))
    return [qid for qid, q in k.questions.items()
            if qid in applicable and getattr(q, "phase", 2) >= 2
            and (tier in q.required_for_tier or q.affects_tier)
            and row_status(ledger.get(qid)) not in SETTLED]


# ── Ledger helpers ───────────────────────────────────────────────────────────────────────────
def budget_for(pack: Any, tier: int | None) -> int:
    """The pack's question budget for `tier` (`question_budget: {1: 8, 2: 8, 3: 15}`), else QUESTION_BUDGET.
    In phase 1 it is `question_budget.phase1` whatever the tier."""
    table = (getattr(pack, "raw", None) or {}).get("question_budget") or {}
    if current_phase() == 1:
        try:
            return int(table.get("phase1") or PHASE1_BUDGET)
        except (TypeError, ValueError):
            return PHASE1_BUDGET
    value = table.get(tier) if tier is not None else None
    if value is None and tier is not None:
        value = table.get(str(tier))
    try:
        return int(value) if value is not None else QUESTION_BUDGET
    except (TypeError, ValueError):
        return QUESTION_BUDGET


def _ctx(ledger: Mapping, pack: Any, tier: int | None) -> dict:
    return gating.make_ctx(ledger, tier, pack)


def _applicable_ordered(k: Any, ledger: Mapping, pack: Any, tier: int | None) -> list[str]:
    """Applicable questions of the current phase, in knowledge order. Gating itself (gating.py) ignores the phase,
    so a phase-2 module question is never marked not applicable just because it waits for the deep dive."""
    ctx = _ctx(ledger, pack, tier)
    applicable = gating.applicable_questions(k, ledger, ctx)
    return [qid for qid, q in k.questions.items() if qid in applicable and in_phase(q) and not skipped(q, ledger, ctx)]


def skipped(q: Any, ledger: Mapping, ctx: Mapping) -> bool:
    """`skip_when` holds: earlier answers make the question pointless (the Copilot surface for an idea built in code)."""
    cond = getattr(q, "skip_when", None)
    if not cond:
        return False
    try:
        return gating.eval_condition(cond, ledger, ctx)
    except Exception:   # a malformed condition never blocks the interview
        return False


def _confidence(row: Mapping | None) -> float:
    try:
        return float((row or {}).get("confidence") or 0.0)
    except (TypeError, ValueError):
        return 0.0


def questions_asked(ledger: Mapping) -> int:
    """How many questions the employee has been asked.

    A card counts once (its rows share `evidence.card_id`), even after a row was routed. A chat reply counts once
    per message (rows with `evidence.asked`, grouped by `evidence.turn`), so a whole card answered in chat, or a
    "not sure" to a just-asked question, is one ask. Rows only volunteered in the story are not counted. Asks a later
    write replaced still count (`gating.asks_of`).
    """
    asks: set[str] = set()
    for qid, row in ledger.items():
        asks |= gating.asks_of({"question_id": qid, **row} if row else None)
    return len(asks)


def could_change_tier(k: Any, pack: Any, qid: str, tier: int | None) -> bool:
    """A non-default answer could move a criterion above the current tier, or trigger a scope gate."""
    if tier is None:
        return False
    for c in pack.criteria:
        for rule in c.get("rules") or []:
            if qid not in gating.condition_questions(rule["when"]):
                continue
            if "scope_gate" in rule or rule.get("level", 1) > tier:
                return True
    return False


def remaining_required(k: Any, pack: Any, ledger: Mapping, tier: int | None) -> list[str]:
    """Applicable questions the current tier requires that are not settled yet (knowledge order).

    Settled: confirmed, inferred, routed, not_applicable. An `unsure` row stays remaining only when the question
    has no `route_owner` (otherwise it is routed).
    """
    if tier is None:
        return []
    out = []
    for qid in _applicable_ordered(k, ledger, pack, tier):
        q = k.questions[qid]
        if tier not in q.required_for_tier:
            continue
        status = row_status(ledger.get(qid))
        if status in SETTLED or (status == UNSURE and q.route_owner):
            continue
        out.append(qid)
    return out


def _candidates(k: Any, pack: Any, ledger: Mapping, tier: int | None, applicable: list[str]) -> list[str]:
    """Questions worth asking: open (empty / needs confirmation) and either required now or able to change the tier."""
    if tier is None:
        return []
    out = []
    for qid in applicable:
        q = k.questions[qid]
        if row_status(ledger.get(qid)) not in ASKABLE:
            continue
        if tier in q.required_for_tier or (q.affects_tier and could_change_tier(k, pack, qid, tier)):
            out.append(qid)
    return out


def score(k: Any, pack: Any, ledger: Mapping, qid: str, tier: int | None) -> float:
    """(3 if it affects the tier and could change it, else 1) × uncertainty × (2 if required now, else 1)."""
    q = k.questions[qid]
    row = ledger.get(qid)
    impact = 3 if q.affects_tier and could_change_tier(k, pack, qid, tier) else 1
    uncertainty = 1.0 if row_status(row) == EMPTY else max(0.0, 1.0 - _confidence(row))
    required = 2 if tier in q.required_for_tier else 1
    return impact * uncertainty * required


# ── Display helpers ──────────────────────────────────────────────────────────────────────────
def _option_label(q: Any, value: Any, lang: str = "en") -> str:
    for o in q.options:
        if o["value"] == value:
            return i18n.option_label(o, lang)
    if q.answer_type == "yn_unsure" and value in ("yes", "no", "unsure"):
        return i18n.t(f"value.{value}", lang)
    if value == OTHER_VALUE:
        return i18n.t("value.other", lang)
    return str(value)


def display_value(q: Any, value: Any, lang: str = "en") -> str:
    """A value in plain words: option labels instead of codes."""
    if isinstance(value, (list, tuple)):
        return ", ".join(_option_label(q, v, lang) for v in value) if value else i18n.t("value.none", lang)
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return _option_label(q, value, lang)


def _owner_text(owner: str | None) -> str:
    owner = owner or DEFAULT_OWNER
    return "IT" if owner == "it" else owner.replace("_", " ")


# Short labels for the summary panel and confirm cards (the bank's `plain` wording is a full question) live
# in agent/knowledge/interview/i18n/{en,he}.yaml as `label.<QID>`.
LABEL_MAX = 48


def label_of(k: Any, qid: str, lang: str = "en") -> str:
    """A short label for a question (never its ID)."""
    key = f"label.{qid}"
    if i18n.has(key):
        return i18n.t(key, lang)
    return _short(i18n.q_text(k.questions[qid], lang), LABEL_MAX)


def _short(text: str, limit: int = 60) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _options(q: Any, lang: str = "en") -> list[dict]:
    if q.answer_type == "yn_unsure":
        return [{"value": v, "label": i18n.t(f"value.{v}", lang)} for v in ("yes", "no")]
    return [{"value": o["value"], "label": i18n.option_label(o, lang)} for o in q.options]


OTHER_VALUE = "other"   # "Something else": every tappable question offers it, with a text box for their own words


def _with_other(options: list[dict], lang: str = "en") -> list[dict]:
    """The options plus "Something else", unless the bank already has one (ST5's, M1.1's "Someone else")."""
    if any(o["value"] == OTHER_VALUE for o in options):
        return options
    return [*options, {"value": OTHER_VALUE, "label": i18n.t("value.other", lang)}]


# ── Card builders (CONTRACT 5) ───────────────────────────────────────────────────────────────
def _base(card_type: str, k: Any, qids: list[str], title: str | None = None, lang: str = "en") -> dict:
    first = k.questions[qids[0]] if qids else None
    return {
        "card_id": f"{card_type}:{'+'.join(qids)}",
        "type": card_type,
        "title": title or (i18n.q_text(first, lang) if first else ""),
        "why": i18n.q_why(first, lang) if first else None,
        "question_ids": list(qids),
        "allow_unsure": True,
        "allow_skip": True,
    }


def build_choice(k: Any, pack: Any, qids: list[str], ledger: Mapping, lang: str = "en") -> dict:
    q = k.questions[qids[0]]
    return {**_base("choice", k, qids[:1], lang=lang), "options": _with_other(_options(q, lang), lang),
            "multi": q.answer_type == "many"}


def build_pattern_picker(k: Any, pack: Any, qids: list[str], ledger: Mapping, lang: str = "en") -> dict:
    patterns = [{"id": p.id, "title": i18n.pattern_title(p, lang), "icon": p.archetype}
                for p in list(k.patterns.values())[:PATTERN_PICKER_SIZE]]
    # "Something else" is added by the card itself (frontend cardOptions); `allow_other` says it is allowed.
    return {**_base("pattern_picker", k, qids, i18n.t("card.pattern_picker", lang)), "why": None,
            "patterns": patterns, "allow_other": True}


def _number(row: Mapping | None) -> float | None:
    value = gating.row_value(row)
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value
    return None


def build_roi_calculator(k: Any, pack: Any, qids: list[str], ledger: Mapping, lang: str = "en") -> dict:
    by_role = dict(pack.hourly_cost_by_role or {})
    department = gating.row_value(ledger.get("ID3"))
    role = department.lower() if isinstance(department, str) and department.lower() in by_role else "default"
    people = _number(ledger.get("US2"))
    if people is None:
        people = ROI_DEFAULTS["people"] if gating.row_value(ledger.get("US1")) in (None, ["me"], "me") else 5
    hours = _number(ledger.get("VL2"))
    share = _number(ledger.get("VL3"))   # asked again in the deep dive: start from the answer already given
    return {
        **_base("roi_calculator", k, qids, lang=lang),
        "defaults": {"people": people, "hours_per_week": ROI_DEFAULTS["hours_per_week"] if hours is None else hours,
                     "share_saved": ROI_DEFAULTS["share_saved"] if share is None or not 0 <= share <= 1 else share},
        "hourly_cost": by_role.get(role, by_role.get("default", 0)),
        "hourly_cost_by_role": by_role,
        "role": role,
        "working_weeks": (pack.thresholds or {}).get("working_weeks") or 46,
        "value_chips": list(ROI_VALUE_CHIPS),
    }


def build_data_checker(k: Any, pack: Any, qids: list[str], ledger: Mapping, lang: str = "en") -> dict:
    """Tiles for the questions on the card: a tile shows when it answers one of them (`question_id`) or adds to one
    (`fields`). The answer is `{_items: [...], SN4?}`; the orchestrator maps it back with DATA_ITEMS."""
    covered = set(qids)
    items = [dict(item, label=i18n.t(f"data_item.{item['value']}", lang),
                  fields={key: list(v) for key, v in item["fields"].items()})
             for item in DATA_ITEMS
             if item["question_id"] is None or item["question_id"] in covered or covered & set(item["fields"])]
    card = {**_base("data_checker", k, qids, lang=lang), "items": items}
    if "SN4" in covered:
        # English: the company's own label names. Hebrew: the bank's Hebrew wording.
        labels = (pack.classification_labels or {}) if lang != "he" else {}
        card["classification"] = [{"value": o["value"], "label": labels.get(o["value"], i18n.option_label(o, lang))}
                                  for o in k.questions["SN4"].options]
    return card


def build_system_picker(k: Any, pack: Any, qids: list[str], ledger: Mapping, lang: str = "en") -> dict:
    category_of = {}
    for integ in k.integrations:
        for v in [integ.get("ds1_value"), *(integ.get("also_ds1") or [])]:
            if v and v not in category_of:
                category_of[v] = integ["category"]
    source = k.questions[qids[0]] if qids and qids[0] in SYSTEM_LIST_QUESTIONS else k.questions["DS1"]
    systems = []
    for o in source.options:
        category = category_of.get(o["value"], "other")
        key = f"category.{category}"
        systems.append({"value": o["value"], "label": i18n.option_label(o, lang), "category": category,
                        "category_label": i18n.t(key, lang) if i18n.has(key) else category})
    # Step 1 is for non-technical people: only "where does the information live", not read/write access per system
    # (that is the deep dive's question). The card says so; without `_access` no access row is written.
    return {**_base("system_picker", k, qids, lang=lang), "systems": systems, "ask_access": current_phase() != 1}


def build_audience_scale(k: Any, pack: Any, qids: list[str], ledger: Mapping, lang: str = "en") -> dict:
    return {**_base("audience_scale", k, qids, lang=lang), "steps": list(AUDIENCE_STEPS),
            "labels": {step: i18n.t(f"audience.{step}", lang) for step in AUDIENCE_STEPS}}


def build_autonomy_picker(k: Any, pack: Any, qids: list[str], ledger: Mapping, lang: str = "en") -> dict:
    au1 = k.questions["AU1"]
    card = {**_base("autonomy_picker", k, qids, lang=lang), "levels": list(au1.option_values),
            "labels": {o["value"]: i18n.option_label(o, lang) for o in au1.options}}
    if OVERSIGHT_QUESTION in qids:
        card["oversight_question"] = OVERSIGHT_QUESTION   # a yes/no row: does a person check its work?
    return card


def build_confirm(k: Any, pack: Any, qids: list[str], ledger: Mapping, lang: str = "en") -> dict:
    items = []
    for qid in qids:
        q = k.questions[qid]
        value = (ledger.get(qid) or {}).get("value")
        item = {"question_id": qid, "label": label_of(k, qid, lang), "value": display_value(q, value, lang),
                "raw": value}
        if _options(q):
            item["options"] = _options(q, lang)
            item["multi"] = q.answer_type == "many"
        items.append(item)
    return {**_base("confirm", k, qids, i18n.t("card.confirm", lang)), "why": None, "items": items}


CARD_BUILDERS = {
    "choice": build_choice,
    "pattern_picker": build_pattern_picker,
    "roi_calculator": build_roi_calculator,
    "data_checker": build_data_checker,
    "system_picker": build_system_picker,
    "audience_scale": build_audience_scale,
    "autonomy_picker": build_autonomy_picker,
    "confirm": build_confirm,
}


def build_card(card_type: str, k: Any, pack: Any, qids: list[str], ledger: Mapping, lang: str = "en") -> dict:
    return CARD_BUILDERS[card_type](k, pack, list(qids), ledger, lang=lang)


def localize_card(card: Mapping | None, k: Any, pack: Any, ledger: Mapping, lang: str) -> dict | None:
    """The same card (same card_id and questions) rebuilt in `lang`. A card type this module doesn't build is
    returned as is."""
    if not card or card.get("type") not in CARD_BUILDERS or not card.get("question_ids"):
        return dict(card) if card else None
    rebuilt = build_card(card["type"], k, pack, list(card["question_ids"]), ledger, lang)
    rebuilt["card_id"] = card.get("card_id") or rebuilt["card_id"]
    # An upload's confirm card notes where each finding came from; keep that note on the rebuilt items.
    evidence = {i.get("question_id"): i["evidence"] for i in card.get("items") or [] if i.get("evidence")}
    for item in rebuilt.get("items") or []:
        if item.get("question_id") in evidence:
            item["evidence"] = evidence[item["question_id"]]
    return rebuilt


# ── Next move ────────────────────────────────────────────────────────────────────────────────
def _card_questions(k: Any, ledger: Mapping, qid: str, applicable: list[str]) -> list[str] | None:
    """The questions one card asks together, `qid` first, or None when `qid` doesn't fit its card on its own.

    Only questions with the same answer shape are folded (CONTRACT 5.1)."""
    card = k.questions[qid].card
    open_ = [o for o in applicable if o != qid and row_status(ledger.get(o)) in ASKABLE]
    if card == "system_picker":       # one list of systems; DS2 (a person) and M5.1 (from `_access`) never ride along
        return [qid] if qid in SYSTEM_LIST_QUESTIONS else None
    if card == "data_checker":        # tiles answer SN1/SN2/SN3/SN5 and fill M1.2/M1.3; SN4 is a classification row
        if qid not in DATA_CHECKER_QUESTIONS:
            others = [o for o in open_ if o in DATA_CHECKER_QUESTIONS]
            if not others:
                return None           # SN4 alone: a plain choice
            return [*others, qid]
        group = [qid] + [o for o in open_ if o in DATA_CHECKER_QUESTIONS]
        if "SN4" in open_:
            group.append("SN4")
        return group
    if card == "autonomy_picker":     # AU1 with the AU2 "a person checks" row; AU2 alone is a yes/no choice
        if qid != "AU1":
            return None
        return [qid] + ([OVERSIGHT_QUESTION] if OVERSIGHT_QUESTION in open_ else [])
    return [qid] + [o for o in open_ if k.questions[o].card == card]


def _bundle(k: Any, qid: str, ranked: list[str]) -> list[str]:
    """`qid` plus up to BUNDLE_MAX - 1 other open free-answer questions from the same module (core questions: the
    same domain), in priority order, so one plain ask covers them ("Who looks after it, and what if it's down?").
    Cards and choices are never combined: they already fold related questions."""
    q = k.questions[qid]

    def plain_free(x: Any) -> bool:
        return x.answer_type in FREE_ANSWERS and not x.options and not (x.card and x.card != "choice")

    if not plain_free(q) or qid in NO_BUNDLE:
        return [qid]
    out = [qid]
    for other in ranked:
        o = k.questions[other]
        if other == qid or not plain_free(o) or other in NO_BUNDLE:
            continue
        if (o.module, o.domain if o.module is None else None) != (q.module, q.domain if q.module is None else None):
            continue
        out.append(other)
        if len(out) >= BUNDLE_MAX:
            break
    return out


def _ask(k: Any, pack: Any, ledger: Mapping, qid: str, applicable: list[str], why: str,
         ranked: list[str] | None = None) -> Move:
    q = k.questions[qid]
    if current_phase() == 1 and q.card == "data_checker":
        # Step 1: one plain "will it see people's personal details?" (yes / no / not sure), not the tiles for money,
        # code and contracts, which belong to the deep dive.
        return Move("ask", [qid], build_choice(k, pack, [qid], ledger), reason=why)
    if q.card and q.card != "choice":
        covered = _card_questions(k, ledger, qid, applicable)
        if covered:
            return Move("ask", covered, build_card(q.card, k, pack, covered, ledger), reason=why)
    if _options(q):
        return Move("ask", [qid], build_choice(k, pack, [qid], ledger), reason=why)
    return Move("ask", _bundle(k, qid, ranked or []), None, reason=why)


def _finish(k: Any, pack: Any, ledger: Mapping, tier: int | None, why: str) -> Move:
    leftovers = remaining_required(k, pack, ledger, tier)
    routes = [{"question_id": qid, "owner": DEFAULT_OWNER, "note": FOR_REVIEW} for qid in leftovers]
    return Move("finish", leftovers, None, routes=routes, reason=why)


def consistency_check(k: Any, pack: Any, ledger: Mapping, tier: int | None, applicable: list[str],
                      checked: Iterable[str] = ()) -> dict | None:
    """The first pack `consistency_checks` entry, not asked yet, whose condition holds and whose question is
    answered: {id, when, ask, note, note_he}. Answers that don't fit together (it drafts emails, yet "acts by itself
    and nobody checks") are asked once more, gently, rather than taken at face value."""
    done = set(checked or ())
    ctx = _ctx(ledger, pack, tier)
    for check in (getattr(pack, "raw", None) or {}).get("consistency_checks") or []:
        cid, qid = check.get("id"), check.get("ask")
        if not cid or cid in done or qid not in applicable or qid not in k.questions:
            continue
        if row_status(ledger.get(qid)) not in (CONFIRMED, INFERRED):
            continue
        if (ledger.get(qid) or {}).get("source") == "card":
            continue   # the employee picked it on the card themselves: asking again only repeats the card
        try:
            holds = gating.eval_condition(check.get("when") or {}, ledger, ctx)
        except Exception:   # a malformed check in a pack never blocks the interview
            holds = False
        if holds:
            return check
    return None


def next_move(k: Any, pack: Any, ledger: Mapping, tier_result: Any, *, pattern_applied: bool = False,
              asked: int | None = None, budget: int | None = None, checked: Iterable[str] = (),
              strict: bool = False) -> Move:
    """The single next move. `pattern_applied`: the pattern prefill was just written (show it for confirmation).
    `asked`: questions asked so far (default: counted from the ledger, see `questions_asked`).
    `budget`: asks allowed (default: the pack's budget for the current tier, see `budget_for`).
    `checked`: consistency checks already asked (META `checked`).
    `strict`: the budget is a hard limit, as in the deep dive (a round with its own budget: Continue, reassess)."""
    if not tier_result.in_scope or tier_result.tier is None:
        return Move("finish", reason=f"out of scope: {tier_result.scope_gate}")
    tier = tier_result.tier
    if budget is None:
        budget = budget_for(pack, tier)
    applicable = _applicable_ordered(k, ledger, pack, tier)
    asked = questions_asked(ledger) if asked is None else asked
    # The deep dive (or a strict round) never asks past its budget, not even to confirm or double-check (routing is
    # not an ask).
    spent = (strict or current_phase() == 2) and asked >= budget

    # 0. A guess that would send the idea out of scope (customer-facing) is asked back before anything else: the
    # interview never ends on something the employee didn't say (tier.py holds the gate until it is confirmed).
    gate_guess = [i["question_id"] for i in getattr(tier_result, "to_confirm", None) or []
                  if i.get("kind") == "scope_gate" and i["question_id"] in k.questions
                  and row_status(ledger.get(i["question_id"])) in (INFERRED, NEEDS_CONFIRMATION)]
    if gate_guess and not spent:
        items = list(dict.fromkeys(gate_guess))
        return Move("confirm", items, build_confirm(k, pack, items, ledger), reason="confirm before a scope gate")

    # 1. Confirm several inferences at once.
    needs = [qid for qid in applicable if row_status(ledger.get(qid)) == NEEDS_CONFIRMATION]
    from_pattern = [qid for qid in applicable if pattern_applied and row_status(ledger.get(qid)) == INFERRED
                    and (ledger.get(qid) or {}).get("source") == "pattern"]
    if not spent and (len(needs) >= CONFIRM_MIN_ROWS or (pattern_applied and (needs or from_pattern))):
        items = list(dict.fromkeys(needs + from_pattern))[:CONFIRM_MAX_ITEMS]
        return Move("confirm", items, build_confirm(k, pack, items, ledger),
                    reason=f"{len(needs)} rows need confirmation" + (", pattern applied" if pattern_applied else ""))

    # 2. Route "not sure" answers to whoever knows.
    to_route = [qid for qid in applicable
                if row_status(ledger.get(qid)) == UNSURE and k.questions[qid].route_owner]
    if to_route:
        return Move("route", to_route, None,
                    routes=[{"question_id": qid, "owner": k.questions[qid].route_owner} for qid in to_route],
                    reason="unsure answers with an owner")

    # 2b. Answers that don't fit together: ask once more (before the budget check, so it is never skipped, except
    # once a hard budget is spent).
    check = None if spent else consistency_check(k, pack, ledger, tier, applicable, checked)
    if check:
        qid = check["ask"]
        q = k.questions[qid]
        covered = [qid]
        # Re-ask "does a person check it" with the autonomy level, unless the employee has just answered it.
        if (q.card == "autonomy_picker" and qid != OVERSIGHT_QUESTION and OVERSIGHT_QUESTION in applicable
                and row_status(ledger.get(OVERSIGHT_QUESTION)) != CONFIRMED):
            covered.append(OVERSIGHT_QUESTION)   # re-ask "does a person check it" with the autonomy level
        if q.card and q.card != "choice":
            card = build_card(q.card, k, pack, covered, ledger)
        else:
            covered = [qid]
            card = build_choice(k, pack, covered, ledger) if _options(q) else None
        return Move("ask", covered, card, reason=f"consistency check {check['id']}", check=check["id"],
                    note=check.get("note"), note_he=check.get("note_he"))

    # Question budget: after `budget` questions, stop asking and hand the rest to the champion.
    if asked >= budget:
        return _finish(k, pack, ledger, tier, f"question budget spent ({asked} of {budget})")

    # 3-4. Ask the highest-scoring open question (ties: knowledge order, so core questions first).
    candidates = _candidates(k, pack, ledger, tier, applicable)
    if not candidates:
        return _finish(k, pack, ledger, tier, "nothing left to ask")
    order = {qid: i for i, qid in enumerate(applicable)}
    ranked = sorted(candidates, key=lambda qid: _priority(k, pack, ledger, qid, tier, order), reverse=True)
    best = ranked[0]
    return _ask(k, pack, ledger, best, applicable, f"score {score(k, pack, ledger, best, tier):g}", ranked)


def _priority(k: Any, pack: Any, ledger: Mapping, qid: str, tier: int | None, order: Mapping) -> tuple:
    """Sort key: the score first. Ties (common once the tier is 3 and most questions are required) go, in the deep
    dive, to the pack's `deep_dive_priority`; then to questions that feed the tier, then to the more basic ones
    (required from a lower tier), then to those the employee must answer (not prefilled from sign-in or a lookup, no
    owner to route to), then knowledge order."""
    q = k.questions[qid]
    return (
        score(k, pack, ledger, qid, tier),
        _importance(pack, qid) if current_phase() == 2 else 0,
        q.affects_tier,
        -min(q.required_for_tier, default=4),
        q.prefill_from is None,
        q.route_owner is None,
        -order[qid],
    )


def _importance(pack: Any, qid: str) -> int:
    """Higher for questions earlier in the pack's `deep_dive_priority`; 0 for questions it doesn't list."""
    order = (getattr(pack, "raw", None) or {}).get("deep_dive_priority") or []
    return len(order) - order.index(qid) if qid in order else 0


# ── Summary and progress ─────────────────────────────────────────────────────────────────────
def _tier_line(result: Any) -> str:
    if not result.in_scope:
        return f"Out of scope: {result.scope_gate} ({_short(result.gate_reason or '', 80).rstrip('.')})"
    top = [e for e in result.criteria if e["level"] == result.tier and e["reason"]]
    top.sort(key=lambda e: e["provisional"])  # a settled reason first
    note = " — to confirm" if result.provisional else ""
    if not top:
        return f"Provisional tier: {result.tier} (no criterion above level 1){note}"
    e = top[0]
    reason = e["reason"].removeprefix("to confirm: ").rstrip(".")
    reason = reason[:1].lower() + reason[1:]
    return f"Provisional tier: {result.tier} ({(e['name'] or e['criterion']).lower()}: {reason}){note}"


def state_summary(k: Any, pack: Any, ledger: Mapping, tier_result: Any) -> str:
    """The compact block the knowledge map shows under *What the agent sees each turn*."""
    tier = tier_result.tier
    applicable = _applicable_ordered(k, ledger, pack, tier)
    counts = {s: 0 for s in (CONFIRMED, INFERRED, ROUTED, UNSURE)}
    for qid in applicable:
        status = row_status(ledger.get(qid))
        if status in counts:
            counts[status] += 1
    filled = counts[CONFIRMED] + counts[INFERRED] + counts[ROUTED]
    tally = f"confirmed {counts[CONFIRMED]} · inferred {counts[INFERRED]} · routed {counts[ROUTED]}"
    if counts[UNSURE]:
        tally += f" · unsure {counts[UNSURE]}"

    needs = [f"{qid} ({display_value(k.questions[qid], ledger[qid].get('value'))}, {_confidence(ledger[qid]):g})"
             for qid in applicable if row_status(ledger.get(qid)) == NEEDS_CONFIRMATION]
    still_empty = [qid for qid in remaining_required(k, pack, ledger, tier) if row_status(ledger.get(qid)) == EMPTY]
    still_empty.sort(key=lambda qid: -score(k, pack, ledger, qid, tier))  # most decisive first (stable sort)
    empty = [f"{qid} ({_short(k.questions[qid].plain, 40)})" for qid in still_empty]
    routed = [f"{qid} → {_owner_text((ledger.get(qid) or {}).get('routed_to') or k.questions[qid].route_owner)}"
              for qid in applicable if row_status(ledger.get(qid)) == ROUTED]
    closed = [mid for mid in k.modules if mid not in set(gating.open_modules(k, ledger, _ctx(ledger, pack, tier)))]
    closed_count = sum(len(k.modules[mid].question_ids) for mid in closed)

    def listing(items: list[str], limit: int = SUMMARY_LIST_MAX) -> str:
        if not items:
            return "none"
        more = len(items) - limit
        return ", ".join(items[:limit]) + (f" (+{more} more)" if more > 0 else "")

    return "\n".join([
        _tier_line(tier_result),
        f"Filled: {filled} of {len(applicable)} applicable  |  {tally}",
        f"Needs confirmation: {listing(needs)}",
        f"Required, still empty: {listing(empty)}",
        f"Routed, pending: {listing(routed)}",
        f"Not applicable: {listing(closed)}" + (f" ({closed_count} questions)" if closed else ""),
    ])


def progress(k: Any, pack: Any, ledger: Mapping, tier: int | None, *, asked: int | None = None,
             budget: int | None = None) -> dict:
    """{"answered", "remaining"}: rows handled so far, and an estimate of the questions still to come
    (one per card type, one per plain question, capped by the question budget)."""
    applicable = _applicable_ordered(k, ledger, pack, tier)
    answered = sum(1 for qid in applicable if row_status(ledger.get(qid)) in (CONFIRMED, INFERRED, ROUTED, UNSURE))
    groups = set()
    for qid in _candidates(k, pack, ledger, tier, applicable):
        card = k.questions[qid].card
        groups.add(card if card and card != "choice" else qid)
    asked = questions_asked(ledger) if asked is None else asked
    if budget is None:
        budget = budget_for(pack, tier)
    return {"answered": answered, "remaining": max(0, min(len(groups), budget - asked))}


def progress_label(remaining: int, lang: str = "en") -> str:
    if remaining <= 0:
        key = "done"
    elif remaining == 1:
        key = "one"
    elif remaining <= 3:
        key = f"quick_{remaining}"
    elif remaining <= 5:
        key = f"left_{remaining}"
    else:
        key = "many"
    return i18n.t(f"progress.{key}", lang)
