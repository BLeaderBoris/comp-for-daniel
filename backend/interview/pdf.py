"""AI Initiative Interview: a one-page PDF summary of an initiative (session 10).

    render(meta, ledger, k, pack) -> bytes

Why fpdf2 and not WeasyPrint: WeasyPrint needs Pango, Cairo and GDK-PixBuf in the Lambda image (tens of MB of
system libraries, slower cold starts) to render HTML we would write only for this page. fpdf2 is pure Python
(plus Pillow/fontTools wheels), draws this fixed layout directly, and embeds a TrueType font for Hebrew. A client-side
library was not chosen because the action must return a presigned URL a reviewer can also open.

Hebrew: lines are wrapped in logical order first, then each line is reordered for display with python-bidi and
right-aligned. The font is DejaVu Sans (installed in the image by backend/Dockerfile), or INTERVIEW_PDF_FONT. Without
a Unicode font the core Helvetica font is used and characters it can't draw become "?".
"""
from __future__ import annotations

import os
import re
from datetime import datetime, timezone
from typing import Any, Mapping

import boto3
from botocore.config import Config

from agent import config
from backend.interview import gating, profile

FONT_CANDIDATES = (
    "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans.ttf",   # Amazon Linux 2023 (dejavu-sans-fonts)
    "/usr/share/fonts/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",     # Debian / Ubuntu
)
_RTL = re.compile(r"[֐-ࣿיִ-﷿ﹰ-﻿]")
STATUS_LABEL = {
    "draft": "Draft", "submitted": "Submitted", "idea_submitted": "Idea sent to the manager", "in_review": "In review", "approved": "Approved",
    "conditional": "Approved with conditions", "pilot": "Building", "rejected": "Not approved",
    "deferred": "Deferred", "out_of_scope": "Other process",
    "deep_dive": "Deep dive in progress", "reopened": "Being updated by the employee",
    "referred": "Referred to the AI CoE", "pilot_approved": "Approved as a limited pilot",
    "committee": "With the AI Committee",
}
DELIVERY_LABEL = {"bu_led": "BU-led delivery", "champion_led": "Champion-led delivery, with AI CoE oversight",
                  "coe_led": "AI CoE-led delivery"}
SIGNOFF_LABEL = {"not_requested": "not asked yet", "requested": "waiting", "approved": "signed off",
                 "conditional": "signed off with conditions", "rejected": "not signed off"}
PILOT_LABEL = {"scope": "Scope", "duration": "Duration", "users": "Users", "data_boundary": "Data boundary",
               "success_criteria": "Success criteria"}
MAX_ANSWERS = 30         # keeps the page to one sheet in the common case
VALUE_MAX = 160


def s3_client():
    return boto3.client("s3", region_name=config.PRIMARY_REGION, config=Config(signature_version="s3v4"))


def font_path() -> str | None:
    env = os.environ.get("INTERVIEW_PDF_FONT")
    for path in ((env,) if env else ()) + FONT_CANDIDATES:
        if path and os.path.isfile(path):
            return path
    return None


def _bold_path(regular: str) -> str:
    bold = regular.replace("DejaVuSans.ttf", "DejaVuSans-Bold.ttf")
    return bold if bold != regular and os.path.isfile(bold) else regular


def is_rtl(text: str) -> bool:
    """The paragraph direction: that of its first letter (so "Name: <Hebrew>" stays a left-to-right line)."""
    for ch in text:
        if ch.isalpha():
            return bool(_RTL.match(ch))
    return False


def _visual(text: str, rtl: bool) -> str:
    if not _RTL.search(text):
        return text
    try:
        from bidi import get_display
    except ImportError:   # older python-bidi
        try:
            from bidi.algorithm import get_display
        except ImportError:
            return text
    return get_display(text, base_dir="R" if rtl else "L")


class _Page:
    """A thin layer over FPDF: wrapped, bidi-aware paragraphs and bullets."""

    def __init__(self):
        from fpdf import FPDF

        self.pdf = FPDF(format="A4", unit="mm")
        self.pdf.set_margins(15, 14, 15)
        self.pdf.set_auto_page_break(True, margin=14)
        self.pdf.add_page()
        path = font_path()
        self.unicode = path is not None
        if self.unicode:
            self.pdf.add_font("Body", "", path)
            self.pdf.add_font("Body", "B", _bold_path(path))
            self.family = "Body"
        else:
            self.family = "Helvetica"

    def _safe(self, text: str) -> str:
        text = re.sub(r"\s+", " ", str(text or "")).strip()
        if not self.unicode:
            text = text.replace("—", "-").replace("–", "-").replace("’", "'").replace("·", "-")
            text = text.encode("latin-1", "replace").decode("latin-1")
        return text

    def _wrap(self, text: str, width: float) -> list[str]:
        lines, line = [], ""
        for word in text.split(" "):
            trial = f"{line} {word}" if line else word
            if self.pdf.get_string_width(trial) <= width or not line:
                line = trial
            else:
                lines.append(line)
                line = word
        if line:
            lines.append(line)
        return lines or [""]

    def text(self, text: str, size: float = 9.5, bold: bool = False, color: tuple = (20, 20, 20),
             indent: float = 0.0, bullet: str | None = None, gap: float = 0.6) -> None:
        from fpdf.enums import XPos, YPos

        pdf = self.pdf
        pdf.set_font(self.family, "B" if bold else "", size)
        pdf.set_text_color(*color)
        text = self._safe(text)
        rtl = is_rtl(text)
        if bullet:
            text = f"{text} {bullet}" if rtl else f"{bullet} {text}"
        height = size * 0.45
        width = pdf.w - pdf.l_margin - pdf.r_margin - indent
        for line in self._wrap(text, width):
            pdf.set_x(pdf.l_margin + (0 if rtl else indent))   # an RTL line is indented from the right
            pdf.cell(width, height, _visual(line, rtl), align="R" if rtl else "L",
                     new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.ln(gap)

    def heading(self, text: str) -> None:
        self.pdf.ln(1.5)
        self.text(text, size=10.5, bold=True, color=(30, 64, 120), gap=0.8)

    def rule(self) -> None:
        pdf = self.pdf
        pdf.set_draw_color(200, 205, 215)
        pdf.line(pdf.l_margin, pdf.get_y(), pdf.w - pdf.r_margin, pdf.get_y())
        pdf.ln(2)

    def output(self) -> bytes:
        return bytes(self.pdf.output())


def _date(text: Any) -> str:
    return str(text or "")[:10]


def _headline(meta: Mapping, result: Mapping | None) -> str:
    if not result:
        return "Still in progress: no result yet."
    if not result.get("in_scope", True):
        return "Out of scope for this process: " + (result.get("decider") or "another process") + "."
    if result.get("phase") == 1:
        who = result.get("idea_reviewer") or "The AI champion"
        if meta.get("deep_dive"):
            return f"Idea stage done. {who[:1].upper() + who[1:]} opened the deep dive; the full result follows it."
        return f"Idea stage. {who[:1].upper() + who[1:]} reads the idea and decides whether a deep dive is needed."
    tier = result.get("tier")
    who = result.get("decider") or "The AI team"
    sla = result.get("sla_days") or 0
    line = f"Review level {tier} of 3. {who} decides"
    return line + (f", usually within {sla} working days." if sla else ".")


def render(meta: Mapping, ledger: Mapping, k: Any, pack: Any, status: str | None = None) -> bytes:
    """`status` is the status to print (the reviewer-visible one, e.g. "deep_dive"); default meta.status."""
    page = _Page()
    result = meta.get("result") or None
    status = status or meta.get("status") or ""
    page.text("AI initiative summary", size=8.5, color=(110, 110, 120))
    page.text(meta.get("title") or "Untitled idea", size=16, bold=True, gap=1.2)
    facts = [meta.get("initiative_id") or "", meta.get("owner_name") or meta.get("owner_email") or "",
             meta.get("department") or "", STATUS_LABEL.get(status, status),
             f"Submitted {_date(meta.get('submitted_at'))}" if meta.get("submitted_at") else ""]
    page.text("  ·  ".join(f for f in facts if f), size=8.5, color=(90, 90, 100))
    page.rule()

    page.heading("Result")
    page.text(_headline(meta, result), bold=True)
    for line in (result or {}).get("explanation") or []:
        page.text(line, bullet="•", indent=3)
    override = meta.get("tier_override")
    if override:
        by = (override.get("by") or {}).get("name") or "a reviewer"
        page.text(f"Review level changed from {override.get('from')} to {override.get('tier')} by {by} on "
                  f"{_date(override.get('at'))}: {override.get('reason')}", size=8.5, color=(120, 70, 0))
    if (result or {}).get("can_start_now"):
        page.text("You can start today: " + result["can_start_now"], size=8.5)

    level = meta.get("risk")
    if level:
        page.heading("Risk level")
        mark = " (to confirm)" if level.get("provisional") else ""
        page.text(f"{level.get('level')} {level.get('name')}{mark}", bold=True)
        reason = (level.get("reason") or "").removeprefix("to confirm: ")
        if reason:
            page.text(reason, size=8.5)
        if level.get("system_labels"):
            page.text("Protected systems: " + ", ".join(level["system_labels"]), size=8.5)
        if level.get("approval_labels"):
            page.text("Approvals: " + ", ".join(level["approval_labels"]), size=8.5)
        for req in level.get("requirement_labels") or []:
            page.text(req, bullet="•", indent=3, size=8.5)

    review = meta.get("review")
    if review:
        page.heading("Decision")
        by = (review.get("by") or {}).get("name") or "the reviewer"
        page.text(f"{STATUS_LABEL.get(review.get('status'), review.get('status'))}, by {by} on {_date(review.get('at'))}.",
                  bold=True)
        for cond in review.get("conditions") or []:
            page.text(cond, bullet="•", indent=3)
        if review.get("note"):
            page.text(f"Note: {review['note']}", size=8.5)
        # The decision record (policy D.4)
        if review.get("body") == "committee":
            page.text(f"Decided by the AI Committee (meeting {review.get('meeting_date')}), recorded by {by}.",
                      size=8.5)
        lines = [("Delivery model", DELIVERY_LABEL.get(review.get("delivery_model"))),
                 ("Approved scope", review.get("scope")),
                 ("Next stage", (review.get("next_stage") or "").capitalize() or None),
                 ("Review or expiry date", review.get("review_date"))]
        for label, value in lines:
            if value:
                page.text(f"{label}: {value}", size=8.5)
        pilot = review.get("pilot") or {}
        if pilot:
            page.text("Pilot terms (not an approval for production):", size=8.5, bold=True)
            for key, label in PILOT_LABEL.items():
                if pilot.get(key):
                    page.text(f"{label}: {pilot[key]}", bullet="•", indent=3, size=8.5)
    steering = meta.get("steering") or {}
    if steering:
        page.heading("Prioritization")
        if steering.get("status") == "prioritized":
            when = f", {steering['quarter']}" if steering.get("quarter") else ""
            page.text(f"Strategic Steering Committee priority: {steering.get('priority')}{when}.", size=8.5)
        else:
            page.text("Waiting for the Strategic Steering Committee to prioritize it before Design.", size=8.5)
    from backend.interview import signoff   # specialist sign-offs (policy sections 3 and 7)
    signoffs = signoff.view(meta, pack)
    if signoffs:
        page.heading("Specialist sign-offs")
        for so in signoffs:
            state = SIGNOFF_LABEL.get(so["status"], so["status"])
            by = (so.get("by") or {}).get("name")
            when = f", {by}, {_date(so['at'])}" if by and so.get("at") else ""
            extra = f" ({'; '.join(so['conditions'])})" if so.get("conditions") else ""
            note = f": {so['note']}" if so.get("note") else ""
            page.text(f"{so['label']}{'' if so['required'] else ' (added by the AI CoE)'}: {state}{when}{extra}{note}",
                      bullet="•", indent=3, size=8.5)

    items = (result or {}).get("open_items") or []
    if items:
        page.heading("Still open")
        for item in items:
            page.text(f"{item.get('label')} ({item.get('owner')})", bullet="•", indent=3, size=8.5)

    page.heading("Answers")
    tier = meta.get("tier_computed") or meta.get("tier")
    applicable = gating.applicable_questions(k, ledger, gating.make_ctx(ledger, tier, pack))
    shown = 0
    for section in profile.summary_sections(k, ledger, applicable):
        if shown >= MAX_ANSWERS:
            break
        items = [i for i in section["items"] if i["status"] not in (gating.UNSURE, gating.ROUTED)]
        if not items:
            continue   # pending answers are already under "Still open"
        page.text(section["title"], size=9, bold=True, color=(60, 60, 70), gap=0.3)
        for item in items:
            if shown >= MAX_ANSWERS:
                break
            value = item["value"] if len(item["value"]) <= VALUE_MAX else item["value"][:VALUE_MAX - 1] + "…"
            page.text(f"{item['label']}: {value}", size=8.5, indent=3, gap=0.2)
            shown += 1

    page.pdf.ln(2)
    page.rule()
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    page.text(f"Generated {now} from the answer ledger. Policy pack {pack.id}@{pack.version}.",
              size=7.5, color=(130, 130, 140))
    return page.output()

