import type { CopilotPrompts } from "./prompts/types";
import type { PpGuide } from "./ppguide/types";

/**
 * AI Initiative interview types — copied from CONTRACT 4 (HTTP) and CONTRACT 5 (cards)
 * in docs/ai-interview/00-README-contracts.md. Keep in sync with the backend.
 */

/* ── CONTRACT 4 ─────────────────────────────────────────────────────────── */

export type TurnResponse = {
  initiative_id: string;
  reply: string; // markdown, short
  card?: CardSpec | null;
  summary: SummarySection[]; // live panel
  progress: { answered: number; remaining: number; label: string };
  done: boolean;
  /**
   * Session 13: the resolved language of every employee-facing text in this response, and what the employee
   * chose (`auto` follows their messages; `he`/`en` are pinned in the UI). Optional for older servers:
   * read them with `langOf` / `langModeOf` (defaults `en` / `auto`).
   */
  language?: "he" | "en";
  language_mode?: "auto" | "he" | "en";
  result?: InterviewResult | null; // when done
  turns?: { role: "user" | "agent" | "card"; text: string; card?: CardSpec }[]; // GET resume only
  /* Session 10, only when done: where the request is now, the reviewer's decision and an open question. */
  status?: string;
  review?: ReviewDecision | null;
  pending_question?: PendingQuestion | null;
  /** Market scan (Nov 2026): when the employee confirmed the end-of-interview declaration, else null. */
  declared_at?: string | null;
  /** Nov 2026: questions handed to the review when the interview stopped; "Continue" answers them (0 = none). */
  leftovers?: number;
  /** Two phases: 1 = the idea (plain questions), 2 = the deep dive a reviewer opened. Null/absent: no phases. */
  phase?: 1 | 2 | null;
  /** On the opening message only: sample ideas the employee can tap to start writing. */
  examples?: string[];
  /** When done: ready-to-paste prompts once the idea is classified as a Copilot agent; null otherwise. */
  copilot_prompts?: CopilotPrompts | null;
  /** When done: the Power Platform build checklist once such an initiative is approved; null otherwise. */
  pp_guide?: PpGuide | null;
};

export type ReviewDecision = {
  status: string; // approved | conditional | rejected | deferred
  conditions: string[];
  note: string | null;
  by: string | null;
  at: string | null;
};

export type PendingQuestion = { text: string; by: string | null; at: string | null };

/** "Update this initiative" (session 10): what changed. The server maps each to the policy criteria to re-ask. */
export type ReassessChange = "sharing" | "connector" | "source" | "action";

export type SummaryStatus = "inferred" | "needs_confirmation" | "confirmed" | "unsure" | "routed";

export type SummarySection = {
  title: string;
  /**
   * `value` is display text ("Not sure yet" for open rows). `owner` (CONTRACT 5.1) is who we'll ask, on
   * `unsure`/`routed` rows. `note: "for_review"` marks rows routed at the budget or finish step.
   */
  items: {
    question_id: string;
    label: string;
    value: string;
    status: SummaryStatus;
    owner?: string | null;
    note?: string | null;
    /** Session 09: where an unconfirmed answer came from ("From your deck, slide 3"). */
    evidence?: string | null;
  }[];
};

export type InterviewResult = {
  tier: 1 | 2 | 3 | null;
  in_scope: boolean;
  explanation: string[]; // plain sentences
  decider: string;
  sla_days: number;
  can_start_now: string | null;
  similar: { id: string; title: string }[];
  open_items: { label: string; owner: string }[];
  /** Phase 1 only: the idea went to the manager; `deep_dive` is what the next step would ask, by topic. */
  phase?: 1 | 2;
  deep_dive?: { topic: string; items: string[] }[];
  deep_dive_needed?: boolean;
  /** Phase 1: who reads the idea (the champion), not the final approval route in `decider`. */
  idea_reviewer?: string;
};

export type InitiativeListItem = {
  initiative_id: string;
  title: string;
  status: string;
  tier: number | null;
  updated_at: string;
  holder: string;
  phase?: 1 | 2 | null;
  /** A reviewer opened the deep dive and it waits for the employee (the status is "draft" meanwhile). */
  deep_dive_open?: boolean;
};

/* ── CONTRACT 5 ─────────────────────────────────────────────────────────── */

export type CardBase = {
  card_id: string;
  title: string;
  why?: string | null; // the backend sends null when there is no hint
  question_ids: string[];
  allow_unsure: boolean;
  allow_skip: boolean;
  /** When the employee is changing an answer: the current values by question id, so the card starts from them. */
  current?: Record<string, unknown> | null;
};

export type Option = { value: string; label: string };

export type ChoiceCardSpec = CardBase & { type: "choice"; options: Option[]; multi: boolean };
export type PatternPickerCardSpec = CardBase & {
  type: "pattern_picker";
  patterns: { id: string; title: string; icon?: string }[];
  allow_other?: boolean;
};
export type RoiCalculatorCardSpec = CardBase & {
  type: "roi_calculator";
  defaults: { people: number; hours_per_week: number; share_saved: number };
  hourly_cost: number;
  /** CONTRACT 5.1: the pack's cost per role; `hourly_cost_by_role[role]` wins over `hourly_cost`. */
  hourly_cost_by_role?: Record<string, number>;
  role?: string;
  working_weeks: number;
  value_chips: string[];
};
/** CONTRACT 5.1: the server maps ticked items to questions (`planner.DATA_ITEMS`); the card only sends `_items`. */
export type DataCheckerItem = {
  value: string;
  label: string;
  icon: string;
  sensitive: boolean;
  question_id?: string | null;
  fields?: Record<string, string[]>;
};
export type DataCheckerCardSpec = CardBase & {
  type: "data_checker";
  items: DataCheckerItem[];
  /** Present when SN4 is on the card: the classification choice, sent as `SN4`. */
  classification?: Option[];
};
export type SystemPickerCardSpec = CardBase & {
  type: "system_picker";
  /** `category` is a stable code (grouping, icon); `category_label` (session 13) is its name in the response language. */
  systems: { value: string; label: string; category: string; category_label?: string | null }[];
  /** false in step 1 (the idea, for non-technical people): no "Only look / Also change" per system. Default true. */
  ask_access?: boolean;
};
export type AudienceScaleCardSpec = CardBase & {
  type: "audience_scale";
  steps: string[];
  /** Server labels per step (preferred over the local ones). */
  labels?: Record<string, string>;
};
export type AutonomyPickerCardSpec = CardBase & {
  type: "autonomy_picker";
  levels: string[];
  /** Server labels per level (preferred over the local ones). */
  labels?: Record<string, string>;
  /** `"AU2"` when the "does a person check its work?" row is on the card. */
  oversight_question?: string | null;
};
export type ConfirmCardSpec = CardBase & {
  type: "confirm";
  /** `options` (optional, session 07): when present, editing the item offers these instead of free text. */
  /** `value` is display text; `raw` is the stored value (session 05). The backend maps an unchanged `value` back to `raw`. */
  /** `evidence` (session 09): where an upload finding came from ("From your deck, slide 3"). */
  items: {
    question_id: string;
    label: string;
    value: string;
    raw?: unknown;
    options?: Option[];
    multi?: boolean;
    evidence?: string | null;
  }[];
};

export type CardSpec =
  | ChoiceCardSpec
  | PatternPickerCardSpec
  | RoiCalculatorCardSpec
  | DataCheckerCardSpec
  | SystemPickerCardSpec
  | AudienceScaleCardSpec
  | AutonomyPickerCardSpec
  | ConfirmCardSpec;

export type CardType = CardSpec["type"];

/** `{<question_id>: value | "__unsure__" | "__skip__"}` — value shape depends on the card type. */
export type CardAnswers = Record<string, unknown>;

export const UNSURE = "__unsure__";
export const SKIP = "__skip__";

/* ── Session 09: uploads ───────────────────────────────────────────────── */

/** The pack's upload rules (`interview_upload_url`). */
export type UploadLimits = {
  allowed_types: string[];
  accept: string; // ".pdf,.docx,…" for <input accept>
  max_mb: number;
  max_pages: number;
  keep_files: boolean;
};

export type UploadUrlResponse = {
  initiative_id: string;
  limits: UploadLimits;
  upload_url?: string;
  s3_key?: string;
};

/**
 * `interview_upload_done` answered with a warning instead of a turn: personal details were found, the file is a
 * picture (can't be scanned first), or the scanner was down. Nothing reached the LLM; the file waits on the server
 * until the employee continues (`pii_confirmed`) or discards it.
 */
export type PiiWarning = {
  reason: "found" | "image" | "unchecked";
  found: string[]; // plain words: "ID numbers", "names"
  message: string;
  s3_key: string;
  filename: string;
};

export type UploadDoneResponse = TurnResponse | { initiative_id: string; pii_warning: PiiWarning };

/* ── UI-only ────────────────────────────────────────────────────────────── */

/** One transcript entry in the UI. `card` turns are answered cards shown read-only. */
export type Turn = {
  role: "user" | "agent" | "card";
  text: string;
  card?: CardSpec;
  answers?: CardAnswers;
  error?: boolean;
};

/* ── Runtime guards (session 08): a bad server response shows a friendly error, not a crash ── */

const isObj = (x: unknown): x is Record<string, unknown> =>
  typeof x === "object" && x !== null && !Array.isArray(x);
const isStr = (x: unknown): x is string => typeof x === "string";
const isNum = (x: unknown): x is number => typeof x === "number" && Number.isFinite(x);

function isCardSpec(x: unknown): boolean {
  return isObj(x) && isStr(x.card_id) && isStr(x.type) && isStr(x.title) && Array.isArray(x.question_ids);
}

function isSummary(x: unknown): boolean {
  return (
    Array.isArray(x) &&
    x.every(
      (s) =>
        isObj(s) &&
        isStr(s.title) &&
        Array.isArray(s.items) &&
        s.items.every((i) => isObj(i) && isStr(i.question_id) && isStr(i.label) && isStr(i.status)),
    )
  );
}

function isResult(x: unknown): boolean {
  return (
    isObj(x) &&
    (x.tier === null || x.tier === 1 || x.tier === 2 || x.tier === 3) &&
    typeof x.in_scope === "boolean" &&
    Array.isArray(x.explanation) &&
    isStr(x.decider) &&
    isNum(x.sla_days) &&
    Array.isArray(x.similar) &&
    Array.isArray(x.open_items)
  );
}

/** The response's language (`en` when an older server leaves it out or sends something else). */
export const langOf = (r: object): "he" | "en" =>
  (r as { language?: unknown }).language === "he" ? "he" : "en";

/** The response's language mode (`auto` when an older server leaves it out or sends something else). */
export const langModeOf = (r: object): "auto" | "he" | "en" => {
  const m = (r as { language_mode?: unknown }).language_mode;
  return m === "he" || m === "en" ? m : "auto";
};

export function isTurnResponse(x: unknown): x is TurnResponse {
  if (!isObj(x) || !isStr(x.initiative_id) || !x.initiative_id || !isStr(x.reply)) return false;
  if (typeof x.done !== "boolean" || !isSummary(x.summary)) return false;
  const p = x.progress;
  if (!isObj(p) || !isNum(p.answered) || !isNum(p.remaining) || !isStr(p.label)) return false;
  if (x.card != null && !isCardSpec(x.card)) return false;
  if (x.done && !isResult(x.result)) return false;
  if (x.turns !== undefined) {
    if (!Array.isArray(x.turns)) return false;
    const roles = ["user", "agent", "card"];
    if (!x.turns.every((t) => isObj(t) && roles.includes(t.role as string) && isStr(t.text))) return false;
  }
  return true;
}

export function isInitiativeList(x: unknown): x is InitiativeListItem[] {
  return (
    Array.isArray(x) &&
    x.every(
      (i) => isObj(i) && isStr(i.initiative_id) && isStr(i.status) && (i.tier === null || isNum(i.tier)),
    )
  );
}

export function isPiiWarningResponse(x: unknown): x is { initiative_id: string; pii_warning: PiiWarning } {
  if (!isObj(x) || !isObj(x.pii_warning)) return false;
  const w = x.pii_warning;
  return (
    isStr(w.reason) && Array.isArray(w.found) && isStr(w.message) && isStr(w.s3_key) && isStr(w.filename)
  );
}

export function isUploadUrlResponse(x: unknown): x is UploadUrlResponse {
  if (!isObj(x) || !isObj(x.limits)) return false;
  const l = x.limits;
  return Array.isArray(l.allowed_types) && isStr(l.accept) && isNum(l.max_mb);
}
