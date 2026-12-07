# AI Initiative component

This is a self-contained feature, frontend and backend, meant to be integrated into an existing app. It adds two tabs:

- **Request a new AI initiative** (`/interview`): an employee describes an AI idea in a guided chat with question cards, in Hebrew or English. When they submit, the app gives the idea a tier and a risk view, recommends a platform (Copilot agent, Power Platform, or a custom AWS app), finds similar initiatives, writes ready-to-paste Copilot prompts, and, once the idea is approved for Power Platform, writes a step-by-step build guide.
- **Review AI initiatives** (`/interview-review`): the console where reviewers (scoped to their department) and the central AI team (CoE) decide, prioritise, override the tier, ask the owner questions, and collect specialist sign-offs. Owners and specialists answer through public, token-protected links (`OwnerAnswerPage`).

`README.md` covers the integration in detail: routes, the AWS resources the host must provide, IAM, and frontend wiring.

## Layout

- `backend/interview/`: the backend logic. `orchestrator.py` runs the interview, `planner.py` picks the next question, `ledger.py` stores answers in DynamoDB, `review.py` and `router.py` run the review console and owner requests, and `llm.py`, `classify.py`, `similar.py` and `prompts.py` make the LLM calls.
- `backend/api.py`: the HTTP routes. The host's Lambda handler calls `handle(event)` first and falls through to its own routes when it returns `None`.
- `agent/config.py`: every setting, overridable with an environment variable of the same name.
- `agent/knowledge/interview/`: the interview content (questions, modules, patterns, company packs, the system prompts in `guidance/`, and he/en UI text). Change content here, not in code.
- `agent/pp_guide.py`: the Strands agent that writes the Power Platform build guide.
- `frontend/src/features/interview` and `frontend/src/features/interview-review`: the two tabs (React 18, TypeScript, Tailwind, TanStack Query; imports use the `@` → `src` alias).

## It makes LLM calls to Amazon Bedrock

All model calls go to **Amazon Bedrock** in `PRIMARY_REGION` (default `eu-west-1`) through boto3 `bedrock-runtime`. The component needs network access to Bedrock and an IAM role with `bedrock:InvokeModel` and `bedrock:InvokeModelWithResponseStream` on these models. The Converse API is authorized by those two actions; there is no separate `bedrock:Converse` action. The models must be enabled in the account.

| What | Code | Setting (env var) | Default model | Reasoning effort | Max tokens |
|---|---|---|---|---|---|
| Interview turns: pull answers out of the employee's message (tool use) and write the short chat reply; also describes uploaded screenshots | `backend/interview/llm.py`, `parsers/image.py` | `INTERVIEW_MODEL_ID` | `global.openai.gpt-6.1-sol` (OpenAI GPT 6.1 "sol", global cross-region inference profile) | `INTERVIEW_REASONING_EFFORT` = `low` | 4,000 extract / 2,000 reply |
| Platform recommendation (Copilot agent / Power Platform / AWS custom app) | `backend/interview/classify.py` | `INTERVIEW_CLASSIFY_MODEL_ID` | same as `INTERVIEW_MODEL_ID` | `INTERVIEW_CLASSIFY_REASONING_EFFORT` = `medium` | 6,000 |
| Copilot prompts for Copilot-agent ideas | `backend/interview/prompts.py` (via `classify.complete`) | `INTERVIEW_CLASSIFY_MODEL_ID` | same as above | `medium` | 6,000 |
| Similar initiatives: compares a new idea with the company's other initiatives | `backend/interview/similar.py` | `INTERVIEW_SIMILAR_MODEL_ID` | `eu.anthropic.claude-haiku-5-5` (Claude Haiku 5.5, EU cross-region inference profile) | none | 2,000 |
| Power Platform build guide: a Strands agent with the Microsoft Learn MCP server as its tool | `agent/pp_guide.py` | `PP_GUIDE_MODEL_ID` | `MODEL_ID` = `global.openai.gpt-6.1-sol` | `PP_GUIDE_REASONING_EFFORT` = `medium` | 16,000 (streaming) |

Notes on the calls:

- They use the Bedrock **Converse** API (`converse`, or streaming through Strands `BedrockModel` for the build guide). Switching models is a config change, as long as the new model supports Converse and tool use.
- The reasoning effort goes in `additionalModelRequestFields: {"reasoning": {"effort": ...}}`. If a model rejects that field, `llm.py` and `classify.py` retry once without it and remember not to send it to that model again.
- Interview replies have a time budget (`INTERVIEW_REPLY_TIMEOUT_S`, 8 s). When the model is late, a deterministic template reply is used, so the chat never stalls.
- The recommendation, similar-initiatives check and Copilot prompts take longer than an API response should. They run in an async self-invoke of the same Lambda (`backend/interview/background.py`), which needs `lambda:InvokeFunction` on the function itself. Without `AWS_LAMBDA_FUNCTION_NAME` (local runs) they run inline.
- The build guide runs outside the Lambda, on its own AgentCore runtime (`backend/runtime_client.py` → `backend.interview.pp_guide.run_job`). It also needs outbound HTTPS to `https://learn.microsoft.com/api/mcp` (`PP_GUIDE_DOCS_MCP_URL`).
- The Bedrock model IDs are cross-region inference profiles. Check the exact IDs available in the target account's Bedrock console and set the env vars if they differ.

Two more AWS AI services, which are not LLMs:

- **Bedrock Guardrails** (`backend/interview/shield.py`): every free-text message from employees and owners is checked with `ApplyGuardrail` using a guardrail that has the PROMPT_ATTACK filter (`INTERVIEW_GUARDRAIL_ID`, `INTERVIEW_GUARDRAIL_VERSION`). If the ID is empty, the check is skipped. IAM: `bedrock:ApplyGuardrail`.
- **Amazon Comprehend** (`backend/interview/pii_scan.py`): uploaded files are scanned for personal data before any of their text reaches an LLM. IAM: `comprehend:DetectPiiEntities` and `comprehend:ContainsPiiEntities`.

## Working on it

- Backend tests: `python -m pytest tests`. They never call AWS. `tests/conftest.py` sets fake credentials and an unreachable endpoint, and the LLM is scripted in the tests, so a call a test forgot to mock fails at once. The Hebrew PDF test needs the DejaVu Sans font installed.
- Frontend: `npx tsc -p tsconfig.app.json --noEmit` and `npx vitest run`. `VITE_INTERVIEW_MOCK=1` and `VITE_REVIEW_MOCK=1` run the tabs on in-browser mocks in dev.
- Every user-facing string exists in both Hebrew and English (`agent/knowledge/interview/i18n/`, `frontend/src/features/*/i18n.ts`, `interview-review/strings/`). Add both when adding text. Review calls send `lang`, so the server writes reviewer-facing text in the console's language.
- Reviewer access comes from the Cognito groups `ai-reviewers` and `ai-coe` (`INTERVIEW_REVIEWER_GROUP`, `INTERVIEW_COE_GROUP`) and the `custom:department` claim. With another identity provider, adapt `_claims` and `_groups` in `backend/api.py` and `frontend/src/lib/auth.ts`.
