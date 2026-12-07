import { getIdToken, signOut } from "./auth";

/** Local preview only (`npm run dev` with VITE_REVIEW_MOCK=1): the review console runs on sample initiatives. The mock
 * is loaded on demand, so a build (where import.meta.env.DEV is false) leaves it out entirely. */
const REVIEW_MOCK = import.meta.env.DEV && import.meta.env.VITE_REVIEW_MOCK === "1";

/** The review console's language: sent with every review call so labels, answers and reasons come back in it. */
let reviewLang: "he" | "en" = "en";
export const setReviewLang = (lang: "he" | "en") => {
  reviewLang = lang;
};
export const getReviewLang = () => reviewLang;
const reviewMock = () => import("@/features/interview-review/reviewMock").then((m) => m.reviewMock);
import type {
  CardAnswers,
  InitiativeListItem,
  ReassessChange,
  TurnResponse,
} from "@/features/interview/types";
import type {
  DecisionRecord,
  OwnerRequestView,
  ReviewDetail,
  ReviewList,
  ReviewListFilter,
} from "@/features/interview-review/types";

/**
 * Same-origin API. CloudFront routes /api* to API Gateway and attaches the API
 * key as an origin header (from SSM), so no credential lives in this bundle.
 * In dev, the Vite proxy does the same (see vite.config.ts). Every request also
 * carries the signed-in user's Cognito id token (API Gateway authorizer).
 */
export const API_BASE = "/api";

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

type Query = Record<string, string | undefined>;

export function buildUrl(query?: Query): string {
  if (!query) return API_BASE;
  const qs = Object.entries(query)
    .filter(([, v]) => v !== undefined)
    .map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(v as string)}`)
    .join("&");
  return qs ? `${API_BASE}?${qs}` : API_BASE;
}

async function send(
  query: Query | undefined,
  body: unknown,
  signal: AbortSignal | undefined,
  token: string | null,
) {
  const headers: Record<string, string> = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (token) headers.Authorization = token;
  return fetch(buildUrl(query), {
    method: body === undefined ? "GET" : "POST",
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
    signal,
  });
}

async function request<T>(query?: Query, body?: unknown, signal?: AbortSignal): Promise<T> {
  let res = await send(query, body, signal, await getIdToken());
  if (res.status === 401) {
    // Expired or revoked token: refresh once, else back to the login screen.
    const fresh = await getIdToken(true);
    if (fresh) res = await send(query, body, signal, fresh);
    if (res.status === 401) {
      signOut();
      throw new ApiError("Your session has expired. Please sign in again.", 401);
    }
  }
  let data: Record<string, unknown> = {};
  try {
    data = await res.json();
  } catch {
    /* non-JSON body (e.g. an edge error page) */
  }
  if (!res.ok) {
    const msg = (data.error as string) || (data.message as string) || `HTTP ${res.status}`;
    throw new ApiError(msg, res.status);
  }
  return data as T;
}

/**
 * The public, token-protected endpoint for the AI interview owner-answer page (no login, so no id token).
 * CloudFront routes /api-public like /api and adds the API key.
 */
export const PUBLIC_API_BASE = "/api-public";

async function publicRequest<T>(query?: Query, body?: unknown): Promise<T> {
  const url = buildUrl(query).replace(API_BASE, PUBLIC_API_BASE);
  const res = await fetch(url, {
    method: body === undefined ? "GET" : "POST",
    headers: body === undefined ? {} : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  let data: Record<string, unknown> = {};
  try {
    data = await res.json();
  } catch {
    /* non-JSON body */
  }
  if (!res.ok) throw new ApiError((data.error as string) || `HTTP ${res.status}`, res.status);
  return data as T;
}

export const api = {
  /* ── AI Initiative interview (CONTRACT 4) ── */
  // Session 13: `language_mode` (auto | he | en) and the client's `language` hint (used on auto before the
  // employee has written anything).
  interviewStart: (opts: { company_id?: string; language_mode?: "auto" | "he" | "en"; language?: "he" | "en" } = {}) =>
    request<TurnResponse>(undefined, { action: "interview_start", ...opts }),
  /** Session 13: change the language mode mid-interview (draft or finished); the state comes back re-rendered. */
  interviewSetLanguage: (initiative_id: string, language_mode: "auto" | "he" | "en") =>
    request<TurnResponse>(undefined, { action: "interview_set_language", initiative_id, language_mode }),
  // `client_turn_id` (CONTRACT 5.1): the server ignores a repeat of the last id, so a retry is safe.
  interviewTurn: (initiative_id: string, message: string, client_turn_id?: string) =>
    request<TurnResponse>(undefined, { action: "interview_turn", initiative_id, message, client_turn_id }),
  interviewCardAnswer: (
    initiative_id: string,
    card_id: string,
    answers: CardAnswers,
    client_turn_id?: string,
  ) =>
    request<TurnResponse>(undefined, {
      action: "interview_card_answer",
      initiative_id,
      card_id,
      answers,
      client_turn_id,
    }),
  interviewSubmit: (initiative_id: string) =>
    request<TurnResponse>(undefined, { action: "interview_submit", initiative_id }),
  interviewGet: (initiative_id: string) => request<TurnResponse>({ interview: initiative_id }),
  /** `lang` (session 13): the `holder` text comes back in that language. */
  interviewsMine: async (lang?: "he" | "en") =>
    (await request<{ items?: InitiativeListItem[] }>(lang ? { interviews: "mine", lang } : { interviews: "mine" }))
      .items ?? [],
  /* Session 09: uploads. Without a filename only the pack's limits come back. */
  interviewUploadUrl: (initiative_id: string, filename?: string, size?: number) =>
    request<unknown>(undefined, { action: "interview_upload_url", initiative_id, filename, size }),
  interviewUploadDone: (
    initiative_id: string,
    s3_key: string,
    opts: { pii_confirmed?: boolean; discard?: boolean; client_turn_id?: string } = {},
  ) => request<unknown>(undefined, { action: "interview_upload_done", initiative_id, s3_key, ...opts }),

  /* ── AI Initiative phase 2 (session 10): follow-ups, re-assessment, PDF, review console, owners ── */
  interviewReply: (initiative_id: string, message: string) =>
    request<TurnResponse>(undefined, { action: "interview_reply", initiative_id, message }),
  interviewDeclare: (initiative_id: string) =>
    request<TurnResponse>(undefined, { action: "interview_declare", initiative_id }),
  interviewContinue: (initiative_id: string) =>
    request<TurnResponse>(undefined, { action: "interview_continue", initiative_id }),
  interviewReassess: (initiative_id: string, changes: ReassessChange[]) =>
    request<TurnResponse>(undefined, { action: "interview_reassess", initiative_id, changes }),
  /** Change one answer from the summary: the question comes back on its own card. */
  interviewEditAnswer: (initiative_id: string, question_id: string) =>
    request<TurnResponse>(undefined, { action: "interview_edit_answer", initiative_id, question_id }),
  /** Copilot ideas: write the ready-to-paste prompts again. */
  interviewPrompts: (initiative_id: string) =>
    request<TurnResponse>(undefined, { action: "interview_prompts_rewrite", initiative_id }),
  /** Approved Power Platform initiatives: write the build guide (again), and tick one of its steps off. */
  interviewPpGuide: (initiative_id: string) =>
    request<TurnResponse>(undefined, { action: "interview_pp_guide", initiative_id }),
  interviewPpStep: (initiative_id: string, step_id: string, done: boolean) =>
    request<unknown>(undefined, { action: "interview_pp_step", initiative_id, step_id, done }),
  interviewPdf: (initiative_id: string) =>
    REVIEW_MOCK ? reviewMock().then((m) => m.interviewPdf()) : request<{ url: string; expires_in: number }>(undefined, { action: "interview_pdf", initiative_id }),
  reviewList: (status: ReviewListFilter = "open") =>
    REVIEW_MOCK ? reviewMock().then((m) => m.reviewList(status)) : request<ReviewList>(undefined, { action: "review_list", status, lang: reviewLang }),
  reviewGet: (initiative_id: string) =>
    REVIEW_MOCK ? reviewMock().then((m) => m.reviewGet(initiative_id)) : request<ReviewDetail>(undefined, { action: "review_get", initiative_id, lang: reviewLang }),
  /** `record`: the decision record (policy D.4): delivery model, scope, pilot terms, Committee meeting date... */
  reviewDecide: (initiative_id: string, decision: string, conditions: string[], note: string, record?: DecisionRecord) =>
    REVIEW_MOCK ? reviewMock().then((m) => m.reviewDecide(initiative_id, decision, conditions, note, record)) : request<ReviewDetail>(undefined, { action: "review_decide", initiative_id, decision, conditions, note, record, lang: reviewLang }),
  /** Policy B.4: the Strategic Steering Committee's priority, recorded by the central AI team. */
  reviewPrioritize: (initiative_id: string, priority: string, quarter: string, note: string) =>
    REVIEW_MOCK ? reviewMock().then((m) => m.reviewPrioritize(initiative_id, priority, quarter, note)) : request<ReviewDetail>(undefined, { action: "review_prioritize", initiative_id, priority, quarter, note, lang: reviewLang }),
  reviewOverrideTier: (initiative_id: string, tier: number, reason: string) =>
    REVIEW_MOCK ? reviewMock().then((m) => m.reviewOverrideTier(initiative_id, tier, reason)) : request<ReviewDetail>(undefined, { action: "review_override_tier", initiative_id, tier, reason, lang: reviewLang }),
  /** POC routing without email: a fresh owner link (the previous one stops working). */
  reviewRequestLink: (initiative_id: string, request_id: string) =>
    REVIEW_MOCK ? reviewMock().then((m) => m.reviewRequestLink(initiative_id, request_id)) : request<{ path: string }>(undefined, { action: "review_request_link", initiative_id, request_id, lang: reviewLang }),
  reviewAsk: (initiative_id: string, text: string) =>
    REVIEW_MOCK ? reviewMock().then((m) => m.reviewAsk(initiative_id, text)) : request<ReviewDetail>(undefined, { action: "review_ask", initiative_id, text, lang: reviewLang }),
  /** Run the platform recommendation again (it runs after the response; the detail comes back "pending"). */
  reviewClassify: (initiative_id: string) =>
    REVIEW_MOCK ? reviewMock().then((m) => m.reviewClassify(initiative_id)) : request<ReviewDetail>(undefined, { action: "review_classify", initiative_id, lang: reviewLang }),
  /** Check for similar initiatives again (it runs after the response; the detail comes back "pending"). */
  reviewSimilar: (initiative_id: string) =>
    REVIEW_MOCK ? reviewMock().then((m) => m.reviewSimilar(initiative_id)) : request<ReviewDetail>(undefined, { action: "review_similar", initiative_id, lang: reviewLang }),
  /** Specialist sign-offs: request a link, record an outcome given elsewhere, add or remove a specialist (CoE). */
  reviewSignoff: (
    initiative_id: string,
    op: "request" | "record" | "add" | "remove",
    approver: string,
    extra: { outcome?: string; note?: string; conditions?: string[] } = {},
  ) =>
    REVIEW_MOCK ? reviewMock().then((m) => m.reviewSignoff(initiative_id, op, approver, extra)) : request<ReviewDetail>(undefined, { action: "review_signoff", initiative_id, op, approver, ...extra, lang: reviewLang }),
  ownerRequest: (token: string) => publicRequest<OwnerRequestView>({ owner_request: token }),
  ownerAnswer: (token: string, value: string | string[], comment: string) =>
    publicRequest<{ ok: boolean; message: string }>(undefined, {
      action: "interview_owner_answer",
      token,
      value,
      comment,
    }),
  signoffAnswer: (token: string, outcome: string, note: string, conditions: string[], name: string) =>
    publicRequest<{ ok: boolean; message: string }>(undefined, {
      action: "interview_signoff",
      token,
      outcome,
      note,
      conditions,
      name,
    }),
};
