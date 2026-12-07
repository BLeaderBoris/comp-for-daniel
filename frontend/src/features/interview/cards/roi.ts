import { localeOf, type Lang } from "../i18n";

/** ROI the employee can see (knowledge map, *ROI the employee can see*). Pure, so it is unit-tested on its own. */

export interface RoiInput {
  people: number;
  hoursPerWeek: number;
  /** Share of the time saved, as a percentage 0–100. */
  sharePct: number;
  workingWeeks: number;
  hourlyCost: number;
}

/** Yearly hours saved = people × hours per week × share saved × working weeks. Value = hours × hourly cost. */
export function computeRoi({ people, hoursPerWeek, sharePct, workingWeeks, hourlyCost }: RoiInput) {
  const yearlyHours = people * hoursPerWeek * (sharePct / 100) * workingWeeks;
  return { yearlyHours: Math.round(yearlyHours), yearlyValue: Math.round(yearlyHours * hourlyCost) };
}

/**
 * The spec's `defaults.share_saved` may be a fraction (0.6, what the mock sends) or a percentage (60).
 * Values ≤ 1 are read as fractions. Returned as a percentage snapped to the slider's step of 5.
 */
export function sharePctFromDefault(share: number): number {
  const pct = share <= 1 ? share * 100 : share;
  return Math.min(100, Math.max(0, Math.round(pct / 5) * 5));
}

/** "Log-ish" steps for the people slider, 1–500: fine steps for small teams, coarse ones for big groups. */
export const PEOPLE_STEPS = [
  1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 12, 15, 20, 25, 30, 40, 50, 60, 75, 100, 125, 150, 200, 250, 300, 400, 500,
];

/** People steps with `value` included (so a pack default like 35 is kept exactly). */
export function peopleSteps(value: number): number[] {
  const v = Math.min(500, Math.max(1, Math.round(value)));
  return PEOPLE_STEPS.includes(v) ? PEOPLE_STEPS : [...PEOPLE_STEPS, v].sort((a, b) => a - b);
}

/** Numbers in the conversation's locale (`he-IL` in Hebrew, `en-US` otherwise). */
export const formatNumber = (n: number, lang: Lang = "en") => n.toLocaleString(localeOf(lang));

/** The hourly cost to use: the pack's cost for the employee's role when the spec has one, else `hourly_cost`. */
export function hourlyCostOf(spec: {
  hourly_cost: number;
  hourly_cost_by_role?: Record<string, number>;
  role?: string;
}): number {
  const byRole = spec.role ? spec.hourly_cost_by_role?.[spec.role] : undefined;
  return typeof byRole === "number" && Number.isFinite(byRole) ? byRole : spec.hourly_cost;
}
