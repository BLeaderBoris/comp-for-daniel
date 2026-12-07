import { useState } from "react";
import { Bot, Check, Eye, Lightbulb, PenLine, Zap, type LucideIcon } from "lucide-react";
import { cn } from "@/lib/utils";
import { Segmented } from "@/components/ui/segmented";
import type { CardProps } from "../cardRegistry";
import { answerText, autonomyLabel, oversightOptions, oversightQid } from "../cardAnswers";
import type { AutonomyPickerCardSpec } from "../types";
import { AnsweredLine, CardFrame } from "./CardFrame";
import { OTHER, OtherText, otherKey } from "./OtherText";
import { useLang, useStrings } from "../i18n";

const LEVEL_ICONS: Record<string, LucideIcon> = {
  inform: Eye,
  suggest: Lightbulb,
  decide: Bot,
  act: Zap,
  [OTHER]: PenLine,
};

/**
 * Four picture cards: shows information · suggests, I decide · decides itself · acts in systems.
 * Always answers `AU1`. Without an oversight row a tap answers `{AU1: level}` at once; with one
 * (`oversight_question: "AU2"`) the tap selects, a yes/no/not sure row asks whether a person checks the work,
 * and Confirm sends `{AU1: level, AU2: answer}`.
 * "Something else" (`other`) opens a text box; what is typed goes along as `AU1_other`.
 */
export function AutonomyPickerCard(props: CardProps<AutonomyPickerCardSpec>) {
  const { spec, onAnswer, busy, answered } = props;
  const au2 = oversightQid(spec);
  const lang = useLang();
  const t = useStrings();
  const levels = spec.levels.length ? spec.levels : Object.keys(t.autonomy.levels);
  const str = (v: unknown) => (typeof v === "string" ? v : null);
  const [level, setLevel] = useState<string | null>(() => str(spec.current?.AU1));
  const [check, setCheck] = useState<string | null>(() => (au2 ? str(spec.current?.[au2]) : null));
  const [text, setText] = useState("");
  const [typing, setTyping] = useState(false);
  const hint = (l: string) => t.autonomy.levels[l]?.hint ?? "";
  const otherPicked = au2 ? level === OTHER : typing;
  const withText = (answer: Record<string, unknown>) =>
    answer.AU1 === OTHER ? { ...answer, [otherKey("AU1")]: text.trim() } : answer;

  const pick = (l: string) => {
    if (au2) return setLevel(l);
    if (l === OTHER) return setTyping(true);
    onAnswer({ AU1: l });
  };
  const answeredView =
    answered && typeof answered.AU1 === "string" ? (
      <AnsweredLine>{answerText(spec, answered, lang)}</AnsweredLine>
    ) : undefined;

  return (
    <CardFrame
      {...props}
      answeredView={answeredView}
      confirm={
        au2
          ? {
              disabled: level === null || check === null || (otherPicked && !text.trim()),
              onClick: () => level && check && onAnswer(withText({ AU1: level, [au2]: check })),
            }
          : undefined
      }
    >
      <div className="space-y-3">
        <div role="group" aria-label={spec.title} className="grid grid-cols-2 gap-2">
          {[...levels, OTHER].map((l, i) => {
            const Icon = LEVEL_ICONS[l] ?? Bot;
            const h = l === OTHER ? "" : hint(l);
            const on = l === OTHER ? otherPicked : level === l;
            return (
              <button
                key={l}
                type="button"
                disabled={busy}
                onClick={() => pick(l)}
                aria-pressed={au2 ? on : undefined}
                aria-expanded={!au2 && l === OTHER ? typing : undefined}
                aria-describedby={h ? `${spec.card_id}-${l}-hint` : undefined}
                className={cn(
                  "relative flex min-w-0 flex-col items-start gap-1.5 rounded-lg border bg-background p-3 text-start transition-colors",
                  "hover:border-primary/50 hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40",
                  "disabled:cursor-not-allowed disabled:opacity-50",
                  on ? "border-primary bg-primary/10" : "border-border",
                )}
              >
                {on && <Check className="absolute end-1.5 top-1.5 size-3.5 text-primary" aria-hidden />}
                <span className="flex items-center gap-2">
                  <span
                    className="flex size-8 shrink-0 items-center justify-center rounded-md bg-primary/10 text-primary"
                    aria-hidden
                  >
                    <Icon className="size-4" />
                  </span>
                  {l !== OTHER && (
                    <span className="text-[10px] font-medium text-muted-foreground" aria-hidden>
                      {"●".repeat(i + 1)}
                    </span>
                  )}
                </span>
                <span dir="auto" className="break-words text-sm font-medium leading-tight">
                  {l === OTHER ? t.answer.somethingElse : autonomyLabel(spec, l, lang)}
                </span>
                {h && (
                  <span
                    id={`${spec.card_id}-${l}-hint`}
                    dir="auto"
                    className="break-words text-xs text-muted-foreground"
                  >
                    {h}
                  </span>
                )}
              </button>
            );
          })}
        </div>
        {otherPicked && (
          <OtherText
            value={text}
            onChange={setText}
            onSend={au2 ? undefined : () => onAnswer(withText({ AU1: OTHER }))}
            onCancel={au2 ? undefined : () => setTyping(false)}
            busy={busy}
          />
        )}
        {au2 && (
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-sm" dir="auto">
              {t.autonomy.oversightPrompt}
            </span>
            <Segmented
              label={t.autonomy.oversightPrompt}
              options={oversightOptions(lang)}
              value={check}
              onChange={setCheck}
              disabled={busy}
            />
          </div>
        )}
      </div>
    </CardFrame>
  );
}
