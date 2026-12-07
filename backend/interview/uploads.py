"""AI interview: "upload what you already have" (session 09; knowledge map, *Upload what you already have*).

    upload_url(claims, iid, filename=None, size=0)  -> {initiative_id, limits, upload_url?, s3_key?}
    upload_done(claims, iid, s3_key, *, pii_confirmed=False, discard=False, client_turn_id=None)
        -> TurnResponse (with a confirmation card of the findings), or {initiative_id, pii_warning} (nothing sent on)

The flow:
1. `interview_upload_url` returns a presigned PUT under `uploads/interview/<iid>/<id>/<file>` after checking the
   pack's `uploads.allowed_types` and `max_mb`. Without a filename it only returns the limits (for the upload card).
2. The browser PUTs the file straight to S3.
3. `interview_upload_done` parses it by type (`parsers/`), then runs the **PII gate** (`pii_scan`) before any text
   reaches the LLM. Personal details found, a picture (it can't be scanned first), or a scan that failed → a
   `pii_warning`, and the file is kept until the employee either confirms (`pii_confirmed: true`; the text is then
   redacted before the LLM) or uploads an anonymized copy instead (`discard: true` deletes the file).
4. Findings land as **inferred** rows with `source: upload` and evidence `{file, kind, location, quote, turn}`:
   - exact values read by code (agent exports, spreadsheet baselines, the URLs a prototype calls), confidence 1.0;
   - the PII scan's own result for samples (SN1 yes, M1.2 details);
   - `llm.extract` on the parsed text, with the pack thresholds (below `confirm_min` is dropped).
   A confirmed answer is never overwritten by an upload.
5. The reply shows them on a **confirm card** (each item says where it came from: "From your deck, slide 3"); the
   answer goes through the normal `interview_card_answer`.
6. **Keep findings, not files:** the S3 object is deleted after extraction unless the pack sets `keep_files`.

Uploads use the same Bedrock model and region as the other interview calls (llm.py), and nothing else.
"""
from __future__ import annotations

import logging
import re
import time
import uuid
from typing import Any, Mapping

from agent import config
from backend.interview import gating, knowledge as kn, ledger as lg, llm, orchestrator as orch, pii_scan, planner
from backend.interview import tier as tiers
from backend.interview.parsers import ParseError, Parsed, Section, extension, image, parse, split_marked
from backend.interview.orchestrator import InterviewError

log = logging.getLogger(__name__)

PREFIX = "uploads/interview"
PRESIGN_EXPIRES_S = 900
SOURCE = "upload"
PII_CONFIDENCE = 0.9

DEFAULTS: dict[str, Any] = {
    "allowed_types": ["pdf", "docx", "pptx", "xlsx", "csv", "txt", "png", "jpg", "jpeg", "webp", "html", "htm",
                      "json", "zip"],
    "max_mb": 10,
    "keep_files": False,
    "retention_days": 30,
    "max_pages": 20,
    "max_chars": 12_000,
    "max_rows": 200,
    "confirm_max_items": 8,
    "pii": {"min_score": pii_scan.DEFAULT_MIN_SCORE, "ignore": list(pii_scan.DEFAULT_IGNORE)},
}

# Evidence wording: "From your deck, slide 3".
KIND_LABELS = {
    "deck": ("your deck", "המצגת שלך"),
    "document": ("your document", "המסמך שלך"),
    "spreadsheet": ("your spreadsheet", "הגיליון שלך"),
    "screenshot": ("your screenshot", "צילום המסך שלך"),
    "prototype": ("your prototype", "אב הטיפוס שלך"),
    "copilot_studio": ("your Copilot Studio export", "הייצוא מ-Copilot Studio"),
    "power_automate": ("your Power Automate flow", "התהליך מ-Power Automate"),
    "n8n": ("your n8n workflow", "ה-workflow מ-n8n"),
    "text": ("your file", "הקובץ שלך"),
}
_PLAIN_LOCATIONS = {"the export", "the text", "the page", "the sheet", "the screenshot"}
_HE_LOCATION = ((re.compile(r"^slide (\d+)"), r"שקף \1"), (re.compile(r"^page (\d+)"), r"עמוד \1"),
                (re.compile(r"^section "), "הפרק "))

WARNINGS = {
    "found": ("This file seems to contain {found}. Please upload an anonymized example instead: fake names and "
              "numbers are fine. If these details are made up, you can continue.",
              "נראה שהקובץ מכיל {found}. עדיף להעלות דוגמה אנונימית: שמות ומספרים בדויים זה מצוין. "
              "אם הפרטים בדויים, אפשר להמשיך."),
    "image": ("I can't check a picture for personal details before reading it. Please make sure no names, ID "
              "numbers or other personal details are visible.",
              "אני לא יכול לבדוק תמונה לפני שאני קורא אותה. ודא/י שלא רואים בה שמות, מספרי זהות או פרטים אישיים אחרים."),
    "unchecked": ("I couldn't check this file for personal details right now. Please make sure it's an "
                  "anonymized example before you continue.",
                  "לא הצלחתי לבדוק עכשיו אם יש בקובץ פרטים אישיים. ודא/י שזו דוגמה אנונימית לפני שממשיכים."),
}


# ── Settings ─────────────────────────────────────────────────────────────────────────────────
def settings(pack: Any) -> dict:
    """The pack's `uploads` block over DEFAULTS, plus `approved_connectors` from the pack lookups."""
    raw = (getattr(pack, "raw", None) or {}).get("uploads") or {}
    cfg = {**DEFAULTS, **{k: v for k, v in raw.items() if v is not None or k == "retention_days"}}
    cfg["pii"] = {**DEFAULTS["pii"], **(raw.get("pii") or {})}
    cfg["allowed_types"] = [str(t).lower().lstrip(".") for t in cfg["allowed_types"]]
    cfg["approved_connectors"] = list((getattr(pack, "lookups", None) or {}).get("approved_connectors") or [])
    return cfg


def limits(cfg: Mapping) -> dict:
    types = list(cfg["allowed_types"])
    return {"allowed_types": types, "accept": ",".join(f".{t}" for t in types), "max_mb": cfg["max_mb"],
            "max_pages": cfg["max_pages"], "keep_files": bool(cfg["keep_files"])}


def _check_type(filename: str, cfg: Mapping) -> None:
    ext = extension(filename)
    if ext not in cfg["allowed_types"]:
        raise InterviewError(400, f"I can't take .{ext or '?'} files. These work: "
                                  f"{', '.join(cfg['allowed_types'])}.")


def _check_size(size: Any, cfg: Mapping) -> None:
    try:
        size = int(size or 0)
    except (TypeError, ValueError):
        raise InterviewError(400, "size must be a number of bytes.")
    if size > int(cfg["max_mb"]) * 1024 * 1024:
        raise InterviewError(413, f"The file is larger than {cfg['max_mb']} MB.")


def safe_filename(name: str) -> str:
    name = (name or "").replace("\\", "/").rsplit("/", 1)[-1]
    cleaned = "".join(c if c.isalnum() or c in "._- " else "_" for c in name).strip()
    return cleaned[:150] or "upload"


# ── S3 ───────────────────────────────────────────────────────────────────────────────────────
_s3_cache = None


def _s3():
    global _s3_cache
    if _s3_cache is None:
        import boto3
        from botocore.config import Config

        # SigV4 on the regional endpoint: the browser PUTs to the presigned URL (see
        # backend.lambda_handler._s3_client for why the SigV2 default 403s).
        _s3_cache = boto3.client(
            "s3", region_name=config.REGION,
            endpoint_url=f"https://s3.{config.REGION}.amazonaws.com",
            config=Config(signature_version="s3v4", s3={"addressing_style": "virtual"}),
        )
    return _s3_cache


def _bucket() -> str:
    if not config.UPLOADS_BUCKET:
        raise InterviewError(503, "Uploads aren't set up yet. Please describe it in the chat instead.")
    return config.UPLOADS_BUCKET


def _own_key(iid: str, s3_key: Any) -> str:
    key = str(s3_key or "").strip()
    if not key.startswith(f"{PREFIX}/{iid}/") or ".." in key or key.endswith("/"):
        raise InterviewError(400, "That upload doesn't belong to this request.")
    return key


def _read(bucket: str, key: str, cfg: Mapping) -> bytes:
    try:
        head = _s3().head_object(Bucket=bucket, Key=key)
    except Exception:
        # 400, not 404: the client reads 404 as "this initiative doesn't exist".
        raise InterviewError(400, "The upload didn't arrive. Please try again.")
    if int(head.get("ContentLength") or 0) > int(cfg["max_mb"]) * 1024 * 1024:
        raise InterviewError(413, f"The file is larger than {cfg['max_mb']} MB.")
    return _s3().get_object(Bucket=bucket, Key=key)["Body"].read()


def _delete(bucket: str, key: str) -> None:
    try:
        _s3().delete_object(Bucket=bucket, Key=key)
    except Exception as exc:  # the retention lifecycle rule is the backstop
        log.warning("interview uploads: could not delete s3://%s/%s: %s", bucket, key, exc)


# ── Evidence labels ──────────────────────────────────────────────────────────────────────────
def kind_label(kind: str, language: str = "en") -> str:
    en, he = KIND_LABELS.get(kind, KIND_LABELS["text"])
    return he if language == "he" else en


def evidence_label(evidence: Mapping | None, language: str = "en") -> str | None:
    """"From your deck, slide 3" for a row that came from an upload; None otherwise."""
    if not evidence or not evidence.get("file"):
        return None
    where = str(evidence.get("location") or "")
    if language == "he":
        for pattern, repl in _HE_LOCATION:
            where = pattern.sub(repl, where)
        head = f"מתוך {kind_label(evidence.get('kind') or 'text', 'he')}"
    else:
        head = f"From {kind_label(evidence.get('kind') or 'text')}"
    return head if not where or where in _PLAIN_LOCATIONS else f"{head}, {where}"


def annotate_summary(summary: list[dict], ledger: Mapping, language: str = "en") -> list[dict]:
    """Add `evidence` to summary items whose row is still an unconfirmed upload finding."""
    for section in summary:
        for item in section.get("items") or []:
            row = ledger.get(item.get("question_id")) or {}
            if row.get("source") == SOURCE and gating.row_status(row) in (gating.INFERRED, gating.NEEDS_CONFIRMATION):
                label = evidence_label(row.get("evidence"), language)
                if label:
                    item["evidence"] = label
    return summary


# ── Public API ───────────────────────────────────────────────────────────────────────────────
def upload_url(claims: Mapping, iid: str, filename: str | None = None, size: Any = 0) -> dict:
    meta, _k, pack = orch._load(claims, iid)
    orch._require_draft(meta)
    cfg = settings(pack)
    out = {"initiative_id": iid, "limits": limits(cfg)}
    if not filename:
        return out
    name = safe_filename(filename)
    _check_type(name, cfg)
    _check_size(size, cfg)
    key = f"{PREFIX}/{iid}/{uuid.uuid4().hex}/{name}"
    url = _s3().generate_presigned_url("put_object", Params={"Bucket": _bucket(), "Key": key},
                                       ExpiresIn=PRESIGN_EXPIRES_S)
    return {**out, "upload_url": url, "s3_key": key}


def upload_done(claims: Mapping, iid: str, s3_key: str, *, pii_confirmed: bool = False, discard: bool = False,
                client_turn_id: str | None = None) -> dict:
    meta, k, pack = orch._load(claims, iid)
    if orch._is_repeat(iid, client_turn_id):
        return orch._current(iid, meta, k, pack)
    orch._require_draft(meta)
    key = _own_key(iid, s3_key)
    bucket = _bucket()
    if discard:
        _delete(bucket, key)
        return orch._current(iid, meta, k, pack)
    cfg = settings(pack)
    filename = key.rsplit("/", 1)[-1]
    _check_type(filename, cfg)
    started = time.monotonic()
    language = meta.get("language") or "en"
    waiting = False
    try:
        data = _read(bucket, key, cfg)
        try:
            parsed = parse(filename, data, cfg)
        except ParseError as exc:
            raise InterviewError(400, str(exc))
        text = parsed.text(int(cfg["max_chars"]))
        pii = pii_scan.scan(text, cfg["pii"]) if text.strip() else pii_scan.PiiResult()
        warning = pii_warning(parsed, pii, language)
        if warning and not pii_confirmed:
            waiting = True    # keep the file until the employee confirms or discards it
            log.info("interview uploads: %s held for a PII confirmation (%s)", key, warning["reason"])
            return {"initiative_id": iid, "pii_warning": {**warning, "s3_key": key, "filename": filename}}
        return _ingest(iid, meta, k, pack, cfg, parsed, text, pii, filename, client_turn_id, started, language)
    finally:
        if not waiting and not cfg["keep_files"]:
            _delete(bucket, key)


def pii_warning(parsed: Parsed, pii: pii_scan.PiiResult, language: str = "en") -> dict | None:
    if parsed.image is not None:
        reason, found = "image", []
    elif pii.found:
        reason, found = "found", pii.plain()
    elif not pii.scanned:
        reason, found = "unchecked", []
    else:
        return None
    en, he = WARNINGS[reason]
    joiner = " ו" if language == "he" else " and "
    found_text = ", ".join(found[:-1]) + joiner + found[-1] if len(found) > 1 else (found[0] if found else "")
    message = (he if language == "he" else en).format(found=found_text)
    return {"reason": reason, "found": found, "message": message}


# ── Ingest ───────────────────────────────────────────────────────────────────────────────────
def _row(qid: str, value: Any, status: str, confidence: float, evidence: dict) -> dict:
    return {"question_id": qid, "value": value, "status": status, "source": SOURCE,
            "confidence": round(float(confidence), 3), "evidence": evidence}


def locate(quote: str, sections: list[Section]) -> str:
    """The section a quote came from ("slide 3"), or the first section."""
    if quote:
        for s in sections:
            if llm.quote_in_text(quote, s.text):
                return s.location
    return sections[0].location if sections else ""


def exact_rows(parsed: Parsed, base: dict) -> list[dict]:
    rows = []
    for f in parsed.findings:
        rows.append(_row(f.question_id, f.value, gating.INFERRED, f.confidence,
                         {**base, "location": f.location, "quote": str(f.quote)[:200]}))
    return rows


def pii_rows(parsed: Parsed, pii: pii_scan.PiiResult, base: dict) -> list[dict]:
    """A sample with personal details says the real data has them (SN1, M1.2). A name or e-mail alone in a deck
    is likely the author's, so for documents only the strong kinds (ID numbers, phone numbers…) count."""
    if not pii.found or not (parsed.kind == "spreadsheet" or pii.strong()):
        return []
    evidence = {**base, "location": "the personal-details scan", "quote": ", ".join(pii.plain())}
    rows = [_row("SN1", "yes", gating.INFERRED, PII_CONFIDENCE, evidence)]
    details = pii.details()
    if details:
        rows.append(_row("M1.2", details, gating.INFERRED, PII_CONFIDENCE, evidence))
    return rows


def llm_rows(k: Any, pack: Any, ledger: Mapping, text: str, sections: list[Section], skip: set[str],
             base: dict) -> list[dict]:
    """llm.extract on the parsed (and, when needed, redacted) text; the pack thresholds set the status."""
    current = tiers.compute_tier(k, pack, ledger)
    applicable = orch._applicable(k, pack, ledger, current.tier)
    open_ids = [q for q in k.questions
                if q in applicable and q not in skip and gating.row_status(ledger.get(q)) != gating.CONFIRMED]
    extracted = llm.extract(k, planner.state_summary(k, pack, ledger, current), [], text, open_ids,
                            asked_question_ids=[])
    rows = []
    for u in extracted:
        qid, value = u["question_id"], u["value"]
        if qid in skip or value == llm.UNSURE:
            continue                       # a document that doesn't say is not "not sure"
        status = orch._status_for(qid, value, float(u.get("confidence") or 0), set(), pack.confidence)
        if status is None:
            continue
        quote = u.get("quote") or ""
        rows.append(_row(qid, value, status, float(u.get("confidence") or 0),
                         {**base, "location": locate(quote, sections), "quote": quote[:200]}))
    return rows


def _gate(iid: str, k: Any, pack: Any, ledger: dict) -> tuple[dict, Any]:
    """Steps 3-4 without the planner: close / reopen modules for the new answers and store the tier on META.
    (The planner's finish step would route leftovers; the confirm card comes first.)"""
    result = tiers.compute_tier(k, pack, ledger)
    ctx = gating.make_ctx(ledger, result.tier, pack)
    rows = [{"question_id": q, "status": gating.NOT_APPLICABLE} for q in gating.not_applicable_rows(k, ledger, ctx)]
    rows += orch._reopened(k, ledger, ctx)
    if rows:
        ledger = orch._write(iid, ledger, rows)
        result = tiers.compute_tier(k, pack, ledger)
    route = result.route or {}
    lg.update_meta(iid, tier=result.tier, tier_provisional=result.provisional,
                   route=route.get("id") or route.get("route"))
    return ledger, result


def _ingest(iid: str, meta: Mapping, k: Any, pack: Any, cfg: Mapping, parsed: Parsed, text: str,
            pii: pii_scan.PiiResult, filename: str, client_turn_id: str | None, started: float,
            language: str) -> dict:
    turn_no = lg.append_turn(iid, "user", f"📎 {filename}", client_turn_id=client_turn_id)
    ledger = lg.get_ledger(iid)
    base = {"file": filename, "kind": parsed.kind, "turn": turn_no, "upload": True}
    notes = list(parsed.notes)

    rows = exact_rows(parsed, base) + pii_rows(parsed, pii, base)
    if parsed.image is not None:
        description = image.describe(*parsed.image)
        if description:
            text = f"[[the screenshot]]\n{description}"
        else:
            notes.append("I couldn't read the picture this time.")
    elif text.strip() and (pii.found or not pii.scanned):
        text, _ = pii_scan.redact(text, cfg["pii"])
        notes.append("I hid the personal details before reading it.")
    if text.strip():
        taken = {r["question_id"] for r in rows}
        rows += llm_rows(k, pack, ledger, text, split_marked(text), taken, base)
    rows = [r for r in rows if gating.row_status(ledger.get(r["question_id"])) != gating.CONFIRMED]
    ledger = orch._write(iid, ledger, rows)
    ledger, result = _gate(iid, k, pack, ledger)

    applicable = orch._applicable(k, pack, ledger, result.tier)
    shown = [q for q in dict.fromkeys(r["question_id"] for r in rows)
             if q in applicable and (ledger.get(q) or {}).get("source") == SOURCE
             and gating.row_status(ledger.get(q)) in (gating.INFERRED, gating.NEEDS_CONFIRMATION)]
    shown = shown[:int(cfg["confirm_max_items"])]
    fields: dict[str, Any] = {}
    title = orch._title(ledger)
    if title and title != meta.get("title"):
        fields["title"] = title
    if not shown:
        return _nothing_found(iid, meta, k, pack, ledger, parsed, filename, notes, language, started, fields)

    card = confirm_card(k, pack, shown, ledger, parsed.kind, language)
    reply = found_reply(parsed.kind, filename, len(shown), notes, language)
    lg.append_turn(iid, "agent", reply, card=card)
    lg.update_meta(iid, last_asked=shown, **fields)
    response = orch._respond(iid, k, pack, ledger, result, reply, card, meta=meta, lang=language)
    annotate_summary(response["summary"], ledger, language)
    return response


def confirm_card(k: Any, pack: Any, qids: list[str], ledger: Mapping, kind: str, language: str = "en") -> dict:
    card = planner.build_confirm(k, pack, qids, ledger, lang=language)
    card["card_id"] = "confirm:upload:" + "+".join(qids)
    where = kind_label(kind, language)
    card["title"] = (f"הנה מה שמצאתי ב{where}. זה נכון?" if language == "he"
                     else f"Here's what I found in {where}. Is this right?")
    for item in card["items"]:
        label = evidence_label((ledger.get(item["question_id"]) or {}).get("evidence"), language)
        if label:
            item["evidence"] = label
    return card


def found_reply(kind: str, filename: str, count: int, notes: list[str], language: str = "en") -> str:
    if language == "he":
        lead = f"תודה, קראתי את {kind_label(kind, 'he')} ({filename})."
        ask = f"מצאתי {count} פרטים. בדוק/י אותם למטה ותקן/י מה שלא מדויק."
    else:
        lead = f"Thanks, I read {kind_label(kind)} ({filename})."
        ask = (f"I found {count} thing{'s' if count != 1 else ''}. Please check "
               f"{'them' if count != 1 else 'it'} below and fix anything that's off.")
    return " ".join([lead, *notes, ask])


def _nothing_found(iid: str, meta: Mapping, k: Any, pack: Any, ledger: dict, parsed: Parsed, filename: str,
                   notes: list[str], language: str, started: float, fields: dict) -> dict:
    """No new findings: say so, then carry on with the planner's next move (as a normal turn would)."""
    message = f"(The employee uploaded {filename}; nothing new was found in it.)"
    ledger, result, move, routed_now = orch._settle(iid, k, pack, ledger, lang=language, budget=meta.get("budget"),
                                                    checked=meta.get("checked") or (),
                                                    override=meta.get("tier_override"))
    move.card = planner.localize_card(move.card, k, pack, ledger, language) if language != "en" else move.card
    if move.kind == "finish":
        return orch._finish(iid, dict(meta), k, pack, ledger, result, move, message=message, language=language,
                            started=started, routed_now=routed_now)
    lead = (f"קראתי את {kind_label(parsed.kind, 'he')} ({filename}), אבל לא מצאתי בו משהו חדש."
            if language == "he" else f"I read {kind_label(parsed.kind)} ({filename}) but found nothing new in it.")
    summary = planner.state_summary(k, pack, ledger, result)
    reply = " ".join([lead, *notes, orch._reply(k, move, summary, message, language, started, routed_now=routed_now)])
    lg.append_turn(iid, "agent", reply, card=move.card)
    lg.update_meta(iid, last_asked=list(move.question_ids), **fields)
    return orch._respond(iid, k, pack, ledger, result, reply, move.card, meta=meta, lang=language)
