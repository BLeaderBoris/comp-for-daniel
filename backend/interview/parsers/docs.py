"""Decks, documents and plain text → text with structure (session 09).

- .pptx: one section per slide ("slide 3"): titles and body text, plus speaker notes.
- .pdf:  one section per page ("page 2"), with pypdf (already in the Lambda image).
- .docx: one section per heading ("section “Goals”"); text before the first heading is "the opening".
- .txt / .md / .eml: one section.

Large files: only the first `max_pages` pages or slides are read, and a note says so.
Everything is stdlib zip + XML except PDF.
"""
from __future__ import annotations

import io
import re
import xml.etree.ElementTree as ET
import zipfile

from backend.interview.parsers import Parsed, ParseError, Section

_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_SLIDE = re.compile(r"^ppt/slides/slide(\d+)\.xml$")
_NOTES = re.compile(r"^ppt/notesSlides/notesSlide(\d+)\.xml$")
_HEADING = re.compile(r"^(heading|title)\s*\d*$", re.IGNORECASE)


def parse(ext: str, data: bytes, max_pages: int) -> Parsed:
    if ext == "pptx":
        return _pptx(data, max_pages)
    if ext == "pdf":
        return _pdf(data, max_pages)
    if ext == "docx":
        return _docx(data, max_pages)
    return Parsed("document" if ext == "eml" else "text", [Section("the text", _decode(data))])


def _decode(data: bytes) -> str:
    """UTF-16 with a BOM, else UTF-8, else Latin-1 (never fails)."""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        try:
            return data.decode("utf-16")
        except UnicodeDecodeError:
            pass
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("latin-1")


def _zip(data: bytes) -> zipfile.ZipFile:
    try:
        return zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise ParseError("The file looks damaged, or it isn't the Office format its name says.") from exc


def _paragraphs(root: ET.Element) -> list[str]:
    out = []
    for p in root.iter(f"{_A}p"):
        line = "".join(t.text or "" for t in p.iter(f"{_A}t")).strip()
        if line:
            out.append(line)
    return out


def _cap_note(read: int, total: int, unit: str) -> list[str]:
    return [f"It has {total} {unit}s; I read the first {read}."] if total > read else []


def _pptx(data: bytes, max_pages: int) -> Parsed:
    with _zip(data) as zf:
        slides = sorted((int(m.group(1)), n) for n in zf.namelist() if (m := _SLIDE.match(n)))
        notes = {int(m.group(1)): n for n in zf.namelist() if (m := _NOTES.match(n))}
        if not slides:
            raise ParseError("I couldn't find any slides in this deck.")
        sections = []
        for number, name in slides[:max_pages]:
            lines = _paragraphs(ET.fromstring(zf.read(name)))
            if number in notes:
                spoken = [ln for ln in _paragraphs(ET.fromstring(zf.read(notes[number]))) if not ln.isdigit()]
                if spoken:
                    lines.append("Notes: " + " ".join(spoken))
            sections.append(Section(f"slide {number}", "\n".join(lines)))
    parsed = Parsed("deck", sections, notes=_cap_note(min(len(slides), max_pages), len(slides), "slide"))
    parsed.truncated = len(slides) > max_pages
    return parsed


def _pdf(data: bytes, max_pages: int) -> Parsed:
    try:
        import pypdf  # noqa: PLC0415
    except ImportError as exc:  # pragma: no cover - pypdf ships in the Lambda image
        raise ParseError("PDF reading isn't available right now.") from exc
    try:
        reader = pypdf.PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise ParseError("This PDF is password-protected. Please upload a copy without a password.")
        total = len(reader.pages)
        sections = [Section(f"page {i + 1}", (reader.pages[i].extract_text() or "").strip())
                    for i in range(min(total, max_pages))]
    except ParseError:
        raise
    except Exception as exc:
        raise ParseError("I couldn't read this PDF. It may be damaged.") from exc
    parsed = Parsed("document", sections, notes=_cap_note(min(total, max_pages), total, "page"))
    parsed.truncated = total > max_pages
    if total and not any(s.text for s in sections):
        parsed.notes.append("The pages look like scanned images, so I couldn't read their text.")
    return parsed


def _docx(data: bytes, max_pages: int) -> Parsed:
    with _zip(data) as zf:
        try:
            root = ET.fromstring(zf.read("word/document.xml"))
        except KeyError as exc:
            raise ParseError("This doesn't look like a Word document.") from exc
    sections: list[Section] = []
    title, lines = "the opening", []
    for para in root.iter(f"{_W}p"):
        text = "".join(t.text or "" for t in para.iter(f"{_W}t")).strip()
        if not text:
            continue
        style = para.find(f"{_W}pPr/{_W}pStyle")
        if style is not None and _HEADING.match(style.get(f"{_W}val") or ""):
            if lines:
                sections.append(Section(title, "\n".join(lines)))
            title, lines = f"section “{text[:60]}”", [text]
        else:
            lines.append(text)
    if lines:
        sections.append(Section(title, "\n".join(lines)))
    # "Pages" don't exist in a .docx; cap by sections instead, with the same limit.
    total = len(sections)
    parsed = Parsed("document", sections[:max_pages], notes=_cap_note(min(total, max_pages), total, "section"))
    parsed.truncated = total > max_pages
    return parsed
