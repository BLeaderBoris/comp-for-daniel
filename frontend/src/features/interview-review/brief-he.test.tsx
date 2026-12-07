import { render, screen, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { describe, expect, it } from "vitest";
import { LanguageProvider } from "@/features/interview/i18n";
import { ClassificationPanel } from "./ClassificationPanel";
import { DecisionBrief, suggestedConditions } from "./DecisionBrief";
import { FlowBar, FlowTracker } from "./FlowTracker";
import { flowOf } from "./flow";
import { REVIEW_STRINGS } from "./i18n";
import type { Classification, ReviewDetail, ReviewRow } from "./types";

const he = (ui: ReactNode) =>
  render(
    <QueryClientProvider client={new QueryClient()}>
      <LanguageProvider lang="he">{ui}</LanguageProvider>
    </QueryClientProvider>,
  );

const row = (question_id: string, value: string, status = "confirmed"): ReviewRow => ({
  question_id,
  section: "",
  label: question_id,
  question: "",
  value,
  status,
  source: "user_message",
  confidence: null,
  evidence: { text: "" },
  owner: null,
  note: null,
  affects_tier: false,
  updated_at: null,
  history: [],
});

const PP: Classification = {
  status: "done",
  at: "2026-11-17T10:01:00Z",
  result: {
    recommended_platform: "AWS_CUSTOM_APP",
    platform_option: "Lambda + Bedrock",
    confidence: "high",
    scores: { COPILOT_AGENT: 2, POWER_PLATFORM: 4, AWS_CUSTOM_APP: 9 },
    summary: "",
    key_drivers: ["Custom logic"],
    why_not_others: {},
    hard_rules_triggered: [],
    hybrid_option: null,
    suggested_components: [],
    risks_and_governance: [],
    estimated_complexity: "medium",
    missing_information: [],
    follow_up_questions: [],
  },
};

const BASE: ReviewDetail = {
  initiative_id: "AIN-2026-HEBREW",
  title: "קליטת הזמנות",
  status: "submitted",
  phase: 2,
  owner: { name: "דנה כהן", email: "dana@example.com" },
  department: "תפעול",
  submitted_at: "2026-11-17T10:00:00Z",
  updated_at: "2026-11-17T10:00:00Z",
  tier: 3,
  tier_computed: 3,
  tier_provisional: false,
  tier_override: null,
  criteria: [{ criterion: "אוטונומיה", level: 3, reason: null, provisional: true }],
  result: null,
  review: null,
  pending_question: null,
  rows: [
    row("BP1", "לקרוא הזמנות רכש וליצור אותן ב-SAP"),
    row("VL4", "579600"),
    row("CR1", "60000"),
    row("AU1", "מבצע פעולות במערכות"),
    row("AU2", "לא"),
    row("SN1", "כן", "inferred"),
  ],
  requests: [],
  history: [],
  turns: [],
  can_lower_tier_3: true,
  classification: PP,
  declaration: { at: "2026-11-17T10:02:00Z", by: { name: "דנה כהן" }, version: "1" },
};

describe("review console in Hebrew", () => {
  it("shows the decision brief in Hebrew, with Hebrew number formatting", () => {
    he(<DecisionBrief d={BASE} events={[]} />);
    expect(screen.getByText("הבקשה")).toBeInTheDocument();
    expect(screen.getByText("המלצה")).toBeInTheDocument();
    expect(screen.getByText("אפליקציה ייעודית ב-AWS")).toBeInTheDocument();
    expect(screen.getByText("9 / 10 · ביטחון גבוה")).toBeInTheDocument();
    const risk = screen.getByTestId("brief-risk");
    expect(within(risk).getByText("גבוה · לאימות")).toBeInTheDocument();
    expect(screen.getByText("מה עוד לא סגור")).toBeInTheDocument();
    expect(screen.getByText(/תקציב של כ-60,000 בשנה/)).toBeInTheDocument();
  });

  it("suggests conditions in Hebrew from Hebrew answers", () => {
    const out = suggestedConditions(BASE, REVIEW_STRINGS.he);
    expect(out).toContain(REVIEW_STRINGS.he.brief.condSample);
    expect(out).toContain(REVIEW_STRINGS.he.brief.condPersonal);
  });

  it("names the flow steps and their details in Hebrew", () => {
    const deepDiveDone = { at: "2026-11-17T11:00:00Z", by: { name: "רינה לוי" }, note: null, from_tier: 3,
      done_at: "2026-11-18T09:00:00Z" };
    he(<FlowTracker d={{ ...BASE, deep_dive_opened: deepDiveDone }} />);
    const nav = screen.getByTestId("flow-tracker");
    expect(within(nav).getByText("פלטפורמה")).toBeInTheDocument();
    expect(within(nav).getByText("ההחלטה שלך")).toBeInTheDocument();
    expect(within(nav).getByText("לאשר, להוסיף תנאים, לדחות או להשהות")).toBeInTheDocument();
    expect(nav).toHaveAttribute("aria-label", "התקדמות: החלטה, תורך");
    expect(flowOf(BASE, REVIEW_STRINGS.he)[1].detail).toBe("אפליקציה ייעודית ב-AWS: Lambda + Bedrock");
  });

  it("labels a queue row's stage in Hebrew", () => {
    he(<FlowBar it={{ status: "conditional", phase: 2, waiting_for_employee: false }} />);
    expect(screen.getByText("אושרה בתנאים")).toBeInTheDocument();
  });

  it("shows the platform recommendation in Hebrew", () => {
    he(<ClassificationPanel d={BASE} />);
    const panel = screen.getByTestId("classification");
    expect(within(panel).getByText("הפלטפורמה המומלצת")).toBeInTheDocument();
    expect(within(panel).getByText("ביטחון גבוה")).toBeInTheDocument();
    expect(within(panel).getByText("מורכבות בינונית")).toBeInTheDocument();
    expect(within(panel).getByText("השיקולים העיקריים")).toBeInTheDocument();
    expect(within(panel).getByRole("button", { name: /להריץ שוב/ })).toBeInTheDocument();
    expect(screen.getByText("המלצת AI לפי תשובות הפתיחה. כדאי לבדוק אותה לפני ההחלטה.")).toBeInTheDocument();
  });
});
