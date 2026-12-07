"""Answer ledger storage for the AI interview (DynamoDB table ai_initiatives).

One partition per initiative (PK initiative_id, SK sk):
  * sk="META"            initiative header (owner, status, tier, turn_count, ...)
  * sk="Q#<question_id>" one ledger row per question (CONTRACT 2), with history
  * sk="TURN#<00000n>"   transcript: {role, text, card?, client_turn_id?, at}
GSI by_owner (owner_sub / updated_at) lists a user's initiatives; only META
items carry owner_sub.

The ledger, not the chat, is the source of truth. Corrections overwrite and
keep history, and a confirmed answer is never downgraded by an inference.
DynamoDB needs Decimal for numbers: everything written goes through _to_ddb
and everything read through _from_ddb, so callers only see int/float.
"""
import secrets
from datetime import datetime, timezone
from decimal import Decimal

from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

from agent import config
from backend import jobs
from backend.interview import gating

META_SK = "META"
ROW_PREFIX = "Q#"
TURN_PREFIX = "TURN#"

# Sources allowed to change a row that is already confirmed: the user's own
# card answer, an explicit correction in chat, or a reviewer.
OVERRIDE_SOURCES = frozenset({"card", "user_message", "reviewer"})

_ID_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"  # base32
_ID_ATTEMPTS = 3


def _table():
    return jobs._ddb_resource().Table(config.INTERVIEW_TABLE)


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# --- Decimal conversion ---------------------------------------------------

def _to_ddb(obj):
    """float -> Decimal (recursively); DynamoDB rejects Python floats."""
    if isinstance(obj, bool):
        return obj
    if isinstance(obj, float):
        return Decimal(str(obj))
    if isinstance(obj, dict):
        return {k: _to_ddb(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_to_ddb(v) for v in obj]
    return obj


def _from_ddb(obj):
    """Decimal -> int when integral, else float (recursively)."""
    if isinstance(obj, Decimal):
        return int(obj) if obj == obj.to_integral_value() else float(obj)
    if isinstance(obj, dict):
        return {k: _from_ddb(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_from_ddb(v) for v in obj]
    return obj


def _query_all(**kwargs):
    """Run a Query and follow LastEvaluatedKey; returns raw items."""
    table = _table()
    items = []
    while True:
        resp = table.query(**kwargs)
        items.extend(resp.get("Items", []))
        last = resp.get("LastEvaluatedKey")
        if not last:
            return items
        kwargs["ExclusiveStartKey"] = last


# --- META ---------------------------------------------------------------

def _new_id():
    year = datetime.now(timezone.utc).year
    suffix = "".join(secrets.choice(_ID_ALPHABET) for _ in range(6))
    return f"AIN-{year}-{suffix}"


def create_initiative(owner, company_id, pack_id):
    """Create the META item for a new draft initiative. Returns its id (AIN-YYYY-XXXXXX).

    owner: {"sub", "name", "email"} from the caller's claims.
    """
    now = _now()
    for attempt in range(_ID_ATTEMPTS):
        iid = _new_id()
        item = {
            "initiative_id": iid,
            "sk": META_SK,
            "owner_sub": owner.get("sub"),
            "owner_name": owner.get("name"),
            "owner_email": owner.get("email"),
            "company_id": company_id,
            "policy_pack": pack_id,
            "status": "draft",
            "tier": None,
            "tier_provisional": True,
            "route": None,
            "title": None,
            "pattern_id": None,
            "turn_count": 0,
            "language": None,
            "created_at": now,
            "updated_at": now,
        }
        if not item["owner_sub"]:
            item.pop("owner_sub")  # a GSI key attribute may be absent, never NULL
        try:
            _table().put_item(
                Item=_to_ddb(item),
                ConditionExpression="attribute_not_exists(initiative_id)",
            )
            return iid
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code")
            if code != "ConditionalCheckFailedException" or attempt == _ID_ATTEMPTS - 1:
                raise
    raise RuntimeError("unreachable")


def get_meta(iid):
    """The META item, or None if the initiative does not exist."""
    item = _table().get_item(Key={"initiative_id": iid, "sk": META_SK}).get("Item")
    return _from_ddb(item) if item is not None else None


def update_meta(iid, **fields):
    """SET the given META fields (always bumps updated_at). Returns the new META."""
    fields["updated_at"] = _now()
    names = {f"#{k}": k for k in fields}
    values = {f":{k}": _to_ddb(v) for k, v in fields.items()}
    resp = _table().update_item(
        Key={"initiative_id": iid, "sk": META_SK},
        UpdateExpression="SET " + ", ".join(f"#{k} = :{k}" for k in fields),
        ExpressionAttributeNames=names,
        ExpressionAttributeValues=values,
        ReturnValues="ALL_NEW",
    )
    return _from_ddb(resp.get("Attributes", {}))


# --- Ledger rows ----------------------------------------------------------

def get_ledger(iid):
    """All ledger rows of an initiative as {question_id: row}."""
    items = _query_all(
        KeyConditionExpression=Key("initiative_id").eq(iid) & Key("sk").begins_with(ROW_PREFIX),
    )
    ledger = {}
    for item in items:
        row = _from_ddb(item)
        row.pop("initiative_id", None)
        sk = row.pop("sk")
        ledger[row.get("question_id") or sk[len(ROW_PREFIX):]] = row
    return ledger


def _merge_row(existing, update, now):
    """The row to store for one update, or None to leave the existing row as is."""
    source = update.get("source")
    if existing and existing.get("status") == "confirmed" and source not in OVERRIDE_SOURCES:
        return None  # never let an inference/lookup downgrade or change a confirmed answer

    merged = dict(existing or {})
    merged.update({k: v for k, v in update.items() if k != "history"})
    history = list((existing or {}).get("history") or [])
    if existing and (existing.get("value") != merged.get("value")
                     or existing.get("status") != merged.get("status")):
        history.append({
            "value": existing.get("value"),
            "status": existing.get("status"),
            "source": existing.get("source"),
            "at": existing.get("updated_at"),
        })
    merged["history"] = history
    # Every ask the question was answered in so far (gating.asks_of): the question budget counts asks, and a later
    # card that also fills this row (a system picker sets M5.1's access) must not un-count the earlier one.
    asks = sorted(gating.asks_of(existing) | gating.asks_of(merged))
    if asks:
        merged["asks"] = asks
    merged["updated_at"] = now
    return merged


def upsert_rows(iid, rows, ledger=None):
    """Write ledger rows (CONTRACT 2), keeping history.

    Each row needs question_id; other fields (value, status, source, evidence,
    confidence, routed_to) overwrite the stored row. When the value or status
    changes, the previous {value, status, source, at} is appended to history.
    A confirmed row is only changed by a card, user_message or reviewer source.

    ledger: the current {question_id: row} if the caller already loaded it
    (saves a Query); fetched otherwise. Returns {question_id: row} of the rows
    actually written (skipped rows are left out).
    """
    if not rows:
        return {}
    current = dict(ledger) if ledger is not None else get_ledger(iid)
    now = _now()
    written = {}
    for update in rows:
        qid = update["question_id"]
        merged = _merge_row(current.get(qid), update, now)
        if merged is None:
            continue
        current[qid] = merged
        written[qid] = merged  # later updates of the same question win

    if written:
        with _table().batch_writer() as batch:
            for qid, row in written.items():
                batch.put_item(Item=_to_ddb({**row, "initiative_id": iid, "sk": f"{ROW_PREFIX}{qid}"}))
    return written


# --- Transcript -------------------------------------------------------------

def append_turn(iid, role, text, card=None, client_turn_id=None):
    """Add a transcript turn (role: user | agent | card). Returns its number (1-based).

    client_turn_id: the client's id for a user/card turn, so a retried request can be recognised (CONTRACT 5.1)."""
    now = _now()
    resp = _table().update_item(
        Key={"initiative_id": iid, "sk": META_SK},
        UpdateExpression="SET #updated_at = :now ADD #turn_count :one",
        ExpressionAttributeNames={"#turn_count": "turn_count", "#updated_at": "updated_at"},
        ExpressionAttributeValues={":one": 1, ":now": now},
        ReturnValues="UPDATED_NEW",
    )
    n = int(resp["Attributes"]["turn_count"])
    item = {"initiative_id": iid, "sk": f"{TURN_PREFIX}{n:05d}", "turn": n,
            "role": role, "text": text, "at": now}
    if card is not None:
        item["card"] = card
    if client_turn_id:
        item["client_turn_id"] = str(client_turn_id)
    _table().put_item(Item=_to_ddb(item))
    return n


def get_turns(iid, limit=50):
    """The latest `limit` turns, oldest first."""
    resp = _table().query(
        KeyConditionExpression=Key("initiative_id").eq(iid) & Key("sk").begins_with(TURN_PREFIX),
        ScanIndexForward=False,
        Limit=limit,
    )
    turns = []
    for item in reversed(resp.get("Items", [])):
        turn = _from_ddb(item)
        turn.pop("initiative_id", None)
        turn.pop("sk", None)
        turns.append(turn)
    return turns


# --- Listing ------------------------------------------------------------------

def list_by_owner(owner_sub):
    """The owner's initiatives (META items), most recently updated first."""
    items = _query_all(
        IndexName=config.INTERVIEW_OWNER_INDEX,
        KeyConditionExpression=Key("owner_sub").eq(owner_sub),
        ScanIndexForward=False,
    )
    return [_from_ddb(i) for i in items if i.get("sk") == META_SK]


def scan_meta(fields=None, **equals):
    """META items of every initiative (a Scan; fine for the MVP), filtered on equal fields and projected to
    `fields` (initiative_id and sk are always included)."""
    from boto3.dynamodb.conditions import Attr

    cond = Attr("sk").eq(META_SK)
    for name, value in equals.items():
        cond = cond & Attr(name).eq(value)
    kwargs = {"FilterExpression": cond}
    if fields:
        wanted = list(dict.fromkeys(("initiative_id", "sk", *fields)))
        names = {f"#f{i}": f for i, f in enumerate(wanted)}
        kwargs["ProjectionExpression"] = ", ".join(names)
        kwargs["ExpressionAttributeNames"] = names
    items, table = [], _table()
    while True:
        resp = table.scan(**kwargs)
        items.extend(resp.get("Items", []))
        if not resp.get("LastEvaluatedKey"):
            return [_from_ddb(i) for i in items]
        kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]
