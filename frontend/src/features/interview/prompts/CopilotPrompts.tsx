import { useRef, useState, type RefObject } from "react";
import { Bot, Check, ChevronDown, Copy, ExternalLink, RefreshCw, Sparkles } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Card, Spinner } from "@/components/ui/primitives";
import { useStrings } from "../i18n";
import type { CopilotPrompt, CopilotPrompts } from "./types";

/** Copy with the Clipboard API; without it (http, old browsers, denied) select the text for Ctrl+C. */
function CopyButton({ text, target }: { text: string; target: RefObject<HTMLTextAreaElement | null> }) {
  const t = useStrings().prompts;
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      if (!navigator.clipboard?.writeText) throw new Error("no clipboard");
      await navigator.clipboard.writeText(text);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2_000);
    } catch {
      target.current?.focus();
      target.current?.select();
      toast.info(t.copyFallback);
    }
  };
  return (
    <Button variant="outline" size="sm" className="h-7 shrink-0 px-2 text-xs print:hidden" onClick={() => void copy()}>
      {copied ? <Check /> : <Copy />} {copied ? t.copied : t.copy}
    </Button>
  );
}

/** One prompt: title, where to paste it, read-only text and a copy button. Folds (reviewer) or starts open. */
function PromptBlock({ p, collapsed }: { p: CopilotPrompt; collapsed?: boolean }) {
  const t = useStrings().prompts;
  const ref = useRef<HTMLTextAreaElement>(null);
  const rows = Math.min(14, Math.max(3, p.text.split("\n").length + 1));
  return (
    <details className="group rounded-md border bg-muted/30" open={!collapsed} data-testid="copilot-prompt">
      <summary className="flex cursor-pointer list-none items-center gap-2 px-3 py-2 [&::-webkit-details-marker]:hidden">
        <ChevronDown className="size-3.5 shrink-0 -rotate-90 text-muted-foreground transition-transform group-open:rotate-0 rtl:rotate-90 rtl:group-open:rotate-0" />
        <Sparkles className="size-3.5 shrink-0 text-primary" />
        <span className="min-w-0 flex-1">
          <span className="block text-xs font-medium" dir="auto">
            {p.title}
          </span>
          {p.where && (
            <span className="block text-[11px] text-muted-foreground" dir="auto">
              {t.pasteHere(p.where)}
            </span>
          )}
        </span>
      </summary>
      <div className="space-y-1.5 px-3 pb-3">
        <div className="flex justify-end">
          <CopyButton text={p.text} target={ref} />
        </div>
        <textarea
          ref={ref}
          readOnly
          dir="auto"
          rows={rows}
          aria-label={t.promptAria(p.title)}
          className="w-full resize-y rounded-md border bg-background px-2.5 py-2 font-mono text-xs leading-relaxed focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          value={p.text}
        />
      </div>
    </details>
  );
}

export type CopilotPromptsViewProps = {
  prompts: CopilotPrompts;
  /** Reviewers: prompts folded, no rewrite. */
  collapsed?: boolean;
  /** "Try again" / "Rewrite prompts" (the owner only). */
  onRewrite?: () => void;
  busy?: boolean;
};

/** The option, its links, the prompts and their state. Pure: the employee card and the reviewer's Platform tab
 * both render it. */
export function CopilotPromptsView({ prompts: p, collapsed, onRewrite, busy }: CopilotPromptsViewProps) {
  const t = useStrings().prompts;
  return (
    <div className="space-y-3" data-testid="copilot-prompts-view">
      {(p.option?.label || p.links.length > 0) && (
        <div className="space-y-1">
          {p.option?.label && (
            <p className="text-sm font-medium" dir="auto" data-testid="copilot-option">
              {p.option.label}
            </p>
          )}
          {p.links.length > 0 && (
            <ul className="flex flex-wrap gap-x-3 gap-y-1 text-xs">
              {p.links.map((l) => (
                <li key={l.url}>
                  <a
                    href={l.url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1 text-primary underline-offset-2 hover:underline"
                    dir="auto"
                  >
                    {l.label}
                    <ExternalLink className="size-3 shrink-0" aria-hidden />
                  </a>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      {p.status === "pending" ? (
        <p className="flex items-center gap-2 text-xs text-muted-foreground" role="status" data-testid="prompts-pending">
          <Spinner /> {t.writing}
        </p>
      ) : p.status === "failed" || p.status === "unavailable" ? (
        <div
          className="flex flex-wrap items-center gap-2 rounded-md border border-warning/40 bg-warning/5 px-3 py-2 text-xs"
          data-testid="prompts-error"
        >
          <span className="min-w-0 flex-1" dir="auto">
            {p.error || (p.status === "failed" ? t.failed : t.unavailable)}
          </span>
          {onRewrite && (
            <Button variant="outline" size="sm" className="h-7 px-2 text-xs" disabled={busy} onClick={onRewrite}>
              <RefreshCw /> {t.tryAgain}
            </Button>
          )}
        </div>
      ) : (
        <>
          {p.items.length > 0 && (
            <div className="space-y-1.5">
              {p.items.map((it) => (
                <PromptBlock key={it.id} p={it} collapsed={collapsed} />
              ))}
            </div>
          )}
          {onRewrite && (
            <div className="flex justify-end">
              <Button variant="ghost" size="sm" className="h-7 px-2 text-xs print:hidden" disabled={busy} onClick={onRewrite}>
                <RefreshCw /> {t.rewrite}
              </Button>
            </div>
          )}
        </>
      )}
    </div>
  );
}

/** The employee's "Your Copilot prompts" card on the result screen. */
export function CopilotPromptsCard({
  prompts,
  onRewrite,
  busy,
}: {
  prompts: CopilotPrompts;
  onRewrite?: () => void;
  busy?: boolean;
}) {
  const t = useStrings().prompts;
  return (
    <Card className="p-4 text-sm" data-testid="copilot-prompts">
      <h3 className="mb-1 flex items-center gap-2 font-medium">
        <Bot className="size-4 shrink-0 text-primary" />
        {t.title}
      </h3>
      <p className="mb-3 text-xs text-muted-foreground">{t.intro}</p>
      <CopilotPromptsView prompts={prompts} onRewrite={onRewrite} busy={busy} />
    </Card>
  );
}
