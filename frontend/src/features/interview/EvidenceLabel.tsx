import { Paperclip } from "lucide-react";

/** Where an unconfirmed answer came from, e.g. "From your deck, slide 3" (session 09 uploads). */
export function EvidenceLabel({ text }: { text: string }) {
  return (
    <div
      className="mt-0.5 flex items-center gap-1 text-xs text-muted-foreground"
      dir="auto"
      data-testid="evidence"
    >
      <Paperclip className="size-3 shrink-0" aria-hidden />
      <span className="min-w-0 break-words">{text}</span>
    </div>
  );
}
