"""The one helper the component uses from the host app's jobs module: a shared DynamoDB resource (backend/interview/ledger.py)."""
import boto3

from agent import config

_ddb = None


def _ddb_resource():
    global _ddb
    if _ddb is None:
        _ddb = boto3.resource("dynamodb", region_name=config.REGION)
    return _ddb
