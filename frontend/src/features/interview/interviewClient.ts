import { api, ApiError } from "@/lib/api";
import type { Lang, LangMode } from "./i18n";
import { mockApi } from "./mockApi";
import type { PpGuide } from "./ppguide/types";
import {
  isInitiativeList,
  isPiiWarningResponse,
  isTurnResponse,
  isUploadUrlResponse,
  type CardAnswers,
  type InitiativeListItem,
  type ReassessChange,
  type TurnResponse,
  type UploadDoneResponse,
  type UploadLimits,
} from "./types";

/** VITE_INTERVIEW_MOCK: "1" = in-browser mock (local dev, tests); unset or anything else = the real backend. */
export const USE_MOCK = import.meta.env.VITE_INTERVIEW_MOCK === "1";

/** Session 13: `interview_start` options. `language` is the client's hint, used when the mode is auto. */
export type StartOptions = { company_id?: string; language_mode?: LangMode; language?: Lang };

export interface InterviewApi {
  interviewStart(opts?: StartOptions): Promise<TurnResponse>;
  /** Session 13: change the language mode of a draft or finished interview; the state comes back re-rendered. */
  interviewSetLanguage(initiative_id: string, language_mode: LangMode): Promise<TurnResponse>;
  /** `client_turn_id`: one per user message / card answer, reused on retry so the server can drop the duplicate. */
  interviewTurn(initiative_id: string, message: string, client_turn_id?: string): Promise<TurnResponse>;
  interviewCardAnswer(
    initiative_id: string,
    card_id: string,
    answers: CardAnswers,
    client_turn_id?: string,
  ): Promise<TurnResponse>;
  interviewSubmit(initiative_id: string): Promise<TurnResponse>;
  interviewGet(initiative_id: string): Promise<TurnResponse>;
  /** `lang` (session 13): the `holder` text in that language. */
  interviewsMine(lang?: Lang): Promise<InitiativeListItem[]>;
  /* Session 10 */
  /** Answer the reviewer's open question (TurnResponse with `turns`). */
  interviewReply(initiative_id: string, message: string): Promise<TurnResponse>;
  /** Market scan (Nov 2026): confirm the declaration on the end screen (after submit; idempotent). */
  interviewDeclare(initiative_id: string): Promise<TurnResponse>;
  /** Nov 2026: reopen the questions handed to the review, to answer them now (after submit, before a decision). */
  interviewContinue(initiative_id: string): Promise<TurnResponse>;
  /** "Update this initiative": re-open only the answers that depend on what changed. */
  interviewReassess(initiative_id: string, changes: ReassessChange[]): Promise<TurnResponse>;
  /** Change one answer from the summary while the request is open: the question is asked again on its own card. */
  interviewEditAnswer(initiative_id: string, question_id: string): Promise<TurnResponse>;
  /** Copilot ideas: write the ready-to-paste prompts again (`copilot_prompts.status` comes back "pending"). */
  interviewPrompts(initiative_id: string): Promise<TurnResponse>;
  /** Approved Power Platform initiatives: write the build guide (again); `pp_guide.status` comes back "pending". */
  interviewPpGuide(initiative_id: string): Promise<TurnResponse>;
  /** Tick a build-guide step off (done) or untick it; the guide comes back with the new progress. */
  interviewPpStep(initiative_id: string, step_id: string, done: boolean): Promise<{ pp_guide: PpGuide | null }>;
  /** A presigned link to a fresh one-page PDF. An empty url means "print the page instead" (mock). */
  interviewPdf(initiative_id: string): Promise<{ url: string }>;
  /* Session 09: uploads */
  /** The pack's upload rules (file types, size), for the upload card. */
  interviewUploadLimits(initiative_id: string): Promise<UploadLimits>;
  /** Presigned URL → PUT to S3 → parse. Answers with a turn (findings on a confirm card) or a PII warning. */
  interviewUpload(initiative_id: string, file: File, client_turn_id?: string): Promise<UploadDoneResponse>;
  /** After a PII warning: carry on with the same file, or drop it (to upload an anonymized copy instead). */
  interviewUploadResolve(
    initiative_id: string,
    s3_key: string,
    decision: "continue" | "discard",
    client_turn_id?: string,
  ): Promise<UploadDoneResponse>;
}

/** Thrown when the server answers 200 with a body that is not the CONTRACT 4 shape. Retryable. */
export const BAD_SHAPE = "We got an unexpected answer from the server. Please try again.";

async function checked(p: Promise<unknown>): Promise<TurnResponse> {
  const r = await p;
  if (!isTurnResponse(r)) {
    console.error("interview: unexpected response shape", r);
    throw new ApiError(BAD_SHAPE, 502);
  }
  return r;
}

async function checkedUpload(p: Promise<unknown>): Promise<UploadDoneResponse> {
  const r = await p;
  if (isPiiWarningResponse(r) || isTurnResponse(r)) return r;
  console.error("interview: unexpected upload response shape", r);
  throw new ApiError(BAD_SHAPE, 502);
}

async function presigned(id: string, filename?: string, size?: number) {
  const r = await api.interviewUploadUrl(id, filename, size);
  if (!isUploadUrlResponse(r)) throw new ApiError(BAD_SHAPE, 502);
  return r;
}

export const realApi: InterviewApi = {
  interviewStart: (o) => checked(api.interviewStart(o ?? {})),
  interviewSetLanguage: (id, mode) => checked(api.interviewSetLanguage(id, mode)),
  interviewTurn: (id, m, t) => checked(api.interviewTurn(id, m, t)),
  interviewCardAnswer: (id, c, a, t) => checked(api.interviewCardAnswer(id, c, a, t)),
  interviewSubmit: (id) => checked(api.interviewSubmit(id)),
  interviewGet: (id) => checked(api.interviewGet(id)),
  interviewsMine: async (lang) => {
    const items = await api.interviewsMine(lang);
    if (!isInitiativeList(items)) throw new ApiError(BAD_SHAPE, 502);
    return items;
  },
  interviewReply: (id, m) => checked(api.interviewReply(id, m)),
  interviewDeclare: (id) => checked(api.interviewDeclare(id)),
  interviewContinue: (id) => checked(api.interviewContinue(id)),
  interviewReassess: (id, c) => checked(api.interviewReassess(id, c)),
  interviewEditAnswer: (id, q) => checked(api.interviewEditAnswer(id, q)),
  interviewPrompts: (id) => checked(api.interviewPrompts(id)),
  interviewPpGuide: (id) => checked(api.interviewPpGuide(id)),
  interviewPpStep: async (id, step, done) => {
    const r = (await api.interviewPpStep(id, step, done)) as { pp_guide?: PpGuide | null } | null;
    if (!r || typeof r !== "object" || !("pp_guide" in r)) throw new ApiError(BAD_SHAPE, 502);
    return { pp_guide: r.pp_guide ?? null };
  },
  interviewPdf: (id) => api.interviewPdf(id),
  interviewUploadLimits: async (id) => (await presigned(id)).limits,
  interviewUpload: async (id, file, t) => {
    const r = await presigned(id, file.name, file.size);
    if (!r.upload_url || !r.s3_key) throw new ApiError(BAD_SHAPE, 502);
    // Straight to S3: the Lambda never carries the file (no 6 MB payload limit).
    const put = await fetch(r.upload_url, { method: "PUT", body: file });
    if (!put.ok)
      throw new ApiError(`The upload didn't go through (HTTP ${put.status}). Please try again.`, 502);
    return checkedUpload(api.interviewUploadDone(id, r.s3_key, { client_turn_id: t }));
  },
  interviewUploadResolve: (id, key, decision, t) =>
    checkedUpload(
      api.interviewUploadDone(
        id,
        key,
        decision === "continue" ? { pii_confirmed: true, client_turn_id: t } : { discard: true },
      ),
    ),
};

export const interviewClient: InterviewApi = USE_MOCK ? mockApi : realApi;
