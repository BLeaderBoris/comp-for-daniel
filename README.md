# AI Initiative component

The two AI-initiative tabs, frontend and backend, taken out of the `aws-agent` app so they can be integrated into another app:

- **Request a new AI initiative** (`/interview`): an employee describes an AI idea in a guided chat with cards (he/en). It ends with a tier, a risk view, a platform recommendation (Copilot agent / Power Platform / custom AWS app), similar initiatives, Copilot prompts, and a Power Platform build guide once the idea is approved.
- **Review AI initiatives** (`/interview-review`): the console where reviewers and the central AI team (CoE) decide, prioritise, override the tier, ask the owner questions, and collect specialist sign-offs.

This folder has only the code. Infrastructure (tables, buckets, IAM, API Gateway, deploy scripts) is described below so the host app can provide it.

The folder layout matches the original repo (`backend/`, `agent/`, `frontend/src/...`), so imports such as `from backend.interview import ...`, `from agent import config` and `@/components/ui/button` work unchanged.

## Layout

```
backend/
  interview/            the component's backend (orchestrator, planner, ledger, review, router, uploads, pdf, ...)
  api.py                the HTTP routes (taken out of the host's lambda_handler.py); handle(event) / handler(event, ctx)
  jobs.py               shim: the one helper the component used from the host (_ddb_resource)
  runtime_client.py     invokes an AgentCore runtime (used only for the Power Platform build guide)
agent/
  config.py             only the settings this component reads (env-var overridable)
  pp_guide.py           the Strands agent that writes the Power Platform build guide (reads Microsoft Learn via MCP)
  knowledge/interview/  the interview's content: questions, modules, patterns, packs, prompts, i18n (YAML / Markdown)
tests/                  pytest suite (486 tests) + fixtures
frontend/
  src/features/interview/          the request tab (InterviewPage, cards, upload, result, Copilot prompts, PP guide)
  src/features/interview-review/   the review tab (ReviewPage, dashboard, detail, decision brief, sign-offs) + OwnerAnswerPage
  src/features/chat/               Composer, Markdown, MessageList: shared chat pieces the interview chat reuses
  src/components/ui/               shadcn-style primitives the tabs use
  src/lib/                         api.ts (trimmed to the component's calls), auth.ts (Cognito), modes.ts (the two nav
                                   entries), queryClient.ts, utils.ts, rtl.ts, types.ts
  src/index.css, tailwind.config.js   design tokens the components rely on
  package.json, vite.config.ts, tsconfig.app.json   reference for dependencies, the @ alias and the test setup
```

## Backend integration

The API is one Lambda behind API Gateway with a Cognito authorizer. In the host's Lambda handler, call the component first:

```python
from backend import api as ai_initiative

def handler(event, context):
    resp = ai_initiative.handle(event)
    if resp is not None:
        return resp
    ...  # the host's own routes
```

`handle` covers:

| Request | What |
|---|---|
| `GET /api?interview=<id>` / `?interviews=mine[&lang=he]` | resume one initiative / list the caller's |
| `POST /api {"action": "interview_*", ...}` | start, turn, card answer, submit, uploads, language, edit, Copilot prompts, PP guide, reply, re-assess, PDF, declare, continue |
| `POST /api {"action": "review_*", "lang": "he"\|"en", ...}` | the review console (list, get, decide, prioritise, sign-off, override tier, ask, request link, classify, similar) |
| `GET /api-public?owner_request=<token>`, `POST /api-public {"action": "interview_owner_answer" \| "interview_signoff"}` | public, token-protected owner answers and specialist sign-offs (no login) |
| `{"__interview_job__": ...}` events | the async self-invoke for the long LLM jobs (backend/interview/background.py) |

Identity comes from the Cognito claims: `sub`, `email`, `name` (or `given_name` + `family_name`), `cognito:username`, `custom:department`, `cognito:groups`. If the host uses a different identity provider, change `_claims` and `_groups` in `backend/api.py`.

The **Power Platform build guide** runs outside the Lambda: `backend/interview/pp_guide.py` invokes an AgentCore runtime with `{"__pp_guide__": true, ...}` through `runtime_client.py`, and that runtime calls `backend.interview.pp_guide.run_job(payload)`, which uses `agent/pp_guide.py` (Strands + the Microsoft Learn MCP server). The host can run `run_job` anywhere a long job can run (a worker, a queue consumer) and swap `runtime_client.invoke` for its own dispatch.

## AWS resources the host must provide

Names are defaults from `agent/config.py`; each can be changed through an environment variable.

- **DynamoDB table** `INTERVIEW_TABLE` (`ai_initiatives`): pay-per-request, key `initiative_id` (S, hash) + `sk` (S, range); GSI `by_owner` on `owner_sub` (S, hash) + `updated_at` (S, range), projection ALL; TTL attribute `ttl`; point-in-time recovery on.
- **S3 bucket** `UPLOADS_BUCKET`: uploads under `uploads/interview/`, PDF summaries under `interview-pdf/`. The browser PUTs to presigned URLs, so it needs CORS for PUT.
- **Bedrock**: the models in `INTERVIEW_MODEL_ID`, `INTERVIEW_CLASSIFY_MODEL_ID`, `INTERVIEW_SIMILAR_MODEL_ID` and `PP_GUIDE_MODEL_ID`, plus a guardrail with the PROMPT_ATTACK filter (`INTERVIEW_GUARDRAIL_ID` / `_VERSION`; empty turns the check off).
- **Cognito groups**: `ai-reviewers` (reviewers, scoped to their `custom:department`) and `ai-coe` (the central AI team, sees everything).
- **API Gateway**: `/api` with the Cognito authorizer; `/api-public` without it (API key only), for the owner and sign-off links.
- **Lambda IAM role**: DynamoDB GetItem/PutItem/UpdateItem/Query/BatchWriteItem/Scan on the table and its indexes; `bedrock:InvokeModel`, `bedrock:InvokeModelWithResponseStream` and `bedrock:ApplyGuardrail`; S3 get/put/delete on the bucket paths above; `comprehend:DetectPiiEntities` and `comprehend:ContainsPiiEntities`; `lambda:InvokeFunction` on itself (the background jobs); `ssm:GetParameter` for the runtime ARN and app URL parameters; `bedrock-agentcore:InvokeAgentRuntime` for the build guide.
- **Optional email** (off by default): set `INTERVIEW_SENDER_EMAIL` (SES) and `INTERVIEW_APP_URL` (or the SSM parameter `INTERVIEW_APP_URL_PARAM`) for owner and employee emails. Without email, the review console offers "Copy link" for the owner requests.
- **PDF font**: DejaVu Sans installed in the Lambda image (or `INTERVIEW_PDF_FONT`), for Hebrew in the PDF summary.

## Frontend integration

React 18 + TypeScript + Vite + Tailwind, TanStack Query, react-router v6, Radix UI, lucide-react, sonner (versions in `frontend/package.json`). Imports use the `@` → `src` alias.

Routes (from the original `routes.tsx`):

```tsx
import { InterviewPage } from "@/features/interview/InterviewPage";
import { ReviewPage } from "@/features/interview-review/ReviewPage";
import { OwnerAnswerPage } from "@/features/interview-review/OwnerAnswerPage";

{ path: "/interview/answer/:token", element: <OwnerAnswerPage /> },  // public: outside the login guard
// inside the signed-in layout:
{ path: "interview", element: <InterviewPage /> },
{ path: "interview-review", element: <ReviewPage /> },
```

Navigation: `INTERVIEW_NAV` and `REVIEW_NAV` in `src/lib/modes.ts`. Show the review entry only to reviewers with `useIsReviewer()` from `features/interview-review/access.ts`.

Things to map onto the host app:

- `src/lib/api.ts`: same-origin `/api` and `/api-public`, sending the Cognito id token in `Authorization`. Point it at the host's API client if it has one.
- `src/lib/auth.ts`: Cognito (`VITE_COGNITO_REGION`, `VITE_COGNITO_CLIENT_ID`). The tabs only use `getIdToken`, `onAuthChange` and `signOut`, so the host's auth can replace it.
- `src/index.css` + `tailwind.config.js`: the shadcn-style colour tokens (`--background`, `--primary`, `brand-*`, ...). Merge them into the host's theme, or map the classes onto its tokens.
- `src/components/ui/*` and `src/features/chat/*`: if the host already has equivalents, the imports can point at them instead.

Local preview without a backend: `VITE_INTERVIEW_MOCK=1` runs the request tab on an in-browser mock (`features/interview/mockApi.ts`); `VITE_REVIEW_MOCK=1` runs the review console on sample initiatives (`features/interview-review/reviewMock.ts`). Both apply only in dev builds.

## Tests

```
pip install -r requirements.txt
python -m pytest tests                     # backend: 485 pass; the Hebrew PDF render test needs DejaVu Sans installed
cd frontend && npm install && npx vitest run
```

`tests/fixtures/interview/uploads/make_fixtures.py` rebuilds the binary upload fixtures, including the Copilot Studio zip.

Known frontend test failures, the same as in the original repo: `language.test.tsx` (19 tests; `localStorage.clear` is undefined in this jsdom/Node setup) and one "Copy link" test in `review.test.tsx`. The other 203 pass, and `tsc` reports no errors.
