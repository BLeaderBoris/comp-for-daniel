"""Spreadsheets (.xlsx, .csv) → volumes and baselines (session 09).

Knowledge map, *Upload what you already have*: "Excel with today's numbers → volumes and baseline effort → VL2, DS4".

Read by code, per sheet:
- the row count (the volume),
- a date column ("date", "created", "תאריך"…, or values that parse as dates) → the span in weeks and rows a week,
- a time column ("minutes", "hours", "duration", "דקות"…) → the average per row and, with dates, **hours a week**,
  which is VL2 ("how much time does this take each week?"), as an exact finding.
The sheet's header and first rows also go to the extract step as text (after the PII scan), so the LLM can
fill what code can't (freshness, the kind of records).
"""
from __future__ import annotations

import csv
import io
import re
import xml.etree.ElementTree as ET
import zipfile
from datetime import date, datetime, timedelta

from backend.interview.parsers import Finding, Parsed, ParseError, Section

_S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_SHEET = re.compile(r"^xl/worksheets/sheet(\d+)\.xml$")
_COL = re.compile(r"^([A-Z]+)")
DATE_HEADER = re.compile(r"date|day|created|opened|closed|received|timestamp|תאריך|יום", re.IGNORECASE)
TIME_HEADER = re.compile(r"minute|\bmins?\b|hour|\bhrs?\b|duration|time spent|effort|handling time|דקות|שעות|זמן|משך",
                         re.IGNORECASE)
HOURS_HEADER = re.compile(r"hour|\bhrs?\b|שעות", re.IGNORECASE)
SAMPLE_ROWS = 10
_DATE_FORMATS = ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%d/%m/%Y", "%d.%m.%Y",
                 "%d-%m-%Y", "%d/%m/%Y %H:%M", "%m/%d/%Y")
_EXCEL_EPOCH = date(1899, 12, 30)


def parse(ext: str, data: bytes, max_sheets: int, max_rows: int) -> Parsed:
    sheets = _csv(data) if ext == "csv" else _xlsx(data)
    sheets = [(name, rows) for name, rows in sheets if any(any(c.strip() for c in r) for r in rows)]
    if not sheets:
        raise ParseError("The spreadsheet is empty.")
    parsed = Parsed("spreadsheet")
    if len(sheets) > max_sheets:
        parsed.notes.append(f"It has {len(sheets)} sheets; I read the first {max_sheets}.")
        parsed.truncated = True
    best_hours: tuple[float, Finding] | None = None
    for name, rows in sheets[:max_sheets]:
        section, finding, capped = _analyse(name, rows, max_rows, single=len(sheets) == 1)
        parsed.sections.append(section)
        if capped:
            parsed.notes.append(f"I used the first {max_rows} rows of “{name}” for the averages.")
        if finding and (best_hours is None or finding.value > best_hours[0]):
            best_hours = (finding.value, finding)
    if best_hours:
        parsed.findings.append(best_hours[1])
    return parsed


# ── Reading ──────────────────────────────────────────────────────────────────────────────────
def _csv(data: bytes) -> list[tuple[str, list[list[str]]]]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1255", errors="replace")   # Hebrew Excel exports
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    return [("the sheet", [row for row in csv.reader(io.StringIO(text), dialect)])]


def _col_index(ref: str) -> int:
    letters = _COL.match(ref or "")
    n = 0
    for ch in letters.group(1) if letters else "A":
        n = n * 26 + ord(ch) - 64
    return n - 1


def _xlsx(data: bytes) -> list[tuple[str, list[list[str]]]]:
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise ParseError("The file looks damaged, or it isn't an Excel file.") from exc
    with zf:
        names = zf.namelist()
        shared = []
        if "xl/sharedStrings.xml" in names:
            for si in ET.fromstring(zf.read("xl/sharedStrings.xml")).iter(f"{_S}si"):
                shared.append("".join(t.text or "" for t in si.iter(f"{_S}t")))
        titles = _sheet_titles(zf, names)
        out = []
        for number, path in sorted((int(m.group(1)), n) for n in names if (m := _SHEET.match(n))):
            rows = []
            for row in ET.fromstring(zf.read(path)).iter(f"{_S}row"):
                cells: dict[int, str] = {}
                for c in row.iter(f"{_S}c"):
                    v = c.find(f"{_S}v")
                    val = v.text if v is not None and v.text is not None else ""
                    if c.get("t") == "s" and val.isdigit():
                        val = shared[int(val)] if int(val) < len(shared) else val
                    elif c.get("t") == "inlineStr":
                        val = "".join(t.text or "" for t in c.iter(f"{_S}t"))
                    cells[_col_index(c.get("r", ""))] = val
                if cells:
                    width = max(cells) + 1
                    rows.append([cells.get(i, "") for i in range(width)])
            out.append((titles.get(path) or f"sheet {number}", rows))
        return out


def _sheet_titles(zf: zipfile.ZipFile, names: list[str]) -> dict[str, str]:
    """worksheet path → its tab name, via workbook.xml and its relationships (best effort)."""
    try:
        rels = {r.get("Id"): "xl/" + r.get("Target", "").lstrip("/").removeprefix("xl/")
                for r in ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))}
        return {rels[s.get(f"{_R}id")]: s.get("name") for s in ET.fromstring(zf.read("xl/workbook.xml")).iter(f"{_S}sheet")
                if s.get(f"{_R}id") in rels}
    except (KeyError, ET.ParseError):
        return {}


# ── Analysis ─────────────────────────────────────────────────────────────────────────────────
def _number(text: str) -> float | None:
    t = (text or "").strip().replace(",", "")
    try:
        return float(t)
    except ValueError:
        return None


def _date(text: str, header_says_date: bool) -> date | None:
    t = (text or "").strip()
    if not t:
        return None
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(t, fmt).date()
        except ValueError:
            continue
    n = _number(t)
    if header_says_date and n is not None and 20000 < n < 80000:      # an Excel serial date
        return _EXCEL_EPOCH + timedelta(days=int(n))
    return None


def _column(rows: list[list[str]], i: int) -> list[str]:
    return [r[i] if i < len(r) else "" for r in rows]


def _find_dates(headers: list[str], rows: list[list[str]]) -> tuple[str, list[date]] | None:
    for i, h in enumerate(headers):
        says = bool(DATE_HEADER.search(h or ""))
        values = [v for v in _column(rows, i) if v.strip()]
        dates = [d for v in values if (d := _date(v, says))]
        if values and len(dates) >= max(2, 0.8 * len(values)):
            return h or f"column {i + 1}", dates
    return None


def _find_time(headers: list[str], rows: list[list[str]]) -> tuple[str, list[float]] | None:
    for i, h in enumerate(headers):
        if not TIME_HEADER.search(h or ""):
            continue
        values = [n for v in _column(rows, i) if (n := _number(v)) is not None]
        if values:
            return h, values
    return None


def _analyse(name: str, rows: list[list[str]], max_rows: int, single: bool) -> tuple[Section, Finding | None, bool]:
    rows = [r for r in rows if any(c.strip() for c in r)]
    headers, body = [c.strip() for c in rows[0]], rows[1:]
    total = len(body)
    sample = body[:max_rows]
    where = "the sheet" if single else f"sheet “{name}”"
    lines = [f"{total} rows. Columns: {', '.join(h for h in headers if h) or '(no header)'}."]
    finding = None

    dated = _find_dates(headers, sample)
    weeks = None
    if dated:
        col, dates = dated
        first, last = min(dates), max(dates)
        weeks = max(((last - first).days + 1) / 7, 1 / 7)
        lines.append(f"Dates in “{col}” run from {first.isoformat()} to {last.isoformat()} "
                     f"(about {weeks:.1f} weeks), about {round(total / weeks)} rows a week.")
    timed = _find_time(headers, sample)
    if timed:
        col, values = timed
        avg = sum(values) / len(values)
        unit_hours = bool(HOURS_HEADER.search(col))
        lines.append(f"“{col}” averages {avg:.1f} {'hours' if unit_hours else 'minutes'} a row.")
        if weeks:
            hours_total = avg * total / (1 if unit_hours else 60)
            per_week = round(hours_total / weeks, 1)
            lines.append(f"That is about {per_week} hours a week in total.")
            finding = Finding("VL2", per_week, f"{where}, columns “{dated[0]}” and “{col}”",
                              quote=f"about {per_week} hours a week", confidence=0.9)
    lines.append("First rows:")
    for r in [headers] + sample[:SAMPLE_ROWS]:
        lines.append(", ".join(c.strip() for c in r))
    return Section(where, "\n".join(lines)), finding, total > max_rows
