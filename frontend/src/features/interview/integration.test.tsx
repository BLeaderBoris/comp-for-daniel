import { createElement, type ReactNode } from "react";
import { act, fireEvent, render, renderHook, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { toast } from "sonner";
import { api, ApiError } from "@/lib/api";
import { TooltipProvider } from "@/components/ui/overlays";
import { InterviewPage } from "./InterviewPage";
import { ResultView } from "./ResultView";
import { tierHeadline, withArticle } from "./resultText";
import { MyInitiatives } from "./MyInitiatives";
import { BAD_SHAPE, interviewClient, realApi, type InterviewApi } from "./interviewClient";
import { FORBIDDEN, rebuildTurns, useInterview } from "./useInterview";
import { __resetMock, mockApi, setMockDelay } from "./mockApi";
import { isInitiativeList, isTurnResponse, type InterviewResult, type TurnResponse } from "./types";

vi.mock("sonner", () => ({
  toast: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn(), info: vi.fn(), warning: vi.fn() }),
}));

/* ── Real backend shapes (05 hand-off) ─────────────────────────────────────── */

const ST2_CARD = {
  card_id: "choice:ST2",
  type: "choice",
  title: "Do you want to build it, buy a product, or use a tool we already have?",
  why: null,
  question_ids: ["ST2"],
  allow_unsure: true,
  allow_skip: true,
  options: [
    { value: "build", label: "Build it" },
    { value: "buy", label: "Buy a new product" },
  ],
  multi: false,
} as const;

const CONFIRM_CARD = {
  card_id: "confirm:ID1+DS1+AU1",
  type: "confirm",
  title: "Here's what I understood. Is this right?",
  why: null,
  question_ids: ["ID1", "DS1"],
  allow_unsure: true,
  allow_skip: true,
  items: [
    { question_id: "ID1", label: "Name", value: "Benefits Q&A assistant", raw: "Benefits Q&A assistant" },
    {
      question_id: "DS1",
      label: "Where",
      value: "SharePoint, OneDrive or Drive",
      raw: ["sharepoint"],
      multi: true,
    },
  ],
} as const;

const SUMMARY = [
  {
    title: "About",
    items: [{ question_id: "ID1", label: "Name", value: "Benefits Q&A assistant", status: "confirmed" }],
  },
];

const RESUME = {
  initiative_id: "AIN-2026-XYHJIW",
  reply: "Do you want to build it, buy a product, or use a tool we already have?",
  card: ST2_CARD,
  summary: SUMMARY,
  progress: { answered: 8, remaining: 8, label: "A few more questions" },
  done: false,
  result: null,
  turns: [
    { role: "agent", text: "Hi Dana. Tell me about your idea in your own words." },
    { role: "user", text: "Employees keep asking us the same questions about benefits and leave." },
    { role: "agent", text: "Just to check: is this right?", card: CONFIRM_CARD },
    {
      role: "card",
      text: "Name: Benefits Q&A assistant · Where the information lives: SharePoint, OneDrive or Drive",
    },
    {
      role: "agent",
      text: "Do you want to build it, buy a product, or use a tool we already have?",
      card: ST2_CARD,
    },
  ],
} as unknown as TurnResponse;

const RESULT: InterviewResult = {
  tier: 3,
  in_scope: true,
  explanation: ["Tier 3 because it is shared beyond one business unit."],
  decider: "Central AI team (CoE)",
  sla_days: 10,
  can_start_now: "You can start experimenting now with approved tools, using non-sensitive information.",
  similar: [{ id: "AIN-2025-0412", title: "Finance policy assistant" }],
  open_items: [
    { label: "How sensitive the information is", owner: "site owner" },
    { label: "Licences", owner: "IT" },
    { label: "47 more details, covered in the review", owner: "the AI champion" },
  ],
};

/* ── Helpers ──────────────────────────────────────────────────────────────── */

const newQc = () => new QueryClient({ defaultOptions: { queries: { retry: false } } });

function renderPage(path: string) {
  return render(
    <QueryClientProvider client={newQc()}>
      <TooltipProvider>
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route path="/interview" element={<InterviewPage />} />
          </Routes>
        </MemoryRouter>
      </TooltipProvider>
    </QueryClientProvider>,
  );
}

function wrapper({ children }: { children: ReactNode }) {
  return createElement(QueryClientProvider, { client: newQc() }, children);
}

beforeAll(() => {
  Element.prototype.scrollIntoView = () => {};
});

beforeEach(() => {
  __resetMock();
  setMockDelay(0);
  vi.mocked(toast.error).mockClear();
});

afterEach(() => {
  vi.restoreAllMocks();
});

/* ── Tests ────────────────────────────────────────────────────────────────── */

describe("runtime guard", () => {
  it("accepts the real backend shapes", () => {
    expect(isTurnResponse(RESUME)).toBe(true);
    expect(isTurnResponse({ ...RESUME, card: null, done: true, result: RESULT })).toBe(true);
    expect(
      isInitiativeList([
        { initiative_id: "A", title: "t", status: "draft", tier: null, updated_at: "", holder: "You" },
      ]),
    ).toBe(true);
  });

  it("rejects bad shapes", () => {
    expect(isTurnResponse(null)).toBe(false);
    expect(isTurnResponse({ error: "boom" })).toBe(false);
    expect(isTurnResponse({ ...RESUME, progress: undefined })).toBe(false);
    expect(isTurnResponse({ ...RESUME, summary: "x" })).toBe(false);
    expect(isTurnResponse({ ...RESUME, card: { type: "choice" } })).toBe(false);
    expect(isTurnResponse({ ...RESUME, done: true, result: null })).toBe(false);
    expect(isTurnResponse({ ...RESUME, turns: [{ role: "system", text: "x" }] })).toBe(false);
    expect(isInitiativeList({ items: [] })).toBe(false);
  });

  it("turns a bad 200 body into a friendly, retryable error", async () => {
    vi.spyOn(api, "interviewGet").mockResolvedValue({ hello: "world" } as unknown as TurnResponse);
    await expect(realApi.interviewGet("AIN-1")).rejects.toMatchObject({ message: BAD_SHAPE, status: 502 });
  });
});

describe("resume", () => {
  it("rebuilds server turns: a card turn gets the card it answered, agent turns drop theirs", () => {
    const turns = rebuildTurns(RESUME.turns!);
    expect(turns.map((t) => t.role)).toEqual(["agent", "user", "agent", "card", "agent"]);
    expect(turns[2].card).toBeUndefined();
    expect(turns[3].card?.card_id).toBe("confirm:ID1+DS1+AU1");
    expect(turns[4].card).toBeUndefined();
  });

  it("renders the past turns, answered cards read-only, and the open card", async () => {
    const get = vi.spyOn(interviewClient, "interviewGet").mockResolvedValue(RESUME);
    renderPage("/interview?initiative=AIN-2026-XYHJIW");

    expect(await screen.findByText(/Employees keep asking us/)).toBeInTheDocument();
    expect(get).toHaveBeenCalledWith("AIN-2026-XYHJIW");
    const answered = screen.getByTestId("answered-card");
    expect(within(answered).getByText("Here's what I understood. Is this right?")).toBeInTheDocument();
    expect(within(answered).getByText(/Name: Benefits Q&A assistant/)).toBeInTheDocument();
    expect(within(answered).queryByRole("button")).not.toBeInTheDocument();

    const card = screen.getByTestId("interview-card");
    expect(within(card).getByRole("button", { name: "Build it" })).toBeInTheDocument();
    expect(screen.getByText("A few more questions")).toBeInTheDocument();
    expect(screen.queryByText(/tier/i)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Continue later/ })).toBeInTheDocument();
  });

  it("shows 'belongs to someone else' on 403", async () => {
    vi.spyOn(interviewClient, "interviewGet").mockRejectedValue(new ApiError("Not yours", 403));
    renderPage("/interview?initiative=AIN-2026-OTHER");
    expect(await screen.findByText(FORBIDDEN)).toBeInTheDocument();
    expect(screen.queryByTestId("interview-transcript")).not.toBeInTheDocument();
  });
});

describe("errors and edge cases", () => {
  it("a network error shows Retry, and retrying does not duplicate the user turn", async () => {
    const realTurn = mockApi.interviewTurn.bind(mockApi); // interviewClient is mockApi in tests
    const turn = vi
      .fn<InterviewApi["interviewTurn"]>()
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockImplementation(realTurn);
    vi.spyOn(interviewClient, "interviewTurn").mockImplementation(turn);
    const r = await mockApi.interviewStart();
    renderPage(`/interview?initiative=${r.initiative_id}`);
    await screen.findByText(/Hi Dana/);

    const box = screen.getByRole("textbox");
    fireEvent.change(box, { target: { value: "A bot for HR questions" } });
    fireEvent.keyDown(box, { key: "Enter" });

    const retry = await screen.findByRole("button", { name: /Retry/ });
    expect(toast.error).toHaveBeenCalled();
    fireEvent.click(retry);
    await waitFor(() => expect(turn).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(screen.queryByRole("button", { name: /Retry/ })).not.toBeInTheDocument());
    expect(
      within(screen.getByTestId("interview-transcript")).getAllByText("A bot for HR questions"),
    ).toHaveLength(1);
  });

  it("a double tap on a card sends one answer", async () => {
    const r = await mockApi.interviewStart();
    await mockApi.interviewTurn(r.initiative_id, "Benefits bot");
    const answer = vi.spyOn(mockApi, "interviewCardAnswer");
    const { result } = renderHook(() => useInterview(mockApi), { wrapper });
    await act(async () => {
      await result.current.resume(r.initiative_id);
    });
    const answers = { ST1: "P01" };
    await act(async () => {
      await Promise.all([result.current.answerCard(answers), result.current.answerCard(answers)]);
    });
    expect(answer).toHaveBeenCalledTimes(1);
  });

  it("a stale card (400) reloads the server's view instead of offering a useless retry", async () => {
    const r = await mockApi.interviewStart();
    await mockApi.interviewTurn(r.initiative_id, "Benefits bot");
    const client: InterviewApi = {
      ...mockApi,
      interviewCardAnswer: () => Promise.reject(new ApiError("That card is no longer open.", 400)),
    };
    const get = vi.spyOn(client, "interviewGet");
    const { result } = renderHook(() => useInterview(client), { wrapper });
    await act(async () => {
      await result.current.resume(r.initiative_id);
    });
    await act(async () => {
      await result.current.answerCard({ ST1: "P01" });
    });
    expect(toast.error).toHaveBeenCalledWith("That card is no longer open.");
    expect(get).toHaveBeenCalledTimes(2);
    expect(result.current.error).toBe(false);
    expect(result.current.card?.type).toBe("pattern_picker");
  });

  it("long Hebrew text is rendered with dir=auto", async () => {
    vi.spyOn(interviewClient, "interviewGet").mockResolvedValue({
      ...RESUME,
      turns: [{ role: "user", text: "עובדים שואלים אותנו כל הזמן את אותן שאלות על הטבות וחופשות" }],
    });
    renderPage("/interview?initiative=AIN-2026-XYHJIW");
    const bubble = await screen.findByText(/עובדים שואלים/);
    expect(bubble.closest("[dir]")?.getAttribute("dir")).toBe("auto");
  });
});

describe("submit", () => {
  it("'I'm done' appears with two or fewer left and asks to confirm when items are open", async () => {
    const submit = vi.spyOn(interviewClient, "interviewSubmit").mockResolvedValue({
      ...RESUME,
      card: null,
      done: true,
      result: RESULT,
      turns: undefined,
    });
    vi.spyOn(interviewClient, "interviewGet").mockResolvedValue({
      ...RESUME,
      progress: { answered: 12, remaining: 2, label: "Two quick questions left" },
    });
    renderPage("/interview?initiative=AIN-2026-XYHJIW");
    fireEvent.click(await screen.findByRole("button", { name: /I'm done — submit/ }));
    expect(await screen.findByText(/2 questions are still open/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Submit" }));
    await waitFor(() => expect(submit).toHaveBeenCalledWith("AIN-2026-XYHJIW"));
    expect(await screen.findByTestId("result-view")).toBeInTheDocument();
  });

  it("is hidden while more than two questions are left", async () => {
    vi.spyOn(interviewClient, "interviewGet").mockResolvedValue(RESUME);
    renderPage("/interview?initiative=AIN-2026-XYHJIW");
    await screen.findByTestId("interview-card");
    expect(screen.queryByRole("button", { name: /I'm done/ })).not.toBeInTheDocument();
  });
});

describe("ResultView", () => {
  it("phase 1: says the idea went to the manager and what the deep dive covers, with no tier", () => {
    const idea: InterviewResult = {
      ...RESULT,
      phase: 1,
      deep_dive_needed: true,
      deep_dive: [{ topic: "Permissions and security", items: ["Whose access it uses"] }],
    };
    render(<ResultView result={idea} onBack={() => {}} declaredAt={null} onDeclare={vi.fn()} />);
    expect(screen.getByTestId("idea-sent")).toBeInTheDocument();
    expect(screen.getByText(/will read your idea/)).toBeInTheDocument();
    // A reviewer decides only after the employee's confirmation, so it is asked right after submitting.
    expect(screen.getByTestId("declaration")).toBeInTheDocument();
    expect(screen.getByText("Permissions and security")).toBeInTheDocument();
    expect(screen.queryByText(/Review level/)).not.toBeInTheDocument();
  });

  it("shows the declaration until it is confirmed, then a short line", async () => {
    const onDeclare = vi.fn().mockResolvedValue({});
    const { rerender } = render(
      <ResultView result={RESULT} onBack={() => {}} declaredAt={null} onDeclare={onDeclare} />,
    );
    expect(screen.getByTestId("declaration")).toBeInTheDocument();
    expect(screen.getByText(/haven't used production data/)).toBeInTheDocument();
    expect(screen.getByTestId("declaration-edit-hint")).toHaveTextContent(/Click any answer in the summary/);
    fireEvent.click(screen.getByRole("button", { name: "I confirm" }));
    await waitFor(() => expect(onDeclare).toHaveBeenCalledTimes(1));
    rerender(
      <ResultView result={RESULT} onBack={() => {}} declaredAt="2026-11-17T10:00:00Z" onDeclare={onDeclare} />,
    );
    expect(screen.queryByTestId("declaration")).not.toBeInTheDocument();
    expect(screen.getByTestId("declaration-done")).toBeInTheDocument();
  });

  it("offers Continue for the details handed to the review, and reopens the chat", async () => {
    __resetMock();
    setMockDelay(0);
    const { result } = renderHook(() => useInterview(mockApi), { wrapper });
    await act(async () => {
      await result.current.start();
    });
    await act(async () => {
      await result.current.submit();
    });
    expect(result.current.followUp.leftovers).toBe(3);
    render(
      <ResultView
        result={result.current.result!}
        onBack={() => {}}
        leftovers={result.current.followUp.leftovers}
        onContinue={result.current.continueOpen}
      />,
    );
    expect(screen.getByText("3 details are still open")).toBeInTheDocument();
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Continue" }));
    });
    await waitFor(() => expect(result.current.done).toBe(false));
    expect(result.current.followUp.leftovers).toBe(0);
  });

  it("confirms the declaration through the mock API", async () => {
    __resetMock();
    setMockDelay(0);
    const { result } = renderHook(() => useInterview(mockApi), { wrapper });
    await act(async () => {
      await result.current.start();
    });
    const id = result.current.id!;
    await act(async () => {
      await result.current.submit();
    });
    expect(result.current.done).toBe(true);
    expect(result.current.followUp.declaredAt).toBeNull();
    await act(async () => {
      await result.current.declare();
    });
    expect(result.current.followUp.declaredAt).toBeTruthy();
    expect(result.current.id).toBe(id);
  });

  it("renders the result in plain words", () => {
    const print = vi.spyOn(window, "print").mockImplementation(() => {});
    render(<ResultView result={RESULT} summary={SUMMARY as TurnResponse["summary"]} onBack={() => {}} />);
    expect(screen.getByText("Needs a review by the central AI team")).toBeInTheDocument();
    expect(screen.getByText(RESULT.explanation[0])).toBeInTheDocument();
    expect(
      screen.getByText(/Central AI team \(CoE\) decides, usually within 10 business days/),
    ).toBeInTheDocument();
    expect(screen.getByText("What you can start today")).toBeInTheDocument();
    expect(screen.getByText(/We've asked the site owner to confirm: how sensitive/)).toBeInTheDocument();
    expect(screen.getByText(/We've asked IT to confirm: licences/)).toBeInTheDocument();
    expect(screen.getByText("47 more details, covered in the review.")).toBeInTheDocument();
    // Similar initiatives are for reviewers only, for now: the employee doesn't see them.
    expect(screen.queryByText("Finance policy assistant")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Download summary/ }));
    expect(print).toHaveBeenCalled();
  });

  it("words every tier and the out-of-scope case", () => {
    expect(tierHeadline({ ...RESULT, tier: 1 })).toMatch(/No approval needed/);
    expect(tierHeadline({ ...RESULT, tier: 2 })).toMatch(/AI champion/);
    expect(tierHeadline({ ...RESULT, tier: null })).toMatch(/few more details/);
    expect(tierHeadline({ ...RESULT, in_scope: false })).toMatch(/different process/);
    expect(withArticle("data owner")).toBe("the data owner");
    expect(withArticle("the AI champion")).toBe("the AI champion");
    expect(withArticle("IT")).toBe("IT");
  });
});

describe("MyInitiatives", () => {
  const ITEMS = [
    {
      initiative_id: "A",
      title: "Old draft",
      status: "draft",
      tier: null,
      updated_at: "2026-11-01T00:00:00Z",
      holder: "You",
    },
    {
      initiative_id: "B",
      title: "Benefits Q&A",
      status: "in_review",
      tier: 3,
      updated_at: "2026-11-17T00:00:00Z",
      holder: "Central AI team (CoE)",
    },
    {
      initiative_id: "C",
      title: "Rejected one",
      status: "rejected",
      tier: 2,
      updated_at: "2026-11-10T00:00:00Z",
      holder: "Closed",
    },
  ];

  function renderList(onStart = vi.fn()) {
    render(
      <QueryClientProvider client={newQc()}>
        <MyInitiatives onOpen={() => {}} onStart={onStart} />
      </QueryClientProvider>,
    );
    return onStart;
  }

  it("sorts by updated, shows the stepper and holder, and filters by status", async () => {
    vi.spyOn(interviewClient, "interviewsMine").mockResolvedValue(ITEMS);
    renderList();
    const rows = await screen.findAllByRole("button", { name: /Old draft|Benefits Q&A|Rejected one/ });
    expect(rows.map((r) => r.textContent)).toEqual([
      expect.stringContaining("Benefits Q&A"),
      expect.stringContaining("Rejected one"),
      expect.stringContaining("Old draft"),
    ]);
    expect(screen.getByText(/with: Central AI team \(CoE\)/)).toBeInTheDocument();
    expect(screen.getByLabelText("Progress: In review")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("radio", { name: "Drafts" }));
    expect(screen.getByText("Old draft")).toBeInTheDocument();
    expect(screen.queryByText("Benefits Q&A")).not.toBeInTheDocument();
  });

  it("shows a sent idea and a deep dive waiting for the employee", async () => {
    vi.spyOn(interviewClient, "interviewsMine").mockResolvedValue([
      { ...ITEMS[1], initiative_id: "D", title: "My idea", status: "idea_submitted", phase: 1, holder: "your AI champion" },
      { ...ITEMS[0], initiative_id: "E", title: "Deep one", status: "draft", phase: 2, deep_dive_open: true },
    ]);
    renderList();
    await screen.findByText("My idea");
    expect(screen.getByText("Idea sent")).toBeInTheDocument();
    expect(screen.getByLabelText("Progress: Idea sent")).toBeInTheDocument();
    expect(screen.getByText("Deep dive: your turn")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Update this initiative" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("radio", { name: "Drafts" }));
    expect(screen.queryByText("Deep one")).not.toBeInTheDocument();
  });

  it("has an empty state with a call to action", async () => {
    vi.spyOn(interviewClient, "interviewsMine").mockResolvedValue([]);
    const onStart = renderList();
    fireEvent.click(await screen.findByRole("button", { name: /Start your first request/ }));
    expect(onStart).toHaveBeenCalled();
  });
});
