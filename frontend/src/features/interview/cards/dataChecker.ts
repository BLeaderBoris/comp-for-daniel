import { UNSURE, type CardAnswers, type DataCheckerCardSpec, type DataCheckerItem } from "../types";
import { STRINGS, stringsFor, type Lang } from "../i18n";
import { DEFAULT_DATA_ITEMS, NONE_OF_THESE } from "./labels";

/**
 * Data checker rules: which tiles to show, which light, and the CONTRACT 5.1 answer. Pure.
 * The card sends only the ticked item values (`_items`) and, when on the card, `SN4`. The server maps the
 * items onto SN1/SN2/SN3/SN5 and M1.2/M1.3 (`planner.DATA_ITEMS`), so there is no mapping here.
 */

export type Light = "green" | "amber" | "red";

/** English light texts (kept for existing imports); per language: `stringsFor(lang).data.lights`. */
export const LIGHT_TEXT: Record<Light, string> = STRINGS.en.data.lights;

const localNone = (lang: Lang): DataCheckerItem => ({
  value: NONE_OF_THESE,
  label: stringsFor(lang).data.items.none,
  icon: "check",
  sensitive: false,
});

/** The spec's items (labels come from the server, already in the conversation language), else the local fallback. */
export const itemsOf = (spec: DataCheckerCardSpec, lang: Lang = "en"): DataCheckerItem[] =>
  spec.items?.length
    ? spec.items
    : DEFAULT_DATA_ITEMS.map((i) => ({ ...i, label: stringsFor(lang).data.items[i.value] ?? i.label }));

/** The tiles: the spec's items, plus a local "None of these" only when the server didn't send one. */
export function tilesOf(spec: DataCheckerCardSpec, lang: Lang = "en"): DataCheckerItem[] {
  const items = itemsOf(spec, lang);
  return items.some((i) => i.value === NONE_OF_THESE) ? items : [...items, localNone(lang)];
}

/** Red: a sensitive personal item (SN1). Amber: any other sensitive item. Green otherwise. None while nothing is ticked. */
export function lightFor(spec: DataCheckerCardSpec, ticked: string[]): Light | null {
  if (ticked.length === 0) return null;
  const items = tilesOf(spec).filter((i) => ticked.includes(i.value) && i.sensitive);
  if (items.some((i) => i.question_id === "SN1")) return "red";
  return items.length ? "amber" : "green";
}

/** CONTRACT 5.1 answer: `{_items: [ticked values], SN4?: classification}`. */
export function dataCheckerAnswers(ticked: string[], classification?: string | null): CardAnswers {
  return classification ? { _items: [...ticked], SN4: classification } : { _items: [...ticked] };
}

/** The ticked item values in a sent answer (for the read-only view and the transcript). */
export const tickedOf = (a: Record<string, unknown>): string[] =>
  Array.isArray(a._items) ? a._items.filter((v): v is string => typeof v === "string") : [];

/** The classification label in a sent answer, or null. */
export function classificationLabel(
  spec: DataCheckerCardSpec,
  a: Record<string, unknown>,
  lang: Lang = "en",
): string | null {
  const v = a.SN4;
  if (typeof v !== "string") return null;
  if (v === UNSURE) return stringsFor(lang).data.classificationNotSure;
  return spec.classification?.find((o) => o.value === v)?.label ?? v;
}

/** The answers back to a light (for the read-only view). */
export function lightFromAnswers(
  spec: DataCheckerCardSpec,
  a: Record<string, unknown>,
): { light: Light | null; ticked: string[] } {
  const ticked = tickedOf(a);
  return { light: lightFor(spec, ticked), ticked };
}
