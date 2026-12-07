"""AI Initiative Interview: email notifications (SES; Teams comes later). OFF for the POC.

Nothing is sent, and nothing AWS is called, unless INTERVIEW_SENDER_EMAIL is set. To turn email on later: set it,
verify the identity in SES, and give the facade role `ses:SendEmail` (it does not have it now).

    send(to, subject, body) -> bool     never raises; False when not sent
    link(path) -> str                   absolute link into the web app ("" base when unknown)

The sender is INTERVIEW_SENDER_EMAIL (verified by `python -m deploy.deploy interviewnotify`). Without it, or when
SES refuses (sandbox, unverified recipient), the email is logged and skipped: a notification never breaks a call.

The app's base URL (for links in emails) is INTERVIEW_APP_URL, else the SSM parameter that the deploy step writes
from the CloudFront domain. It never comes from request headers, so a caller cannot plant a link in an email.
"""
from __future__ import annotations

import logging
import os
from functools import lru_cache

import boto3

from agent import config

log = logging.getLogger(__name__)

def _sender() -> str:
    return os.environ.get("INTERVIEW_SENDER_EMAIL") or config.INTERVIEW_SENDER_EMAIL


@lru_cache(maxsize=1)
def app_url() -> str:
    url = os.environ.get("INTERVIEW_APP_URL") or config.INTERVIEW_APP_URL
    if not url:
        try:
            ssm = boto3.client("ssm", region_name=config.PRIMARY_REGION)
            url = ssm.get_parameter(Name=config.INTERVIEW_APP_URL_PARAM)["Parameter"]["Value"]
        except Exception as exc:  # not deployed yet, or no permission
            log.warning("interview: no app URL (%s); email links will be relative", exc)
            url = ""
    if url and not url.startswith("http"):
        url = f"https://{url}"
    return url.rstrip("/")


def enabled() -> bool:
    return bool(_sender())


def link(path: str) -> str:
    return f"{app_url()}/{path.lstrip('/')}"


def _client():
    return boto3.client("sesv2", region_name=config.PRIMARY_REGION)


def send(to: str | None, subject: str, body: str) -> bool:
    """Send a plain-text email. Returns True when SES accepted it."""
    sender = _sender()
    if not to:
        return False
    if not sender:
        log.info("interview: no INTERVIEW_SENDER_EMAIL; not emailing %s (%s)", to, subject)
        return False
    try:
        _client().send_email(
            FromEmailAddress=sender,
            Destination={"ToAddresses": [to]},
            Content={"Simple": {
                "Subject": {"Data": subject[:200], "Charset": "UTF-8"},
                "Body": {"Text": {"Data": body, "Charset": "UTF-8"}},
            }},
        )
        return True
    except Exception as exc:
        log.warning("interview: email to %s failed: %s", to, exc)
        return False


# ── Templates (plain text, English for now; see BACKLOG for Hebrew) ──────────────────────────
def initiative_link(iid: str) -> str:
    return link(f"interview?initiative={iid}")


def owner_request(to: str, *, employee: str, title: str, question: str, why: str | None, token: str,
                  expires: str) -> bool:
    if not enabled():
        return False
    body = (
        f"Hello,\n\n{employee} asked for a new AI initiative, \"{title}\", and needs one answer from you:\n\n"
        f"    {question}\n\n"
        + (f"Why we ask: {why}\n\n" if why else "")
        + f"Answer here (one click, no sign-in): {link(f'interview/answer/{token}')}\n\n"
        f"The link works until {expires[:10]}.\n"
    )
    return send(to, f"One question about \"{title}\"", body)


def owner_answered(to: str, *, iid: str, title: str, owner: str, label: str, value: str, tier_line: str) -> bool:
    if not enabled():
        return False
    body = (
        f"Hello,\n\n{owner} answered a question about your request \"{title}\":\n\n"
        f"    {label}: {value}\n\n{tier_line}\n\nSee your request: {initiative_link(iid)}\n"
    )
    return send(to, f"Update on \"{title}\"", body)


DECISION_TEXT = {
    "approved": "was approved",
    "conditional": "was approved with conditions",
    "rejected": "was not approved",
    "deferred": "was deferred",
    "pilot": "is now marked as being built",
    "deep_dive": "moves on to a deep dive (a few more questions about how it will work)",
    "referred": "was referred to the AI CoE for review",
    "pilot_approved": "was approved as a limited pilot or POC (not yet for production)",
    "committee": "was referred to the Cognyte AI Committee",
    "committee_changes": "was returned to the AI CoE: the AI Committee asked for changes",
    "prioritized": "was prioritized by the Strategic Steering Committee",
}


def decision(to: str, *, iid: str, title: str, status: str, reviewer: str, conditions: list[str],
             note: str | None) -> bool:
    if not enabled():
        return False
    lines = [f"Hello,\n\nYour request \"{title}\" {DECISION_TEXT.get(status, 'was updated')} by {reviewer}."]
    if conditions:
        lines.append("Conditions:\n" + "\n".join(f"  - {c}" for c in conditions))
    if note:
        lines.append(f"Note: {note}")
    lines.append(f"See your request: {initiative_link(iid)}")
    return send(to, f"Decision on \"{title}\"", "\n\n".join(lines) + "\n")


def tier_changed(to: str, *, iid: str, title: str, tier: int, reason: str, reviewer: str) -> bool:
    if not enabled():
        return False
    body = (f"Hello,\n\n{reviewer} changed the review level of \"{title}\" to {tier} of 3.\n\nReason: {reason}\n\n"
            f"See your request: {initiative_link(iid)}\n")
    return send(to, f"Review level changed for \"{title}\"", body)


def question(to: str, *, iid: str, title: str, reviewer: str, text: str) -> bool:
    if not enabled():
        return False
    body = (f"Hello,\n\n{reviewer} has a question about your request \"{title}\":\n\n    {text}\n\n"
            f"Answer it here: {initiative_link(iid)}\n")
    return send(to, f"A question about \"{title}\"", body)


def reply(to: str, *, iid: str, title: str, employee: str, text: str) -> bool:
    if not enabled():
        return False
    body = (f"Hello,\n\n{employee} answered your question about \"{title}\":\n\n    {text}\n\n"
            f"Open it in the review console: {link(f'interview-review?initiative={iid}')}\n")
    return send(to, f"Answer about \"{title}\"", body)


def signoff_request(to: str, *, title: str, requester: str, specialist: str, token: str, expires: str) -> bool:
    if not enabled():
        return False
    body = (
        f"Hello,\n\n{requester} (AI CoE) asks for the {specialist} sign-off on the AI initiative \"{title}\".\n\n"
        f"Review it and approve, approve with conditions, or reject (no sign-in): {link(f'interview/answer/{token}')}\n\n"
        f"The link works until {expires[:10]}.\n"
    )
    return send(to, f"Sign-off needed: \"{title}\"", body)


def signoff_result(to: str | None, *, iid: str, title: str, specialist: str, outcome: str, note: str | None) -> bool:
    if not enabled():
        return False
    body = (f"Hello,\n\n{specialist} {'did not sign off' if outcome == 'rejected' else 'signed off'} \"{title}\"."
            + (f"\n\nReason: {note}" if note else "")
            + f"\n\nOpen it in the review console: {link(f'interview-review?initiative={iid}')}\n")
    return send(to, f"Sign-off on \"{title}\"", body)
