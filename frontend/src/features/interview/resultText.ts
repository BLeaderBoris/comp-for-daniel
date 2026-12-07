import { formatNum, stringsFor, type Lang } from "./i18n";
import type { InterviewResult } from "./types";

/** The tier in plain words. The number itself is secondary; the employee cares who looks at it. */
export function tierHeadline(result: InterviewResult, lang: Lang = "en"): string {
  const t = stringsFor(lang).result.tier;
  if (!result.in_scope) return t.outOfScope;
  switch (result.tier) {
    case 1:
      return t[1];
    case 2:
      return t[2];
    case 3:
      return t[3];
    default:
      return t.unknown;
  }
}

/**
 * "data owner" → "the data owner"; keeps "IT", "the AI champion", "Dana Cohen" as they are.
 * Hebrew has no separate article word: the owner is shown as the server sends it.
 */
export function withArticle(owner: string, lang: Lang = "en"): string {
  const o = owner.trim();
  if (!o) return stringsFor(lang).result.someone;
  if (lang === "he") return o;
  if (/^the\s/i.test(o) || /^[A-Z0-9]{2,}\b/.test(o) || /^[A-Z][a-z]+\s[A-Z]/.test(o)) return o;
  return `the ${o}`;
}

/** The backend groups the champion's leftovers into one line ("47 more details, covered in the review"). */
const GROUPED = /covered in the review|בבדיקה/i;

export function openItemText(o: InterviewResult["open_items"][number], lang: Lang = "en"): string {
  if (GROUPED.test(o.label)) return `${o.label.charAt(0).toUpperCase()}${o.label.slice(1)}.`;
  const label = lang === "he" ? o.label : `${o.label.charAt(0).toLowerCase()}${o.label.slice(1)}`;
  return stringsFor(lang).result.askedToConfirm(withArticle(o.owner, lang), label);
}

export function whenText(result: InterviewResult, lang: Lang = "en"): string {
  const t = stringsFor(lang).result;
  if (result.sla_days > 0) return t.decidesWithin(result.decider, formatNum(result.sla_days, lang));
  return result.decider ? `${result.decider}.` : t.noWaiting;
}
