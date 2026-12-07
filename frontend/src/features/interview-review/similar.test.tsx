import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "@/lib/api";
import { LanguageProvider, type Lang } from "@/features/interview/i18n";
import { ReviewDetailView } from "./ReviewDetail";
import type { ReviewDetail, SimilarCheck, SimilarItem } from "./types";

const ITEM: SimilarItem = {
  initiative_id: "AIN-2026-BBBBBB",
  title: "Sales email drafter",
  status: "approved",
  department: "Sales",
  owner_name: "Yael Katz",
  platform: "COPILOT_AGENT",
  decision: "approved",
  strength: "strong",
  reason: "Both turn incoming orders by email into drafts.",
  in_scope: true,
};

const D = (similar: SimilarCheck | null): ReviewDetail => ({
  initiative_id: "AIN-2026-AAAAAA",
  title: "Order intake automation",
  status: "submitted",
  phase: 2,
  owner: { name: "Dana Cohen", email: "dana@example.com" },
  department: "Fulfillment",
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
  declaration: { at: "2026-11-17T10:00:00Z", by: { email: "dana@example.com" }, version: "1" },
  awaiting_declaration: false,
  can_approve: true,
  similar,
});

function renderIn(d: ReviewDetail, lang: Lang = "en") {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>
        <LanguageProvider lang={lang}>
          <ReviewDetailView d={d} />
        </LanguageProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const done = (items: SimilarItem[]): SimilarCheck => ({ status: "done", at: "2026-11-17T10:05:00Z", error: null, items });

afterEach(() => vi.restoreAllMocks());

describe("Similar initiatives (reviewers)", () => {
  it("shows a header chip that opens the tab with each match and its reason", () => {
    renderIn(D(done([ITEM, { ...ITEM, initiative_id: "AIN-2026-CCCCCC", title: "Order status bot", strength: "likely" }])));
    fireEvent.click(screen.getByTestId("similar-chip"));
    const panel = screen.getByTestId("similar-panel");
    const items = within(panel).getAllByTestId("similar-item");
    expect(items).toHaveLength(2);
    expect(items[0]).toHaveTextContent("Sales email drafter");
    expect(items[0]).toHaveTextContent("Very likely the same need");
    expect(items[0]).toHaveTextContent("Both turn incoming orders by email into drafts.");
    expect(items[0]).toHaveTextContent("Yael Katz · Sales · Copilot agent");
    expect(items[1]).toHaveTextContent("Overlapping need");
    expect(screen.getByText("Similar (2)")).toBeInTheDocument();
  });

  it("lists one from another business unit without a link", () => {
    renderIn(D(done([{ ...ITEM, owner_name: "", in_scope: false }])));
    fireEvent.click(screen.getByTestId("similar-chip"));
    expect(screen.queryByRole("button", { name: /Open Sales email drafter/ })).toBeNull();
    expect(screen.getByText(/Another business unit/)).toBeInTheDocument();
  });

  it("has no chip without matches, and says so in the tab", () => {
    renderIn(D(done([])));
    expect(screen.queryByTestId("similar-chip")).toBeNull();
    fireEvent.click(screen.getByText("Similar (0)"));
    expect(screen.getByText("No similar initiatives found.")).toBeInTheDocument();
  });

  it("checks again", async () => {
    const pending: SimilarCheck = { status: "pending", at: null, error: null, items: [] };
    const spy = vi.spyOn(api, "reviewSimilar").mockResolvedValue(D(pending));
    renderIn(D(done([])));
    fireEvent.click(screen.getByText("Similar (0)"));
    fireEvent.click(screen.getByRole("button", { name: /Check again/ }));
    await waitFor(() => expect(spy).toHaveBeenCalledWith("AIN-2026-AAAAAA"));
  });

  it("speaks Hebrew", () => {
    renderIn(D(done([ITEM])), "he");
    expect(screen.getByTestId("similar-chip")).toHaveTextContent("יוזמה דומה אחת");
    fireEvent.click(screen.getByTestId("similar-chip"));
    expect(screen.getByText("כנראה אותו צורך")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /לבדוק שוב/ })).toBeInTheDocument();
  });
});
