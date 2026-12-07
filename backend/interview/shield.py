"""AI Initiative Interview: screen free text for prompt attacks with a Bedrock guardrail before the model reads it.

    check(*texts)   raises InterviewError(422) when the guardrail blocks a text, 503 when it can't be reached

The guardrail (deploy/steps/interview_guardrail.py) has only the PROMPT_ATTACK filter. It runs on what people type:
the employee's messages and replies to a reviewer, and an owner's comment. Card answers are values the UI offers, so
they are not checked. Without INTERVIEW_GUARDRAIL_ID (local runs, tests) nothing is checked.
"""
from __future__ import annotations

import logging

from agent import config
from backend.interview.orchestrator import InterviewError

log = logging.getLogger(__name__)

MAX_CHARS = 10_000          # well under ApplyGuardrail's per-call text limit; the rest of a long paste is not sent
BLOCKED = "This message was blocked by the prompt safety check. Please rephrase it."
UNAVAILABLE = "The safety check is unavailable right now. Please try again."

_client_cache = None


def _client():
    global _client_cache
    if _client_cache is None:
        import boto3
        from botocore.config import Config

        _client_cache = boto3.client("bedrock-runtime", region_name=config.PRIMARY_REGION,
                                     config=Config(connect_timeout=3, read_timeout=5,
                                                   retries={"total_max_attempts": 2, "mode": "standard"}))
    return _client_cache


def enabled() -> bool:
    return bool(config.INTERVIEW_GUARDRAIL_ID)


def blocked(text: str) -> bool:
    """Does the guardrail intervene on this text? Raises on a call failure."""
    resp = _client().apply_guardrail(
        guardrailIdentifier=config.INTERVIEW_GUARDRAIL_ID,
        guardrailVersion=config.INTERVIEW_GUARDRAIL_VERSION or "DRAFT",
        source="INPUT",
        content=[{"text": {"text": text[:MAX_CHARS]}}],
    )
    return resp.get("action") == "GUARDRAIL_INTERVENED"


def check(*texts: str | None) -> None:
    """Refuse the request when any text is a prompt attack. Fails closed: if the check can't run, nothing is sent on."""
    if not enabled():
        return
    for text in texts:
        if not isinstance(text, str) or not text.strip():
            continue
        try:
            hit = blocked(text)
        except Exception as exc:  # throttling, network, a deleted guardrail
            log.warning("interview shield: ApplyGuardrail failed: %s", exc)
            raise InterviewError(503, UNAVAILABLE) from exc
        if hit:
            log.info("interview shield: blocked a message (%d chars)", len(text))
            raise InterviewError(422, BLOCKED)
