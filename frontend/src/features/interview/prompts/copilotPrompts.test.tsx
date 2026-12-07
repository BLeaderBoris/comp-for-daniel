import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { toast } from "sonner";
import { TooltipProvider } from "@/components/ui/overlays";
import { LanguageProvider, type Lang } from "@/features/interview/i18n";
import { InterviewPage } from "@/features/interview/InterviewPage";
import { StatusStepper } from "@/features/interview/MyInitiatives";
import { ResultView } from "@/features/interview/ResultView";
import { __resetMock, mockApi, setMockDelay } from "@/features/interview/mockApi";
import type { InterviewResult, TurnResponse } from "@/features/interview/types";
import { PROMPTS_POLL_MS, type CopilotPrompts } from "./types";

vi.mock("sonner", () => ({
  toast: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn(), info: vi.fn(), warning: vi.fn() }),
}));

const qc = () => new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });

function wrap(ui: ReactNode, lang: Lang = "en") {
  return render(
    <QueryClientProvider client={qc()}>
      <TooltipProvider>
        <LanguageProvider lang={lang}>{ui}</LanguageProvider>
      </TooltipProvider>
    </QueryClientProvider>,
  );
}

const PROMPTS: CopilotPrompts = {
  status: "done",
  at: "2026-11-26T10:00:00Z",
  error: null,
  option: { key: "agent_builder", label: "Agent Builder (declarative agent)" },
  items: [
    { id: "description", title: "Agent description", where: "Agent Builder › Configure › Description", text: "Answers benefits questions." },
    { id: "instructions", title: "Instructions", where: "Agent Builder › Configure › Instructions", text: "Use only HR policies.\nSay when you're not sure." },
    { id: "starters", title: "Starter prompts", where: "Agent Builder › Configure › Starter prompts", text: "How many vacation days do I have?" },
  ],
  links: [
    { label: "Open Microsoft 365 Copilot", url: "https://m365.cloud.microsoft/chat" },
    { label: "How to build an agent", url: "https://learn.microsoft.com/microsoft-365-copilot/extensibility/agent-builder" },
  ],
};

const IDEA: InterviewResult = {
  tier: 1,
  in_scope: true,
  explanation: [],
  decider: "Central AI team (CoE)",
  idea_reviewer: "your AI champion",
  sla_days: 0,
  can_start_now: null,
  similar: [],
  open_items: [],
  phase: 1,
  deep_dive_needed: true,
  deep_dive: [{ topic: "Permissions and security", items: ["Whose access it uses"] }],
};

afterEach(() => {
  vi.restoreAllMocks();
  vi.clearAllMocks();
});

describe("Your Copilot prompts (result screen)", () => {
  it("shows the option, the links and each prompt with where to paste it; no deep dive topics", () => {
    wrap(<ResultView result={IDEA} onBack={() => {}} copilotPrompts={PROMPTS} onRewritePrompts={() => {}} />);
    const card = screen.getByTestId("copilot-prompts");
    expect(within(card).getByText("Your Copilot prompts")).toBeInTheDocument();
    expect(within(card).getByTestId("copilot-option")).toHaveTextContent("Agent Builder (declarative agent)");
    const links = within(card).getAllByRole("link");
    expect(links).toHaveLength(2);
    links.forEach((l) => {
      expect(l).toHaveAttribute("target", "_blank");
      expect(l).toHaveAttribute("rel", "noopener noreferrer");
    });
    const blocks = within(card).getAllByTestId("copilot-prompt");
    expect(blocks).toHaveLength(3);
    blocks.forEach((b) => expect(b).toHaveAttribute("open"));
    expect(blocks[1]).toHaveTextContent("Paste it here: Agent Builder › Configure › Instructions");
    const text = within(blocks[1]).getByRole("textbox", { name: "Prompt: Instructions" });
    expect(text).toHaveValue("Use only HR policies.\nSay when you're not sure.");
    expect(text).toHaveAttribute("readonly");
    expect(text.className).toContain("font-mono");
    // A Copilot idea has no deep dive: the idea screen says so and leaves the topics out.
    expect(screen.getByText(/so there's no deep dive/)).toBeInTheDocument();
    expect(screen.queryByText("Permissions and security")).toBeNull();
    expect(screen.getByText("Your AI champion will read your idea")).toBeInTheDocument();
  });

  it("is not shown for other platforms", () => {
    wrap(<ResultView result={IDEA} onBack={() => {}} copilotPrompts={null} />);
    expect(screen.queryByTestId("copilot-prompts")).toBeNull();
    expect(screen.getByText("Permissions and security")).toBeInTheDocument();
  });

  it("copies a prompt, and selects it when the clipboard is unavailable", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    wrap(<ResultView result={IDEA} onBack={() => {}} copilotPrompts={PROMPTS} />);
    const [first, second] = screen.getAllByTestId("copilot-prompt");
    fireEvent.click(within(first).getByRole("button", { name: "Copy" }));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith("Answers benefits questions."));
    expect(await within(first).findByRole("button", { name: "Copied" })).toBeInTheDocument();

    Object.defineProperty(navigator, "clipboard", { value: undefined, configurable: true });
    fireEvent.click(within(second).getByRole("button", { name: "Copy" }));
    await waitFor(() => expect(toast.info).toHaveBeenCalledWith("Selected: press Ctrl+C to copy"));
    expect(document.activeElement).toBe(within(second).getByRole("textbox"));
  });

  it("says when the prompts are being written, and offers 'Try again' / 'Rewrite prompts'", () => {
    const onRewrite = vi.fn();
    const { rerender } = wrap(
      <ResultView result={IDEA} onBack={() => {}} copilotPrompts={{ ...PROMPTS, status: "pending", items: [] }} />,
    );
    expect(screen.getByTestId("prompts-pending")).toHaveTextContent("Writing your prompts…");
    expect(screen.queryByTestId("copilot-prompt")).toBeNull();

    rerender(
      <QueryClientProvider client={qc()}>
        <ResultView
          result={IDEA}
          onBack={() => {}}
          copilotPrompts={{ ...PROMPTS, status: "failed", items: [] }}
          onRewritePrompts={onRewrite}
        />
      </QueryClientProvider>,
    );
    const err = screen.getByTestId("prompts-error");
    expect(err).toHaveTextContent("We couldn't write your prompts.");
    fireEvent.click(within(err).getByRole("button", { name: /Try again/ }));
    expect(onRewrite).toHaveBeenCalledTimes(1);

    rerender(
      <QueryClientProvider client={qc()}>
        <ResultView
          result={IDEA}
          onBack={() => {}}
          copilotPrompts={{ ...PROMPTS, status: "unavailable", items: [], error: "No AI model is configured." }}
          onRewritePrompts={onRewrite}
        />
      </QueryClientProvider>,
    );
    expect(screen.getByTestId("prompts-error")).toHaveTextContent("No AI model is configured.");

    rerender(
      <QueryClientProvider client={qc()}>
        <ResultView result={IDEA} onBack={() => {}} copilotPrompts={PROMPTS} onRewritePrompts={onRewrite} />
      </QueryClientProvider>,
    );
    fireEvent.click(screen.getByRole("button", { name: /Rewrite prompts/ }));
    expect(onRewrite).toHaveBeenCalledTimes(2);
  });

  it("renders the fixed strings in Hebrew, RTL; prompt texts keep dir=auto", () => {
    wrap(
      <div dir="rtl">
        <ResultView result={IDEA} onBack={() => {}} copilotPrompts={PROMPTS} onRewritePrompts={() => {}} />
      </div>,
      "he",
    );
    const card = screen.getByTestId("copilot-prompts");
    expect(within(card).getByText("הפרומפטים שלך ל־Copilot")).toBeInTheDocument();
    expect(within(card).getAllByText(/להדביק כאן:/)).toHaveLength(3);
    expect(within(card).getAllByRole("button", { name: "העתקה" })).toHaveLength(3);
    expect(within(card).getByRole("button", { name: /לכתוב מחדש/ })).toBeInTheDocument();
    expect(within(card).getByText("Agent description")).toHaveAttribute("dir", "auto");
    expect(screen.getByText(/יקרא את הרעיון שלך/)).toBeInTheDocument();
  });
});

describe("Your Copilot prompts (interview page)", () => {
  beforeAll(() => {
    Element.prototype.scrollIntoView = () => {};
  });
  beforeEach(() => {
    __resetMock();
    setMockDelay(0);
  });

  /** A submitted, already-approved Copilot idea (nothing else to wait for), with `prompts`. */
  async function approved(prompts: CopilotPrompts): Promise<TurnResponse> {
    const start = await mockApi.interviewStart();
    const r = await mockApi.interviewSubmit(start.initiative_id);
    return {
      ...r,
      turns: [],
      status: "approved",
      review: { status: "approved", conditions: [], note: null, by: "Rina Levi", at: "2026-11-26T09:00:00Z" },
      copilot_prompts: prompts,
    };
  }

  function renderPage(id: string) {
    return render(
      <QueryClientProvider client={qc()}>
        <TooltipProvider>
          <MemoryRouter initialEntries={[`/interview?initiative=${id}`]}>
            <Routes>
              <Route path="/interview" element={<InterviewPage />} />
            </Routes>
          </MemoryRouter>
        </TooltipProvider>
      </QueryClientProvider>,
    );
  }

  it("re-reads every 5 s while the prompts are being written, then stops", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const done = await approved(PROMPTS);
      const get = vi
        .spyOn(mockApi, "interviewGet")
        .mockResolvedValueOnce({ ...done, copilot_prompts: { ...PROMPTS, status: "pending", items: [] } })
        .mockResolvedValue(done);
      renderPage(done.initiative_id);
      expect(await screen.findByTestId("prompts-pending")).toHaveTextContent("Writing your prompts…");
      await vi.advanceTimersByTimeAsync(PROMPTS_POLL_MS + 100);
      expect(await screen.findByRole("textbox", { name: "Prompt: Instructions" })).toBeInTheDocument();
      expect(screen.queryByTestId("prompts-pending")).toBeNull();
      // Done and decided: nothing left to wait for, so no more re-reads.
      const calls = get.mock.calls.length;
      await vi.advanceTimersByTimeAsync(PROMPTS_POLL_MS * 3);
      expect(get.mock.calls.length).toBe(calls);
    } finally {
      vi.useRealTimers();
    }
  });

  it("'Rewrite prompts' posts the rewrite, shows the pending state and picks up the new prompts", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const done = await approved(PROMPTS);
      const rewritten = { ...PROMPTS, items: [{ ...PROMPTS.items[0], text: "A shorter description." }] };
      const get = vi.spyOn(mockApi, "interviewGet").mockResolvedValue(done);
      const rewrite = vi
        .spyOn(mockApi, "interviewPrompts")
        .mockResolvedValue({ ...done, reply: "", copilot_prompts: { ...PROMPTS, status: "pending", items: [] } });
      renderPage(done.initiative_id);
      fireEvent.click(await screen.findByRole("button", { name: /Rewrite prompts/ }));
      await waitFor(() => expect(rewrite).toHaveBeenCalledWith(done.initiative_id));
      expect(await screen.findByTestId("prompts-pending")).toBeInTheDocument();
      get.mockResolvedValue({ ...done, copilot_prompts: rewritten });
      await vi.advanceTimersByTimeAsync(PROMPTS_POLL_MS + 100);
      expect(await screen.findByRole("textbox", { name: "Prompt: Agent description" })).toHaveValue(
        "A shorter description.",
      );
    } finally {
      vi.useRealTimers();
    }
  });
});

describe("StatusStepper", () => {
  it("an initiative being built is at the Building step (aws-agent keeps Building and Live)", () => {
    wrap(<StatusStepper status="pilot" />);
    const list = screen.getByRole("list", { name: "Progress: Building" });
    expect(list.querySelectorAll("li")).toHaveLength(5);
    expect(list.querySelector('[aria-current="step"]')).toHaveTextContent("Building");
  });
});
