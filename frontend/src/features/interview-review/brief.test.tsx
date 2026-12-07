import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { DecisionBrief, suggestedConditions } from "./DecisionBrief";
import type { ReviewDetail, ReviewRow } from "./types";

const row = (question_id: string, value: string, status = "confirmed"): ReviewRow => ({
  question_id,
  section: "",
  label: question_id,
  question: "",
  value,
  status,
  source: "user_message",
  confidence: null,
  evidence: { text: "" },
  owner: null,
  note: null,
  affects_tier: false,
  updated_at: null,
  history: [],
});

const BASE: ReviewDetail = {
  initiative_id: "AIN-2026-AAAAAA",
  title: "Order intake automation",
  status: "submitted",
  phase: 2,
  owner: { name: "Dana Cohen", email: "dana@example.com" },
  department: "Fulfillment",
  submitted_at: "2026-11-17T10:00:00Z",
  updated_at: "2026-11-17T10:00:00Z",
  tier: 3,
  tier_computed: 3,
  tier_provisional: false,
  tier_override: null,
  criteria: [{ criterion: "Autonomy", level: 3, reason: "Acts in SAP", provisional: false }],
  result: null,
  review: null,
  pending_question: null,
  rows: [
    row("BP1", "Read purchase orders and create them in SAP"),
    row("US2", "15"),
    row("VL2", "20"),
    row("VL3", "0.7"),
    row("VL4", "579600"),
    row("CR1", "60000"),
    row("AU1", "Decides on its own"),
    row("AU2", "No"),
    row("SN1", "Yes", "inferred"),
  ],
  requests: [],
  history: [],
  turns: [],
  can_lower_tier_3: true,
};

describe("DecisionBrief", () => {
  it("shows the ask, hours saved from the ROI answers, and what is only guessed", () => {
    render(<DecisionBrief d={BASE} events={[{ at: "2026-11-17T10:00:00Z", text: "Submitted" }]} />);
    expect(screen.getByTestId("brief-ask")).toHaveTextContent("Read purchase orders and create them in SAP");
    const value = screen.getByTestId("brief-value");
    expect(value).toHaveTextContent("estimates");
    expect(value).toHaveTextContent("9,660"); // 15 × 20 × 0.7 × 46
    expect(value).toHaveTextContent("579,600");
    const unsettled = within(screen.getByTestId("brief-unsettled"));
    expect(unsettled.getByText("SN1:", { exact: false })).toBeInTheDocument();
    expect(screen.getByTestId("brief-risk")).toHaveTextContent("High");
    expect(screen.getByTestId("brief-activity")).toHaveTextContent("Submitted");
  });

  it("free-text answers aren't turned into numbers", () => {
    const d = { ...BASE, rows: [row("US2", "about 15, maybe 20 later"), row("VL2", "20 h/week each")] };
    render(<DecisionBrief d={d} events={[]} />);
    expect(screen.getByTestId("brief-value")).toHaveTextContent("No numbers yet");
  });

  it("suggests conditions from the answers", () => {
    const out = suggestedConditions(BASE);
    expect(out).toContain("A person reviews a sample of what it did each week during the first month");
    expect(out.some((c) => c.startsWith("Personal details"))).toBe(true);
  });
});
