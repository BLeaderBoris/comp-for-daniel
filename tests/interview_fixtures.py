"""Ledger builders for the AI interview tests (sessions 02 and later may import these). No AWS, no LLM.

    make_row("SN1", "no")                                  # a confirmed ledger row (CONTRACT 2)
    ledger_of(SN1="no", US1=["me"])                        # {question_id: row}, all confirmed
    ledger_of(**{"M1.1": ["candidates"]})                  # module ids contain dots
    sales_email_drafter()  /  finance_powerbi(sn4=...)  /  hr_cv_screener()  /  dana_hr_benefits()  /  hr_copilot_agent(step)

Each worked-example builder reproduces a row of the knowledge map (*Worked examples*, *Example: 6 questions*,
*Shared agents and new APIs*) with the answers that decide its tier.
"""
from __future__ import annotations

from typing import Any

UNSURE = object()  # sentinel: ledger_of(SN1=UNSURE) writes an `unsure` row


def make_row(qid: str, value: Any = None, status: str = "confirmed", *, source: str | None = None,
             confidence: float | None = None, routed_to: str | None = None, evidence: dict | None = None) -> dict:
    """One ledger row (CONTRACT 2). Defaults: confirmed, from the employee's message, confidence 1.0."""
    if source is None:
        source = {"routed": "other_person", "inferred": "user_message"}.get(status, "user_message")
    if confidence is None:
        confidence = {"needs_confirmation": 0.7, "inferred": 0.9, "empty": 0.0}.get(status, 1.0)
    return {
        "question_id": qid,
        "value": value,
        "status": status,
        "source": source,
        "evidence": evidence or {"turn": 1, "quote": ""},
        "confidence": confidence,
        "routed_to": routed_to,
        "history": [],
        "updated_at": "2026-11-17T15:09:00Z",
    }


def unsure_row(qid: str) -> dict:
    return make_row(qid, "unsure", "unsure")


def routed_row(qid: str, owner: str) -> dict:
    return make_row(qid, None, "routed", routed_to=owner)


def ledger_of(**answers: Any) -> dict:
    """{question_id: confirmed row}. A value of UNSURE writes an unsure row; a dict is used as the row itself."""
    out = {}
    for qid, value in answers.items():
        if value is UNSURE:
            out[qid] = unsure_row(qid)
        elif isinstance(value, dict) and "status" in value:
            out[qid] = {**value, "question_id": qid}
        else:
            out[qid] = make_row(qid, value)
    return out


def with_rows(ledger: dict, *rows: dict, **answers: Any) -> dict:
    """A copy of `ledger` with extra rows and/or answers (later ones win)."""
    out = dict(ledger)
    out.update(ledger_of(**answers))
    for row in rows:
        out[row["question_id"]] = row
    return out


# ── Worked examples (knowledge map, *Tier mapping → Worked examples*) ────────────────────────
def sales_email_drafter() -> dict:
    """Sales rep drafts emails in Claude Enterprise from public product material: 1 user, public data,
    no integration, approved tool, no new cost → Tier 1."""
    return ledger_of(
        ID1="Sales email drafter", BP1="Draft customer emails faster from our product sheets",
        US1=["me"], US2=1, US3=["employees"], ST1=["content"], ST2="existing_claude", ST6="not_shared",
        DS1=["web"], SN1="no", SN2="no", SN3="no", SN4="public", SN5="no",
        AU1="suggest", AU2="yes", CR1=0, SG1="exploring", VL2=3,
    )


def finance_powerbi(sn4: str = "internal") -> dict:
    """Finance assistant answering questions on Power BI sales dashboards for 30 Finance users: one BU, read-only
    through an approved connector, CoE platform; data Internal → Tier 2 (Tier 3 if the dashboards are Confidential)."""
    return ledger_of(
        ID1="Finance dashboard assistant", BP1="Answer questions about our sales dashboards",
        US1=["department"], US2=30, US3=["employees"], ST1=["analysis"], ST2="build", ST5="power_automate",
        ST6="bu", DS1=["bi"], DS3="no", SN1="no", SN2="no", SN3="no", SN4=sn4, SN5="no",
        AU1="inform", AU2="yes", CR1=0, SG1="poc", VL2=10,
        **{"M5.1": "read_only", "M8.1": ["approved_connector"], "M8.2": "no", "M8.3": "read", "M8.6": "user_signin"},
    )


def hr_cv_screener() -> dict:
    """HR agent that screens candidate CVs and updates the applicant tracking system: personal data, write access,
    possibly a new tool → Tier 3."""
    return ledger_of(
        ID1="CV screener", BP1="Screen incoming CVs and update the ATS",
        US1=["department"], US3=["employees"], ST1=["classify_route", "actions"], ST2="buy",
        DS1=["hr"], SN1="yes", AU1="act", SG1="idea",
        **{"M1.1": ["candidates"], "M5.1": "read_write"},
    )


def dana_hr_benefits() -> dict:
    """*Example: 6 questions*: Dana's HR benefits Q&A agent for all employees, built in Copilot with uploaded files.
    The site owner confirms the classification and IT the licence (both routed)."""
    return ledger_of(
        ID1="Benefits Q&A assistant", BP1="Employees keep asking us the same questions about benefits and leave",
        US1=["all_employees"], US3=["employees"], ST1=["qa_docs"], ST2="existing_copilot",
        ST5="copilot_agent_builder", DS1=["sharepoint"], SN1="no", AU1="inform", VL2=5,
        CP4="yes",
        SN4=routed_row("SN4", "site_owner"),
        CR4=routed_row("CR4", "it"),
    )


def hr_copilot_agent(step: str, *, sn4: Any = "public") -> dict:
    """*Shared agents and new APIs*: an HR policy Copilot agent over a non-sensitive SharePoint site.
    step = "private" → Tier 1; "shared_hr" → Tier 2; "custom_connector" → Tier 3.
    The data-source answers are filled (SharePoint, read only); `sn4=None` leaves the classification unanswered."""
    answers: dict[str, Any] = dict(
        US1=["me"], US3=["employees"], ST1=["qa_docs"], ST2="existing_copilot", ST5="copilot_agent_builder",
        ST6="not_shared", DS1=["sharepoint"],
        SN1="no", SN2="no", SN3="no", SN4=sn4, SN5="no", AU1="inform", AU2="yes", CR1=0,
        CP1="agent_builder", CP2="m365_copilot_licence", CP3=["sharepoint"], CP4="no", CP5="only_me", CP6=["none"],
        CP7="user_signin", CP8="chat_only", CP9=["m365_teams"],
        **{"M5.1": "read_only"},
    )
    if sn4 is None:
        answers.pop("SN4")
    if step in ("shared_hr", "custom_connector"):
        answers.update(CP5="specific_people", ST6="specific_people", US1=["department"])
    if step == "custom_connector":
        answers.update(CP6=["custom_connector"])
    elif step not in ("private", "shared_hr"):
        raise ValueError(f"unknown step {step!r}")
    return ledger_of(**answers)
