"""Screenshots → a written description, with the vision model (session 09).

`parse` only checks the picture; `describe` sends it to the **same model and region** as the interview's other
calls (`config.INTERVIEW_MODEL_ID` through `llm._client`, `config.PRIMARY_REGION`) as a Converse image block, and
returns plain text: the steps on screen, the systems shown and the manual work. That text then goes through the
normal `llm.extract` step, like a document.

A picture can't be scanned for personal details before the model sees it, so uploads.py always asks the employee
to confirm a screenshot is anonymized first.
"""
from __future__ import annotations

import concurrent.futures
import logging

from backend.interview.parsers import Parsed, ParseError

log = logging.getLogger(__name__)

FORMATS = {"png": "png", "jpg": "jpeg", "jpeg": "jpeg", "webp": "webp", "gif": "gif"}
MAX_BYTES = 3_750_000          # Bedrock Converse image limit
DESCRIBE_TIMEOUT_S = 10.0      # leaves time for the extract step inside the API Gateway 29 s
DESCRIBE_MAX_TOKENS = 1_200
_MAGIC = {"png": b"\x89PNG", "jpeg": b"\xff\xd8", "gif": b"GIF8", "webp": b"RIFF"}

PROMPT = (
    "This is a screenshot an employee shared to explain how a piece of work is done today, or what an AI tool "
    "should do. Describe only what is visible, in short plain lines:\n"
    "- Screen: which application or system this is (name it if you can read it).\n"
    "- Steps: what the person does here, in order.\n"
    "- Manual work: copying, retyping, checking or switching between systems.\n"
    "- Data: the kinds of fields shown (do not copy any names, numbers or personal details).\n"
    "Do not guess beyond the picture. Write in the language of the text on screen."
)

_executor = concurrent.futures.ThreadPoolExecutor(max_workers=2, thread_name_prefix="interview-vision")


def parse(ext: str, data: bytes) -> Parsed:
    fmt = FORMATS[ext]
    if len(data) > MAX_BYTES:
        raise ParseError("The picture is too large. Please upload a screenshot under 3.7 MB.")
    if not data.startswith(_MAGIC[fmt]):
        raise ParseError("This file isn't the picture its name says.")
    return Parsed("screenshot", image=(fmt, data))


def describe(fmt: str, data: bytes) -> str:
    """The vision model's description of the picture, or "" when the call fails or is late (never raises)."""
    from backend.interview import llm

    def call() -> str:
        messages = [{"role": "user", "content": [
            {"image": {"format": fmt, "source": {"bytes": data}}},
            {"text": PROMPT},
        ]}]
        return llm._text_of(llm._converse("You describe screenshots for an intake interview.", messages,
                                          DESCRIBE_MAX_TOKENS))

    try:
        return _executor.submit(call).result(timeout=DESCRIBE_TIMEOUT_S).strip()
    except concurrent.futures.TimeoutError:
        log.warning("interview uploads: the screenshot description took over %ss", DESCRIBE_TIMEOUT_S)
    except Exception as exc:
        log.warning("interview uploads: the screenshot description failed: %s", exc)
    return ""
