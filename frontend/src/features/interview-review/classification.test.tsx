import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { api } from "@/lib/api";
import { toast } from "sonner";
import { TooltipProvider } from "@/components/ui/overlays";
import { CLASSIFY_POLL_MS } from "./ClassificationPanel";
import { ReviewPage } from "./ReviewPage";
import type { Classification, ReviewDetail, ReviewList, ReviewRow } from "./types";

vi.mock("sonner", () => ({
  toast: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn(), info: vi.fn(), warning: vi.fn() }),
}));

const qc = () =>
  new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });

function wrap(ui: ReactNode) {
  return render(
    <QueryClientProvider client={qc()}>
      <TooltipProvider>
        <MemoryRouter initialEntries={["/interview-review?initiative=AIN-2026-AAAAAA"]}>
          <Routes>
            <Route path="/interview-review" element={ui} />
          </Routes>
        </MemoryRouter>
      </TooltipProvider>
    </QueryClientProvider>,
  );
}

const LIST: ReviewList = { role: "champion", items: [] };

/** The recommendation lives on the rail's Platform tab. */
async function openPlatformTab() {
  fireEvent.click(await screen.findByRole("radio", { name: /^Platform/ }));
}

const BASE: ReviewDetail = {
  initiative_id: "AIN-2026-AAAAAA",
  title: "Benefits Q&A assistant",
  status: "submitted",
  phase: 2,
  owner: { name: "Dana Cohen", email: "dana@example.com" },
  department: "HR",
  submitted_at: "2026-11-17T10:00:00Z",
  updated_at: "2026-11-17T10:00:00Z",
  tier: 2,
  tier_computed: 2,
  tier_provisional: false,
  tier_override: null,
  criteria: [],
  result: null,
  review: null,
  pending_question: null,
  rows: [],
  requests: [],
  history: [],
  turns: [],
  can_lower_tier_3: false,
};

const DONE: Classification = {
  status: "done",
  at: new Date(Date.now() - 2 * 3_600_000).toISOString(),
  by: { name: "Rina Champion" },
  result: {
    recommended_platform: "POWER_PLATFORM",
    platform_option: "Model-driven app + Power Automate",
    confidence: "medium",
    scores: { COPILOT_AGENT: 4, POWER_PLATFORM: 8, AWS_CUSTOM_APP: 3 },
    summary: "A structured approval process over Dataverse records.",
    key_drivers: [{ text: "Structured records", sources: ["DS1", "ZZ9"] }, "Approval steps"],
    why_not_others: { COPILOT_AGENT: "Not a Q&A use case", AWS_CUSTOM_APP: "No custom code needed" },
    hard_rules_triggered: [],
    hybrid_option: null,
    suggested_components: ["Dataverse table"],
    risks_and_governance: ["DLP policy for connectors"],
    estimated_complexity: "medium",
    missing_information: [],
    follow_up_questions: ["כמה בקשות בחודש?"],
  },
};

const withC = (classification: Classification | null): ReviewDetail => ({ ...BASE, classification });

afterEach(() => vi.restoreAllMocks());

describe("ClassificationPanel", () => {
  it("shows a finished recommendation with scores and the lists", async () => {
    vi.spyOn(api, "reviewList").mockResolvedValue(LIST);
    vi.spyOn(api, "reviewGet").mockResolvedValue(withC(DONE));
    wrap(<ReviewPage />);
    await openPlatformTab();
    const panel = await screen.findByTestId("classification");
    expect(within(panel).getByText("Recommended platform")).toBeInTheDocument();
    expect(within(panel).getByText("Power Platform", { selector: "p" })).toBeInTheDocument();
    expect(within(panel).getByText("Model-driven app + Power Automate")).toBeInTheDocument();
    expect(within(panel).getByText("medium confidence")).toBeInTheDocument();
    expect(within(panel).getByRole("meter", { name: "Power Platform score" })).toHaveAttribute("aria-valuenow", "8");
    expect(within(panel).getByRole("meter", { name: "Copilot agent score" })).toHaveAttribute("aria-valuenow", "4");
    expect(within(panel).getByText("Structured records")).toBeInTheDocument();
    expect(within(panel).getByText("כמה בקשות בחודש?")).toBeInTheDocument();
    // Empty sections are left out.
    expect(within(panel).queryByText("Hard rules triggered")).toBeNull();
    expect(within(panel).queryByText("Hybrid option")).toBeNull();
    expect(within(panel).getByText(/Updated 2h ago/)).toHaveTextContent("by Rina Champion");
    expect(screen.getByText(/Check it before deciding/)).toBeInTheDocument();
  });

  it("names the answers behind a driver by their label, never by question ID", async () => {
    const row: ReviewRow = { question_id: "DS1", section: "Data", label: "Where the data lives",
      question: "Where does the data live?", value: "Dataverse", status: "confirmed", source: "user_message",
      confidence: 0.9, evidence: { text: "Dataverse" }, owner: null, note: null, affects_tier: false, updated_at: null,
      history: [] };
    vi.spyOn(api, "reviewList").mockResolvedValue(LIST);
    vi.spyOn(api, "reviewGet").mockResolvedValue({ ...withC(DONE), rows: [row] });
    wrap(<ReviewPage />);
    await openPlatformTab();
    const from = await within(await screen.findByTestId("classification")).findByTestId("classification-sources");
    expect(from).toHaveTextContent("From: Where the data lives");
    expect(within(from).getByText("Where the data lives")).toHaveAttribute("title", "Where does the data live?");
    // The ID with no answer on this initiative is left out; no ID shows anywhere.
    expect(screen.getByTestId("classification")).not.toHaveTextContent(/DS1|ZZ9/);
  });

  it("shows nothing before there is a classification", async () => {
    vi.spyOn(api, "reviewList").mockResolvedValue(LIST);
    vi.spyOn(api, "reviewGet").mockResolvedValue(withC(null));
    wrap(<ReviewPage />);
    await screen.findByTestId("review-detail");
    expect(screen.queryByTestId("classification")).toBeNull();
  });

  it("polls while classifying, then shows the result", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      vi.spyOn(api, "reviewList").mockResolvedValue(LIST);
      const get = vi
        .spyOn(api, "reviewGet")
        .mockResolvedValueOnce(withC({ status: "pending", at: new Date().toISOString() }))
        .mockResolvedValue(withC(DONE));
      wrap(<ReviewPage />);
      await openPlatformTab();
      const panel = await screen.findByTestId("classification");
      expect(within(panel).getByText("Classifying…")).toBeInTheDocument();
      expect(within(panel).getByRole("button", { name: /Run again/ })).toBeDisabled();
      await vi.advanceTimersByTimeAsync(CLASSIFY_POLL_MS + 100);
      await waitFor(() => expect(screen.queryByText("Classifying…")).toBeNull());
      expect(within(screen.getByTestId("classification")).getByText("Model-driven app + Power Automate")).toBeInTheDocument();
      // Done: no more polling.
      const calls = get.mock.calls.length;
      await vi.advanceTimersByTimeAsync(CLASSIFY_POLL_MS * 3);
      expect(get.mock.calls.length).toBe(calls);
    } finally {
      vi.useRealTimers();
    }
  });

  it("shows why it failed, and 'Run again' posts to the endpoint", async () => {
    vi.spyOn(api, "reviewList").mockResolvedValue(LIST);
    vi.spyOn(api, "reviewGet").mockResolvedValue(
      withC({ status: "failed", at: "2026-11-17T10:00:00Z", error: "The recommendation could not be produced. Try running it again." }),
    );
    const classify = vi
      .spyOn(api, "reviewClassify")
      .mockResolvedValue(withC({ status: "pending", at: new Date().toISOString(), by: { name: "Rina" } }));
    wrap(<ReviewPage />);
    await openPlatformTab();
    const panel = await screen.findByTestId("classification");
    expect(within(panel).getByText("The recommendation could not be produced. Try running it again.")).toBeInTheDocument();
    fireEvent.click(within(panel).getByRole("button", { name: /Run again/ }));
    await waitFor(() => expect(classify).toHaveBeenCalledWith("AIN-2026-AAAAAA"));
    expect(toast.success).toHaveBeenCalledWith("Classification started");
    expect(await within(panel).findByText("Classifying…")).toBeInTheDocument();
    expect(within(panel).getByRole("button", { name: /Run again/ })).toBeDisabled();
  });
});

describe("Review details", () => {
  it("the brief shows the recommendation, one click from the full panel; Activity has the conversation", async () => {
    vi.spyOn(api, "reviewList").mockResolvedValue(LIST);
    vi.spyOn(api, "reviewGet").mockResolvedValue({
      ...withC(DONE),
      turns: [{ role: "user", text: "We need a request form" }],
    });
    wrap(<ReviewPage />);
    const rail = await screen.findByTestId("review-details");
    expect(within(rail).getByRole("radio", { name: /^Answers/ })).toHaveAttribute("aria-checked", "true");
    expect(within(rail).queryByTestId("classification")).toBeNull();
    const peek = screen.getByTestId("brief-recommendation");
    expect(peek).toHaveTextContent("Power Platform");
    expect(peek).toHaveTextContent("8 / 10");
    fireEvent.click(within(peek).getByRole("button", { name: /Full recommendation/ }));
    expect(await within(rail).findByTestId("classification")).toBeInTheDocument();
    fireEvent.click(within(rail).getByRole("radio", { name: /^Activity/ }));
    expect(within(rail).getByText("We need a request form")).toBeInTheDocument();
  });
});
