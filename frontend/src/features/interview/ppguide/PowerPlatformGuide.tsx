import { useState } from "react";
import { CheckCircle2, ChevronDown, Circle, ExternalLink, Hammer, RefreshCw, Wrench } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Badge, Card, Progress, Spinner } from "@/components/ui/primitives";
import { relativeTime, useLang, useStrings } from "../i18n";
import type { GuidePhase, GuideStep, PpGuide } from "./types";

type TickFn = (stepId: string, done: boolean) => void;

/** One step: a checkbox (the owner) or a done mark (reviewers), its title, and the details behind a disclosure. */
function StepItem({ step, titles, onTick }: { step: GuideStep; titles: Map<string, string>; onTick?: TickFn }) {
  const t = useStrings().guide;
  const lang = useLang();
  const after = step.depends_on.map((id) => titles.get(id)).filter((x): x is string => !!x);
  return (
    <li className="rounded-md border bg-background" data-testid="guide-step" data-done={step.done || undefined}>
      <div className="flex items-start gap-2.5 px-3 py-2">
        {onTick ? (
          <input
            type="checkbox"
            className="mt-0.5 size-4 shrink-0 cursor-pointer accent-primary"
            checked={step.done}
            aria-label={t.stepAria(step.title)}
            onChange={(e) => onTick(step.id, e.target.checked)}
          />
        ) : step.done ? (
          <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-success" aria-label={t.stepAria(step.title)} />
        ) : (
          <Circle className="mt-0.5 size-4 shrink-0 text-muted-foreground/50" aria-hidden />
        )}
        <details className="group min-w-0 flex-1">
          <summary className="flex cursor-pointer list-none items-start gap-2 [&::-webkit-details-marker]:hidden">
            <span
              className={`min-w-0 flex-1 text-sm ${step.done ? "text-muted-foreground line-through" : ""}`}
              dir="auto"
            >
              {step.title}
            </span>
            <span className="flex shrink-0 items-center gap-1.5">
              {step.optional && <Badge variant="outline">{t.optional}</Badge>}
              <Badge className="hidden sm:inline-flex">
                {t.kinds[step.kind] ?? t.kinds.other}
              </Badge>
              <ChevronDown className="size-3.5 text-muted-foreground transition-transform group-open:rotate-180" />
            </span>
          </summary>
          <div className="mt-2 space-y-2 text-xs">
            {step.why && (
              <p dir="auto">
                <span className="font-medium">{t.why}: </span>
                {step.why}
              </p>
            )}
            {step.how && (
              <div>
                <p className="font-medium">{t.how}</p>
                <p className="whitespace-pre-line text-muted-foreground" dir="auto">
                  {step.how}
                </p>
              </div>
            )}
            {after.length > 0 && (
              <p className="text-muted-foreground" dir="auto">
                {t.after} {after.join(" · ")}
              </p>
            )}
            {step.docs.length > 0 && (
              <div>
                <p className="font-medium">{t.docs}</p>
                <ul className="space-y-0.5">
                  {step.docs.map((d) => (
                    <li key={d.url}>
                      <a
                        href={d.url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1 text-primary underline-offset-2 hover:underline"
                        dir="auto"
                      >
                        {d.title}
                        <ExternalLink className="size-3 shrink-0" aria-hidden />
                      </a>
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {step.done && step.done_at && (
              <p className="text-muted-foreground">{t.doneBy(step.done_by ?? "", relativeTime(step.done_at, lang))}</p>
            )}
          </div>
        </details>
      </div>
    </li>
  );
}

/** A phase folds; it starts open while it still has steps to do (reviewers: folded). */
function PhaseBlock({
  phase,
  titles,
  onTick,
  collapsed,
}: {
  phase: GuidePhase;
  titles: Map<string, string>;
  onTick?: TickFn;
  collapsed?: boolean;
}) {
  const done = phase.steps.filter((s) => s.done).length;
  const [open] = useState(!collapsed && done < phase.steps.length);
  return (
    <details className="group rounded-md border bg-muted/30" open={open} data-testid="guide-phase">
      <summary className="flex cursor-pointer list-none items-center gap-2 px-3 py-2 [&::-webkit-details-marker]:hidden">
        <ChevronDown className="size-3.5 shrink-0 -rotate-90 text-muted-foreground transition-transform group-open:rotate-0 rtl:rotate-90 rtl:group-open:rotate-0" />
        <span className="min-w-0 flex-1 text-sm font-medium" dir="auto">
          {phase.title}
        </span>
        <span className="shrink-0 text-xs tabular-nums text-muted-foreground">
          {done}/{phase.steps.length}
        </span>
      </summary>
      <ol className="space-y-1.5 px-3 pb-3">
        {phase.steps.map((s) => (
          <StepItem key={s.id} step={s} titles={titles} onTick={onTick} />
        ))}
      </ol>
    </details>
  );
}

export type PowerPlatformGuideViewProps = {
  guide: PpGuide;
  /** The owner ticks steps off; without it (reviewers) the ticks are read-only. */
  onTick?: TickFn;
  /** "Build my guide" / "Try again" / "Write the guide again" (the owner only). */
  onRewrite?: () => void;
  busy?: boolean;
  /** Reviewers: phases folded. */
  collapsed?: boolean;
};

/** The progress bar, the phases and their steps, and the guide's state. Pure: the employee's card and the
 * reviewer's Platform tab both render it. */
export function PowerPlatformGuideView({ guide: g, onTick, onRewrite, busy, collapsed }: PowerPlatformGuideViewProps) {
  const t = useStrings().guide;
  const { done, total } = g.progress;
  const titles = new Map(g.phases.flatMap((p) => p.steps.map((s) => [s.id, s.title] as const)));
  const pending = g.status === "pending";
  return (
    <div className="space-y-3" data-testid="pp-guide-view">
      {g.option && (
        <p className="text-sm font-medium" dir="auto">
          {g.option}
        </p>
      )}
      {total > 0 && (
        <div className="space-y-1" data-testid="guide-progress">
          <div className="flex items-center justify-between gap-2 text-xs">
            <span className={done === total ? "font-medium text-success" : "text-muted-foreground"}>
              {done === total ? t.complete : t.progress(done, total)}
            </span>
            <span className="tabular-nums text-muted-foreground">{Math.round((done / total) * 100)}%</span>
          </div>
          <Progress value={(done / total) * 100} tone={done === total ? "bg-success" : undefined} />
        </div>
      )}
      {pending ? (
        <p className="flex items-center gap-2 text-xs text-muted-foreground" role="status" data-testid="guide-pending">
          <Spinner /> {t.writing}
        </p>
      ) : g.status === "failed" ? (
        <div
          className="flex flex-wrap items-center gap-2 rounded-md border border-warning/40 bg-warning/5 px-3 py-2 text-xs"
          data-testid="guide-error"
        >
          <span className="min-w-0 flex-1">{t.failed}</span>
          {onRewrite && (
            <Button variant="outline" size="sm" className="h-7 px-2 text-xs" disabled={busy} onClick={onRewrite}>
              <RefreshCw /> {t.tryAgain}
            </Button>
          )}
        </div>
      ) : g.status === "none" ? (
        onRewrite ? (
          <div className="flex flex-wrap items-center gap-2 text-xs" data-testid="guide-none">
            <span className="min-w-0 flex-1 text-muted-foreground">{t.none}</span>
            <Button size="sm" className="h-7 px-2 text-xs" disabled={busy} onClick={onRewrite}>
              <Hammer /> {t.build}
            </Button>
          </div>
        ) : (
          <p className="text-xs text-muted-foreground">{t.notYet}</p>
        )
      ) : null}
      {g.phases.length > 0 && (
        <div className="space-y-2">
          {g.phases.map((p) => (
            <PhaseBlock key={p.id} phase={p} titles={titles} onTick={onTick} collapsed={collapsed} />
          ))}
        </div>
      )}
      {onRewrite && g.status === "done" && (
        <div className="flex items-center justify-end gap-2 print:hidden">
          <span className="text-[11px] text-muted-foreground">{t.rewriteNote}</span>
          <Button variant="ghost" size="sm" className="h-7 px-2 text-xs" disabled={busy || pending} onClick={onRewrite}>
            <RefreshCw /> {t.rewrite}
          </Button>
        </div>
      )}
    </div>
  );
}

/** The employee's "Your Power Platform build guide" card on the result screen. */
export function PowerPlatformGuideCard(props: PowerPlatformGuideViewProps) {
  const t = useStrings().guide;
  return (
    <Card className="p-4 text-sm" data-testid="pp-guide">
      <h3 className="mb-1 flex items-center gap-2 font-medium">
        <Wrench className="size-4 shrink-0 text-primary" />
        {t.title}
      </h3>
      <p className="mb-3 text-xs text-muted-foreground">{t.intro}</p>
      <PowerPlatformGuideView {...props} />
    </Card>
  );
}
