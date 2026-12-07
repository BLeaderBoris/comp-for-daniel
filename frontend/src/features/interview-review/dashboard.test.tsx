import { fireEvent, render, screen, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "@/lib/api";
import { ReviewPage } from "./ReviewPage";
import { stageOfItem, summarize } from "./ReviewDashboard";
import type { ReviewListItem } from "./types";

/** Shows where the console navigated (?initiative=<id>). */
function Where() {
  return <span data-testid="where">{useLocation().search}</span>;
}

const NOW = Date.parse("2026-11-29T12:00:00Z");
const daysAgo = (n: number) => new Date(NOW - n * 86_400_000).toISOString();

const item = (over: Partial<ReviewListItem>): ReviewListItem => ({
  initiative_id: "AIN-2026-AAAAAA",
  title: "Benefits Q&A assistant",
  status: "submitted",
  tier: 2,
  tier_overridden: false,
  tier_provisional: false,
  owner_name: "Dana Cohen",
  department: "HR",
  submitted_at: daysAgo(2),
  updated_at: daysAgo(1),
  waiting_for_employee: false,
  phase: 2,
  platform: "COPILOT_AGENT",
  confirmed: true,
  pending_question: false,
  decision: null,
  decided_at: null,
  decided_by: null,
  sla_days: 10,
  hours_saved: null,
  value_per_year: null,
  budget: null,
  ...over,
});

const ITEMS: ReviewListItem[] = [
  item({ initiative_id: "A", title: "Ready one", submitted_at: daysAgo(3) }),
  item({ initiative_id: "B", title: "Old one", submitted_at: daysAgo(14), tier: 3 }),
  item({ initiative_id: "C", title: "Loan tracker", phase: 1, platform: "POWER_PLATFORM" }),
  item({ initiative_id: "D", title: "Not confirmed", confirmed: false }),
  item({ initiative_id: "E", title: "Deep diving", status: "deep_dive", waiting_for_employee: true }),
  item({ initiative_id: "F", title: "Approved one", status: "approved", decision: "approved", decided_at: daysAgo(5),
    decided_by: "Rina Levi", value_per_year: 1000, department: "Finance" }),
  item({ initiative_id: "G", title: "With numbers", hours_saved: 9660, value_per_year: 579_600, budget: 60_000 }),
];

describe("overview", () => {
  afterEach(() => vi.restoreAllMocks());

  it("puts each initiative at the reviewer's or the employee's step", () => {
    const stages = Object.fromEntries(ITEMS.map((it) => [it.initiative_id, stageOfItem(it)]));
    expect(stages).toEqual({
      A: "decide", B: "decide", C: "open_deep_dive", D: "confirm", E: "deep_dive", F: "decided", G: "decide",
    });
    const s = summarize(ITEMS, NOW);
    const mine = s.mine.map((it) => it.initiative_id);
    expect(mine.slice(0, 2)).toEqual(["B", "A"]); // oldest first
    expect([...mine].sort()).toEqual(["A", "B", "C", "G"]);
    expect(s.overdue.map((it) => it.initiative_id)).toEqual(["B"]);
    expect(s.recent.map((it) => it.initiative_id)).toEqual(["F"]);
    expect(s.sum(s.active, "value_per_year")).toBe(579_600);
    expect(s.sum(s.approved, "value_per_year")).toBe(1000);
  });

  it("is what AI Reviews shows when no initiative is open; a row opens the initiative", async () => {
    vi.spyOn(api, "reviewList").mockResolvedValue({ role: "champion", items: ITEMS });
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter initialEntries={["/interview-review"]}>
          <Routes>
            <Route
              path="/interview-review"
              element={
                <>
                  <ReviewPage />
                  <Where />
                </>
              }
            />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );
    const dash = await screen.findByTestId("review-dashboard");
    expect(within(screen.getByTestId("stat-decide")).getByText("3")).toBeInTheDocument();
    expect(within(screen.getByTestId("stat-open_deep_dive")).getByText("1")).toBeInTheDocument();
    const needs = within(dash).getByTestId("needs-you");
    expect(needs).toHaveTextContent("overdue");
    expect(within(dash).getByTestId("recent-decisions")).toHaveTextContent("Rina Levi");
    expect(within(dash).getByTestId("value")).toHaveTextContent("579,600");
    fireEvent.click(within(needs).getByRole("button", { name: "Old one" }));
    expect(screen.getByTestId("where")).toHaveTextContent("?initiative=B");
  });
});
