import { getReviewLang } from "@/lib/api";
import type { ReviewListFilter } from "./types";

/** The language is the last part of each key: the server's text follows it, and prefix invalidation still matches. */
export const reviewKeys = {
  all: ["review"] as const,
  list: (filter: ReviewListFilter) => ["review", "list", filter, getReviewLang()] as const,
  detail: (id: string) => ["review", "detail", id, getReviewLang()] as const,
};

/** The employee is answering again (deep dive or an update): reviewers can read, not act. */
export const employeeRound = (status: string) => status === "deep_dive" || status === "reopened";

type Variant = "default" | "outline" | "success" | "warning" | "destructive" | "info";

export function statusVariant(status: string): Variant {
  if (status === "approved" || status === "pilot" || status === "pilot_approved") return "success";
  if (status === "conditional" || status === "deferred") return "warning";
  if (status === "rejected" || status === "out_of_scope") return "destructive";
  if (["submitted", "idea_submitted", "deep_dive", "reopened", "referred", "committee"].includes(status)) return "info";
  return "outline";
}
