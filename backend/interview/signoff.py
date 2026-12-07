"""AI Initiative Interview: specialist sign-offs (governance policy sections 3 and 7, D.3, D.4, H.1).

Committee approval "does not replace the required security, privacy, architecture, procurement, licensing, budget or
legal approvals". The risk level (risk.py) names the mandatory specialists (L7: IT Apps and the system owner; L5: IT
Apps and IT Security...); the AI CoE may involve others (Privacy, Legal, Architecture, Procurement, SAM).

    specialists(pack) -> {id: {label, label_he}}   approvers with `signoff: true` in the pack's risk_levels.approvers
    required(meta, pack) -> [id]                   the mandatory ones, from META `risk` (as submitted / recomputed)
    listed(meta, pack) -> [id]                     required + the ones the CoE added
    pending(meta, pack) -> [id]                    listed, not signed off yet (rejected ones count as pending)
    view(meta, pack, lang) -> [dict]               for the review console
    apply(iid, meta, approver, outcome, ...)       store an outcome; an approval waiting only for sign-offs becomes final

META `signoffs`: {approver: {status, added?, request_id?, requested_at?, requested_by?, outcome fields...}}
status: requested | approved | conditional | rejected (absent: not requested yet).

The specialist answers through a link, like a question owner (router.py, a REQ# item with `kind: "signoff"`), or the
CoE records an outcome it received elsewhere (ServiceNow, email). An approval given while sign-offs are open is stored
as `conditional` with `review.pending_signoffs`; once the last one is in, it becomes `approved` (unless the reviewer
or a specialist set conditions). Building waits for every sign-off.
"""
from __future__ import annotations

from typing import Any, Mapping

from backend.interview import assessment, i18n, ledger as lg, notify, risk

REQUESTED, APPROVED, CONDITIONAL, REJECTED = "requested", "approved", "conditional", "rejected"
OUTCOMES = (APPROVED, CONDITIONAL, REJECTED)
SIGNED = frozenset({APPROVED, CONDITIONAL})
# The review statuses a sign-off can still change (an approval waiting for sign-offs).
_APPROVED = frozenset({"approved", "conditional", "pilot_approved"})


def specialists(pack: Any) -> dict[str, dict]:
    cfg = risk.config(pack) or {}
    return {a: dict(v) for a, v in (cfg.get("approvers") or {}).items() if isinstance(v, Mapping) and v.get("signoff")}


def label(pack: Any, approver: str, lang: str = "en") -> str:
    spec = specialists(pack).get(approver) or {}
    return i18n.pick(spec, "label", lang) or spec.get("label") or approver


def required(meta: Mapping, pack: Any) -> list[str]:
    specs = specialists(pack)
    return [a for a in ((meta.get("risk") or {}).get("approvals") or []) if a in specs]


def listed(meta: Mapping, pack: Any) -> list[str]:
    specs = specialists(pack)
    added = [a for a, s in (meta.get("signoffs") or {}).items() if a in specs and (s or {}).get("added")]
    return list(dict.fromkeys(required(meta, pack) + added))


def state(meta: Mapping, approver: str) -> dict:
    return dict((meta.get("signoffs") or {}).get(approver) or {})


def pending(meta: Mapping, pack: Any) -> list[str]:
    return [a for a in listed(meta, pack) if state(meta, a).get("status") not in SIGNED]


def rejected(meta: Mapping, pack: Any) -> list[str]:
    return [a for a in listed(meta, pack) if state(meta, a).get("status") == REJECTED]


def view(meta: Mapping, pack: Any, lang: str = "en") -> list[dict]:
    need = set(required(meta, pack))
    out = []
    for a in listed(meta, pack):
        s = state(meta, a)
        out.append({
            "approver": a,
            "label": label(pack, a, lang),
            "required": a in need,
            "status": s.get("status") or "not_requested",
            "request_id": s.get("request_id"),
            "requested_at": s.get("requested_at"),
            "by": s.get("by"),
            "at": s.get("at"),
            "via": s.get("via"),
            "note": s.get("note"),
            "conditions": list(s.get("conditions") or []),
        })
    return out


def options(meta: Mapping, pack: Any, lang: str = "en") -> list[dict]:
    """Specialists the CoE can still add."""
    have = set(listed(meta, pack))
    return [{"approver": a, "label": label(pack, a, lang)} for a in specialists(pack) if a not in have]


def conditions(value: Any) -> list[str]:
    if isinstance(value, str):
        value = value.splitlines()
    if not isinstance(value, (list, tuple)):
        return []
    return [str(c).strip()[:1000] for c in value if str(c).strip()][:20]


def _with(meta: Mapping, approver: str, **fields: Any) -> dict:
    signoffs = {a: dict(s or {}) for a, s in (meta.get("signoffs") or {}).items()}
    signoffs[approver] = {**signoffs.get(approver, {}), **fields}
    return signoffs


def mark_requested(iid: str, meta: Mapping, approver: str, *, request_id: str | None, who: Mapping,
                   added: bool) -> dict:
    fields: dict = {"status": REQUESTED, "request_id": request_id, "requested_at": lg._now(), "requested_by": who,
                    "by": None, "at": None, "via": None, "note": None, "conditions": []}
    if added:
        fields["added"] = True
    return lg.update_meta(iid, signoffs=_with(meta, approver, **fields),
                          history=assessment.history_with(meta, "signoff_requested", who, approver=approver))


def add(iid: str, meta: Mapping, approver: str, who: Mapping) -> dict:
    return lg.update_meta(iid, signoffs=_with(meta, approver, added=True),
                          history=assessment.history_with(meta, "signoff_added", who, approver=approver))


def remove(iid: str, meta: Mapping, approver: str, who: Mapping) -> dict:
    signoffs = {a: s for a, s in (meta.get("signoffs") or {}).items() if a != approver}
    return lg.update_meta(iid, signoffs=signoffs,
                          history=assessment.history_with(meta, "signoff_removed", who, approver=approver))


def review_fields(meta: Mapping, pack: Any, review: Mapping) -> tuple[str, dict]:
    """(status, review) for an approval given now: `approve` with sign-offs still open is conditional until they are
    in. The list of open ones is kept on the review."""
    status = review["status"]
    open_ = pending(meta, pack)
    review = {**review, "pending_signoffs": open_}
    if status == "approved" and open_:
        status = CONDITIONAL
        review["status"] = status
    return status, review


def apply(iid: str, meta: Mapping, pack: Any, approver: str, outcome: str, *, by: Mapping, via: str,
          note: str | None, conditions: list[str]) -> dict:
    """Store a specialist's outcome and update an approval that waits for it. Returns the new META."""
    now = lg._now()
    signoffs = _with(meta, approver, status=outcome, by=dict(by), at=now, via=via, note=note,
                     conditions=conditions if outcome == CONDITIONAL else [])
    fields: dict = {"signoffs": signoffs}
    after = {**meta, "signoffs": signoffs}
    review = dict(meta.get("review") or {})
    status = meta.get("status")
    became = None
    if review and status in _APPROVED and review.get("status") in _APPROVED:
        name = label(pack, approver)
        if outcome == CONDITIONAL and conditions:
            review["conditions"] = list(review.get("conditions") or []) + [f"{name}: {c}" for c in conditions]
            if status == "approved":
                status = review["status"] = CONDITIONAL
        review["pending_signoffs"] = pending(after, pack)
        if (not review["pending_signoffs"] and review.get("decision") == "approve" and status == CONDITIONAL
                and not review.get("conditions")):
            status = review["status"] = "approved"
            became = "approved"
        fields["review"] = review
        fields["status"] = status
    fields["history"] = assessment.history_with(meta, "signoff", by, approver=approver, outcome=outcome, via=via,
                                                note=note, conditions=conditions or None)
    meta = lg.update_meta(iid, **fields)
    title = meta.get("title") or "your request"
    if became:
        notify.decision(meta.get("owner_email"), iid=iid, title=title, status=became,
                        reviewer="The AI CoE (all specialist sign-offs are in)", conditions=[], note=None)
    if outcome == REJECTED:
        requester = (state(meta, approver).get("requested_by") or {}).get("email")
        notify.signoff_result(requester, iid=iid, title=title, specialist=label(pack, approver), outcome=outcome,
                              note=note)
    return meta
