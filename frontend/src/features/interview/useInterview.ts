import { useCallback, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { ApiError } from "@/lib/api";
import { qk } from "@/lib/queryClient";
import { BAD_SHAPE, interviewClient, type InterviewApi } from "./interviewClient";
import { STRINGS, langForMode, readStoredMode, storeMode, stringsFor, type Lang, type LangMode } from "./i18n";
import {
  isPiiWarningResponse,
  langModeOf,
  langOf,
  type PiiWarning,
  type UploadDoneResponse,
} from "./types";
import type { CopilotPrompts } from "./prompts/types";
import { withTick, type PpGuide } from "./ppguide/types";
import type {
  CardAnswers,
  CardSpec,
  InterviewResult,
  PendingQuestion,
  ReviewDecision,
  SummarySection,
  Turn,
  TurnResponse,
} from "./types";

export interface InterviewState {
  id: string | null;
  turns: Turn[];
  card: CardSpec | null;
  summary: SummarySection[];
  progress: TurnResponse["progress"];
  done: boolean;
  result: InterviewResult | null;
  busy: boolean;
  /** True while the last call failed and `retry()` can re-send it (network, 5xx, bad shape). */
  error: boolean;
  /** Set when the initiative can't be opened at all (403 / 404): a message for a full-page notice. */
  fatal: string | null;
  /** Session 10, after submit: the status, the reviewer's decision and an open reviewer question. */
  followUp: {
    status: string | null;
    review: ReviewDecision | null;
    pending: PendingQuestion | null;
    /** Market scan (Nov 2026): when the employee confirmed the declaration, else null. */
    declaredAt: string | null;
    /** Questions handed to the review that "Continue" can still ask (0 = none, or a decision was made). */
    leftovers: number;
    /** Copilot ideas: the ready-to-paste prompts (null for other platforms, or before the classification). */
    copilotPrompts: CopilotPrompts | null;
    /** Approved Power Platform initiatives: the build checklist and its ticks (null otherwise). */
    ppGuide: PpGuide | null;
  };
  /** Session 09: the file being uploaded and read (its name), and a PII warning waiting for a decision. */
  uploading: string | null;
  piiWarning: PiiWarning | null;
  /**
   * Session 13: the resolved language everything renders in, and the employee's choice (`auto` follows their
   * messages). Taken from every TurnResponse; before the first one, from the stored mode / the browser.
   */
  language: Lang;
  languageMode: LangMode;
  /** 1 = the idea, 2 = the deep dive (null: an initiative from before the two phases). */
  phase: 1 | 2 | null;
  /** Sample ideas offered on the opening message. */
  examples: string[];
}

const NO_FOLLOW_UP: InterviewState["followUp"] = {
  status: null,
  review: null,
  pending: null,
  declaredAt: null,
  leftovers: 0,
  copilotPrompts: null,
  ppGuide: null,
};

const EMPTY: InterviewState = {
  id: null,
  turns: [],
  card: null,
  summary: [],
  progress: { answered: 0, remaining: 0, label: "" },
  done: false,
  result: null,
  busy: false,
  error: false,
  fatal: null,
  followUp: NO_FOLLOW_UP,
  uploading: null,
  piiWarning: null,
  language: "en",
  languageMode: "auto",
  phase: null,
  examples: [],
};

/** An empty state that keeps the language (going back to the list or starting again doesn't reset it). */
const blank = (s: Pick<InterviewState, "language" | "languageMode">): InterviewState => ({
  ...EMPTY,
  language: s.language,
  languageMode: s.languageMode,
});

/** Before any response: the stored mode (`interview.lang`); a pinned mode gives that language, auto the browser's. */
function initialState(): InterviewState {
  const mode = readStoredMode();
  return { ...EMPTY, languageMode: mode, language: langForMode(mode) };
}

export const FORBIDDEN = STRINGS.en.errors.forbidden;
export const NOT_FOUND = STRINGS.en.errors.notFound;

/**
 * A fresh id per user message / card answer (CONTRACT 5.1). The retry closure keeps the same id, so a retry
 * after a 504 is ignored by the server instead of adding the turn twice. `randomUUID` needs a secure context
 * (https or localhost), so fall back to a random string elsewhere.
 */
export function newTurnId(): string {
  const c = globalThis.crypto;
  if (c && typeof c.randomUUID === "function") return c.randomUUID();
  return `t-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
}

const errMsg = (e: unknown) => (e instanceof Error ? e.message : String(e));
/** The error text for a toast: our own "unexpected answer" message in the conversation language. */
const localErr = (e: unknown, lang: Lang) => {
  const m = errMsg(e);
  return m === BAD_SHAPE ? stringsFor(lang).errors.badShape : m;
};
const statusOf = (e: unknown) => (e instanceof ApiError ? e.status : 0);
/** Network errors (no status), 5xx, timeouts and throttling are worth a retry; other 4xx are not. */
const retryable = (status: number) => status === 0 || status >= 500 || status === 408 || status === 429;

/**
 * Server transcript → UI turns. The backend stores a `card` turn as text only, so the card it answers is
 * taken from the agent turn just before it (shown read-only). The open card comes from the top-level `card`.
 */
export function rebuildTurns(turns: NonNullable<TurnResponse["turns"]>): Turn[] {
  let pending: CardSpec | undefined;
  return turns.map((t) => {
    if (t.role === "agent") {
      pending = t.card;
      return { role: "agent", text: t.text };
    }
    if (t.role === "card") {
      const card = t.card ?? pending;
      pending = undefined;
      return { role: "card", text: t.text, ...(card ? { card } : {}) };
    }
    pending = undefined;
    return { role: t.role, text: t.text };
  });
}

/** Merge a TurnResponse into state. `rebuild` replaces the transcript with `resp.turns` (resume). */
function applyResponse(prev: InterviewState, r: TurnResponse, rebuild: boolean): InterviewState {
  let turns: Turn[];
  if (rebuild && r.turns?.length) {
    turns = rebuildTurns(r.turns);
  } else {
    const base = rebuild ? [] : prev.turns.map((t) => (t.error ? { ...t, error: false } : t));
    turns = r.reply ? [...base, { role: "agent", text: r.reply }] : base;
  }
  return {
    id: r.initiative_id,
    turns,
    card: r.card ?? null,
    summary: r.summary ?? [],
    progress: r.progress ?? prev.progress,
    done: !!r.done,
    result: r.result ?? null,
    busy: false,
    error: false,
    fatal: null,
    followUp: r.done
      ? {
          status: r.status ?? null,
          review: r.review ?? null,
          pending: r.pending_question ?? null,
          declaredAt: r.declared_at ?? null,
          leftovers: r.leftovers ?? 0,
          copilotPrompts: r.copilot_prompts ?? null,
          ppGuide: r.pp_guide ?? null,
        }
      : NO_FOLLOW_UP,
    uploading: null,
    piiWarning: null,
    language: langOf(r),
    languageMode: langModeOf(r),
    phase: r.phase ?? (rebuild ? null : prev.phase),
    examples: r.examples ?? (rebuild ? [] : prev.examples),
  };
}

export function useInterview(client: InterviewApi = interviewClient) {
  const qc = useQueryClient();
  const [state, setState] = useState<InterviewState>(initialState);
  const stateRef = useRef(state);
  stateRef.current = state;
  /** The id we most recently started/resumed; guards double resumes (StrictMode, effects). */
  const idRef = useRef<string | null>(null);
  const lastCall = useRef<(() => Promise<TurnResponse | null>) | null>(null);
  /** Synchronous in-flight flag: `busy` in state lags a render, so a fast double tap would send twice. */
  const inFlight = useRef(false);

  const exec = useCallback(
    async (call: () => Promise<TurnResponse>, rebuild = false): Promise<TurnResponse | null> => {
      const again = () => exec(call, rebuild);
      lastCall.current = again;
      inFlight.current = true;
      setState((s) => ({ ...s, busy: true, error: false }));
      try {
        const r = await call();
        idRef.current = r.initiative_id;
        setState((s) => applyResponse(s, r, rebuild));
        void qc.invalidateQueries({ queryKey: qk.interviews });
        return r;
      } catch (e) {
        const status = statusOf(e);
        if (status === 403 || status === 404) {
          lastCall.current = null;
          const t = stringsFor(stateRef.current.language).errors;
          setState({
            ...blank(stateRef.current),
            id: stateRef.current.id,
            fatal: status === 403 ? t.forbidden : t.notFound,
          });
          return null;
        }
        if (!retryable(status)) {
          // 400 / 409: the request no longer fits the server state (e.g. the card was already answered,
          // or the request was submitted elsewhere). Say why and reload the server's view.
          toast.error(errMsg(e));
          lastCall.current = null;
          const id = stateRef.current.id;
          if (id) {
            try {
              const fresh = await client.interviewGet(id);
              setState((s) => applyResponse(s, fresh, true));
              return null;
            } catch {
              /* fall through to the plain error state */
            }
          }
          setState((s) => ({ ...s, busy: false, error: false }));
          return null;
        }
        const t = stringsFor(stateRef.current.language).errors;
        toast.error(t.somethingWrong, { description: localErr(e, stateRef.current.language) });
        setState((s) => {
          const turns = s.turns.slice();
          if (turns.length) turns[turns.length - 1] = { ...turns[turns.length - 1], error: true };
          return { ...s, turns, busy: false, error: true };
        });
        return null;
      } finally {
        inFlight.current = false;
      }
    },
    [client, qc],
  );

  const start = useCallback(async () => {
    if (inFlight.current) return null;
    idRef.current = null;
    const { language, languageMode } = stateRef.current;
    setState(blank(stateRef.current));
    // The language hint is what the page shows now (the pinned language, or the browser's / last one on auto).
    return exec(() => client.interviewStart({ language_mode: languageMode, language }));
  }, [client, exec]);

  const resume = useCallback(
    async (id: string) => {
      if (idRef.current === id) return null;
      idRef.current = id;
      const next = { ...blank(stateRef.current), id };
      setState(next);
      stateRef.current = next;
      return exec(() => client.interviewGet(id), true);
    },
    [client, exec],
  );

  /** Re-read the open initiative quietly. Resolves true when a finished request reopened for more answers (the
   * reviewer opened the deep dive, or asked for an update), so the page can tell the employee. */
  const refresh = useCallback(async (): Promise<boolean> => {
    const { id, busy } = stateRef.current;
    if (!id || busy || inFlight.current) return false;
    try {
      const r = await client.interviewGet(id);
      if (stateRef.current.id !== id || stateRef.current.busy || inFlight.current) return false;
      const reopened = stateRef.current.done && !r.done;
      // A re-read has no `examples` (only the start answer carries them): keep the ones shown.
      setState((s) => ({ ...applyResponse(s, r, true), examples: s.examples }));
      return reopened;
    } catch {
      return false; // keep what is shown
    }
  }, [client]);

  const send = useCallback(
    async (text: string) => {
      const { id, busy, done } = stateRef.current;
      const msg = text.trim();
      if (!id || busy || done || inFlight.current || !msg) return null;
      inFlight.current = true;
      setState((s) => ({ ...s, turns: [...s.turns, { role: "user", text: msg }] }));
      const turnId = newTurnId();
      return exec(() => client.interviewTurn(id, msg, turnId));
    },
    [client, exec],
  );

  const answerCard = useCallback(
    async (answers: CardAnswers) => {
      const { id, busy, card } = stateRef.current;
      if (!id || busy || !card || inFlight.current) return null;
      inFlight.current = true;
      setState((s) => ({ ...s, card: null, turns: [...s.turns, { role: "card", text: "", card, answers }] }));
      const turnId = newTurnId();
      return exec(() => client.interviewCardAnswer(id, card.card_id, answers, turnId));
    },
    [client, exec],
  );

  const submit = useCallback(async () => {
    const { id, busy } = stateRef.current;
    if (!id || busy || inFlight.current) return null;
    return exec(() => client.interviewSubmit(id));
  }, [client, exec]);

  /** Re-send the failed call. The user turn / answered card is already in the transcript, so nothing is added twice. */
  const retry = useCallback(async () => {
    if (stateRef.current.busy || inFlight.current || !lastCall.current) return null;
    return lastCall.current();
  }, []);

  const reset = useCallback(() => {
    idRef.current = null;
    lastCall.current = null;
    setState((s) => blank(s));
  }, []);

  /**
   * Session 13: the header's language selector. The mode is remembered (`interview.lang`). Before an interview
   * it only sets the mode for the next start; mid-interview (draft or done) it asks the server to re-render the
   * current state. On a draft whose language changed, the server adds a short reply and the open card again.
   */
  const setLanguage = useCallback(
    async (mode: LangMode): Promise<TurnResponse | null> => {
      storeMode(mode);
      const { id, fatal, busy, language, languageMode } = stateRef.current;
      if (!id || fatal) {
        setState((s) => ({ ...s, languageMode: mode, language: langForMode(mode) }));
        return null;
      }
      if (busy || inFlight.current) return null;
      inFlight.current = true;
      setState((s) => ({ ...s, busy: true, languageMode: mode }));
      try {
        const r = await client.interviewSetLanguage(id, mode);
        // Only a real switch on a draft adds the reply to the chat; otherwise just re-render the state.
        const changed = langOf(r) !== language && !r.done;
        setState((s) => applyResponse(s, changed ? r : { ...r, reply: "" }, false));
        void qc.invalidateQueries({ queryKey: qk.interviews });
        return r;
      } catch (e) {
        toast.error(stringsFor(language).language.changeFailed, { description: localErr(e, language) });
        setState((s) => ({ ...s, busy: false, languageMode }));
        return null;
      } finally {
        inFlight.current = false;
      }
    },
    [client, qc],
  );

  /** Answer the reviewer's open question (after submit). */
  const reply = useCallback(
    (message: string) => {
      const id = stateRef.current.id;
      const msg = message.trim();
      if (!id || stateRef.current.busy || inFlight.current || !msg) return Promise.resolve(null);
      return exec(() => client.interviewReply(id, msg), true);
    },
    [client, exec],
  );

  /** Confirm the end-of-interview declaration (after submit). */
  const declare = useCallback(() => {
    const id = stateRef.current.id;
    if (!id || stateRef.current.busy || inFlight.current) return Promise.resolve(null);
    return exec(() => client.interviewDeclare(id), true);
  }, [client, exec]);

  /** Copilot ideas: write the prompts again. The answer carries no new chat text, so the transcript stays as is. */
  const rewritePrompts = useCallback(() => {
    const id = stateRef.current.id;
    if (!id || stateRef.current.busy || inFlight.current) return Promise.resolve(null);
    return exec(async () => ({ ...(await client.interviewPrompts(id)), reply: "" }));
  }, [client, exec]);

  /** Power Platform: write the build guide (again). Like the prompts, no new chat text. */
  const rewriteGuide = useCallback(() => {
    const id = stateRef.current.id;
    if (!id || stateRef.current.busy || inFlight.current) return Promise.resolve(null);
    return exec(async () => ({ ...(await client.interviewPpGuide(id)), reply: "" }));
  }, [client, exec]);

  /**
   * Tick a build-guide step off (or untick it). Shown at once; the saves go one after another, so quick ticks
   * can't overwrite each other on the server, and the last answer is what stays. A failed save is undone and
   * resolves false.
   */
  const tickChain = useRef<Promise<unknown>>(Promise.resolve());
  const tickSeq = useRef(0);
  const tickStep = useCallback(
    (stepId: string, done: boolean): Promise<boolean> => {
      const id = stateRef.current.id;
      if (!id || !stateRef.current.followUp.ppGuide) return Promise.resolve(false);
      const setGuide = (f: (g: PpGuide) => PpGuide) =>
        setState((s) =>
          s.id === id && s.followUp.ppGuide ? { ...s, followUp: { ...s.followUp, ppGuide: f(s.followUp.ppGuide) } } : s,
        );
      setGuide((g) => withTick(g, stepId, done));
      const seq = ++tickSeq.current;
      const saved = tickChain.current.then(async () => {
        try {
          const r = await client.interviewPpStep(id, stepId, done);
          // Only the newest save's answer replaces what is shown: an older one lacks the ticks made since.
          if (r.pp_guide && seq === tickSeq.current) setGuide(() => r.pp_guide as PpGuide);
          return true;
        } catch {
          setGuide((g) => withTick(g, stepId, !done));
          return false;
        }
      });
      tickChain.current = saved;
      return saved;
    },
    [client],
  );

  /**
   * Change one answer from the summary: while the request is open, or on the confirmation screen until "I confirm"
   * (the server reopens the request for that answer and sends it again). The question comes back in the chat.
   */
  const editAnswer = useCallback(
    (questionId: string) => {
      const { id, busy } = stateRef.current;
      if (!id || busy || inFlight.current) return Promise.resolve(null);
      return exec(() => client.interviewEditAnswer(id, questionId));
    },
    [client, exec],
  );

  /** Reopen the questions handed to the review and keep answering them in the chat (after submit). */
  const continueOpen = useCallback(() => {
    const id = stateRef.current.id;
    if (!id || stateRef.current.busy || inFlight.current) return Promise.resolve(null);
    return exec(() => client.interviewContinue(id), true);
  }, [client, exec]);

  /**
   * Session 09: run an upload call. A turn is applied like any other (after a "📎 file" user turn when
   * `addTurn`); a PII warning is kept in state for the dialog. Upload errors are a toast: the employee
   * simply picks the file again (no Retry, the file isn't kept in memory by the transcript).
   */
  const runUpload = useCallback(
    async (filename: string, call: () => Promise<UploadDoneResponse>, addTurn: boolean) => {
      const { id, busy, done } = stateRef.current;
      if (!id || busy || done || inFlight.current) return null;
      inFlight.current = true;
      setState((s) => ({ ...s, busy: true, uploading: filename, piiWarning: null, error: false }));
      try {
        const r = await call();
        if (isPiiWarningResponse(r)) {
          setState((s) => ({ ...s, busy: false, uploading: null, piiWarning: r.pii_warning }));
          return r.pii_warning;
        }
        setState((s) =>
          addTurn
            ? applyResponse({ ...s, turns: [...s.turns, { role: "user", text: `📎 ${filename}` }] }, r, false)
            : applyResponse(s, { ...r, reply: "" }, false),
        );
        void qc.invalidateQueries({ queryKey: qk.interviews });
        return r;
      } catch (e) {
        const lang = stateRef.current.language;
        toast.error(stringsFor(lang).errors.uploadFailed, { description: localErr(e, lang) });
        setState((s) => ({ ...s, busy: false, uploading: null }));
        if (statusOf(e) === 409) {
          try {
            const fresh = await client.interviewGet(id);
            setState((s) => applyResponse(s, fresh, true));
          } catch {
            /* keep the current view */
          }
        }
        return null;
      } finally {
        inFlight.current = false;
      }
    },
    [client, qc],
  );

  const upload = useCallback(
    (file: File) => {
      const id = stateRef.current.id;
      if (!id) return Promise.resolve(null);
      const turnId = newTurnId();
      return runUpload(file.name, () => client.interviewUpload(id, file, turnId), true);
    },
    [client, runUpload],
  );

  /** After a PII warning: "continue" reads the same file (redacted on the server); "discard" deletes it. */
  const resolveUpload = useCallback(
    (decision: "continue" | "discard") => {
      const { id, piiWarning } = stateRef.current;
      if (!id || !piiWarning) return Promise.resolve(null);
      const turnId = newTurnId();
      return runUpload(
        piiWarning.filename,
        () => client.interviewUploadResolve(id, piiWarning.s3_key, decision, turnId),
        decision === "continue",
      );
    },
    [client, runUpload],
  );

  return {
    ...state,
    start,
    resume,
    refresh,
    send,
    answerCard,
    submit,
    retry,
    reset,
    reply,
    declare,
    continueOpen,
    editAnswer,
    rewritePrompts,
    rewriteGuide,
    tickStep,
    upload,
    resolveUpload,
    setLanguage,
  };
}

export type Interview = ReturnType<typeof useInterview>;
