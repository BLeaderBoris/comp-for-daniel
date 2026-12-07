"""The Power Platform build guide agent: a Strands agent that reads Microsoft Learn and writes a checklist.

Runs on its own AgentCore runtime (aws_arch_agent_pp_guide). backend/interview/pp_guide.py hands it the intake form
and the platform recommendation and validates what comes back; this module only drives the model.

The agent has two tools over Microsoft Learn's public MCP server (config.PP_GUIDE_DOCS_MCP_URL, no sign-in):

    docs_search(query)   microsoft_docs_search: the best matching Learn passages, each with its page URL
    docs_fetch(url)      microsoft_docs_fetch: one learn.microsoft.com page as markdown (cut to FETCH_CHARS)

Every Learn URL the tools returned is collected in `seen`; the guide may link only to those, so no link is invented.
The calls are capped (MAX_SEARCHES / MAX_FETCHES): past the cap a tool tells the model to write the guide.
"""
from __future__ import annotations

import logging
import re
import uuid
from urllib.parse import urlsplit

from agent import config

log = logging.getLogger(__name__)

MAX_TOKENS = 16_000
MAX_SEARCHES = 10
MAX_FETCHES = 8
SEARCH_CHARS = 8_000
FETCH_CHARS = 12_000
LEARN_HOST = "learn.microsoft.com"

_LEARN_URL = re.compile(r"https://learn\.microsoft\.com/[^\s\"'<>)\]}]+")

SYSTEM = """You are a Microsoft Power Platform solution architect. An employee's AI initiative was approved to be built
on Power Platform. Write them a step-by-step build checklist they can follow and tick off, from an empty environment to
a running, governed solution.

How to work:
1. Read the intake form and the platform recommendation. Decide which components this initiative really needs (for
   example a canvas or model-driven app, Power Automate cloud flows, Dataverse tables or SharePoint lists, connectors,
   AI Builder or prompt actions, approvals, Power BI, Copilot Studio as a front end) and which it does not.
2. Use docs_search to find the current Microsoft Learn guidance for each needed component and for governance
   (environments, data loss prevention policies, security roles, solutions and ALM, licensing). Use docs_fetch on the
   few pages the steps lean on most. Prefer how-to pages over overviews.
3. Then write the checklist. Do not call tools after you start writing it.

Rules:
- Every step is one concrete action the employee does, with where to do it (the maker portal, the admin center, ...)
  and what to choose. Tailor it to this initiative: name its tables, columns, flows, screens and approvals from the
  form. Never invent systems, data sources, people or numbers that are not in the form; where the form leaves a choice
  open, say what to decide.
- Respect every restriction in the form (people's data, what must never happen, approvals) and the reviewers'
  conditions: they become steps (e.g. a DLP policy, a security role, an approval step) where they apply.
- Order the steps so each can be done when its turn comes; list in depends_on the step ids it needs first.
- Link only to Microsoft Learn pages that docs_search or docs_fetch returned, with their exact URL; 1 to 3 per step.
- 4 to 8 phases, 15 to 35 steps in all. Mark steps that are useful but not required as optional.
- Write titles and texts in {language}. Keep "how" short: numbered sub-steps in plain text, no markdown headings.

Return ONLY this JSON, no markdown fence:
{{"phases": [{{"id": "short-kebab-id", "title": "...", "steps": [{{
  "id": "short-kebab-id",
  "title": "Imperative, under 12 words",
  "kind": "environment | data | app | flow | ai | security | alm | test | other",
  "why": "One sentence: why this initiative needs it",
  "how": "1. ...\\n2. ...",
  "docs": [{{"title": "Page title", "url": "https://learn.microsoft.com/..."}}],
  "optional": false,
  "depends_on": ["step-id"]
}}]}}]}}"""

RETRY = """That answer was not the JSON the instructions ask for ({error}). Return the whole checklist again as that
JSON only, with no other text."""


def normalize_url(url: str) -> str:
    """The form two Learn URLs are compared in: https, lower-case host and path, no query, fragment or trailing '/'."""
    parts = urlsplit((url or "").strip())
    return f"https://{parts.netloc.lower()}{parts.path.rstrip('/').lower()}"


def is_learn_url(url: str) -> bool:
    parts = urlsplit((url or "").strip())
    return parts.scheme == "https" and parts.netloc.lower() == LEARN_HOST


class Docs:
    """The two Learn tools over one MCP session, with their call budgets and the URLs they returned."""

    def __init__(self, client):
        self.client = client
        self.seen: set[str] = set()
        self.searches = 0
        self.fetches = 0

    def _call(self, name: str, arguments: dict, limit: int) -> str:
        result = self.client.call_tool_sync(tool_use_id=f"pp-{uuid.uuid4().hex[:12]}", name=name, arguments=arguments)
        text = "\n".join(c.get("text", "") for c in (result or {}).get("content") or [] if isinstance(c, dict))
        if (result or {}).get("status") == "error":
            return f"The docs service returned an error: {text[:500]}"
        self.seen.update(normalize_url(u) for u in _LEARN_URL.findall(text))
        return text[:limit]

    def search(self, query: str) -> str:
        if self.searches >= MAX_SEARCHES:
            return "Search limit reached. Write the checklist now from what you found."
        self.searches += 1
        try:
            return self._call("microsoft_docs_search", {"query": str(query)[:300]}, SEARCH_CHARS)
        except Exception as exc:  # noqa: BLE001 - the model can carry on with what it has
            log.warning("pp_guide: docs search failed: %s", exc)
            return "The search failed. Try another query or write the checklist from what you found."

    def fetch(self, url: str) -> str:
        if not is_learn_url(url):
            return f"Only {LEARN_HOST} pages can be fetched."
        if self.fetches >= MAX_FETCHES:
            return "Fetch limit reached. Write the checklist now from what you found."
        self.fetches += 1
        try:
            text = self._call("microsoft_docs_fetch", {"url": url}, FETCH_CHARS)
        except Exception as exc:  # noqa: BLE001
            log.warning("pp_guide: docs fetch failed for %s: %s", url, exc)
            return "The page could not be read. Use the search results instead."
        self.seen.add(normalize_url(url))
        return text


def _tools(docs: Docs) -> list:
    from strands import tool

    @tool
    def docs_search(query: str) -> str:
        """Search Microsoft Learn. Returns the best matching passages, each with its page title and URL.

        Args:
            query: What to look for, e.g. "Power Automate approval flow start and wait for an approval".
        """
        return docs.search(query)

    @tool
    def docs_fetch(url: str) -> str:
        """Read one Microsoft Learn page (learn.microsoft.com) as markdown.

        Args:
            url: The page URL, as docs_search returned it.
        """
        return docs.fetch(url)

    return [docs_search, docs_fetch]


def _http_transport():
    """The MCP streamable-HTTP client: mcp 2 calls it streamable_http_client, mcp 1 streamablehttp_client."""
    try:
        from mcp.client.streamable_http import streamable_http_client
        return streamable_http_client
    except ImportError:
        from mcp.client.streamable_http import streamablehttp_client
        return streamablehttp_client


def _model(max_tokens, effort, model_id=None):
    """The Strands Bedrock model (streaming Converse), with the reasoning effort when one is set."""
    from botocore.config import Config as BotocoreConfig
    from strands.models.bedrock import BedrockModel

    fields = {"reasoning": {"effort": effort}} if effort else None
    kwargs = dict(
        model_id=model_id or config.MODEL_ID,
        region_name=config.PRIMARY_REGION,
        streaming=True,
        max_tokens=max_tokens,
        boto_client_config=BotocoreConfig(
            connect_timeout=10,
            read_timeout=config.BEDROCK_READ_TIMEOUT,
            retries={"max_attempts": 4, "mode": "adaptive"},
        ),
    )
    if fields:
        kwargs["additional_request_fields"] = fields
    return BedrockModel(**kwargs)


def write(brief: str, language: str, parse) -> tuple[dict, set[str]]:
    """Run the agent over `brief` (the form and the recommendation). Returns the parsed checklist and the Learn URLs
    the tools returned. `parse(text)` turns the answer into a dict or raises ValueError; a bad answer is asked for
    again once, in the same conversation (the docs it read are still in context)."""
    from strands import Agent
    from strands.tools.mcp import MCPClient

    client = MCPClient(lambda: _http_transport()(config.PP_GUIDE_DOCS_MCP_URL))
    with client:
        docs = Docs(client)
        agent = Agent(
            model=_model(MAX_TOKENS, config.PP_GUIDE_REASONING_EFFORT, config.PP_GUIDE_MODEL_ID),
            system_prompt=SYSTEM.format(language="Hebrew" if language == "he" else "English"),
            tools=_tools(docs),
            callback_handler=None,
        )
        answer = str(agent(brief))
        try:
            return parse(answer), docs.seen
        except ValueError as exc:
            log.warning("pp_guide: bad answer, asking again: %s", exc)
            return parse(str(agent(RETRY.format(error=exc)))), docs.seen
