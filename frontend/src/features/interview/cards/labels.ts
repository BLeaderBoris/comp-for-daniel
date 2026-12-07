/**
 * Plain-words labels for the codes that cards send (CONTRACT 5). No React here, so `cardAnswers.ts`
 * and the mock can import it too. Never put question IDs or tiers in these strings.
 */
import { STRINGS } from "../i18n";

/* English maps kept for existing imports; the per-language ones live in ../i18n.ts (session 13). */
export const AUDIENCE_LABELS: Record<string, string> = STRINGS.en.audience.steps;

export const AUTONOMY_LABELS: Record<string, { label: string; hint: string }> = STRINGS.en.autonomy.levels;

export const ACCESS_LABELS: Record<string, string> = STRINGS.en.systems.access;

export const VALUE_CHIP_LABELS: Record<string, string> = STRINGS.en.roi.valueChips;

export const CONFIDENCE_LABELS: Record<string, string> = STRINGS.en.roi.confidence;

/** The data checker's exclusive tile. */
export const NONE_OF_THESE = "none";

/**
 * Used only when a data checker spec arrives without items. Mirrors `planner.DATA_ITEMS` on the server, which
 * is the single source of truth for how a ticked item maps onto questions (CONTRACT 5.1): the card never maps.
 */
export const DEFAULT_DATA_ITEMS = [
  { value: "names", label: "Names", icon: "user", sensitive: true, question_id: "SN1" },
  { value: "id_numbers", label: "ID numbers", icon: "id-card", sensitive: true, question_id: "SN1" },
  { value: "contact_details", label: "Phone numbers, emails or addresses", icon: "phone", sensitive: true, question_id: "SN1" },
  { value: "salaries", label: "Salaries", icon: "wallet", sensitive: true, question_id: "SN1" },
  { value: "health", label: "Health details", icon: "heart-pulse", sensitive: true, question_id: "SN1" },
  { value: "financials", label: "Financials, prices or board material", icon: "banknote", sensitive: true, question_id: "SN2" },
  { value: "customer_contracts", label: "Customer information under a contract", icon: "file-lock", sensitive: true, question_id: "SN5" },
  { value: "source_code", label: "Source code or company know-how", icon: "code", sensitive: true, question_id: "SN3" },
];

/** Shown under the data checker's classification chips when SN4 is on the card. */
export const CLASSIFICATION_PROMPT = STRINGS.en.data.classificationPrompt;

/** Options that mean "none of the above" in a multi choice: picking one clears the rest. */
export const EXCLUSIVE_VALUES = new Set(["none", "neither", "none_of_these", NONE_OF_THESE]);

export const labelOr = (map: Record<string, string>, v: string) => map[v] ?? humanizeCode(v);

export function humanizeCode(s: string) {
  const t = s.replace(/[_-]+/g, " ").trim();
  return t.charAt(0).toUpperCase() + t.slice(1);
}

/** Icon for a system category (system picker); matched loosely on the category text. */
export function categoryIcon(category: string): string {
  const c = category.toLowerCase();
  if (/doc|file|sharepoint|drive/.test(c)) return "folder";
  if (/mail|chat|teams|slack|message|comm/.test(c)) return "message-square";
  if (/bi|report|dashboard|analytic|warehouse/.test(c)) return "bar-chart";
  if (/crm|customer|sales/.test(c)) return "users";
  if (/code|dev|repo/.test(c)) return "code";
  if (/ticket|service|support|itsm/.test(c)) return "headphones";
  if (/web|public|internet/.test(c)) return "globe";
  if (/identity|access/.test(c)) return "fingerprint";
  if (/business_apps|app/.test(c)) return "building-2";
  return "database";
}
