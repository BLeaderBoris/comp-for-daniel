import { useId } from "react";
import { cn } from "@/lib/utils";

export interface SliderProps {
  label: string;
  value: number;
  min: number;
  max: number;
  step?: number;
  onChange: (value: number) => void;
  /** How the value bubble shows the number (default: the number itself). */
  format?: (value: number) => string;
  /** Screen-reader text for the value (default: `format(value)`). */
  valueText?: (value: number) => string;
  disabled?: boolean;
  className?: string;
}

/** A labelled native range input with a value bubble. Keyboard and screen-reader support come from <input type="range">. */
export function Slider({
  label,
  value,
  min,
  max,
  step = 1,
  onChange,
  format = String,
  valueText,
  disabled,
  className,
}: SliderProps) {
  const id = useId();
  const shown = format(value);
  return (
    <div className={cn("space-y-1.5", disabled && "opacity-50", className)}>
      <div className="flex items-baseline justify-between gap-2">
        <label htmlFor={id} className="text-sm" dir="auto">
          {label}
        </label>
        <output
          htmlFor={id}
          className="rounded-md bg-primary/10 px-2 py-0.5 text-sm font-semibold tabular-nums text-primary"
          aria-hidden
        >
          {shown}
        </output>
      </div>
      <input
        id={id}
        type="range"
        min={min}
        max={max}
        step={step}
        value={value}
        disabled={disabled}
        aria-valuetext={valueText ? valueText(value) : shown}
        onChange={(e) => onChange(Number(e.target.value))}
        className="h-2 w-full cursor-pointer appearance-none rounded-full bg-muted accent-primary disabled:cursor-not-allowed [&::-moz-range-thumb]:size-4 [&::-moz-range-thumb]:rounded-full [&::-moz-range-thumb]:border-0 [&::-moz-range-thumb]:bg-primary [&::-webkit-slider-thumb]:size-4 [&::-webkit-slider-thumb]:appearance-none [&::-webkit-slider-thumb]:rounded-full [&::-webkit-slider-thumb]:bg-primary [&::-webkit-slider-thumb]:shadow"
      />
    </div>
  );
}
