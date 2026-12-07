/**
 * The review console's fixed strings in English and Hebrew, one file per area under `strings/` (each `he` is typed
 * as its `en`, so both always have the same keys). The language context, number and time formatting come from the
 * interview's i18n; the console keeps its own stored choice, since a reviewer may read in another language than
 * the one they write requests in. What the server sends (labels, answers, reasons) follows the `lang` sent with each
 * review call (`setReviewLang`).
 */
import { useState } from "react";
import { getReviewLang, setReviewLang } from "@/lib/api";
import { browserLang, useLang, type Lang, type LangMode } from "@/features/interview/i18n";
import * as brief from "./strings/brief";
import * as dashboard from "./strings/dashboard";
import * as detail from "./strings/detail";
import * as shared from "./strings/shared";

const en = { shared: shared.en, detail: detail.en, brief: brief.en, dashboard: dashboard.en };
export type ReviewStrings = typeof en;
const he: ReviewStrings = { shared: shared.he, detail: detail.he, brief: brief.he, dashboard: dashboard.he };

export const REVIEW_STRINGS: Record<Lang, ReviewStrings> = { en, he };

export const reviewStringsFor = (lang: Lang | null | undefined): ReviewStrings => REVIEW_STRINGS[lang === "he" ? "he" : "en"];

/** The strings for the surrounding `LanguageProvider` (English outside one, e.g. in tests). */
export const useReviewStrings = (): ReviewStrings => reviewStringsFor(useLang());

export const REVIEW_LANG_STORAGE_KEY = "review.lang";

const isMode = (x: unknown): x is LangMode => x === "auto" || x === "he" || x === "en";

export function readReviewMode(): LangMode {
  try {
    const v = globalThis.localStorage?.getItem(REVIEW_LANG_STORAGE_KEY);
    return isMode(v) ? v : "auto";
  } catch {
    return "auto";
  }
}

function storeReviewMode(mode: LangMode): void {
  try {
    globalThis.localStorage?.setItem(REVIEW_LANG_STORAGE_KEY, mode);
  } catch {
    /* private mode / blocked storage: the choice just isn't remembered */
  }
}

/**
 * The console's language: Auto (the browser's) · עברית · English, remembered per browser. The API language is set
 * during render, so the first queries (whose keys carry the language) already ask for it.
 */
export function useReviewLanguage() {
  const [mode, setModeState] = useState<LangMode>(readReviewMode);
  const lang: Lang = mode === "auto" ? browserLang() : mode;
  if (getReviewLang() !== lang) setReviewLang(lang);
  const setMode = (m: LangMode) => {
    storeReviewMode(m);
    setModeState(m);
  };
  return { mode, lang, dir: lang === "he" ? ("rtl" as const) : ("ltr" as const), setMode };
}
