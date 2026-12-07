import { useEffect, useRef, type KeyboardEvent } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/primitives";
import { useStrings } from "../i18n";

/** The "Something else" option value, and the answer key suffix for what the employee typed. */
export const OTHER = "other";
export const otherKey = (qid: string) => `${qid}_other`;
export const OTHER_MAX = 500;

/**
 * The text box shown after "Something else" is picked, so the employee says what they mean instead of a bare
 * "other". With `onSend` it has its own Send button (single-choice cards); without it the card's Confirm sends it.
 */
export function OtherText({
  value,
  onChange,
  onSend,
  onCancel,
  busy,
}: {
  value: string;
  onChange: (v: string) => void;
  onSend?: () => void;
  onCancel?: () => void;
  busy?: boolean;
}) {
  const t = useStrings();
  const ref = useRef<HTMLInputElement>(null);
  useEffect(() => ref.current?.focus(), []);
  const ready = value.trim().length > 0;

  const onKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Enter" && onSend && ready && !busy) {
      e.preventDefault();
      onSend();
    } else if (e.key === "Escape" && onCancel) {
      e.preventDefault();
      onCancel();
    }
  };

  return (
    <div className="mt-2 flex min-w-0 items-center gap-2">
      <Input
        ref={ref}
        dir="auto"
        value={value}
        maxLength={OTHER_MAX}
        disabled={busy}
        placeholder={t.answer.otherPlaceholder}
        aria-label={t.answer.otherAria}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={onKeyDown}
        className="min-w-0 flex-1"
      />
      {onSend && (
        <Button type="button" size="sm" disabled={!ready || busy} onClick={onSend}>
          {t.answer.otherSend}
        </Button>
      )}
    </div>
  );
}

/** The answered line for a value list: "Something else" is replaced by what was typed. */
export function withOtherText(labels: string[], values: unknown[], typed: unknown): string[] {
  if (typeof typed !== "string" || !typed.trim()) return labels;
  return labels.map((l, i) => (values[i] === OTHER ? typed.trim() : l));
}
