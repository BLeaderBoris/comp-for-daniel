"""AI Initiative: recommend where to build it (Copilot agent, Power Platform, or a custom app on AWS).

Runs after every in-scope submit (the idea, and again after the deep dive) and when a reviewer asks for it again. The
model reads the intake form (the summary the employee saw, in their language) with the prompt in
agent/knowledge/interview/guidance/classify_system.md and returns JSON; the answer is validated here and stored on
META as `classification`:

    {"status": "pending" | "done" | "failed", "at": iso, "by": {name, email} | None,
     "error": str | None, "result": {...validated model answer...} | None}

For a custom AWS app the result also names the AWS services around it (`aws_services`: [{service, purpose}]).

Reviewers read the result, so it names answers in plain words, never by question ID. The form the model reads carries
the IDs (`label (BP1): value`) and the model cites them apart: `key_drivers` and `risks_and_governance` are
[{text, sources: [question IDs]}]. A code that still slips into a text is lifted out (a leading "BP1, US2:" or a
"(BP1)" moves to `sources`) or replaced by its label, so no ID reaches the page.

The call takes up to TIMEOUT_S, longer than API Gateway allows, so `start` marks it pending and hands it to an async
invoke of this Lambda (background.py); `run` is what that invoke executes. Neither raises into the caller.
"""
from __future__ import annotations

import json
import logging
import re
from collections.abc import Mapping
from typing import Any

from agent import config
from backend.interview import background, gating, profile
from backend.interview import knowledge as kn
from backend.interview import ledger as lg
from backend.interview import tier as tiers

log = logging.getLogger(__name__)

PLATFORMS = ("COPILOT_AGENT", "POWER_PLATFORM", "AWS_CUSTOM_APP")
AWS_APP = "AWS_CUSTOM_APP"
LEVELS = ("high", "medium", "low")
COMPLEXITY = ("low", "medium", "high")
SOURCED_FIELDS = ("key_drivers", "risks_and_governance")
LIST_FIELDS = ("hard_rules_triggered", "suggested_components", "missing_information", "follow_up_questions")
TIMEOUT_S = 90          # a background call; reasoning over a long form can take a while
MAX_TOKENS = 6000
AWS_SERVICES_MAX = 12

_client_cache = None
_NO_REASONING: set[str] = set()


class ClassificationError(ValueError):
    """The model's answer was not the JSON the prompt asks for."""


# ── Bedrock ──────────────────────────────────────────────────────────────────────────────────
def _client():
    global _client_cache
    if _client_cache is None:
        import boto3
        from botocore.config import Config

        _client_cache = boto3.client("bedrock-runtime", region_name=config.PRIMARY_REGION,
                                     config=Config(connect_timeout=5, read_timeout=TIMEOUT_S,
                                                   retries={"total_max_attempts": 2, "mode": "standard"}))
    return _client_cache


def complete(system: str, text: str, max_tokens: int = MAX_TOKENS) -> str:
    """One Converse call for the background jobs (here and prompts.py); returns the reply text."""
    model = config.INTERVIEW_CLASSIFY_MODEL_ID
    kwargs: dict = {"modelId": model, "system": [{"text": system}],
                    "messages": [{"role": "user", "content": [{"text": text}]}],
                    "inferenceConfig": {"maxTokens": max_tokens}}
    effort = config.INTERVIEW_CLASSIFY_REASONING_EFFORT
    if effort and model not in _NO_REASONING:
        kwargs["additionalModelRequestFields"] = {"reasoning": {"effort": effort}}
    try:
        resp = _client().converse(**kwargs)
    except Exception as exc:
        text_exc = str(exc).lower()
        if "additionalModelRequestFields" not in kwargs or not any(w in text_exc for w in ("reasoning", "additional")):
            raise
        log.warning("classify: %s rejected the reasoning field; retrying without it", model)
        _NO_REASONING.add(model)
        kwargs.pop("additionalModelRequestFields")
        resp = _client().converse(**kwargs)
    content = ((resp or {}).get("output") or {}).get("message", {}).get("content") or []
    return "".join(c.get("text", "") for c in content if isinstance(c, dict) and "text" in c).strip()


# ── Input ────────────────────────────────────────────────────────────────────────────────────
def form_text(meta: Mapping, ledger: Mapping, k: Any, pack: Any) -> str:
    """The intake form as the model reads it: title, review level and every answered or open item by section."""
    lang = meta.get("language") or "en"
    result = tiers.compute_tier(k, pack, ledger)
    lines = [f"Initiative: {meta.get('title') or 'Untitled idea'} ({meta.get('initiative_id')})",
             f"Form language: {'Hebrew' if lang == 'he' else 'English'}",
             f"Review level (1 = lowest risk, 3 = highest): {result.tier if result.in_scope else 'out of scope'}", ""]
    for section in profile.summary_sections(k, ledger, lang=lang):
        lines.append(f"## {section['title']}")
        for item in section["items"]:
            note = "" if item["status"] in (gating.CONFIRMED, gating.INFERRED) else f" [{item['status']}]"
            lines.append(f"- {item['label']} ({item['question_id']}): {item['value']}{note}")
        lines.append("")
    return "\n".join(lines).strip()


# ── Output ───────────────────────────────────────────────────────────────────────────────────
def _text(value: Any, limit: int = 2000) -> str:
    return str(value).strip()[:limit] if value is not None else ""


def _texts(value: Any, limit: int = 10) -> list[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    return [t for t in (_text(v, 600) for v in value) if t][:limit]


# A question ID as the question bank writes them: BP1, US3, M8.4, KO. "US1–US3" is a range of one family.
_CODE = r"(?:KO|[A-Z]{1,2}\d+(?:\.\d+)?)"
_CODES = rf"{_CODE}(?:\s*(?:,|&|and|to|–|—|-)\s*{_CODE})*"
_LEADING = re.compile(rf"^\s*({_CODES})\s*:\s*")
_BRACKETED = re.compile(rf"\s*\(({_CODES})\)")
_ONE = re.compile(rf"\b{_CODE}\b")
_RANGE = re.compile(r"^([A-Z]{1,2})(\d+)\s*[–—-]\s*\1(\d+)$")


class _Codes:
    """The bank's question IDs and their labels in the form's language. No bank (shape-only checks) = texts as given."""

    def __init__(self, k: Any = None, lang: str = "en"):
        self.k, self.lang = k, lang

    def known(self, qid: str) -> bool:
        return self.k is not None and qid in self.k.questions

    def expand(self, group: str) -> list[str]:
        """'US1–US3' → [US1, US2, US3]; 'AU1, M5.1 and M8.4' → each one. Only IDs the bank knows."""
        out: list[str] = []
        for part in re.split(r"\s*(?:,|&|\band\b|\bto\b)\s*", group):
            m = _RANGE.match(part.strip())
            ids = [f"{m[1]}{n}" for n in range(int(m[2]), int(m[3]) + 1)] if m else _ONE.findall(part)
            out += [q for q in ids if self.known(q) and q not in out]
        return out

    def clean(self, text: str) -> tuple[str, list[str]]:
        """The text without question IDs, and the IDs it cited."""
        if self.k is None:
            return text, []
        sources: list[str] = []

        def cite(ids: list[str]) -> None:
            sources.extend(q for q in ids if q not in sources)

        lead = _LEADING.match(text)
        if lead and self.expand(lead[1]):
            cite(self.expand(lead[1]))
            text = text[lead.end():]
            text = text[:1].upper() + text[1:]

        def bracketed(m: re.Match) -> str:
            ids = self.expand(m[1])
            cite(ids)
            return "" if ids else m[0]

        def inline(m: re.Match) -> str:
            if not self.known(m[0]):
                return m[0]
            cite([m[0]])
            return f"“{profile.label_of(self.k, m[0], self.lang)}”"

        return _ONE.sub(inline, _BRACKETED.sub(bracketed, text)).strip(), sources


def _sourced(value: Any, codes: _Codes, limit: int = 10) -> list[dict]:
    """[{text, sources}] from the model's list. A bare string (the old shape, "BP1: ...") has its IDs lifted out."""
    if isinstance(value, (str, Mapping)):
        value = [value]
    out = []
    for item in value if isinstance(value, list) else []:
        raw = item.get("text") if isinstance(item, Mapping) else item
        text, cited = codes.clean(_text(raw, 600))
        given = _texts(item.get("sources"), 12) if isinstance(item, Mapping) else []
        if codes.k is not None:
            given = [q for q in given if codes.known(q)]
        if text:
            out.append({"text": text, "sources": given + [q for q in cited if q not in given]})
    return out[:limit]


def _score(value: Any) -> float:
    try:
        return round(max(0.0, min(10.0, float(value))), 1)
    except (TypeError, ValueError):
        return 0.0


def _aws_services(value: Any) -> list[dict]:
    """[{service, purpose}] from the model's list; a bare string is a service with no purpose."""
    out = []
    for item in value if isinstance(value, list) else []:
        if isinstance(item, Mapping):
            service, purpose = _text(item.get("service"), 80), _text(item.get("purpose"), 300)
        else:
            service, purpose = _text(item, 80), ""
        if service:
            out.append({"service": service, "purpose": purpose})
    return out[:AWS_SERVICES_MAX]


def validate(data: Any, k: Any = None, lang: str = "en") -> dict:
    """The model's JSON in the documented shape. Raises ClassificationError when the core fields are unusable.

    `k`: the question bank, to keep question IDs out of the texts (labels in `lang`); None leaves the texts as given."""
    if not isinstance(data, Mapping):
        raise ClassificationError("the answer is not a JSON object")
    platform = str(data.get("recommended_platform") or "").strip().upper()
    if platform not in PLATFORMS:
        raise ClassificationError(f"unknown recommended_platform {platform!r}")
    raw_scores = data.get("scores") if isinstance(data.get("scores"), Mapping) else {}
    scores = {p: _score(raw_scores.get(p)) for p in PLATFORMS}
    confidence = str(data.get("confidence") or "").strip().lower()
    complexity = str(data.get("estimated_complexity") or "").strip().lower()
    why = data.get("why_not_others") if isinstance(data.get("why_not_others"), Mapping) else {}
    hybrid = data.get("hybrid_option")
    codes = _Codes(k, lang)

    def plain(value: Any, limit: int = 2000) -> str:
        return codes.clean(_text(value, limit))[0]

    out = {
        "recommended_platform": platform,
        "platform_option": _text(data.get("platform_option"), 200),
        "confidence": confidence if confidence in LEVELS else "low",
        "scores": scores,
        "summary": plain(data.get("summary")),
        "why_not_others": {p: plain(why.get(p), 600) for p in PLATFORMS if p != platform and _text(why.get(p))},
        "hybrid_option": (plain(hybrid) or None) if hybrid not in (None, "null") else None,
        "estimated_complexity": complexity if complexity in COMPLEXITY else "medium",
        "aws_services": _aws_services(data.get("aws_services")),
    }
    for field in SOURCED_FIELDS:
        out[field] = _sourced(data.get(field), codes)
    for field in LIST_FIELDS:
        out[field] = [plain(t, 600) for t in _texts(data.get(field), 5 if field == "follow_up_questions" else 10)]
    if not out["summary"]:
        raise ClassificationError("the answer has no summary")
    if platform == AWS_APP and not out["aws_services"]:
        raise ClassificationError("a custom AWS app needs its AWS services")
    return out


def parse(text: str) -> Any:
    text = (text or "").strip()
    if text.startswith("```"):  # a fenced block despite "no markdown"
        text = text.strip("`").removeprefix("json").strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start >= 0 and end > start:
            try:
                return json.loads(text[start:end + 1])
            except json.JSONDecodeError:
                pass
    raise ClassificationError("the answer is not valid JSON")


# ── Run ──────────────────────────────────────────────────────────────────────────────────────
def classify(meta: Mapping, ledger: Mapping, k: Any, pack: Any) -> dict:
    """One model call. Returns the validated result; raises on model or format errors (one retry on a bad answer)."""
    system = kn.get_guidance("classify_system")
    form = form_text(meta, ledger, k, pack)
    last: Exception | None = None
    for _ in range(2):
        try:
            return validate(parse(complete(system, form)), k, meta.get("language") or "en")
        except ClassificationError as exc:
            last = exc
            log.warning("classify: %s; retrying once", exc)
    raise last or ClassificationError("no answer")


def _store(iid: str, **state: Any) -> dict:
    current = (lg.get_meta(iid) or {}).get("classification") or {}
    value = {"status": state.get("status"), "at": lg._now(), "by": state.get("by", current.get("by")),
             "error": state.get("error"), "result": state.get("result", current.get("result"))}
    lg.update_meta(iid, classification=value)
    return value


def run(iid: str) -> None:
    """The background job: classify, store, then start the Copilot prompts when it is a Copilot agent. Never raises."""
    try:
        meta = lg.get_meta(iid)
        if meta is None:
            return
        k = kn.load_knowledge()
        pack = kn.load_pack(meta.get("policy_pack") or "default")
        result = classify(meta, lg.get_ledger(iid), k, pack)
        _store(iid, status="done", result=result)
        log.info("classify: %s -> %s (%s)", iid, result["recommended_platform"], result["confidence"])
        from backend.interview import prompts  # the Copilot path: the employee gets the prompts now
        prompts.start(iid)
    except Exception as exc:  # the model, the network, or a bad answer: the reviewer can run it again
        log.warning("classify: %s failed: %s", iid, exc)
        try:
            _store(iid, status="failed", error="The recommendation could not be produced. Try running it again.")
        except Exception:  # noqa: BLE001 - never raise from the background job
            log.exception("classify: could not store the failure for %s", iid)


def start(iid: str, by: Mapping | None = None) -> dict:
    """Mark the classification pending and run it after this request. Never raises.

    `by`: the reviewer who asked for a re-run (None for the automatic run)."""
    try:
        state = _store(iid, status="pending", by=dict(by) if by else None)
        if not background.run_later("classify", iid):
            return _store(iid, status="failed", error="The recommendation could not be started. Try again.")
        return (lg.get_meta(iid) or {}).get("classification") or state
    except Exception:  # noqa: BLE001 - submitting must never fail because of the recommendation
        log.exception("classify: could not start for %s", iid)
        return {"status": "failed", "error": "The recommendation could not be started."}


def deep_dive_done(meta: Mapping) -> bool:
    return bool((meta.get("deep_dive") or {}).get("done_at"))
