/**
 * Local preview only (VITE_REVIEW_MOCK=1 under `npm run dev`): an in-browser stand-in for the review console's API,
 * with four sample initiatives (a Copilot idea, a Power Platform idea at step 1, a custom AWS app ready to decide,
 * and a decided one). Decisions, level changes and questions change the in-memory copy only; a reload resets it.
 */
import { ApiError } from "@/lib/api";
import type {
  Classification,
  DecisionRecord,
  ReviewDetail,
  ReviewList,
  ReviewListFilter,
  ReviewListItem,
  ReviewRow,
  SignoffOutcome,
} from "./types";

const me = { name: "Local Reviewer", email: "reviewer@example.com" };
const ago = (days: number) => new Date(Date.now() - days * 86_400_000).toISOString();

function row(question_id: string, section: string, label: string, value: string, extra: Partial<ReviewRow> = {}): ReviewRow {
  return {
    question_id, section, label, question: label, value, status: "confirmed", source: "user_message", confidence: 0.9,
    evidence: { text: "" }, owner: null, note: null, affects_tier: false, updated_at: ago(2), history: [], ...extra,
  };
}

function classification(c: Classification["result"]): Classification {
  return { status: "done", at: ago(1), by: null, error: null, result: c };
}

const COPILOT = classification({
  recommended_platform: "COPILOT_AGENT", platform_option: "Agent Builder (declarative agent)", confidence: "high",
  scores: { COPILOT_AGENT: 9, POWER_PLATFORM: 4, AWS_CUSTOM_APP: 2 },
  summary: "A Q&A assistant over HR policy documents in SharePoint, for employees who already use Microsoft 365.",
  key_drivers: [
    { text: "Conversational Q&A", sources: ["BP1"] },
    { text: "Knowledge lives in SharePoint", sources: ["DS1"] },
    { text: "Internal employees only", sources: ["US3"] },
  ],
  why_not_others: { POWER_PLATFORM: "No process or records to manage.", AWS_CUSTOM_APP: "No custom UI or complex AI needed." },
  hard_rules_triggered: ["Pure conversational knowledge assistant over M365 content"], hybrid_option: null,
  suggested_components: ["Agent Builder agent with the HR SharePoint site as knowledge"], aws_services: [],
  risks_and_governance: ["Check the site's sensitivity label before sharing company-wide"],
  estimated_complexity: "low", missing_information: [], follow_up_questions: [],
});

const POWER = classification({
  recommended_platform: "POWER_PLATFORM", platform_option: "Canvas app + Power Automate + Dataverse", confidence: "medium",
  scores: { COPILOT_AGENT: 3, POWER_PLATFORM: 8, AWS_CUSTOM_APP: 4 },
  summary: "A supplier onboarding tracker with forms, approvals and status: a business process with one AI step.",
  key_drivers: [
    { text: "Forms and approvals", sources: ["BP1"] },
    { text: "Structured records", sources: ["DS1"] },
    { text: "Internal users, moderate scale", sources: ["US1"] },
  ],
  why_not_others: { COPILOT_AGENT: "It is a process, not a Q&A.", AWS_CUSTOM_APP: "Low-code covers it." },
  hard_rules_triggered: ["Structured workflow with approvals and records"], hybrid_option: null,
  suggested_components: ["Canvas app", "Power Automate approval flow", "AI Builder document extraction"], aws_services: [],
  risks_and_governance: ["Premium connector licences per user"], estimated_complexity: "medium",
  missing_information: ["Which ERP the supplier data goes to"], follow_up_questions: ["Does it write to the ERP?"],
});

const AWS = classification({
  recommended_platform: "AWS_CUSTOM_APP", platform_option: "Bedrock agent + Lambda API + React web app on CloudFront",
  confidence: "high", scores: { COPILOT_AGENT: 3, POWER_PLATFORM: 4, AWS_CUSTOM_APP: 9 },
  summary: "Reads incoming order emails, extracts the lines and creates draft orders in SAP at high volume, with a review screen for the order desk.",
  key_drivers: [
    { text: "Acts in SAP", sources: ["AU1"] },
    { text: "About 400 orders a day", sources: ["US2"] },
    { text: "Custom review screen", sources: ["BP2"] },
  ],
  why_not_others: { COPILOT_AGENT: "It acts in SAP at volume, not a chat.", POWER_PLATFORM: "Volume and extraction quality need code." },
  hard_rules_triggered: [], hybrid_option: null,
  suggested_components: ["Bedrock agent with an extraction tool", "Lambda API behind API Gateway", "Review web app"],
  aws_services: [
    { service: "Amazon S3 + CloudFront", purpose: "Host the order desk's review web app" },
    { service: "Amazon Cognito", purpose: "Sign-in for the order desk" },
    { service: "API Gateway + AWS Lambda", purpose: "The app's API and the SAP calls" },
    { service: "Amazon Bedrock (agent + Guardrails)", purpose: "Read the email and extract order lines" },
    { service: "Amazon SES / EventBridge", purpose: "Receive the order emails and start a run" },
    { service: "AWS Step Functions", purpose: "Extract → validate → draft order → wait for review" },
    { service: "Amazon DynamoDB", purpose: "Order drafts and their review status" },
    { service: "AWS Secrets Manager", purpose: "The SAP service account credentials" },
    { service: "Amazon CloudWatch", purpose: "Logs, alarms and a kill switch metric" },
  ],
  risks_and_governance: ["Writes to SAP with a service account: least access", "Customer data in emails"],
  estimated_complexity: "high", missing_information: [], follow_up_questions: [],
});

function base(id: string, title: string, owner: string, department: string): ReviewDetail {
  return {
    initiative_id: id, title, status: "in_review", owner: { name: owner, email: `${owner.split(" ")[0].toLowerCase()}@example.com` },
    department, submitted_at: ago(3), updated_at: ago(1), tier: 2, tier_computed: 2, tier_provisional: false,
    tier_override: null, criteria: [], result: { sla_days: 5, decider: "BU AI champion or BU owner" }, review: null,
    pending_question: null, rows: [], requests: [], history: [{ at: ago(3), kind: "submitted", by: { name: owner } }],
    turns: [{ role: "agent", text: "Hi! Tell me about your idea." }, { role: "user", text: title }],
    can_lower_tier_3: true, flags: [], declaration: { at: ago(2), by: { name: owner }, version: "2026-11" }, phase: 2,
    deep_dive_topics: [], deep_dive_opened: null, can_approve: true, awaiting_declaration: false, can_deep_dive: false,
    classification: null, copilot_prompts: null,
    // Specialist sign-offs, as a Cognyte L3 initiative would list them.
    signoffs: ["IT Apps", "IT Security"].map((label) => ({
      approver: label === "IT Apps" ? "it_apps" : "it_security", label, required: true, status: "not_requested" as const,
      request_id: null, requested_at: null, by: null, at: null, via: null, note: null, conditions: [],
    })),
    signoff_options: [{ approver: "privacy", label: "Privacy" }, { approver: "legal", label: "Legal" }],
    can_signoff: true,
  };
}

const VALUE = (people: string, hours: string, share: string, value: string, budget: string) => [
  row("US2", "Users", "People who would use it", people),
  row("VL2", "Value", "Hours a week each spends on it today", hours),
  row("VL3", "Value", "Share of that time it saves", share),
  row("VL4", "Value", "Value a year", value),
  row("CR1", "Value", "Budget a year", budget),
  row("VL5", "Value", "How sure about the numbers", "Fairly sure"),
];

function seed(): Map<string, ReviewDetail> {
  const copilot: ReviewDetail = {
    ...base("AIN-2026-HRBOT1", "HR policy helper", "Dana Cohen", "HR"),
    status: "idea_submitted", phase: 1, tier: 2, declaration: null, awaiting_declaration: true, can_approve: true,
    classification: COPILOT,
    copilot_prompts: {
      status: "done", at: ago(1), error: null, option: { key: "copilot_agent_builder", label: "Agent Builder (declarative agent)" },
      links: [{ label: "Build agents in Agent Builder", url: "https://learn.microsoft.com/en-us/plugins/agent-builder-build-agents" }],
      items: [
        { id: "agent_description", title: "Agent description", where: "Configure tab → Description",
          text: "Answers employees' questions about benefits and leave from the HR policy documents." },
        { id: "agent_instructions", title: "Agent instructions", where: "Configure tab → Instructions",
          text: "# Purpose\nAnswer questions about HR policies.\n# Knowledge\nUse only the HR SharePoint site; say so when you don't know." },
      ],
    },
    rows: [
      row("BP1", "The idea", "The idea", "Employees keep asking HR the same benefits questions; a bot answers from our policy documents."),
      row("US1", "Users", "Who uses it", "All employees"), row("US3", "Users", "Inside or outside", "Employees only"),
      row("SN1", "Data", "Personal details", "No"), ...VALUE("300", "1", "0.5", "", ""),
    ],
    criteria: [{ criterion: "Who uses it", level: 2, reason: "Anyone in the company could use it, but it only answers.", provisional: false }],
  };
  const power: ReviewDetail = {
    ...base("AIN-2026-SUPPL1", "Supplier onboarding tracker", "Omer Levi", "Procurement"),
    status: "idea_submitted", phase: 1, tier: 2, can_approve: false, can_deep_dive: true, classification: POWER,
    deep_dive_topics: [
      { topic: "Systems and access", items: ["Which systems it reads", "Does it change records"] },
      { topic: "Data", items: ["Supplier bank details", "Classification"] },
    ],
    rows: [
      row("BP1", "The idea", "The idea", "New suppliers fill a form, procurement and finance approve, and we track status."),
      row("US1", "Users", "Who uses it", "One department"), row("DS1", "Data", "Where the information is", "Finance or ordering system"),
      row("SN1", "Data", "Personal details", "Yes", { status: "inferred", source: "derived" }),
      ...VALUE("12", "4", "0.4", "45000", "8000"),
    ],
    criteria: [{ criterion: "Data", level: 2, reason: "It sees people's ordinary details, such as names or contact details.", provisional: false }],
  };
  const aws: ReviewDetail = {
    ...base("AIN-2026-ORDER1", "Order intake automation", "Noa Bar", "Sales Ops"),
    status: "submitted", phase: 2, tier: 3, tier_computed: 3, classification: AWS,
    flags: ["coe_review"], result: { sla_days: 10, decider: "Central AI team (CoE)" },
    deep_dive_opened: { at: ago(6), by: me, note: "Bring someone from SAP support.", from_tier: 3, done_at: ago(2) },
    rows: [
      row("BP1", "The idea", "The idea", "Order emails become draft SAP orders automatically; the desk reviews and releases them."),
      row("US1", "Users", "Who uses it", "One department"), row("US3", "Users", "Inside or outside", "Employees only"),
      row("AU1", "How it works", "What it does with the answer", "Acts in systems", { affects_tier: true }),
      row("AU2", "How it works", "A person checks its work", "No"),
      row("M6.5", "How it works", "How to stop it", "The order desk lead can switch it off in the app"),
      row("ST7", "How it works", "Limits", "Orders under 50,000 only; never deletes orders"),
      row("SN1", "Data", "Personal details", "Yes"),
      row("M4.4", "Data", "Region", "eu-west-1", { status: "inferred", source: "derived" }),
      ...VALUE("8", "10", "0.6", "180000", "60000"),
      row("SN4", "Data", "How the data is classified", "", { status: "routed", owner: "the data owner" }),
    ],
    requests: [{ request_id: "r1", question_id: "SN4", owner_role: "data_owner", owner_email: null, status: "open",
      created_at: ago(2), expires: new Date(Date.now() + 12 * 86_400_000).toISOString() }],
    criteria: [
      { criterion: "System access", level: 3, reason: "It acts in systems by itself.", provisional: false },
      { criterion: "Data", level: 3, reason: "The classification is with the data owner.", provisional: true },
      { criterion: "Who uses it", level: 2, reason: "Within one business unit.", provisional: false },
    ],
    history: [
      { at: ago(9), kind: "submitted", by: { name: "Noa Bar" }, status: "idea_submitted" },
      { at: ago(6), kind: "deep_dive", by: me, from_tier: 3, note: "Bring someone from SAP support." },
      { at: ago(2), kind: "submitted", by: { name: "Noa Bar" }, status: "submitted" },
      { at: ago(2), kind: "declaration", by: { name: "Noa Bar" } },
    ],
  };
  const decided: ReviewDetail = {
    ...base("AIN-2026-MEET01", "Meeting follow-up drafter", "Yael Katz", "Sales"),
    status: "approved", tier: 1, tier_computed: 1, classification: COPILOT,
    review: { status: "approved", conditions: [], note: "Go ahead.", by: me, at: ago(4) },
    rows: [row("BP1", "The idea", "The idea", "Drafts the follow-up email after each customer meeting."), ...VALUE("5", "2", "0.5", "", "")],
  };
  // Order intake and the meeting drafter both turn incoming email into drafts for sales: a likely overlap.
  aws.similar = {
    status: "done", at: ago(2), error: null,
    items: [{ initiative_id: decided.initiative_id, title: decided.title, status: decided.status, department: decided.department,
      owner_name: decided.owner.name ?? "", platform: "COPILOT_AGENT", decision: decided.review?.status ?? null,
      strength: "likely", reason: "Both read incoming sales email and prepare a draft for a person to check.", in_scope: true }],
  };
  power.similar = { status: "done", at: ago(1), error: null, items: [] };
  return new Map([copilot, power, aws, decided].map((d) => [d.initiative_id, d]));
}

let store = seed();
const wait = () => new Promise((r) => setTimeout(r, 250));
const OPEN = new Set(["submitted", "idea_submitted", "in_review", "referred", "committee"]);
const num = (d: ReviewDetail, q: string) => Number(d.rows.find((r) => r.question_id === q)?.value) || null;

function item(d: ReviewDetail): ReviewListItem {
  const people = num(d, "US2"), hours = num(d, "VL2"), share = num(d, "VL3");
  return {
    initiative_id: d.initiative_id, title: d.title, status: d.status, tier: d.tier, tier_overridden: !!d.tier_override,
    tier_provisional: d.tier_provisional, owner_name: d.owner.name ?? "", department: d.department,
    submitted_at: d.submitted_at, updated_at: d.updated_at, waiting_for_employee: !!d.pending_question, phase: d.phase,
    platform: d.classification?.result?.recommended_platform ?? null, confirmed: !!d.declaration,
    pending_question: !!d.pending_question, decision: d.review?.status ?? null, decided_at: d.review?.at ?? null,
    decided_by: d.review?.by.name ?? null, sla_days: d.result?.sla_days ?? null,
    hours_saved: people && hours && share ? people * hours * share * 46 : null,
    value_per_year: num(d, "VL4"), budget: num(d, "CR1"),
  };
}

function get(id: string): ReviewDetail {
  const d = store.get(id);
  if (!d) throw new ApiError("We couldn't find this initiative.", 404);
  return d;
}

function save(d: ReviewDetail, event?: Record<string, unknown>): ReviewDetail {
  const next = { ...d, updated_at: new Date().toISOString(),
    history: event ? [...d.history, { at: new Date().toISOString(), by: me, kind: "status", ...event }] : d.history };
  store.set(d.initiative_id, next);
  return structuredClone(next);
}

const STATUS: Record<string, string> = {
  approve: "approved", conditional: "conditional", reject: "rejected", defer: "deferred", pilot: "pilot",
  limited_pilot: "pilot_approved", to_committee: "committee", committee_changes: "referred",
};
const GO_AHEAD = new Set(["approved", "conditional", "pilot_approved"]);

export const reviewMock = {
  async reviewList(status: ReviewListFilter = "open"): Promise<ReviewList> {
    await wait();
    const items = [...store.values()].map(item).filter((it) =>
      status === "all" ? true : status === "open" ? OPEN.has(it.status) : !OPEN.has(it.status));
    return { role: "coe", items: items.sort((a, b) => (b.updated_at ?? "").localeCompare(a.updated_at ?? "")) };
  },
  async reviewGet(id: string): Promise<ReviewDetail> {
    await wait();
    const d = get(id);
    return d.status === "submitted" || d.status === "idea_submitted" ? save({ ...d, status: "in_review" }) : structuredClone(d);
  },
  async reviewDecide(
    id: string,
    decision: string,
    conditions: string[],
    note: string,
    record: DecisionRecord = {},
  ): Promise<ReviewDetail> {
    await wait();
    const d = get(id);
    if (!d.declaration && decision !== "pilot")
      throw new ApiError("The employee hasn't confirmed the details yet; decide once they have.", 409);
    if (decision === "deep_dive")
      return save({ ...d, status: "deep_dive", phase: 2, can_deep_dive: false, declaration: null,
        deep_dive_opened: { at: new Date().toISOString(), by: me, note: note || null, from_tier: d.tier } },
      { kind: "deep_dive", note });
    const status = STATUS[decision];
    if (!status) throw new ApiError(`Unknown decision ${decision}.`, 400);
    if ((decision === "reject" || decision === "defer") && !note.trim()) throw new ApiError("A note is required.", 400);
    const at = new Date().toISOString();
    if (decision === "to_committee")
      return save({ ...d, status, stage: "committee", can_committee: false, committee: { at, by: me, note: note || null } },
        { kind: "decision", status, note });
    if (decision === "committee_changes")
      return save({ ...d, status, stage: "coe", committee: d.committee && { ...d.committee, returned_at: at, returned_note: note } },
        { kind: "decision", status, note });
    const body = d.status === "committee" ? "committee" : "coe";
    const needs = GO_AHEAD.has(status) && (record.needs_resources || record.delivery_model === "coe_led");
    const steering = needs ? { status: "waiting" as const, since: at } : GO_AHEAD.has(status) ? null : d.steering;
    return save({ ...d, status, steering, can_prioritize: !!steering, stage: steering?.status === "waiting" ? "steering" : "decided",
      review: { ...record, body, status, conditions, note: note || null, by: me, at } },
      { kind: "decision", status, conditions, note });
  },
  async reviewPrioritize(id: string, priority: string, quarter: string, note: string): Promise<ReviewDetail> {
    await wait();
    const d = get(id);
    if (!d.steering) throw new ApiError("Only an approved initiative that needs resources is prioritized.", 409);
    const p = priority as "high" | "medium" | "low";
    return save({ ...d, stage: "decided", steering: { ...d.steering, status: "prioritized", priority: p, quarter: quarter || null,
      note: note || null, by: me, at: new Date().toISOString() } }, { kind: "prioritized", priority, quarter });
  },
  async reviewSignoff(
    id: string,
    op: string,
    approver: string,
    extra: { outcome?: string; note?: string; conditions?: string[] },
  ): Promise<ReviewDetail> {
    await wait();
    const d = get(id);
    const list = d.signoffs ?? [];
    const at = new Date().toISOString();
    const blank = { request_id: null, requested_at: null, by: null, at: null, via: null, note: null, conditions: [] };
    const label = d.signoff_options?.find((o) => o.approver === approver)?.label ?? list.find((x) => x.approver === approver)?.label ?? approver;
    if (op === "add")
      return save({ ...d, signoffs: [...list, { ...blank, approver, label, required: false, status: "not_requested" }],
        signoff_options: (d.signoff_options ?? []).filter((o) => o.approver !== approver) }, { kind: "signoff_added", approver });
    if (op === "remove")
      return save({ ...d, signoffs: list.filter((x) => x.approver !== approver),
        signoff_options: [...(d.signoff_options ?? []), { approver, label }] }, { kind: "signoff_removed", approver });
    if (op === "request") {
      const next = list.map((x) => (x.approver === approver ? { ...x, ...blank, status: "requested" as const, requested_at: at } : x));
      return { ...save({ ...d, signoffs: next }, { kind: "signoff_requested", approver }),
        signoff_link: { approver, path: `/interview/answer/${id}.mock.signoff-${approver}`, emailed: false } };
    }
    const outcome = (extra.outcome ?? "approved") as SignoffOutcome;
    const next = list.map((x) => (x.approver === approver ? { ...x, status: outcome, by: me, at, via: "recorded" as const,
      note: extra.note ?? null, conditions: extra.conditions ?? [] } : x));
    const open = next.filter((x) => x.status !== "approved" && x.status !== "conditional").map((x) => x.approver);
    let { status, review } = d;
    if (review) {
      review = { ...review, pending_signoffs: open };
      if (!open.length && review.status === "conditional" && !review.conditions.length) status = review.status = "approved";
    }
    return save({ ...d, signoffs: next, status, review }, { kind: "signoff", approver, outcome });
  },
  async reviewOverrideTier(id: string, tier: number, reason: string): Promise<ReviewDetail> {
    await wait();
    const d = get(id);
    if (tier === d.tier) throw new ApiError(`The review level is already ${tier}.`, 400);
    return save({ ...d, tier, tier_override: { tier, reason, by: me, at: new Date().toISOString(), from: d.tier ?? 0 } },
      { kind: "tier_override", from: d.tier, to: tier, reason });
  },
  async reviewAsk(id: string, text: string): Promise<ReviewDetail> {
    await wait();
    const d = get(id);
    return save({ ...d, pending_question: { text, by: me, at: new Date().toISOString() },
      turns: [...d.turns, { role: "agent", text: `**${me.name} (reviewer) asks:** ${text}` }] }, { kind: "question", text });
  },
  async reviewClassify(id: string): Promise<ReviewDetail> {
    await wait();
    const d = get(id);
    const done = d.classification;
    const pending = save({ ...d, classification: { status: "pending", at: new Date().toISOString(), by: me } });
    setTimeout(() => store.set(id, { ...get(id), classification: done ? { ...done, at: new Date().toISOString(), by: me } : null }), 4000);
    return pending;
  },
  async reviewSimilar(id: string): Promise<ReviewDetail> {
    await wait();
    const d = get(id);
    const done = d.similar;
    const pending = save({ ...d, similar: { status: "pending", at: new Date().toISOString(), error: null, items: done?.items ?? [] } });
    setTimeout(() => store.set(id, { ...get(id), similar: { ...(done ?? { error: null, items: [] }), status: "done", at: new Date().toISOString() } }), 3000);
    return pending;
  },
  async reviewRequestLink(_id: string, requestId: string): Promise<{ path: string }> {
    await wait();
    return { path: `/interview/answer/local-preview-${requestId}` };
  },
  async interviewPdf(): Promise<{ url: string; expires_in: number }> {
    throw new ApiError("The PDF is made by the backend; it isn't available in the local preview.", 501);
  },
  /** Tests: start again from the sample initiatives. */
  reset() {
    store = seed();
  },
};
