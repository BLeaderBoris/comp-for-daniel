"""Configuration for the AI initiative component (the settings it reads, taken from the host app's agent/config.py).

Every value can be overridden with an environment variable of the same name.
"""
import os

# --- Region / account ---------------------------------------------------
PRIMARY_REGION = os.environ.get("PRIMARY_REGION", "eu-west-1")
# AWS_REGION is injected automatically inside Lambda.
REGION = os.environ.get("AWS_REGION", PRIMARY_REGION)

# --- Bedrock models ------------------------------------------------------
MODEL_ID = os.environ.get("MODEL_ID", "global.openai.gpt-6.1-sol")
APP_MODEL_ID = os.environ.get("APP_MODEL_ID", "global.openai.gpt-6.1-sol")
# Seconds between streamed chunks before a Bedrock call times out (the build-guide agent).
BEDROCK_READ_TIMEOUT = int(os.environ.get("BEDROCK_READ_TIMEOUT", "600"))

# AI interview answer ledger: META / Q#<id> / TURN#<n> items per initiative.
INTERVIEW_TABLE = os.environ.get("INTERVIEW_TABLE", "ai_initiatives")
INTERVIEW_OWNER_INDEX = "by_owner"

# --- AgentCore runtime (only the Power Platform build guide uses it) -------
AGENT_RUNTIME_NAME = os.environ.get("AGENT_RUNTIME_NAME", "aws_arch_agent")
AGENT_RUNTIME_ARN_PARAM = os.environ.get("AGENT_RUNTIME_ARN_PARAM", "/arch-agent/agent_runtime_arn")
SUBAGENT_RUNTIME_ARN_PARAM_PREFIX = "/arch-agent/subagent_runtime_arn/"

# --- File uploads ---------------------------------------------------------
# S3 bucket where uploaded files and extracted text are stored.
UPLOADS_BUCKET = os.environ.get("UPLOADS_BUCKET", "")

# --- AI Initiative Interview LLM (backend/interview/llm.py) ---------------
# Extract and reply calls use the faster app model by default. Short replies
# fall back to a deterministic template after INTERVIEW_REPLY_TIMEOUT_S.
INTERVIEW_MODEL_ID = os.environ.get("INTERVIEW_MODEL_ID", APP_MODEL_ID)
INTERVIEW_REASONING_EFFORT = os.environ.get("INTERVIEW_REASONING_EFFORT", "low")
INTERVIEW_REPLY_TIMEOUT_S = float(os.environ.get("INTERVIEW_REPLY_TIMEOUT_S", "8"))

# --- AI Initiative Interview phase 2: routing, review, PDF (session 10) ---
# POC: email is off. Setting a sender turns on owner/employee emails (backend/interview/notify.py); the
# facade role would also need ses:SendEmail, which it does not have now.
INTERVIEW_SENDER_EMAIL = os.environ.get("INTERVIEW_SENDER_EMAIL", "")
# Base URL of the web app for links in emails; else read from this SSM parameter.
INTERVIEW_APP_URL = os.environ.get("INTERVIEW_APP_URL", "")
INTERVIEW_APP_URL_PARAM = "/arch-agent/interview_app_url"
# Cognito groups: reviewers (BU AI champions) and the central AI team (CoE).
INTERVIEW_REVIEWER_GROUP = os.environ.get("INTERVIEW_REVIEWER_GROUP", "ai-reviewers")
INTERVIEW_COE_GROUP = os.environ.get("INTERVIEW_COE_GROUP", "ai-coe")
# One-question owner requests: days a link stays valid.
INTERVIEW_REQUEST_DAYS = int(os.environ.get("INTERVIEW_REQUEST_DAYS", "14"))
# PDF summaries are written to the uploads bucket under this prefix.
INTERVIEW_PDF_PREFIX = "interview-pdf/"

# --- AI Initiative: platform recommendation + Copilot prompts --------------
# backend/interview/classify.py and prompts.py: one longer call each, run in an async invoke of this Lambda.
INTERVIEW_CLASSIFY_MODEL_ID = os.environ.get("INTERVIEW_CLASSIFY_MODEL_ID", INTERVIEW_MODEL_ID)
INTERVIEW_CLASSIFY_REASONING_EFFORT = os.environ.get("INTERVIEW_CLASSIFY_REASONING_EFFORT", "medium")
# backend/interview/similar.py: one Haiku call per submit that compares the idea with the company's other initiatives.
# Bedrock inference profile of Claude Haiku 5.5 (EU cross-region); check the exact ID in the Bedrock console.
INTERVIEW_SIMILAR_MODEL_ID = os.environ.get("INTERVIEW_SIMILAR_MODEL_ID", "eu.anthropic.claude-haiku-5-5")
# Bedrock guardrail (PROMPT_ATTACK filter) applied to employee free text (backend/interview/shield.py).
# Empty: no check (local runs and tests).
INTERVIEW_GUARDRAIL_ID = os.environ.get("INTERVIEW_GUARDRAIL_ID", "")
INTERVIEW_GUARDRAIL_VERSION = os.environ.get("INTERVIEW_GUARDRAIL_VERSION", "DRAFT")

# --- AI Initiative: the Power Platform build guide ----------------------------
# An approved Power Platform initiative gets a step-by-step checklist (backend/interview/pp_guide.py), written by a
# Strands agent (agent/pp_guide.py) that reads Microsoft Learn through its public MCP server. It runs on its own
# AgentCore runtime, aws_arch_agent_pp_guide (AGENT_ROLE=pp_guide), whose role may only call Bedrock and write the
# guide on the initiative.
PP_GUIDE_ROLE = "pp_guide"
PP_GUIDE_MODEL_ID = os.environ.get("PP_GUIDE_MODEL_ID", MODEL_ID)
PP_GUIDE_REASONING_EFFORT = os.environ.get("PP_GUIDE_REASONING_EFFORT", "medium")
PP_GUIDE_DOCS_MCP_URL = os.environ.get("PP_GUIDE_DOCS_MCP_URL", "https://learn.microsoft.com/api/mcp")
# A guide still "pending" after this long is treated as failed (the runtime died), so the employee can try again.
PP_GUIDE_STALE_S = int(os.environ.get("PP_GUIDE_STALE_S", "1200"))
