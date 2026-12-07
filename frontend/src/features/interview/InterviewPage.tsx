import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { ArrowLeft, Link2, ListChecks, Lock, Plus } from "lucide-react";
import { toast } from "sonner";
import { INTERVIEW_NAV } from "@/lib/modes";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/primitives";
import { Sheet } from "@/components/ui/overlays";
import { InterviewChat } from "./InterviewChat";
import { interviewClient } from "./interviewClient";
import { LanguageProvider, stringsFor } from "./i18n";
import { LanguageSelector } from "./LanguageSelector";
import { MyInitiatives } from "./MyInitiatives";
import { ProgressHeader } from "./ProgressHeader";
import { ResultView } from "./ResultView";
import { SummaryPanel } from "./SummaryPanel";
import { useInterview } from "./useInterview";

const REFRESH_MS = 5_000; // how often a submitted request is re-read while it waits for a reviewer or its prompts
const SETTLE_MS = 60_000; // after a reopen, how long to keep re-reading until the first new question arrives

/** Submitted, no decision yet: answers can still change until the employee clicks "I confirm". */
const EDITABLE_AFTER_SUBMIT = new Set(["submitted", "idea_submitted", "in_review"]);

export function InterviewPage() {
  const [search, setSearch] = useSearchParams();
  const param = search.get("initiative");
  const iv = useInterview();
  const [starting, setStarting] = useState(false);
  const [summaryOpen, setSummaryOpen] = useState(false);
  // Session 13: everything on this page follows the interview's resolved language (RTL for Hebrew).
  const lang = iv.language;
  const t = stringsFor(lang);
  const dir = lang === "he" ? "rtl" : "ltr";

  // Resume whatever ?initiative= points at (same pattern as ?session= in ChatPage).
  useEffect(() => {
    if (param && param !== iv.id) void iv.resume(param);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [param]);

  // A submitted request waits for a reviewer: re-read it every 5 s and when the tab comes back, so a decision or a
  // question shows up without a reload. The same loop picks up the Copilot prompts while they are being written.
  // When a reviewer reopens the request (deep dive, or an update), say so: the chat comes back with new questions.
  // The server writes the reviewer's message first and the first new question a few seconds later (the model words
  // it), so after a reopen keep re-reading until a newer turn arrives, for up to a minute.
  const [settling, setSettling] = useState<{ turns: number; until: number } | null>(null);
  const recheck = async () => {
    if (await iv.refresh()) {
      toast.info(t.page.reopenedTitle, { description: t.page.reopenedBody });
      setSettling({ turns: -1, until: Date.now() + SETTLE_MS });
    }
  };
  useEffect(() => {
    if (!settling) return;
    if (settling.turns < 0) setSettling({ ...settling, turns: iv.turns.length }); // what the reopen brought
    else if (iv.turns.length > settling.turns || iv.card || iv.done || Date.now() > settling.until) setSettling(null);
  }, [settling, iv.turns.length, iv.card, iv.done]);
  const promptsPending = iv.followUp.copilotPrompts?.status === "pending";
  // An approved Power Platform initiative: the build guide takes a few minutes to write; pick it up when it's done.
  const guidePending = iv.followUp.ppGuide?.status === "pending";
  const waiting =
    !!iv.id &&
    ((iv.done && (!iv.followUp.review || !!iv.followUp.pending || promptsPending || guidePending)) ||
      (!!settling && !iv.busy));
  useEffect(() => {
    if (!waiting) return;
    const timer = window.setInterval(() => void recheck(), REFRESH_MS);
    const onVisible = () => {
      if (document.visibilityState === "visible") void recheck();
    };
    document.addEventListener("visibilitychange", onVisible);
    window.addEventListener("focus", onVisible);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisible);
      window.removeEventListener("focus", onVisible);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [waiting, iv.id]);

  const startNew = async () => {
    setStarting(true);
    const r = await iv.start();
    setStarting(false);
    if (r) setSearch({ initiative: r.initiative_id });
  };

  const open = (id: string) => setSearch({ initiative: id });

  /** "Continue later": the link reopens this request where it left off (?initiative=<id>). */
  const copyLink = async () => {
    if (!iv.id) return;
    const url = new URL(window.location.href);
    url.search = new URLSearchParams({ initiative: iv.id }).toString();
    try {
      await navigator.clipboard.writeText(url.toString());
      toast.success(t.page.linkCopied, { description: t.page.linkCopiedDesc });
    } catch {
      toast.info(t.page.answersSaved, { description: t.page.answersSavedDesc(url.toString()) });
    }
  };
  const back = () => {
    iv.reset();
    setSearch({});
  };

  /** Session 10: the server's one-page PDF (presigned link); the mock, or a failure, falls back to printing. */
  const downloadPdf = async () => {
    if (!iv.id) return;
    try {
      const { url } = await interviewClient.interviewPdf(iv.id);
      if (!url) return window.print();
      const a = document.createElement("a");
      a.href = url;
      a.rel = "noopener";
      a.click();
    } catch (e) {
      toast.error(t.page.pdfFailed, { description: t.page.pdfFailedDesc });
      console.error("interview pdf", e);
      window.print();
    }
  };

  const selector = (
    <LanguageSelector
      mode={iv.languageMode}
      language={lang}
      onChange={(m) => void iv.setLanguage(m)}
      disabled={iv.busy}
      className="flex shrink-0 items-center gap-1.5"
    />
  );

  if (!param && !starting) {
    return (
      <LanguageProvider lang={lang}>
        <div className="h-full overflow-y-auto scrollbar-thin" dir={dir} lang={lang} data-testid="interview-root">
          <div className="mx-auto max-w-3xl space-y-8 px-4 py-8 sm:px-6">
            <header className="space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h1 className="flex items-center gap-2 text-xl font-semibold">
                  <INTERVIEW_NAV.icon className="size-5 text-primary" />
                  {t.page.title}
                </h1>
                {selector}
              </div>
              <p className="text-sm text-muted-foreground">{t.page.intro}</p>
            </header>
            <Button size="lg" className="w-full sm:w-auto" onClick={() => void startNew()}>
              <Plus /> {t.page.startNew}
            </Button>
            <MyInitiatives onOpen={open} onStart={() => void startNew()} />
          </div>
        </div>
      </LanguageProvider>
    );
  }

  // A summary answer can be changed while the request is open, and on the confirmation screen until "I confirm"
  // (no decision yet): the question comes back in the chat.
  const fu = iv.followUp;
  const canEdit = !iv.done || (EDITABLE_AFTER_SUBMIT.has(fu.status ?? "") && !fu.review && !fu.declaredAt);
  const editAnswer = canEdit ? (questionId: string) => void iv.editAnswer(questionId) : undefined;
  return (
    <LanguageProvider lang={lang}>
      <div className="flex h-full min-h-0" dir={dir} lang={lang} data-testid="interview-root">
        <section className="flex min-w-0 flex-1 flex-col">
          <header className="flex h-12 shrink-0 items-center gap-3 border-b px-3 sm:px-4">
            <Button variant="ghost" size="icon-sm" aria-label={t.page.backAria} onClick={back}>
              <ArrowLeft className="rtl:rotate-180" />
            </Button>
            <h1 className="hidden shrink-0 text-sm font-semibold sm:block">{t.page.navLabel}</h1>
            {iv.id && !iv.done && !iv.fatal ? (
              <ProgressHeader progress={iv.progress} />
            ) : (
              <div className="flex-1" />
            )}
            {selector}
            {iv.id && !iv.done && !iv.fatal && (
              <Button
                variant="ghost"
                size="sm"
                onClick={() => void copyLink()}
                aria-label={t.page.continueLaterAria}
              >
                <Link2 /> <span className="hidden sm:inline">{t.page.continueLater}</span>
              </Button>
            )}
            <Button
              variant="outline"
              size="sm"
              className="lg:hidden"
              onClick={() => setSummaryOpen(true)}
              aria-label={t.page.showSummaryAria}
            >
              <ListChecks /> <span className="hidden sm:inline">{t.page.summary}</span>
            </Button>
          </header>
          {iv.fatal ? (
            <div
              className="flex flex-1 flex-col items-center justify-center gap-3 p-6 text-center"
              role="alert"
            >
              <Lock className="size-6 text-muted-foreground" />
              <p className="text-sm font-medium">{iv.fatal}</p>
              <Button variant="outline" onClick={back}>
                {t.page.back}
              </Button>
            </div>
          ) : !iv.turns.length && iv.busy ? (
            <div className="flex flex-1 items-center justify-center">
              <Spinner />
            </div>
          ) : iv.done && iv.result ? (
            <div className="min-h-0 flex-1 overflow-y-auto scrollbar-thin">
              <ResultView
                result={iv.result}
                summary={iv.summary}
                onBack={back}
                review={iv.followUp.review}
                pending={iv.followUp.pending}
                busy={iv.busy}
                onReply={iv.reply}
                declaredAt={iv.followUp.declaredAt}
                onDeclare={iv.declare}
                leftovers={iv.followUp.leftovers}
                onContinue={iv.continueOpen}
                onPdf={downloadPdf}
                copilotPrompts={iv.followUp.copilotPrompts}
                onRewritePrompts={() => void iv.rewritePrompts()}
                ppGuide={iv.followUp.ppGuide}
                onTickStep={(stepId, done) =>
                  void iv.tickStep(stepId, done).then((ok) => ok || toast.error(t.guide.tickFailed))
                }
                onRewriteGuide={() => void iv.rewriteGuide()}
              />
            </div>
          ) : (
            <InterviewChat iv={iv} />
          )}
        </section>
        <aside
          className="hidden w-80 shrink-0 overflow-y-auto border-s bg-card/40 scrollbar-thin lg:block"
          aria-label={t.page.summary}
        >
          <h2 className="border-b px-4 py-3 text-sm font-semibold">{t.page.summary}</h2>
          <SummaryPanel summary={iv.summary} onEdit={editAnswer} editDisabled={iv.busy} />
        </aside>
        {/* The sheet is portaled out of the root: it carries the direction itself and opens from the end side. */}
        <Sheet
          open={summaryOpen}
          onOpenChange={setSummaryOpen}
          side={lang === "he" ? "left" : "right"}
          title={t.page.summary}
        >
          <div dir={dir} lang={lang}>
            <SummaryPanel summary={iv.summary} onEdit={editAnswer} editDisabled={iv.busy} />
          </div>
        </Sheet>
      </div>
    </LanguageProvider>
  );
}
