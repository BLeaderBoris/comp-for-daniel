"""AI Initiative: ready-to-paste prompts for the Copilot path.

When the platform recommendation (classify.py) is a Copilot agent, the employee gets the agent's description,
instructions and starter prompts right after submitting, written by the model from the intake answers, with where to
paste each (agent/knowledge/interview/copilot_prompts.yaml). Reviewers see them too, read-only. Like the
classification, the writing runs in an async invoke of this Lambda (background.py).

META `prompts`: {"option": key, "status": pending|done|failed, "at", "error", "texts": {slot id: text}}
"""
from __future__ import annotations

import functools
import logging
from collections.abc import Mapping
from typing import Any

import yaml

from backend.interview import background, classify
from backend.interview import knowledge as kn
from backend.interview import ledger as lg
from backend.interview.orchestrator import InterviewError

log = logging.getLogger(__name__)

COPILOT = "COPILOT_AGENT"
MAX_TOKENS = 6000

SYSTEM = """You write ready-to-paste texts for an employee who is building a Microsoft Copilot agent.
For each requested slot, write the text exactly as it should be pasted into the tool, following the slot's guidance.
Use only facts from the intake form; never invent systems, data sources, names or numbers. Respect every guardrail
and restriction in the form (what the agent must never do, people's data, approvals).
Write the texts in {language}. Return ONLY JSON: {{"prompts": [{{"id": "<slot id>", "text": "<text>"}}]}}"""


@functools.lru_cache(maxsize=1)
def options() -> dict:
    path = kn.base_dir() / "copilot_prompts.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    opts = data.get("options") or {}
    if not opts or sum(bool(o.get("default")) for o in opts.values()) != 1:
        raise ValueError("copilot_prompts.yaml: needs options with exactly one default")
    return opts


def clear_cache() -> None:
    options.cache_clear()


def select(option_text: str) -> str:
    """The Copilot option the classifier's free-text option names (earliest keyword wins), else the default."""
    text = (option_text or "").lower()
    opts = options()

    def first(key: str) -> tuple[int, int]:
        hits = [(text.find(m.lower()), -len(m)) for m in opts[key].get("match") or [] if m.lower() in text]
        return min(hits) if hits else (len(text) + 1, 0)

    best = min(opts, key=first)
    return best if first(best)[0] <= len(text) else next(k for k, v in opts.items() if v.get("default"))


def _loc(item: Mapping, field: str, lang: str) -> str:
    return str((item.get(f"{field}_he") if lang == "he" else None) or item.get(field) or "")


def is_copilot(meta: Mapping) -> bool:
    c = meta.get("classification") or {}
    return c.get("status") == "done" and (c.get("result") or {}).get("recommended_platform") == COPILOT


# ── Writing ──────────────────────────────────────────────────────────────────────────────────
def write(meta: Mapping, option_key: str) -> dict[str, str]:
    """One model call for the option's slots. Raises on model or format errors (one retry on a bad answer)."""
    k = kn.load_knowledge()
    pack = kn.load_pack(meta.get("policy_pack") or "default")
    option = options()[option_key]
    slots = option.get("prompts") or []
    lang = meta.get("language") or "en"
    lines = [classify.form_text(meta, lg.get_ledger(meta["initiative_id"]), k, pack), "",
             f"Build with: {option.get('label')}", "", "Slots to write:"]
    lines += [f"- id: {s['id']} | {s.get('title')} | paste into: {s.get('where')} | guidance: {s.get('guidance')}"
              for s in slots]
    system = SYSTEM.format(language="Hebrew" if lang == "he" else "English")
    wanted = {s["id"] for s in slots}
    for attempt in range(2):
        try:
            parsed = classify.parse(classify.complete(system, "\n".join(lines), MAX_TOKENS))
            items = parsed.get("prompts") if isinstance(parsed, Mapping) else None
            texts = {str(i.get("id")): str(i.get("text") or "").strip()[:8000]
                     for i in items or [] if isinstance(i, Mapping) and i.get("id") in wanted}
            texts = {pid: t for pid, t in texts.items() if t}
            if texts:
                return texts
            raise classify.ClassificationError("no prompt texts in the answer")
        except classify.ClassificationError as exc:
            log.warning("prompts: attempt %s: %s", attempt + 1, exc)
    raise classify.ClassificationError("the prompts could not be written")


def _store(iid: str, **fields: Any) -> None:
    meta = lg.get_meta(iid) or {}
    current = dict(meta.get("prompts") or {})
    lg.update_meta(iid, prompts={**current, **fields, "at": lg._now()})


def run(iid: str) -> None:
    """The background job: write the texts for the option chosen in `start`. Never raises."""
    try:
        meta = lg.get_meta(iid)
        if meta is None:
            return
        option_key = (meta.get("prompts") or {}).get("option") or select("")
        _store(iid, status="done", error=None, texts=write(meta, option_key))
    except Exception as exc:  # noqa: BLE001 - the employee can try again
        log.warning("prompts: %s failed: %s", iid, exc)
        try:
            _store(iid, status="failed", error="The prompts could not be written. Try again.")
        except Exception:  # noqa: BLE001
            log.exception("prompts: could not store the failure for %s", iid)


def start(iid: str) -> None:
    """Write (or rewrite) the prompts after this request, for a Copilot recommendation. Never raises."""
    try:
        meta = lg.get_meta(iid)
        if not meta or not is_copilot(meta):
            return
        option_key = select((meta["classification"]["result"] or {}).get("platform_option") or "")
        _store(iid, option=option_key, status="pending", error=None)
        if not background.run_later("prompts", iid):
            _store(iid, status="failed", error="The prompts could not be started. Try again.")
    except Exception:  # noqa: BLE001
        log.exception("prompts: could not start for %s", iid)


# ── The view and the owner's rewrite ─────────────────────────────────────────────────────────
def view(meta: Mapping) -> dict | None:
    """What the employee and the reviewer see, localized; None unless the recommendation is a Copilot agent."""
    p = meta.get("prompts")
    if not p or not is_copilot(meta) or p.get("option") not in options():
        return None
    lang = meta.get("language") or "en"
    option = options()[p["option"]]
    texts = p.get("texts") or {}
    return {"status": p.get("status", "pending"), "at": p.get("at"), "error": p.get("error"),
            "option": {"key": p["option"], "label": _loc(option, "label", lang)},
            "items": [{"id": s["id"], "title": _loc(s, "title", lang), "where": _loc(s, "where", lang),
                       "text": texts.get(s["id"], "")} for s in option.get("prompts") or []],
            "links": [{"label": _loc(link, "label", lang), "url": link["url"]} for link in option.get("links") or []]}


def rewrite(claims: Mapping, iid: str) -> dict:
    """The owner asks for the prompts again. Returns the current done-response."""
    from backend.interview import orchestrator

    meta, _k, _pack = orchestrator._load(claims, iid)
    if not is_copilot(meta):
        raise InterviewError(409, "Prompts are written for Copilot agents only.")
    if (meta.get("prompts") or {}).get("status") == "pending":
        raise InterviewError(409, "The prompts are already being written.")
    start(iid)
    return orchestrator.get(claims, iid)
