import { useState, type ReactNode } from "react";
import {
  CheckCircle2,
  ClipboardCheck,
  ListChecks,
  Clock,
  Download,
  Gavel,
  ListTodo,
  MessageCircleQuestion,
  Rocket,
  Send,
  XCircle,
} from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/primitives";
import { CopilotPromptsCard } from "./prompts/CopilotPrompts";
import type { CopilotPrompts } from "./prompts/types";
import { PowerPlatformGuideCard } from "./ppguide/PowerPlatformGuide";
import type { PpGuide } from "./ppguide/types";
import { openItemText, tierHeadline, whenText } from "./resultText";
import { useLang, useStrings } from "./i18n";
import type { InterviewResult, PendingQuestion, ReviewDecision, SummarySection } from "./types";

/** The statuses that mean "approved" (`pilot` = approved and being built). */
const APPROVED = new Set(["approved", "conditional", "pilot", "pilot_approved"]);

/** The reviewer's decision, shown above the result once there is one. */
function DecisionCard({ review }: { review: ReviewDecision }) {
  const t = useStrings().result;
  const ok = APPROVED.has(review.status);
  return (
    <Card
      className={`p-4 text-sm break-inside-avoid ${ok ? "border-emerald-500/40 bg-emerald-500/5" : "border-amber-500/40 bg-amber-500/5"}`}
      data-testid="decision"
    >
      <h3 className="mb-1 flex items-center gap-2 font-medium">
        <Gavel className="size-4 shrink-0 text-primary" />
        {t.decision[review.status] ?? review.status}
        {review.by && <span className="font-normal text-muted-foreground">· {review.by}</span>}
      </h3>
      {review.conditions.length > 0 && (
        <ul className="mt-2 list-disc space-y-1 ps-5">
          {review.conditions.map((c, i) => (
            <li key={i} dir="auto">
              {c}
            </li>
          ))}
        </ul>
      )}
      {review.note && (
        <p className="mt-2 text-muted-foreground" dir="auto">
          {review.note}
        </p>
      )}
    </Card>
  );
}

/** A reviewer asked something: show it with a reply box. */
function QuestionCard({
  pending,
  busy,
  onReply,
}: {
  pending: PendingQuestion;
  busy?: boolean;
  onReply?: (text: string) => Promise<unknown>;
}) {
  const [text, setText] = useState("");
  const t = useStrings().result;
  const send = async () => {
    if (!onReply || !text.trim()) return;
    const r = await onReply(text);
    if (r) {
      setText("");
      toast.success(t.sent, { description: t.sentDesc });
    }
  };
  return (
    <Card className="border-primary/50 p-4 text-sm print:hidden" data-testid="reviewer-question">
      <h3 className="mb-2 flex items-center gap-2 font-medium">
        <MessageCircleQuestion className="size-4 shrink-0 text-primary" />
        {pending.by ? t.questionBy(pending.by) : t.questionReviewer}
      </h3>
      <p className="mb-3" dir="auto">
        {pending.text}
      </p>
      {onReply && (
        <div className="flex flex-col gap-2 sm:flex-row sm:items-end">
          <textarea
            className="min-h-[72px] w-full flex-1 rounded-md border bg-background px-3 py-2 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            dir="auto"
            aria-label={t.answerAria}
            placeholder={t.typeAnswer}
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
          <Button onClick={() => void send()} disabled={busy || !text.trim()}>
            <Send className="rtl:-scale-x-100" /> {t.send}
          </Button>
        </div>
      )}
    </Card>
  );
}

/** Market scan (Nov 2026): the one-tap declaration. Once confirmed it stays as a short line (and prints). */
function DeclarationCard({
  declaredAt,
  busy,
  onDeclare,
}: {
  declaredAt: string | null;
  busy?: boolean;
  onDeclare?: () => Promise<unknown>;
}) {
  const t = useStrings().result;
  if (declaredAt) {
    return (
      <p className="flex items-center gap-2 text-sm text-muted-foreground" data-testid="declaration-done">
        <ClipboardCheck className="size-4 shrink-0 text-emerald-600" />
        {t.declarationDone}
      </p>
    );
  }
  if (!onDeclare) return null;
  return (
    <Card className="border-primary/50 p-4 text-sm print:hidden" data-testid="declaration">
      <h3 className="mb-2 flex items-center gap-2 font-medium">
        <ClipboardCheck className="size-4 shrink-0 text-primary" />
        {t.declarationTitle}
      </h3>
      <ul className="mb-3 list-disc space-y-1 ps-5">
        {t.declarationItems.map((item) => (
          <li key={item}>{item}</li>
        ))}
      </ul>
      <p className="mb-3 text-xs text-muted-foreground" data-testid="declaration-edit-hint">
        {t.declarationEditHint}
      </p>
      <Button onClick={() => void onDeclare()} disabled={busy}>
        {t.declarationConfirm}
      </Button>
    </Card>
  );
}

/** Nov 2026: questions handed to the review when the interview stopped; "Continue" answers them in the chat. */
function LeftoversCard({ n, busy, onContinue }: { n: number; busy?: boolean; onContinue: () => Promise<unknown> }) {
  const t = useStrings().result;
  return (
    <Card className="border-primary/50 p-4 text-sm print:hidden" data-testid="leftovers">
      <h3 className="mb-1 flex items-center gap-2 font-medium">
        <ListChecks className="size-4 shrink-0 text-primary" />
        {t.leftoversTitle(n)}
      </h3>
      <p className="mb-3 text-muted-foreground">{t.leftoversText}</p>
      <Button onClick={() => void onContinue()} disabled={busy}>
        {t.leftoversContinue}
      </Button>
    </Card>
  );
}

/** Copilot ideas: the ready-to-paste prompts (no deep dive). */
type PromptsProps = { prompts: CopilotPrompts | null; onRewrite?: () => void; busy?: boolean };

function PromptsSlot({ p }: { p: PromptsProps }) {
  if (!p.prompts) return null;
  return <CopilotPromptsCard prompts={p.prompts} onRewrite={p.onRewrite} busy={p.busy} />;
}

/** Approved Power Platform initiatives: the build checklist the employee ticks off. */
type GuideProps = { guide: PpGuide | null; onTick?: (stepId: string, done: boolean) => void; onRewrite?: () => void };

function GuideSlot({ g, busy }: { g: GuideProps; busy?: boolean }) {
  if (!g.guide) return null;
  return <PowerPlatformGuideCard guide={g.guide} onTick={g.onTick} onRewrite={g.onRewrite} busy={busy} />;
}

/** Phase 1 done: the idea is with the manager. No tier, no SLA: just what happens next. */
function IdeaSentView({
  result,
  onBack,
  review,
  pending,
  busy,
  onReply,
  declaredAt = null,
  onDeclare,
  prompts,
  guide,
}: {
  result: InterviewResult;
  onBack: () => void;
  review: ReviewDecision | null;
  pending: PendingQuestion | null;
  busy?: boolean;
  onReply?: (text: string) => Promise<unknown>;
  declaredAt?: string | null;
  onDeclare?: () => Promise<unknown>;
  prompts: PromptsProps;
  guide: GuideProps;
}) {
  const t = useStrings().result;
  const topics = result.deep_dive ?? [];
  // An idea can be decided without a deep dive (always for Copilot): then show the decision, not "will read it".
  const decided = !!review;
  const approved = !!review && APPROVED.has(review.status);
  const copilot = !!prompts.prompts;
  return (
    <div className="mx-auto max-w-2xl space-y-4 px-4 py-6" data-testid="idea-sent">
      <header className="space-y-1">
        <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
          {decided ? t.ideaReviewed : t.ideaSent}
        </p>
        {!decided && (
          <>
            <h2 className="flex items-start gap-2 text-lg font-semibold" dir="auto">
              <Send className="mt-1 size-5 shrink-0 text-primary rtl:-scale-x-100" />
              {t.ideaHeadline(result.idea_reviewer || t.someone)}
            </h2>
            <p className="ps-7 text-sm text-muted-foreground">{copilot ? t.ideaNextCopilot : t.ideaNext}</p>
          </>
        )}
      </header>
      {pending && <QuestionCard pending={pending} busy={busy} onReply={onReply} />}
      {review && <DecisionCard review={review} />}
      {/* A reviewer can decide only after this confirmation, so it is asked as soon as the idea is sent. */}
      {(!decided || approved) && <DeclarationCard declaredAt={declaredAt} busy={busy} onDeclare={onDeclare} />}
      <PromptsSlot p={prompts} />
      <GuideSlot g={guide} busy={busy} />
      {!decided && !copilot && result.deep_dive_needed && topics.length > 0 && (
        <Section icon={ListTodo} title={t.ideaDeepDive}>
          <ul className="flex flex-wrap gap-2">
            {topics.map((x) => (
              <li key={x.topic} className="rounded-full border bg-muted/40 px-3 py-0.5 text-xs" dir="auto">
                {x.topic}
              </li>
            ))}
          </ul>
        </Section>
      )}
      <div className="pt-2">
        <Button variant="ghost" onClick={onBack}>
          {t.back}
        </Button>
      </div>
    </div>
  );
}

function Section({
  icon: Icon,
  title,
  children,
}: {
  icon: typeof Clock;
  title: string;
  children: ReactNode;
}) {
  return (
    <Card className="p-4 text-sm break-inside-avoid">
      <h3 className="mb-2 flex items-center gap-2 font-medium">
        <Icon className="size-4 shrink-0 text-primary" />
        {title}
      </h3>
      {children}
    </Card>
  );
}

/**
 * End screen: the result in plain words, who decides and when, what they can do today, open items,
 * and a printable summary ("Download summary" = window.print; the real PDF is session 10).
 */
export function ResultView({
  result,
  summary = [],
  onBack,
  review = null,
  pending = null,
  busy,
  onReply,
  onPdf,
  declaredAt = null,
  onDeclare,
  leftovers = 0,
  onContinue,
  copilotPrompts = null,
  onRewritePrompts,
  ppGuide = null,
  onTickStep,
  onRewriteGuide,
}: {
  result: InterviewResult;
  summary?: SummarySection[];
  onBack: () => void;
  /** Session 10: the reviewer's decision and open question, and the follow-up actions. */
  review?: ReviewDecision | null;
  pending?: PendingQuestion | null;
  busy?: boolean;
  onReply?: (text: string) => Promise<unknown>;
  /** Download the server-made PDF; without it (or when it fails) the page is printed. */
  onPdf?: () => Promise<void>;
  /** Market scan (Nov 2026): when the declaration was confirmed (null = not yet), and the confirm action. */
  declaredAt?: string | null;
  onDeclare?: () => Promise<unknown>;
  /** Questions handed to the review that the employee can still answer, and the action that reopens them. */
  leftovers?: number;
  onContinue?: () => Promise<unknown>;
  /** Copilot ideas: the ready-to-paste prompts (null otherwise), and "Rewrite prompts" / "Try again". */
  copilotPrompts?: CopilotPrompts | null;
  onRewritePrompts?: () => void;
  /** Approved Power Platform initiatives: the build checklist (null otherwise), ticking a step, and (re)writing it. */
  ppGuide?: PpGuide | null;
  onTickStep?: (stepId: string, done: boolean) => void;
  onRewriteGuide?: () => void;
}) {
  const [pdfBusy, setPdfBusy] = useState(false);
  const lang = useLang();
  const t = useStrings().result;
  const download = async () => {
    if (!onPdf) return window.print();
    setPdfBusy(true);
    try {
      await onPdf();
    } finally {
      setPdfBusy(false);
    }
  };
  const notSureYet = useStrings().summary.notSureYet;
  const prompts: PromptsProps = { prompts: copilotPrompts, onRewrite: onRewritePrompts, busy };
  const guide: GuideProps = { guide: ppGuide, onTick: onTickStep, onRewrite: onRewriteGuide };
  if (result.phase === 1) {
    return (
      <IdeaSentView
        result={result}
        onBack={onBack}
        review={review}
        pending={pending}
        busy={busy}
        onReply={onReply}
        declaredAt={declaredAt}
        onDeclare={onDeclare}
        prompts={prompts}
        guide={guide}
      />
    );
  }
  const sections = summary.filter((s) => s.items.length > 0);
  const Icon = result.in_scope ? CheckCircle2 : XCircle;

  return (
    <div className="print-area mx-auto max-w-2xl space-y-4 px-4 py-6" data-testid="result-view">
      <header className="space-y-1">
        <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
          {t.submitted}
        </p>
        <h2 className="flex items-start gap-2 text-lg font-semibold" dir="auto">
          <Icon
            className={
              result.in_scope
                ? "mt-1 size-5 shrink-0 text-emerald-600"
                : "mt-1 size-5 shrink-0 text-muted-foreground"
            }
          />
          {tierHeadline(result, lang)}
        </h2>
        {result.in_scope && result.tier && (
          <p className="ps-7 text-xs text-muted-foreground">{t.reviewLevel(result.tier)}</p>
        )}
      </header>

      {pending && <QuestionCard pending={pending} busy={busy} onReply={onReply} />}
      {leftovers > 0 && !review && onContinue && (
        <LeftoversCard n={leftovers} busy={busy} onContinue={onContinue} />
      )}
      <DeclarationCard declaredAt={declaredAt} busy={busy} onDeclare={onDeclare} />
      {review && <DecisionCard review={review} />}
      <PromptsSlot p={prompts} />
      <GuideSlot g={guide} busy={busy} />

      {result.explanation.length > 0 && (
        <Card className="p-4 text-sm break-inside-avoid">
          <h3 className="mb-2 font-medium">{t.why}</h3>
          <ul className="list-disc space-y-1 ps-5">
            {result.explanation.map((e, i) => (
              <li key={i} dir="auto">
                {e}
              </li>
            ))}
          </ul>
        </Card>
      )}

      {result.in_scope && (
        <Section icon={Clock} title={t.whoDecides}>
          <p dir="auto">{whenText(result, lang)}</p>
        </Section>
      )}

      {result.can_start_now && (
        <Card className="border-primary/40 bg-primary/5 p-4 text-sm break-inside-avoid">
          <h3 className="mb-2 flex items-center gap-2 font-medium">
            <Rocket className="size-4 shrink-0 text-primary" />
            {t.canStartToday}
          </h3>
          <p dir="auto">{result.can_start_now}</p>
        </Card>
      )}

      {result.open_items.length > 0 && (
        <Section icon={ListTodo} title={t.stillOpen}>
          <ul className="space-y-1.5">
            {result.open_items.map((o, i) => (
              <li key={i} dir="auto">
                {openItemText(o, lang)}
              </li>
            ))}
          </ul>
        </Section>
      )}

      {sections.length > 0 && (
        <section className="hidden space-y-3 print:block" aria-label={t.yourAnswers}>
          <h3 className="pt-2 font-medium">{t.yourAnswers}</h3>
          {sections.map((s) => (
            <div key={s.title} className="break-inside-avoid text-sm">
              <h4 className="text-xs font-semibold uppercase text-muted-foreground">{s.title}</h4>
              <ul>
                {s.items.map((i) => (
                  <li key={i.question_id} dir="auto">
                    <span className="text-muted-foreground">{i.label}: </span>
                    {i.status === "unsure" || i.status === "routed" ? i.value || notSureYet : i.value}
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </section>
      )}

      <div className="flex flex-wrap gap-2 pt-2 print:hidden">
        <Button variant="outline" onClick={() => void download()} disabled={pdfBusy}>
          <Download /> {pdfBusy ? t.preparing : t.download}
        </Button>
        <Button variant="ghost" onClick={onBack}>
          {t.back}
        </Button>
      </div>
    </div>
  );
}
