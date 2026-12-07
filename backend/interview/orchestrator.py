"""AI Initiative Interview: the turn loop behind the HTTP actions (CONTRACT 3 / 4).

    start(claims, company_id="default", language_mode="auto", language=None)  -> TurnResponse   greeting + story question
    turn(claims, iid, message, client_turn_id=None)                  -> TurnResponse   the 6 steps of a turn
    card_answer(claims, iid, card_id, answers, client_turn_id=None)  -> TurnResponse   steps 3-6, no extract
    submit(claims, iid)                          -> TurnResponse   done: true, result
    get(claims, iid)                             -> TurnResponse   resume (with turns)
    set_language(claims, iid, language_mode)     -> TurnResponse   the current state in the chosen language (session 13)
    list_mine(claims)                            -> {items: [...]}

The ledger is the state; the LLM only extracts answers and writes the reply. Tier, gating and the next move are the
pure functions of sessions 02 (`gating`, `tier`, `planner`). The tier is stored on META but never sent to the
client before the interview is done.

Language (session 13): META `language_mode` (auto | he | en) and `language` (he | en). Everything the employee sees
(reply, card, summary, progress, result) is in `language`; in auto mode each free-text message may change it
(i18n.resolve_language). The stored `result` stays English for the reviewer; `result_he` is the Hebrew copy.

Errors are raised as `InterviewError(status, message)`; the Lambda handler turns them into HTTP responses.

Time: API Gateway cuts a request at 29 s. Extract has its own 14 s deadline (llm.py); the reply gets what is left of
TURN_BUDGET_S, and under 2 s the deterministic template is used. A client may send `client_turn_id`: a repeat of the
last user/card turn's id returns the current state instead of running the turn twice (a retry after a 504).
"""
from __future__ import annotations

import logging
import re
import time
from collections.abc import Iterable, Mapping
from typing import Any

from backend.interview import assessment, gating, i18n, llm, planner, profile
from backend.interview import knowledge as kn
from backend.interview import ledger as lg
from backend.interview import tier as tiers

log = logging.getLogger(__name__)

TURN_BUDGET_S = 25.0          # the whole turn; the reply gets what is left (API Gateway stops at 29 s)
PATTERN_CONFIDENCE = 0.7
PATTERN_MIN_SCORE = 2
MAX_SETTLE_ROUNDS = 4
TURNS_FOR_EXTRACT = 6
RESUME_TURNS = 50
SKIP = "__skip__"
OTHER_VALUE = planner.OTHER_VALUE   # the "Something else" option on cards
UNSURE = llm.UNSURE           # "__unsure__"

# audience_scale steps → answers (the six steps are not US1 / US3 / ST6 values; 02 hand-off).
AUDIENCE_TO_US1 = {"me": ["me"], "team": ["team"], "department": ["department"],
                   "multi_department": ["multi_department"], "company": ["all_employees"],
                   "customers": ["all_employees"]}
AUDIENCE_TO_US3 = {"customers": ["employees", "customers"]}   # any other step: employees only
AUDIENCE_TO_ST6 = {"me": "not_shared", "team": "team_channel", "department": "bu",
                   "multi_department": "multi_bu", "company": "org_catalog", "customers": "org_catalog"}
AUDIENCE_TO_CP5 = {"me": "only_me", "team": "teams_channel", "department": "specific_people",
                   "multi_department": "link", "company": "org_catalog", "customers": "org_catalog"}
AUDIENCE_TO_M85 = {"me": "named_people", "team": "teams_channel", "department": "security_group",
                   "multi_department": "whole_org", "company": "whole_org", "customers": "whole_org"}
AUDIENCE_MAPS = {"US1": AUDIENCE_TO_US1, "ST6": AUDIENCE_TO_ST6, "CP5": AUDIENCE_TO_CP5, "M8.5": AUDIENCE_TO_M85}
CUSTOMERS_STEP = "customers"

ROI_FIELDS = ("US2", "VL1", "VL2", "VL3", "VL4", "VL5")   # the ROI card sends all of these, asked or not
YES_NO = ("yes", "no")
ACCESS_WRITE = "write"

HOLDER_SELF = frozenset({"draft", "approved", "conditional", "pilot", "pilot_approved"})
HOLDER_CLOSED = {"rejected", "deferred", "out_of_scope"}


class InterviewError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


# ── Loading and access ───────────────────────────────────────────────────────────────────────
def _sub(claims: Mapping | None) -> str:
    sub = (claims or {}).get("sub")
    if not sub:
        raise InterviewError(401, "Sign in to use the AI initiative interview.")
    return sub


def _load(claims: Mapping, iid: str) -> tuple[dict, Any, Any]:
    sub = _sub(claims)
    if not iid:
        raise InterviewError(400, "initiative_id is required.")
    meta = lg.get_meta(iid)
    if meta is None:
        raise InterviewError(404, "Initiative not found.")
    if meta.get("owner_sub") != sub:
        raise InterviewError(403, "This initiative belongs to someone else.")
    planner.use_phase(meta.get("phase"))
    return meta, kn.load_knowledge(), kn.load_pack(meta.get("policy_pack") or "default")


def _require_draft(meta: Mapping) -> None:
    if meta.get("status") != "draft":
        raise InterviewError(409, "This initiative was already submitted.")


def _lang(meta: Mapping | None) -> str:
    return i18n.norm_lang((meta or {}).get("language"))


def _mode(meta: Mapping | None) -> str:
    return i18n.norm_mode((meta or {}).get("language_mode"))


def _pack_id(company_id: str) -> str:
    if company_id and company_id != "default":
        try:
            kn.load_pack(company_id)
            return company_id
        except kn.KnowledgeError:
            log.warning("interview: no policy pack %r; using default", company_id)
    return "default"


def _applicable(k: Any, pack: Any, ledger: Mapping, tier: int | None) -> set[str]:
    return gating.applicable_questions(k, ledger, gating.make_ctx(ledger, tier, pack))


def _write(iid: str, ledger: dict, rows: list[dict]) -> dict:
    """upsert_rows and return the merged ledger."""
    if rows:
        ledger = {**ledger, **lg.upsert_rows(iid, rows, ledger=ledger)}
    return ledger


def _last_agent_turn(turns: list[dict]) -> dict | None:
    for t in reversed(turns):
        if t.get("role") == "agent":
            return t
    return None


LEFTOVER_NOTE = gating.FOR_REVIEW   # rows routed by the budget / finish step: never worst case (CONTRACT 5.1)
RESTORABLE = frozenset({gating.CONFIRMED, gating.INFERRED, gating.NEEDS_CONFIRMATION})


def leftover_ids(ledger: Mapping) -> list[str]:
    """Questions handed to the AI champion when the interview stopped: the employee can still answer them with
    "Continue" (rows routed to a real owner, such as IT or the site owner, stay with that owner)."""
    return [qid for qid, row in ledger.items()
            if gating.row_status(row) == gating.ROUTED and (row or {}).get("note") == LEFTOVER_NOTE
            and (row or {}).get("routed_to") == planner.DEFAULT_OWNER]


def _route_row(k: Any, route: Mapping, kind: str, ledger: Mapping | None = None) -> dict:
    """A routed row. At `finish` the planner hands every leftover to the champion; a question with its own owner
    (IT for licences, the site owner for classification...) goes to that owner instead. Leftovers carry
    `note: "for_review"`, so they don't count as the worst case. The row keeps its evidence (`card_id`, `asked`),
    so a question that was asked still counts as asked."""
    qid = route["question_id"]
    owner = route["owner"]
    row = {"question_id": qid, "status": gating.ROUTED, "source": "other_person"}
    if kind == "finish":
        owner = k.questions[qid].route_owner or owner
        row["note"] = route.get("note") or LEFTOVER_NOTE
    evidence = ((ledger or {}).get(qid) or {}).get("evidence")
    if evidence:
        row["evidence"] = dict(evidence)
    row["routed_to"] = owner
    return row


def _reopened(k: Any, ledger: Mapping, ctx: Mapping) -> list[dict]:
    """Rows whose module opened again: restore the answer they had before it closed (a card may have set M5.1 while
    M5 was closed), else reset them to empty."""
    rows = []
    for qid in gating.reopened_rows(k, ledger, ctx):
        row = ledger.get(qid) or {}
        before = (row.get("history") or [{}])[-1]
        if before.get("status") in RESTORABLE and not gating.is_blank(row.get("value")):
            rows.append({"question_id": qid, "status": before["status"], "value": row.get("value")})
        else:
            rows.append({"question_id": qid, "status": gating.EMPTY, "value": None})
    return rows


def _routed_item(k: Any, row: Mapping, lang: str = "en") -> dict:
    owner = row.get("routed_to")
    return {"label": profile.label_of(k, row["question_id"], lang), "owner": profile._owner_text(owner, lang),
            "owner_id": owner}


# ── Steps 3-5: gate, score, plan (+ route) ───────────────────────────────────────────────────
# The same fact asked in different sections (deep dive, owner decision 2026-11-26): once one is answered the other is
# filled from it (inferred, source "derived"; the reviewer sees where it came from) instead of being asked again.
_OUR_CLOUD = re.compile(r"\b(our|own)\s+(own\s+)?(azure|aws|gcp|google cloud|cloud|subscription|tenant)\b", re.I)
_ON_PREM = re.compile(r"\b(on[- ]prem(ises)?|our own servers|our servers|our data ?cent(er|re))\b", re.I)


_REGION = re.compile(
    r"\b(?:EU|Europe|European Union|Israel|US|USA|United States|UK)\b(?:\s*\([^)]{1,40}\))?"
    r"|\b(?:Sweden Central|West Europe|North Europe|Israel Central|East US|West US)\b"
    r"|\b(?:us|eu|il|ap|ca|me|sa|af)-(?:central|north|south|east|west|northeast|southeast)-\d\b")


def _where_it_runs(text: Any) -> str | None:
    """M4.2 from the AI product answer, only when it says so plainly ("in our own Azure subscription")."""
    if not isinstance(text, str):
        return None
    if _ON_PREM.search(text):
        return "on_prem"
    return "our_cloud" if _OUR_CLOUD.search(text) else None


ASK_ONLY = frozenset({"KO"})
# Answers that raise the level on their own, so a guess read from another answer must not set them: "sends to an
# outside AI service" (SH3) read from "we plan Azure OpenAI", or "built with: something else" (ST5) read from any
# story (UI test, 2026-11-26). The employee is asked instead; a real platform named in the text is still taken.
NO_GUESS = {"SH3": None, "ST5": frozenset({"other"})}   # question → guessed values to drop (None = any value)


def _guess_dropped(row: Mapping, asked: Iterable[str]) -> bool:
    qid = row.get("question_id")
    if qid in ASK_ONLY:
        return qid not in asked
    if qid not in NO_GUESS or qid in asked:
        return False
    values = NO_GUESS[qid]
    return values is None or row.get("value") in values


def _region(text: Any) -> str | None:
    """M4.4 (where the information is stored) when the message names a region plainly."""
    if not isinstance(text, str):
        return None
    m = _REGION.search(text)
    return m.group(0).strip() if m else None


def _runs_where_said(k: Any, ledger: Mapping, rows: list[dict], message: str, turn_no: int) -> list[dict]:
    """M4.2 ("where would it run") and M4.4 (region) from the employee's own words in the message that named the AI
    product or tool: the extractor keeps only the product ("Azure OpenAI") and drops "in our own Azure subscription,
    data in the EU" (UI test, 2026-11-26). Inferred, so the employee and the CIO can still correct them."""
    if not any(r.get("question_id") in ("ST3", "M4.1") for r in rows):
        return []
    out = []
    for qid, read in (("M4.2", _where_it_runs), ("M4.4", _region)):
        # Not applicable counts as open: the vendor module was closed until this message named the product.
        if qid not in k.questions or gating.row_status(ledger.get(qid)) not in (gating.EMPTY, gating.NOT_APPLICABLE):
            continue
        if any(r.get("question_id") == qid for r in rows):
            continue
        value = read(message)
        if value is None:
            continue
        out.append({"question_id": qid, "value": value, "status": gating.INFERRED, "source": "user_message",
                    "confidence": DERIVED_CONFIDENCE, "evidence": {"turn": turn_no, "quote": ""}})
    return out


# (target, source, value map or function; None = copy the source value as it is.)
# CP6 tools → M8.1 connectors, where they name the same thing (the rest stays for M8.1 to ask).
CONNECTOR_FROM_TOOL = {"power_platform_connectors": "builtin_connector", "custom_connector": "custom_connector",
                       "http_request": "new_api", "mcp_server": "mcp_server"}


def _connectors(value: Any) -> list | None:
    out = [CONNECTOR_FROM_TOOL[v] for v in _as_list(value) if v in CONNECTOR_FROM_TOOL]
    return list(dict.fromkeys(out)) or None


# Whose access it runs with, asked three ways (UI test V7, 2026-11-29): M6.6 (identity), M8.6 (shared agent), CP7
# (Copilot actions). One answer settles the others where the meaning is the same.
SIGNIN_FROM_IDENTITY = {"user_account": "user_signin", "shared_account": "builder_account"}
IDENTITY_FROM_SIGNIN = {"user_signin": "user_account"}
# Who can use it, asked as CP5 (Copilot sharing, the audience slider) and ST6 (sharing) (UI test V8).
SHARING_FROM_AUDIENCE = {"only_me": "not_shared", "specific_people": "specific_people",
                         "teams_channel": "team_channel", "org_catalog": "org_catalog"}
AUDIENCE_FROM_SHARING = {"not_shared": "only_me", "specific_people": "specific_people",
                         "team_channel": "teams_channel", "security_group": "specific_people",
                         "org_catalog": "org_catalog"}

DERIVED = (
    ("M5.1", "AU1", {"act": "read_write"}),                            # acts in systems → changes things
    ("M8.3", "M5.1", {"read_write": "write", "read_only": "read"}),    # the connections do what the systems do
    ("M8.4", "M5.1", {"read_write": "Yes: it creates or updates records in the systems it connects to",
                      "read_only": "No: it only reads"}),
    ("M4.1", "ST3", None),                                             # the AI tool in mind is the product
    ("ST3", "M4.1", None),                                             # ...and the other way round
    ("M4.2", "M4.1", _where_it_runs),
    ("M8.6", "CP7", None),                                             # the same question, same values
    ("CP7", "M8.6", None),
    ("M8.6", "M6.6", SIGNIN_FROM_IDENTITY),
    ("CP7", "M6.6", SIGNIN_FROM_IDENTITY),
    ("M6.6", "M8.6", IDENTITY_FROM_SIGNIN),
    ("M6.6", "CP7", IDENTITY_FROM_SIGNIN),
    ("ST6", "CP5", SHARING_FROM_AUDIENCE),                             # before M8.5, which reads ST6
    ("CP5", "ST6", AUDIENCE_FROM_SHARING),
    ("M8.1", "CP6", _connectors),
    ("M8.5", "ST6", {"not_shared": "named_people", "specific_people": "named_people",
                     "team_channel": "teams_channel", "security_group": "security_group",
                     "bu": "whole_org", "multi_bu": "whole_org", "org_catalog": "whole_org"}),
)
DERIVED_CONFIDENCE = 0.8


def _open(row: Mapping | None) -> bool:
    """Not answered yet: empty, or a leftover handed on at submit (asked again in the "finish the open details" round)."""
    status = gating.row_status(row)
    return status == gating.EMPTY or (status == gating.ROUTED and (row or {}).get("note") == LEFTOVER_NOTE)


def _answered(row: Mapping | None) -> Any:
    """The value of an answered row (confirmed or inferred), else None."""
    return gating.row_value(row) if gating.row_status(row) in (gating.CONFIRMED, gating.INFERRED) else None


def _as_list(value: Any) -> list:
    return value if isinstance(value, list) else [] if value is None else [value]


def _combined(filled: Mapping) -> list[tuple[str, Any, str]]:
    """Carry-overs that need several answers: (target, value, from). UI test, 2026-11-29, 5 of 5 deep dives.
    - SH2 "will anything leave the company?" is "no" when nothing goes to an outside AI service (SH3), the vendor
      doesn't keep the data (M4.3, if asked) and only employees use it (US3).
    - RG1 "is it used for any of these?" (hiring, credit, health…) is "none" when the employee answered "none of these"
      to the restricted uses in step 1 (KO). RG1 doesn't change the level; the CIO sees it came from KO."""
    out = []
    users = _as_list(_answered(filled.get("US3")))
    if (_answered(filled.get("SH3")) == "no" and _answered(filled.get("M4.3")) != "yes"
            and users and set(users) <= {"employees"}):
        out.append(("SH2", "no", "SH3, M4.3, US3"))
    if _as_list(_answered(filled.get("KO"))) == ["none"]:
        out.append(("RG1", ["none"], "KO"))
    return out


def derived_rows(k: Any, ledger: Mapping, applicable: Iterable[str]) -> list[dict]:
    """Rows for open applicable questions that other answers already settle (see DERIVED and _combined)."""
    applicable = set(applicable)
    rows: list[dict] = []
    filled = dict(ledger)
    for target, source, mapping in DERIVED:
        if target not in k.questions or target not in applicable:
            continue
        if not _open(filled.get(target)):
            continue
        src = filled.get(source)
        if gating.row_status(src) not in (gating.CONFIRMED, gating.INFERRED):
            continue
        value = gating.row_value(src)
        if callable(mapping):
            value = mapping(value)
        elif mapping is not None:
            value = mapping.get(value) if isinstance(value, str) else None
        if value in (None, "", gating.UNSURE_VALUE):
            continue
        row = {"question_id": target, "value": value, "status": gating.INFERRED, "source": "derived",
               "confidence": DERIVED_CONFIDENCE, "evidence": {"from": source, "quote": ""}, "note": None,
               "routed_to": None}
        rows.append(row)
        filled[target] = row     # a chain (AU1 → M5.1 → M8.3) settles in one pass
    for target, value, source in _combined(filled):
        if target in k.questions and target in applicable and _open(filled.get(target)):
            row = {"question_id": target, "value": value, "status": gating.INFERRED, "source": "derived",
                   "confidence": DERIVED_CONFIDENCE, "evidence": {"from": source, "quote": ""}, "note": None,
                   "routed_to": None}
            rows.append(row)
            filled[target] = row
    return rows


def _settle(iid: str, k: Any, pack: Any, ledger: dict, *, pattern_applied: bool = False, budget: int | None = None,
            lang: str = "en", checked: Any = (), override: Mapping | None = None):
    """Gate, compute the tier, plan the next move; write routes and re-plan until a move has none.
    `budget`: the question budget when META carries one (the deep dive, a Continue round, a re-assessment, an
    edit); such a budget is a hard limit (planner `strict`).
    `checked`: consistency checks already asked (META `checked`), so each is asked once.
    `override`: a reviewer's tier override (META `tier_override`); the stored tier and route keep it.

    Returns (ledger, tier result, move, routed_now). `routed_now` lists the "not sure" answers handed to someone in
    this call ([{label, owner, owner_id}]), for the reply. The tier is frozen before the finish routes are written:
    leftovers handed to the review never change it."""
    result = tiers.compute_tier(k, pack, ledger)
    ctx = gating.make_ctx(ledger, result.tier, pack)
    rows = [{"question_id": q, "status": gating.NOT_APPLICABLE} for q in gating.not_applicable_rows(k, ledger, ctx)]
    rows += _reopened(k, ledger, ctx)
    if rows:
        ledger = _write(iid, ledger, rows)
        result = tiers.compute_tier(k, pack, ledger)
    derived = derived_rows(k, ledger, gating.applicable_questions(k, ledger, gating.make_ctx(ledger, result.tier, pack)))
    if derived:
        ledger = _write(iid, ledger, derived)
        result = tiers.compute_tier(k, pack, ledger)

    plan = {"pattern_applied": pattern_applied, "checked": tuple(checked or ()),
            **({"budget": int(budget), "strict": True} if budget else {})}
    move = planner.next_move(k, pack, ledger, result, **plan)
    routed_now: list[dict] = []
    frozen = None
    for _ in range(MAX_SETTLE_ROUNDS):
        if not move.routes:
            break
        if move.kind == "finish" and frozen is None:
            frozen = result
        routes = [_route_row(k, r, move.kind, ledger) for r in move.routes]
        if move.kind == "route":
            routed_now += [_routed_item(k, r, lang) for r in routes]
        ledger = _write(iid, ledger, routes)
        result = tiers.compute_tier(k, pack, ledger)
        move = planner.next_move(k, pack, ledger, result, **plan)
    if frozen is not None:
        result = _freeze(frozen, result)

    from backend.interview import assessment
    effective = assessment.apply_override(result, pack, override)
    route = effective.route or {}
    lg.update_meta(iid, tier=effective.tier, tier_provisional=result.provisional,
                   route=route.get("id") or route.get("route"))
    return ledger, result, move, routed_now


def _freeze(frozen: Any, fresh: Any) -> Any:
    """The tier as it was before the finish routes, with the open items of the routed ledger."""
    frozen.open_items = fresh.open_items
    return frozen


# ── Responses ────────────────────────────────────────────────────────────────────────────────
def _progress(k: Any, pack: Any, ledger: Mapping, result: Any, done: bool, lang: str = "en",
              budget: Any = None) -> dict:
    """`budget`: META's question budget (the deep dive, Continue and reassess rounds set one), as the planner uses."""
    if done:
        answered = planner.progress(k, pack, ledger, result.tier)["answered"] if result else 0
        return {"answered": answered, "remaining": 0, "label": planner.progress_label(0, lang)}
    try:
        budget = int(budget) if budget else None
    except (TypeError, ValueError):
        budget = None
    p = planner.progress(k, pack, ledger, result.tier, budget=budget)
    return {**p, "label": planner.progress_label(p["remaining"], lang)}


def _respond(iid: str, k: Any, pack: Any, ledger: Mapping, result: Any, reply: str, card: dict | None, *,
             done: bool = False, final: dict | None = None, turns: list | None = None,
             meta: Mapping | None = None, lang: str | None = None, mode: str | None = None,
             examples: list[str] | None = None) -> dict:
    """A TurnResponse. `lang` / `mode` default to META's (`meta`), else English / auto.
    `examples`: sample ideas the employee can tap to start (only on the opening message)."""
    tier = result.tier if result else None
    lang = i18n.norm_lang(lang or (meta or {}).get("language"))
    mode = i18n.norm_mode(mode or (meta or {}).get("language_mode"))
    out = {
        "initiative_id": iid,
        "reply": reply,
        "card": card,
        "summary": profile.summary_sections(k, ledger, _applicable(k, pack, ledger, tier), lang),
        "progress": _progress(k, pack, ledger, result, done, lang, budget=(meta or {}).get("budget")),
        "done": done,
        "result": final if done else None,
        "language": lang,
        "language_mode": mode,
        "phase": planner.current_phase(),
    }
    if examples:
        out["examples"] = list(examples)
    if turns is not None:
        out["turns"] = [{"role": t.get("role"), "text": t.get("text") or "",
                         **({"card": t["card"]} if t.get("card") else {})} for t in turns]
    if done and meta is not None:
        out.update(review_state(meta))
    return out


def review_state(meta: Mapping) -> dict:
    """Session 10, after submit: the status, the reviewer's decision and an open reviewer question (names only)."""
    review = meta.get("review") or None
    pending = meta.get("pending_question") or None
    return {
        "status": meta.get("status"),
        "review": {"status": review.get("status"), "conditions": list(review.get("conditions") or []),
                   "note": review.get("note"), "by": (review.get("by") or {}).get("name"), "at": review.get("at")}
        if review else None,
        "pending_question": {"text": pending.get("text"), "by": (pending.get("by") or {}).get("name"),
                             "at": pending.get("at")} if pending else None,
        "declared_at": (meta.get("declaration") or {}).get("at"),
        # Questions the employee can still answer with "Continue" (only while no decision was made).
        "leftovers": 0 if review else int(meta.get("leftovers") or 0),
        "phase": meta.get("phase"),
    }


def _reply(k: Any, move: Any, summary: str, message: str, language: str, started: float | None,
           final: dict | None = None, routed_now: list | None = None) -> str:
    """The LLM reply within what is left of TURN_BUDGET_S; the template when under 2 s are left."""
    timeout = None
    if started is not None:
        timeout = TURN_BUDGET_S - (time.monotonic() - started)
        if timeout < llm.MIN_CALL_S:
            log.warning("interview: %.1fs left in the turn; using the template reply", timeout)
            return llm.fallback_reply(k, move, language, final, routed_now)
    return llm.write_reply(k, move, summary, message, language, final, routed_now=routed_now or None,
                           timeout=timeout)


def _advance(iid: str, meta: dict, k: Any, pack: Any, ledger: dict, *, message: str, language: str,
             started: float | None, pattern_applied: bool = False, note: str | None = None) -> dict:
    """Steps 3-6 after the ledger was updated: settle, then either finish or reply with the next move. `note` goes
    before the reply (e.g. which answers a correction changed)."""
    ledger, result, move, routed_now = _settle(iid, k, pack, ledger, pattern_applied=pattern_applied,
                                               budget=meta.get("budget"), lang=language,
                                               checked=meta.get("checked") or (),
                                               override=meta.get("tier_override"))
    move.card = planner.localize_card(move.card, k, pack, ledger, language) if language != "en" else move.card
    if move.kind == "finish":
        return _finish(iid, meta, k, pack, ledger, result, move, message=message, language=language, started=started,
                       routed_now=routed_now)
    summary = planner.state_summary(k, pack, ledger, result)
    reply = _reply(k, move, summary, message, language, started, routed_now=routed_now)
    if note:
        reply = f"{note}\n\n{reply}"
    lg.append_turn(iid, "agent", reply, card=move.card)
    fields = {"last_asked": list(move.question_ids)}
    if getattr(move, "check", None):
        fields["checked"] = [*(meta.get("checked") or []), move.check]
    title = _title(ledger)
    if title and title != meta.get("title"):
        fields["title"] = title
    lg.update_meta(iid, **fields)
    return _respond(iid, k, pack, ledger, result, reply, move.card, meta=meta, lang=language)


TITLE_WORDS = 6


def _title(ledger: Mapping) -> str | None:
    """The name (ID1), else the first words of the idea (BP1), so a known idea is never "Untitled"."""
    name = gating.row_value(ledger.get("ID1"))
    if isinstance(name, str) and name.strip() and name.strip() != gating.UNSURE_VALUE:
        return name.strip()
    idea = gating.row_value(ledger.get("BP1"))
    if isinstance(idea, str) and idea.strip() and idea.strip() != gating.UNSURE_VALUE:
        words = idea.split()
        return " ".join(words[:TITLE_WORDS]) + ("…" if len(words) > TITLE_WORDS else "")
    return None


# ── Finish ───────────────────────────────────────────────────────────────────────────────────
OPENING_EXAMPLES = 3


def opening_examples(lang: str = "en") -> list[str]:
    """Sample ideas for the opening message (i18n `examples.1..3`), so a blank box never stalls the employee."""
    return [i18n.t(f"examples.{n}", lang) for n in range(1, OPENING_EXAMPLES + 1) if i18n.has(f"examples.{n}")]


def idea_summary(k: Any, pack: Any, ledger: Mapping, result: Any, lang: str = "en") -> dict:
    """Phase 1's extra result fields for the manager: {phase: 1, deep_dive: [{topic, items}], deep_dive_needed}.
    `deep_dive` lists, by topic, what the deep dive will ask if the manager decides to go ahead."""
    by_domain: dict[str, list[str]] = {}
    for qid in planner.deep_dive_questions(k, pack, ledger, result.tier):
        domain = k.questions[qid].domain
        by_domain.setdefault(domain, []).append(profile.label_of(k, qid, lang))
    topics = [{"topic": i18n.t(f"domain.{d}", lang) if i18n.has(f"domain.{d}") else d.replace("_", " "),
               "items": items} for d, items in by_domain.items()]
    need_from = int((getattr(pack, "raw", None) or {}).get("deep_dive_required_from_tier") or 2)
    return {"phase": 1, "deep_dive": topics,
            "deep_dive_needed": bool(result.tier and result.tier >= need_from and topics),
            "idea_reviewer": idea_reviewer(pack, lang)}


def idea_reviewer(pack: Any, lang: str = "en") -> str:
    """Who reads a phase-1 idea: the pack's `idea_reviewer` text, else "your AI champion" (not the tier's decider,
    which describes the final approval route)."""
    custom = (getattr(pack, "raw", None) or {}).get("idea_reviewer")
    if isinstance(custom, Mapping):
        text = i18n.pick(custom, "text", lang)
        if text:
            return text
    return i18n.t("holder.idea_reviewer", lang)


def build_result(k: Any, result: Any, similar: list[dict], ledger: Mapping, lang: str = "en") -> dict:
    """CONTRACT 4 InterviewResult from the TierResult, in `lang`."""
    route = result.route or {}
    return {
        "tier": result.tier,
        "in_scope": result.in_scope,
        "explanation": tiers.explain(result, lang),
        "decider": i18n.pick(route, "decider", lang) or i18n.pick(route, "message", lang) or "",
        "sla_days": int(route.get("sla_days") or 0),
        "can_start_now": i18n.pick(result.safe_lane, "text", lang) if result.safe_lane else None,
        "similar": similar,
        "open_items": open_items(k, result, ledger, lang),
    }


def result_for(meta: Mapping, lang: str) -> dict | None:
    """The stored InterviewResult in `lang`: `result_he` in Hebrew when there is one, else `result` (English)."""
    if i18n.norm_lang(lang) == "he" and meta.get("result_he"):
        return meta["result_he"]
    return meta.get("result")


def open_items(k: Any, result: Any, ledger: Mapping, lang: str = "en") -> list[dict]:
    """Routed / unsure rows for the employee, one line per owner: the first question (knowledge order, so core
    questions first) plus "(+N more)". Leftovers handed to the champion at the end are a single line too."""
    by_owner: dict[str, list[str]] = {}
    leftovers = 0
    for item in result.open_items:
        row = ledger.get(item["question_id"]) or {}
        if row.get("note") == LEFTOVER_NOTE and item["owner"] == planner.DEFAULT_OWNER:
            leftovers += 1
            continue
        by_owner.setdefault(profile._owner_text(item["owner"], lang), []).append(
            profile.label_of(k, item["question_id"], lang))
    items = [{"label": i18n.t("result.more", lang, label=labels[0], n=len(labels) - 1) if len(labels) > 1 else labels[0],
              "owner": owner}
             for owner, labels in by_owner.items()]
    if leftovers:
        label = (i18n.t("result.leftover_one", lang) if leftovers == 1
                 else i18n.t("result.leftover_many", lang, n=leftovers))
        items.append({"label": label, "owner": profile._owner_text(planner.DEFAULT_OWNER, lang)})
    return items


def _finish(iid: str, meta: dict, k: Any, pack: Any, ledger: dict, result: Any, move: Any, *, message: str,
            language: str, started: float | None, routed_now: list | None = None) -> dict:
    from backend.interview import assessment
    meta = {**meta, "title": meta.get("title") or _title(ledger)}
    # Similar initiatives are for reviewers only for now (similar.py, shown in the review console): none here.
    similar: list[dict] = []
    override = meta.get("tier_override")
    effective = assessment.apply_override(result, pack, override)
    # English for the reviewer, Hebrew for the employee; a reviewer's override is kept and explained first.
    with_similar = {**meta, "result": {"similar": similar}}
    final = assessment.build_final(k, pack, with_similar, ledger, result)
    final_he = assessment.build_final(k, pack, with_similar, ledger, result, "he")
    phase1 = planner.current_phase() == 1 and result.in_scope
    if phase1:
        final = {**final, **idea_summary(k, pack, ledger, result, "en")}
        final_he = {**final_he, **idea_summary(k, pack, ledger, result, "he")}
    shown = final_he if language == "he" else final
    prof = profile.build_profile({**meta, "status": "submitted"}, ledger, effective, pack, k, similar)
    if override:
        prof["assessment"]["tier_override"] = dict(override)
        prof["assessment"]["tier_computed"] = result.tier
    summary = planner.state_summary(k, pack, ledger, result)
    reply = _reply(k, move, summary, message, language, started, shown, routed_now)
    lg.append_turn(iid, "agent", reply)
    status = ("idea_submitted" if phase1 else "submitted") if result.in_scope else "out_of_scope"
    route = effective.route or {}
    fields = {}
    if meta.get("deep_dive") and not meta["deep_dive"].get("done_at") and planner.current_phase() == 2:
        fields["deep_dive"] = {**meta["deep_dive"], "done_at": lg._now()}      # the deep dive is over
    meta = lg.update_meta(iid, status=status, profile=prof, result=final, result_he=final_he, last_asked=[],
                          title=meta["title"], submitted_reply=reply, tier_computed=result.tier, risk=result.risk,
                          tier=effective.tier, route=route.get("id") or route.get("route"),
                          leftovers=len(leftover_ids(ledger)) if result.in_scope else 0, **fields)
    # Session 10: send the routed questions to their owners (never raises).
    from backend.interview import classify, router
    router.after_submit(iid, meta, k, pack, ledger)
    # After every submit (the idea, and again after a deep dive): recommend where to build it, in the background.
    # A Copilot recommendation needs no deep dive; the employee gets the prompts (prompts.py). Never raises.
    if result.in_scope:
        classify.start(iid)
    # Reviewers see the company's initiatives that address the same need (similar.py, one model call). Never raises.
    from backend.interview import similar as similar_ideas
    similar_ideas.start(iid)
    return _respond(iid, k, pack, ledger, result, reply, None, done=True, final=shown, meta=meta, lang=language)


# ── Public API ───────────────────────────────────────────────────────────────────────────────
def start(claims: Mapping, company_id: str = "default", language_mode: Any = "auto", language: Any = None) -> dict:
    """A new interview. `language_mode`: auto | he | en (the employee's choice); `language`: the client's hint
    (last language used, else the browser's) for auto mode before the employee writes anything."""
    sub = _sub(claims)
    mode = i18n.norm_mode(language_mode)
    lang = i18n.initial_language(mode, language)
    company_id = company_id or "default"
    pack_id = _pack_id(company_id)
    k, pack = kn.load_knowledge(), kn.load_pack(pack_id)
    owner = {"sub": sub, "name": claims.get("name"), "email": claims.get("email")}
    iid = lg.create_initiative(owner, company_id, pack_id)

    rows = []
    who = claims.get("name") or claims.get("email")
    if who:
        rows.append({"question_id": "ID2", "value": who, "status": gating.INFERRED, "source": "sign_in",
                     "confidence": 1.0, "evidence": {"turn": 0, "quote": ""}})
    if claims.get("department"):
        rows.append({"question_id": "ID3", "value": claims["department"], "status": gating.INFERRED,
                     "source": "sign_in", "confidence": 1.0, "evidence": {"turn": 0, "quote": ""}})
    ledger = _write(iid, {}, rows)

    first = (claims.get("name") or "").split()[0] if claims.get("name") else ""
    greeting = i18n.t("greeting.named", lang, name=first) if first else i18n.t("greeting.anon", lang)
    # Phase 1 opens with the employee's own words, not a form: the agent infers what it can from the story and
    # asks only what is missing. The pattern picker comes later, and only if the story doesn't say what it is.
    reply = f"{greeting} {i18n.t('greeting.open', lang)}"
    lg.append_turn(iid, "agent", reply)
    lg.update_meta(iid, last_asked=["BP1"], language=lang, language_mode=mode, phase=1)
    planner.use_phase(1)
    result = tiers.compute_tier(k, pack, ledger)
    return _respond(iid, k, pack, ledger, result, reply, None, lang=lang, mode=mode,
                    examples=opening_examples(lang))


def _status_for(qid: str, value: Any, confidence: float, asked: set[str], conf: Mapping) -> str | None:
    if value == UNSURE:
        return gating.UNSURE
    if qid in asked and confidence >= conf["confirm_min"]:
        return gating.CONFIRMED
    if confidence >= conf["inferred_min"]:
        return gating.INFERRED
    if confidence >= conf["confirm_min"]:
        return gating.NEEDS_CONFIRMATION
    return None


def extract_rows(updates: list[dict], ledger: Mapping, asked: list[str], conf: Mapping, turn_no: int,
                 correction: bool) -> list[dict]:
    """Step 1: map LLM updates to ledger rows with the pack's confidence thresholds."""
    asked_set = set(asked or [])
    rows = []
    for u in updates:
        qid, value = u["question_id"], u["value"]
        confidence = float(u.get("confidence") or 0.0)
        existing = ledger.get(qid) or {}
        locked = gating.row_status(existing) == gating.CONFIRMED
        if locked and not correction and qid not in asked_set:
            continue  # a confirmed answer only changes on an explicit correction
        status = _status_for(qid, value, confidence, asked_set, conf)
        if locked and correction and status is not None:
            status = gating.CONFIRMED if value != UNSURE else gating.UNSURE
        if status is None:
            continue
        evidence = {"turn": turn_no, "quote": u.get("quote") or ""}
        if qid in asked_set:   # an answer, or "not sure", to the question just asked (one ask per message)
            evidence["asked"] = True
        rows.append({"question_id": qid, "value": "unsure" if value == UNSURE else value, "status": status,
                     "source": "user_message", "confidence": confidence, "evidence": evidence})
    return rows


FREE_TEXT = frozenset({"text", "person", "date"})

# Words that usually mean "change an earlier answer". Only then are the confirmed answers offered to the extractor
# (a longer prompt every turn would cost time against its deadline). Over-matching only costs a few tokens.
CORRECTION_CUES = re.compile(
    r"\b(correct(ion|ing)?|actually|instead|change|changed|wrong|mistake|meant|rather|update)\b|\bnot\s+\w+\s*,"
    r"|תיקון|לתקן|בעצם|טעיתי|טעות|לא נכון|במקום|התכוונתי|לשנות|תשנה|שנה את",
    re.IGNORECASE,
)


def looks_like_correction(message: str) -> bool:
    return bool(CORRECTION_CUES.search(message or ""))


def changed_answers(k: Any, ledger: Mapping, rows: list[dict], lang: str = "en") -> list[str]:
    """`label: old → new` for each confirmed answer a typed correction replaced."""
    out = []
    for r in rows:
        qid = r["question_id"]
        before = ledger.get(qid)
        if gating.row_status(before) != gating.CONFIRMED or r.get("status") != gating.CONFIRMED:
            continue
        old, new = gating.row_value(before), r.get("value")
        if old == new or qid not in k.questions:
            continue
        q = k.questions[qid]
        out.append(f"{planner.label_of(k, qid, lang)}: {planner.display_value(q, old, lang)} → "
                   f"{planner.display_value(q, new, lang)}")
    return out


def unanswered_rows(k: Any, ledger: Mapping, asked: list[str], rows: list[dict], message: str, turn_no: int,
                    misses: int) -> list[dict]:
    """Never block: when the employee replied to a plain question and the extractor found nothing for it, a free-text
    question takes the message as the answer; any other question becomes `unsure` on the second miss.
    A combined ask (several questions) with no answer found at all: the message answers its first free-text question;
    the others stay open and are asked again."""
    if not asked or any(r["question_id"] in asked for r in rows):
        return []
    if len(asked) > 1:
        free = [q for q in asked if (k.questions.get(q) and k.questions[q].answer_type in FREE_TEXT)]
        if not free:
            return []
        asked = free[:1]
    qid = asked[0]
    q = k.questions.get(qid)
    if q is None or gating.row_status(ledger.get(qid)) not in planner.ASKABLE:
        return []
    evidence = {"turn": turn_no, "quote": message[:200], "asked": True}
    if q.answer_type in FREE_TEXT:
        return [{"question_id": qid, "value": message, "status": gating.CONFIRMED, "source": "user_message",
                 "confidence": 1.0, "evidence": evidence}]
    if misses >= 1:
        return [{"question_id": qid, "value": "unsure", "status": gating.UNSURE, "source": "user_message",
                 "confidence": 1.0, "evidence": evidence, "note": "unclear answer"}]
    return []


def _stems(text: Any) -> set[str]:
    out = set()
    for w in profile.keywords(text):
        if w.endswith("ies") and len(w) > 4:
            w = w[:-3] + "y"
        elif w.endswith("s") and not w.endswith("ss") and len(w) > 3:
            w = w[:-1]
        out.add(w)
    return out


def match_pattern(k: Any, ledger: Mapping) -> str | None:
    """Deterministic best pattern: 3 × shared ST1 values + shared words between the story and the pattern."""
    st1 = gating.row_value(ledger.get("ST1"))
    st1 = set(st1 if isinstance(st1, list) else [st1] if st1 else [])
    if st1 == {"other"}:
        return None
    story = _stems(" ".join(str(gating.row_value(ledger.get(q)) or "") for q in ("BP1", "ID1", "ST4")))
    best, best_score = None, 0
    for p in k.patterns.values():
        p_st1 = set(p.prefill.get("ST1") or [])
        words = _stems(" ".join([p.title, p.archetype.replace("_", " "), *p.typical_systems]))
        score = 3 * len(st1 & p_st1) + len(story & words)
        if score > best_score:
            best, best_score = p.id, score
    return best if best_score >= max(PATTERN_MIN_SCORE, 3 if not story else PATTERN_MIN_SCORE) else None


def _apply_pattern(iid: str, k: Any, ledger: dict, pattern_id: str, *, skip: tuple = ()) -> dict:
    """Write the pattern prefill into empty rows (inferred, source: pattern) and set META pattern_id."""
    pattern = k.patterns[pattern_id]
    rows = []
    for qid, value in pattern.prefill.items():
        if qid in skip or qid not in k.questions or gating.row_status(ledger.get(qid)) != gating.EMPTY:
            continue
        rows.append({"question_id": qid, "value": value, "status": gating.INFERRED, "source": "pattern",
                     "confidence": PATTERN_CONFIDENCE, "evidence": {"pattern": pattern_id, "quote": ""}})
    ledger = _write(iid, ledger, rows)
    lg.update_meta(iid, pattern_id=pattern_id)
    return ledger


def _is_repeat(iid: str, client_turn_id: Any) -> bool:
    """The last user/card turn already has this client_turn_id: the client is retrying (e.g. after a 504)."""
    if not client_turn_id:
        return False
    for t in reversed(lg.get_turns(iid, 10)):
        if t.get("role") in ("user", "card"):
            return t.get("client_turn_id") == str(client_turn_id)
    return False


def turn(claims: Mapping, iid: str, message: str, client_turn_id: str | None = None) -> dict:
    meta, k, pack = _load(claims, iid)
    if _is_repeat(iid, client_turn_id):
        log.info("interview: repeated client_turn_id %s; returning the current state", client_turn_id)
        return _current(iid, meta, k, pack)
    _require_draft(meta)
    message = (message or "").strip()
    if not message:
        raise InterviewError(400, "message is required.")
    started = time.monotonic()

    # 1. Extract.
    turn_no = lg.append_turn(iid, "user", message, client_turn_id=client_turn_id)
    ledger = lg.get_ledger(iid)
    current = tiers.compute_tier(k, pack, ledger)
    applicable = _applicable(k, pack, ledger, current.tier)
    open_ids = [q for q in k.questions if q in applicable and gating.row_status(ledger.get(q)) != gating.CONFIRMED]
    asked = list(meta.get("last_asked") or [])
    turns = lg.get_turns(iid, TURNS_FOR_EXTRACT)[:-1]  # the new message is passed on its own
    # A typed correction needs the confirmed answers in front of the extractor (UI test V5, 2026-11-29).
    confirmed = None
    if looks_like_correction(message):
        confirmed = {q: planner.display_value(k.questions[q], gating.row_value(ledger.get(q)))
                     for q in k.questions if q in applicable and gating.row_status(ledger.get(q)) == gating.CONFIRMED}
    # llm.extract has its own deadline (14 s) and returns no updates when it is late.
    kwargs = {"confirmed": confirmed} if confirmed else {}
    extracted = llm.extract(k, planner.state_summary(k, pack, ledger, current), turns, message, open_ids,
                            asked_question_ids=asked, **kwargs)
    # Auto mode follows the employee (an English system name in a Hebrew message stays Hebrew; "Excel" alone
    # doesn't flip a Hebrew conversation); a pinned language ignores what they type.
    language = i18n.resolve_language(message, meta.get("language"), _mode(meta))
    if language != meta.get("language"):
        lg.update_meta(iid, language=language)
        meta = {**meta, "language": language}
    rows = extract_rows(list(extracted), ledger, asked, pack.confidence, turn_no,
                        bool(getattr(extracted, "correction", False)))
    rows += unanswered_rows(k, ledger, asked, rows, message, turn_no, int(meta.get("unanswered") or 0))
    # Restricted uses (KO) is a compliance answer: only the employee's own answer to it counts, never a guess read
    # from the story (UI test, 2026-11-26: "None of these" was inferred and the question never asked).
    rows = [r for r in rows if not _guess_dropped(r, asked)]
    rows += _runs_where_said(k, ledger, rows, message, turn_no)
    answered_any = not asked or any(r["question_id"] in asked for r in rows)
    changes = changed_answers(k, ledger, rows, language)
    ledger = _write(iid, ledger, rows)
    lg.update_meta(iid, unanswered=0 if answered_any else int(meta.get("unanswered") or 0) + 1)

    # 2. Pattern match.
    pattern_applied = False
    filled = any(gating.row_status(ledger.get(q)) not in (gating.EMPTY, gating.UNSURE) for q in ("ST1", "BP1"))
    if filled and not meta.get("pattern_id"):
        pid = match_pattern(k, ledger)
        if pid:
            ledger = _apply_pattern(iid, k, ledger, pid)
            meta = {**meta, "pattern_id": pid}
            pattern_applied = True

    # 3-6.
    note = i18n.t("edit.changed", language, changes="; ".join(changes)) if changes else None
    return _advance(iid, meta, k, pack, ledger, message=message, language=language, started=started,
                    pattern_applied=pattern_applied, note=note)


# ── Card answers ─────────────────────────────────────────────────────────────────────────────
def _num(value: Any) -> float | None:
    if isinstance(value, bool) or value in (None, UNSURE, SKIP):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        raise InterviewError(400, f"Expected a number, got {value!r}.") from None


def _check_roi(card: Mapping, answers: dict) -> dict:
    """Re-check the ROI formula: people × hours × share × working_weeks hours a year, × hourly cost = VL4.
    VL4 must be reachable with a share (VL3) between 0 and 1; with no hourly cost there is no ceiling to check.
    Returns extra answers (VL3 from VL4 when the card did not send it)."""
    people, hours, value = _num(answers.get("US2")), _num(answers.get("VL2")), _num(answers.get("VL4"))
    share = _num(answers.get("VL3"))
    for name, v in (("people", people), ("hours", hours), ("yearly value", value)):
        if v is not None and v < 0:
            raise InterviewError(400, f"The {name} can't be negative.")
    if share is not None and not 0 <= share <= 1:
        raise InterviewError(400, "The share of time saved must be between 0 and 1.")
    if None in (people, hours, value):
        return {}
    weeks = float(card.get("working_weeks") or 46)
    cost = float(card.get("hourly_cost") or 0)
    ceiling = people * hours * weeks * cost
    if cost > 0 and value > ceiling * 1.01 + 1:
        raise InterviewError(400, "The yearly value is more than the time spent could be worth; please check the numbers.")
    extra = {}
    if share is None and ceiling > 0:
        extra["VL3"] = round(value / ceiling, 2)
    return extra


def _hours_saved(card: Mapping, values: Mapping) -> float | None:
    """people × hours a week × share saved × working weeks, from the ROI card's answers (None if one is missing)."""
    try:
        people, hours, share = (float(values[q]) for q in ("US2", "VL2", "VL3"))
    except (KeyError, TypeError, ValueError):
        return None
    return people * hours * share * float(card.get("working_weeks") or 46)


def _value_chips(value: Any) -> Any:
    """VL1 from the ROI card is text (the chip labels joined); an older client sends a list."""
    if isinstance(value, list):
        return ", ".join(str(v) for v in value if str(v).strip()) or None
    if isinstance(value, str) and not value.strip():
        return None
    return value


def _data_checker(k: Any, card: Mapping, answers: Mapping, values: dict, ledger: Mapping) -> None:
    """`_items` (tile values) → SN1/SN2/SN3/SN5 yes/no and M1.2/M1.3 lists, with planner.DATA_ITEMS as the only map.

    A ticked tile sets its question to "yes" and adds its `fields`; a question on the card with no tick is "no"
    (a list question gets ["none"]). "None of these" also sets SN1-SN3 and SN5 to "no" where the card showed their
    tiles and they are still open.
    SN4 passes through as sent. Unknown tiles are a 400."""
    picked = answers.get("_items")
    if picked is None:
        return                                   # an older client sending per-question answers
    qids = list(card.get("question_ids") or [])
    on_card = [q for q in qids if q in planner.DATA_CHECKER_QUESTIONS]
    if picked in (UNSURE, SKIP):
        for qid in on_card:
            values[qid] = picked
        return
    if isinstance(picked, str):
        picked = [picked]
    if not isinstance(picked, list):
        raise InterviewError(400, "_items must be a list of tile values.")
    tiles = {item["value"]: item for item in planner.DATA_ITEMS}
    unknown = [v for v in picked if v not in tiles]
    if unknown:
        raise InterviewError(400, f"Unknown data tile(s) {unknown}.")
    ticked = [tiles[v] for v in picked if tiles[v]["question_id"]]
    yes = {item["question_id"] for item in ticked}
    fields: dict[str, list] = {}
    for item in ticked:
        for key, vals in item["fields"].items():
            fields.setdefault(key, [])
            fields[key] += [v for v in vals if v not in fields[key]]
    for qid in yes:
        values[qid] = "yes"
    for key, vals in fields.items():
        values[key] = vals
    for qid in on_card:
        if qid in planner.DATA_ITEM_QUESTIONS and qid not in yes:
            values[qid] = "no"
        elif qid in planner.DATA_ITEM_FIELDS and qid not in fields:
            values[qid] = ["none"]
    if "none" in picked and not ticked:
        # Only the yes/no questions whose tiles the card showed (a card about kinds of personal details shows no
        # financials tile, so "none" says nothing about SN2), and only while they are still open.
        shown = {item.get("question_id") for item in card.get("items") or []}
        for qid in planner.DATA_ITEM_QUESTIONS:
            if qid in shown and qid not in values and gating.row_status(ledger.get(qid)) in planner.ASKABLE:
                values[qid] = "no"


def _data_checker_other(card: Mapping, answers: Mapping, values: dict, evidence: dict) -> None:
    """The "Something else sensitive" tile and its words (`_items_other`). On a card about the kinds of details
    (M1.3 on it) it is a kind: M1.3 gets "other". Otherwise the words go on SN1, and an SN1 "no" becomes not sure:
    it may be about people, so the personal data questions stay open."""
    picked = answers.get("_items")
    text = answers.get("_items_other")
    if not isinstance(picked, list) or OTHER_VALUE not in picked or not isinstance(text, str) or not text.strip():
        return
    text = " ".join(text.split())[:OTHER_TEXT_MAX]
    if "M1.3" in (card.get("question_ids") or []):
        values["M1.3"] = [v for v in values.get("M1.3") or [] if v != "none"] + [OTHER_VALUE]
        target = "M1.3"
    else:
        if values.get("SN1") == "no":
            values["SN1"] = UNSURE
        target = "SN1"
    evidence[target] = {**evidence.get(target, {}), "quote": text, "other_text": text}


def _normalise(k: Any, card: Mapping, answers: dict, ledger: Mapping | None = None) -> tuple[dict, dict, str | None]:
    """Card answers → ({qid: value}, {qid: extra evidence}, pattern_id). Values may still be UNSURE / SKIP.
    CONTRACT 5 as amended by CONTRACT 5.1 (session 11)."""
    kind = card.get("type")
    qids = list(card.get("question_ids") or [])
    ledger = ledger or {}
    values, evidence, pattern_id = {}, {}, None
    allowed = set(qids)
    if kind == "data_checker":
        for item in card.get("items") or []:  # an older client may send M1.2 / M1.3 itself
            allowed.update((item.get("fields") or {}).keys())
    elif kind == "roi_calculator":
        allowed.update(ROI_FIELDS)
    for key, value in answers.items():
        if key in allowed and key in k.questions:
            values[key] = value

    if kind == "pattern_picker":
        chosen = values.get("ST1")
        if isinstance(chosen, str) and chosen in k.patterns:
            pattern_id = chosen
            values["ST1"] = list(k.patterns[chosen].prefill.get("ST1") or ["other"])
        elif chosen not in (UNSURE, SKIP, None):
            values["ST1"] = ["other"]
    elif kind == "audience_scale":
        steps = set()
        for qid in qids:
            step = values.get(qid)
            if step in (UNSURE, SKIP, None):
                continue
            if step not in AUDIENCE_TO_ST6:
                raise InterviewError(400, f"Unknown audience step {step!r}.")
            steps.add(step)
            if qid == "US3":
                values[qid] = AUDIENCE_TO_US3.get(step, ["employees"])
            elif qid in AUDIENCE_MAPS:
                values[qid] = AUDIENCE_MAPS[qid][step]
        if CUSTOMERS_STEP in steps:   # always, even when US3 was filled before: this is the scope gate
            values["US3"] = AUDIENCE_TO_US3[CUSTOMERS_STEP]
    elif kind == "data_checker":
        _data_checker(k, card, answers, values, ledger)
    elif kind == "system_picker":
        first = qids[0] if qids else None
        access = answers.get(f"{first}_access") if first else None
        if isinstance(access, dict) and access and values.get(first) not in (UNSURE, SKIP):
            evidence[first] = {"access": access}
            # The card implies M5.1 even when it was not on it (CONTRACT 5.1). Every system starts on "Only look", so
            # an all-read card can't tell a choice from the default: it never downgrades an earlier "it changes
            # things" (UI test V6, 2026-11-29: the sources card overwrote M5.1 read_write with read_only).
            writes = any(v == ACCESS_WRITE for v in access.values())
            if writes or _answered(ledger.get("M5.1")) != "read_write":
                values["M5.1"] = "read_write" if writes else "read_only"
    elif kind == "autonomy_picker":
        oversight = values.get(planner.OVERSIGHT_QUESTION)
        if oversight is not None and oversight not in (*YES_NO, UNSURE, SKIP):
            raise InterviewError(400, f"A person checks its work: expected yes, no or not sure, got {oversight!r}.")
    elif kind == "roi_calculator":
        if "VL1" in values:
            chips = _value_chips(values["VL1"])
            if chips is None:
                values.pop("VL1")
            else:
                values["VL1"] = chips
        values.update(_check_roi(card, values))
        if "VL1" in qids and "VL1" not in values:
            # No "other value" chip ticked: the time it saves is how they will know it worked. Without this the
            # question stays empty and the same card comes back (deep dive, 2026-11-26).
            saved = _hours_saved(card, values)
            if saved is not None:
                values["VL1"] = f"Time saved: about {saved:,.0f} hours a year"
    elif kind == "confirm":
        shown = {i.get("question_id"): i for i in card.get("items") or []}
        for qid, value in list(values.items()):
            if value in (UNSURE, SKIP):
                continue
            item = shown.get(qid) or {}
            # The UI sends the display text back for an unchanged item ("SharePoint, OneDrive or Drive"):
            # keep the stored value instead of re-parsing the label.
            if "raw" in item and item["raw"] is not None and value == item.get("value"):
                values[qid] = item["raw"]
                continue
            coerced = llm.coerce_value(k.questions[qid], value)
            values[qid] = value if coerced is None else coerced
    if kind == "data_checker":
        _data_checker_other(card, answers, values, evidence)
    _other_texts(k, answers, values, evidence, ledger)
    return values, evidence, pattern_id


OTHER_SUFFIX = "_other"           # "<qid>_other": what the employee typed after picking "Something else"
OTHER_TEXT_MAX = 500


def _picked_other(value: Any) -> bool:
    return value == OTHER_VALUE or (isinstance(value, list) and OTHER_VALUE in value)


def _other_texts(k: Any, answers: Mapping, values: dict, evidence: dict, ledger: Mapping) -> None:
    """Keep the words typed for "Something else" as the row's evidence (`quote`, `other_text`).
    On the idea picker the text is also the story (BP1) when none was told yet, so the pattern matcher and the
    reply see the idea instead of a bare "other"."""
    for qid, value in list(values.items()):
        text = answers.get(f"{qid}{OTHER_SUFFIX}")
        if not isinstance(text, str) or not text.strip() or not _picked_other(value):
            continue
        text = " ".join(text.split())[:OTHER_TEXT_MAX]
        evidence[qid] = {**evidence.get(qid, {}), "quote": text, "other_text": text}
        if qid == "ST1" and "BP1" in k.questions and gating.row_status(ledger.get("BP1")) in (gating.EMPTY,
                                                                                              gating.UNSURE):
            values["BP1"] = text
            evidence["BP1"] = {"quote": text}


def _card_text(k: Any, rows: list[dict], pattern_id: str | None, lang: str = "en") -> str:
    if pattern_id:
        return i18n.t("card.selected", lang, value=i18n.pattern_title(k.patterns[pattern_id], lang))
    parts = []
    with_idea = any(r["question_id"] == "ST1" and (r.get("evidence") or {}).get("other_text") for r in rows)
    for row in rows:
        q = k.questions[row["question_id"]]
        if with_idea and q.id == "BP1":
            continue                  # the idea typed under "Something else" is already shown on ST1
        if row.get("note") == "skipped":
            shown = i18n.t("card.skipped", lang)
        else:
            shown = (i18n.t("card.not_sure", lang) if row["status"] == gating.UNSURE
                     else planner.display_value(q, row["value"], lang))
            typed = (row.get("evidence") or {}).get("other_text")
            if typed:
                shown = f"{shown}: {typed}"
        parts.append((profile.label_of(k, q.id, lang), shown))
    if len(parts) == 1:
        return i18n.t("card.selected", lang, value=parts[0][1])
    return " · ".join(f"{label}: {shown}" for label, shown in parts) or i18n.t("card.answered", lang)


def card_answer(claims: Mapping, iid: str, card_id: str, answers: Any, client_turn_id: str | None = None) -> dict:
    meta, k, pack = _load(claims, iid)
    if _is_repeat(iid, client_turn_id):
        log.info("interview: repeated client_turn_id %s; returning the current state", client_turn_id)
        return _current(iid, meta, k, pack)
    _require_draft(meta)
    if not card_id or not isinstance(answers, dict) or not answers:
        raise InterviewError(400, "card_id and answers are required.")
    card = _open_card(lg.get_turns(iid, 10)) or {}
    if card.get("card_id") != card_id:
        raise InterviewError(400, "That card is no longer open.")
    started = time.monotonic()

    ledger = lg.get_ledger(iid)
    values, extra_evidence, pattern_id = _normalise(k, card, answers, ledger)
    turn_no = int(meta.get("turn_count") or 0) + 1
    rows = []
    for qid, value in values.items():
        evidence = {"card_id": card_id, "turn": turn_no, "quote": "", **extra_evidence.get(qid, {})}
        row = {"question_id": qid, "source": "card", "confidence": 1.0, "evidence": evidence}
        if value == UNSURE:
            row.update(value="unsure", status=gating.UNSURE)
        elif value == SKIP:
            row.update(value="unsure", status=gating.UNSURE, note="skipped")
        else:
            row.update(value=value, status=gating.CONFIRMED)
        rows.append(row)
    if not rows:
        raise InterviewError(400, "The answers don't match any question on this card.")

    language = _lang(meta)            # card answers never change the language
    ledger = _write(iid, ledger, rows)
    text = _card_text(k, rows, pattern_id, language)
    lg.append_turn(iid, "card", text, client_turn_id=client_turn_id)
    if pattern_id:
        ledger = _apply_pattern(iid, k, ledger, pattern_id, skip=("ST1",))
        meta = {**meta, "pattern_id": pattern_id}
    return _advance(iid, meta, k, pack, ledger, message=text, language=language, started=started,
                    pattern_applied=bool(pattern_id))


# ── Change an answer ─────────────────────────────────────────────────────────────────────────
# review.OPEN_STATUSES without `referred`: a referral is a recorded decision, so the answers are fixed from then on.
EDITABLE_AFTER_SUBMIT = frozenset({"submitted", "idea_submitted", "in_review"})
def edit_answer(claims: Mapping, iid: str, question_id: Any) -> dict:
    """The employee clicks an answer in the summary to change it while the request is open (UI test, 2026-11-29:
    a wrong answer could only be fixed by starting over). The question is asked again on its own card; the new
    answer replaces the old one, since card and typed answers may override a confirmed row, and the interview then
    carries on from there."""
    meta, k, pack = _load(claims, iid)
    qid = str(question_id or "")
    if qid not in k.questions:
        raise InterviewError(400, "That question doesn't exist.")
    q = k.questions[qid]
    ledger = lg.get_ledger(iid)
    language = _lang(meta)
    if meta.get("status") != "draft":
        # On the confirmation screen, before "I confirm" (owner decision 2026-11-29): the request reopens for this
        # one answer and is sent again as soon as it is given (the budget is spent, so the next move is "finish").
        if meta.get("status") not in EDITABLE_AFTER_SUBMIT or meta.get("review") or meta.get("declaration"):
            raise InterviewError(409, "This request can't be changed any more: it was confirmed or decided.")
        meta = lg.update_meta(iid, status="draft", budget=planner.questions_asked(ledger),
                              edit_reopened={"at": lg._now(), "from_status": meta.get("status")})
    if q.card and q.card != "choice" and not (planner.current_phase() == 1 and q.card == "data_checker"):
        card = planner.build_card(q.card, k, pack, [qid], ledger)
    elif planner._options(q):
        card = planner.build_choice(k, pack, [qid], ledger)
    else:
        card = None               # a free-text question: the next typed message answers it
    card = planner.localize_card(card, k, pack, ledger, language) if language != "en" and card else card
    # Show what the answer is now (UI test, 2026-11-29: the card came up blank): `current` lets the card start from
    # it, and the reply names it, which also covers typed questions and cards that can't pre-select.
    if card:
        current = {c: gating.row_value(ledger.get(c)) for c in card.get("question_ids") or [qid]
                   if gating.row_status(ledger.get(c)) in RESTORABLE}
        if current:
            card = {**card, "current": current}
    now = gating.row_value(ledger.get(qid)) if gating.row_status(ledger.get(qid)) in RESTORABLE else None
    if now is not None and now != UNSURE:
        reply = i18n.t("edit.ask_now", language, question=i18n.q_text(q, language),
                       current=planner.display_value(q, now, language))
    else:
        reply = i18n.t("edit.ask", language, question=i18n.q_text(q, language))
    lg.append_turn(iid, "agent", reply, card=card)
    who = assessment.actor(claims)
    meta = lg.update_meta(iid, last_asked=[qid], unanswered=0,
                          history=assessment.history_with(meta, "edit_answer", who, question_id=qid))
    return _respond(iid, k, pack, ledger, tiers.compute_tier(k, pack, ledger), reply, card, meta=meta, lang=language)


# ── Submit, resume, list ─────────────────────────────────────────────────────────────────────
def submit(claims: Mapping, iid: str) -> dict:
    meta, k, pack = _load(claims, iid)
    ledger = lg.get_ledger(iid)
    if meta.get("status") != "draft":
        return _done_response(iid, meta, k, pack, ledger)
    ledger, result, move, _routed = _settle(iid, k, pack, ledger, budget=meta.get("budget"), lang=_lang(meta),
                                            checked=meta.get("checked") or (),
                                            override=meta.get("tier_override"))
    if move.kind != "finish":
        # The employee pressed Submit early: whatever is still required goes to the review (the tier is frozen first).
        ledger = _write(iid, ledger, [
            _route_row(k, {"question_id": q, "owner": planner.DEFAULT_OWNER, "note": LEFTOVER_NOTE}, "finish", ledger)
            for q in planner.remaining_required(k, pack, ledger, result.tier)])
        result = _freeze(result, tiers.compute_tier(k, pack, ledger))
        move = planner.Move("finish", reason="submitted by the employee")
    return _finish(iid, meta, k, pack, ledger, result, move, message="", language=_lang(meta), started=None)


def _done_response(iid: str, meta: Mapping, k: Any, pack: Any, ledger: Mapping, turns: list | None = None) -> dict:
    result = tiers.compute_tier(k, pack, ledger)
    reply = meta.get("submitted_reply") or ""
    from backend.interview import pp_guide, prompts

    body = _respond(iid, k, pack, ledger, result, reply, None, done=True, final=result_for(meta, _lang(meta)),
                    turns=turns, meta=meta)
    body["copilot_prompts"] = prompts.view(meta)   # the Copilot path: ready-to-paste prompts, else None
    body["pp_guide"] = pp_guide.view(meta)         # approved Power Platform: the build checklist, else None
    return body


def get(claims: Mapping, iid: str) -> dict:
    meta, k, pack = _load(claims, iid)
    return _current(iid, meta, k, pack)


def _current(iid: str, meta: Mapping, k: Any, pack: Any) -> dict:
    """The resume response: the state as stored, with the transcript."""
    ledger = lg.get_ledger(iid)
    turns = lg.get_turns(iid, RESUME_TURNS)
    if meta.get("status") != "draft":
        return _done_response(iid, meta, k, pack, ledger, turns)
    result = tiers.compute_tier(k, pack, ledger)
    card = _open_card(turns)
    reply = (_last_agent_turn(turns) or {}).get("text") or ""
    return _respond(iid, k, pack, ledger, result, reply, card, turns=turns, meta=meta)


def _open_card(turns: list) -> dict | None:
    """The card still waiting for an answer: the newest agent card with no employee turn after it. Agent turns
    without a card (a reviewer's question, an owner's answer) don't close it."""
    for t in reversed(turns or []):
        if t.get("role") != "agent":
            return None
        if t.get("card"):
            return t["card"]
    return None


def set_language(claims: Mapping, iid: str, language_mode: Any) -> dict:
    """The employee picked Auto, עברית or English. Store the mode; when the resolved language changes, re-render the
    current state in it: a draft gets a short agent turn in the new language with the open card rebuilt (same
    card_id, so an answer to it still matches); a finished interview returns its result in that language.
    Auto keeps the current language until the next free-text message."""
    meta, k, pack = _load(claims, iid)
    if language_mode not in i18n.MODES:
        raise InterviewError(400, "language_mode must be auto, he or en.")
    old = _lang(meta)
    lang = i18n.initial_language(language_mode, old)
    meta = lg.update_meta(iid, language_mode=language_mode, language=lang) or {
        **meta, "language_mode": language_mode, "language": lang}
    if lang == old or meta.get("status") != "draft":
        return _current(iid, meta, k, pack)
    ledger = lg.get_ledger(iid)
    turns = lg.get_turns(iid, RESUME_TURNS)
    card = planner.localize_card(_open_card(turns), k, pack, ledger, lang)
    asked = [q for q in (meta.get("last_asked") or []) if q in k.questions]
    reply = i18n.t("language.switched", lang)
    if asked and not card:
        reply = f"{reply} {i18n.q_text(k.questions[asked[0]], lang)}"
    lg.append_turn(iid, "agent", reply, card=card)
    return _current(iid, meta, k, pack)


def deep_dive_open(meta: Mapping) -> bool:
    """A reviewer opened the deep dive and the employee hasn't submitted it yet (the initiative is a draft again)."""
    dd = meta.get("deep_dive")
    if not (meta.get("status") == "draft" and meta.get("phase") == 2 and isinstance(dd, Mapping)):
        return False
    if dd.get("done_at"):
        return False
    # Deep dives finished before `done_at` existed: submitted again after the deep dive was opened.
    submitted = meta.get("submitted_at")
    return not (submitted and dd.get("at") and str(submitted) > str(dd["at"]))


def _holder(meta: Mapping, lang: str = "en") -> str:
    status = meta.get("status") or "draft"
    if status in HOLDER_SELF:
        return i18n.t("holder.you", lang)
    if status in HOLDER_CLOSED:
        return i18n.t("holder.closed", lang)
    if meta.get("phase") == 1:                       # an idea: read by the champion, not the final approval route
        try:
            return idea_reviewer(kn.load_pack(meta.get("policy_pack") or "default"), lang)
        except kn.KnowledgeError:
            return i18n.t("holder.champion", lang)
    try:
        routes = kn.load_pack(meta.get("policy_pack") or "default").routes
        return i18n.pick(routes.get(meta.get("tier")), "decider", lang) or i18n.t("holder.champion", lang)
    except kn.KnowledgeError:
        return i18n.t("holder.champion", lang)


def list_mine(claims: Mapping, lang: Any = "en") -> dict:
    sub = _sub(claims)
    lang = i18n.norm_lang(lang)
    items = []
    for meta in lg.list_by_owner(sub):
        draft = (meta.get("status") or "draft") == "draft"
        items.append({
            "initiative_id": meta["initiative_id"],
            "title": meta.get("title") or i18n.t("holder.untitled", lang),
            "status": meta.get("status") or "draft",
            "tier": None if draft else meta.get("tier"),
            "updated_at": meta.get("updated_at"),
            "holder": _holder(meta, lang),
            "phase": meta.get("phase"),
            "deep_dive_open": deep_dive_open(meta),
        })
    return {"items": items}
