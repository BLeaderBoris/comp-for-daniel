/* The Power Platform build guide: a checklist written by an agent (from Microsoft Learn) once a Power Platform
 * initiative is approved. Shape from the backend (backend/interview/pp_guide.py): `pp_guide` on the employee's
 * TurnResponse and on the review detail; the owner ticks steps off, reviewers read them. */

export type GuideStepKind = "environment" | "data" | "app" | "flow" | "ai" | "security" | "alm" | "test" | "other";

export type GuideStep = {
  id: string;
  /** In the initiative's language. */
  title: string;
  kind: GuideStepKind;
  why: string;
  /** Numbered sub-steps, plain text with line breaks. */
  how: string;
  /** Microsoft Learn pages the agent read (1–3). */
  docs: { title: string; url: string }[];
  optional: boolean;
  /** Ids of the steps to do first. */
  depends_on: string[];
  done: boolean;
  done_at: string | null;
  done_by: string | null;
};

export type GuidePhase = { id: string; title: string; steps: GuideStep[] };

export type PpGuide = {
  /** "none": approved before there were guides; the owner can ask for one. */
  status: "none" | "pending" | "done" | "failed";
  at: string | null;
  /** The classifier's Power Platform option, e.g. "Canvas app + Power Automate". */
  option: string | null;
  phases: GuidePhase[];
  progress: { done: number; total: number };
};

/** While the guide is being written (a few minutes: the agent reads the docs), the page checks back this often. */
export const GUIDE_POLL_MS = 10_000;

/** The guide with one step ticked or unticked, and the progress counted again (an optimistic update). */
export function withTick(g: PpGuide, stepId: string, done: boolean): PpGuide {
  const phases = g.phases.map((p) => ({
    ...p,
    steps: p.steps.map((s) => (s.id === stepId ? { ...s, done, done_at: done ? s.done_at : null } : s)),
  }));
  const steps = phases.flatMap((p) => p.steps);
  return { ...g, phases, progress: { done: steps.filter((s) => s.done).length, total: steps.length } };
}
