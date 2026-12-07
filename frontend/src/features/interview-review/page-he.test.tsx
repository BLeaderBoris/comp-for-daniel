import { fireEvent, render, screen, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api, getReviewLang } from "@/lib/api";
import { OwnerAnswerPage } from "./OwnerAnswerPage";
import { REVIEW_LANG_STORAGE_KEY } from "./i18n";
import { ReviewPage } from "./ReviewPage";
import type { ReviewListItem } from "./types";

const ITEM: ReviewListItem = {
  initiative_id: "A",
  title: "Benefits Q&A assistant",
  status: "submitted",
  tier: 2,
  tier_overridden: false,
  tier_provisional: false,
  owner_name: "Dana Cohen",
  department: "HR",
  submitted_at: new Date(Date.now() - 2 * 86_400_000).toISOString(),
  updated_at: new Date(Date.now() - 86_400_000).toISOString(),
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
};

function wrap(path: string, route: string, ui: JSX.Element) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path={route} element={ui} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

/** An in-memory storage: newer Node versions put their own (unusable) `localStorage` in front of jsdom's. */
function memoryStorage(): Storage {
  const m = new Map<string, string>();
  return {
    get length() {
      return m.size;
    },
    clear: () => m.clear(),
    getItem: (k) => m.get(k) ?? null,
    key: (i) => [...m.keys()][i] ?? null,
    removeItem: (k) => void m.delete(k),
    setItem: (k, v) => void m.set(k, String(v)),
  };
}

describe("review console in Hebrew", () => {
  beforeEach(() => {
    vi.stubGlobal("localStorage", memoryStorage());
    localStorage.setItem(REVIEW_LANG_STORAGE_KEY, "he");
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("shows the queue and overview in Hebrew, right to left, and asks the server for Hebrew", async () => {
    vi.spyOn(api, "reviewList").mockResolvedValue({ role: "coe", items: [ITEM] });
    wrap("/interview-review", "/interview-review", <ReviewPage />);
    expect(await screen.findByText("תמונת מצב של יוזמות AI")).toBeInTheDocument();
    expect(screen.getByTestId("review-root")).toHaveAttribute("dir", "rtl");
    expect(screen.getByTestId("review-root")).toHaveAttribute("lang", "he");
    expect(screen.getByText("צוות ה-AI המרכזי")).toBeInTheDocument();
    expect(within(screen.getByTestId("needs-you")).getByText("מוכנה להחלטה שלך")).toBeInTheDocument();
    expect(within(screen.getByTestId("needs-you")).getByText("סוכן Copilot")).toBeInTheDocument();
    expect(getReviewLang()).toBe("he");
  });

  it("switches to English from the selector and remembers it", async () => {
    vi.spyOn(api, "reviewList").mockResolvedValue({ role: "champion", items: [ITEM] });
    wrap("/interview-review", "/interview-review", <ReviewPage />);
    await screen.findByText("תמונת מצב של יוזמות AI");
    fireEvent.click(screen.getByRole("radio", { name: "English" }));
    expect(await screen.findByText("AI initiatives overview")).toBeInTheDocument();
    expect(screen.getByTestId("review-root")).toHaveAttribute("dir", "ltr");
    expect(localStorage.getItem(REVIEW_LANG_STORAGE_KEY)).toBe("en");
    expect(getReviewLang()).toBe("en");
  });

  it("shows the owner's answer page in Hebrew", async () => {
    vi.spyOn(api, "ownerRequest").mockResolvedValue({
      initiative_title: "Benefits Q&A assistant",
      employee: "Dana Cohen",
      owner: "IT",
      expires: "2026-12-30T00:00:00Z",
      question: { label: "Vendor", text: "Which vendor?", why: null, answer_type: "text", multi: false, options: [] },
    });
    wrap("/interview/answer/tok", "/interview/answer/:token", <OwnerAnswerPage />);
    expect(await screen.findByRole("button", { name: "שליחת התשובה" })).toBeInTheDocument();
    expect(screen.getByText("שאלה אחת קצרה")).toBeInTheDocument();
    expect(screen.getByTestId("owner-root")).toHaveAttribute("dir", "rtl");
  });
});
