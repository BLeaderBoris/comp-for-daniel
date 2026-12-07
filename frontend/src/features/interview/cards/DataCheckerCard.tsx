import { useState } from "react";
import { Check } from "lucide-react";
import { cn } from "@/lib/utils";
import type { CardProps } from "../cardRegistry";
import type { DataCheckerCardSpec } from "../types";
import { AnsweredLine, CardFrame, ValueChips } from "./CardFrame";
import { ChipGroup } from "@/components/ui/chip-group";
import { UNSURE } from "../types";
import { CardIcon } from "./icons";
import { NONE_OF_THESE } from "./labels";
import { OTHER, OtherText, withOtherText } from "./OtherText";
import { useLang, useStrings } from "../i18n";
import {
  classificationLabel,
  dataCheckerAnswers,
  lightFor,
  lightFromAnswers,
  tilesOf,
  type Light,
} from "./dataChecker";

const tileClass = cn(
  "relative flex min-h-16 min-w-0 flex-col items-center justify-center gap-1 rounded-lg border p-2 text-center text-xs transition-colors sm:text-sm",
  "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40 disabled:cursor-not-allowed disabled:opacity-50",
);

/**
 * Icon tiles to tick, with a traffic light and one plain sentence. "None of these" clears the other ticks.
 * "Something else sensitive" (`other`) opens a text box; what is typed goes along as `_items_other`.
 * When SN4 is on the card (`spec.classification`), a single-choice row asks how widely it may be shared.
 * Sends `{_items: [...], SN4?}` (CONTRACT 5.1); the server maps the items onto questions.
 */
export function DataCheckerCard(props: CardProps<DataCheckerCardSpec>) {
  const { spec, onAnswer, busy, answered } = props;
  const [ticked, setTicked] = useState<string[]>([]);
  const [cls, setCls] = useState<string | null>(null);
  const [text, setText] = useState("");
  const otherPicked = ticked.includes(OTHER);
  const lang = useLang();
  const t = useStrings();
  const tiles = tilesOf(spec, lang);
  const light = lightFor(spec, ticked);
  const classification = spec.classification?.length ? spec.classification : null;

  const toggle = (v: string) =>
    setTicked((t) => {
      if (t.includes(v)) return t.filter((x) => x !== v);
      if (v === NONE_OF_THESE) return [NONE_OF_THESE];
      return [...t.filter((x) => x !== NONE_OF_THESE), v];
    });

  const answeredView = answered && <DataAnswered spec={spec} answers={answered} />;

  return (
    <CardFrame
      {...props}
      answeredView={answeredView}
      confirm={{
        disabled:
          ticked.length === 0 || (classification !== null && cls === null) || (otherPicked && !text.trim()),
        onClick: () => {
          const answer = dataCheckerAnswers(ticked, classification ? cls : null);
          onAnswer(otherPicked ? { ...answer, _items_other: text.trim() } : answer);
        },
      }}
    >
      <div className="space-y-3">
        <div role="group" aria-label={spec.title} className="grid grid-cols-2 gap-2 sm:grid-cols-4">
          {tiles.map((i) => {
            const on = ticked.includes(i.value);
            return (
              <button
                key={i.value}
                type="button"
                role="checkbox"
                aria-checked={on}
                disabled={busy}
                onClick={() => toggle(i.value)}
                className={cn(
                  tileClass,
                  on ? "border-primary bg-primary/10" : "border-border bg-background hover:bg-muted",
                  i.value === NONE_OF_THESE && !on && "border-dashed",
                )}
              >
                {on && <Check className="absolute end-1.5 top-1.5 size-3.5 text-primary" aria-hidden />}
                <CardIcon
                  name={i.icon}
                  className={cn("size-5", on ? "text-primary" : "text-muted-foreground")}
                />
                <span dir="auto" className="break-words leading-tight">
                  {i.label}
                </span>
              </button>
            );
          })}
        </div>
        {otherPicked && <OtherText value={text} onChange={setText} busy={busy} />}
        <TrafficLight light={light} />
        {classification && (
          <div className="space-y-1.5">
            <div className="text-sm" dir="auto">
              {t.data.classificationPrompt}
            </div>
            <ChipGroup
              label={t.data.classificationPrompt}
              options={[...classification, { value: UNSURE, label: t.card.notSure }]}
              value={cls}
              onChange={setCls}
              disabled={busy}
            />
          </div>
        )}
      </div>
    </CardFrame>
  );
}

const DOT: Record<Light, string> = { green: "bg-success", amber: "bg-warning", red: "bg-destructive" };

/** `live` (the interactive card) announces changes; the read-only transcript copy stays quiet. */
export function TrafficLight({ light, live = true }: { light: Light | null; live?: boolean }) {
  const t = useStrings();
  return (
    <div
      role={live ? "status" : undefined}
      aria-live={live ? "polite" : undefined}
      className="flex items-center gap-3 rounded-lg border bg-background p-2.5"
      data-testid="light"
      data-light={light ?? "none"}
    >
      <div className="flex shrink-0 gap-1 rounded-full bg-muted p-1" aria-hidden>
        {(["green", "amber", "red"] as const).map((l) => (
          <span
            key={l}
            className={cn(
              "size-3 rounded-full transition-colors",
              light === l ? DOT[l] : "bg-muted-foreground/20",
            )}
          />
        ))}
      </div>
      <p className="min-w-0 text-sm" dir="auto">
        {light ? t.data.lights[light] : <span className="text-muted-foreground">{t.data.tickPrompt}</span>}
      </p>
    </div>
  );
}

function DataAnswered({ spec, answers }: { spec: DataCheckerCardSpec; answers: Record<string, unknown> }) {
  const lang = useLang();
  const t = useStrings();
  const { light, ticked } = lightFromAnswers(spec, answers);
  const tiles = tilesOf(spec, lang).filter((i) => ticked.includes(i.value));
  const labels = withOtherText(
    tiles.map((i) => i.label),
    tiles.map((i) => i.value),
    answers._items_other,
  );
  const cls = classificationLabel(spec, answers, lang);
  return (
    <div className="space-y-2">
      <ValueChips values={labels.length ? labels : [t.answer.noneOfThese]} />
      <TrafficLight light={light} live={false} />
      {cls && <AnsweredLine>{cls}</AnsweredLine>}
    </div>
  );
}
