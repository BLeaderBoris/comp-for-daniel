import { cn } from "@/lib/utils";

/** Chip styling shared by tap-to-answer buttons (same look as ChipGroup). */
export const tapChipClass = cn(
  "inline-flex min-h-9 max-w-full items-center gap-1.5 rounded-full border border-border bg-background px-3 py-1.5 text-sm transition-colors",
  "hover:border-primary/50 hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40",
  "disabled:cursor-not-allowed disabled:opacity-50",
);
