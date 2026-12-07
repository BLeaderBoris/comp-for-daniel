import { useEffect, useRef, useState } from "react";
import { AlertTriangle, Bot, Check, Keyboard, Lightbulb, RefreshCw, Send } from "lucide-react";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import * as AlertDialogPrimitive from "@radix-ui/react-alert-dialog";
import { Composer, type ComposerHandle } from "@/features/chat/Composer";
import { Markdown } from "@/features/chat/Markdown";
import { ThinkingRow } from "@/features/chat/MessageList";
import { CardHost } from "./CardHost";
import { useLang, useStrings } from "./i18n";
import { interviewClient, type InterviewApi } from "./interviewClient";
import { PiiWarningDialog } from "./PiiWarningDialog";
import { UploadPanel } from "./UploadPanel";
import type { Interview } from "./useInterview";
import type { Turn } from "./types";

function Avatar() {
  return (
    <div className="mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-md border bg-card text-primary shadow-sm">
      <Bot className="size-4" />
    </div>
  );
}

function TurnRow({ t, busy }: { t: Turn; busy: boolean }) {
  if (t.role === "user") {
    return (
      <div className="flex flex-col items-end gap-1 animate-fade-in">
        <div
          dir="auto"
          className={cn(
            "max-w-[85%] whitespace-pre-wrap break-words rounded-2xl rounded-ee-md bg-primary px-4 py-2.5 text-sm text-primary-foreground shadow-sm",
            t.error && "opacity-70",
          )}
        >
          {t.text}
        </div>
      </div>
    );
  }
  if (t.role === "card") {
    return (
      <div className="ms-10 animate-fade-in" data-testid="answered-card">
        {t.card && t.answers ? (
          <CardHost spec={t.card} answered={t.answers} busy={busy} onAnswer={() => {}} />
        ) : (
          // Resumed from the server: the card it answered (if known) and a one-line answer text.
          <div className="rounded-lg border bg-muted/30 px-4 py-3 text-sm">
            {t.card && (
              <div className="font-medium" dir="auto">
                {t.card.title}
              </div>
            )}
            <div className={cn("flex items-center gap-1.5", t.card && "mt-1")} dir="auto">
              <Check className="size-4 shrink-0 text-emerald-600" />
              <span className="min-w-0 break-words">{t.text}</span>
            </div>
          </div>
        )}
      </div>
    );
  }
  return (
    <div className="flex gap-3 animate-fade-in">
      <Avatar />
      <div dir="auto" data-testid="agent-message" className="min-w-0 flex-1">
        <Markdown text={t.text} />
      </div>
    </div>
  );
}

/** Transcript + live card + composer. The card renders under the last agent message. */
export function InterviewChat({ iv, client = interviewClient }: { iv: Interview; client?: InterviewApi }) {
  const scrollRef = useRef<HTMLDivElement>(null);
  const endRef = useRef<HTMLDivElement>(null);
  const composerRef = useRef<ComposerHandle>(null);
  const t = useStrings().chat;

  useEffect(() => {
    composerRef.current?.focus();
  }, [iv.id]);

  // Follow the bottom unless the user scrolled up. Whether they did is recorded on scroll, before new content
  // arrives: measured afterwards, a tall new card would look like "scrolled up". Sending or answering re-attaches.
  const stick = useRef(true);
  const onScroll = () => {
    const el = scrollRef.current;
    if (el) stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 240;
  };
  useEffect(() => {
    if (iv.busy) stick.current = true;
  }, [iv.busy]);
  useEffect(() => {
    if (stick.current) endRef.current?.scrollIntoView({ block: "end" });
  }, [iv.turns, iv.card, iv.busy]);

  const [confirmSubmit, setConfirmSubmit] = useState(false);
  // Tapping a sample idea puts it in the composer to edit; it is never sent on its own.
  const [draft, setDraft] = useState("");
  const showExamples = !iv.done && iv.examples.length > 0 && !iv.turns.some((x) => x.role === "user");
  // Session 09: the upload card, opened from the paperclip (and again after "Upload an anonymized copy").
  const [showUpload, setShowUpload] = useState(false);
  const onFile = async (file: File) => {
    const r = await iv.upload(file);
    if (r) setShowUpload(false);
  };
  const last = iv.turns.at(-1);
  // The agent asked something that has no card (a name, a vendor, a number): point at the composer.
  const typeHere = !!iv.id && !iv.done && !iv.busy && !iv.card && !showExamples && last?.role === "agent";
  useEffect(() => {
    if (typeHere) composerRef.current?.focus();
  }, [typeHere, iv.turns.length]);
  // "I'm done" shows near the end (two or fewer questions left), even while a card is open.
  const canSubmit = !!iv.id && !iv.done && iv.progress.answered > 0 && iv.progress.remaining <= 2;
  const open = iv.progress.remaining;
  const onSubmit = () => (open > 0 ? setConfirmSubmit(true) : void iv.submit());

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div ref={scrollRef} onScroll={onScroll} className="min-h-0 flex-1 overflow-y-auto scrollbar-thin">
        <div
          className="mx-auto flex max-w-3xl flex-col gap-5 px-4 py-6 sm:px-6"
          data-testid="interview-transcript"
        >
          {iv.phase && !iv.done && (
            <div className="flex justify-center" data-testid="phase-badge">
              <span className="rounded-full border bg-muted/40 px-3 py-0.5 text-xs text-muted-foreground">
                {iv.phase === 1 ? t.phase1 : t.phase2}
              </span>
            </div>
          )}
          {iv.turns.map((t, i) => (
            <TurnRow key={i} t={t} busy={iv.busy} />
          ))}

          {showExamples && (
            <div className="ms-10 space-y-2" data-testid="examples">
              <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
                <Lightbulb className="size-3.5" /> {t.examplesTitle}
              </p>
              <div className="flex flex-col gap-2">
                {iv.examples.map((ex) => (
                  <button
                    key={ex}
                    type="button"
                    dir="auto"
                    className="rounded-lg border bg-card px-3 py-2 text-start text-sm shadow-sm transition-colors hover:bg-muted/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                    onClick={() => {
                      setDraft(ex);
                      composerRef.current?.focus();
                    }}
                  >
                    {ex}
                  </button>
                ))}
              </div>
            </div>
          )}

          {iv.error && last?.error && !iv.busy && (
            <div className="ms-10 flex items-center gap-2 text-sm text-destructive">
              <AlertTriangle className="size-4" />
              {t.didntGoThrough}
              <Button size="sm" variant="outline" onClick={() => void iv.retry()}>
                <RefreshCw /> {t.retry}
              </Button>
            </div>
          )}

          {showUpload && iv.id && !iv.done && (
            <div className="ms-10">
              <UploadPanel
                initiativeId={iv.id}
                client={client}
                busy={iv.busy}
                onFile={(f) => void onFile(f)}
                onClose={() => setShowUpload(false)}
              />
            </div>
          )}

          {typeHere && (
            <button
              type="button"
              className="ms-10 flex w-fit items-center gap-1.5 rounded-full border border-dashed px-3 py-1 text-xs text-muted-foreground hover:bg-muted/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              data-testid="type-answer-hint"
              onClick={() => composerRef.current?.focus()}
            >
              <Keyboard className="size-3.5" /> {t.typeAnswer}
            </button>
          )}

          {iv.card && (
            <div className="ms-10">
              <CardHost
                key={iv.card.card_id}
                spec={iv.card}
                busy={iv.busy}
                onAnswer={(a) => void iv.answerCard(a)}
              />
            </div>
          )}

          {canSubmit && !iv.busy && (
            <div className="ms-10">
              <Button variant={iv.card ? "outline" : "default"} onClick={onSubmit}>
                <Send className="rtl:-scale-x-100" /> {t.submit}
              </Button>
            </div>
          )}

          {iv.busy && <ThinkingRow label={iv.uploading ? t.reading(iv.uploading) : t.thinking} />}
          <div ref={endRef} />
        </div>
      </div>
      <div className="mx-auto w-full max-w-3xl">
        <Composer
          ref={composerRef}
          draft={draft}
          onDraftConsumed={() => setDraft("")}
          placeholder={iv.card ? t.placeholderCard : showExamples ? t.placeholderIdea : t.placeholder}
          busy={iv.busy}
          disabled={!iv.id}
          onSend={(text) => void iv.send(text)}
          allowAttach={!!iv.id && !iv.done}
          designPicker={false}
          uploading={!!iv.uploading}
          onAttachClick={() => setShowUpload((v) => !v)}
          attachTooltip={t.attachTooltip}
        />
      </div>
      <PiiWarningDialog
        warning={iv.piiWarning}
        busy={iv.busy}
        onContinue={() => void iv.resolveUpload("continue")}
        onReplace={() => {
          void iv.resolveUpload("discard");
          setShowUpload(true);
        }}
      />
      <SubmitDialog open={confirmSubmit} onOpenChange={setConfirmSubmit} openCount={open} onConfirm={() => void iv.submit()} />
    </div>
  );
}

/**
 * "Submit with open questions?" Like the shared ConfirmDialog, but portaled content carries the page's
 * direction and language, and Cancel is translated (session 13).
 */
function SubmitDialog({
  open,
  onOpenChange,
  openCount,
  onConfirm,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
  openCount: number;
  onConfirm: () => void;
}) {
  const lang = useLang();
  const t = useStrings();
  return (
    <AlertDialogPrimitive.Root open={open} onOpenChange={onOpenChange}>
      <AlertDialogPrimitive.Portal>
        <AlertDialogPrimitive.Overlay className="fixed inset-0 z-50 bg-black/40 animate-fade-in" />
        <AlertDialogPrimitive.Content
          dir={lang === "he" ? "rtl" : "ltr"}
          lang={lang}
          className="fixed left-1/2 top-1/2 z-50 w-[calc(100%-2rem)] max-w-md -translate-x-1/2 -translate-y-1/2 rounded-lg border bg-background p-6 shadow-xl animate-fade-in focus:outline-none"
        >
          <AlertDialogPrimitive.Title className="text-base font-semibold">
            {t.chat.submitTitle}
          </AlertDialogPrimitive.Title>
          <AlertDialogPrimitive.Description className="mt-2 text-sm text-muted-foreground">
            {t.chat.submitDesc(openCount)}
          </AlertDialogPrimitive.Description>
          <div className="mt-6 flex justify-end gap-2">
            <AlertDialogPrimitive.Cancel asChild>
              <Button variant="outline">{t.card.cancel}</Button>
            </AlertDialogPrimitive.Cancel>
            <AlertDialogPrimitive.Action asChild>
              <Button onClick={onConfirm}>{t.chat.submitConfirm}</Button>
            </AlertDialogPrimitive.Action>
          </div>
        </AlertDialogPrimitive.Content>
      </AlertDialogPrimitive.Portal>
    </AlertDialogPrimitive.Root>
  );
}
