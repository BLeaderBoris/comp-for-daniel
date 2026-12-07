export type ChatMode = "explore" | "create" | "update" | "knowledge" | "destroy";

export interface Money {
  Amount: string;
  Unit: string;
}

export interface Project {
  project_name: string;
  description?: string;
  owner?: string;
  status?: string;
  expires_at?: string;
  resource_count?: number;
  created_at?: string;
  updated_at?: string;
  frozen?: boolean;
  budget_limit?: Money | null;
  budget_spend?: Money | null;
  revision_count?: number;
  /** CodeCommit console link of the app's repo (synced after each build/change). */
  repo_url?: string;
  repo_clone_url?: string;
}

/** One AI-gateway app: lifetime usage, LLM cost and budget (Usage tab). */
export interface AppUsage {
  app_name: string;
  owner?: string;
  project_status?: string;
  status?: string;
  limit_usd: number;
  spent_usd: number;
  remaining_usd: number;
  pct_used: number;
  request_count: number;
  input_tokens: number;
  output_tokens: number;
  source_model_id?: string;
  last_request_at?: string;
  created_at?: string;
  frozen: boolean;
}

export interface UsageDay {
  date: string;
  requests: number;
  errors: number;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
}

export interface UsageByModel {
  model_id: string;
  requests: number;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
}

export interface UsageCall {
  time: string;
  model_id: string;
  status: string;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
  latency_ms: number;
  error?: string;
}

export interface AppUsageDetail {
  app_name: string;
  days: number;
  truncated: boolean;
  daily: UsageDay[];
  by_model: UsageByModel[];
  recent: UsageCall[];
}

export interface Conversation {
  session_id: string;
  mode?: string;
  title?: string;
  updated_at?: number | string;
  created_at?: number | string;
}

export interface DisplayMessage {
  role: "user" | "bot";
  text: string;
}

export interface ConversationDetail {
  session_id: string;
  title?: string;
  display_messages?: DisplayMessage[];
  /** A build/change pipeline this conversation started that is still running. */
  active_job_id?: string;
}

export interface TraceItem {
  tool: string;
  status?: string;
}

export interface PhaseResult {
  status?: string;
  verdict?: string;
  summary?: string;
}

export type JobState = "queued" | "running" | "waiting_input" | "completed" | "failed";

export interface PendingQuestion {
  question: string;
  options?: string[];
  why?: string;
}

/** Something a waiting pipeline needs from the user (backend/user_input.py). */
export interface PendingRequest {
  /** The phase that asked, or "mockup" for the UI mockup review. */
  key: string;
  kind: "question" | "mockup";
  phase?: string;
  questions: PendingQuestion[];
  /** False for a moment while the pipeline is still pausing (Step Functions). */
  ready: boolean;
  asked_at?: number | string;
}

export type MockupAnswer = { approved: boolean; feedback?: string };

export interface Job {
  jobId: string;
  status: JobState;
  type?: string;
  mode?: string;
  project_name?: string;
  phase?: string;
  phases?: string[];
  phase_results?: Record<string, PhaseResult>;
  round?: number;
  reply?: string;
  trace?: TraceItem[];
  pipelineJobId?: string;
  error?: string;
  /** Open questions / mockup review the pipeline is waiting for. */
  pending?: PendingRequest[];
  /** Change job in the fast UI lane (smoke test, no full QA/security). */
  ui_only?: boolean;
}

export interface Revision {
  revision: number | string;
  created_at?: string;
  files_copied?: number;
}

export interface ServiceInfo {
  service?: string;
  model?: string;
  region?: string;
  modes?: string[];
}

export interface Attachment {
  filename: string;
  text: string;
  chars: number;
  truncated: boolean;
  pages?: number;
  s3_bucket?: string;
  s3_key?: string;
  /**
   * "design_html": an .html page used as the UI's starting point or style reference.
   * "design_file": a deck, brand document, screenshot or logo; the app keeps its look.
   */
  kind?: "document" | "design_html" | "design_file";
  /** design_html only: build the app into this page, or copy only its look. */
  use?: "starter" | "style";
}

/** A message as rendered in the chat log. */
export type ChatMessage =
  | { id: string; role: "user"; text: string; attachment?: string }
  | { id: string; role: "bot"; text: string; tone?: "error"; buildFailed?: boolean }
  | { id: string; role: "trace"; tools: TraceItem[] };
