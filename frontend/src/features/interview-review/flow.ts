/* Where an initiative is in its life: idea → platform → deep dive → employee confirmed → decision.
 *
 * The platform is classified right after the idea is submitted. A Copilot agent needs no deep dive (the employee gets
 * ready-to-paste prompts); Power Platform and AWS ideas go through the deep dive a reviewer opens, then the platform is
 * classified again. A reviewer decides only after the employee confirmed the details; the
 * level is a suggestion shown in the header.
 *
 * Derived only from what the review API already returns (status, phase, deep_dive_opened, classification, review,
 * pending_question, tier, tier_override, history), so the tracker never disagrees with the rest of the console.
 * `flowOf` is the full version for the detail page; `stageOf` the compact one for a queue row (less data). */
import { REVIEW_STRINGS, type ReviewStrings } from "./i18n";
import type { ReviewDetail, ReviewListItem } from "./types";

export type StepKey = "idea" | "platform" | "deep_dive" | "confirmed" | "decision";
/** done · current (the reviewer's move, or work in progress) · waiting (the employee's move) · skipped (not needed) ·
 * stopped (ended here, or needs attention) · upcoming */
export type StepState = "done" | "current" | "waiting" | "skipped" | "stopped" | "upcoming";

export type FlowStep = { key: StepKey; label: string; state: StepState; detail?: string; at?: string | null };

export const STEP_KEYS: StepKey[] = ["idea", "platform", "deep_dive", "confirmed", "decision"];

const APPROVED = new Set(["approved", "conditional", "pilot", "pilot_approved"]);

const who = (p?: { name?: string | null; email?: string | null } | null) => p?.name || p?.email || undefined;
export function flowOf(d: ReviewDetail, s: ReviewStrings = REVIEW_STRINGS.en): FlowStep[] {
  const t = s.brief.flow;
  const step = (key: StepKey, state: StepState, detail?: string, at?: string | null): FlowStep => ({
    key,
    label: s.brief.step[key],
    state,
    detail,
    at: at ?? null,
  });
  const submitted = d.history?.find((e) => e.kind === "submitted");
  const ideaAt = submitted?.at ?? d.submitted_at;

  if (d.status === "out_of_scope") {
    return [
      step("idea", "stopped", t.outOfScope, ideaAt),
      ...STEP_KEYS.slice(1).map((k) => step(k, "skipped")),
    ];
  }

  const dd = d.deep_dive_opened ?? null;
  const ddDone = !!dd?.done_at;
  const decision = d.review?.status ?? null;
  const decided = !!decision;
  const asked = !!d.pending_question;
  const updating = d.status === "reopened";
  const c = d.classification ?? null;
  const result = c?.status === "done" ? (c.result ?? null) : null;
  const copilot = result?.recommended_platform === "COPILOT_AGENT";
  const ppAws = !!result && !copilot;

  // 1. The idea (step 1 of the interview)
  const idea = step("idea", "done", undefined, ideaAt);

  // 2. The platform: classified right after the idea, and again after a deep dive
  let platform: FlowStep;
  if (!c) platform = step("platform", "upcoming");
  else if (c.status === "pending") platform = step("platform", "current", s.brief.classifying, c.at);
  else if (result) {
    const name = s.shared.platform[result.recommended_platform] ?? result.recommended_platform;
    platform = step("platform", "done", result.platform_option ? `${name}: ${result.platform_option}` : name, c.at);
  } else platform = step("platform", "stopped", t.failed, c.at);

  // 3. The deep dive (step 2 of the interview): Power Platform / AWS only
  let deepDive: FlowStep;
  if (updating) deepDive = step("deep_dive", "waiting", t.updatingAnswers);
  else if (ddDone) deepDive = step("deep_dive", "done", t.completed, dd?.done_at);
  else if (dd) deepDive = step("deep_dive", "waiting", t.answering, dd.at);
  else if (copilot) deepDive = step("deep_dive", "skipped", t.notNeededCopilot);
  else if (decided) deepDive = step("deep_dive", "skipped", t.notNeeded);
  else if (ppAws && d.phase === 1)
    deepDive = d.declaration
      ? step("deep_dive", "current", t.openDeepDive)
      : step("deep_dive", "waiting", t.waitingIdeaConfirm);
  else deepDive = step("deep_dive", "upcoming");

  // 4. The employee's "I confirm": nothing is decided before it. For Power Platform / AWS the one that counts for
  // the decision comes after the deep dive (opening the deep dive clears the first one).
  let confirmed: FlowStep;
  if (ppAws && !ddDone && !decided) confirmed = step("confirmed", "upcoming");
  else if (d.declaration) confirmed = step("confirmed", "done", t.detailsConfirmed, d.declaration.at);
  else if (decided) confirmed = step("confirmed", "skipped");
  else if (updating || (dd && !ddDone) || c?.status === "pending") confirmed = step("confirmed", "upcoming");
  else confirmed = step("confirmed", "waiting", t.waitingConfirm);

  // 5. The decision (a reviewer)
  let decisionStep: FlowStep;
  if (decision) {
    const text = s.shared.decision[decision] ?? decision;
    const by = who(d.review?.by);
    decisionStep = step("decision", APPROVED.has(decision) ? "done" : "stopped", by ? t.decisionBy(text, by) : text,
      d.review?.at);
  } else if (updating || (dd && !ddDone) || (ppAws && !ddDone) || c?.status === "pending" || !d.declaration) {
    decisionStep = step("decision", "upcoming");
  } else if (asked) {
    decisionStep = step("decision", "waiting", t.waitingAnswer, d.pending_question?.at);
  } else decisionStep = step("decision", "current", t.decide);

  return [idea, platform, deepDive, confirmed, decisionStep];
}

/** Queue row: the step it's at and its state, from the list fields only (no platform there). */
export function stageOf(
  it: Pick<ReviewListItem, "status" | "phase" | "waiting_for_employee">,
  s: ReviewStrings = REVIEW_STRINGS.en,
): {
  index: number;
  state: StepState;
  text: string;
} {
  const at = (key: StepKey, state: StepState, text: string) => ({ index: STEP_KEYS.indexOf(key), state, text });
  const t = s.brief.stage;
  const decision = s.shared.decision;
  switch (it.status) {
    case "out_of_scope":
      return at("idea", "stopped", t.otherProcess);
    case "deep_dive":
      return at("deep_dive", "waiting", t.deepDive);
    case "reopened":
      return at("deep_dive", "waiting", t.updating);
    case "approved":
    case "pilot":
      return at("decision", "done", decision.approved);
    case "conditional":
      return at("decision", "done", decision.conditional);
    case "pilot_approved":
      return at("decision", "done", decision.pilot_approved);
    case "rejected":
    case "deferred":
      return at("decision", "stopped", decision[it.status]);
    default: // idea_submitted, submitted, in_review
      if (it.phase === 1) return at("platform", it.waiting_for_employee ? "waiting" : "current", t.newIdea);
      return at("decision", it.waiting_for_employee ? "waiting" : "current", t.readyToDecide);
  }
}
