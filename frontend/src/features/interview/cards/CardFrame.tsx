import { useEffect, useId, useRef, type ReactNode } from "react";
import { Check, MessageCircleQuestion } from "lucide-react";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/primitives";
import { answerText, skipAnswers, unsureAnswers } from "../cardAnswers";
import { useLang, useStrings } from "../i18n";
import type { CardProps } from "../cardRegistry";

export interface CardFrameProps extends CardProps {
  /** The interactive body. Not rendered once the card is answered. */
  children?: ReactNode;
  /** Read-only view of the chosen values (default: the one-line transcript text). */
  answeredView?: ReactNode;
  /** The primary footer button. Omit for cards that submit on tap. */
  confirm?: { label?: string; disabled?: boolean; onClick: () => void };
}

/**
 * Shared card chrome: title, the `why` line, the body, and a footer with [Confirm] [Not sure] [Skip].
 * The body and footer sit in a `<fieldset disabled={busy}>`, so every control is disabled while a call is
 * in flight. When the card appears, focus moves to it so keyboard users land on the question.
 */
export function CardFrame({
  spec,
  busy,
  answered,
  onAnswer,
  children,
  answeredView,
  confirm,
}: CardFrameProps) {
  const ref = useRef<HTMLDivElement>(null);
  const titleId = useId();
  const whyId = useId();
  const readOnly = answered !== undefined;
  const lang = useLang();
  const t = useStrings();

  useEffect(() => {
    if (readOnly || isTypingElsewhere()) return;
    ref.current?.focus({ preventScroll: true });
  }, [readOnly]);

  return (
    <div
      ref={ref}
      tabIndex={readOnly ? undefined : -1}
      role="group"
      aria-labelledby={titleId}
      aria-describedby={spec.why ? whyId : undefined}
      aria-busy={busy || undefined}
      data-testid="interview-card"
      data-card-type={spec.type}
      className={cn(
        "w-full min-w-0 rounded-lg border p-3 animate-fade-in focus:outline-none focus-visible:ring-2 focus-visible:ring-ring/40 sm:p-4",
        readOnly ? "border-border bg-muted/30" : "border-primary/30 bg-primary/5",
      )}
    >
      <div className="flex items-start gap-2 text-sm font-semibold">
        <MessageCircleQuestion className="mt-0.5 size-4 shrink-0 text-primary" aria-hidden />
        <span id={titleId} dir="auto" className="min-w-0 break-words">
          {spec.title}
        </span>
        {busy && !readOnly && <Spinner className="ms-auto size-4 shrink-0 text-muted-foreground" />}
      </div>
      {spec.why && (
        <p id={whyId} className="mt-1 ps-6 text-xs text-muted-foreground" dir="auto">
          {spec.why}
        </p>
      )}

      {readOnly ? (
        <div className="mt-3 text-sm" data-testid="card-answered">
          {isAllSame(answered, "__unsure__") || isAllSame(answered, "__skip__") || !answeredView ? (
            <p className="flex items-center gap-1.5" dir="auto">
              <Check className="size-4 shrink-0 text-success" aria-hidden />
              {answerText(spec, answered, lang)}
            </p>
          ) : (
            answeredView
          )}
        </div>
      ) : (
        <fieldset disabled={busy} className="m-0 min-w-0 border-0 p-0">
          {children && <div className="mt-3">{children}</div>}
          <div className="mt-3 flex flex-wrap items-center gap-2">
            {confirm && (
              <Button size="sm" disabled={busy || confirm.disabled} onClick={confirm.onClick}>
                {confirm.label ?? t.card.confirm}
              </Button>
            )}
            {spec.allow_unsure && (
              <Button size="sm" variant="ghost" disabled={busy} onClick={() => onAnswer(unsureAnswers(spec))}>
                {t.card.notSure}
              </Button>
            )}
            {spec.allow_skip && (
              <Button size="sm" variant="ghost" disabled={busy} onClick={() => onAnswer(skipAnswers(spec))}>
                {t.card.skip}
              </Button>
            )}
          </div>
        </fieldset>
      )}
    </div>
  );
}

/** True while the employee is mid-message in a text box: a new card must not steal focus from it. */
function isTypingElsewhere(): boolean {
  const el = typeof document !== "undefined" ? document.activeElement : null;
  return (
    (el instanceof HTMLTextAreaElement || el instanceof HTMLInputElement) && !el.disabled && el.value.trim() !== ""
  );
}

const isAllSame = (a: Record<string, unknown>, v: string) => {
  const vals = Object.values(a);
  return vals.length > 0 && vals.every((x) => x === v);
};

/** A small "answered" line with a check mark, used by the cards' read-only views. */
export function AnsweredLine({ children }: { children: ReactNode }) {
  return (
    <p className="flex items-start gap-1.5" dir="auto">
      <Check className="mt-0.5 size-4 shrink-0 text-success" aria-hidden />
      <span className="min-w-0 break-words">{children}</span>
    </p>
  );
}

/** Read-only chips showing chosen values. */
export function ValueChips({ values }: { values: ReactNode[] }) {
  return (
    <ul className="flex flex-wrap gap-1.5">
      {values.map((v, i) => (
        <li key={i} className="rounded-full border bg-background px-2.5 py-0.5 text-xs" dir="auto">
          {v}
        </li>
      ))}
    </ul>
  );
}
