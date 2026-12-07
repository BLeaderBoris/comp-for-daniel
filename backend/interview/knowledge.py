"""AI Initiative Interview: knowledge config loader and validator.

Reads the YAML under ``agent/knowledge/interview`` (questions, modules, patterns, integrations, Copilot surfaces,
policy packs), validates every cross-reference, and returns frozen dataclasses. Pure file I/O, no AWS, no LLM.

    k = load_knowledge()            # cached
    pack = load_pack("cognyte")     # cached; deep-merged over packs/default.yaml

Set ``INTERVIEW_KNOWLEDGE_DIR`` to point at another folder (tests), then call ``clear_cache()``.
Schemas: docs/ai-interview/00-README-contracts.md, CONTRACT 1.
"""
from __future__ import annotations

import copy
import functools
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

ENV_DIR = "INTERVIEW_KNOWLEDGE_DIR"

ANSWER_TYPES = frozenset({"text", "one", "many", "yn_unsure", "num", "person", "pick", "date"})
YN_VALUES = ("yes", "no", "unsure")
DOMAINS = frozenset({
    "identity_ownership", "business_problem", "users_affected", "solution_type", "data_sources",
    "data_sensitivity", "sharing_flows", "models_vendors", "autonomy_oversight", "integration_architecture",
    "security_access", "regulatory", "value_metrics", "cost_resources", "stage_timeline", "operations_lifecycle",
})
CARDS = frozenset({
    "choice", "pattern_picker", "roi_calculator", "data_checker", "system_picker",
    "audience_scale", "autonomy_picker", "confirm",
})
ROUTE_OWNERS = frozenset({"data_owner", "site_owner", "it", "security", "budget_owner", "champion"})
PREFILL_FROM = frozenset({"sign_in", "pattern", "lookup"})
TIERS = (1, 2, 3)
PHASES = (1, 2)              # 1: the idea, asked of the employee; 2: the deep dive, opened by a reviewer
LEAF_OPS = frozenset({"eq", "in", "contains", "filled", "gt", "not_in_lookup"})
_SAFE_NAME = re.compile(r"^[a-z0-9_-]+$")


class KnowledgeError(ValueError):
    """The knowledge config is missing, malformed, or references something that does not exist."""


# ── YAML: YAML 1.2-style booleans ────────────────────────────────────────────────────────────
class _Loader(yaml.SafeLoader):
    """SafeLoader where only true/false are booleans, so answer values like yes/no/on/off stay strings."""


_Loader.yaml_implicit_resolvers = {
    ch: [(tag, rx) for tag, rx in resolvers if tag != "tag:yaml.org,2002:bool"]
    for ch, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}
_Loader.add_implicit_resolver(
    "tag:yaml.org,2002:bool", re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$"), list("tTfF"))


def _read_yaml(path: Path) -> Any:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise KnowledgeError(f"missing knowledge file: {path}") from exc
    try:
        return yaml.load(text, Loader=_Loader)  # noqa: S506 - _Loader is a SafeLoader subclass
    except yaml.YAMLError as exc:
        raise KnowledgeError(f"invalid YAML in {path.name}: {exc}") from exc


# ── Dataclasses ──────────────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class Question:
    id: str
    domain: str
    module: str | None
    text: str
    plain: str
    why: str | None
    answer_type: str
    options: tuple[dict, ...]
    feeds: tuple[str, ...]
    affects_tier: bool
    criteria: tuple[str, ...]
    required_for_tier: tuple[int, ...]
    card: str | None
    route_owner: str | None
    prefill_from: str | None
    plain_he: str | None = None         # session 13: Hebrew wording (falls back to `plain`)
    why_he: str | None = None
    phase: int = 2                      # 1: the idea (asked of the employee first); 2: the deep dive after review
    skip_when: dict | None = None       # condition (modules.yaml grammar): not asked once the answers make it true

    @property
    def is_core(self) -> bool:
        return self.module is None

    @property
    def option_values(self) -> tuple[str, ...]:
        """Allowed answer values; empty when the answer is free (text, num, person, pick from a lookup...)."""
        if self.answer_type == "yn_unsure":
            return YN_VALUES
        return tuple(o["value"] for o in self.options)


@dataclass(frozen=True)
class Module:
    id: str
    name: str
    opens_when: dict
    opens_when_text: str
    question_ids: tuple[str, ...]


@dataclass(frozen=True)
class Pattern:
    id: str
    title: str
    archetype: str
    typical_systems: tuple[str, ...]
    usual_tier: str
    probe_first: tuple[str, ...]
    prefill: dict
    title_he: str | None = None         # session 13


@dataclass(frozen=True)
class Pack:
    id: str
    version: str
    combine: str
    confidence: dict
    thresholds: dict
    hourly_cost_by_role: dict
    cost_per_use: float
    criteria: tuple[dict, ...]
    routes: dict  # {1: {...}, 2: {...}, 3: {...}}
    scope_gates: dict
    lanes: dict
    lookups: dict
    classification_labels: dict
    todo: tuple[dict, ...]
    raw: dict

    def criterion(self, criterion_id: str) -> dict:
        for c in self.criteria:
            if c["id"] == criterion_id:
                return c
        raise KnowledgeError(f"pack {self.id!r} has no criterion {criterion_id!r}")


@dataclass(frozen=True)
class Knowledge:
    questions: dict  # str -> Question, in file order
    modules: dict  # str -> Module
    patterns: dict  # str -> Pattern
    integrations: tuple[dict, ...]
    connection_methods: tuple[dict, ...]
    copilot_surfaces: tuple[dict, ...]
    copilot_answer_rules: tuple[dict, ...]

    @property
    def core_ids(self) -> tuple[str, ...]:
        return tuple(qid for qid, q in self.questions.items() if q.is_core)


# ── Paths ────────────────────────────────────────────────────────────────────────────────────
def base_dir() -> Path:
    override = os.environ.get(ENV_DIR)
    if override:
        return Path(override)
    return Path(__file__).resolve().parents[2] / "agent" / "knowledge" / "interview"


# ── Condition validation (grammar from modules.yaml / CONTRACT 1) ────────────────────────────
def check_condition(cond: Any, questions: dict, where: str, thresholds: dict | None = None,
                    lookups: dict | None = None) -> set[str]:
    """Validate a condition tree; return the question IDs it reads. Raises KnowledgeError.

    `not_in_lookup: <name>` needs `lookups` (a pack's lookups); it is only valid in pack rules."""
    if not isinstance(cond, dict) or not cond:
        raise KnowledgeError(f"{where}: condition must be a non-empty mapping, got {cond!r}")
    if "any" in cond or "all" in cond:
        if len(cond) != 1:
            raise KnowledgeError(f"{where}: 'any'/'all' must be the only key in {cond!r}")
        (op, items), = cond.items()
        if not isinstance(items, list) or not items:
            raise KnowledgeError(f"{where}: '{op}' needs a non-empty list")
        refs: set[str] = set()
        for i, item in enumerate(items):
            refs |= check_condition(item, questions, f"{where}.{op}[{i}]", thresholds, lookups)
        return refs
    if "tier_at_least" in cond:
        if len(cond) != 1 or cond["tier_at_least"] not in TIERS:
            raise KnowledgeError(f"{where}: bad tier_at_least {cond!r}")
        return set()
    if "stage_in" in cond:
        stages = cond["stage_in"]
        allowed = questions["SG1"].option_values if "SG1" in questions else ()
        if len(cond) != 1 or not isinstance(stages, list) or not stages:
            raise KnowledgeError(f"{where}: bad stage_in {cond!r}")
        bad = [s for s in stages if allowed and s not in allowed]
        if bad:
            raise KnowledgeError(f"{where}: unknown stage(s) {bad} (SG1 values: {list(allowed)})")
        return set()
    if "q" not in cond:
        raise KnowledgeError(f"{where}: unknown condition {cond!r}")

    qid = cond["q"]
    if qid not in questions:
        raise KnowledgeError(f"{where}: condition references unknown question {qid!r}")
    ops = set(cond) - {"q"}
    if len(ops) != 1 or not ops <= LEAF_OPS:
        raise KnowledgeError(f"{where}: leaf needs exactly one of {sorted(LEAF_OPS)}, got {sorted(ops)}")
    op = ops.pop()
    value = cond[op]
    q = questions[qid]
    allowed = q.option_values

    if op == "filled":
        if not isinstance(value, bool):
            raise KnowledgeError(f"{where}: 'filled' must be true or false")
    elif op == "not_in_lookup":
        if lookups is None or not isinstance(lookups.get(value), list):
            raise KnowledgeError(f"{where}: 'not_in_lookup' references unknown lookup {value!r}")
    elif op == "gt":
        if q.answer_type != "num":
            raise KnowledgeError(f"{where}: 'gt' needs a num question, {qid} is {q.answer_type}")
        if isinstance(value, str):
            name = value.removeprefix("thresholds.")
            if not value.startswith("thresholds.") or thresholds is None or name not in thresholds:
                raise KnowledgeError(f"{where}: 'gt' references unknown threshold {value!r}")
        elif isinstance(value, bool) or not isinstance(value, (int, float)):
            raise KnowledgeError(f"{where}: 'gt' needs a number or 'thresholds.<name>', got {value!r}")
    else:
        values = value if op == "in" else [value]
        if op == "in" and (not isinstance(value, list) or not value):
            raise KnowledgeError(f"{where}: 'in' needs a non-empty list")
        if op == "contains" and q.answer_type not in ("many", "pick"):
            raise KnowledgeError(f"{where}: 'contains' needs a many/pick question, {qid} is {q.answer_type}")
        if allowed:
            bad = [v for v in values if v not in allowed]
            if bad:
                raise KnowledgeError(f"{where}: {qid} has no option(s) {bad} (allowed: {list(allowed)})")
    return {qid}


def _check_answer_value(q: Question, value: Any, where: str) -> None:
    if q.answer_type == "many":
        if not isinstance(value, list):
            raise KnowledgeError(f"{where}: {q.id} is a 'many' question; prefill must be a list")
        values = value
    else:
        values = [value]
    allowed = q.option_values
    if allowed:
        bad = [v for v in values if v not in allowed]
        if bad:
            raise KnowledgeError(f"{where}: {q.id} has no option(s) {bad} (allowed: {list(allowed)})")


# ── Builders ─────────────────────────────────────────────────────────────────────────────────
def _require(row: dict, keys: tuple[str, ...], where: str) -> None:
    missing = [k for k in keys if k not in row]
    if missing:
        raise KnowledgeError(f"{where}: missing key(s) {missing}")


def _dupes(ids: list[str]) -> list[str]:
    seen, dup = set(), []
    for i in ids:
        if i in seen:
            dup.append(i)
        seen.add(i)
    return dup


def _build_question(row: dict) -> Question:
    where = f"questions.yaml {row.get('id', '?')}"
    _require(row, ("id", "domain", "text", "plain", "answer_type", "affects_tier", "criteria", "required_for_tier"), where)
    if row["answer_type"] not in ANSWER_TYPES:
        raise KnowledgeError(f"{where}: unknown answer_type {row['answer_type']!r}")
    if row["domain"] not in DOMAINS:
        raise KnowledgeError(f"{where}: unknown domain {row['domain']!r}")
    for key, allowed in (("card", CARDS), ("route_owner", ROUTE_OWNERS), ("prefill_from", PREFILL_FROM)):
        if row.get(key) is not None and row[key] not in allowed:
            raise KnowledgeError(f"{where}: unknown {key} {row[key]!r}")
    req = row["required_for_tier"] or []
    if any(t not in TIERS for t in req):
        raise KnowledgeError(f"{where}: required_for_tier must be a subset of {list(TIERS)}")
    options = row.get("options") or []
    for o in options:
        if not isinstance(o, dict) or "value" not in o or "label" not in o:
            raise KnowledgeError(f"{where}: every option needs value and label, got {o!r}")
    values = [o["value"] for o in options]
    if _dupes(values):
        raise KnowledgeError(f"{where}: duplicate option value(s) {_dupes(values)}")
    if row["answer_type"] in ("one", "many") and not options:
        raise KnowledgeError(f"{where}: a {row['answer_type']!r} question needs options")
    phase = row.get("phase", 2)
    if phase not in PHASES:
        raise KnowledgeError(f"{where}: phase must be one of {list(PHASES)}, got {phase!r}")
    return Question(
        id=str(row["id"]), domain=row["domain"], module=row.get("module"), text=row["text"], plain=row["plain"],
        why=row.get("why"), answer_type=row["answer_type"], options=tuple(options),
        feeds=tuple(row.get("feeds") or ()), affects_tier=bool(row["affects_tier"]),
        criteria=tuple(row["criteria"] or ()), required_for_tier=tuple(req), card=row.get("card"),
        route_owner=row.get("route_owner"), prefill_from=row.get("prefill_from"),
        plain_he=row.get("plain_he"), why_he=row.get("why_he"), phase=int(phase),
        skip_when=dict(row["skip_when"]) if row.get("skip_when") else None,
    )


def _condition_ids(cond: Any) -> list[str]:
    """Question ids a condition reads (any / all / leaf)."""
    if not isinstance(cond, dict):
        return []
    if "any" in cond or "all" in cond:
        return [q for item in (cond.get("any") or cond.get("all") or []) for q in _condition_ids(item)]
    return [str(cond["q"])] if "q" in cond else []


def _load(base: Path) -> Knowledge:
    q_rows = (_read_yaml(base / "questions.yaml") or {}).get("questions") or []
    ids = [str(r.get("id")) for r in q_rows]
    if _dupes(ids):
        raise KnowledgeError(f"questions.yaml: duplicate question id(s) {_dupes(ids)}")
    questions = {q.id: q for q in map(_build_question, q_rows)}
    for q in questions.values():
        unknown = [x for x in _condition_ids(q.skip_when) if x not in questions]
        if unknown:
            raise KnowledgeError(f"questions.yaml {q.id}: skip_when reads unknown question(s) {unknown}")

    m_rows = (_read_yaml(base / "modules.yaml") or {}).get("modules") or []
    mids = [str(r.get("id")) for r in m_rows]
    if _dupes(mids):
        raise KnowledgeError(f"modules.yaml: duplicate module id(s) {_dupes(mids)}")
    for q in questions.values():
        if q.module is not None and q.module not in mids:
            raise KnowledgeError(f"questions.yaml {q.id}: unknown module {q.module!r}")
    modules = {}
    for r in m_rows:
        where = f"modules.yaml {r.get('id', '?')}"
        _require(r, ("id", "name", "opens_when"), where)
        check_condition(r["opens_when"], questions, where)
        modules[r["id"]] = Module(
            id=r["id"], name=r["name"], opens_when=r["opens_when"], opens_when_text=r.get("opens_when_text", ""),
            question_ids=tuple(qid for qid, q in questions.items() if q.module == r["id"]),
        )

    p_rows = (_read_yaml(base / "patterns.yaml") or {}).get("patterns") or []
    pids = [str(r.get("id")) for r in p_rows]
    if _dupes(pids):
        raise KnowledgeError(f"patterns.yaml: duplicate pattern id(s) {_dupes(pids)}")
    patterns = {}
    for r in p_rows:
        where = f"patterns.yaml {r.get('id', '?')}"
        _require(r, ("id", "title", "archetype", "prefill"), where)
        for qid in r.get("probe_first") or []:
            if qid not in questions:
                raise KnowledgeError(f"{where}: probe_first references unknown question {qid!r}")
        for qid, value in (r["prefill"] or {}).items():
            if qid not in questions:
                raise KnowledgeError(f"{where}: prefill uses unknown question {qid!r}")
            _check_answer_value(questions[qid], value, f"{where} prefill")
        patterns[r["id"]] = Pattern(
            id=r["id"], title=r["title"], archetype=r["archetype"],
            typical_systems=tuple(r.get("typical_systems") or ()), usual_tier=str(r.get("usual_tier", "")),
            probe_first=tuple(r.get("probe_first") or ()), prefill=dict(r["prefill"] or {}),
            title_he=r.get("title_he"),
        )

    integ = _read_yaml(base / "integrations.yaml") or {}
    ds1_values = questions["DS1"].option_values if "DS1" in questions else ()
    for r in integ.get("integrations") or []:
        where = f"integrations.yaml {r.get('category', '?')}"
        _require(r, ("category", "services", "tier_signal"), where)
        for v in [r.get("ds1_value"), *(r.get("also_ds1") or [])]:
            if v is not None and ds1_values and v not in ds1_values:
                raise KnowledgeError(f"{where}: ds1_value {v!r} is not a DS1 option")

    cop = _read_yaml(base / "copilot_surfaces.yaml") or {}
    surfaces = cop.get("surfaces") or []
    cp1_values = questions["CP1"].option_values if "CP1" in questions else ()
    sids = [s.get("id") for s in surfaces]
    if _dupes(sids):
        raise KnowledgeError(f"copilot_surfaces.yaml: duplicate surface id(s) {_dupes(sids)}")
    for s in surfaces:
        where = f"copilot_surfaces.yaml {s.get('id', '?')}"
        _require(s, ("id", "name", "starting_tier"), where)
        if cp1_values and s["id"] not in cp1_values:
            raise KnowledgeError(f"{where}: surface id is not a CP1 option")
        if s["starting_tier"] is not None and s["starting_tier"] not in TIERS:
            raise KnowledgeError(f"{where}: bad starting_tier {s['starting_tier']!r}")
        for i, raise_ in enumerate(s.get("raises") or []):
            check_condition(raise_.get("when"), questions, f"{where}.raises[{i}]")
    for i, rule in enumerate(cop.get("answer_rules") or []):
        check_condition(rule.get("when"), questions, f"copilot_surfaces.yaml answer_rules[{i}]")

    return Knowledge(
        questions=questions, modules=modules, patterns=patterns,
        integrations=tuple(integ.get("integrations") or ()),
        connection_methods=tuple(integ.get("connection_methods") or ()),
        copilot_surfaces=tuple(surfaces), copilot_answer_rules=tuple(cop.get("answer_rules") or ()),
    )


@functools.lru_cache(maxsize=1)
def load_knowledge() -> Knowledge:
    """Load and validate the whole knowledge folder (cached). Raises KnowledgeError."""
    return _load(base_dir())


# ── Packs ────────────────────────────────────────────────────────────────────────────────────
def _deep_merge(base: Any, over: Any) -> Any:
    """Dicts merge key by key; lists of {id: ...} dicts merge by id; anything else is replaced by `over`."""
    if isinstance(base, dict) and isinstance(over, dict):
        out = copy.deepcopy(base)
        for key, value in over.items():
            out[key] = _deep_merge(base[key], value) if key in base else copy.deepcopy(value)
        return out
    if (isinstance(base, list) and isinstance(over, list) and over
            and all(isinstance(x, dict) and "id" in x for x in base + over)):
        merged = {x["id"]: copy.deepcopy(x) for x in base}
        for item in over:
            merged[item["id"]] = _deep_merge(merged[item["id"]], item) if item["id"] in merged else copy.deepcopy(item)
        return list(merged.values())
    return copy.deepcopy(over)


def _validate_pack(raw: dict, k: Knowledge) -> Pack:
    pid = raw.get("id", "?")
    where = f"pack {pid!r}"
    _require(raw, ("id", "version", "combine", "confidence", "thresholds", "criteria", "routes"), where)
    if raw["combine"] not in ("highest", "weighted"):
        raise KnowledgeError(f"{where}: unknown combine rule {raw['combine']!r}")
    conf = raw["confidence"]
    if not {"inferred_min", "confirm_min"} <= set(conf):
        raise KnowledgeError(f"{where}: confidence needs inferred_min and confirm_min")

    routes = {}
    for key, route in (raw.get("routes") or {}).items():
        try:
            routes[int(key)] = route
        except (TypeError, ValueError) as exc:
            raise KnowledgeError(f"{where}: route key {key!r} is not a tier number") from exc
    missing = [t for t in TIERS if t not in routes]
    if missing:
        raise KnowledgeError(f"{where}: missing route(s) for tier {missing}")

    thresholds = raw.get("thresholds") or {}
    scope_gates = raw.get("scope_gates") or {}
    cids = [c.get("id") for c in raw["criteria"]]
    if _dupes(cids):
        raise KnowledgeError(f"{where}: duplicate criterion id(s) {_dupes(cids)}")
    for c in raw["criteria"]:
        cwhere = f"{where} criterion {c.get('id', '?')}"
        _require(c, ("id", "fed_by", "rules"), cwhere)
        fed_by = set(c["fed_by"] or [])
        unknown = sorted(fed_by - set(k.questions))
        if unknown:
            raise KnowledgeError(f"{cwhere}: fed_by references unknown question(s) {unknown}")
        for i, rule in enumerate(c["rules"] or []):
            rwhere = f"{cwhere} rules[{i}]"
            if "when" not in rule:
                raise KnowledgeError(f"{rwhere}: missing 'when'")
            refs = check_condition(rule["when"], k.questions, rwhere, thresholds, raw.get("lookups") or {})
            outside = sorted(refs - fed_by)
            if outside:
                raise KnowledgeError(f"{rwhere}: reads {outside}, which are not in the criterion's fed_by")
            has_level, has_gate = "level" in rule, "scope_gate" in rule
            if has_level == has_gate:
                raise KnowledgeError(f"{rwhere}: needs exactly one of 'level' or 'scope_gate'")
            if has_level and rule["level"] not in TIERS:
                raise KnowledgeError(f"{rwhere}: bad level {rule['level']!r}")
            if has_gate and rule["scope_gate"] not in scope_gates:
                raise KnowledgeError(f"{rwhere}: unknown scope_gate {rule['scope_gate']!r}")
            if not rule.get("reason"):
                raise KnowledgeError(f"{rwhere}: missing 'reason'")

    from backend.interview import risk  # risk imports gating/i18n only; imported here to keep load order simple
    try:
        risk.check_config(raw, k.questions, where, check_condition)
    except ValueError as exc:
        raise KnowledgeError(str(exc)) from exc

    return Pack(
        id=raw["id"], version=str(raw["version"]), combine=raw["combine"], confidence=dict(conf),
        thresholds=dict(thresholds), hourly_cost_by_role=dict(raw.get("hourly_cost_by_role") or {}),
        cost_per_use=raw.get("cost_per_use", 0.0), criteria=tuple(raw["criteria"]), routes=routes,
        scope_gates=dict(scope_gates), lanes=dict(raw.get("lanes") or {}), lookups=dict(raw.get("lookups") or {}),
        classification_labels=dict(raw.get("classification_labels") or {}), todo=tuple(raw.get("todo") or ()),
        raw=raw,
    )


@functools.lru_cache(maxsize=16)
def load_pack(pack_id: str = "default") -> Pack:
    """Load a company pack deep-merged over packs/default.yaml, validated against the knowledge (cached)."""
    if not _SAFE_NAME.match(pack_id or ""):
        raise KnowledgeError(f"invalid pack id {pack_id!r}")
    k = load_knowledge()
    packs = base_dir() / "packs"
    raw = _read_yaml(packs / "default.yaml") or {}
    if pack_id != "default":
        company = _read_yaml(packs / f"{pack_id}.yaml") or {}
        if company.get("id") != pack_id:
            raise KnowledgeError(f"packs/{pack_id}.yaml: id must be {pack_id!r}, got {company.get('id')!r}")
        raw = _deep_merge(raw, company)
        raw.pop("extends", None)
    return _validate_pack(raw, k)


def clear_cache() -> None:
    """Forget cached knowledge and packs (after changing files or INTERVIEW_KNOWLEDGE_DIR)."""
    load_knowledge.cache_clear()
    load_pack.cache_clear()
    from backend.interview import i18n  # lazy: i18n imports this module
    i18n.clear_cache()


# ── Small lookups the agent uses ─────────────────────────────────────────────────────────────
def get_module(module_id: str) -> Module:
    try:
        return load_knowledge().modules[module_id]
    except KeyError as exc:
        raise KnowledgeError(f"unknown module {module_id!r}") from exc


def get_pattern(pattern_id: str) -> Pattern:
    try:
        return load_knowledge().patterns[pattern_id]
    except KeyError as exc:
        raise KnowledgeError(f"unknown pattern {pattern_id!r}") from exc


def get_guidance(topic: str) -> str:
    """Markdown guidance from guidance/<topic>.md (created by session 04); "" when missing."""
    if not _SAFE_NAME.match(topic or ""):
        return ""
    path = base_dir() / "guidance" / f"{topic}.md"
    try:
        return path.read_text(encoding="utf-8")
    except (FileNotFoundError, IsADirectoryError):
        return ""
