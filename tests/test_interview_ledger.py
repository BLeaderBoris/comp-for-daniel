"""Tests for the AI interview answer ledger (backend.interview.ledger), the
facade policy that grants it, and the ai_initiatives deploy step.

An in-memory FakeTable stands in for DynamoDB, so nothing touches AWS.
Run from the repo root:

    python -m pytest tests/test_interview_ledger.py -q
"""
import json
import re
import unittest
from decimal import Decimal
from unittest import mock

from botocore.exceptions import ClientError

from agent import config
from backend.interview import ledger, planner


class FakeTable:
    """In-memory boto3 Table keyed by (initiative_id, sk), with the by_owner GSI."""

    def __init__(self):
        self.items = {}

    @staticmethod
    def _key(mapping):
        return (mapping["initiative_id"], mapping["sk"])

    @staticmethod
    def _check_numbers(obj):
        if isinstance(obj, float):
            raise TypeError("Float types are not supported. Use Decimal types instead.")
        if isinstance(obj, dict):
            for v in obj.values():
                FakeTable._check_numbers(v)
        if isinstance(obj, list):
            for v in obj:
                FakeTable._check_numbers(v)

    def put_item(self, Item, ConditionExpression=None):
        self._check_numbers(Item)
        key = self._key(Item)
        if ConditionExpression == "attribute_not_exists(initiative_id)" and key in self.items:
            raise ClientError({"Error": {"Code": "ConditionalCheckFailedException"}}, "PutItem")
        self.items[key] = dict(Item)

    def get_item(self, Key, **_kwargs):
        item = self.items.get(self._key(Key))
        return {"Item": dict(item)} if item is not None else {}

    def update_item(self, Key, UpdateExpression, ExpressionAttributeNames,
                    ExpressionAttributeValues, ReturnValues="NONE"):
        self._check_numbers(ExpressionAttributeValues)
        item = self.items.setdefault(self._key(Key), dict(Key))
        touched = []
        for clause, body in re.findall(r"(SET|ADD)\s+(.*?)(?=\s+(?:SET|ADD)\s+|$)", UpdateExpression):
            for part in body.split(","):
                part = part.strip()
                if clause == "SET":
                    left, right = (p.strip() for p in part.split("="))
                    attr = ExpressionAttributeNames[left]
                    item[attr] = ExpressionAttributeValues[right]
                else:
                    left, right = part.split()
                    attr = ExpressionAttributeNames[left]
                    item[attr] = item.get(attr, 0) + ExpressionAttributeValues[right]
                touched.append(attr)
        if ReturnValues == "ALL_NEW":
            return {"Attributes": dict(item)}
        if ReturnValues == "UPDATED_NEW":
            return {"Attributes": {a: item[a] for a in touched}}
        return {}

    @staticmethod
    def _matches(cond, item):
        expr = cond.get_expression()
        op, values = expr["operator"], expr["values"]
        if op == "AND":
            return all(FakeTable._matches(c, item) for c in values)
        attr, value = values[0].name, values[1]
        if op == "=":
            return item.get(attr) == value
        if op == "begins_with":
            return str(item.get(attr, "")).startswith(value)
        raise NotImplementedError(op)

    def query(self, KeyConditionExpression, IndexName=None, ScanIndexForward=True,
              Limit=None, ExclusiveStartKey=None):
        if IndexName is None:
            matches = [i for i in self.items.values() if self._matches(KeyConditionExpression, i)]
            matches.sort(key=lambda i: i["sk"], reverse=not ScanIndexForward)
        else:
            assert IndexName == "by_owner", IndexName
            # GSI: only items that carry both index key attributes are projected.
            matches = [i for i in self.items.values()
                       if "owner_sub" in i and "updated_at" in i
                       and self._matches(KeyConditionExpression, i)]
            matches.sort(key=lambda i: i["updated_at"], reverse=not ScanIndexForward)
        if Limit is not None:
            matches = matches[:Limit]
        return {"Items": [dict(i) for i in matches]}

    def batch_writer(self):
        table = self

        class _Writer:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def put_item(self, Item):
                table.put_item(Item=Item)

        return _Writer()


OWNER = {"sub": "user-1", "name": "Dana Cohen", "email": "dana@example.com"}


class LedgerTestCase(unittest.TestCase):
    def setUp(self):
        self.table = FakeTable()
        p = mock.patch.object(ledger, "_table", return_value=self.table)
        p.start()
        self.addCleanup(p.stop)
        # Deterministic, strictly increasing timestamps.
        self._clock = iter(f"2026-11-17T10:{m:02d}:{s:02d}Z" for m in range(60) for s in range(60))
        c = mock.patch.object(ledger, "_now", side_effect=lambda: next(self._clock))
        c.start()
        self.addCleanup(c.stop)


class CreateAndMetaTest(LedgerTestCase):
    def test_create_then_get_meta(self):
        iid = ledger.create_initiative(OWNER, "default", "default")
        self.assertRegex(iid, r"^AIN-\d{4}-[A-Z2-7]{6}$")
        meta = ledger.get_meta(iid)
        self.assertEqual(meta["status"], "draft")
        self.assertEqual(meta["turn_count"], 0)
        self.assertIsNone(meta["language"])
        self.assertEqual(meta["owner_sub"], "user-1")
        self.assertEqual(meta["owner_name"], "Dana Cohen")
        self.assertEqual(meta["owner_email"], "dana@example.com")
        self.assertEqual(meta["company_id"], "default")
        self.assertEqual(meta["policy_pack"], "default")

    def test_get_meta_missing(self):
        self.assertIsNone(ledger.get_meta("AIN-2026-NOPE00"))

    def test_create_retries_on_id_collision(self):
        ids = iter(["AIN-2026-AAAAAA", "AIN-2026-AAAAAA", "AIN-2026-BBBBBB"])
        with mock.patch.object(ledger, "_new_id", side_effect=lambda: next(ids)):
            self.assertEqual(ledger.create_initiative(OWNER, "c", "p"), "AIN-2026-AAAAAA")
            self.assertEqual(ledger.create_initiative(OWNER, "c", "p"), "AIN-2026-BBBBBB")

    def test_update_meta_sets_updated_at(self):
        iid = ledger.create_initiative(OWNER, "default", "default")
        before = ledger.get_meta(iid)["updated_at"]
        meta = ledger.update_meta(iid, tier=3, tier_provisional=False, language="he")
        self.assertEqual(meta["tier"], 3)
        self.assertFalse(meta["tier_provisional"])
        self.assertEqual(meta["language"], "he")
        self.assertGreater(meta["updated_at"], before)
        self.assertEqual(ledger.get_meta(iid)["tier"], 3)


class UpsertTest(LedgerTestCase):
    def setUp(self):
        super().setUp()
        self.iid = ledger.create_initiative(OWNER, "default", "default")

    def test_upsert_then_history(self):
        ledger.upsert_rows(self.iid, [
            {"question_id": "US1", "value": "one team", "status": "inferred", "source": "pattern",
             "confidence": 0.7, "evidence": {"turn": 1, "quote": "my team"}},
        ])
        ledger.upsert_rows(self.iid, [
            {"question_id": "US1", "value": "two teams", "status": "confirmed", "source": "user_message",
             "confidence": 1.0, "evidence": {"turn": 3, "quote": "actually it's for two teams"}},
        ])
        row = ledger.get_ledger(self.iid)["US1"]
        self.assertEqual(row["value"], "two teams")
        self.assertEqual(row["status"], "confirmed")
        self.assertEqual(len(row["history"]), 1)
        self.assertEqual(row["history"][0]["value"], "one team")
        self.assertEqual(row["history"][0]["status"], "inferred")
        self.assertEqual(row["history"][0]["source"], "pattern")
        self.assertIsNotNone(row["history"][0]["at"])

    def test_a_later_card_or_a_reopen_keeps_the_earlier_ask_counted(self):
        # M5.1 asked on its own card, then filled again by the system picker, then reopened: both asks still count.
        ledger.upsert_rows(self.iid, [{"question_id": "M5.1", "value": "read_only", "status": "confirmed",
                                       "source": "card", "evidence": {"card_id": "choice:M5.1", "turn": 4}}])
        ledger.upsert_rows(self.iid, [{"question_id": "M5.1", "value": "read_write", "status": "confirmed",
                                       "source": "card", "evidence": {"card_id": "system_picker:CP3", "turn": 6}},
                                      {"question_id": "CP3", "value": ["sharepoint"], "status": "confirmed",
                                       "source": "card", "evidence": {"card_id": "system_picker:CP3", "turn": 6}}])
        self.assertEqual(planner.questions_asked(ledger.get_ledger(self.iid)), 2)
        ledger.upsert_rows(self.iid, [{"question_id": "M5.1", "value": None, "status": "empty",
                                       "source": "user_message", "evidence": None}])
        rows = ledger.get_ledger(self.iid)
        self.assertEqual(rows["M5.1"]["asks"], ["card:choice:M5.1", "card:system_picker:CP3"])
        self.assertEqual(planner.questions_asked(rows), 2)

    def test_same_value_adds_no_history(self):
        row = {"question_id": "SN1", "value": "no", "status": "inferred", "source": "pattern"}
        ledger.upsert_rows(self.iid, [row])
        ledger.upsert_rows(self.iid, [dict(row, confidence=0.8)])
        self.assertEqual(ledger.get_ledger(self.iid)["SN1"]["history"], [])

    def test_confirmed_not_downgraded(self):
        ledger.upsert_rows(self.iid, [
            {"question_id": "SN1", "value": "no", "status": "confirmed", "source": "card"},
        ])
        written = ledger.upsert_rows(self.iid, [
            {"question_id": "SN1", "value": "yes", "status": "inferred", "source": "pattern"},
            {"question_id": "SN2", "value": "no", "status": "needs_confirmation", "source": "lookup"},
        ])
        self.assertNotIn("SN1", written)
        rows = ledger.get_ledger(self.iid)
        self.assertEqual(rows["SN1"]["value"], "no")
        self.assertEqual(rows["SN1"]["status"], "confirmed")
        self.assertEqual(rows["SN1"]["history"], [])
        self.assertEqual(rows["SN2"]["status"], "needs_confirmation")

    def test_confirmed_changed_by_override_source(self):
        ledger.upsert_rows(self.iid, [
            {"question_id": "SN1", "value": "no", "status": "confirmed", "source": "card"},
        ])
        ledger.upsert_rows(self.iid, [
            {"question_id": "SN1", "value": "yes", "status": "confirmed", "source": "reviewer"},
        ])
        row = ledger.get_ledger(self.iid)["SN1"]
        self.assertEqual(row["value"], "yes")
        self.assertEqual(row["history"][0]["value"], "no")

    def test_uses_passed_ledger(self):
        ledger.upsert_rows(self.iid, [
            {"question_id": "SN1", "value": "no", "status": "confirmed", "source": "card"},
        ])
        current = ledger.get_ledger(self.iid)
        with mock.patch.object(ledger, "get_ledger", side_effect=AssertionError("should not query")):
            ledger.upsert_rows(self.iid, [
                {"question_id": "SN1", "value": "yes", "status": "inferred", "source": "pattern"},
            ], ledger=current)
        self.assertEqual(ledger.get_ledger(self.iid)["SN1"]["value"], "no")

    def test_ledger_excludes_meta_and_turns(self):
        ledger.upsert_rows(self.iid, [{"question_id": "A1", "value": 1, "status": "inferred", "source": "pattern"}])
        ledger.append_turn(self.iid, "user", "hi")
        self.assertEqual(list(ledger.get_ledger(self.iid)), ["A1"])

    def test_decimal_round_trip(self):
        ledger.upsert_rows(self.iid, [
            {"question_id": "VL2", "value": 2.5, "status": "inferred", "source": "user_message",
             "confidence": 0.85, "evidence": {"turn": 2, "quote": "about 2.5 hours"},
             "extra": [1.25, {"n": 3}]},
        ])
        stored = self.table.items[(self.iid, "Q#VL2")]
        self.assertIsInstance(stored["confidence"], Decimal)
        self.assertIsInstance(stored["value"], Decimal)
        row = ledger.get_ledger(self.iid)["VL2"]
        self.assertEqual(row["value"], 2.5)
        self.assertIsInstance(row["confidence"], float)
        self.assertEqual(row["confidence"], 0.85)
        self.assertEqual(row["evidence"]["turn"], 2)
        self.assertIsInstance(row["evidence"]["turn"], int)
        self.assertEqual(row["extra"], [1.25, {"n": 3}])
        json.dumps(row)  # plain JSON types only


class TurnsTest(LedgerTestCase):
    def test_turns_ordered_and_limited(self):
        iid = ledger.create_initiative(OWNER, "default", "default")
        for i in range(12):
            role = "user" if i % 2 == 0 else "agent"
            n = ledger.append_turn(iid, role, f"msg {i}")
            self.assertEqual(n, i + 1)
        card = {"id": "confirm-1", "rows": ["SN1"], "score": 0.5}
        self.assertEqual(ledger.append_turn(iid, "card", "", card=card), 13)

        turns = ledger.get_turns(iid)
        self.assertEqual([t["turn"] for t in turns], list(range(1, 14)))
        self.assertEqual(turns[0]["text"], "msg 0")
        self.assertEqual(turns[-1]["card"], card)
        self.assertNotIn("sk", turns[0])

        last3 = ledger.get_turns(iid, limit=3)
        self.assertEqual([t["turn"] for t in last3], [11, 12, 13])
        self.assertEqual(ledger.get_meta(iid)["turn_count"], 13)


class ListByOwnerTest(LedgerTestCase):
    def test_list_by_owner(self):
        a = ledger.create_initiative(OWNER, "default", "default")
        b = ledger.create_initiative(OWNER, "default", "default")
        ledger.create_initiative({"sub": "someone-else", "name": "X", "email": "x@example.com"}, "d", "d")
        ledger.upsert_rows(a, [{"question_id": "Q1", "value": "v", "status": "inferred", "source": "pattern"}])
        ledger.append_turn(a, "user", "hello")  # bumps a's updated_at past b's

        items = ledger.list_by_owner("user-1")
        self.assertEqual([i["initiative_id"] for i in items], [a, b])
        self.assertTrue(all(i["sk"] == "META" for i in items))
        self.assertEqual(ledger.list_by_owner("nobody"), [])


if __name__ == "__main__":
    unittest.main()
