import { describe, expect, it } from "vitest";
import { computeRoi, peopleSteps, PEOPLE_STEPS, sharePctFromDefault } from "./roi";

describe("ROI formula", () => {
  it("yearly hours = people × hours × share × working weeks; value = hours × hourly cost", () => {
    expect(
      computeRoi({ people: 5, hoursPerWeek: 1, sharePct: 100, workingWeeks: 46, hourlyCost: 50 }),
    ).toEqual({
      yearlyHours: 230,
      yearlyValue: 11500,
    });
    // 3 × 2 × 0.6 × 46 = 165.6 h → 166 shown; value uses the unrounded hours.
    expect(
      computeRoi({ people: 3, hoursPerWeek: 2, sharePct: 60, workingWeeks: 46, hourlyCost: 80 }),
    ).toEqual({
      yearlyHours: 166,
      yearlyValue: 13248,
    });
    expect(
      computeRoi({ people: 10, hoursPerWeek: 0, sharePct: 50, workingWeeks: 46, hourlyCost: 50 }).yearlyValue,
    ).toBe(0);
  });

  it("reads share_saved as a fraction (≤ 1) or a percentage, snapped to 5", () => {
    expect(sharePctFromDefault(0.6)).toBe(60);
    expect(sharePctFromDefault(1)).toBe(100);
    expect(sharePctFromDefault(60)).toBe(60);
    expect(sharePctFromDefault(0.33)).toBe(35);
    expect(sharePctFromDefault(140)).toBe(100);
  });

  it("people steps go 1–500 and keep an off-step default", () => {
    expect(PEOPLE_STEPS[0]).toBe(1);
    expect(PEOPLE_STEPS.at(-1)).toBe(500);
    expect(peopleSteps(5)).toBe(PEOPLE_STEPS);
    expect(peopleSteps(35)).toContain(35);
    expect(peopleSteps(9999).at(-1)).toBe(500);
  });
});
