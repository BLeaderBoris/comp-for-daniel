import {
  SKIP,
  UNSURE,
  type AutonomyPickerCardSpec,
  type CardAnswers,
  type CardSpec,
  type ConfirmCardSpec,
  type Option,
  type SystemPickerCardSpec,
} from "./types";
import { classificationLabel, tickedOf, tilesOf } from "./cards/dataChecker";
import { formatNumber } from "./cards/roi";
import { otherKey, withOtherText } from "./cards/OtherText";
import { STRINGS, stringsFor, type Lang } from "./i18n";

// Session 13: every text helper takes the conversation language (`lang`, default English). Labels the server
// sends are already in that language; only the local fallbacks and fixed words are translated here.

/** The system picker's answer key: the list-of-systems question on the card (`DS1`, otherwise `CP3`). */
export function systemQid(spec: SystemPickerCardSpec): string {
  const ids = spec.question_ids;
  return ids.includes("DS1") ? "DS1" : ids.includes("CP3") ? "CP3" : (ids[0] ?? "DS1");
}

/** The autonomy picker's oversight question (`AU2`) when it is on the card, else null. */
export function oversightQid(spec: AutonomyPickerCardSpec): string | null {
  return spec.oversight_question || (spec.question_ids.includes("AU2") ? "AU2" : null);
}

/** Plain label for an autonomy level: the server's label first, then the local one. */
export const autonomyLabel = (spec: AutonomyPickerCardSpec, level: string, lang: Lang = "en") =>
  spec.labels?.[level] ?? stringsFor(lang).autonomy.levels[level]?.label ?? humanize(level);

export const OVERSIGHT_PROMPT = STRINGS.en.autonomy.oversightPrompt;

/** Yes / No / Not sure for the oversight row. */
export function oversightOptions(lang: Lang = "en"): Option[] {
  const t = stringsFor(lang).answer;
  return [
    { value: "yes", label: t.yes },
    { value: "no", label: t.no },
    { value: UNSURE, label: t.notSure },
  ];
}
export const OVERSIGHT_OPTIONS: Option[] = oversightOptions("en");

type ConfirmItem = ConfirmCardSpec["items"][number];

/** A confirm item's value in plain words: option labels, never codes; a list is joined with ", ". */
export function confirmValueText(item: ConfirmItem, v: unknown, lang: Lang = "en"): string {
  const label = (x: unknown) => item.options?.find((o) => o.value === x)?.label ?? String(x);
  if (Array.isArray(v)) return v.length ? v.map(label).join(", ") : stringsFor(lang).answer.none;
  return label(v ?? item.value);
}

/** True when the answer for a confirm item differs from what the card showed. */
export const confirmChanged = (item: ConfirmItem, v: unknown) => v !== undefined && v !== item.value;

/** "Not sure" on a card: every question it covers gets `"__unsure__"`. */
export const unsureAnswers = (spec: CardSpec): CardAnswers =>
  Object.fromEntries(spec.question_ids.map((q) => [q, UNSURE]));

/** "Skip" on a card: every question it covers gets `"__skip__"`. */
export const skipAnswers = (spec: CardSpec): CardAnswers =>
  Object.fromEntries(spec.question_ids.map((q) => [q, SKIP]));

/** The tappable options a card exposes, whatever its type (used by the generic fallback and for labels). */
export function cardOptions(spec: CardSpec, lang: Lang = "en"): Option[] {
  const t = stringsFor(lang);
  switch (spec.type) {
    case "choice":
      return spec.options;
    case "pattern_picker":
      return [
        ...spec.patterns.map((p) => ({ value: p.id, label: p.title })),
        { value: "other", label: t.answer.somethingElse },
      ];
    case "data_checker":
      return tilesOf(spec, lang).map((i) => ({ value: i.value, label: i.label }));
    case "system_picker":
      return spec.systems.map((s) => ({ value: s.value, label: s.label }));
    case "audience_scale":
      return spec.steps.map((s) => ({
        value: s,
        label: spec.labels?.[s] ?? t.audience.steps[s] ?? humanize(s),
      }));
    case "autonomy_picker":
      return [
        ...spec.levels.map((l) => ({ value: l, label: autonomyLabel(spec, l, lang) })),
        { value: "other", label: t.answer.somethingElse },
      ];
    default:
      return [];
  }
}

export const humanize = (s: string) => {
  const t = s.replace(/[_-]+/g, " ").trim();
  return t.charAt(0).toUpperCase() + t.slice(1);
};

/** Plain-words rendering of one answer value (labels instead of codes; never question IDs). */
export function valueText(spec: CardSpec, value: unknown, lang: Lang = "en"): string {
  const t = stringsFor(lang);
  if (value === UNSURE) return t.answer.notSure;
  if (value === SKIP) return t.answer.skipped;
  const opts = cardOptions(spec, lang);
  const yesNo: Record<string, string> = { yes: t.answer.yes, no: t.answer.no };
  const label = (v: unknown) => opts.find((o) => o.value === v)?.label ?? yesNo[String(v)] ?? String(v);
  if (Array.isArray(value)) return value.length ? value.map(label).join(", ") : t.answer.none;
  if (value && typeof value === "object")
    return Object.entries(value as Record<string, unknown>)
      .map(([k, v]) => `${label(k)}: ${(t.systems.access[String(v)] ?? String(v)).toLowerCase()}`)
      .join(", ");
  return label(value);
}

/** One line describing what was answered on a card, for the transcript. */
export function answerText(spec: CardSpec, answers: CardAnswers, lang: Lang = "en"): string {
  const t = stringsFor(lang);
  const vals = Object.values(answers);
  if (vals.length && vals.every((v) => v === UNSURE)) return t.answer.notSure;
  if (vals.length && vals.every((v) => v === SKIP)) return t.answer.skipped;
  if (spec.type === "confirm") {
    const edited = spec.items.filter((i) => confirmChanged(i, answers[i.question_id]));
    return edited.length
      ? t.answer.fixed(
          edited.map((i) => `${i.label} → ${confirmValueText(i, answers[i.question_id], lang)}`).join("; "),
        )
      : t.card.yesRight;
  }
  if (spec.type === "roi_calculator") {
    const num = (x: unknown) =>
      typeof x === "number" ? formatNumber(x, lang) : x === undefined || x === null ? "?" : String(x);
    return t.answer.roiLine(
      num(answers.US2),
      num(answers.VL2),
      typeof answers.VL4 === "number" ? formatNumber(answers.VL4, lang) : null,
    );
  }
  if (spec.type === "data_checker") {
    const ticked = tickedOf(answers);
    const items = ticked.length
      ? withOtherText(
          ticked.map((v) => valueText(spec, v, lang)),
          ticked,
          answers._items_other,
        ).join(", ")
      : t.answer.noneOfThese;
    const cls = classificationLabel(spec, answers, lang);
    return cls ? `${items} · ${cls}` : items;
  }
  if (spec.type === "autonomy_picker") {
    const level = answers.AU1;
    const au2 = oversightQid(spec);
    const levelText =
      typeof level === "string"
        ? withOtherText([valueText(spec, level, lang)], [level], answers.AU1_other)[0]
        : t.answer.notSure;
    const check = au2 ? answers[au2] : undefined;
    if (check === "yes") return `${levelText} · ${t.answer.personChecks}`;
    if (check === "no") return `${levelText} · ${t.answer.noOneChecks}`;
    return levelText;
  }
  if (spec.type === "system_picker") {
    const qid = systemQid(spec);
    const list = Array.isArray(answers[qid]) ? (answers[qid] as string[]) : [];
    const acc = (answers[`${qid}_access`] ?? {}) as Record<string, string>;
    const access = t.systems.access;
    return list.length
      ? list
          .map((v) => `${valueText(spec, v, lang)} (${(access[acc[v]] ?? access.read).toLowerCase()})`)
          .join(", ")
      : t.answer.none;
  }
  const first = spec.question_ids[0];
  const value = first !== undefined && first in answers ? answers[first] : vals[0];
  const typed = first !== undefined ? answers[otherKey(first)] : undefined;
  if (typeof typed === "string" && typed.trim()) {
    const list = Array.isArray(value) ? value : [value];
    return withOtherText(
      list.map((v) => valueText(spec, v, lang)),
      list,
      typed,
    ).join(", ");
  }
  return valueText(spec, value, lang);
}
