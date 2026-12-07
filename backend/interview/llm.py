"""AI Initiative Interview: the two LLM calls (Bedrock Converse).

    extract(k, ledger_summary, turns, message, open_question_ids)  -> ExtractResult (a list of Update)
    write_reply(k, move, state_summary, last_user_message, language) -> str
    detect_language(text) -> "he" | "en"

The LLM only reads answers out of a message and words a reply. It never picks the tier or the next question
(those live in gating.py / tier.py / planner.py). Neither call raises on bad model output: extract returns an
empty result and write_reply returns a deterministic template, and both log a warning.

Prompts live in agent/knowledge/interview/guidance/*.md; only small format glue is in this file.
Spec: docs/ai-interview/04-llm-extract-reply.md, CONTRACT 3 in 00-README-contracts.md.
"""
from __future__ import annotations

import concurrent.futures
import difflib
import json
import logging
import re
import time
from collections.abc import Mapping
from typing import Any, TypedDict

from agent import config
from backend.interview import i18n, knowledge as kn, profile

log = logging.getLogger(__name__)

UNSURE = "__unsure__"
TOOL_NAME = "record_answers"
CATALOG_MAX_CHARS = 16_000  # about 4k tokens
EXTRACT_MAX_TOKENS = 4_000  # reasoning tokens count against this
REPLY_MAX_TOKENS = 2_000
TURNS_KEPT = 4
# API Gateway cuts a request at 29 s. One turn = extract (≤ EXTRACT_DEADLINE_S) + logic + reply (the orchestrator
# gives it what is left of 25 s). A Bedrock call never starts with less than MIN_CALL_S left.
EXTRACT_DEADLINE_S = 14.0
MIN_CALL_S = 2.0
READ_TIMEOUT_S = 12
CONNECT_TIMEOUT_S = 3


class Update(TypedDict):
    question_id: str
    value: Any
    confidence: float
    quote: str


class ExtractResult(list):
    """A list of validated ``Update`` dicts, plus the message language and whether it corrects an earlier answer.

    It is a plain ``list`` so callers that expect CONTRACT 3's ``list[Update]`` keep working.
    """

    def __init__(self, updates=(), language: str = "en", correction: bool = False):
        super().__init__(updates)
        self.language = language
        self.correction = correction

    def __repr__(self) -> str:
        return f"ExtractResult({list.__repr__(self)}, language={self.language!r}, correction={self.correction!r})"


# ── tool schema (forced tool use) ────────────────────────────────────────────────────────────
OUTPUT_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "updates": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "question_id": {"type": "string", "description": "An ID from the catalog."},
                    "value": {"description": "An allowed value, a list of allowed values (many), a number (num), "
                                             "a short phrase, or \"__unsure__\"."},
                    "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                    "quote": {"type": "string", "description": "Exact supporting span from the new message."},
                },
                "required": ["question_id", "value", "confidence", "quote"],
            },
        },
        "language": {"type": "string", "enum": ["he", "en"]},
        "correction": {"type": "boolean"},
    },
    "required": ["updates", "language", "correction"],
}
TOOL_CONFIG: dict = {
    "tools": [{"toolSpec": {
        "name": TOOL_NAME,
        "description": "Record the answers that the employee's new message gives to catalog questions.",
        "inputSchema": {"json": OUTPUT_SCHEMA},
    }}],
    "toolChoice": {"tool": {"name": TOOL_NAME}},
}
_TOOL_RULE = f"Call the `{TOOL_NAME}` tool exactly once. Put every answer in `updates`; use an empty list when there are none."
_JSON_RULE = ('Reply with ONLY a JSON object, no markdown fences:\n'
              '{"updates": [{"question_id": "...", "value": ..., "confidence": 0.0, "quote": "..."}], '
              '"language": "he|en", "correction": false}')

# Models / profiles that rejected tool use or the reasoning field (learned at runtime, per process).
_NO_TOOLS: set[str] = set()
_NO_REASONING: set[str] = set()

# ── language ─────────────────────────────────────────────────────────────────────────────────
# Same character ranges as frontend/src/lib/rtl.ts (Hebrew + Arabic blocks, incl. presentation forms).
_RTL = re.compile("[֐-׿؀-ۿיִ-﷿ﹰ-﻿]")
_LATIN = re.compile("[A-Za-z]")


def detect_language(text: str | None) -> str:
    """'he' when the text has any Hebrew/Arabic character (like isRtlText), else 'en'."""
    return "he" if text and _RTL.search(text) else "en"


# ── Bedrock client ───────────────────────────────────────────────────────────────────────────
_client_cache = None


def _client():
    """bedrock-runtime with a 12 s read timeout and a single attempt (the turn has a 25 s budget).

    agent.tools.base.client() takes no botocore config, so the interview keeps its own cached client.
    """
    global _client_cache
    if _client_cache is None:
        import boto3
        from botocore.config import Config

        _client_cache = boto3.client(
            "bedrock-runtime",
            region_name=config.PRIMARY_REGION,
            config=Config(connect_timeout=CONNECT_TIMEOUT_S, read_timeout=READ_TIMEOUT_S,
                          # ONE attempt: botocore reads max_attempts=1 as one retry.
                          retries={"total_max_attempts": 1, "mode": "standard"}),
        )
    return _client_cache


def _mentions(exc: Exception, *words: str) -> bool:
    text = str(exc).lower()
    return any(w.lower() in text for w in words) and (
        "validation" in text or "support" in text)


def _time_left(deadline: float | None) -> float:
    return float("inf") if deadline is None else deadline - time.monotonic()


def _check_time(deadline: float | None, what: str) -> None:
    """Raise TimeoutError instead of starting another Bedrock call that cannot finish in time."""
    if _time_left(deadline) < MIN_CALL_S:
        raise TimeoutError(f"no time left for {what}")


def _converse(system: str, messages: list, max_tokens: int, tool_config: dict | None = None,
              deadline: float | None = None) -> dict:
    model = config.INTERVIEW_MODEL_ID
    kwargs: dict = {
        "modelId": model,
        "system": [{"text": system}],
        "messages": messages,
        "inferenceConfig": {"maxTokens": max_tokens},
    }
    if tool_config:
        kwargs["toolConfig"] = tool_config
    effort = config.INTERVIEW_REASONING_EFFORT
    if effort and model not in _NO_REASONING:
        kwargs["additionalModelRequestFields"] = {"reasoning": {"effort": effort}}
    try:
        return _client().converse(**kwargs)
    except Exception as exc:
        if "additionalModelRequestFields" in kwargs and _mentions(exc, "reasoning", "additionalModelRequestFields"):
            log.warning("interview llm: %s rejected the reasoning field; retrying without it", model)
            _NO_REASONING.add(model)
            kwargs.pop("additionalModelRequestFields")
            _check_time(deadline, "the retry without reasoning")
            return _client().converse(**kwargs)
        raise


def _content(resp: dict) -> list:
    return ((resp or {}).get("output") or {}).get("message", {}).get("content") or []


def _text_of(resp: dict) -> str:
    return "".join(c.get("text", "") for c in _content(resp) if isinstance(c, dict) and "text" in c).strip()


def _tool_input(resp: dict) -> dict | None:
    for c in _content(resp):
        use = c.get("toolUse") if isinstance(c, dict) else None
        if use and use.get("name") == TOOL_NAME:
            data = use.get("input")
            if isinstance(data, str):
                data = json.loads(data)
            if isinstance(data, dict):
                return data
    return None


_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


def _parse(text: str) -> dict:
    """JSON object out of a text reply (code fences stripped), as in agent/prompt_engineer.py."""
    cleaned = _FENCE.sub("", (text or "").strip()).strip()
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("no JSON object in the reply")
    data = json.loads(cleaned[start:end + 1])
    if not isinstance(data, dict) or not isinstance(data.get("updates"), list):
        raise ValueError("the reply has no 'updates' list")
    return data


# ── extract ──────────────────────────────────────────────────────────────────────────────────
CONFIRMED_HEADER = "ALREADY CONFIRMED (change one only when the NEW MESSAGE corrects it; then correction is true):"


def build_catalog(k: kn.Knowledge, question_ids: list[str], max_chars: int = CATALOG_MAX_CHARS,
                  confirmed: Mapping[str, str] | None = None) -> str:
    """One line per known question: `ID | plain wording | answer_type | allowed values`, capped at max_chars.
    `confirmed` (question id -> current answer in words) adds the already confirmed questions after the open ones, so
    a typed correction ("actually it's Power Automate") has a question to land on."""
    lines, size, seen = [], 0, set()
    for qid in question_ids:
        q = k.questions.get(qid)
        if q is None or qid in seen:
            continue
        seen.add(qid)
        line = f"{q.id} | {q.plain} | {q.answer_type} | {', '.join(q.option_values) or '-'}"
        if size + len(line) + 1 > max_chars:
            log.warning("interview llm: catalog cut at %d of %d questions", len(lines), len(question_ids))
            break
        lines.append(line)
        size += len(line) + 1
    extra = []
    for qid, now in (confirmed or {}).items():
        q = k.questions.get(qid)
        if q is None or qid in seen:
            continue
        seen.add(qid)
        line = f"{q.id} | {q.plain} | {q.answer_type} | {', '.join(q.option_values) or '-'} | now: {now}"
        if size + len(line) + len(CONFIRMED_HEADER) + 2 > max_chars:
            log.warning("interview llm: confirmed answers cut at %d of %d", len(extra), len(confirmed or {}))
            break
        extra.append(line)
        size += len(line) + 1
    if extra:
        lines += ["", CONFIRMED_HEADER, *extra]
    return "\n".join(lines)


def _turn_line(turn: Any) -> str:
    if isinstance(turn, dict):
        role, text = turn.get("role", "user"), turn.get("text", "")
    else:
        role, text = "user", str(turn)
    who = {"user": "Employee", "agent": "Agent", "card": "Employee (card)"}.get(role, str(role).title())
    return f"{who}: {str(text).strip()}"


def _extract_input(k, ledger_summary, turns, message, asked_ids) -> str:
    parts = []
    if ledger_summary:
        parts.append(f"STATE SO FAR:\n{ledger_summary.strip()}")
    recent = [t for t in (turns or [])][-TURNS_KEPT:]
    if recent:
        parts.append("EARLIER TURNS:\n" + "\n".join(_turn_line(t) for t in recent))
    asked = [k.questions[q] for q in asked_ids if q in k.questions]
    if asked:
        parts.append("QUESTION JUST ASKED (most likely answered):\n" + "\n".join(f"{q.id}: {q.plain}" for q in asked))
    parts.append(f"NEW MESSAGE:\n<<<\n{message}\n>>>")
    return "\n\n".join(parts)


def extract(
    k: kn.Knowledge,
    ledger_summary: str,
    turns: list,
    message: str,
    open_question_ids: list[str],
    asked_question_ids: list[str] | None = None,
    confirmed: Mapping[str, str] | None = None,
) -> ExtractResult:
    """Read one employee message into validated ledger updates. Never raises.

    ``open_question_ids`` are the applicable, not yet confirmed questions (the catalog). ``asked_question_ids`` are
    the questions the agent just asked; they go first in the catalog and get the highest prior in the prompt.
    ``confirmed`` (question id -> current answer) is passed when the message looks like a correction.
    Status mapping (inferred / needs_confirmation / unsure) is the orchestrator's job.

    The call runs in a worker thread with an EXTRACT_DEADLINE_S deadline; when it is late the turn goes on with no
    updates (the employee is asked again), and the JSON-mode fallback / reasoning retry only start if time is left.
    """
    language = detect_language(message)
    if not (message or "").strip():
        return ExtractResult([], language)
    asked = [q for q in (asked_question_ids or []) if q in k.questions]
    catalog_ids = asked + [q for q in (open_question_ids or []) if q not in asked]
    catalog = build_catalog(k, catalog_ids, confirmed=confirmed)
    if not catalog:
        return ExtractResult([], language)
    user_text = _extract_input(k, ledger_summary, turns, message, asked)
    template = kn.get_guidance("extract_system")
    deadline = time.monotonic() + EXTRACT_DEADLINE_S
    try:
        future = _executor.submit(_extract_call, template, catalog, user_text, deadline)
        data = future.result(timeout=EXTRACT_DEADLINE_S)
    except concurrent.futures.TimeoutError:
        log.warning("interview llm: extract took over %ss; no updates this turn", EXTRACT_DEADLINE_S)
        return _typed_answer(k, asked, message, language)
    except Exception as exc:  # network, throttling, Bedrock timeouts, two bad replies
        log.warning("interview llm: extract failed: %s", exc)
        return _typed_answer(k, asked, message, language)
    result = _result(k, data, message)
    # The model sometimes leaves a plain reply ("no", "לא", a name) to the one typed question unrecorded, and the
    # question then comes back as an open item. A short, direct reply to it is its answer.
    if not any(u["question_id"] in asked for u in result):
        result.extend(_typed_answer(k, asked, message, language))
    return result


# Questions the UI asks without a card: the employee types the answer in the composer.
TYPED_ANSWER_TYPES = frozenset({"text", "person", "date", "num"})
TYPED_REPLY_MAX = 80   # only a reply this short is taken as-is (longer ones are the model's to read)


def _typed_answer(k: kn.Knowledge, asked: list[str], message: str, language: str) -> ExtractResult:
    """When the agent just asked exactly one question that has no card and the model recorded nothing for it, take a
    short reply that isn't a question back ("what do you mean?") as its answer, as typed."""
    typed = [q for q in asked if q in k.questions and k.questions[q].answer_type in TYPED_ANSWER_TYPES]
    if len(typed) != 1:
        return ExtractResult([], language)
    text = message.strip()
    if len(text) > TYPED_REPLY_MAX or text.endswith("?") or text.endswith("؟"):
        return ExtractResult([], language)
    value = coerce_value(k.questions[typed[0]], text)
    if value is None:
        return ExtractResult([], language)
    return ExtractResult([Update(question_id=typed[0], value=value, confidence=1.0, quote=text)], language)


def _system(template: str, catalog: str, rule: str) -> str:
    return template.replace("{{catalog}}", catalog).replace("{{output_rule}}", rule)


def _extract_call(template: str, catalog: str, user_text: str, deadline: float | None = None) -> dict:
    model = config.INTERVIEW_MODEL_ID
    messages = [{"role": "user", "content": [{"text": user_text}]}]
    if model not in _NO_TOOLS:
        try:
            resp = _converse(_system(template, catalog, _TOOL_RULE), messages, EXTRACT_MAX_TOKENS, TOOL_CONFIG,
                             deadline=deadline)
        except Exception as exc:
            if not _mentions(exc, "tool"):
                raise
            log.warning("interview llm: %s rejected tool use; using JSON mode", model)
            _NO_TOOLS.add(model)
        else:
            data = _tool_input(resp)
            if data is not None:
                return data
            return _parse(_text_of(resp))  # tool skipped but JSON in text; a ValueError ends in an empty result
        _check_time(deadline, "the JSON-mode fallback")
    return _json_mode(_system(template, catalog, _JSON_RULE), messages, deadline)


def _json_mode(system: str, messages: list, deadline: float | None = None) -> dict:
    last_error: Exception | None = None
    for attempt in range(2):
        if attempt:
            _check_time(deadline, "the JSON retry")
        reply = _text_of(_converse(system, messages, EXTRACT_MAX_TOKENS, deadline=deadline))
        try:
            return _parse(reply)
        except (ValueError, json.JSONDecodeError) as exc:
            last_error = exc
            messages = messages + [
                {"role": "assistant", "content": [{"text": reply or "(empty)"}]},
                {"role": "user", "content": [{"text": f"That reply was not valid ({exc}). {_JSON_RULE}"}]},
            ]
    raise ValueError(f"extract returned invalid JSON twice: {last_error}")


def _result(k: kn.Knowledge, data: dict, message: str) -> ExtractResult:
    updates = validate_updates(k, data.get("updates"), message)
    if _RTL.search(message or ""):
        language = "he"
    elif _LATIN.search(message or ""):
        language = "en"
    else:  # digits or emoji only: trust the model
        language = data.get("language") if data.get("language") in ("he", "en") else "en"
    return ExtractResult(updates, language, bool(data.get("correction") is True))


# ── validation ───────────────────────────────────────────────────────────────────────────────
_UNSURE_WORDS = {
    UNSURE, "unsure", "not sure", "im not sure", "i'm not sure", "i am not sure", "don't know", "dont know",
    "do not know", "i don't know", "i dont know", "no idea", "idk", "unknown", "not known",
    "לא בטוח", "לא בטוחה", "לא יודע", "לא יודעת", "אין לי מושג", "לא ידוע",
}
_YES = {"yes", "y", "true", "yeah", "yep", "sure", "correct", "right", "כן", "נכון"}
_NO = {"no", "n", "false", "nope", "none", "not at all", "לא", "ממש לא"}
_NUM = re.compile(r"-?\d+(?:\.\d+)?")


def _norm(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text)).strip().strip(".!?,;:\"'").casefold().replace("’", "'")


def _is_unsure(value: Any) -> bool:
    if isinstance(value, list):
        return bool(value) and all(_is_unsure(v) for v in value)
    return isinstance(value, str) and _norm(value) in _UNSURE_WORDS


def _match_option(q: kn.Question, value: Any) -> str | None:
    want = _norm(value)
    for opt in q.options:
        if want in (_norm(opt.get("value", "")), _norm(opt.get("label", ""))):
            return opt["value"]
    return None


def _number(value: Any) -> int | float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        n = float(value)
    else:
        text = str(value).replace(",", "")
        m = _NUM.search(text)
        if not m:
            return None
        n = float(m.group())
        if re.search(rf"{re.escape(m.group())}\s*k\b", text, re.IGNORECASE):
            n *= 1000
    return int(n) if n.is_integer() else n


def coerce_value(q: kn.Question, value: Any) -> Any:
    """The value in q's vocabulary, UNSURE, or None when it cannot be used."""
    if value is None:
        return None
    if _is_unsure(value):
        return UNSURE
    t = q.answer_type
    if t == "yn_unsure":
        if isinstance(value, bool):
            return "yes" if value else "no"
        v = _norm(value[0] if isinstance(value, list) and value else value)
        return "yes" if v in _YES else "no" if v in _NO else None
    if t == "num":
        return _number(value[0] if isinstance(value, list) and value else value)
    if t == "one":
        items = value if isinstance(value, list) else [value]
        for item in items:
            match = _match_option(q, item)
            if match:
                return match
        return None
    if t == "many":
        items = value if isinstance(value, list) else re.split(r"\s*[,;]\s*", str(value))
        if not q.options:
            out = [str(i).strip() for i in items if str(i).strip()]
        else:
            out = [m for m in (_match_option(q, i) for i in items) if m]
        out = list(dict.fromkeys(out))
        return out or None
    # text | person | pick | date
    if isinstance(value, list):
        value = ", ".join(str(v) for v in value if str(v).strip())
    text = str(value).strip()
    if not text:
        return None
    if q.options:  # a pick with fixed options
        return _match_option(q, text) or text
    return text


def _clamp(conf: Any) -> float:
    try:
        c = float(conf)
    except (TypeError, ValueError):
        return 0.0
    if c != c:  # NaN
        return 0.0
    return max(0.0, min(1.0, c))


def _squash(text: str) -> str:
    return re.sub(r"[\W_]+", " ", (text or "").casefold().replace("’", "'")).strip()


def quote_in_text(quote: str, text: str, threshold: float = 0.8) -> bool:
    """True when the quote appears in text, ignoring case, spacing and punctuation, or nearly so (fuzzy)."""
    q, t = _squash(quote), _squash(text)
    if not q or not t:
        return False
    if q in t:
        return True
    match = difflib.SequenceMatcher(None, q, t, autojunk=False).find_longest_match(0, len(q), 0, len(t))
    return match.size / len(q) >= threshold


def validate_updates(k: kn.Knowledge, raw: Any, user_text: str) -> list[Update]:
    """Drop unknown IDs and unusable values, coerce values, clamp confidence, check quotes; one update per question."""
    best: dict[str, Update] = {}
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        qid = str(item.get("question_id") or "").strip()
        q = k.questions.get(qid)
        if q is None:
            log.warning("interview llm: dropped unknown question id %r", qid)
            continue
        value = coerce_value(q, item.get("value"))
        if value is None:
            log.warning("interview llm: dropped %s value %r (not a valid %s)", qid, item.get("value"), q.answer_type)
            continue
        confidence = _clamp(item.get("confidence"))
        quote = str(item.get("quote") or "").strip()
        if not quote_in_text(quote, user_text):
            quote, confidence = "", min(confidence, 0.5)
        update: Update = {"question_id": qid, "value": value, "confidence": round(confidence, 3), "quote": quote}
        if qid not in best or confidence > best[qid]["confidence"]:
            best[qid] = update
    return list(best.values())


# ── write_reply ──────────────────────────────────────────────────────────────────────────────
_OWNER = {
    "en": {"data_owner": "the data owner", "site_owner": "the SharePoint site owner", "it": "IT",
           "security": "the security team", "budget_owner": "the budget owner", "champion": "your AI champion"},
    "he": {"data_owner": "בעל/ת המידע", "site_owner": "בעל/ת אתר ה-SharePoint", "it": "IT",
           "security": "צוות אבטחת המידע", "budget_owner": "בעל/ת התקציב", "champion": "אלוף/ת ה-AI שלך"},
}
_ID_LEAK = re.compile(r"\b(?:(?:ID|BP|US|ST|DS|SN|SH|AU|RG|VL|CR|SG)\d|CP\d{1,2}|M\d\.\d)\b")
_TIER_LEAK = re.compile(r"\btier\b|טייר", re.IGNORECASE)
_executor = concurrent.futures.ThreadPoolExecutor(max_workers=4, thread_name_prefix="interview-llm")


def _mget(move: Any, name: str, default: Any = None) -> Any:
    if isinstance(move, dict):
        return move.get(name, default)
    return getattr(move, name, default)


def _questions(k: kn.Knowledge, move: Any) -> list[kn.Question]:
    return [k.questions[q] for q in (_mget(move, "question_ids") or []) if q in k.questions]


def _confirm_items(k: kn.Knowledge, move: Any, language: str = "en") -> list[str]:
    card = _mget(move, "card") or {}
    items = card.get("items") if isinstance(card, dict) else None
    out = []
    for item in items or []:
        value = item.get("value")
        value = " / ".join(map(str, value)) if isinstance(value, list) else value
        label = item.get("label") or ""
        out.append(f"{label}: {value}" if label and value not in (None, "") else str(label or value or ""))
    return [o for o in out if o] or [profile.label_of(k, q.id, language) for q in _questions(k, move)]


def _owner(k: kn.Knowledge, move: Any, language: str) -> str:
    names = _OWNER["he" if language == "he" else "en"]
    for q in _questions(k, move):
        if q.route_owner:
            return names.get(q.route_owner, q.route_owner)
    return "מי שיודע/ת" if language == "he" else "the person who knows"


def _clean_summary(state_summary: str) -> str:
    """The planner's summary minus tier lines (the employee must not see the tier during the interview)."""
    return "\n".join(l for l in (state_summary or "").splitlines() if "tier" not in l.lower())


def _routed_line(item: dict) -> str:
    return f"- {item.get('label')} → {item.get('owner')}"


def _reply_input(k, move, state_summary, last_user_message, language, result, routed_now=None) -> str:
    kind = _mget(move, "kind") or "ask"
    card = _mget(move, "card") or None
    parts = [f"MOVE: {kind}", f"LANGUAGE: {language}"]
    qs = _questions(k, move)
    if kind == "confirm":
        parts.append("PLAY BACK:\n" + "\n".join(f"- {i}" for i in _confirm_items(k, move, language)))
    elif qs:
        # The wording in the conversation language, so the model doesn't have to translate it.
        lines = [f"- {i18n.q_text(q, language)}" + (f"\n  WHY: {i18n.q_why(q, language)}" if q.why else "")
                 for q in qs]
        parts.append("TARGET QUESTION:\n" + "\n".join(lines))
    if kind == "route":
        parts.append(f"ROUTE TO: {_owner(k, move, 'en')}")
    if _mget(move, "check"):
        parts.append("DOUBLE-CHECK (two answers rarely go together; ask gently, without suggesting they were wrong, "
                     "in this spirit):\n" + _check_note(move, language))
    if routed_now:
        parts.append("ROUTED NOW (the employee wasn't sure; say in one short clause that you'll check these with "
                     "them, then go on):\n" + "\n".join(_routed_line(i) for i in routed_now))
    if isinstance(card, dict) and card:
        parts.append(f"CARD: {card.get('title') or card.get('type') or 'yes'} "
                     "(a card with the options is shown under your message; write only a short lead-in)")
    if kind == "finish" and result:
        parts.append("RESULT:\n" + json.dumps(result, ensure_ascii=False, default=str))
    summary = _clean_summary(state_summary)
    if summary and kind != "finish":
        parts.append(f"STATE (for context only; never quote IDs):\n{summary}")
    parts.append(f"EMPLOYEE'S LAST MESSAGE:\n<<<\n{(last_user_message or '').strip()}\n>>>")
    return "\n\n".join(parts)


def _lower_first(text: str) -> str:
    return text if len(text) > 1 and text[1].isupper() else text[:1].lower() + text[1:]


def routed_sentence(routed_now: list | None, language: str = "en") -> str:
    """ "I'll check how sensitive the information is with the SharePoint site owner." One sentence per owner."""
    he = language == "he"
    by_owner: dict[str, list[str]] = {}
    for item in routed_now or []:
        owner_id = item.get("owner_id")
        owner = _OWNER["he"].get(owner_id, item.get("owner")) if he and owner_id else item.get("owner")
        by_owner.setdefault(owner or "", []).append(str(item.get("label") or ""))
    out = []
    for owner, labels in by_owner.items():
        what = " and ".join(_lower_first(l) for l in labels if l) if not he else ", ".join(l for l in labels if l)
        if not what:
            continue
        out.append(f"אבדוק את {what} מול {owner}." if he else f"I'll check {what} with {owner}.")
    return " ".join(out)


def fallback_reply(k: kn.Knowledge, move: Any, language: str = "en", result: dict | None = None,
                   routed_now: list | None = None) -> str:
    """A deterministic reply built from the questions' plain wording; used when the LLM fails or is slow."""
    lead = routed_sentence(routed_now, language)
    reply = _fallback(k, move, language, result)
    return f"{lead} {reply}".strip() if lead else reply


def _fallback(k: kn.Knowledge, move: Any, language: str = "en", result: dict | None = None) -> str:
    he = language == "he"
    kind = _mget(move, "kind") or "ask"
    qs = _questions(k, move)
    if kind == "finish" and (result or {}).get("phase") == 1:
        r = result or {}
        decider = r.get("idea_reviewer") or i18n.t("phase.reviewer", language)
        thanks = "תודה, זה מה שהייתי צריך בשלב הזה." if he else "Thanks, that's all I need for now."
        return f"{thanks} {i18n.t('phase.idea_sent', language, decider=decider)}"
    if kind == "finish":
        r = result or {}
        out = ["תודה, יש לי את כל מה שצריך." if he else "Thanks, that's everything I need."]
        if r.get("decider"):
            days = r.get("sla_days")
            if he:
                out.append(f"הגורם שמחליט: {r['decider']}" + (f", תוך כ-{days} ימי עבודה." if days else "."))
            else:
                out.append(f"Next, {r['decider']} will look at it" + (f", usually within {days} working days." if days else "."))
        if r.get("can_start_now"):
            out.append(("בינתיים אפשר כבר: " if he else "Meanwhile, you can already: ") + str(r["can_start_now"]))
        return " ".join(out)
    if kind == "confirm":
        items = " · ".join(_confirm_items(k, move, language))
        return f"רק לוודא: {items}. נכון?" if he else f"Just to check: {items}. Right?"
    # A card shows its own questions; a combined plain ask (no card) needs every question in the text.
    ask = " ".join(i18n.q_text(q, language) for q in (qs if not _mget(move, "card") else qs[:1]))
    why = (i18n.q_why(qs[0], language) or "") if qs and len(qs) == 1 else ""
    if kind == "route":
        owner = _owner(k, move, language)
        lead = f"אין בעיה, אבדוק את זה מול {owner}." if he else f"No problem, I'll check that with {owner}."
        return lead
    if not ask:
        card = _mget(move, "card") or {}
        ask = (card.get("title") if isinstance(card, dict) else "") or ("אפשר לספר לי עוד?" if he else "Can you tell me a bit more?")
    note = _check_note(move, language)
    if note:
        return note   # a consistency check: the note already is the question, the card under it holds the answer
    return f"{ask} {why}".strip()


def _check_note(move: Any, language: str) -> str:
    """The "just to be sure" wording of a consistency check, in the conversation language ("" when none)."""
    if not _mget(move, "check"):
        return ""
    return str((_mget(move, "note_he") if language == "he" else None) or _mget(move, "note") or "")


def write_reply(
    k: kn.Knowledge,
    move: Any,
    state_summary: str,
    last_user_message: str,
    language: str,
    result: dict | None = None,
    *,
    routed_now: list | None = None,
    timeout: float | None = None,
) -> str:
    """One short, friendly message for the planner's move. Never raises; falls back to a template.

    ``move`` is the planner's Move (dataclass or dict with kind, question_ids, card). ``result`` is the
    orchestrator's InterviewResult, used only when kind == "finish". ``routed_now`` lists the "not sure" answers
    handed to someone this turn (``[{label, owner, owner_id?}]``) so the reply can say so. ``timeout`` caps the
    wait (default INTERVIEW_REPLY_TIMEOUT_S); under MIN_CALL_S the template is used without calling the model.
    """
    language = "he" if language == "he" else "en"
    kind = _mget(move, "kind") or "ask"
    wait = config.INTERVIEW_REPLY_TIMEOUT_S if timeout is None else min(timeout, config.INTERVIEW_REPLY_TIMEOUT_S)

    def fallback() -> str:
        return fallback_reply(k, move, language, result, routed_now)

    if wait < MIN_CALL_S:
        log.warning("interview llm: %.1fs left for the reply; using the template", wait)
        return fallback()
    try:
        tone = kn.get_guidance("tone")
        system = kn.get_guidance("reply_system").replace("{{tone}}", tone)
        text = _reply_input(k, move, state_summary, last_user_message, language, result, routed_now)
        messages = [{"role": "user", "content": [{"text": text}]}]
        future = _executor.submit(_converse, system, messages, REPLY_MAX_TOKENS, None, time.monotonic() + wait)
        reply = _text_of(future.result(timeout=wait)).strip().strip('"').strip()
    except concurrent.futures.TimeoutError:
        log.warning("interview llm: reply took over %.1fs; using the template", wait)
        return fallback()
    except Exception as exc:
        log.warning("interview llm: reply failed (%s); using the template", exc)
        return fallback()
    if not reply:
        log.warning("interview llm: empty reply; using the template")
        return fallback()
    if _ID_LEAK.search(reply) or (kind != "finish" and _TIER_LEAK.search(reply)):
        log.warning("interview llm: reply leaked an ID or tier; using the template")
        return fallback()
    return reply
