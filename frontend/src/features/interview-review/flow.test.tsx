import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { FlowBar, FlowTracker } from "./FlowTracker";
import { flowOf, stageOf, type StepKey, type StepState } from "./flow";
import type { Classification, Platform, ReviewDetail } from "./types";

const BASE: ReviewDetail = {
  initiative_id: "AIN-2026-AAAAAA",
  title: "Purchase request approvals",
  status: "in_review",
  phase: 1,
  owner: { name: "Dana Cohen", email: "dana@example.com" },
  department: "Finance",
  submitted_at: "2026-11-17T10:00:00Z",
  updated_at: "2026-11-17T10:00:00Z",
  tier: 3,
  tier_computed: 3,
  tier_provisional: false,
  tier_override: null,
  criteria: [],
  result: null,
  review: null,
  pending_question: null,
  rows: [],
  requests: [],
  history: [{ at: "2026-11-17T10:00:00Z", kind: "submitted", by: { name: "Dana Cohen" } }],
  turns: [],
  can_lower_tier_3: true,
  can_deep_dive: true,
  can_approve: false,
};
const REVIEWER = { name: "Rina Levi" };
const DD_OPEN = { at: "2026-11-17T11:00:00Z", by: REVIEWER, note: null, from_tier: 3 };
const DD_DONE = { ...DD_OPEN, done_at: "2026-11-18T09:00:00Z" };
const DECLARED = { declaration: { at: "2026-11-17T10:02:00Z", by: { name: "Dana Cohen" }, version: "1" } };

function classified(p: Platform, option: string): Classification {
  return {
    status: "done",
    at: "2026-11-17T10:01:00Z",
    result: {
      recommended_platform: p,
      platform_option: option,
      confidence: "high",
      scores: { COPILOT_AGENT: 2, POWER_PLATFORM: 9, AWS_CUSTOM_APP: 4 },
      summary: "",
      key_drivers: [],
      why_not_others: {},
      hard_rules_triggered: [],
      hybrid_option: null,
      suggested_components: [],
      risks_and_governance: [],
      estimated_complexity: "medium",
      missing_information: [],
      follow_up_questions: [],
    },
  };
}
const PP = classified("POWER_PLATFORM", "Canvas app + Power Automate");
const COPILOT = classified("COPILOT_AGENT", "Copilot Studio agent");
const PENDING: Classification = { status: "pending", at: "2026-11-17T10:00:05Z" };

const states = (d: ReviewDetail) =>
  Object.fromEntries(flowOf(d).map((s) => [s.key, s.state])) as Record<StepKey, StepState>;
const stepOf = (d: ReviewDetail, key: StepKey) => flowOf(d).find((s) => s.key === key)!;

describe("flowOf", () => {
  it("right after submit the platform is being classified", () => {
    expect(states({ ...BASE, classification: PENDING })).toEqual({
      idea: "done", platform: "current", deep_dive: "upcoming", confirmed: "upcoming", decision: "upcoming",
    });
    expect(stepOf({ ...BASE, classification: PENDING }, "platform").detail).toBe("Classifying…");
  });

  it("a Copilot idea skips the deep dive: the employee confirms, then the reviewer's decision", () => {
    const d = { ...BASE, ...DECLARED, tier: 2, classification: COPILOT, can_deep_dive: false, can_approve: true };
    expect(states(d)).toEqual({
      idea: "done", platform: "done", deep_dive: "skipped", confirmed: "done", decision: "current",
    });
    expect(stepOf(d, "platform").detail).toBe("Copilot agent: Copilot Studio agent");
    expect(stepOf(d, "deep_dive").detail).toBe("Not needed for Copilot");
    expect(stepOf(d, "confirmed").detail).toBe("Details confirmed");
  });

  it("a Power Platform idea waits for the reviewer to open the deep dive once confirmed; no decision yet", () => {
    const d = { ...BASE, ...DECLARED, classification: PP };
    expect(states(d)).toMatchObject({ platform: "done", deep_dive: "current", confirmed: "upcoming", decision: "upcoming" });
    expect(stepOf(d, "deep_dive").detail).toBe("Open the deep dive");
    const unconfirmed = { ...BASE, classification: PP };
    expect(stepOf(unconfirmed, "deep_dive")).toMatchObject({
      state: "waiting", detail: "Waiting for the employee to confirm the idea",
    });
  });

  it("the deep dive is with the employee once opened", () => {
    const s = states({ ...BASE, status: "deep_dive", phase: 2, deep_dive_opened: DD_OPEN, classification: PP,
      can_deep_dive: false });
    expect(s).toMatchObject({ deep_dive: "waiting", confirmed: "upcoming", decision: "upcoming" });
  });

  it("after the deep dive: classified again, then the level and the decision", () => {
    const again = { ...BASE, phase: 2 as const, deep_dive_opened: DD_DONE, classification: PENDING, can_deep_dive: false };
    expect(states(again)).toMatchObject({ platform: "current", deep_dive: "done", decision: "upcoming" });
    const unconfirmed = { ...again, classification: PP };
    expect(states(unconfirmed)).toMatchObject({ deep_dive: "done", confirmed: "waiting", decision: "upcoming" });
    const done = { ...unconfirmed, ...DECLARED };
    expect(states(done)).toMatchObject({ platform: "done", deep_dive: "done", confirmed: "done", decision: "current" });
    const asked = { ...done, pending_question: { text: "Which ERP?", by: REVIEWER, at: "2026-11-18T10:30:00Z" } };
    expect(states(asked).decision).toBe("waiting");
  });

  it("nothing is decided before the employee confirms", () => {
    const d = { ...BASE, tier: 1, classification: COPILOT, can_deep_dive: false };
    expect(states(d)).toMatchObject({ confirmed: "waiting", decision: "upcoming" });
    expect(stepOf(d, "confirmed").detail).toBe("Waiting for the employee to confirm");
  });

  it("an approval completes the flow; a rejection stops at the decision; out of scope stops at the idea", () => {
    const review = { status: "approved", conditions: [], note: null, by: REVIEWER, at: "2026-11-18T10:00:00Z" };
    const approved = { ...BASE, status: "approved", classification: COPILOT, review };
    expect(states(approved)).toMatchObject({ deep_dive: "skipped", decision: "done" });
    expect(stepOf(approved, "decision").detail).toBe("Approved by Rina Levi");
    const rejected = { ...approved, status: "rejected", review: { ...review, status: "rejected", note: "No" } };
    expect(states(rejected).decision).toBe("stopped");
    expect(states({ ...BASE, status: "out_of_scope" })).toEqual({
      idea: "stopped", platform: "skipped", deep_dive: "skipped", confirmed: "skipped", decision: "skipped",
    });
  });

  it("a failed recommendation is shown, not hidden", () => {
    expect(states({ ...BASE, classification: { status: "failed", at: "x", error: "boom" } }).platform).toBe("stopped");
  });
});

describe("stageOf (queue rows)", () => {
  it.each([
    [{ status: "idea_submitted", phase: 1 }, 1, "current"],
    [{ status: "in_review", phase: 1, waiting_for_employee: true }, 1, "waiting"],
    [{ status: "deep_dive", phase: 2, waiting_for_employee: true }, 2, "waiting"],
    [{ status: "submitted", phase: 2 }, 4, "current"],
    [{ status: "approved", phase: 2 }, 4, "done"],
    [{ status: "conditional", phase: 1 }, 4, "done"],
    [{ status: "pilot", phase: 2 }, 4, "done"],
    [{ status: "rejected", phase: 2 }, 4, "stopped"],
    [{ status: "out_of_scope", phase: 1 }, 0, "stopped"],
  ] as const)("%o → step %i, %s", (it_, index, state) => {
    expect(stageOf({ waiting_for_employee: false, ...it_ })).toMatchObject({ index, state });
  });
});

describe("rendering", () => {
  it("the tracker marks the current step", () => {
    render(<FlowTracker d={{ ...BASE, status: "deep_dive", phase: 2, deep_dive_opened: DD_OPEN, classification: PP }} />);
    const tracker = screen.getByTestId("flow-tracker");
    expect(tracker.getAttribute("aria-label")).toBe("Progress: Deep dive, with the employee");
    expect(tracker.querySelector('[aria-current="step"]')?.getAttribute("data-step")).toBe("deep_dive");
    expect(screen.getByText("The employee is answering")).toBeTruthy();
  });

  it("the tracker has five steps and is complete once approved; Copilot shows the skipped deep dive", () => {
    render(<FlowTracker d={{ ...BASE, status: "approved", classification: COPILOT, can_deep_dive: false,
      review: { status: "approved", conditions: [], note: null, by: REVIEWER, at: "2026-11-18T10:00:00Z" } }} />);
    const tracker = screen.getByTestId("flow-tracker");
    expect([...tracker.querySelectorAll("li[data-step]")].map((li) => li.getAttribute("data-step"))).toEqual([
      "idea", "platform", "deep_dive", "confirmed", "decision",
    ]);
    expect(tracker.getAttribute("aria-label")).toBe("Progress: complete");
    const dd = tracker.querySelector('[data-step="deep_dive"]')!;
    expect(dd.getAttribute("data-state")).toBe("skipped");
    expect(dd).toHaveTextContent("Not needed for Copilot");
  });

  it("'Your decision' takes the reviewer to the decide box; other steps are plain text", () => {
    const d = { ...BASE, ...DECLARED, tier: 2, classification: COPILOT, can_deep_dive: false, can_approve: true };
    render(<><FlowTracker d={d} /><section id="decide-box" tabIndex={-1} data-testid="decide-box" /></>);
    const box = screen.getByTestId("decide-box");
    box.scrollIntoView = vi.fn();
    fireEvent.click(screen.getByRole("button", { name: "Your decision" }));
    expect(box.scrollIntoView).toHaveBeenCalledWith({ behavior: "smooth", block: "start" });
    expect(document.activeElement).toBe(box);
    expect(screen.getAllByRole("button")).toHaveLength(1);
  });

  it("the queue bar names the stage", () => {
    render(<FlowBar it={{ status: "submitted", phase: 2, waiting_for_employee: false }} />);
    expect(screen.getByText("Ready for a decision")).toBeTruthy();
    const bar = screen.getByTestId("flow-bar");
    expect(bar.getAttribute("data-index")).toBe("4");
    expect(bar.querySelectorAll("span[title]")).toHaveLength(5);
  });
});
