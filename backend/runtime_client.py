"""Invoke the agent's AgentCore runtimes from Lambda (facade, sweeper, sub-agent invoker).

The runtime entrypoint only registers the work as an async task and returns
{"accepted": true}, so this call is quick. Long work then runs inside the
runtime and reports through the jobs table (and, for sub-agents, back to
Step Functions with the task token).

Runtimes:
  role=None   -> the main runtime (aws_arch_agent)
  role="qa"   -> the sub-agent runtime aws_arch_agent_qa, and so on
"""
import json
import os
import uuid

import boto3
from botocore.config import Config

from agent import config

_client = None
_arn_cache = {}


def _agentcore():
    global _client
    if _client is None:
        _client = boto3.client(
            "bedrock-agentcore",
            region_name=config.PRIMARY_REGION,
            config=Config(connect_timeout=5, read_timeout=60, retries={"total_max_attempts": 1}),
        )
    return _client


def _ssm_param(role):
    if role:
        return f"{config.SUBAGENT_RUNTIME_ARN_PARAM_PREFIX}{role}"
    return config.AGENT_RUNTIME_ARN_PARAM


def runtime_arn(role=None):
    """Runtime ARN from env (main runtime only), else SSM (written by deploy/steps/agentcore.py)."""
    key = role or ""
    if _arn_cache.get(key):
        return _arn_cache[key]
    arn = "" if role else os.environ.get("AGENT_RUNTIME_ARN", "")
    param = _ssm_param(role)
    if not arn:
        try:
            arn = boto3.client("ssm", region_name=config.PRIMARY_REGION).get_parameter(
                Name=param
            )["Parameter"]["Value"]
        except Exception:
            arn = ""
    if not arn:
        what = f"sub-agent runtime for role '{role}'" if role else "agent runtime"
        raise RuntimeError(
            f"The {what} is not deployed yet (no SSM {param}). "
            "Run the pipeline or 'python -m deploy.deploy agentcore'."
        )
    _arn_cache[key] = arn
    return arn


def session_id_for(key):
    """AgentCore session ids must be 33-256 chars; derive a stable one from key."""
    key = str(key or uuid.uuid4())
    sid = f"{key}-{uuid.uuid5(uuid.NAMESPACE_OID, key).hex}"
    return sid[:256]


def invoke(payload, session_key, role=None):
    """Hand a work item to a runtime. Returns the entrypoint's JSON reply."""
    resp = _agentcore().invoke_agent_runtime(
        agentRuntimeArn=runtime_arn(role),
        runtimeSessionId=session_id_for(session_key),
        contentType="application/json",
        accept="application/json",
        payload=json.dumps(payload, default=str).encode("utf-8"),
    )
    body = resp.get("response")
    raw = body.read() if hasattr(body, "read") else body
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8", "replace")
    try:
        return json.loads(raw) if raw else {}
    except Exception:
        return {"raw": raw}
