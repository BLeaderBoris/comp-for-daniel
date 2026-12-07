import { useEffect, useRef, useState } from "react";
import { AlertTriangle, Bot, ChevronRight, Paperclip, ShieldCheck, Wrench } from "lucide-react";
import type { ChatMessage, TraceItem } from "@/lib/types";
import { cn } from "@/lib/utils";
import { isRtlText } from "@/lib/rtl";
import { Button } from "@/components/ui/button";
import { Badge, Skeleton } from "@/components/ui/primitives";
import { Markdown } from "./Markdown";

function ToolTrace({ tools }: { tools: TraceItem[] }) {
  const [open, setOpen] = useState(false);
  const errors = tools.filter((t) => t.status === "error").length;
  return (
    <div className="ml-10">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        className="inline-flex items-center gap-1.5 rounded-md px-1.5 py-1 text-xs text-muted-foreground hover:bg-accent hover:text-foreground"
      >
        <ChevronRight className={cn("size-3.5 transition-transform", open && "rotate-90")} />
        <Wrench className="size-3.5" />
        {tools.length} tool call{tools.length !== 1 ? "s" : ""}
        {errors > 0 && <Badge variant="destructive">{errors} failed</Badge>}
      </button>
      {open && (
        <ul className="mt-1 flex flex-wrap gap-1.5 pl-6 animate-fade-in">
          {tools.map((t, i) => (
            <li
              key={i}
              className={cn(
                "rounded border px-1.5 py-0.5 font-mono text-[11px]",
                t.status === "error"
                  ? "border-destructive/30 bg-destructive/5 text-destructive"
                  : "bg-muted/50 text-muted-foreground",
              )}
            >
              {t.tool}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Avatar() {
  return (
    <div className="mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-md border bg-card text-primary shadow-sm">
      <Bot className="size-4" />
    </div>
  );
}

/** Under a failed build: what it created was kept, so it can be repaired. */
function FailureDetails({ onVerify }: { onVerify?: () => void }) {
  return (
    <div className="mt-2 space-y-2 pl-6 text-sm text-foreground">
      <p className="text-muted-foreground">
        Everything the build created was kept. Verify &amp; fix tests the project and proposes fixes; you can
        also change it in the Update tab.
      </p>
      {onVerify && (
        <Button size="sm" onClick={onVerify}>
          <ShieldCheck /> Verify &amp; fix
        </Button>
      )}
    </div>
  );
}

function MessageRow({ m, rtl, onVerify }: { m: ChatMessage; rtl?: boolean; onVerify?: () => void }) {
  if (m.role === "trace") return <ToolTrace tools={m.tools} />;
  if (m.role === "user") {
    return (
      <div className="flex flex-col items-end gap-1 animate-fade-in">
        {m.attachment && (
          <span className="inline-flex items-center gap-1 rounded-md border bg-card px-2 py-1 text-xs text-muted-foreground">
            <Paperclip className="size-3" />
            {m.attachment}
          </span>
        )}
        <div dir="auto" className="max-w-[85%] whitespace-pre-wrap break-words rounded-2xl rounded-br-md bg-primary px-4 py-2.5 text-sm text-primary-foreground shadow-sm">
          {m.text}
        </div>
      </div>
    );
  }
  return (
    <div className="flex gap-3 animate-fade-in">
      <Avatar />
      <div
        dir={rtl ? "rtl" : "ltr"}
        data-testid="bot-content"
        className={cn(
          "min-w-0 flex-1",
          m.tone === "error" && "rounded-md border border-destructive/30 bg-destructive/5 px-3 py-2",
        )}
      >
        {m.tone === "error" ? (
          <>
            <div className="flex items-start gap-2 text-sm text-destructive">
              <AlertTriangle className="mt-0.5 size-4 shrink-0" />
              <span className="break-words">{m.text}</span>
            </div>
            {m.buildFailed && <FailureDetails onVerify={onVerify} />}
          </>
        ) : (
          <Markdown text={m.text} />
        )}
      </div>
    </div>
  );
}

export function ThinkingRow({ label }: { label: string }) {
  return (
    <div className="flex items-center gap-3 animate-fade-in" role="status" aria-live="polite">
      <Avatar />
      <div className="flex items-center gap-2 text-sm text-muted-foreground">
        <span className="flex gap-1">
          {[0, 1, 2].map((i) => (
            <span
              key={i}
              className="size-1.5 rounded-full bg-current animate-pulse-dot"
              style={{ animationDelay: `${i * 0.15}s` }}
            />
          ))}
        </span>
        {label || "Agent is thinking…"}
      </div>
    </div>
  );
}

/** A bot reply is RTL when the user's preceding message is Hebrew (or the reply itself is). */
function withDirection(messages: ChatMessage[]) {
  let userRtl = false;
  return messages.map((m) => {
    if (m.role === "user") userRtl = isRtlText(m.text);
    const rtl = m.role === "bot" && (userRtl || isRtlText(m.text));
    return { m, rtl };
  });
}

export function MessageList({
  messages,
  loading,
  footer,
  onVerify,
}: {
  messages: ChatMessage[];
  loading?: boolean;
  footer?: React.ReactNode;
  /** Run Verify & fix (offered under a failed build). */
  onVerify?: () => void;
}) {
  const endRef = useRef<HTMLDivElement>(null);
  const containerRef = useRef<HTMLDivElement>(null);

  // Stick to the bottom unless the user scrolled up to read.
  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const nearBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 240;
    if (nearBottom) endRef.current?.scrollIntoView({ block: "end" });
  }, [messages, footer]);

  return (
    <div ref={containerRef} className="min-h-0 flex-1 overflow-y-auto scrollbar-thin">
      <div className="mx-auto flex max-w-3xl flex-col gap-5 px-4 py-6 sm:px-6">
        {loading
          ? [0, 1, 2].map((i) => (
              <div key={i} className={cn("flex gap-3", i % 2 === 0 && "justify-end")}>
                <Skeleton className={cn("h-12", i % 2 === 0 ? "w-1/2 rounded-2xl" : "w-3/4")} />
              </div>
            ))
          : withDirection(messages).map(({ m, rtl }) => (
              <MessageRow key={m.id} m={m} rtl={rtl} onVerify={onVerify} />
            ))}
        {footer}
        <div ref={endRef} />
      </div>
    </div>
  );
}
