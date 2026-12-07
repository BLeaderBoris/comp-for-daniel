import { createElement, type ReactNode } from "react";
import { act, renderHook } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { toast } from "sonner";
import { useInterview } from "./useInterview";
import { __resetMock, mockApi, setMockDelay } from "./mockApi";
import { skipAnswers, unsureAnswers } from "./cardAnswers";
import type { CardAnswers, CardSpec } from "./types";
import type { InterviewApi } from "./interviewClient";
import { ApiError } from "@/lib/api";

vi.mock("sonner", () => ({
  toast: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn(), info: vi.fn(), warning: vi.fn() }),
}));

function wrapper({ children }: { children: ReactNode }) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return createElement(QueryClientProvider, { client: qc }, children);
}

/** A plausible tap for each card type. */
function answerFor(card: CardSpec): CardAnswers {
  switch (card.type) {
    case "pattern_picker":
      return { ST1: card.patterns[0].id };
    case "confirm":
      return Object.fromEntries(card.items.map((i) => [i.question_id, i.value]));
    case "choice":
      return { [card.question_ids[0]]: card.multi ? [card.options[0].value] : card.options[0].value };
    case "roi_calculator":
      return { US2: 5, VL2: 1, VL3: 1, VL4: 11500, VL5: "medium", VL1: "Better quality" };
    case "data_checker":
      return card.classification
        ? { _items: ["names"], SN4: card.classification[0].value }
        : { _items: ["names"] };
    case "system_picker":
      return { DS1: [card.systems[0].value], DS1_access: { [card.systems[0].value]: "read" } };
    case "autonomy_picker":
      return card.oversight_question
        ? { AU1: "suggest", [card.oversight_question]: "yes" }
        : { AU1: "suggest" };
    case "audience_scale":
      return { US3: "company", ST6: "company" };
    default:
      return unsureAnswers(card);
  }
}

beforeEach(() => {
  __resetMock();
  setMockDelay(0);
});

describe("useInterview (mock Dana flow)", () => {
  it("starts, answers every card, submits and gets a tier 3 result", async () => {
    const { result } = renderHook(() => useInterview(mockApi), { wrapper });

    await act(async () => {
      await result.current.start();
    });
    expect(result.current.id).toMatch(/^AIN-2026-\d{4}$/);
    expect(result.current.turns[0]).toMatchObject({ role: "agent" });
    expect(result.current.turns[0].text).toMatch(/Hi Dana/);
    expect(result.current.card).toBeNull();

    await act(async () => {
      await result.current.send("Employees keep asking us the same questions about benefits and leave.");
    });
    // Optimistic user bubble stays, followed by the agent reply.
    expect(result.current.turns.map((t) => t.role)).toEqual(["agent", "user", "agent"]);

    const seen: string[] = [];
    for (let guard = 0; result.current.card && guard < 20; guard++) {
      const card = result.current.card;
      seen.push(card.type);
      await act(async () => {
        await result.current.answerCard(answerFor(card));
      });
    }
    expect(seen).toEqual([
      "pattern_picker",
      "confirm",
      "system_picker",
      "data_checker",
      "choice",
      "choice",
      "roi_calculator",
      "autonomy_picker",
      "audience_scale",
    ]);
    expect(result.current.progress.remaining).toBe(0);
    expect(result.current.done).toBe(false);
    // The tier is never in the summary while answering.
    expect(JSON.stringify(result.current.summary)).not.toMatch(/tier/i);

    await act(async () => {
      await result.current.submit();
    });
    expect(result.current.done).toBe(true);
    expect(result.current.result?.tier).toBe(3);

    const mine = await mockApi.interviewsMine();
    expect(mine[0]).toMatchObject({ initiative_id: result.current.id, status: "submitted" });
  });

  it("records 'Not sure' as an item routed to someone, and Skip as unsure", async () => {
    const { result } = renderHook(() => useInterview(mockApi), { wrapper });
    await act(async () => {
      await result.current.start();
    });
    await act(async () => {
      await result.current.send("A bot for HR questions");
    });
    await act(async () => {
      await result.current.answerCard(unsureAnswers(result.current.card!)); // pattern picker
    });
    await act(async () => {
      await result.current.answerCard(skipAnswers(result.current.card!)); // confirm
    });
    const items = result.current.summary.flatMap((s) => s.items);
    expect(items.find((i) => i.question_id === "ST1")?.status).toBe("routed");
    expect(items.find((i) => i.question_id === "BP2")?.status).toBe("unsure");
    // The answered cards stay in the transcript, read-only.
    expect(result.current.turns.filter((t) => t.role === "card")).toHaveLength(2);
  });

  it("resumes an initiative by id with its turns", async () => {
    const first = await mockApi.interviewStart();
    await mockApi.interviewTurn(first.initiative_id, "Benefits bot");
    const { result } = renderHook(() => useInterview(mockApi), { wrapper });
    await act(async () => {
      await result.current.resume(first.initiative_id);
    });
    expect(result.current.id).toBe(first.initiative_id);
    expect(result.current.turns.map((t) => t.role)).toEqual(["agent", "user", "agent"]);
    expect(result.current.card?.type).toBe("pattern_picker");
  });

  it("shows a toast and retries the failed call", async () => {
    const turn = vi
      .fn<InterviewApi["interviewTurn"]>()
      .mockRejectedValueOnce(new Error("boom"))
      .mockImplementation((id, m) => mockApi.interviewTurn(id, m));
    const api: InterviewApi = { ...mockApi, interviewTurn: turn };
    const { result } = renderHook(() => useInterview(api), { wrapper });
    await act(async () => {
      await result.current.start();
    });
    await act(async () => {
      await result.current.send("hello");
    });
    expect(toast.error).toHaveBeenCalled();
    expect(result.current.error).toBe(true);
    expect(result.current.turns.at(-1)).toMatchObject({ role: "user", error: true });

    await act(async () => {
      await result.current.retry();
    });
    expect(turn).toHaveBeenCalledTimes(2);
    expect(result.current.error).toBe(false);
    expect(result.current.turns.map((t) => t.role)).toEqual(["agent", "user", "agent"]);
  });

  it("sends a client_turn_id per message and card answer, and a retry reuses the same id", async () => {
    const turn = vi
      .fn<InterviewApi["interviewTurn"]>()
      .mockRejectedValueOnce(new ApiError("Gateway timeout", 504))
      .mockImplementation((id, m, t) => mockApi.interviewTurn(id, m, t));
    const answer = vi
      .fn<InterviewApi["interviewCardAnswer"]>()
      .mockRejectedValueOnce(new ApiError("Gateway timeout", 504))
      .mockImplementation((id, c, a, t) => mockApi.interviewCardAnswer(id, c, a, t));
    const api: InterviewApi = { ...mockApi, interviewTurn: turn, interviewCardAnswer: answer };
    const { result } = renderHook(() => useInterview(api), { wrapper });
    await act(async () => {
      await result.current.start();
    });

    await act(async () => {
      await result.current.send("hello");
    });
    await act(async () => {
      await result.current.retry();
    });
    const [first, second] = turn.mock.calls.map((c) => c[2]);
    expect(first).toEqual(expect.any(String));
    expect(first).not.toBe("");
    expect(second).toBe(first);

    const card = result.current.card!;
    await act(async () => {
      await result.current.answerCard(answerFor(card));
    });
    await act(async () => {
      await result.current.retry();
    });
    const [a1, a2] = answer.mock.calls.map((c) => c[3]);
    expect(a1).toEqual(expect.any(String));
    expect(a2).toBe(a1);
    expect(a1).not.toBe(first); // a new user action gets a new id

    // The mock (like the server) ignores a repeat of the last id: re-sending it adds nothing.
    const before = await mockApi.interviewGet(result.current.id!);
    await mockApi.interviewCardAnswer(result.current.id!, card.card_id, answerFor(card), a1);
    const after = await mockApi.interviewGet(result.current.id!);
    expect(after.turns).toHaveLength(before.turns!.length);
  });
});
