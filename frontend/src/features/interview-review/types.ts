/* Reviewer console and owner answer page (session 10). Shapes from backend/interview/review.py and router.py. */
import type { CopilotPrompts } from "@/features/interview/prompts/types";
import type { PpGuide } from "@/features/interview/ppguide/types";

export type ReviewListFilter = "open" | "decided" | "all";

export type ReviewListItem = {
  initiative_id: string;
  title: string;
  status: string;
  tier: number | null;
  tier_overridden: boolean;
  tier_provisional: boolean;
  owner_name: string;
  department: string | null;
  submitted_at: string | null;
  updated_at: string | null;
  waiting_for_employee: boolean;
  phase?: 1 | 2 | null;
  /* For the overview (optional for older servers). */
  platform?: Platform | null;
  /** The employee clicked "I confirm". */
  confirmed?: boolean;
  /** A reviewer asked a question the employee hasn't answered yet. */
  pending_question?: boolean;
  decision?: string | null;
  decided_at?: string | null;
  decided_by?: string | null;
  /** Days the review should take (the pack's route for the level). */
  sla_days?: number | null;
  /** The employee's estimates (time-saved card): hours a year, value a year, budget asked. */
  hours_saved?: number | null;
  value_per_year?: number | null;
  budget?: number | null;
  /** Approved Power Platform initiatives: how far the employee's build checklist is ticked off. */
  build_progress?: { done: number; total: number } | null;
};

export type ReviewList = { items: ReviewListItem[]; role: "coe" | "champion" };

export type Person = { sub?: string; name?: string | null; email?: string | null };

export type ReviewRow = {
  question_id: string;
  section: string;
  label: string;
  question: string;
  value: string;
  status: string;
  source: string | null;
  confidence: number | null;
  evidence: {
    text: string;
    quote?: string;
    turn?: number;
    card_id?: string;
    by?: string;
    request_id?: string;
  };
  owner: string | null;
  note: string | null;
  affects_tier: boolean;
  updated_at: string | null;
  history: { value: string; status: string | null; source: string | null; at: string | null }[];
};

export type HistoryEvent = {
  at: string;
  kind: string; // submitted | status | decision | tier_override | question | reply | owner_answer | reassess
  by: Person & { role?: string };
  [detail: string]: unknown;
};

export type OwnerRequest = {
  request_id: string;
  question_id: string;
  owner_role: string;
  owner_email: string | null;
  status: "open" | "answered" | "superseded";
  created_at: string;
  expires: string;
  emailed?: boolean;
  answer?: unknown;
  answered_at?: string;
};

export type ReviewDetail = {
  initiative_id: string;
  title: string;
  status: string;
  owner: { name: string | null; email: string | null };
  department: string | null;
  submitted_at: string | null;
  updated_at: string | null;
  tier: number | null;
  tier_computed: number | null;
  tier_provisional: boolean;
  tier_override: { tier: number; reason: string; by: Person; at: string; from: number } | null;
  criteria: { criterion: string; level: number; reason: string | null; provisional: boolean }[];
  result: {
    explanation?: string[];
    decider?: string;
    sla_days?: number;
    open_items?: { label: string; owner: string }[];
  } | null;
  review: ({ status: string; conditions: string[]; note: string | null; by: Person; at: string } & DecisionRecord) | null;
  pending_question: { text: string; by: Person; at: string } | null;
  rows: ReviewRow[];
  requests: OwnerRequest[];
  history: HistoryEvent[];
  turns: { role: string; text: string; at?: string }[];
  can_lower_tier_3: boolean;
  /** Market scan (Nov 2026): e.g. "restricted_use", "coe_review". Optional for older servers. */
  flags?: string[];
  /** When the employee confirmed the end-of-interview declaration, else null. */
  declaration?: { at: string; by: Person; version: string } | null;
  /** Two phases: 1 = only the idea so far (the reviewer can open the deep dive), 2 = after the deep dive. */
  phase?: 1 | 2 | null;
  /** Phase 1: what the deep dive would ask, by topic. */
  deep_dive_topics?: { topic: string; items: string[] }[];
  /** Who opened the deep dive, when, and their note; `done_at` once the employee submitted it. */
  deep_dive_opened?: { at: string; by: Person; note: string | null; from_tier: number | null; done_at?: string } | null;
  /** False when this idea must go through the deep dive before it can be approved (Power Platform / AWS, phase 1). */
  can_approve?: boolean;
  /** A BU champion can refer it to the central AI team (policy D.2). Optional for older servers. */
  can_refer?: boolean;
  /** False when the central AI team owns the decision and this reviewer is a champion (it was referred). */
  can_decide?: boolean;
  /** True when only the central AI team may let it go ahead (a champion, level 2 or 3). */
  champion_limit?: boolean;
  /** Where it is in the approval procedure (policy Appendix D, B.4). Optional for older servers. */
  stage?: Stage | null;
  /** The CoE referred it to the AI Committee: when, who, why; and when the Committee returned it, if it did. */
  committee?: {
    at: string;
    by: Person;
    note: string | null;
    returned_at?: string;
    returned_note?: string;
    meeting_date?: string;
    decided_at?: string;
  } | null;
  /** The central AI team may refer it to the AI Committee now. */
  can_committee?: boolean;
  /** B.4: waiting for (or given) the Strategic Steering Committee's priority. */
  steering?: Steering | null;
  /** The central AI team may record the Steering Committee's priority. */
  can_prioritize?: boolean;
  /** Specialist sign-offs (policy sections 3, 7): the risk level's mandatory ones, plus any the CoE added. */
  signoffs?: Signoff[];
  /** Specialists the central AI team can still add (Privacy, Legal...). Empty for a Champion. */
  signoff_options?: { approver: string; label: string }[];
  /** The central AI team may ask for, record, add or remove sign-offs now. */
  can_signoff?: boolean;
  /** Only on the answer to a "request" call: the link to send to the specialist. */
  signoff_link?: { approver: string; path: string; emailed: boolean };
  /** Policy risk level L1-L8 from the answers as they are now (company packs with risk levels), else null. */
  risk?: RiskLevel | null;
  /** The champion's "refer to the AI CoE", else null. */
  referral?: { note: string | null; by: Person; at: string; from_status?: string } | null;
  /** True until the employee confirms the declaration; every decision waits for it. */
  awaiting_declaration?: boolean;
  /** True while the deep dive can be opened: a phase-1 Power Platform / AWS idea waiting for a decision. */
  can_deep_dive?: boolean;
  /** AI platform recommendation: runs right after the idea is submitted, and again after a deep dive. */
  classification?: Classification | null;
  /** Copilot ideas: the employee's ready-to-paste prompts (read-only here); null otherwise. */
  copilot_prompts?: CopilotPrompts | null;
  /** Approved Power Platform initiatives: the employee's build checklist and its ticks (read-only here). */
  pp_guide?: PpGuide | null;
  /** Initiatives of the company that address the same need (one model call after each submit). Reviewers only. */
  similar?: SimilarCheck | null;
};

/** One initiative the model judged to overlap with this one, read fresh from the store. */
export type SimilarItem = {
  initiative_id: string;
  title: string;
  status: string | null;
  department: string | null;
  /** Empty outside the reviewer's business unit. */
  owner_name: string;
  platform: Platform | null;
  decision: string | null;
  strength: "strong" | "likely";
  /** One sentence on what they share, in the console's language. */
  reason: string;
  /** False outside the reviewer's business unit: listed, but it can't be opened. */
  in_scope: boolean;
};

export type SimilarCheck = {
  status: "pending" | "done" | "failed" | null;
  at: string | null;
  error: string | null;
  items: SimilarItem[];
};

export type Platform = "COPILOT_AGENT" | "POWER_PLATFORM" | "AWS_CUSTOM_APP";

/** For a custom AWS app: each AWS service around it and what it does in this initiative. */
export type AwsService = { service: string; purpose: string };

/** A statement in plain words and the question IDs of the answers behind it (labels come from the detail's rows).
 * Results stored before the IDs moved out of the text are plain strings. */
export type Sourced = { text: string; sources: string[] } | string;

export type ClassificationResult = {
  recommended_platform: Platform;
  platform_option: string;
  confidence: "high" | "medium" | "low";
  /** 0-10 per platform. */
  scores: Record<Platform, number>;
  summary: string;
  key_drivers: Sourced[];
  /** Keys are the platforms that were not selected. */
  why_not_others: Record<string, string>;
  hard_rules_triggered: string[];
  hybrid_option: string | null;
  suggested_components: string[];
  /** AWS services the app would use (custom AWS app, or the AWS part of a hybrid); [] otherwise. */
  aws_services?: AwsService[];
  risks_and_governance: Sourced[];
  estimated_complexity: "low" | "medium" | "high";
  missing_information: string[];
  follow_up_questions: string[];
};

export type Classification = {
  status: "pending" | "done" | "failed";
  /** ISO time of the last request or result. */
  at: string;
  /** Who asked for a re-run; absent for the automatic run. */
  by?: { name?: string | null; email?: string | null } | null;
  error?: string | null;
  result?: ClassificationResult | null;
};

export type SignoffStatus = "not_requested" | "requested" | "approved" | "conditional" | "rejected";
export type SignoffOutcome = "approved" | "conditional" | "rejected";

export type Signoff = {
  approver: string;
  label: string;
  /** Mandatory for the risk level (else the CoE added it). */
  required: boolean;
  status: SignoffStatus;
  request_id: string | null;
  requested_at: string | null;
  by: (Person & { role?: string }) | null;
  at: string | null;
  /** "link": the specialist answered through the link; "recorded": the CoE recorded it. */
  via: "link" | "recorded" | null;
  note: string | null;
  conditions: string[];
};

/** The specialist's sign-off page behind a link (same public endpoint as an owner's question). */
export type SignoffRequestView = {
  kind: "signoff";
  initiative_title: string;
  employee: string;
  department: string | null;
  specialist: string;
  requested_by: string | null;
  tier: number | null;
  risk: RiskLevel | null;
  decision: { status: string | null; conditions: string[]; scope: string | null } | null;
  sections: { title: string; items: { question_id?: string; label: string; value: string; status: string }[] }[];
  expires: string;
};

export type OwnerRequestView = QuestionRequestView | SignoffRequestView;

export type QuestionRequestView = {
  kind?: "question";
  initiative_title: string;
  employee: string;
  owner: string;
  expires: string;
  question: {
    label: string;
    text: string;
    why: string | null;
    answer_type: string;
    multi: boolean;
    options: { value: string; label: string }[];
  };
};

/** Policy risk level (Appendix C.2): who must approve it, what it needs, and the protected systems it touches. */
export type RiskLevel = {
  level: string;
  name: string;
  /** The pack's proposed tier for this level (the Tier-L mapping is still open in the policy). */
  tier: number | null;
  reason: string;
  provisional: boolean;
  champion: boolean;
  approval_labels: string[];
  requirement_labels: string[];
  system_labels: string[];
};

/** The step of the approval procedure: BU AI Champion (D.2), AI CoE (D.3), AI Committee (D.4), Steering (B.4). */
export type Stage = "champion" | "coe" | "committee" | "steering" | "decided";

export type DeliveryModel = "bu_led" | "champion_led" | "coe_led";
export type NextStage = "research" | "design" | "development" | "testing" | "launch";
export type PilotTerms = { scope: string; duration: string; users: string; data_boundary: string; success_criteria: string };

/** The decision record (policy D.4). Sent with a decision; returned on `review`. */
export type DecisionRecord = {
  /** Who decided: the Champion, the CoE, or the AI Committee (recorded by the CoE). */
  body?: "champion" | "coe" | "committee";
  meeting_date?: string;
  delivery_model?: DeliveryModel;
  scope?: string;
  next_stage?: NextStage;
  review_date?: string;
  needs_resources?: boolean;
  pilot?: PilotTerms;
  /** Specialist sign-offs still open when it was approved (then it is conditional until they are in). */
  pending_signoffs?: string[];
};

export type Steering = {
  status: "waiting" | "prioritized";
  since?: string;
  priority?: "high" | "medium" | "low";
  quarter?: string | null;
  note?: string | null;
  by?: Person;
  at?: string;
};
