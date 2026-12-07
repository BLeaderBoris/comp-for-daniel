"""PII gate for interview uploads (session 09). Runs **before** any uploaded text reaches the LLM.

    scan(text, settings)   -> PiiResult      # Comprehend contains_pii_entities + local detectors
    redact(text, settings) -> (text, PiiResult)   # Comprehend detect_pii_entities offsets + local detectors

Knowledge map: "Ask for samples, not real data. ... A PII scanner runs first and warns before anything reaches the
LLM." uploads.py shows the warning and continues only after the employee confirms; then the text is redacted
(each entity replaced by "[PII:ISRAELI_ID]" etc.) before the extract step, so the model never sees the values.

Amazon Comprehend's PII models support English (and Spanish) only, so local detectors also run on every text: Israeli
ID numbers (with the check digit), US SSNs, card numbers (Luhn), IBANs, e-mail addresses and phone numbers. They
make the gate work for Hebrew samples, and keep it working when Comprehend can't be reached.

When Comprehend fails, `scanned` is False: the caller treats the text as "couldn't check" and asks the employee to
confirm, rather than sending unchecked text on.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

from agent import config

log = logging.getLogger(__name__)

CHUNK_CHARS = 20_000            # well under Comprehend's 100 KB per call, even for 4-byte UTF-8
DEFAULT_MIN_SCORE = 0.8
DEFAULT_IGNORE = ("DATE_TIME", "URL", "AGE")

# Comprehend / local entity types → plain words for the warning.
PLAIN = {
    "NAME": "names", "EMAIL": "e-mail addresses", "PHONE": "phone numbers", "ADDRESS": "addresses",
    "SSN": "ID numbers", "ISRAELI_ID": "ID numbers", "PASSPORT_NUMBER": "passport numbers",
    "DRIVER_ID": "driver's licence numbers", "CA_SOCIAL_INSURANCE_NUMBER": "ID numbers",
    "UK_NATIONAL_INSURANCE_NUMBER": "ID numbers", "IN_AADHAAR": "ID numbers", "CREDIT_DEBIT_NUMBER": "card numbers",
    "CREDIT_DEBIT_CVV": "card numbers", "CREDIT_DEBIT_EXPIRY": "card numbers", "BANK_ACCOUNT_NUMBER": "bank accounts",
    "BANK_ROUTING": "bank accounts", "INTERNATIONAL_BANK_ACCOUNT_NUMBER": "bank accounts", "IBAN": "bank accounts",
    "SWIFT_CODE": "bank accounts", "PIN": "passwords or keys", "PASSWORD": "passwords or keys",
    "USERNAME": "user names", "AWS_ACCESS_KEY": "passwords or keys", "AWS_SECRET_KEY": "passwords or keys",
    "IP_ADDRESS": "device addresses", "MAC_ADDRESS": "device addresses", "LICENSE_PLATE": "licence plates",
    "VEHICLE_IDENTIFICATION_NUMBER": "vehicle numbers",
}
# Entity types → M1.2 values ("Which details: names, ID numbers, phone numbers, emails, addresses, account numbers?").
M12 = {
    "NAME": "name", "SSN": "national_id", "ISRAELI_ID": "national_id", "PASSPORT_NUMBER": "national_id",
    "DRIVER_ID": "national_id", "CA_SOCIAL_INSURANCE_NUMBER": "national_id", "UK_NATIONAL_INSURANCE_NUMBER": "national_id",
    "IN_AADHAAR": "national_id", "PHONE": "phone", "EMAIL": "email", "ADDRESS": "address",
    "CREDIT_DEBIT_NUMBER": "account_number", "BANK_ACCOUNT_NUMBER": "account_number",
    "INTERNATIONAL_BANK_ACCOUNT_NUMBER": "account_number", "IBAN": "account_number",
    "IP_ADDRESS": "device_id", "MAC_ADDRESS": "device_id",
}
# Detail kinds that say the real data holds personal details even in a deck (a name alone may be the presenter).
STRONG = frozenset(M12) - {"NAME", "EMAIL"}


@dataclass
class Entity:
    type: str
    start: int
    end: int
    score: float = 1.0


@dataclass
class PiiResult:
    scanned: bool = True                          # False: Comprehend failed, the text is unchecked
    types: list[str] = field(default_factory=list)   # entity types found, in order of first appearance
    entities: list[Entity] = field(default_factory=list)

    @property
    def found(self) -> bool:
        return bool(self.types)

    def plain(self) -> list[str]:
        return list(dict.fromkeys(PLAIN.get(t, t.replace("_", " ").lower()) for t in self.types))

    def details(self) -> list[str]:
        """M1.2 values for the types found."""
        return list(dict.fromkeys(M12[t] for t in self.types if t in M12))

    def strong(self) -> bool:
        return any(t in STRONG for t in self.types)


# ── Local detectors ──────────────────────────────────────────────────────────────────────────
_EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")
_DIGITS9 = re.compile(r"(?<![\d-])\d{9}(?![\d-])")
_SSN = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_CARD = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")
_IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,4})?\b")
_PHONE = re.compile(r"(?<![\w+])(?:\+972[-\s]?|0)(?:5\d|[23489]|7\d)[-\s]?\d{3}[-\s]?\d{4}(?!\d)"
                    r"|(?<![\w+])\+\d{1,3}[\s-]?\(?\d{1,4}\)?(?:[\s-]?\d{2,4}){2,4}(?!\d)")


def israeli_id_ok(digits: str) -> bool:
    """The check digit of an Israeli ID (Teudat Zehut)."""
    if len(digits) != 9 or not digits.isdigit() or digits == "000000000":
        return False
    total = 0
    for i, ch in enumerate(digits):
        n = int(ch) * (1 + i % 2)
        total += n - 9 if n > 9 else n
    return total % 10 == 0


def luhn_ok(digits: str) -> bool:
    if not 13 <= len(digits) <= 19:
        return False
    total, alt = 0, False
    for ch in reversed(digits):
        n = int(ch)
        if alt:
            n *= 2
            n -= 9 if n > 9 else 0
        total += n
        alt = not alt
    return total % 10 == 0


def local_entities(text: str) -> list[Entity]:
    out = [Entity("EMAIL", m.start(), m.end()) for m in _EMAIL.finditer(text)]
    out += [Entity("ISRAELI_ID", m.start(), m.end()) for m in _DIGITS9.finditer(text) if israeli_id_ok(m.group())]
    out += [Entity("SSN", m.start(), m.end()) for m in _SSN.finditer(text)]
    out += [Entity("CREDIT_DEBIT_NUMBER", m.start(), m.end()) for m in _CARD.finditer(text)
            if luhn_ok(re.sub(r"\D", "", m.group()))]
    out += [Entity("IBAN", m.start(), m.end()) for m in _IBAN.finditer(text)]
    taken = [(e.start, e.end) for e in out]
    out += [Entity("PHONE", m.start(), m.end()) for m in _PHONE.finditer(text)
            if not any(s <= m.start() < e for s, e in taken)]
    return out


# ── Comprehend ───────────────────────────────────────────────────────────────────────────────
_client_cache = None


def _client():
    global _client_cache
    if _client_cache is None:
        import boto3
        from botocore.config import Config

        _client_cache = boto3.client("comprehend", region_name=config.PRIMARY_REGION,
                                     config=Config(connect_timeout=3, read_timeout=8,
                                                   retries={"max_attempts": 2, "mode": "standard"}))
    return _client_cache


def _chunks(text: str) -> list[tuple[int, str]]:
    return [(i, text[i:i + CHUNK_CHARS]) for i in range(0, len(text), CHUNK_CHARS)]


def _settings(settings: dict | None) -> tuple[float, set[str]]:
    s = settings or {}
    return float(s.get("min_score") or DEFAULT_MIN_SCORE), set(s.get("ignore") or DEFAULT_IGNORE)


def _merge(types: list[str], new: list[str]) -> None:
    for t in new:
        if t not in types:
            types.append(t)


def scan(text: str, settings: dict | None = None) -> PiiResult:
    """Does the text contain personal details? Comprehend `contains_pii_entities` plus the local detectors."""
    min_score, ignore = _settings(settings)
    result = PiiResult()
    local = [e for e in local_entities(text or "") if e.type not in ignore]
    _merge(result.types, [e.type for e in local])
    result.entities = local
    if not (text or "").strip():
        return result
    try:
        for _offset, chunk in _chunks(text):
            resp = _client().contains_pii_entities(Text=chunk, LanguageCode="en")
            _merge(result.types, [label["Name"] for label in resp.get("Labels") or []
                                  if float(label.get("Score") or 0) >= min_score and label.get("Name") not in ignore])
    except Exception as exc:  # AccessDenied before the IAM change is deployed, throttling, network
        log.warning("interview uploads: PII scan failed: %s", exc)
        result.scanned = False
    return result


def redact(text: str, settings: dict | None = None) -> tuple[str, PiiResult]:
    """Replace every entity with "[PII:<TYPE>]". Comprehend `detect_pii_entities` gives the offsets."""
    min_score, ignore = _settings(settings)
    result = PiiResult()
    entities = [e for e in local_entities(text or "") if e.type not in ignore]
    try:
        for offset, chunk in _chunks(text or ""):
            if not chunk.strip():
                continue
            resp = _client().detect_pii_entities(Text=chunk, LanguageCode="en")
            for e in resp.get("Entities") or []:
                if float(e.get("Score") or 0) >= min_score and e.get("Type") not in ignore:
                    entities.append(Entity(e["Type"], offset + int(e["BeginOffset"]), offset + int(e["EndOffset"]),
                                           float(e["Score"])))
    except Exception as exc:
        log.warning("interview uploads: PII detection failed: %s", exc)
        result.scanned = False
    entities.sort(key=lambda e: (e.start, -e.end))
    out, pos = [], 0
    for e in entities:
        if e.start < pos:          # overlaps an entity already replaced
            continue
        out.append(text[pos:e.start])
        out.append(f"[PII:{e.type}]")
        pos = e.end
    out.append((text or "")[pos:])
    result.entities = entities
    _merge(result.types, [e.type for e in entities])
    return "".join(out), result
