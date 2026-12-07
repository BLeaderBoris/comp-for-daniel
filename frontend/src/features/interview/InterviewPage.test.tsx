import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { toast } from "sonner";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { TooltipProvider } from "@/components/ui/overlays";
import { InterviewPage } from "./InterviewPage";
import { __resetMock, mockApi, setMockDelay } from "./mockApi";

vi.mock("sonner", () => ({
  toast: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn(), info: vi.fn(), warning: vi.fn() }),
}));

let search = "";
function LocationSpy() {
  search = useLocation().search;
  return null;
}

function renderAt(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <TooltipProvider>
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route
              path="/interview"
              element={
                <>
                  <InterviewPage />
                  <LocationSpy />
                </>
              }
            />
          </Routes>
        </MemoryRouter>
      </TooltipProvider>
    </QueryClientProvider>,
  );
}

beforeAll(() => {
  Element.prototype.scrollIntoView = () => {};
});

beforeEach(() => {
  __resetMock();
  setMockDelay(0);
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.clearAllMocks();
});

describe("InterviewPage", () => {
  it("shows My initiatives and starts a new request", async () => {
    renderAt("/interview");
    expect(await screen.findByText(/No requests yet/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Start a new request/ }));
    expect(await screen.findByText(/Hi Dana/)).toBeInTheDocument();
    await waitFor(() => expect(search).toMatch(/initiative=AIN-2026-\d{4}/));
  });

  it("opens with free text: a step badge and sample ideas that fill the box without sending", async () => {
    renderAt("/interview");
    fireEvent.click(await screen.findByRole("button", { name: /Start a new request/ }));
    expect(await screen.findByText(/in your own words/)).toBeInTheDocument();
    expect(screen.getByTestId("phase-badge")).toHaveTextContent("Step 1 of 2");
    const examples = screen.getByTestId("examples");
    const sample = within(examples).getAllByRole("button")[0];
    fireEvent.click(sample);
    await waitFor(() => expect(screen.getByRole("textbox")).toHaveValue(sample.textContent));
    expect(screen.getByTestId("examples")).toBeInTheDocument(); // nothing was sent
  });

  it("resumes from ?initiative= and renders the card in the flow, with no tier shown", async () => {
    const r = await mockApi.interviewStart();
    await mockApi.interviewTurn(r.initiative_id, "A benefits Q&A bot");
    renderAt(`/interview?initiative=${r.initiative_id}`);

    const card = await screen.findByTestId("interview-card");
    expect(within(card).getByText(/closest kind of solution/i)).toBeInTheDocument();
    expect(within(card).getByRole("button", { name: "Not sure" })).toBeInTheDocument();
    expect(within(card).getByRole("button", { name: "Skip" })).toBeInTheDocument();
    expect(screen.queryByText(/tier/i)).not.toBeInTheDocument();

    // Tapping an option sends it and shows the next card (the confirmation).
    fireEvent.click(within(card).getByRole("button", { name: "Q&A over documents" }));
    expect(await screen.findByText(/Did I get this right/)).toBeInTheDocument();
    expect(screen.getAllByText("Q&A over documents").length).toBeGreaterThan(0);
  });

  it("lists an existing initiative and opens it on click", async () => {
    const r = await mockApi.interviewStart();
    await mockApi.interviewTurn(r.initiative_id, "Benefits bot for employees");
    renderAt("/interview");
    fireEvent.click(await screen.findByRole("button", { name: /Benefits bot for employees/ }));
    await waitFor(() => expect(search).toBe(`?initiative=${r.initiative_id}`));
    expect(await screen.findByTestId("interview-card")).toBeInTheDocument();
  });

  it("re-reads a submitted request while it waits, and says when a reviewer reopens it", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const r = await mockApi.interviewStart();
      const done = await mockApi.interviewSubmit(r.initiative_id);
      const reopened = await mockApi.interviewStart();
      const get = vi
        .spyOn(mockApi, "interviewGet")
        .mockResolvedValueOnce({ ...done, turns: [] })
        .mockResolvedValueOnce({ ...done, turns: [] })
        .mockResolvedValue({ ...reopened, initiative_id: r.initiative_id, turns: [] });
      renderAt(`/interview?initiative=${r.initiative_id}`);
      await waitFor(() => expect(get).toHaveBeenCalled());
      await vi.advanceTimersByTimeAsync(5_100);
      await vi.advanceTimersByTimeAsync(5_100);
      await waitFor(() =>
        expect(toast.info).toHaveBeenCalledWith("A few more questions for you", {
          description: "The reviewer needs some more details. The questions are below.",
        }),
      );
    } finally {
      vi.useRealTimers();
    }
  });

  it("a summary answer can be changed while the interview is open", async () => {
    const r = await mockApi.interviewStart();
    await mockApi.interviewTurn(r.initiative_id, "A benefits Q&A bot");
    const edit = vi.spyOn(mockApi, "interviewEditAnswer");
    renderAt(`/interview?initiative=${r.initiative_id}`);
    await screen.findByTestId("interview-card");
    const change = (await screen.findAllByRole("button", { name: /^Change: / }))[0];
    fireEvent.click(change);
    await waitFor(() => expect(edit).toHaveBeenCalledWith(r.initiative_id, expect.any(String)));
  });
});
