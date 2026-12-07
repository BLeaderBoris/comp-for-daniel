/** Session 09: uploads — the upload card, the PII warning, evidence labels, and the client calls. */
import { createElement, type ReactNode } from "react";
import { act, fireEvent, render, renderHook, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "@/lib/api";
import { TooltipProvider } from "@/components/ui/overlays";
import { InterviewPage } from "./InterviewPage";
import { realApi } from "./interviewClient";
import { __resetMock, MOCK_UPLOAD_LIMITS, mockApi, setMockDelay } from "./mockApi";
import { SummaryPanel } from "./SummaryPanel";
import { UploadPanel } from "./UploadPanel";
import { ConfirmCard } from "./cards/ConfirmCard";
import { useInterview } from "./useInterview";
import { isPiiWarningResponse, isTurnResponse, type ConfirmCardSpec, type TurnResponse } from "./types";

vi.mock("sonner", () => ({
  toast: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn(), info: vi.fn(), warning: vi.fn() }),
}));

const newQc = () => new QueryClient({ defaultOptions: { queries: { retry: false } } });
const wrapper = ({ children }: { children: ReactNode }) =>
  createElement(QueryClientProvider, { client: newQc() }, children);
const file = (name: string, size = 10) => new File(["x".repeat(size)], name);

beforeAll(() => {
  Element.prototype.scrollIntoView = () => {};
});
beforeEach(() => {
  __resetMock();
  setMockDelay(0);
});
afterEach(() => vi.restoreAllMocks());

const UPLOAD_CONFIRM: ConfirmCardSpec = {
  card_id: "confirm:upload:CP5+CP7",
  type: "confirm",
  title: "Here's what I found in your Copilot Studio export. Is this right?",
  why: null,
  question_ids: ["CP5", "CP7"],
  allow_unsure: true,
  allow_skip: true,
  items: [
    {
      question_id: "CP5",
      label: "Who can use it",
      value: "Specific people or groups",
      raw: "specific_people",
      evidence: "From your Copilot Studio export, sharing settings",
    },
    { question_id: "CP7", label: "Whose access", value: "Your account", raw: "builder_account" },
  ],
};

describe("evidence labels", () => {
  it("shows where a finding came from on the confirm card", () => {
    render(<ConfirmCard spec={UPLOAD_CONFIRM} busy={false} onAnswer={() => {}} />);
    const labels = screen.getAllByTestId("evidence");
    expect(labels).toHaveLength(1);
    expect(labels[0]).toHaveTextContent("From your Copilot Studio export, sharing settings");
  });

  it("shows evidence in the summary panel", () => {
    render(
      <SummaryPanel
        summary={[
          {
            title: "Problem",
            items: [
              {
                question_id: "US2",
                label: "People",
                value: "12",
                status: "inferred",
                evidence: "From your deck, slide 3",
              },
              { question_id: "BP1", label: "Idea", value: "x", status: "confirmed" },
            ],
          },
        ]}
      />,
    );
    expect(screen.getByTestId("evidence")).toHaveTextContent("From your deck, slide 3");
  });
});

describe("UploadPanel", () => {
  it("shows the anonymized-examples guidance and the pack limits, and hands the file on", async () => {
    const onFile = vi.fn();
    render(
      <QueryClientProvider client={newQc()}>
        <UploadPanel initiativeId="AIN-1" client={mockApi} busy={false} onFile={onFile} onClose={() => {}} />
      </QueryClientProvider>,
    );
    expect(screen.getByText("Upload anonymized examples")).toBeInTheDocument();
    expect(screen.getByText(/fake names and numbers/)).toBeInTheDocument();
    await screen.findByText(/Up to 10 MB/);
    const input = screen.getByTestId("upload-input") as HTMLInputElement;
    expect(input.accept).toBe(MOCK_UPLOAD_LIMITS.accept);

    fireEvent.change(input, { target: { files: [file("tool.exe")] } });
    expect(screen.getByRole("alert")).toHaveTextContent("I can't take .exe files");
    expect(onFile).not.toHaveBeenCalled();

    fireEvent.change(input, { target: { files: [file("big.pdf", 11 * 1024 * 1024)] } });
    expect(screen.getByRole("alert")).toHaveTextContent("larger than 10 MB");

    const deck = file("deck.pptx");
    fireEvent.change(input, { target: { files: [deck] } });
    expect(onFile).toHaveBeenCalledWith(deck);
  });
});

describe("useInterview uploads", () => {
  it("a clean file adds a 📎 turn and the findings card", async () => {
    const { result } = renderHook(() => useInterview(mockApi), { wrapper });
    await act(() => result.current.start());
    await act(() => result.current.upload(file("deck.pptx")));
    const texts = result.current.turns.map((t) => t.text);
    expect(texts).toContain("📎 deck.pptx");
    expect(result.current.card?.card_id).toMatch(/^confirm:upload:/);
    expect(result.current.piiWarning).toBeNull();
    const evidence = result.current.summary
      .flatMap((s) => s.items)
      .find((i) => i.question_id === "US2")?.evidence;
    expect(evidence).toBe("From your deck, slide 3");
  });

  it("a PII warning waits for a decision; continue reads it, discard drops it", async () => {
    const { result } = renderHook(() => useInterview(mockApi), { wrapper });
    await act(() => result.current.start());
    const turns = result.current.turns.length;
    await act(() => result.current.upload(file("customers.csv")));
    expect(result.current.piiWarning?.reason).toBe("found");
    expect(result.current.turns).toHaveLength(turns); // nothing was read yet
    await act(() => result.current.resolveUpload("discard"));
    expect(result.current.piiWarning).toBeNull();
    expect(result.current.turns).toHaveLength(turns); // the discard adds no turn

    await act(() => result.current.upload(file("customers.csv")));
    await act(() => result.current.resolveUpload("continue"));
    expect(result.current.turns.map((t) => t.text)).toContain("📎 customers.csv");
    expect(result.current.card?.type).toBe("confirm");
  });

  it("the confirm card answer goes back to the planner's card", async () => {
    const { result } = renderHook(() => useInterview(mockApi), { wrapper });
    await act(() => result.current.start());
    const before = result.current.card?.card_id;
    await act(() => result.current.upload(file("agent.zip")));
    const card = result.current.card as ConfirmCardSpec;
    await act(() =>
      result.current.answerCard(Object.fromEntries(card.items.map((i) => [i.question_id, i.value]))),
    );
    expect(result.current.card?.card_id).toBe(before);
    const cp7 = result.current.summary.flatMap((s) => s.items).find((i) => i.question_id === "CP7");
    expect(cp7?.status).toBe("confirmed");
  });
});

describe("real client", () => {
  it("presigned URL → PUT to S3 → upload_done", async () => {
    const turn: TurnResponse = {
      initiative_id: "AIN-1",
      reply: "Thanks, I read your deck.",
      card: UPLOAD_CONFIRM,
      summary: [],
      progress: { answered: 1, remaining: 5, label: "x" },
      done: false,
      result: null,
    };
    const url = vi.spyOn(api, "interviewUploadUrl").mockResolvedValue({
      initiative_id: "AIN-1",
      limits: MOCK_UPLOAD_LIMITS,
      upload_url: "https://s3.example/put",
      s3_key: "uploads/interview/AIN-1/k/deck.pptx",
    });
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(null, { status: 200 }));
    const done = vi.spyOn(api, "interviewUploadDone").mockResolvedValue(turn);
    const f = file("deck.pptx");
    const r = await realApi.interviewUpload("AIN-1", f, "t-1");
    expect(isTurnResponse(r)).toBe(true);
    expect(url).toHaveBeenCalledWith("AIN-1", "deck.pptx", f.size);
    expect(fetchMock).toHaveBeenCalledWith("https://s3.example/put", { method: "PUT", body: f });
    expect(done).toHaveBeenCalledWith("AIN-1", "uploads/interview/AIN-1/k/deck.pptx", {
      client_turn_id: "t-1",
    });

    done.mockResolvedValue({
      initiative_id: "AIN-1",
      pii_warning: { reason: "found", found: ["ID numbers"], message: "m", s3_key: "k", filename: "f.csv" },
    });
    expect(isPiiWarningResponse(await realApi.interviewUploadResolve("AIN-1", "k", "continue", "t-2"))).toBe(
      true,
    );
    expect(done).toHaveBeenLastCalledWith("AIN-1", "k", { pii_confirmed: true, client_turn_id: "t-2" });
    await realApi.interviewUploadResolve("AIN-1", "k", "discard");
    expect(done).toHaveBeenLastCalledWith("AIN-1", "k", { discard: true });
  });

  it("a failed PUT is a retryable error", async () => {
    vi.spyOn(api, "interviewUploadUrl").mockResolvedValue({
      initiative_id: "AIN-1",
      limits: MOCK_UPLOAD_LIMITS,
      upload_url: "https://s3.example/put",
      s3_key: "k",
    });
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(null, { status: 403 }));
    await expect(realApi.interviewUpload("AIN-1", file("a.pdf"))).rejects.toMatchObject({ status: 502 });
  });
});

describe("interview page", () => {
  function renderPage() {
    return render(
      <QueryClientProvider client={newQc()}>
        <TooltipProvider>
          <MemoryRouter initialEntries={["/interview"]}>
            <Routes>
              <Route path="/interview" element={<InterviewPage />} />
            </Routes>
          </MemoryRouter>
        </TooltipProvider>
      </QueryClientProvider>,
    );
  }

  it("paperclip → upload card → PII dialog → continue → findings with evidence", async () => {
    renderPage();
    const start = await screen.findByRole("button", { name: /start/i }).catch(() => null);
    if (start) fireEvent.click(start);
    await screen.findAllByTestId("agent-message");

    fireEvent.click(screen.getByRole("button", { name: "Attach document" }));
    const panel = await screen.findByTestId("upload-panel");
    fireEvent.change(within(panel).getByTestId("upload-input"), {
      target: { files: [file("customers.csv")] },
    });

    const dialog = await screen.findByTestId("pii-dialog");
    expect(within(dialog).getByText("This file may contain personal details")).toBeInTheDocument();
    expect(within(dialog).getByText("ID numbers")).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: /made up, continue/ }));

    await waitFor(() => expect(screen.queryByTestId("pii-dialog")).not.toBeInTheDocument());
    expect(await screen.findByText("📎 customers.csv")).toBeInTheDocument();
    expect(await screen.findByText(/Here's what I found in your spreadsheet/)).toBeInTheDocument();
    expect(screen.getAllByTestId("evidence").length).toBeGreaterThan(0);
  });

  it("'Upload an anonymized copy' drops the file and reopens the upload card", async () => {
    renderPage();
    const start = await screen.findByRole("button", { name: /start/i }).catch(() => null);
    if (start) fireEvent.click(start);
    await screen.findAllByTestId("agent-message");
    fireEvent.click(screen.getByRole("button", { name: "Attach document" }));
    fireEvent.change(within(await screen.findByTestId("upload-panel")).getByTestId("upload-input"), {
      target: { files: [file("screenshot.png")] },
    });
    const dialog = await screen.findByTestId("pii-dialog");
    expect(within(dialog).getByText("Check the picture first")).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Upload an anonymized copy" }));
    await waitFor(() => expect(screen.queryByTestId("pii-dialog")).not.toBeInTheDocument());
    expect(await screen.findByTestId("upload-panel")).toBeInTheDocument();
    expect(screen.queryByText("📎 screenshot.png")).not.toBeInTheDocument();
  });
});
