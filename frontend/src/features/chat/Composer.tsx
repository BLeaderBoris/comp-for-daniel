import { forwardRef, useEffect, useImperativeHandle, useRef, useState } from "react";
import { ArrowUp, FileCode, FileText, LayoutTemplate, Paperclip, X } from "lucide-react";
import type { Attachment } from "@/lib/types";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Kbd, Spinner } from "@/components/ui/primitives";
import { Tooltip } from "@/components/ui/overlays";

const ACCEPT = ".pdf,.docx,.xlsx,.xls,.csv,.txt";
const ACCEPT_DESIGN = ".html,.htm,.pptx,.potx,.docx,.pdf,.png,.jpg,.jpeg,.webp,.svg";

export interface ComposerHandle {
  focus: () => void;
  /** Open the file picker for the UI mockup (page, deck, document, picture, logo). */
  openDesignPicker: () => void;
}

interface ComposerProps {
  draft: string;
  /** Called once an external prefill has been moved into the textarea. */
  onDraftConsumed?: () => void;
  placeholder: string;
  busy: boolean;
  disabled?: boolean;
  disabledReason?: string;
  danger?: boolean;
  onSend: (text: string) => void;
  // attachments (create tab only)
  allowAttach?: boolean;
  attachment?: Attachment | null;
  uploading?: boolean;
  /** asDesign: picked with the "UI mockup" button. */
  onAttach?: (file: File, asDesign?: boolean) => void;
  onRemoveAttachment?: () => void;
  // UI mockup (design reference, create tab only)
  designRef?: Attachment | null;
  onRemoveDesignRef?: () => void;
  onDesignUse?: (use: "starter" | "style") => void;
  /** Paperclip opens this instead of the file picker (the interview's upload card). */
  onAttachClick?: () => void;
  attachTooltip?: string;
  /** Show the "UI mockup" button next to the paperclip (create tab). Default true. */
  designPicker?: boolean;
}

export const Composer = forwardRef<ComposerHandle, ComposerProps>(function Composer(
  {
    draft,
    onDraftConsumed,
    placeholder,
    busy,
    disabled,
    disabledReason,
    danger,
    onSend,
    allowAttach,
    attachment,
    uploading,
    onAttach,
    onRemoveAttachment,
    designRef,
    onRemoveDesignRef,
    onDesignUse,
    onAttachClick,
    attachTooltip = "Attach a document (PDF, DOCX, XLSX, CSV, TXT)",
    designPicker = true,
  },
  ref,
) {
  const [value, setValue] = useState("");
  const taRef = useRef<HTMLTextAreaElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const designRefInput = useRef<HTMLInputElement>(null);

  useImperativeHandle(ref, () => ({
    focus: () => taRef.current?.focus(),
    openDesignPicker: () => designRefInput.current?.click(),
  }));

  // External prefill (project actions, example prompts).
  useEffect(() => {
    if (draft) {
      setValue(draft);
      requestAnimationFrame(() => {
        const ta = taRef.current;
        if (ta) {
          ta.focus();
          ta.setSelectionRange(draft.length, draft.length);
        }
      });
      onDraftConsumed?.();
    }
  }, [draft, onDraftConsumed]);

  // Auto-grow.
  useEffect(() => {
    const ta = taRef.current;
    if (!ta) return;
    ta.style.height = "auto";
    ta.style.height = Math.min(ta.scrollHeight, 240) + "px";
  }, [value]);

  const canSend = !!value.trim() && !busy && !uploading && !disabled;
  const submit = () => {
    if (!canSend) return;
    onSend(value);
    setValue("");
  };

  return (
    <div className="border-t bg-background/80 px-4 pb-4 pt-3 backdrop-blur sm:px-6">
      <div className="mx-auto max-w-3xl">
        <div
          className={cn(
            "rounded-xl border bg-card shadow-sm transition-colors focus-within:border-ring/60 focus-within:ring-2 focus-within:ring-ring/15",
            danger && "focus-within:border-destructive/60 focus-within:ring-destructive/15",
          )}
        >
          {(attachment || designRef || uploading) && (
            <div className="flex flex-wrap items-center gap-2 border-b px-3 py-2">
              {uploading && (
                <span className="inline-flex items-center gap-2 text-xs text-muted-foreground">
                  <Spinner className="size-3.5" /> Uploading…
                </span>
              )}
              {designRef && (
                <span className="inline-flex max-w-full flex-wrap items-center gap-2 rounded-md border border-primary/30 bg-primary/5 py-1 pl-2 pr-1 text-xs">
                  <FileCode className="size-3.5 text-primary" />
                  <span className="truncate font-medium">{designRef.filename}</span>
                  <span className="text-muted-foreground">
                    {designRef.kind === "design_file" ? "Colors, fonts and logo are kept" : "UI mockup"}
                  </span>
                  <span
                    hidden={designRef.kind === "design_file"}
                    role="radiogroup"
                    aria-label="How to use the UI mockup"
                    className={cn("rounded border bg-background p-0.5", designRef.kind === "design_file" ? "hidden" : "inline-flex")}
                  >
                    {(
                      [
                        ["starter", "Start from this page"],
                        ["style", "Style only"],
                      ] as const
                    ).map(([use, label]) => (
                      <button
                        key={use}
                        type="button"
                        role="radio"
                        aria-checked={(designRef.use ?? "starter") === use}
                        onClick={() => onDesignUse?.(use)}
                        className={cn(
                          "rounded px-1.5 py-0.5",
                          (designRef.use ?? "starter") === use
                            ? "bg-primary text-primary-foreground"
                            : "text-muted-foreground hover:text-foreground",
                        )}
                      >
                        {label}
                      </button>
                    ))}
                  </span>
                  <button
                    type="button"
                    onClick={onRemoveDesignRef}
                    className="rounded p-0.5 text-muted-foreground hover:bg-accent hover:text-foreground"
                    aria-label="Remove UI mockup"
                  >
                    <X className="size-3.5" />
                  </button>
                </span>
              )}
              {attachment && (
                <span className="inline-flex max-w-full items-center gap-2 rounded-md border bg-muted/50 py-1 pl-2 pr-1 text-xs">
                  <FileText className="size-3.5 text-primary" />
                  <span className="truncate font-medium">{attachment.filename}</span>
                  <span className="text-muted-foreground">
                    {attachment.pages ? `${attachment.pages} pages · ` : ""}
                    {attachment.chars.toLocaleString()} chars
                    {attachment.truncated ? " · preview" : ""}
                  </span>
                  <button
                    type="button"
                    onClick={onRemoveAttachment}
                    className="rounded p-0.5 text-muted-foreground hover:bg-accent hover:text-foreground"
                    aria-label="Remove attachment"
                  >
                    <X className="size-3.5" />
                  </button>
                </span>
              )}
            </div>
          )}
          <textarea
            ref={taRef}
            value={value}
            onChange={(e) => setValue(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault();
                submit();
              }
            }}
            rows={1}
            dir="auto"
            placeholder={disabled && disabledReason ? disabledReason : placeholder}
            disabled={disabled}
            aria-label="Message"
            className="block max-h-60 w-full resize-none bg-transparent px-4 pt-3 text-sm outline-none placeholder:text-muted-foreground disabled:cursor-not-allowed"
          />
          <div className="flex items-center justify-between gap-2 px-2 pb-2 pt-1">
            <div className="flex items-center gap-1">
              {allowAttach && (
                <>
                  <input
                    ref={fileRef}
                    type="file"
                    accept={ACCEPT}
                    className="hidden"
                    onChange={(e) => {
                      const f = e.target.files?.[0];
                      if (f && onAttach) onAttach(f);
                      e.target.value = "";
                    }}
                  />
                  <Tooltip content={attachTooltip}>
                    <Button
                      variant="ghost"
                      size="icon-sm"
                      onClick={() => (onAttachClick ? onAttachClick() : fileRef.current?.click())}
                      disabled={uploading || busy}
                      aria-label="Attach document"
                    >
                      <Paperclip />
                    </Button>
                  </Tooltip>
                  {designPicker && (
                    <>
                      <input
                        ref={designRefInput}
                        type="file"
                        accept={ACCEPT_DESIGN}
                        className="hidden"
                        data-testid="design-input"
                        onChange={(e) => {
                          const f = e.target.files?.[0];
                          if (f && onAttach) onAttach(f, true);
                          e.target.value = "";
                        }}
                      />
                      <Tooltip content="Upload an HTML page, PowerPoint, brand document, screenshot or logo: the app keeps its colors, fonts, logo and style.">
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={() => designRefInput.current?.click()}
                          disabled={uploading || busy}
                          className="h-7 gap-1.5 px-2 text-xs text-muted-foreground"
                        >
                          <LayoutTemplate />
                          UI mockup
                        </Button>
                      </Tooltip>
                    </>
                  )}
                </>
              )}
            </div>
            <div className="flex items-center gap-2">
              <span className="hidden items-center gap-1 text-[11px] text-muted-foreground sm:flex">
                <Kbd>Enter</Kbd> send · <Kbd>Shift</Kbd>+<Kbd>Enter</Kbd> newline
              </span>
              <Button
                size="icon-sm"
                variant={danger ? "destructive" : "default"}
                onClick={submit}
                disabled={!canSend}
                aria-label="Send message"
                className="rounded-lg"
              >
                {busy ? <Spinner className="size-3.5" /> : <ArrowUp />}
              </Button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
});
