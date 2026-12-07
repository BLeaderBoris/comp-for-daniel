"""AI Initiative Interview: the Router. "Not sure" answers go to whoever knows, and their answers flow back.

    after_submit(iid, meta, k, pack, ledger)    on submit: stamp META, send one-question requests for routed rows
    dispatch(iid, meta, k, pack, ledger)         create a request per routed row that has none yet
    new_link(iid, request_id) -> str             a fresh link for an open request (the old one stops working)
    owner_view(token) -> dict                    what the owner's answer page shows (public, token-protected)
    owner_answer(token, value, comment) -> dict  write the answer, re-tier, tell the employee
    list_requests(iid) -> list[dict]             for the reviewer console (no token hashes)
    request_signoff(iid, meta, pack, approver)    a specialist's sign-off link (kind "signoff", no question)
    signoff_answer(token, outcome, ...) -> dict   the specialist approves, approves with conditions, or rejects

A request is one item in the initiative's partition (sk="REQ#<request_id>"):
    {request_id, initiative_id, question_id, owner_role, owner_email, token_hash, expires, ttl, status, ...}
A specialist sign-off (signoff.py) is the same item with `kind: "signoff"` and `approver` instead of a question.
status: open | answered | superseded. The link carries `<initiative_id>.<request_id>.<secret>`; only sha256(secret)
is stored, so the table never holds a usable link.

POC: email is off. A reviewer copies the owner's link from the review console (`new_link`, which rotates the secret)
and sends it by hand. If INTERVIEW_SENDER_EMAIL is set and the pack has `lookups.owners: {it: "it@corp", ...}`, the
link is also emailed (see notify.py). Rows routed to the AI champion get no request: the champion sees them in the
review console.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping

from boto3.dynamodb.conditions import Key

from agent import config
from backend.interview import (assessment, gating, knowledge as kn, ledger as lg, llm, notify, planner, profile,
                               risk, signoff)

log = logging.getLogger(__name__)

REQ_PREFIX = "REQ#"
SIGNOFF = "signoff"
OPEN, ANSWERED, SUPERSEDED = "open", "answered", "superseded"
KEEP_AFTER_EXPIRY_DAYS = 90       # DynamoDB TTL deletes the request item this long after it expires
COMMENT_MAX = 1000
_TOKEN = re.compile(r"^(AIN-\d{4}-[A-Z2-7]{6})\.([a-z0-9]{8,32})\.([A-Za-z0-9_-]{20,128})$")


class RequestError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


# ── Owners ───────────────────────────────────────────────────────────────────────────────────
def owner_email(pack: Any, role: str | None) -> str | None:
    """The address for a route owner role from the pack's static map, or None."""
    if not role or role == planner.DEFAULT_OWNER:
        return None
    owners = (pack.lookups or {}).get("owners") or {}
    email = owners.get(role) if isinstance(owners, Mapping) else None
    return email.strip() if isinstance(email, str) and "@" in email else None


# ── Tokens ───────────────────────────────────────────────────────────────────────────────────
def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def _now_dt() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_iso(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def _key(iid: str, rid: str) -> dict:
    return {"initiative_id": iid, "sk": f"{REQ_PREFIX}{rid}"}


def create_request(iid: str, qid: str | None, role: str, email: str | None, **extra: Any) -> tuple[dict, str]:
    """Store a new open request. Returns (item, token)."""
    rid = secrets.token_hex(6)
    secret = secrets.token_urlsafe(32)
    now = _now_dt()
    expires = now + timedelta(days=config.INTERVIEW_REQUEST_DAYS)
    item = {
        **_key(iid, rid),
        "request_id": rid,
        "question_id": qid,
        "owner_role": role,
        "owner_email": email,
        "token_hash": _hash(secret),
        "status": OPEN,
        "created_at": _iso(now),
        "expires": _iso(expires),
        "ttl": int((expires + timedelta(days=KEEP_AFTER_EXPIRY_DAYS)).timestamp()),
        **extra,
    }
    lg._table().put_item(Item=lg._to_ddb(item))
    return item, f"{iid}.{rid}.{secret}"


def new_link(iid: str, rid: str) -> str:
    """Rotate the secret of an open request and return its token (the link's last part). The previous link stops
    working, so a link copied twice is never valid twice."""
    item = lg._table().get_item(Key=_key(iid, rid)).get("Item")
    if item is None:
        raise RequestError(404, "Request not found.")
    req = lg._from_ddb(item)
    if req.get("status") != OPEN:
        raise RequestError(409, "This question was already answered.")
    if _parse_iso(req["expires"]) <= _now_dt():
        raise RequestError(410, "This request has expired.")
    secret = secrets.token_urlsafe(32)
    lg._table().update_item(Key=_key(iid, rid), UpdateExpression="SET #h = :h",
                            ExpressionAttributeNames={"#h": "token_hash"},
                            ExpressionAttributeValues={":h": _hash(secret)})
    return f"{iid}.{rid}.{secret}"


def _close(iid: str, rid: str, status: str) -> None:
    lg._table().update_item(Key=_key(iid, rid), UpdateExpression="SET #s = :s, #a = :a",
                            ExpressionAttributeNames={"#s": "status", "#a": "answered_at"},
                            ExpressionAttributeValues={":s": status, ":a": lg._now()})


def _resolve(token: Any) -> tuple[dict, dict]:
    """(request, META) for a valid, open, unexpired token. Raises RequestError otherwise."""
    m = _TOKEN.match(str(token or ""))
    if not m:
        raise RequestError(403, "This link is not valid.")
    iid, rid, secret = m.groups()
    item = lg._table().get_item(Key=_key(iid, rid)).get("Item")
    if item is None or not hmac.compare_digest(str(item.get("token_hash") or ""), _hash(secret)):
        raise RequestError(403, "This link is not valid.")
    req = lg._from_ddb(item)
    if req.get("status") != OPEN:
        raise RequestError(409, "This question was already answered. Thank you!")
    if _parse_iso(req["expires"]) <= _now_dt():
        raise RequestError(410, "This link has expired. Ask the AI team for a new one.")
    meta = lg.get_meta(iid)
    if meta is None:
        raise RequestError(404, "This request no longer exists.")
    return req, meta


def list_requests(iid: str) -> list[dict]:
    items = lg._query_all(KeyConditionExpression=Key("initiative_id").eq(iid) & Key("sk").begins_with(REQ_PREFIX))
    out = []
    for item in items:
        req = lg._from_ddb(item)
        for hidden in ("token_hash", "initiative_id", "sk", "ttl"):
            req.pop(hidden, None)
        out.append(req)
    return sorted(out, key=lambda r: r.get("created_at") or "")


# ── Dispatch ─────────────────────────────────────────────────────────────────────────────────
def dispatch(iid: str, meta: Mapping, k: Any, pack: Any, ledger: dict) -> list[dict]:
    """One request per routed row with a reachable owner and no request yet. Returns the new requests."""
    created, marks = [], []
    title = meta.get("title") or "Untitled idea"
    employee = meta.get("owner_name") or meta.get("owner_email") or "An employee"
    for qid, q in k.questions.items():
        row = ledger.get(qid) or {}
        if gating.row_status(row) != gating.ROUTED or row.get("request_id"):
            continue
        role = row.get("routed_to") or q.route_owner
        if not role or role == planner.DEFAULT_OWNER:
            continue
        email = owner_email(pack, role)
        item, token = create_request(iid, qid, role, email)
        sent = bool(email) and notify.owner_request(email, employee=employee, title=title, question=q.plain,
                                                    why=q.why, token=token, expires=item["expires"])
        if sent:
            lg._table().update_item(
                Key=_key(iid, item["request_id"]), UpdateExpression="SET #e = :t",
                ExpressionAttributeNames={"#e": "emailed"}, ExpressionAttributeValues={":t": True})
        created.append({**item, "emailed": sent})
        marks.append({"question_id": qid, "request_id": item["request_id"]})
    if marks:
        lg.upsert_rows(iid, marks, ledger=ledger)
    return created


def after_submit(iid: str, meta: Mapping, k: Any, pack: Any, ledger: dict) -> None:
    """Called once the orchestrator stored a finished initiative. Never raises."""
    try:
        meta = lg.get_meta(iid) or meta
        dept = gating.row_value(ledger.get("ID3"))
        fields = {"submitted_at": lg._now(),
                  "history": assessment.history_with(meta, "submitted", {"sub": meta.get("owner_sub"),
                                                                         "name": meta.get("owner_name")},
                                                     status=meta.get("status"), tier=meta.get("tier"))}
        if isinstance(dept, str) and dept.strip():
            fields["department"] = dept.strip()
        lg.update_meta(iid, **fields)
        if meta.get("status") != "out_of_scope":
            dispatch(iid, meta, k, pack, ledger)
    except Exception:
        log.exception("interview: routing after submit failed for %s", iid)


# ── The owner's page ─────────────────────────────────────────────────────────────────────────
def _question_spec(q: Any) -> dict:
    return {
        "label": profile.label_of(kn.load_knowledge(), q.id),
        "text": q.plain,
        "why": q.why,
        "answer_type": q.answer_type,
        "multi": q.answer_type == "many",
        "options": [{"value": o["value"], "label": o["label"]} for o in (q.options or [])],
    }


def owner_view(token: Any) -> dict:
    req, meta = _resolve(token)
    if req.get("kind") == SIGNOFF:
        return _signoff_view(req, meta)
    k = kn.load_knowledge()
    q = k.questions[req["question_id"]]
    return {
        "initiative_title": meta.get("title") or "Untitled idea",
        "employee": meta.get("owner_name") or meta.get("owner_email") or "",
        "owner": profile._owner_text(req.get("owner_role")),
        "question": _question_spec(q),
        "expires": req["expires"],
    }


def owner_answer(token: Any, value: Any, comment: Any = None) -> dict:
    """Write the owner's answer (`other_person`, confirmed), re-tier, record it and tell the employee."""
    req, meta = _resolve(token)
    if req.get("kind") == SIGNOFF:
        raise RequestError(400, "This link asks for a sign-off, not an answer.")
    iid, qid = req["initiative_id"], req["question_id"]
    k = kn.load_knowledge()
    pack = kn.load_pack(meta.get("policy_pack") or "default")
    q = k.questions[qid]
    owner_text = profile._owner_text(req["owner_role"])
    coerced = llm.coerce_value(q, value)
    if coerced is None:
        raise RequestError(400, "Please pick or type an answer.")
    comment = str(comment or "").strip()[:COMMENT_MAX]
    unsure = coerced == llm.UNSURE

    ledger = lg.get_ledger(iid)
    if gating.row_status(ledger.get(qid)) == gating.CONFIRMED:
        # The employee (or a card) settled it after the request went out: close the request, change nothing.
        lg._table().update_item(
            Key=_key(iid, req["request_id"]), UpdateExpression="SET #s = :s, #a = :a",
            ExpressionAttributeNames={"#s": "status", "#a": "answered_at"},
            ExpressionAttributeValues={":s": SUPERSEDED, ":a": lg._now()})
        raise RequestError(409, "Someone already answered this question. Thank you anyway!")
    row = {"question_id": qid, "value": "unsure" if unsure else coerced,
           "status": gating.UNSURE if unsure else gating.CONFIRMED, "source": "other_person", "confidence": 1.0,
           "evidence": {"request_id": req["request_id"], "by": req.get("owner_email") or owner_text,
                        "role": req["owner_role"],
                        "quote": comment},
           "routed_to": req["owner_role"], "note": "owner not sure" if unsure else None}
    ledger = {**ledger, **lg.upsert_rows(iid, [row], ledger=ledger)}
    now = lg._now()
    lg._table().update_item(
        Key=_key(iid, req["request_id"]),
        UpdateExpression="SET #s = :s, #a = :a, #v = :v, #c = :c",
        ExpressionAttributeNames={"#s": "status", "#a": "answered_at", "#v": "answer", "#c": "comment"},
        ExpressionAttributeValues=lg._to_ddb({":s": ANSWERED, ":a": now, ":v": row["value"], ":c": comment}),
    )

    owner = profile._owner_text(req["owner_role"])
    label = profile.label_of(k, qid)
    shown = "not sure" if unsure else planner.display_value(q, coerced)
    by = {"email": req.get("owner_email"), "role": req["owner_role"], "name": owner}
    fields: dict = {"history": assessment.history_with(meta, "owner_answer", by, question_id=qid, value=row["value"],
                                                       request_id=req["request_id"])}
    tier_line = ""
    if meta.get("status") != "draft":
        before = meta.get("tier")
        ledger, more = assessment.recompute(iid, meta, k, pack, ledger)
        fields.update(more)
        after = more.get("tier")
        if meta.get("phase") == 1:
            pass                       # phase 1 (the idea) never shows the employee a review level
        elif after and before and after != before:
            tier_line = f"Your request now needs review level {after} of 3 (it was {before})."
        elif after:
            tier_line = f"The review level stays {after} of 3."
    lg.update_meta(iid, **fields)
    lg.append_turn(iid, "agent", f"{owner[:1].upper()}{owner[1:]} answered: {label}: {shown}.")
    notify.owner_answered(meta.get("owner_email"), iid=iid, title=meta.get("title") or "your request", owner=owner,
                          label=label, value=shown, tier_line=tier_line)
    return {"ok": True, "message": "Thank you! Your answer was saved."}


# ── Specialist sign-offs (signoff.py) ────────────────────────────────────────────────────────
def request_signoff(iid: str, meta: Mapping, pack: Any, approver: str, *, title: str,
                    requester: str) -> tuple[dict, str]:
    """A new sign-off link for a specialist. An open one for the same specialist is superseded (one live link each).
    Emailed when the pack's `lookups.owners` has an address for the specialist. Returns (item, token)."""
    old = signoff.state(meta, approver).get("request_id")
    if old:
        item = lg._table().get_item(Key=_key(iid, old)).get("Item")
        if item is not None and lg._from_ddb(item).get("status") == OPEN:
            _close(iid, old, SUPERSEDED)
    email = owner_email(pack, approver)
    item, token = create_request(iid, None, approver, email, kind=SIGNOFF, approver=approver)
    sent = bool(email) and notify.signoff_request(email, title=title, requester=requester,
                                                  specialist=signoff.label(pack, approver), token=token,
                                                  expires=item["expires"])
    if sent:
        lg._table().update_item(Key=_key(iid, item["request_id"]), UpdateExpression="SET #e = :t",
                                ExpressionAttributeNames={"#e": "emailed"}, ExpressionAttributeValues={":t": True})
    return {**item, "emailed": sent}, token


def _signoff_view(req: Mapping, meta: Mapping) -> dict:
    """What the specialist reads before signing off: who asks, the risk level and its requirements, the answers."""
    from backend.interview import tier as tiers
    k = kn.load_knowledge()
    pack = kn.load_pack(meta.get("policy_pack") or "default")
    planner.use_phase(meta.get("phase"))
    ledger = lg.get_ledger(req["initiative_id"])
    level = risk.localize(k, pack, tiers.compute_tier(k, pack, ledger).risk, "en")
    review = meta.get("review") or {}
    approver = req["owner_role"]
    return {
        "kind": SIGNOFF,
        "initiative_title": meta.get("title") or "Untitled idea",
        "employee": meta.get("owner_name") or meta.get("owner_email") or "",
        "department": meta.get("department"),
        "specialist": signoff.label(pack, approver),
        "requested_by": (signoff.state(meta, approver).get("requested_by") or {}).get("name"),
        "tier": meta.get("tier"),
        "risk": level,
        "decision": ({"status": review.get("status"), "conditions": list(review.get("conditions") or []),
                      "scope": review.get("scope")} if review else None),
        "sections": profile.summary_sections(k, ledger),
        "expires": req["expires"],
    }


def signoff_answer(token: Any, outcome: Any, note: Any = None, conditions: Any = None, name: Any = None) -> dict:
    """The specialist's outcome through the link: approved, conditional (with conditions) or rejected (with a reason)."""
    req, meta = _resolve(token)
    if req.get("kind") != SIGNOFF:
        raise RequestError(400, "This link asks a question, not for a sign-off.")
    if outcome not in signoff.OUTCOMES:
        raise RequestError(400, f"outcome must be one of {', '.join(signoff.OUTCOMES)}.")
    iid, approver = req["initiative_id"], req["owner_role"]
    if signoff.state(meta, approver).get("request_id") != req["request_id"]:
        _close(iid, req["request_id"], SUPERSEDED)
        raise RequestError(409, "A newer sign-off request replaced this one.")
    note = str(note or "").strip()[:COMMENT_MAX] or None
    conds = signoff.conditions(conditions)
    if outcome == signoff.CONDITIONAL and not conds:
        raise RequestError(400, "Add at least one condition.")
    if outcome == signoff.REJECTED and not note:
        raise RequestError(400, "Say why it can't be signed off.")
    pack = kn.load_pack(meta.get("policy_pack") or "default")
    name = str(name or "").strip()[:200]
    by = {"name": name or signoff.label(pack, approver), "email": req.get("owner_email"), "role": approver}
    signoff.apply(iid, meta, pack, approver, outcome, by=by, via="link", note=note, conditions=conds)
    lg._table().update_item(
        Key=_key(iid, req["request_id"]), UpdateExpression="SET #s = :s, #a = :a, #v = :v, #c = :c",
        ExpressionAttributeNames={"#s": "status", "#a": "answered_at", "#v": "answer", "#c": "comment"},
        ExpressionAttributeValues=lg._to_ddb({":s": ANSWERED, ":a": lg._now(), ":v": outcome, ":c": note or ""}))
    return {"ok": True, "message": "Thank you! Your sign-off was recorded."}


def close_open(iid: str, rid: str) -> None:
    """Retire an open request whose outcome was recorded another way (the CoE recorded the sign-off)."""
    item = lg._table().get_item(Key=_key(iid, rid)).get("Item")
    if item is not None and lg._from_ddb(item).get("status") == OPEN:
        _close(iid, rid, SUPERSEDED)
