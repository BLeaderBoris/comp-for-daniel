import { Progress } from "@/components/ui/primitives";
import type { TurnResponse } from "./types";

export function ProgressHeader({ progress }: { progress: TurnResponse["progress"] }) {
  const total = progress.answered + progress.remaining;
  const pct = total ? (progress.answered / total) * 100 : 0;
  return (
    <div className="min-w-0 flex-1">
      <p className="truncate text-xs text-muted-foreground" dir="auto" aria-live="polite">
        {progress.label}
      </p>
      <Progress value={pct} className="mt-1 h-1" />
    </div>
  );
}
