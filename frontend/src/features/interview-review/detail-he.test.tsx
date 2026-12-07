import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { describe, expect, it } from "vitest";
import { LanguageProvider, type Lang } from "@/features/interview/i18n";
import { ReviewDetailView } from "./ReviewDetail";
import type { ReviewDetail, ReviewRow } from "./types";

const row = (question_id: string, value: string): ReviewRow => ({
  question_id,
  section: "Basics",
  label: question_id,
  question: "",
  value,
  status: "confirmed",
  source: "user_message",
  confidence: null,
  evidence: { text: "" },
  owner: null,
  note: null,
  affects_tier: false,
  updated_at: null,
  history: [],
});

const D: ReviewDetail = {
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
  criteria: [{ criterion: "Autonomy", level: 2, reason: "Drafts only", provisional: false }],
  result: null,
  review: null,
  pending_question: null,
  rows: [row("BP1", "Read purchase orders")],
  requests: [],
  history: [{ kind: "submitted", at: "2026-11-17T10:00:00Z", by: { name: "Dana Cohen" }, status: "submitted" }],
  turns: [],
  can_lower_tier_3: false,
  declaration: { at: "2026-11-17T10:00:00Z", by: { email: "dana@example.com" }, version: "1" },
  awaiting_declaration: false,
  can_approve: true,
};

function renderIn(lang: Lang) {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <LanguageProvider lang={lang}>
        <ReviewDetailView d={D} />
      </LanguageProvider>
    </QueryClientProvider>,
  );
}

describe("ReviewDetailView languages", () => {
  it("shows the decide box, readiness and tabs in Hebrew", () => {
    renderIn("he");
    expect(screen.getByTestId("readiness")).toHaveTextContent("מוכנה להחלטה · העובד/ת אישרו");
    expect(screen.getByTestId("suggested-level")).toHaveTextContent("רמה מוצעת 2 מתוך 3");
    expect(screen.getByRole("radio", { name: "אישור" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "שמירת ההחלטה" })).toBeInTheDocument();
    expect(screen.getByText("תשובות (1)")).toBeInTheDocument();
    expect(screen.queryByText("Save decision")).toBeNull();
  });

  it("keeps the English text outside a Hebrew provider", () => {
    renderIn("en");
    expect(screen.getByTestId("readiness")).toHaveTextContent("Ready to decide · employee confirmed");
    expect(screen.getByRole("button", { name: "Save decision" })).toBeInTheDocument();
  });
});
