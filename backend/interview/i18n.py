"""AI Initiative Interview: employee-facing text in English or Hebrew (session 13). Pure, no LLM.

    t(key, lang, **fmt)            # a UI string from agent/knowledge/interview/i18n/{en,he}.yaml
    q_text(q, lang) / q_why(q, lang) / option_label(o, lang) / pattern_title(p, lang)
    pick(mapping, key, lang)       # mapping["<key>_he"] in Hebrew, else mapping[key] (pack routes, lanes, rules)
    resolve_language(message, current, mode)   # the conversation language after a free-text message

Translations are static, so turns stay fast and wording is reviewable. Missing Hebrew falls back to English and is
logged once per key. The language model: META `language_mode` (auto | he | en) is what the employee chose, META
`language` (he | en) is what everything renders in. A pinned mode skips detection.
"""
from __future__ import annotations

import functools
import logging
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import yaml

from backend.interview import knowledge as kn

log = logging.getLogger(__name__)

LANGS = ("en", "he")
MODES = ("auto", "he", "en")
DEFAULT_LANG = "en"
DEFAULT_MODE = "auto"

_REPO_DIR = Path(__file__).resolve().parents[2] / "agent" / "knowledge" / "interview" / "i18n"
_warned: set[str] = set()


def norm_lang(lang: Any) -> str:
    return "he" if lang == "he" else "en"


def norm_mode(mode: Any) -> str:
    return mode if mode in MODES else DEFAULT_MODE


def _flatten(node: Any, prefix: str = "") -> dict[str, str]:
    out: dict[str, str] = {}
    for key, value in (node or {}).items():
        if isinstance(value, dict):
            out.update(_flatten(value, f"{prefix}{key}."))
        else:
            out[f"{prefix}{key}"] = str(value)
    return out


def _dir() -> Path:
    local = kn.base_dir() / "i18n"
    return local if local.is_dir() else _REPO_DIR


@functools.lru_cache(maxsize=4)
def strings(lang: str) -> dict[str, str]:
    """All keys of one language, flattened ("card.confirm"). Cached; `clear_cache()` resets."""
    path = _dir() / f"{lang}.yaml"
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except FileNotFoundError as exc:
        raise kn.KnowledgeError(f"missing i18n file: {path}") from exc
    except yaml.YAMLError as exc:
        raise kn.KnowledgeError(f"invalid YAML in i18n/{lang}.yaml: {exc}") from exc
    return _flatten(data)


def clear_cache() -> None:
    strings.cache_clear()
    _warned.clear()


def _warn_once(what: str) -> None:
    if what not in _warned:
        _warned.add(what)
        log.warning("interview i18n: no Hebrew for %s; using English", what)


def t(key: str, lang: Any = DEFAULT_LANG, **fmt: Any) -> str:
    """The string for `key` in `lang`, formatted with `fmt`. Falls back to English, then to the key itself."""
    lang = norm_lang(lang)
    text = strings(lang).get(key)
    if text is None and lang != "en":
        _warn_once(key)
        text = strings("en").get(key)
    if text is None:
        log.warning("interview i18n: unknown key %r", key)
        return key
    return text.format(**fmt) if fmt else text


def has(key: str) -> bool:
    return key in strings("en")


def _choose(en_text: Any, he_text: Any, lang: Any, what: str) -> Any:
    if norm_lang(lang) != "he":
        return en_text
    if he_text:
        return he_text
    if en_text:
        _warn_once(what)
    return en_text


def pick(mapping: Mapping | None, key: str, lang: Any) -> Any:
    """`mapping[key + "_he"]` in Hebrew when present, else `mapping[key]` (pack routes, lanes, rules, gates)."""
    mapping = mapping or {}
    return _choose(mapping.get(key), mapping.get(f"{key}_he"), lang, f"{key} ({mapping.get(key)!r})")


def q_text(q: Any, lang: Any) -> str:
    return _choose(q.plain, getattr(q, "plain_he", None), lang, f"{q.id}.plain")


def q_why(q: Any, lang: Any) -> str | None:
    if not q.why:
        return None
    return _choose(q.why, getattr(q, "why_he", None), lang, f"{q.id}.why")


def option_label(o: Mapping, lang: Any) -> str:
    return str(_choose(o.get("label"), o.get("label_he"), lang, f"option {o.get('value')!r}"))


def pattern_title(p: Any, lang: Any) -> str:
    return _choose(p.title, getattr(p, "title_he", None), lang, f"pattern {p.id}")


# ── Which language a message is in ───────────────────────────────────────────────────────────
_HEBREW = re.compile("[֐-׿]")
_LATIN_WORD = re.compile(r"[A-Za-z]{2,}")
HEBREW_MIN_LETTERS = 2          # "כן" switches an English conversation to Hebrew
ENGLISH_MIN_WORDS = 3           # "Excel" or "Power BI" alone never switches a Hebrew conversation to English


def resolve_language(message: str | None, current: Any, mode: Any = DEFAULT_MODE) -> str:
    """The conversation language after a free-text message.

    Pinned (`mode` he/en): the pinned language. Auto: Hebrew letters make it Hebrew (English system names inside a
    Hebrew message are normal); a message with no Hebrew switches to English only with at least three English words,
    so a short reply like "Excel" keeps a Hebrew conversation in Hebrew. Anything else keeps `current`.
    """
    mode = norm_mode(mode)
    if mode != "auto":
        return mode
    current = norm_lang(current)
    text = message or ""
    if len(_HEBREW.findall(text)) >= HEBREW_MIN_LETTERS:
        return "he"
    if not _HEBREW.search(text) and len(_LATIN_WORD.findall(text)) >= ENGLISH_MIN_WORDS:
        return "en"
    return current


def initial_language(mode: Any, hint: Any) -> str:
    """The language before the employee has written anything: the pinned mode, else the client's hint."""
    mode = norm_mode(mode)
    return mode if mode != "auto" else norm_lang(hint)
