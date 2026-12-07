import { useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { Check } from "lucide-react";
import { cn } from "@/lib/utils";

export interface ChipOption {
  value: string;
  label: ReactNode;
  icon?: ReactNode;
  disabled?: boolean;
}

type Single = { multiple?: false; value: string | null; onChange: (value: string) => void };
type Multi = { multiple: true; value: string[]; onChange: (value: string[]) => void };

export type ChipGroupProps = (Single | Multi) & {
  options: ChipOption[];
  /** Accessible name of the group. */
  label: string;
  disabled?: boolean;
  className?: string;
};

/**
 * Toggle chips. Single = radiogroup (role="radio"), multiple = group of role="checkbox".
 * Keyboard: Arrow keys / Home / End move focus (roving tabindex), Space / Enter toggles.
 */
export function ChipGroup(props: ChipGroupProps) {
  const { options, label, disabled, className } = props;
  const refs = useRef<(HTMLButtonElement | null)[]>([]);
  const isOn = (v: string) => (props.multiple ? props.value.includes(v) : props.value === v);
  const firstOn = options.findIndex((o) => isOn(o.value));
  const [focusIdx, setFocusIdx] = useState(Math.max(0, firstOn));

  const toggle = (v: string) => {
    if (props.multiple) {
      const next = props.value.includes(v) ? props.value.filter((x) => x !== v) : [...props.value, v];
      props.onChange(next);
    } else {
      props.onChange(v);
    }
  };

  const move = (from: number, delta: number) => {
    const n = options.length;
    for (let step = 1; step <= n; step++) {
      const i = (from + delta * step + n * step) % n;
      if (!options[i].disabled) return i;
    }
    return from;
  };

  const onKeyDown = (e: KeyboardEvent<HTMLButtonElement>, i: number) => {
    const rtl = getComputedStyle(e.currentTarget).direction === "rtl";
    let next: number | null = null;
    if (e.key === "ArrowRight") next = move(i, rtl ? -1 : 1);
    else if (e.key === "ArrowLeft") next = move(i, rtl ? 1 : -1);
    else if (e.key === "ArrowDown") next = move(i, 1);
    else if (e.key === "ArrowUp") next = move(i, -1);
    else if (e.key === "Home") next = move(-1, 1);
    else if (e.key === "End") next = move(options.length, -1);
    if (next === null) return;
    e.preventDefault();
    setFocusIdx(next);
    refs.current[next]?.focus();
    // Radio groups select on arrow (WAI-ARIA); checkbox groups only move focus.
    if (!props.multiple && !disabled) props.onChange(options[next].value);
  };

  return (
    <div
      role={props.multiple ? "group" : "radiogroup"}
      aria-label={label}
      aria-disabled={disabled || undefined}
      className={cn("flex flex-wrap gap-2", className)}
    >
      {options.map((o, i) => {
        const on = isOn(o.value);
        return (
          <button
            key={o.value}
            ref={(el) => {
              refs.current[i] = el;
            }}
            type="button"
            role={props.multiple ? "checkbox" : "radio"}
            aria-checked={on}
            tabIndex={i === focusIdx ? 0 : -1}
            disabled={disabled || o.disabled}
            onFocus={() => setFocusIdx(i)}
            onClick={() => toggle(o.value)}
            onKeyDown={(e) => onKeyDown(e, i)}
            className={cn(
              "inline-flex min-h-9 items-center gap-1.5 rounded-full border px-3 py-1.5 text-sm transition-colors",
              "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40 disabled:cursor-not-allowed disabled:opacity-50",
              on
                ? "border-primary bg-primary text-primary-foreground"
                : "border-border bg-background hover:bg-muted",
            )}
          >
            {on && props.multiple ? <Check className="size-3.5 shrink-0" /> : o.icon}
            <span dir="auto">{o.label}</span>
          </button>
        );
      })}
    </div>
  );
}
