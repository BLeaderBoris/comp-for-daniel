"""AI interview uploads: one parser per file type (session 09).

Every parser turns the file's bytes into a `Parsed`:
- `sections`: text with structure, one per page / slide / sheet / screen part, each with a `location` the employee
  recognises ("slide 3"). This is what the PII scan reads and what goes to `llm.extract`.
- `findings`: values read **exactly by code** (an agent export's connectors, a spreadsheet's weekly volume, the
  URLs a prototype calls). They skip the LLM and land as inferred rows with confidence 1.0.
- `notes`: plain sentences for the reply ("I read the first 20 of 45 slides.").
- `image`: (format, bytes) when the file is a picture the vision step has to describe.

`parse(filename, data, settings)` picks the parser from the extension (and, for .json / .zip, the content).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any

MARKER = "[[{location}]]"
_MARKER_RE = re.compile(r"^\[\[(.+?)\]\]$", re.MULTILINE)


class ParseError(ValueError):
    """The file can't be read (bad format, encrypted, empty). The message is shown to the employee."""


@dataclass
class Section:
    location: str
    text: str


@dataclass
class Finding:
    question_id: str
    value: Any
    location: str
    quote: str = ""
    confidence: float = 1.0


@dataclass
class Parsed:
    kind: str                                   # deck | document | spreadsheet | screenshot | prototype | text |
                                                # copilot_studio | power_automate | n8n
    sections: list[Section] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    image: tuple[str, bytes] | None = None
    truncated: bool = False

    def text(self, max_chars: int) -> str:
        """The sections as one text, each under a `[[location]]` marker line, cut at `max_chars`."""
        parts, used = [], 0
        for s in self.sections:
            body = (s.text or "").strip()
            if not body:
                continue
            chunk = f"{MARKER.format(location=s.location)}\n{body}"
            if used + len(chunk) > max_chars:
                room = max_chars - used - len(MARKER.format(location=s.location)) - 1
                if room > 200:
                    parts.append(f"{MARKER.format(location=s.location)}\n{body[:room]}")
                self.truncated = True
                break
            parts.append(chunk)
            used += len(chunk) + 2
        return "\n\n".join(parts)


def split_marked(text: str) -> list[Section]:
    """The inverse of `Parsed.text`: [[location]] marker lines back into sections (after redaction)."""
    out: list[Section] = []
    pos, loc = 0, None
    for m in _MARKER_RE.finditer(text or ""):
        if loc is not None or text[pos:m.start()].strip():
            out.append(Section(loc or "text", text[pos:m.start()].strip()))
        loc, pos = m.group(1), m.end()
    tail = (text or "")[pos:].strip()
    if loc is not None or tail:
        out.append(Section(loc or "text", tail))
    return [s for s in out if s.text]


def extension(filename: str) -> str:
    return PurePosixPath((filename or "").lower()).suffix.lstrip(".")


def parse(filename: str, data: bytes, settings: dict) -> Parsed:
    """Dispatch on the extension. Raises ParseError for unreadable files and unknown types."""
    from backend.interview.parsers import agent_exports, docs, html, image, tabular

    if not data:
        raise ParseError("The file is empty.")
    ext = extension(filename)
    max_pages = int(settings.get("max_pages") or 20)
    if ext in ("pdf", "docx", "pptx", "txt", "md", "eml"):
        return docs.parse(ext, data, max_pages)
    if ext in ("csv", "xlsx"):
        return tabular.parse(ext, data, max_pages, int(settings.get("max_rows") or 200))
    if ext in image.FORMATS:
        return image.parse(ext, data)
    if ext in ("html", "htm"):
        return html.parse(data)
    if ext in ("json", "zip"):
        return agent_exports.parse(ext, data, settings.get("approved_connectors") or ())
    raise ParseError(f"I can't read .{ext or '?'} files yet.")
