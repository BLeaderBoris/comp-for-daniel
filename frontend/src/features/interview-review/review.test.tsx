import { fireEvent, render, renderHook, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, type ReactNode } from "react";
import { api, ApiError } from "@/lib/api";
import { TooltipProvider } from "@/components/ui/overlays";
import { MyInitiatives } from "@/features/interview/MyInitiatives";
import { ResultView } from "@/features/interview/ResultView";
import { interviewClient } from "@/features/interview/interviewClient";
import { __askMock, __resetMock, mockApi, setMockDelay } from "@/features/interview/mockApi";
import { useInterview } from "@/features/interview/useInterview";
import { groupsFromToken, isReviewer } from "./access";
import { REVIEW_STRINGS } from "./i18n";

const { needsDeclaration: NEEDS_DECLARATION, needsDeepDive: NEEDS_DEEP_DIVE } = REVIEW_STRINGS.en.shared;
import { OwnerAnswerPage } from "./OwnerAnswerPage";
import { ReviewPage, ROUND_POLL_MS } from "./ReviewPage";
import type { CopilotPrompts } from "@/features/interview/prompts/types";
import type { Classification, Platform, ReviewDetail, ReviewList } from "./types";

vi.mock("sonner", () => ({
  toast: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn(), info: vi.fn(), warning: vi.fn() }),
}));

const qc = () =>
  new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });

function wrap(ui: ReactNode, path = "/", route = "/") {
  return render(
    <QueryClientProvider client={qc()}>
      <TooltipProvider>
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route path={route} element={ui} />
          </Routes>
        </MemoryRouter>
      </TooltipProvider>
    </QueryClientProvider>,
  );
}

const LIST: ReviewList = {
  role: "champion",
  items: [
    {
      initiative_id: "AIN-2026-AAAAAA",
      title: "Benefits Q&A assistant",
      status: "submitted",
      tier: 2,
      tier_overridden: false,
      tier_provisional: false,
      owner_name: "Dana Cohen",
      department: "HR",
      submitted_at: "2026-11-17T10:00:00Z",
      updated_at: "2026-11-17T10:00:00Z",
      waiting_for_employee: false,
    },
  ],
};

const DETAIL: ReviewDetail = {
  initiative_id: "AIN-2026-AAAAAA",
  title: "Benefits Q&A assistant",
  status: "in_review",
  owner: { name: "Dana Cohen", email: "dana@example.com" },
  department: "HR",
  submitted_at: "2026-11-17T10:00:00Z",
  updated_at: "2026-11-17T10:00:00Z",
  tier: 3,
  tier_computed: 3,
  tier_provisional: false,
  tier_override: null,
  criteria: [
    {
      criterion: "Who uses it",
      level: 3,
      reason: "It is shared beyond one business unit.",
      provisional: false,
    },
  ],
  result: null,
  review: null,
  pending_question: null,
  rows: [
    {
      question_id: "BP1",
      section: "Problem",
      label: "The idea",
      question: "What problem?",
      value: "Employees keep asking about benefits",
      status: "confirmed",
      source: "user_message",
      confidence: 0.95,
      evidence: { text: "“Employees keep asking”", quote: "Employees keep asking", turn: 2 },
      owner: null,
      note: null,
      affects_tier: false,
      updated_at: "2026-11-17T10:00:00Z",
      history: [
        { value: "Benefits bot", status: "inferred", source: "user_message", at: "2026-11-17T09:00:00Z" },
      ],
    },
  ],
  requests: [
    {
      request_id: "abc123abc123",
      question_id: "BP1",
      owner_role: "site_owner",
      owner_email: "site@corp.example",
      status: "open",
      created_at: "2026-11-17T10:00:00Z",
      expires: "2026-12-01T10:00:00Z",
      emailed: true,
    },
  ],
  history: [{ at: "2026-11-17T10:00:00Z", kind: "submitted", by: { name: "Dana Cohen" } }],
  turns: [{ role: "user", text: "Employees keep asking" }],
  can_lower_tier_3: true,
};

/** A finished recommendation for `platform`. */
function classified(platform: Platform, option: string): Classification {
  return {
    status: "done",
    at: "2026-11-17T10:01:00Z",
    result: {
      recommended_platform: platform,
      platform_option: option,
      confidence: "high",
      scores: { COPILOT_AGENT: 9, POWER_PLATFORM: 4, AWS_CUSTOM_APP: 2 },
      summary: "",
      key_drivers: [],
      why_not_others: {},
      hard_rules_triggered: [],
      hybrid_option: null,
      suggested_components: [],
      risks_and_governance: [],
      estimated_complexity: "low",
      missing_information: [],
      follow_up_questions: [],
    },
  };
}

const PROMPTS: CopilotPrompts = {
  status: "done",
  at: "2026-11-17T10:02:00Z",
  error: null,
  option: { key: "copilot_studio", label: "Copilot Studio agent" },
  items: [
    { id: "description", title: "Agent description", where: "Copilot Studio › Overview › Description", text: "Answers benefits questions." },
    { id: "instructions", title: "Instructions", where: "Copilot Studio › Overview › Instructions", text: "Use only HR policies." },
  ],
  links: [{ label: "Open Copilot Studio", url: "https://copilotstudio.microsoft.com" }],
};

afterEach(() => vi.restoreAllMocks());

describe("access", () => {
  it("reads cognito:groups from the id token", () => {
    const payload = btoa(JSON.stringify({ sub: "x", "cognito:groups": ["ai-reviewers"] }))
      .replace(/\+/g, "-")
      .replace(/\//g, "_")
      .replace(/=+$/, "");
    expect(groupsFromToken(`h.${payload}.s`)).toEqual(["ai-reviewers"]);
    expect(isReviewer(groupsFromToken(`h.${payload}.s`))).toBe(true);
    expect(groupsFromToken("garbage")).toEqual([]);
    expect(groupsFromToken(null)).toEqual([]);
    expect(isReviewer(["staff"])).toBe(false);
  });
});

describe("ReviewPage", () => {
  it("shows the queue, the evidence and history, and guards the actions", async () => {
    vi.spyOn(api, "reviewList").mockResolvedValue(LIST);
    vi.spyOn(api, "reviewGet").mockResolvedValue(DETAIL);
    const decide = vi.spyOn(api, "reviewDecide").mockResolvedValue({ ...DETAIL, status: "conditional" });
    const override = vi.spyOn(api, "reviewOverrideTier").mockResolvedValue(DETAIL);
    wrap(<ReviewPage />, "/interview-review?initiative=AIN-2026-AAAAAA", "/interview-review");

    expect(await screen.findByRole("button", { name: /Benefits Q&A assistant/ })).toBeInTheDocument();
    const detail = await screen.findByTestId("review-detail");
    expect(within(detail).getByText("“Employees keep asking”")).toBeInTheDocument();
    expect(within(detail).getByText(/Changed 1×/)).toBeInTheDocument();
    fireEvent.click(within(detail).getByRole("radio", { name: /Waiting/ }));
    expect(within(detail).getByText(/site@corp.example/)).toBeInTheDocument();

    // Conditional needs at least one condition.
    fireEvent.click(screen.getByRole("radio", { name: "Approve with these conditions" }));
    const save = screen.getByRole("button", { name: "Save decision" });
    expect(save).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Conditions, one per line"), {
      target: { value: "Only the HR site\n\nReview before sharing wider" },
    });
    fireEvent.click(save);
    await waitFor(() =>
      expect(decide).toHaveBeenCalledWith(
        "AIN-2026-AAAAAA",
        "conditional",
        ["Only the HR site", "Review before sharing wider"],
        "",
        expect.anything(),
      ),
    );

    // The level is a suggestion: the central AI team (can_lower_tier_3) can lower a level 3, with a reason.
    expect(within(detail).getByTestId("suggested-level")).toHaveTextContent("Suggested level 3 of 3");
    fireEvent.click(within(screen.getByTestId("review-details")).getByRole("radio", { name: "Level" }));
    expect(screen.getByText("Change the suggested level")).toBeInTheDocument();
    const change = screen.getByRole("button", { name: "Change level" });
    fireEvent.click(screen.getByRole("radio", { name: "Level 2" }));
    expect(change).toBeDisabled(); // no reason yet
    fireEvent.change(screen.getByLabelText("Reason for the change"), {
      target: { value: "Small scope really" },
    });
    expect(screen.queryByText(/can't be lowered/)).toBeNull();
    expect(change).toBeEnabled();
    // The same level is not a change.
    fireEvent.click(screen.getByRole("radio", { name: "Level 3" }));
    fireEvent.change(screen.getByLabelText("Reason for the change"), {
      target: { value: "Payroll data later" },
    });
    expect(screen.getByText("Pick a different level to change it.")).toBeInTheDocument();
    expect(change).toBeDisabled();
    expect(override).not.toHaveBeenCalled();
  });

  it("raises a level with a reason, and marks an approved initiative as building", async () => {
    vi.spyOn(api, "reviewList").mockResolvedValue(LIST);
    vi.spyOn(api, "reviewGet").mockResolvedValue({
      ...DETAIL,
      tier: 2,
      status: "approved",
      review: { status: "approved", conditions: [], note: null, by: { name: "Cora" }, at: "2026-11-18T10:00:00Z" },
    });
    const override = vi.spyOn(api, "reviewOverrideTier").mockResolvedValue(DETAIL);
    const decide = vi.spyOn(api, "reviewDecide").mockResolvedValue({ ...DETAIL, tier: 2, status: "pilot" });
    wrap(<ReviewPage />, "/interview-review?initiative=AIN-2026-AAAAAA", "/interview-review");
    await screen.findByTestId("review-detail");
    expect(screen.getByRole("radio", { name: "Mark as building" })).toBeChecked();
    fireEvent.click(screen.getByRole("button", { name: "Mark as building" }));
    await waitFor(() => expect(decide).toHaveBeenCalledWith("AIN-2026-AAAAAA", "pilot", [], "", {}));
    fireEvent.click(within(screen.getByTestId("review-details")).getByRole("radio", { name: "Level" }));
    fireEvent.click(screen.getByRole("radio", { name: "Level 3" }));
    fireEvent.change(screen.getByLabelText("Reason for the change"), { target: { value: "Payroll data later" } });
    fireEvent.click(screen.getByRole("button", { name: "Change level" }));
    await waitFor(() => expect(override).toHaveBeenCalledWith("AIN-2026-AAAAAA", 3, "Payroll data later"));
  });

  it("copies an owner's link to send by hand (no email in the POC)", async () => {
    vi.spyOn(api, "reviewList").mockResolvedValue(LIST);
    vi.spyOn(api, "reviewGet").mockResolvedValue({
      ...DETAIL,
      requests: [{ ...DETAIL.requests[0], owner_email: null }],
    });
    const link = vi.spyOn(api, "reviewRequestLink").mockResolvedValue({ path: "/interview/answer/AIN.x.y" });
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    wrap(<ReviewPage />, "/interview-review?initiative=AIN-2026-AAAAAA", "/interview-review");
    const detail = await screen.findByTestId("review-detail");
    fireEvent.click(within(detail).getByRole("radio", { name: /Waiting/ }));
    expect(within(detail).getByText(/SharePoint site owner/)).toBeInTheDocument();
    fireEvent.click(within(detail).getByRole("button", { name: /Copy link/ }));
    await waitFor(() =>
      expect(writeText).toHaveBeenCalledWith(`${window.location.origin}/interview/answer/AIN.x.y`),
    );
    expect(link).toHaveBeenCalledWith("AIN-2026-AAAAAA", "abc123abc123");
  });

  it("starts each initiative with an empty decision form", async () => {
    const B = { ...LIST.items[0], initiative_id: "AIN-2026-BBBBBB", title: "Second idea" };
    vi.spyOn(api, "reviewList").mockResolvedValue({ ...LIST, items: [LIST.items[0], B] });
    vi.spyOn(api, "reviewGet").mockImplementation(async (id: string) =>
      id === B.initiative_id ? { ...DETAIL, initiative_id: B.initiative_id, title: "Second idea" } : DETAIL,
    );
    wrap(<ReviewPage />, "/interview-review?initiative=AIN-2026-AAAAAA", "/interview-review");
    await screen.findByTestId("review-detail");
    fireEvent.click(screen.getByRole("radio", { name: "Reject" }));
    fireEvent.change(screen.getByLabelText("Note to the employee"), { target: { value: "Not for A" } });
    fireEvent.click(screen.getByRole("button", { name: /Second idea/ }));
    await waitFor(() =>
      expect(within(screen.getByTestId("review-detail")).getByRole("heading", { name: "Second idea" })).toBeInTheDocument(),
    );
    expect(screen.getByLabelText("Note to the employee")).toHaveValue("");
    expect(screen.getByRole("radio", { name: "Approve" })).toBeChecked();
  });

  it("offers the deep dive only for an idea waiting for a decision, and explains the history", async () => {
    vi.spyOn(api, "reviewList").mockResolvedValue(LIST);
    vi.spyOn(api, "reviewGet").mockResolvedValue({
      ...DETAIL,
      status: "rejected",
      phase: 1,
      can_deep_dive: false,
      can_approve: false,
      review: { status: "rejected", conditions: [], note: "Not now", by: { name: "Cora" }, at: "2026-11-18T10:00:00Z" },
      history: [
        { at: "2026-11-17T10:00:00Z", kind: "submitted", by: { name: "Dana Cohen" }, status: "idea_submitted" },
        { at: "2026-11-17T11:00:00Z", kind: "deep_dive", by: { name: "Cora" }, from_tier: 3, note: "Go on" },
      ],
    });
    wrap(<ReviewPage />, "/interview-review?initiative=AIN-2026-AAAAAA", "/interview-review");
    const detail = await screen.findByTestId("review-detail");
    expect(within(detail).queryByRole("radio", { name: "Go to deep dive" })).toBeNull();
    expect(within(detail).getByTestId("current-decision")).toHaveTextContent("Not now");
    expect(within(detail).queryByRole("button", { name: "Change decision" })).toBeNull();
    fireEvent.click(within(detail).getByRole("radio", { name: "Defer" }));
    expect(within(detail).getByRole("button", { name: "Change decision" })).toBeInTheDocument();
    expect(within(screen.getByTestId("brief-activity")).getByText(/Opened the deep dive/)).toBeInTheDocument();
    fireEvent.click(within(detail).getByRole("radio", { name: /^Activity/ }));
    const rail = within(screen.getByTestId("review-details"));
    expect(rail.getByText(/Idea submitted \(step 1 of 2\)/)).toBeInTheDocument();
    expect(rail.getByText(/Opened the deep dive \(from level 3\) · Go on/)).toBeInTheDocument();
  });

  it("keeps a running deep dive visible, without decision controls", async () => {
    vi.spyOn(api, "reviewList").mockResolvedValue({
      ...LIST,
      items: [{ ...LIST.items[0], status: "deep_dive", waiting_for_employee: true }],
    });
    vi.spyOn(api, "reviewGet").mockResolvedValue({ ...DETAIL, status: "deep_dive", phase: 2 });
    wrap(<ReviewPage />, "/interview-review?initiative=AIN-2026-AAAAAA", "/interview-review");
    const detail = await screen.findByTestId("review-detail");
    expect(within(detail).getByTestId("deep-dive-running")).toBeInTheDocument();
    expect(within(detail).queryByRole("button", { name: /Save decision|Open the deep dive/ })).toBeNull();
    expect(screen.getAllByText("Deep dive in progress").length).toBeGreaterThan(0);
  });

  it("unlocks by itself once the employee submits the deep dive", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      vi.spyOn(api, "reviewList").mockResolvedValue(LIST);
      const get = vi
        .spyOn(api, "reviewGet")
        .mockResolvedValueOnce({ ...DETAIL, status: "deep_dive", phase: 2 })
        .mockResolvedValue({ ...DETAIL, status: "submitted", phase: 2 });
      wrap(<ReviewPage />, "/interview-review?initiative=AIN-2026-AAAAAA", "/interview-review");
      const detail = await screen.findByTestId("review-detail");
      expect(within(detail).getByTestId("deep-dive-running")).toBeInTheDocument();
      await vi.advanceTimersByTimeAsync(ROUND_POLL_MS + 100);
      await waitFor(() => expect(screen.queryByTestId("deep-dive-running")).toBeNull());
      expect(get.mock.calls.length).toBeGreaterThanOrEqual(2);
      // A submitted item is not polled.
      const calls = get.mock.calls.length;
      await vi.advanceTimersByTimeAsync(ROUND_POLL_MS * 2);
      expect(get.mock.calls.length).toBe(calls);
    } finally {
      vi.useRealTimers();
    }
  });

  it("tells a non-reviewer the console is not for them", async () => {
    vi.spyOn(api, "reviewList").mockRejectedValue(new ApiError("no", 403));
    wrap(<ReviewPage />, "/interview-review", "/interview-review");
    expect(await screen.findByText("Only AI reviewers can open the review console.")).toBeInTheDocument();
  });

  it("a Copilot idea: no deep dive to open, the reviewer decides on the idea", async () => {
    vi.spyOn(api, "reviewList").mockResolvedValue(LIST);
    vi.spyOn(api, "reviewGet").mockResolvedValue({
      ...DETAIL,
      phase: 1,
      can_deep_dive: false,
      can_approve: true,
      classification: classified("COPILOT_AGENT", "Copilot Studio agent"),
      copilot_prompts: PROMPTS,
      deep_dive_topics: [{ topic: "Data", items: ["Which site"] }],
    });
    wrap(<ReviewPage />, "/interview-review?initiative=AIN-2026-AAAAAA", "/interview-review");
    const detail = await screen.findByTestId("review-detail");
    expect(within(detail).queryByRole("radio", { name: "Go to deep dive" })).toBeNull();
    expect(within(detail).queryByRole("button", { name: "Open the deep dive" })).toBeNull();
    expect(within(detail).queryByTestId("idea-phase")).toBeNull();
    expect(within(detail).getByRole("radio", { name: "Approve" })).toBeChecked();
    expect(within(detail).getByRole("button", { name: "Save decision" })).toBeEnabled();
    const dd = screen.getByTestId("flow-tracker").querySelector('[data-step="deep_dive"]')!;
    expect(dd.getAttribute("data-state")).toBe("skipped");
  });

  it("a Copilot idea waits for the employee's confirmation before approval, and says why", async () => {
    vi.spyOn(api, "reviewList").mockResolvedValue(LIST);
    vi.spyOn(api, "reviewGet").mockResolvedValue({
      ...DETAIL,
      phase: 1,
      can_deep_dive: false,
      can_approve: false,
      awaiting_declaration: true,
      classification: classified("COPILOT_AGENT", "Agent Builder"),
    });
    wrap(<ReviewPage />, "/interview-review?initiative=AIN-2026-AAAAAA", "/interview-review");
    const detail = await screen.findByTestId("review-detail");
    expect(within(detail).queryByRole("radio", { name: "Approve" })).toBeNull();
    // Nothing can be decided before "I confirm": no reject, defer or deep dive either.
    for (const name of ["Reject", "Defer", "Go to deep dive"]) {
      expect(within(detail).queryByRole("radio", { name })).toBeNull();
    }
    expect(within(detail).getByTestId("approve-reason")).toHaveTextContent(NEEDS_DECLARATION);
  });

  it("a Power Platform idea: open the deep dive; approve waits for it, and says why", async () => {
    vi.spyOn(api, "reviewList").mockResolvedValue(LIST);
    vi.spyOn(api, "reviewGet").mockResolvedValue({
      ...DETAIL,
      phase: 1,
      can_deep_dive: true,
      can_approve: false,
      classification: classified("POWER_PLATFORM", "Canvas app"),
    });
    const decide = vi.spyOn(api, "reviewDecide").mockResolvedValue({ ...DETAIL, status: "deep_dive", phase: 2 });
    wrap(<ReviewPage />, "/interview-review?initiative=AIN-2026-AAAAAA", "/interview-review");
    const detail = await screen.findByTestId("review-detail");
    const box = within(within(detail).getByTestId("open-deep-dive"));
    expect(within(detail).queryByRole("radio", { name: "Approve" })).toBeNull();
    expect(within(detail).getByRole("radio", { name: "Reject" })).toBeInTheDocument();
    expect(within(detail).getByTestId("approve-reason")).toHaveTextContent(NEEDS_DEEP_DIVE);
    expect(within(detail).getByText("Ask the employee")).toBeInTheDocument();
    fireEvent.change(box.getByRole("textbox", { name: "Note for the deep dive" }), { target: { value: "Bring IT" } });
    fireEvent.click(box.getByRole("button", { name: "Open the deep dive" }));
    await waitFor(() => expect(decide).toHaveBeenCalledWith("AIN-2026-AAAAAA", "deep_dive", [], "Bring IT"));
  });

  it("the Platform tab shows the employee's Copilot prompts read-only, folded, under the recommendation", async () => {
    vi.spyOn(api, "reviewList").mockResolvedValue(LIST);
    vi.spyOn(api, "reviewGet").mockResolvedValue({
      ...DETAIL,
      phase: 1,
      can_deep_dive: false,
      classification: classified("COPILOT_AGENT", "Copilot Studio agent"),
      copilot_prompts: PROMPTS,
    });
    wrap(<ReviewPage />, "/interview-review?initiative=AIN-2026-AAAAAA", "/interview-review");
    const rail = await screen.findByTestId("review-details");
    expect(within(rail).queryByRole("radio", { name: /^Build/ })).toBeNull();
    const tabs = within(rail).getByRole("radiogroup", { name: "Details" });
    expect(within(tabs).getAllByRole("radio").map((r) => r.textContent)).toEqual([
      "Answers (1)", "Waiting (1)", "Platform", "Similar (0)", "Level", "Activity (1)",
    ]);
    fireEvent.click(within(rail).getByRole("radio", { name: /^Platform/ }));
    const prompts = await within(rail).findByTestId("review-prompts");
    const classification = within(rail).getByTestId("classification");
    expect(classification.compareDocumentPosition(prompts) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(within(prompts).getByTestId("copilot-option")).toHaveTextContent("Copilot Studio agent");
    expect(within(prompts).getByRole("link", { name: /Open Copilot Studio/ })).toHaveAttribute("target", "_blank");
    const blocks = within(prompts).getAllByTestId("copilot-prompt");
    expect(blocks).toHaveLength(2);
    blocks.forEach((b) => expect(b).not.toHaveAttribute("open"));
    expect(within(prompts).getByRole("textbox", { name: "Prompt: Instructions" })).toHaveAttribute("readonly");
    expect(within(prompts).queryByRole("button", { name: /Rewrite prompts|Try again/ })).toBeNull();
  });
});

describe("ReviewPage (aws-agent roles, PDF and AWS platform)", () => {
  it("a champion can't lower a level 3", async () => {
    vi.spyOn(api, "reviewList").mockResolvedValue(LIST);
    vi.spyOn(api, "reviewGet").mockResolvedValue({ ...DETAIL, phase: 1, can_lower_tier_3: false, awaiting_declaration: false });
    wrap(<ReviewPage />, "/interview-review?initiative=AIN-2026-AAAAAA", "/interview-review");
    await screen.findByTestId("review-detail");
    fireEvent.click(within(screen.getByTestId("review-details")).getByRole("radio", { name: "Level" }));
    fireEvent.click(screen.getByRole("radio", { name: "Level 2" }));
    fireEvent.change(screen.getByLabelText("Reason for the change"), { target: { value: "Small scope really" } });
    expect(screen.getByText("Only the central AI team can lower a level 3.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Change level" })).toBeDisabled();
  });

  // Governance policy C.2 / D.2: a champion lets only level 1 go ahead and refers levels 2 and 3 to the CoE.
  it("a champion can't lower a level 2 either, only raise it", async () => {
    vi.spyOn(api, "reviewList").mockResolvedValue(LIST);
    vi.spyOn(api, "reviewGet").mockResolvedValue({ ...DETAIL, tier: 2, can_lower_tier_3: false, awaiting_declaration: false });
    wrap(<ReviewPage />, "/interview-review?initiative=AIN-2026-AAAAAA", "/interview-review");
    await screen.findByTestId("review-detail");
    fireEvent.click(within(screen.getByTestId("review-details")).getByRole("radio", { name: "Level" }));
    fireEvent.click(screen.getByRole("radio", { name: "Level 1" }));
    fireEvent.change(screen.getByLabelText("Reason for the change"), { target: { value: "Small scope really" } });
    expect(screen.getByText("Only the central AI team can lower a level. You can raise it.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Change level" })).toBeDisabled();
    fireEvent.click(screen.getByRole("radio", { name: "Level 3" }));
    expect(screen.getByRole("button", { name: "Change level" })).toBeEnabled();
  });

  it("a champion refers a level 2 initiative to the central AI team instead of approving it", async () => {
    vi.spyOn(api, "reviewList").mockResolvedValue(LIST);
    vi.spyOn(api, "reviewGet").mockResolvedValue({
      ...DETAIL,
      tier: 2,
      can_lower_tier_3: false,
      awaiting_declaration: false,
      declaration: { at: "2026-11-17T10:00:00Z", by: { name: "Dana Cohen" }, version: "1" },
      can_approve: false,
      champion_limit: true,
      can_refer: true,
      can_decide: true,
    });
    const decide = vi.spyOn(api, "reviewDecide").mockResolvedValue({ ...DETAIL, status: "referred" });
    wrap(<ReviewPage />, "/interview-review?initiative=AIN-2026-AAAAAA", "/interview-review");
    await screen.findByTestId("review-detail");
    expect(screen.queryByRole("radio", { name: "Approve" })).toBeNull();
    expect(screen.queryByRole("radio", { name: "Approve with these conditions" })).toBeNull();
    expect(screen.getByTestId("approve-reason")).toHaveTextContent("approved by the central AI team (CoE)");
    expect(screen.getByRole("radio", { name: "Refer to the AI CoE" })).toBeChecked();
    fireEvent.change(screen.getByLabelText("Note to the employee"), { target: { value: "Whole department" } });
    fireEvent.click(screen.getByRole("button", { name: "Save decision" }));
    await waitFor(() => expect(decide).toHaveBeenCalledWith("AIN-2026-AAAAAA", "refer", [], "Whole department", {}));
  });

  it("a referred initiative: the champion can only ask; the CoE sees who referred it and decides", async () => {
    const referral = { note: null, by: { name: "Rina Champion" }, at: "2026-11-18T10:00:00Z" };
    vi.spyOn(api, "reviewList").mockResolvedValue(LIST);
    const get = vi.spyOn(api, "reviewGet").mockResolvedValue({
      ...DETAIL,
      status: "referred",
      can_lower_tier_3: false,
      awaiting_declaration: false,
      referral,
      can_decide: false,
      can_refer: false,
      champion_limit: true,
    });
    const view = wrap(<ReviewPage />, "/interview-review?initiative=AIN-2026-AAAAAA", "/interview-review");
    await screen.findByTestId("review-detail");
    expect(screen.getByTestId("referred")).toHaveTextContent("Referred to the central AI team (CoE) by Rina Champion");
    expect(screen.queryByRole("button", { name: "Save decision" })).toBeNull();
    expect(screen.getByLabelText("Question for the employee")).toBeInTheDocument();
    view.unmount();

    get.mockResolvedValue({
      ...DETAIL,
      status: "referred",
      awaiting_declaration: false,
      declaration: { at: "2026-11-17T10:00:00Z", by: { name: "Dana Cohen" }, version: "1" },
      referral,
      can_decide: true,
      can_refer: false,
      champion_limit: false,
    });
    wrap(<ReviewPage />, "/interview-review?initiative=AIN-2026-AAAAAA", "/interview-review");
    await screen.findByTestId("review-detail");
    expect(screen.getByTestId("referred-by")).toHaveTextContent("Referred by the BU AI Champion Rina Champion");
    expect(screen.getByRole("radio", { name: "Approve" })).toBeInTheDocument();
    expect(screen.queryByRole("radio", { name: "Refer to the AI CoE" })).toBeNull();
  });

  it("shows the policy risk level: who approves, the protected systems, and a mapping mismatch", async () => {
    vi.spyOn(api, "reviewList").mockResolvedValue(LIST);
    vi.spyOn(api, "reviewGet").mockResolvedValue({
      ...DETAIL,
      tier: 2,
      risk: {
        level: "L7",
        name: "Operational read",
        tier: 3,
        reason: "It reads a protected operational system.",
        provisional: false,
        champion: false,
        approval_labels: ["IT Apps", "AI CoE"],
        requirement_labels: ["Rate and connection limits set before go-live"],
        system_labels: ["Finance or ordering system"],
      },
    });
    wrap(<ReviewPage />, "/interview-review?initiative=AIN-2026-AAAAAA", "/interview-review");
    await screen.findByTestId("review-detail");
    fireEvent.click(within(screen.getByTestId("review-details")).getByRole("radio", { name: "Level" }));
    const panel = screen.getByTestId("risk-level");
    expect(panel).toHaveTextContent("Risk level L7: Operational read");
    expect(panel).toHaveTextContent("Protected systems: Finance or ordering system");
    expect(panel).toHaveTextContent("Must approve: IT Apps, AI CoE");
    expect(panel).toHaveTextContent("Rate and connection limits set before go-live");
    expect(panel).toHaveTextContent("puts this level at Tier 3");
  });

  it("records the AI Committee's decision with the meeting date and the rationale", async () => {
    vi.spyOn(api, "reviewList").mockResolvedValue(LIST);
    vi.spyOn(api, "reviewGet").mockResolvedValue({
      ...DETAIL,
      status: "committee",
      stage: "committee",
      committee: { at: "2026-11-18T10:00:00Z", by: { name: "Cora" }, note: "Cross-BU" },
    });
    const decide = vi.spyOn(api, "reviewDecide").mockResolvedValue({ ...DETAIL, status: "approved" });
    wrap(<ReviewPage />, "/interview-review?initiative=AIN-2026-AAAAAA", "/interview-review");
    await screen.findByTestId("review-detail");
    expect(screen.getByTestId("at-committee")).toHaveTextContent("With the AI Committee");
    expect(within(screen.getByTestId("stage-track")).getByText("AI Committee")).toHaveAttribute("aria-current", "step");
    expect(screen.getByRole("radio", { name: "Committee: request changes" })).toBeInTheDocument();
    expect(screen.queryByRole("radio", { name: "Refer to the AI Committee" })).toBeNull();
    fireEvent.click(screen.getByRole("radio", { name: "Approve" }));
    const save = screen.getByRole("button", { name: "Save decision" });
    fireEvent.change(screen.getByLabelText("Note to the employee"), { target: { value: "Strategic fit" } });
    expect(save).toBeDisabled();                                         // no meeting date yet
    fireEvent.change(screen.getByLabelText("Committee meeting date"), { target: { value: "2026-12-10" } });
    fireEvent.click(screen.getByRole("radio", { name: "AI CoE-led" }));
    expect(save).toBeEnabled();
    fireEvent.click(save);
    await waitFor(() =>
      expect(decide).toHaveBeenCalledWith(
        "AIN-2026-AAAAAA",
        "approve",
        [],
        "Strategic fit",
        expect.objectContaining({ meeting_date: "2026-12-10", delivery_model: "coe_led", needs_resources: true }),
      ),
    );
  });

  it("approves a limited pilot only with its terms", async () => {
    vi.spyOn(api, "reviewList").mockResolvedValue(LIST);
    vi.spyOn(api, "reviewGet").mockResolvedValue({ ...DETAIL, can_committee: true, stage: "coe" });
    const decide = vi.spyOn(api, "reviewDecide").mockResolvedValue({ ...DETAIL, status: "pilot_approved" });
    wrap(<ReviewPage />, "/interview-review?initiative=AIN-2026-AAAAAA", "/interview-review");
    await screen.findByTestId("review-detail");
    expect(screen.getByRole("radio", { name: "Refer to the AI Committee" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("radio", { name: "Approve a limited pilot" }));
    const save = screen.getByRole("button", { name: "Save decision" });
    expect(save).toBeDisabled();
    const terms = {
      Scope: "Benefits FAQ",
      Duration: "6 weeks",
      "User group": "10 HR partners",
      "Data boundary": "Public policies",
      "Success criteria": "80% answered",
    };
    for (const [label, value] of Object.entries(terms))
      fireEvent.change(within(screen.getByTestId("pilot-terms")).getByLabelText(label), { target: { value } });
    expect(save).toBeEnabled();
    fireEvent.click(save);
    await waitFor(() =>
      expect(decide).toHaveBeenCalledWith(
        "AIN-2026-AAAAAA",
        "limited_pilot",
        [],
        "",
        expect.objectContaining({
          pilot: {
            scope: "Benefits FAQ",
            duration: "6 weeks",
            users: "10 HR partners",
            data_boundary: "Public policies",
            success_criteria: "80% answered",
          },
        }),
      ),
    );
  });

  it("records the Steering Committee's priority before building", async () => {
    vi.spyOn(api, "reviewList").mockResolvedValue(LIST);
    vi.spyOn(api, "reviewGet").mockResolvedValue({
      ...DETAIL,
      status: "approved",
      stage: "steering",
      review: { status: "approved", conditions: [], note: null, by: { name: "Cora" }, at: "2026-11-18T10:00:00Z",
        body: "coe", delivery_model: "coe_led", next_stage: "design" },
      steering: { status: "waiting", since: "2026-11-18T10:00:00Z" },
      can_prioritize: true,
    });
    const prioritize = vi.spyOn(api, "reviewPrioritize").mockResolvedValue(DETAIL);
    wrap(<ReviewPage />, "/interview-review?initiative=AIN-2026-AAAAAA", "/interview-review");
    await screen.findByTestId("review-detail");
    expect(screen.getByTestId("decision-record")).toHaveTextContent("Delivery: AI CoE-led · Next stage: Design");
    expect(screen.queryByRole("radio", { name: "Mark as building" })).toBeNull();
    const panel = screen.getByTestId("steering");
    fireEvent.click(within(panel).getByRole("radio", { name: "High" }));
    fireEvent.change(within(panel).getByLabelText("Planning quarter"), { target: { value: "2027-Q1" } });
    fireEvent.click(within(panel).getByRole("button", { name: "Record priority" }));
    await waitFor(() => expect(prioritize).toHaveBeenCalledWith("AIN-2026-AAAAAA", "high", "2027-Q1", ""));
  });

  it("asks specialists for their sign-off, records one given elsewhere, and shows what an approval waits for", async () => {
    const blank = { request_id: null, requested_at: null, by: null, at: null, via: null, note: null, conditions: [] };
    vi.spyOn(api, "reviewList").mockResolvedValue(LIST);
    vi.spyOn(api, "reviewGet").mockResolvedValue({
      ...DETAIL,
      status: "conditional",
      review: { status: "conditional", conditions: [], note: null, by: { name: "Cora" }, at: "2026-11-18T10:00:00Z",
        pending_signoffs: ["it_apps", "it_security"] },
      signoffs: [
        { ...blank, approver: "it_apps", label: "IT Apps", required: true, status: "not_requested" },
        { ...blank, approver: "it_security", label: "IT Security", required: true, status: "rejected",
          by: { name: "Sam" }, at: "2026-11-19T10:00:00Z", via: "link", note: "Hardcoded credentials" },
      ],
      signoff_options: [{ approver: "legal", label: "Legal" }],
      can_signoff: true,
    });
    const call = vi
      .spyOn(api, "reviewSignoff")
      .mockResolvedValue({ ...DETAIL, signoff_link: { approver: "it_apps", path: "/interview/answer/AIN.s.y", emailed: false } });
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    wrap(<ReviewPage />, "/interview-review?initiative=AIN-2026-AAAAAA", "/interview-review");
    await screen.findByTestId("review-detail");
    expect(screen.getByTestId("pending-signoffs")).toHaveTextContent("Waiting for sign-off: IT Apps, IT Security");
    const security = screen.getByTestId("signoff-it_security");
    expect(security).toHaveTextContent("Not signed off");
    expect(security).toHaveTextContent("Hardcoded credentials");
    // A link for IT Apps, copied to send by hand.
    fireEvent.click(within(screen.getByTestId("signoff-it_apps")).getByRole("button", { name: "Copy sign-off link" }));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith(`${window.location.origin}/interview/answer/AIN.s.y`));
    expect(call).toHaveBeenCalledWith("AIN-2026-AAAAAA", "request", "it_apps", expect.anything());
    // IT Security signed off in ServiceNow: the CoE records it, with where it came from.
    fireEvent.click(within(security).getByRole("button", { name: "Record outcome" }));
    const form = screen.getByTestId("signoff-record");
    const save = within(form).getByRole("button", { name: "Save" });
    expect(save).toBeDisabled();
    fireEvent.click(within(form).getByRole("radio", { name: "With conditions" }));
    fireEvent.change(within(form).getByLabelText("Conditions (one per line)"), { target: { value: "Vault secrets\n" } });
    fireEvent.change(within(form).getByLabelText(/Who signed it off/), { target: { value: "RITM0012345, Sam" } });
    fireEvent.click(save);
    await waitFor(() =>
      expect(call).toHaveBeenCalledWith("AIN-2026-AAAAAA", "record", "it_security", {
        outcome: "conditional", note: "RITM0012345, Sam", conditions: ["Vault secrets"],
      }),
    );
  });

  it("a Champion sees the sign-offs read-only", async () => {
    vi.spyOn(api, "reviewList").mockResolvedValue(LIST);
    vi.spyOn(api, "reviewGet").mockResolvedValue({
      ...DETAIL,
      signoffs: [{ approver: "it_apps", label: "IT Apps", required: true, status: "requested", request_id: "r1",
        requested_at: "2026-11-19T10:00:00Z", by: null, at: null, via: null, note: null, conditions: [] }],
      signoff_options: [],
      can_signoff: false,
    });
    wrap(<ReviewPage />, "/interview-review?initiative=AIN-2026-AAAAAA", "/interview-review");
    await screen.findByTestId("review-detail");
    const panel = screen.getByTestId("signoffs");
    expect(panel).toHaveTextContent("Waiting");
    expect(within(panel).queryByRole("button")).toBeNull();
  });

  it("shows the Central AI team badge for the CoE", async () => {
    vi.spyOn(api, "reviewList").mockResolvedValue({ ...LIST, role: "coe" });
    wrap(<ReviewPage />, "/interview-review", "/interview-review");
    expect(await screen.findByText("Central AI team")).toBeInTheDocument();
  });

  it("opens the PDF's presigned link in a new tab", async () => {
    vi.spyOn(api, "reviewList").mockResolvedValue(LIST);
    vi.spyOn(api, "reviewGet").mockResolvedValue(DETAIL);
    const pdf = vi.spyOn(api, "interviewPdf").mockResolvedValue({ url: "https://s3.example/x.pdf", expires_in: 300 });
    const open = vi.spyOn(window, "open").mockReturnValue(null);
    wrap(<ReviewPage />, "/interview-review?initiative=AIN-2026-AAAAAA", "/interview-review");
    await screen.findByTestId("review-detail");
    fireEvent.click(screen.getByRole("button", { name: /PDF/ }));
    await waitFor(() => expect(open).toHaveBeenCalledWith("https://s3.example/x.pdf", "_blank", "noopener"));
    expect(pdf).toHaveBeenCalledWith("AIN-2026-AAAAAA");
  });

  it("a custom AWS app lists its AWS services in the brief and on the Platform tab", async () => {
    const aws = classified("AWS_CUSTOM_APP", "Bedrock Knowledge Base RAG + React web app on CloudFront");
    aws.result!.aws_services = [
      { service: "Amazon Bedrock", purpose: "Answers questions from the policy documents" },
      { service: "Amazon Cognito", purpose: "Employee sign-in" },
    ];
    vi.spyOn(api, "reviewList").mockResolvedValue(LIST);
    vi.spyOn(api, "reviewGet").mockResolvedValue({ ...DETAIL, phase: 2, classification: aws });
    wrap(<ReviewPage />, "/interview-review?initiative=AIN-2026-AAAAAA", "/interview-review");
    await screen.findByTestId("review-detail");
    expect(screen.getByTestId("brief-aws-services")).toHaveTextContent("On AWS: Amazon Bedrock · Amazon Cognito");
    const rail = screen.getByTestId("review-details");
    fireEvent.click(within(rail).getByRole("radio", { name: /^Platform/ }));
    const list = await within(rail).findByTestId("aws-services");
    expect(within(list).getByText("Amazon Cognito")).toBeInTheDocument();
    expect(within(list).getByText("Employee sign-in")).toBeInTheDocument();
    expect(within(rail).getAllByText("Custom app on AWS").length).toBeGreaterThan(0);
  });
});

describe("OwnerAnswerPage", () => {
  const VIEW = {
    initiative_title: "Benefits Q&A assistant",
    employee: "Dana Cohen",
    owner: "the SharePoint site owner",
    expires: "2026-12-01T10:00:00Z",
    question: {
      label: "How sensitive the information is",
      text: "How sensitive is the information it uses?",
      why: "This tells me who needs to approve it.",
      answer_type: "one",
      multi: false,
      options: [
        { value: "public", label: "Public: fine for anyone" },
        { value: "confidential", label: "Confidential: only some people" },
      ],
    },
  };

  it("answers one question with the token, without sign-in", async () => {
    vi.spyOn(api, "ownerRequest").mockResolvedValue(VIEW);
    const answer = vi
      .spyOn(api, "ownerAnswer")
      .mockResolvedValue({ ok: true, message: "Thank you! Your answer was saved." });
    wrap(<OwnerAnswerPage />, "/interview/answer/TOKEN", "/interview/answer/:token");
    expect(await screen.findByText("How sensitive is the information it uses?")).toBeInTheDocument();
    expect(screen.queryByText(/SN4/)).not.toBeInTheDocument();
    const send = screen.getByRole("button", { name: "Send answer" });
    expect(send).toBeDisabled();
    fireEvent.click(screen.getByRole("radio", { name: /Confidential/ }));
    fireEvent.change(screen.getByLabelText("Comment (optional)"), { target: { value: "HR only" } });
    fireEvent.click(send);
    expect(await screen.findByText("Thank you! Your answer was saved.")).toBeInTheDocument();
    expect(answer).toHaveBeenCalledWith("TOKEN", "confidential", "HR only");
  });

  it("a specialist signs off through the same link page, with conditions", async () => {
    vi.spyOn(api, "ownerRequest").mockResolvedValue({
      kind: "signoff",
      initiative_title: "Benefits Q&A assistant",
      employee: "Dana Cohen",
      department: "HR",
      specialist: "IT Apps",
      requested_by: "Cora CoE",
      tier: 2,
      risk: { level: "L7", name: "Operational read", tier: 3, reason: "It reads a protected operational system.",
        provisional: false, champion: false, approval_labels: [], requirement_labels: ["Rate limits"],
        system_labels: ["Oracle ERP"] },
      decision: null,
      sections: [{ title: "Data", items: [{ label: "Systems", value: "Oracle ERP", status: "confirmed" }] }],
      expires: "2026-12-20T10:00:00Z",
    });
    const answer = vi
      .spyOn(api, "signoffAnswer")
      .mockResolvedValue({ ok: true, message: "Thank you! Your sign-off was recorded." });
    wrap(<OwnerAnswerPage />, "/interview/answer/TOKEN", "/interview/answer/:token");
    expect(await screen.findByText("IT Apps sign-off")).toBeInTheDocument();
    expect(screen.getByText(/Risk level L7 Operational read/)).toBeInTheDocument();
    expect(screen.getByTestId("signoff-answer")).toHaveTextContent("Protected systems: Oracle ERP");
    fireEvent.click(screen.getByRole("radio", { name: "Sign off with conditions" }));
    const send = screen.getByRole("button", { name: "Send" });
    expect(send).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Conditions (one per line)"), { target: { value: "At most 10 queries a minute" } });
    fireEvent.change(screen.getByLabelText("Your name"), { target: { value: "Ian" } });
    fireEvent.click(send);
    expect(await screen.findByText("Thank you! Your sign-off was recorded.")).toBeInTheDocument();
    expect(answer).toHaveBeenCalledWith("TOKEN", "conditional", "", ["At most 10 queries a minute"], "Ian");
  });

  it("shows why a link can't be used", async () => {
    vi.spyOn(api, "ownerRequest").mockRejectedValue(
      new ApiError("This link has expired. Ask the AI team for a new one.", 410),
    );
    wrap(<OwnerAnswerPage />, "/interview/answer/OLD", "/interview/answer/:token");
    expect(await screen.findByText(/This link has expired/)).toBeInTheDocument();
  });
});

describe("employee follow-ups", () => {
  beforeEach(() => {
    __resetMock();
    setMockDelay(0);
  });

  it("shows the reviewer's question and sends the reply", async () => {
    const start = await mockApi.interviewStart();
    await mockApi.interviewSubmit(start.initiative_id);
    __askMock(start.initiative_id, "Which SharePoint site exactly?");
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={qc()}>{children}</QueryClientProvider>
    );
    const { result } = renderHook(() => useInterview(mockApi), { wrapper });
    await act(async () => {
      await result.current.resume(start.initiative_id);
    });
    expect(result.current.followUp.pending?.text).toBe("Which SharePoint site exactly?");
    expect(result.current.followUp.status).toBe("in_review");

    const { rerender } = render(
      <ResultView
        result={result.current.result!}
        onBack={() => {}}
        pending={result.current.followUp.pending}
        review={{
          status: "conditional",
          conditions: ["Only the HR site"],
          note: null,
          by: "Rina Levi",
          at: null,
        }}
        onReply={result.current.reply}
      />,
    );
    expect(screen.getByTestId("decision")).toHaveTextContent("Approved with conditions");
    expect(screen.getByTestId("decision")).toHaveTextContent("Only the HR site");
    const box = screen.getByLabelText("Your answer to the reviewer");
    fireEvent.change(box, { target: { value: "The HR Policies site" } });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /Send/ }));
    });
    await waitFor(() => expect(result.current.followUp.pending).toBeNull());
    expect(result.current.turns.at(-1)).toEqual({ role: "user", text: "The HR Policies site" });
    rerender(
      <ResultView
        result={result.current.result!}
        onBack={() => {}}
        pending={result.current.followUp.pending}
      />,
    );
    expect(screen.queryByTestId("reviewer-question")).not.toBeInTheDocument();
  });

  it("'Update this initiative' sends what changed and opens the request", async () => {
    vi.spyOn(interviewClient, "interviewsMine").mockResolvedValue([
      {
        initiative_id: "AIN-2026-BBBBBB",
        title: "Benefits Q&A assistant",
        status: "approved",
        tier: 1,
        updated_at: "2026-11-17T10:00:00Z",
        holder: "You",
      },
    ]);
    const reassess = vi
      .spyOn(interviewClient, "interviewReassess")
      .mockResolvedValue(await mockApi.interviewStart());
    const onOpen = vi.fn();
    render(
      <QueryClientProvider client={qc()}>
        <MyInitiatives onOpen={onOpen} />
      </QueryClientProvider>,
    );
    fireEvent.click(await screen.findByRole("button", { name: "Update this initiative" }));
    const go = await screen.findByRole("button", { name: "Continue" });
    expect(go).toBeDisabled();
    fireEvent.click(screen.getByLabelText(/shared with more people/));
    fireEvent.click(screen.getByLabelText(/new connector/));
    fireEvent.click(go);
    await waitFor(() => expect(onOpen).toHaveBeenCalledWith("AIN-2026-BBBBBB"));
    expect(reassess).toHaveBeenCalledWith("AIN-2026-BBBBBB", ["sharing", "connector"]);
  });
});
