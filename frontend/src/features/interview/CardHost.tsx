import { useState } from "react";
import { Check, MessageCircleQuestion } from "lucide-react";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { getCard, type CardProps } from "./cardRegistry";
import { answerText, cardOptions, skipAnswers, unsureAnswers } from "./cardAnswers";
import type { CardAnswers, CardSpec } from "./types";
import { formatNumber, hourlyCostOf } from "./cards/roi";
import { useLang, useStrings, type Strings } from "./i18n";

// Cards import `registerCard`/`CardProps` from ./cardRegistry and `unsureAnswers`/`skipAnswers` from ./cardAnswers.

// Session 07 drops its cards into ./cards/index.ts (which calls registerCard). Loaded here when it exists,
// so no other file has to change. Eager glob = a static import; an empty match is fine.
import.meta.glob("./cards/index.ts", { eager: true });

/** Render the right card for a spec, or the generic fallback for types nobody registered. */
export function CardHost(props: CardProps) {
  const Component = getCard(props.spec.type) ?? GenericCard;
  return <Component {...props} />;
}

/* ── Generic fallback: title, options as buttons, Not sure / Skip ─────────── */

function roiDefaults(spec: Extract<CardSpec, { type: "roi_calculator" }>): CardAnswers {
  const { people, hours_per_week, share_saved } = spec.defaults;
  const share = share_saved <= 1 ? share_saved : share_saved / 100;
  const yearlyHours = people * hours_per_week * share * spec.working_weeks;
  const value = Math.round(yearlyHours * hourlyCostOf(spec));
  return { US2: people, VL2: hours_per_week, VL3: share, VL4: value, VL5: "medium" };
}

function primaryAnswer(spec: CardSpec, t: Strings): { label: string; answers: CardAnswers } | null {
  if (spec.type === "confirm")
    return {
      label: t.card.yesRight,
      answers: Object.fromEntries(spec.items.map((i) => [i.question_id, i.value])),
    };
  if (spec.type === "roi_calculator") return { label: t.card.useNumbers, answers: roiDefaults(spec) };
  return null;
}

const isMulti = (spec: CardSpec) =>
  (spec.type === "choice" && spec.multi) || spec.type === "data_checker" || spec.type === "system_picker";

export function GenericCard({ spec, onAnswer, busy, answered }: CardProps) {
  const [picked, setPicked] = useState<string[]>([]);
  const readOnly = answered !== undefined;
  const lang = useLang();
  const t = useStrings();
  const options = cardOptions(spec, lang);
  const multi = isMulti(spec);
  const primary = primaryAnswer(spec, t);
  const qid = spec.question_ids[0];
  const disabled = busy || readOnly;

  const toggle = (v: string) => setPicked((p) => (p.includes(v) ? p.filter((x) => x !== v) : [...p, v]));

  return (
    <div
      role="group"
      aria-label={spec.title}
      data-testid="interview-card"
      className={cn(
        "rounded-lg border p-4 animate-fade-in",
        readOnly ? "border-border bg-muted/30" : "border-primary/30 bg-primary/5",
      )}
    >
      <div className="flex items-center gap-2 text-sm font-semibold" dir="auto">
        <MessageCircleQuestion className="size-4 shrink-0 text-primary" />
        {spec.title}
      </div>
      {spec.why && (
        <p className="mt-1 text-xs text-muted-foreground" dir="auto">
          {spec.why}
        </p>
      )}

      {spec.type === "confirm" && (
        <ul className="mt-2 space-y-1 text-sm">
          {spec.items.map((i) => (
            <li key={i.question_id} dir="auto">
              <span className="text-muted-foreground">{i.label}: </span>
              {i.value}
            </li>
          ))}
        </ul>
      )}
      {spec.type === "roi_calculator" && (
        <p className="mt-2 text-sm" dir="auto">
          {t.roi.peopleText(formatNumber(spec.defaults.people, lang), spec.defaults.people)} ·{" "}
          {t.roi.hoursText(formatNumber(spec.defaults.hours_per_week, lang), spec.defaults.hours_per_week)} ·{" "}
          {Math.round(spec.defaults.share_saved * 100)}%
        </p>
      )}

      {readOnly ? (
        <p className="mt-3 flex items-center gap-1.5 text-sm" dir="auto">
          <Check className="size-4 shrink-0 text-emerald-600" />
          {answerText(spec, answered, lang)}
        </p>
      ) : (
        <>
          {options.length > 0 && (
            <div className="mt-3 flex flex-wrap gap-2">
              {options.map((o) => {
                const on = picked.includes(o.value);
                return (
                  <Button
                    key={o.value}
                    size="sm"
                    variant={on ? "default" : "outline"}
                    disabled={disabled}
                    aria-pressed={multi ? on : undefined}
                    onClick={() => (multi ? toggle(o.value) : onAnswer({ [qid]: o.value }))}
                  >
                    <span dir="auto">{o.label}</span>
                  </Button>
                );
              })}
            </div>
          )}
          <div className="mt-3 flex flex-wrap items-center gap-2">
            {multi && (
              <Button
                size="sm"
                disabled={disabled || picked.length === 0}
                onClick={() => onAnswer({ [qid]: picked })}
              >
                {t.card.confirm}
              </Button>
            )}
            {primary && (
              <Button size="sm" disabled={disabled} onClick={() => onAnswer(primary.answers)}>
                {primary.label}
              </Button>
            )}
            {!primary && options.length === 0 && (
              <Button size="sm" disabled={disabled} onClick={() => onAnswer({ [qid]: "ok" })}>
                {t.card.continue}
              </Button>
            )}
            {spec.allow_unsure && (
              <Button
                size="sm"
                variant="ghost"
                disabled={disabled}
                onClick={() => onAnswer(unsureAnswers(spec))}
              >
                {t.card.notSure}
              </Button>
            )}
            {spec.allow_skip && (
              <Button
                size="sm"
                variant="ghost"
                disabled={disabled}
                onClick={() => onAnswer(skipAnswers(spec))}
              >
                {t.card.skip}
              </Button>
            )}
          </div>
        </>
      )}
    </div>
  );
}
