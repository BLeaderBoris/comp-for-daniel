import { useState } from "react";
import { Building, Building2, Globe2, Handshake, User, Users, type LucideIcon } from "lucide-react";
import { cn } from "@/lib/utils";
import { Slider } from "@/components/ui/slider";
import type { CardProps } from "../cardRegistry";
import type { AudienceScaleCardSpec } from "../types";
import { AnsweredLine, CardFrame } from "./CardFrame";
import { labelOr } from "./labels";
import { useStrings } from "../i18n";

const STEP_ICONS: Record<string, LucideIcon> = {
  me: User,
  team: Users,
  department: Building,
  multi_department: Building2,
  company: Globe2,
  customers: Handshake,
};

/** A 6-step slider from "just me" to "customers", with an icon per step. Answers every question id with the step. */
export function AudienceScaleCard(props: CardProps<AudienceScaleCardSpec>) {
  const { spec, onAnswer, busy, answered } = props;
  const t = useStrings();
  const steps = spec.steps.length ? spec.steps : Object.keys(t.audience.steps);
  const [idx, setIdx] = useState(() => {
    const now = spec.question_ids.map((q) => spec.current?.[q]).find((v) => typeof v === "string");
    return Math.max(0, steps.indexOf(now as string));
  });
  const step = steps[idx];
  const label = (s: string) => spec.labels?.[s] ?? labelOr(t.audience.steps, s);

  const submit = () => onAnswer(Object.fromEntries(spec.question_ids.map((q) => [q, step])));

  const chosen = answered ? Object.values(answered).find((v) => typeof v === "string") : undefined;
  const ChosenIcon = typeof chosen === "string" ? STEP_ICONS[chosen] : undefined;

  return (
    <CardFrame
      {...props}
      answeredView={
        typeof chosen === "string" && (
          <AnsweredLine>
            <span className="inline-flex items-center gap-1.5">
              {ChosenIcon && <ChosenIcon className="size-4 text-primary" aria-hidden />}
              {label(chosen)}
            </span>
          </AnsweredLine>
        )
      }
      confirm={{ onClick: submit }}
    >
      {/* The scale (icons and slider) stays physical: "just me" on the left, in Hebrew too. */}
      <div className="space-y-3" dir="ltr">
        {/* Pointer shortcut: tap an icon to jump there. Keyboard and screen readers use the slider below. */}
        <div
          className="grid gap-1"
          style={{ gridTemplateColumns: `repeat(${steps.length}, minmax(0, 1fr))` }}
          aria-hidden
        >
          {steps.map((s, i) => {
            const Icon = STEP_ICONS[s] ?? Users;
            const on = i === idx;
            return (
              <button
                key={s}
                type="button"
                tabIndex={-1}
                disabled={busy}
                onClick={() => setIdx(i)}
                className={cn(
                  "flex min-w-0 flex-col items-center gap-1 rounded-md p-1 text-[11px] leading-tight transition-colors",
                  on
                    ? "bg-primary/10 text-primary"
                    : i < idx
                      ? "text-foreground/70"
                      : "text-muted-foreground",
                )}
              >
                <Icon className={cn("size-5", on && "scale-110")} />
                <span dir="auto" className="hidden break-words text-center sm:block">
                  {label(s)}
                </span>
              </button>
            );
          })}
        </div>
        <Slider
          label={t.audience.sliderLabel}
          min={0}
          max={steps.length - 1}
          value={idx}
          onChange={setIdx}
          format={(i) => label(steps[i])}
          disabled={busy}
        />
      </div>
    </CardFrame>
  );
}
