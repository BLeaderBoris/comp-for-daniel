import { Ban, Check, Hourglass, MinusCircle } from "lucide-react";
import { cn } from "@/lib/utils";
import { flowOf, stageOf, STEP_KEYS, type FlowStep, type StepState } from "./flow";
import { useReviewStrings } from "./i18n";
import type { ReviewDetail, ReviewListItem } from "./types";

/** The circle of one step (mock-up): filled with a tick when done, a ring for the reviewer's move, amber while it's
 * with the employee, dashed when not needed or not yet. */
const DOT: Record<StepState, string> = {
  done: "bg-primary text-primary-foreground",
  current: "border-2 border-primary bg-card",
  waiting: "border-2 border-warning bg-card text-warning",
  skipped: "border-2 border-dashed border-muted-foreground bg-card text-muted-foreground",
  stopped: "bg-destructive/10 text-destructive",
  upcoming: "border-2 border-dashed border-muted-foreground bg-card",
};

function StepDot({ s }: { s: FlowStep }) {
  const Icon = s.state === "done" ? Check : s.state === "waiting" ? Hourglass : s.state === "stopped" ? Ban
    : s.state === "skipped" ? MinusCircle : null;
  return (
    <span
      className={cn("flex size-7 shrink-0 items-center justify-center rounded-full font-semibold", DOT[s.state])}
      aria-hidden
    >
      {Icon && <Icon className="size-3.5" strokeWidth={3} />}
    </span>
  );
}

/** Scrolls to the decide box (ReviewDetail) and moves focus there, so keyboard users land on it too. */
function toDecideBox() {
  const box = document.getElementById("decide-box");
  if (!box) return;
  box.scrollIntoView({ behavior: "smooth", block: "start" });
  box.focus({ preventScroll: true });
}

/** The whole flow for the detail page: five steps left to right, with what happened and when. */
export function FlowTracker({ d }: { d: ReviewDetail }) {
  const strings = useReviewStrings();
  const t = strings.brief;
  const steps = flowOf(d, strings);
  const now = steps.find((s) => s.state === "current" || s.state === "waiting" || s.state === "stopped");
  return (
    <nav
      className="rounded-lg border bg-card px-6 py-4"
      aria-label={t.progress(now ? `${now.label}, ${t.state[now.state]}` : null)}
      data-testid="flow-tracker"
    >
      <ol className="grid grid-cols-[repeat(auto-fit,minmax(150px,1fr))] gap-3">
        {steps.map((s) => (
          <li
            key={s.key}
            className="flex items-start gap-2.5"
            aria-current={s === now ? "step" : undefined}
            data-step={s.key}
            data-state={s.state}
          >
            <StepDot s={s} />
            <span className="flex min-w-0 flex-col">
              <strong
                className={cn(
                  "text-sm font-semibold",
                  s.state === "current" && "text-primary",
                  (s.state === "upcoming" || s.state === "skipped") && "text-muted-foreground",
                  s.state === "waiting" && "text-warning",
                  s.state === "stopped" && "text-destructive",
                )}
              >
                {s.state === "current" && s.key === "decision" ? (
                  <button
                    type="button"
                    className="underline-offset-2 hover:underline focus-visible:underline focus-visible:outline-none"
                    onClick={toDecideBox}
                    data-testid="flow-go-decide"
                  >
                    {t.yourDecision}
                  </button>
                ) : s.label}
              </strong>
              {s.detail && (
                <span className="line-clamp-2 text-xs text-muted-foreground" dir="auto" title={s.detail}>
                  {s.detail}
                </span>
              )}
              {s.at && <span className="text-xs text-muted-foreground">{t.ago(s.at)}</span>}
            </span>
          </li>
        ))}
      </ol>
    </nav>
  );
}

const SEGMENT: Record<StepState, string> = {
  done: "bg-primary",
  current: "bg-primary/70",
  waiting: "bg-warning",
  skipped: "bg-muted-foreground/20",
  stopped: "bg-destructive",
  upcoming: "bg-muted-foreground/20",
};

/** One line for a queue row: five segments up to the current step, plus its name. */
export function FlowBar({ it }: { it: Pick<ReviewListItem, "status" | "phase" | "waiting_for_employee"> }) {
  const strings = useReviewStrings();
  const { index, state, text } = stageOf(it, strings);
  return (
    <span className="flex items-center gap-2" data-testid="flow-bar" data-index={index} data-state={state}>
      <span className="flex gap-0.5" aria-hidden>
        {STEP_KEYS.map((k, i) => (
          <span
            key={k}
            title={strings.brief.step[k]}
            className={cn("h-1.5 w-4 rounded-full", i < index ? SEGMENT.done : i === index ? SEGMENT[state] : SEGMENT.upcoming)}
          />
        ))}
      </span>
      <span className={cn("text-[11px]", state === "waiting" ? "text-warning" : state === "stopped" ? "text-destructive"
        : "text-muted-foreground")}>
        {text}
      </span>
    </span>
  );
}
