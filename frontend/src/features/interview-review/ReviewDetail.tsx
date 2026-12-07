import { useMemo, useRef, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import {
  AlertCircle,
  Bot,
  CheckCircle2,
  ChevronDown,
  Copy,
  Download,
  Gavel,
  History,
  MessagesSquare,
  Send,
  Sparkles,
  Wrench,
} from "lucide-react";
import * as AlertDialogPrimitive from "@radix-ui/react-alert-dialog";
import { api } from "@/lib/api";
import { cn, fmtRelative } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Badge, Card } from "@/components/ui/primitives";
import { Segmented } from "@/components/ui/segmented";
import { CopilotPromptsView } from "@/features/interview/prompts/CopilotPrompts";
import { PowerPlatformGuideView } from "@/features/interview/ppguide/PowerPlatformGuide";
import { relativeTime, useLang, useStrings } from "@/features/interview/i18n";
import { ClassificationPanel } from "./ClassificationPanel";
import { SimilarPanel } from "./SimilarPanel";
import { Chip, DecisionBrief, IdeaBrief, suggestedConditions, type Tone } from "./DecisionBrief";
import { FlowTracker } from "./FlowTracker";
import {
  GO_AHEAD,
  RecordFields,
  RecordSummary,
  SteeringPanel,
  StageTrack,
  emptyRecord,
  recordReady,
  toRecord,
} from "./PolicyStage";
import { PendingSignoffs, SignoffPanel } from "./Signoffs";
import { useReviewStrings, type ReviewStrings } from "./i18n";
import { employeeRound, reviewKeys, statusVariant } from "./reviewText";
import type { HistoryEvent, OwnerRequest, ReviewDetail as Detail, ReviewRow, RiskLevel } from "./types";

type T = ReviewStrings;

const DECISION_VALUES = ["approve", "conditional", "reject", "defer"] as const;

/** "2h ago" in English (as before), the locale's relative time in Hebrew. */
function useAgo() {
  const lang = useLang();
  return (ts: string | null | undefined) => (lang === "he" ? relativeTime(ts, lang) : fmtRelative(ts));
}

const textareaCls =
  "min-h-[64px] w-full rounded-md border bg-background px-3 py-2 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring";

const isPending = (r: ReviewRow) => r.status === "unsure" || r.status === "routed";

/** Backend labels are cut at ~45 chars with "…"; show the full question instead when that happens. */
const rowText = (r: ReviewRow) => (r.label.endsWith("…") && r.question ? r.question : r.label);

function errText(e: unknown) {
  return e instanceof Error ? e.message : String(e);
}

/** Each action returns the fresh detail; store it and refresh the queue. */
function useDone(d: Detail) {
  const qc = useQueryClient();
  return (fresh: Detail, msg: string) => {
    qc.setQueryData(reviewKeys.detail(d.initiative_id), fresh);
    void qc.invalidateQueries({ queryKey: reviewKeys.all });
    toast.success(msg);
  };
}
const fail = (e: unknown) => toast.error(errText(e));

/** The decision already made, so a reviewer never re-decides without seeing it. */
function CurrentDecision({ review }: { review: NonNullable<Detail["review"]> }) {
  const t = useReviewStrings();
  const ago = useAgo();
  return (
    <div className="mb-2 rounded-md border bg-muted/30 p-2 text-xs" data-testid="current-decision" dir="auto">
      <p>
        <span className="font-medium">{t.shared.status[review.status] ?? review.status}</span>
        {review.by?.name && <>{t.detail.byName(review.by.name)}</>}
        {review.at && <> · {ago(review.at)}</>}
      </p>
      {review.conditions.length > 0 && (
        <ul className="mt-1 list-disc ps-4 text-muted-foreground">
          {review.conditions.map((c, i) => (
            <li key={i}>{c}</li>
          ))}
        </ul>
      )}
      {review.note && <p className="mt-1 text-muted-foreground">{review.note}</p>}
      <RecordSummary review={review} />
    </div>
  );
}

/** Phase 2: who opened the deep dive, and why. */
function DeepDiveOpened({ o }: { o: NonNullable<Detail["deep_dive_opened"]> }) {
  const t = useReviewStrings().detail;
  const ago = useAgo();
  return (
    <p className="mb-2 text-xs text-muted-foreground" data-testid="deep-dive-opened" dir="auto">
      {t.ddOpened(o.by?.name ?? null, ago(o.at))}
      {o.from_tier != null && <>{t.ddFromLevel(o.from_tier)}</>}
      {o.done_at ? <>{t.ddSubmitted(ago(o.done_at))}</> : null}
      {o.note && <> · “{o.note}”</>}
    </p>
  );
}

type DetailTab = "answers" | "waiting" | "platform" | "similar" | "level" | "activity";

type Choice = { value: string; label: string; disabled?: boolean };

/** The decision as large buttons (one radio group). */
function Choices({ options, value, onChange }: { options: Choice[]; value: string; onChange: (v: string) => void }) {
  const t = useReviewStrings().detail;
  return (
    <div role="radiogroup" aria-label={t.decisionAria} className="flex flex-wrap gap-2">
      {options.map((o) => {
        const on = value === o.value;
        return (
          <button
            key={o.value}
            type="button"
            role="radio"
            aria-checked={on}
            disabled={o.disabled}
            onClick={() => onChange(o.value)}
            className={cn(
              "min-h-11 rounded-lg border px-4 text-sm font-semibold transition-colors",
              "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
              "disabled:cursor-not-allowed disabled:border-dashed disabled:bg-muted/40 disabled:text-muted-foreground",
              on
                ? "border-primary bg-primary/10 text-primary"
                : "border-border bg-card text-foreground hover:bg-muted/40",
            )}
          >
            {o.label}
          </button>
        );
      })}
    </div>
  );
}

/** Ask the employee a question: they see it when they open the request. */
function AskForm({ d }: { d: Detail }) {
  const t = useReviewStrings().detail.ask;
  const done = useDone(d);
  const [question, setQuestion] = useState("");
  const ask = useMutation({
    mutationFn: () => api.reviewAsk(d.initiative_id, question),
    onSuccess: (fresh) => {
      setQuestion("");
      done(fresh, t.sent);
    },
    onError: fail,
  });
  return (
    <div className="space-y-2" data-testid="ask-employee">
      {d.pending_question && (
        <p className="rounded-md bg-muted/60 p-2 text-xs" dir="auto">
          {t.waitingFor(d.pending_question.text)}
        </p>
      )}
      <label className="block font-medium" htmlFor="ask-question">
        {t.label}
      </label>
      <textarea
        id="ask-question"
        className={textareaCls}
        placeholder={t.placeholder}
        dir="auto"
        value={question}
        onChange={(e) => setQuestion(e.target.value)}
      />
      <div className="flex justify-end">
        <Button disabled={ask.isPending || !question.trim()} onClick={() => ask.mutate()}>
          <Send className="rtl:-scale-x-100" /> {t.send}
        </Button>
      </div>
    </div>
  );
}

/** The decision box under the brief: for a Power Platform / AWS idea after step 1, the next step (open
 * the deep dive); otherwise the decision with suggested conditions. Asking the employee is one of the choices. */
function DecideBox({ d }: { d: Detail }) {
  const s = useReviewStrings();
  const t = s.detail.decide;
  const ch = s.detail.choice;
  const done = useDone(d);
  const ago = useAgo();
  const idea = d.phase === 1;
  const canApprove = d.can_approve !== false;
  const canDeepDive = d.can_deep_dive === true && !d.review;
  const c = d.classification;
  const platform = c?.status === "done" ? c.result?.recommended_platform : undefined;
  const copilot = platform === "COPILOT_AGENT";
  const approved = d.status === "approved" || d.status === "conditional" || d.status === "pilot_approved";
  // The central AI team (CoE) records its own outcomes (D.3) and those of the AI Committee (D.4) and Steering (B.4).
  const coe = d.can_lower_tier_3 === true;
  const atCommittee = d.status === "committee";
  const steeringWaiting = d.steering?.status === "waiting";
  // Every decision waits for the employee's "I confirm"; "building" follows an approval.
  const waiting = !!d.awaiting_declaration && !approved;
  // Policy C.2 / D.2: a Champion lets only level 1 go ahead; levels 2 and 3 are referred to the central AI team.
  const championLimit = d.champion_limit === true;
  const canRefer = d.can_refer === true;
  const reason = canApprove
    ? null
    : championLimit
      ? t.coeDecides
      : idea && platform && !copilot
      ? s.shared.needsDeepDive
      : c?.status === "pending"
        ? t.afterPlatform
        : t.cantApproveYet;
  const suggestions = useMemo(() => suggestedConditions(d, s), [d, s]);

  const DECISIONS: Choice[] = DECISION_VALUES.map((value) => ({ value, label: ch[value] }));
  const pilotChoice: Choice[] = coe ? [{ value: "limited_pilot", label: ch.limited_pilot }] : [];
  const options: Choice[] = atCommittee
    ? [
        ...(canApprove ? [...DECISIONS.slice(0, 2), ...pilotChoice] : []),
        { value: "committee_changes", label: ch.committee_changes },
        ...DECISIONS.slice(2),
      ]
    : [
    ...(approved && !steeringWaiting ? [{ value: "pilot", label: ch.pilot }] : []),
    ...(canApprove
      ? [...DECISIONS.slice(0, 2), ...pilotChoice, ...DECISIONS.slice(2)]
      : [
          ...(idea && platform && !copilot && !championLimit
            ? [{ value: "approve", label: ch.approveAfterDeepDive, disabled: true }]
            : []),
          ...DECISIONS.filter((o) => o.value !== "approve" && o.value !== "conditional"),
        ]),
    ...(canRefer ? [{ value: "refer", label: ch.refer }] : []),
    ...(d.can_committee ? [{ value: "to_committee", label: ch.to_committee }] : []),
    { value: "ask", label: ch.ask },
  ];
  const first = atCommittee
    ? ""
    : approved
    ? steeringWaiting
      ? ""
      : "pilot"
    : canRefer && championLimit
      ? "refer"
      : canDeepDive || d.review || !canApprove
        ? ""
        : suggestions.length
          ? "conditional"
          : "approve";
  const [decision, setDecision] = useState(first);
  const [picked, setPicked] = useState<string[]>(suggestions);
  const [extra, setExtra] = useState("");
  const [note, setNote] = useState("");
  const [ddNote, setDdNote] = useState("");
  const [record, setRecord] = useState(emptyRecord);
  const conditions = [
    ...picked,
    ...extra
      .split("\n")
      .map((s) => s.trim())
      .filter(Boolean),
  ];

  const openDeepDive = useMutation({
    mutationFn: () => api.reviewDecide(d.initiative_id, "deep_dive", [], ddNote),
    onSuccess: (fresh) => {
      setDdNote("");
      done(fresh, t.ddOpenedToast);
    },
    onError: fail,
  });
  const decide = useMutation({
    mutationFn: () =>
      api.reviewDecide(
        d.initiative_id,
        decision,
        decision === "conditional" ? conditions : [],
        note,
        toRecord(decision, atCommittee, coe, record),
      ),
    onSuccess: (fresh) => {
      setExtra("");
      setNote("");
      setRecord(emptyRecord());
      done(fresh, t.saved);
    },
    onError: fail,
  });
  const prioritize = useMutation({
    mutationFn: (p: { priority: string; quarter: string; note: string }) =>
      api.reviewPrioritize(d.initiative_id, p.priority, p.quarter, p.note),
    onSuccess: (fresh) => done(fresh, s.detail.steering.saved),
    onError: fail,
  });
  const needsConditions = decision === "conditional" && conditions.length === 0;
  // A rejection or deferral says why; the AI Committee's decisions always record the rationale (D.4).
  const rationale = atCommittee;
  const needsNote = (decision === "reject" || decision === "defer" || rationale) && !note.trim();
  const needsRecord = !recordReady(decision, atCommittee, record);
  const changing = !!d.review && decision !== "pilot" && !atCommittee;
  const [confirmReplace, setConfirmReplace] = useState(false);
  const submit = () => (changing ? setConfirmReplace(true) : decide.mutate());
  const toggle = (s: string) => setPicked((p) => (p.includes(s) ? p.filter((x) => x !== s) : [...p, s]));

  return (
    <section
      id="decide-box"
      tabIndex={-1}
      className="scroll-mt-4 space-y-3.5 rounded-lg border-2 border-primary/60 bg-card p-4 text-sm focus:outline-none"
      aria-labelledby="decide-title"
      data-testid="decide-box"
    >
      <h3 id="decide-title" className="text-base font-semibold">
        {canDeepDive && !waiting ? t.titleNext : t.title}
      </h3>
      {d.stage && <StageTrack stage={d.stage} />}
      {atCommittee && (
        <p className="rounded-md border border-primary/40 bg-primary/5 p-2" data-testid="at-committee" dir="auto">
          {s.detail.record.committeeBanner}
          {d.committee && (
            <span className="block text-xs text-muted-foreground">
              {s.detail.record.committeeReferred(d.committee.by?.name ?? null, ago(d.committee.at))}
              {d.committee.note ? ` ${d.committee.note}` : ""}
            </span>
          )}
        </p>
      )}
      {d.status === "referred" && d.committee?.returned_note && (
        <p className="text-xs text-warning" data-testid="committee-returned" dir="auto">
          {s.detail.record.committeeReturned(d.committee.returned_note)}
        </p>
      )}
      {d.flags?.includes("restricted_use") && (
        <p className="rounded-md border border-destructive/40 bg-destructive/5 p-2 text-destructive" data-testid="restricted-use">
          {t.restricted}
        </p>
      )}
      {d.phase === 2 && d.deep_dive_opened && <DeepDiveOpened o={d.deep_dive_opened} />}
      {d.review && <CurrentDecision review={d.review} />}
      <PendingSignoffs d={d} />
      {d.steering && (
        <SteeringPanel
          key={`${d.steering.status}-${d.steering.at ?? ""}`}
          steering={d.steering}
          canPrioritize={d.can_prioritize === true}
          pending={prioritize.isPending}
          onSave={(priority, quarter, note) => prioritize.mutate({ priority, quarter, note })}
        />
      )}
      {d.referral && d.can_decide !== false && (
        <p className="text-xs text-muted-foreground" data-testid="referred-by" dir="auto">
          {t.referredBy(d.referral.by?.name ?? null, ago(d.referral.at))}
        </p>
      )}

      {d.can_decide === false ? (
        <>
          <p className="rounded-md border bg-muted/30 p-3 text-muted-foreground" data-testid="referred" dir="auto">
            {t.referredWait(d.referral?.by?.name ?? null, ago(d.referral?.at))}
          </p>
          <AskForm d={d} />
        </>
      ) : d.status === "out_of_scope" ? (
        <p className="text-muted-foreground">{t.outOfScope}</p>
      ) : employeeRound(d.status) ? (
        <p
          className="rounded-md border bg-muted/30 p-3 text-muted-foreground"
          data-testid={d.status === "deep_dive" ? "deep-dive-running" : "employee-round"}
        >
          {s.shared.round[d.status]}
        </p>
      ) : waiting ? (
        <>
          <p className="rounded-md border bg-muted/30 p-3 text-muted-foreground" data-testid="approve-reason">
            {s.shared.needsDeclaration}
          </p>
          <AskForm d={d} />
        </>
      ) : (
        <>
          {canDeepDive && (
            <div className="space-y-3" data-testid="open-deep-dive">
              <div className="flex flex-wrap items-start justify-between gap-4">
                <div className="min-w-0 flex-1 basis-96 space-y-1">
                  <p className="font-semibold">{t.openDdTitle}</p>
                  <p className="text-muted-foreground">{t.openDdBody}</p>
                </div>
                <Button size="lg" disabled={openDeepDive.isPending} onClick={() => openDeepDive.mutate()}>
                  {t.openDdButton}
                </Button>
              </div>
              <label className="block font-medium" htmlFor="dd-note">
                {t.noteToEmployee}{" "}
                <span className="font-normal text-muted-foreground">{t.ddNoteHint}</span>
              </label>
              <textarea
                id="dd-note"
                className={textareaCls}
                aria-label={t.ddNoteAria}
                dir="auto"
                value={ddNote}
                onChange={(e) => setDdNote(e.target.value)}
              />
              <p className="border-t pt-3 text-muted-foreground">{t.orInstead}</p>
            </div>
          )}
          {reason && (
            <p className="text-xs text-muted-foreground" data-testid="approve-reason">
              {reason}
            </p>
          )}
          {decision === "conditional" && suggestions.length > 0 && (
            <fieldset className="space-y-2" data-testid="suggested-conditions">
              <legend className="mb-1 font-semibold">
                {t.suggested}{" "}
                <span className="font-normal text-muted-foreground">{t.fromAnswers}</span>
              </legend>
              {suggestions.map((x) => (
                <label key={x} className="flex items-start gap-2.5" dir="auto">
                  <input
                    type="checkbox"
                    className="mt-0.5 size-4 shrink-0 accent-primary"
                    checked={picked.includes(x)}
                    onChange={() => toggle(x)}
                  />
                  <span>{x}</span>
                </label>
              ))}
            </fieldset>
          )}
          <Choices options={options} value={decision} onChange={setDecision} />
          {decision === "ask" ? (
            <AskForm d={d} />
          ) : decision ? (
            <>
              {decision === "conditional" && (
                <>
                  <label className="block font-medium" htmlFor="extra-conditions">
                    {suggestions.length ? t.otherConditions : t.conditions}{" "}
                    <span className="font-normal text-muted-foreground">{t.onePerLine}</span>
                  </label>
                  <textarea
                    id="extra-conditions"
                    className={textareaCls}
                    aria-label={t.conditionsAria}
                    dir="auto"
                    value={extra}
                    onChange={(e) => setExtra(e.target.value)}
                  />
                </>
              )}
              {GO_AHEAD.has(decision) || atCommittee ? (
                <RecordFields
                  decision={decision}
                  atCommittee={atCommittee}
                  coe={coe}
                  value={record}
                  onChange={setRecord}
                />
              ) : null}
              <label className="block font-medium" htmlFor="decide-note">
                {rationale ? s.detail.record.rationale : t.noteToEmployee}{" "}
                {!rationale && (
                  <span className="font-normal text-muted-foreground">
                    {decision === "reject" || decision === "defer" ? t.noteRequired : t.noteOptional}
                  </span>
                )}
              </label>
              <textarea
                id="decide-note"
                className={textareaCls}
                aria-label={t.noteAria}
                dir="auto"
                value={note}
                onChange={(e) => setNote(e.target.value)}
              />
              <div className="flex flex-wrap items-center justify-between gap-3">
                <span className="text-xs text-muted-foreground">{t.notified(decision === "conditional")}</span>
                <Button disabled={decide.isPending || needsConditions || needsNote || needsRecord} onClick={submit}>
                  {decision === "pilot" ? t.markBuilding : changing ? t.change : t.save}
                </Button>
              </div>
            </>
          ) : null}
        </>
      )}
      <ReplaceDialog open={confirmReplace} onOpenChange={setConfirmReplace} onConfirm={() => decide.mutate()} />
    </section>
  );
}

/** "Replace the decision?" Portaled, so it carries the page's direction and language itself. */
function ReplaceDialog({
  open,
  onOpenChange,
  onConfirm,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
  onConfirm: () => void;
}) {
  const lang = useLang();
  const s = useReviewStrings();
  const t = s.detail.decide;
  return (
    <AlertDialogPrimitive.Root open={open} onOpenChange={onOpenChange}>
      <AlertDialogPrimitive.Portal>
        <AlertDialogPrimitive.Overlay className="fixed inset-0 z-50 bg-black/40 animate-fade-in" />
        <AlertDialogPrimitive.Content
          dir={lang === "he" ? "rtl" : "ltr"}
          lang={lang}
          className="fixed left-1/2 top-1/2 z-50 w-[calc(100%-2rem)] max-w-md -translate-x-1/2 -translate-y-1/2 rounded-lg border bg-background p-6 shadow-xl animate-fade-in focus:outline-none"
        >
          <AlertDialogPrimitive.Title className="text-base font-semibold">{t.replaceTitle}</AlertDialogPrimitive.Title>
          <AlertDialogPrimitive.Description className="mt-2 text-sm text-muted-foreground">
            {t.replaceBody}
          </AlertDialogPrimitive.Description>
          <div className="mt-6 flex justify-end gap-2">
            <AlertDialogPrimitive.Cancel asChild>
              <Button variant="outline">{s.shared.cancel}</Button>
            </AlertDialogPrimitive.Cancel>
            <AlertDialogPrimitive.Action asChild>
              <Button onClick={onConfirm}>{t.replaceConfirm}</Button>
            </AlertDialogPrimitive.Action>
          </div>
        </AlertDialogPrimitive.Content>
      </AlertDialogPrimitive.Portal>
    </AlertDialogPrimitive.Root>
  );
}

function LevelPanel({ d }: { d: Detail }) {
  const s = useReviewStrings();
  const t = s.detail.level;
  const done = useDone(d);
  const [tier, setTier] = useState(String(d.tier ?? 2));
  const [reason, setReason] = useState("");
  const override = useMutation({
    mutationFn: () => api.reviewOverrideTier(d.initiative_id, Number(tier), reason),
    onSuccess: (fresh) => {
      setReason("");
      done(fresh, t.changedToast);
    },
    onError: fail,
  });
  // Policy section 4: a Champion proposes the level and may raise it; only the central AI team lowers it.
  // (`can_lower_tier_3` is true for the central AI team only.)
  const lowering = !d.can_lower_tier_3 && d.tier !== null && Number(tier) < d.tier;
  const same = Number(tier) === d.tier;
  const criteria = [...d.criteria].sort((a, b) => b.level - a.level);

  if (d.tier === null) return <p className="text-muted-foreground">{t.outOfScope}</p>;
  return (
    <div className="grid gap-6 md:grid-cols-2">
      <div className="space-y-2">
        <h4 className="font-medium">{t.why(d.tier)}</h4>
        <ul className="space-y-1 text-xs">
          {criteria.map((c) => (
            <li key={c.criterion} dir="auto">
              <span className={cn("font-semibold", c.level === 3 ? "text-warning" : "text-muted-foreground")}>
                {c.level}
              </span>{" "}
              <span className="font-medium">{c.criterion}</span>
              {c.reason && <span className="text-muted-foreground">: {c.reason}</span>}
              {c.provisional && <span className="text-warning">{t.toConfirm}</span>}
            </li>
          ))}
        </ul>
        {d.tier_override && (
          <p className="text-xs" dir="auto">
            {t.changedTo(d.tier_override.tier, d.tier_override.by.name ?? "", d.tier_override.reason)}
          </p>
        )}
        {d.risk && <RiskPanel r={d.risk} tier={d.tier} />}
      </div>
      {employeeRound(d.status) ? (
        <p className="text-muted-foreground">{s.shared.round[d.status]}</p>
      ) : (
        <div className="space-y-2">
          <h4 className="font-medium">{t.changeTitle}</h4>
          <Segmented
            label={t.newLevel}
            options={["1", "2", "3"].map((v) => ({ value: v, label: s.shared.level(Number(v)) }))}
            value={tier}
            onChange={setTier}
            className="flex w-full"
          />
          <textarea
            className={textareaCls}
            aria-label={t.reasonAria}
            placeholder={t.reasonPlaceholder}
            dir="auto"
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          />
          {lowering && <p className="text-xs text-warning">{d.tier === 3 ? t.onlyCoe : t.onlyRaise}</p>}
          {same && <p className="text-xs text-muted-foreground">{t.pickDifferent}</p>}
          <Button
            variant="outline"
            className="w-full"
            disabled={override.isPending || reason.trim().length < 5 || lowering || same}
            onClick={() => override.mutate()}
          >
            {t.change}
          </Button>
        </div>
      )}
    </div>
  );
}

/** Policy risk level L1-L8 (Appendix C.2): who must approve, what it needs, the protected systems it touches. */
function RiskPanel({ r, tier }: { r: RiskLevel; tier: number }) {
  const t = useReviewStrings().detail.level;
  return (
    <div className="space-y-1 rounded-md border p-2 text-xs" data-testid="risk-level" dir="auto">
      <p className="font-medium">
        {t.risk(r.level, r.name)}
        {r.provisional && <span className="text-warning">{t.toConfirm}</span>}
      </p>
      {r.reason && <p className="text-muted-foreground">{r.reason.replace(/^to confirm: /, "")}</p>}
      {r.system_labels.length > 0 && (
        <p>
          <span className="font-medium">{t.riskSystems}:</span> {r.system_labels.join(", ")}
        </p>
      )}
      <p>
        {r.approval_labels.length > 0 ? (
          <>
            <span className="font-medium">{t.riskApprovals}:</span> {r.approval_labels.join(", ")}
          </>
        ) : (
          t.riskNoApproval
        )}
      </p>
      {r.requirement_labels.length > 0 && (
        <div>
          <span className="font-medium">{t.riskNeeds}:</span>
          <ul className="list-disc ps-4">
            {r.requirement_labels.map((x) => (
              <li key={x}>{x}</li>
            ))}
          </ul>
        </div>
      )}
      {r.tier !== null && r.tier !== tier && <p className="text-warning">{t.riskTier(r.tier)}</p>}
    </div>
  );
}

function ActivityList({ d }: { d: Detail }) {
  const s = useReviewStrings();
  const t = s.detail.activity;
  const ago = useAgo();
  return (
    <div className="grid gap-6 md:grid-cols-2">
      <div>
        <h4 className="mb-2 flex items-center gap-2 font-medium">
          <History className="size-4 text-primary" /> {t.history}
        </h4>
        {d.history.length === 0 ? (
          <p className="text-xs text-muted-foreground">{t.nothingYet}</p>
        ) : (
          <ol className="space-y-1.5 text-xs">
            {[...d.history].reverse().map((e, i) => (
              <li key={i} dir="auto">
                <span className="text-muted-foreground">
                  {ago(e.at)} · {e.by?.name ?? t.system}:
                </span>{" "}
                {eventText(e, d, s)}
              </li>
            ))}
          </ol>
        )}
      </div>
      <div>
        <h4 className="mb-2 flex items-center gap-2 font-medium">
          <MessagesSquare className="size-4 text-primary" /> {t.conversation(d.turns.length)}
        </h4>
        <ol className="max-h-[32rem] space-y-1.5 overflow-y-auto pe-1 text-xs scrollbar-thin">
          {d.turns.map((x, i) => (
            <li key={i} dir="auto">
              <span className="font-medium">
                {x.role === "user" ? t.employee : x.role === "card" ? t.card : t.agent}:
              </span>{" "}
              {x.text}
            </li>
          ))}
        </ol>
      </div>
    </div>
  );
}

function PlatformTab({ d }: { d: Detail }) {
  const t = useReviewStrings().detail.platformTab;
  const s = useStrings();
  return (
    <div className="space-y-4">
      {d.classification ? (
        <ClassificationPanel d={d} />
      ) : (
        <p className="text-muted-foreground">{t.none}</p>
      )}
      {d.copilot_prompts && (
        <div data-testid="review-prompts">
          <h4 className="mb-1 flex items-center gap-2 font-medium">
            <Bot className="size-4 shrink-0 text-primary" />
            {t.prompts}
          </h4>
          <p className="mb-3 text-xs text-muted-foreground">{t.promptsNote}</p>
          <CopilotPromptsView prompts={d.copilot_prompts} collapsed />
        </div>
      )}
      {d.pp_guide && (
        <div data-testid="review-pp-guide">
          <h4 className="mb-1 flex items-center gap-2 font-medium">
            <Wrench className="size-4 shrink-0 text-primary" />
            {t.guide}
          </h4>
          <p className="mb-3 text-xs text-muted-foreground">{s.guide.reviewNote}</p>
          <PowerPlatformGuideView guide={d.pp_guide} collapsed />
        </div>
      )}
    </div>
  );
}

type RowWord = "confirmed" | "needs_confirmation" | "inferred";
const STATUS_ICON: Record<string, { icon: typeof Gavel; cls: string; word: RowWord }> = {
  confirmed: { icon: CheckCircle2, cls: "text-success", word: "confirmed" },
  needs_confirmation: { icon: AlertCircle, cls: "text-warning", word: "needs_confirmation" },
  inferred: { icon: Sparkles, cls: "text-muted-foreground", word: "inferred" },
};

/** A history entry's status in words ("confirmed" → "Confirmed"); unknown codes as sent. */
const rowStatusWord = (t: T["detail"], status: string | null | undefined) =>
  status && status in STATUS_ICON ? t.row[STATUS_ICON[status].word] : (status ?? "");

/** One answered row: label | value | status icon. Evidence and changes sit behind a small disclosure. */
function RowItem({ r }: { r: ReviewRow }) {
  const t = useReviewStrings().detail;
  const ago = useAgo();
  const s = STATUS_ICON[r.status] ?? STATUS_ICON.inferred;
  const Icon = s.icon;
  const word = t.row[s.word];
  const from = r.source ? t.row.from(t.source[r.source] ?? r.source) : "";
  const hasMore = !!r.evidence.text || r.history.length > 0 || !!r.note;
  return (
    <li className="py-2">
      <div className="grid grid-cols-[minmax(0,2fr)_minmax(0,3fr)_auto] items-baseline gap-3">
        <span className="text-muted-foreground" title={`${r.question} (${r.question_id})`} dir="auto">
          {rowText(r)}
          {r.affects_tier && (
            <span className="ms-1 text-[10px] text-primary" title={t.row.feedsLevel}>
              ●
            </span>
          )}
        </span>
        <span className="font-medium" dir="auto">
          {r.value || <span className="text-muted-foreground">—</span>}
        </span>
        <span title={`${word}${from}`} aria-label={`${word}${from}`}>
          <Icon className={cn("size-4", s.cls)} />
        </span>
      </div>
      {hasMore && (
        <details className="group/ev mt-0.5 text-xs text-muted-foreground">
          <summary className="cursor-pointer list-none hover:text-foreground [&::-webkit-details-marker]:hidden">
            <span className="group-open/ev:hidden">{t.row.showEvidence}</span>
            <span className="hidden group-open/ev:inline">{t.row.hideEvidence}</span>
            {r.history.length > 0 && <>{t.row.changedTimes(r.history.length)}</>}
          </summary>
          <div className="mt-1 space-y-1 border-s-2 ps-3">
            <p>
              {word}
              {from}
            </p>
            {r.evidence.text && (
              <p className="italic text-foreground/80" dir="auto">
                {r.evidence.text}
              </p>
            )}
            {r.note && <p dir="auto">{t.row.note(r.note)}</p>}
            {r.history.length > 0 && (
              <ul className="list-disc space-y-0.5 ps-4">
                {r.history.map((h, i) => (
                  <li key={i} dir="auto">
                    {t.row.was}
                    {h.value || t.row.empty} · {rowStatusWord(t, h.status)} ·{" "}
                    {h.source ? (t.source[h.source] ?? h.source) : "?"}
                    {h.at && <> · {ago(h.at)}</>}
                  </li>
                ))}
              </ul>
            )}
          </div>
        </details>
      )}
    </li>
  );
}

/** One history line; `d` names a question by its label, never its ID. */
function eventText(e: HistoryEvent, d: Detail, s: T): string {
  const t = s.detail.event;
  const status = (x: unknown) => s.shared.status[String(x)] ?? String(x);
  switch (e.kind) {
    case "submitted":
      return e.status === "idea_submitted" ? t.ideaSubmitted : e.status === "out_of_scope" ? t.submittedOther : t.submitted;
    case "deep_dive":
      return t.deepDive + (e.from_tier != null ? t.fromLevel(String(e.from_tier)) : "") + (e.note ? ` · ${String(e.note)}` : "");
    case "continue":
      return t.continued(e.reopened);
    case "declaration":
      return t.declaration;
    case "edit_answer": {
      const row = d.rows.find((r) => r.question_id === e.question_id);
      return row ? t.editAnswerOf(row.label) : t.editAnswer;
    }
    case "status":
      return t.status(status(e.status));
    case "decision":
      return (
        t.decision(status(e.status)) +
        (Array.isArray(e.conditions) && e.conditions.length ? ` (${e.conditions.join("; ")})` : "") +
        (e.note ? ` · ${e.note}` : "")
      );
    case "tier_override":
      return t.tierOverride(String(e.from), String(e.to), String(e.reason));
    case "question":
      return t.asked(String(e.text));
    case "reply":
      return t.reply(String(e.text));
    case "owner_answer":
      return t.ownerAnswer;
    case "reassess":
      return t.reassess(
        Array.isArray(e.changes) ? e.changes.map((c) => s.detail.reassess[String(c)] ?? String(c)).join(", ") : "",
      );
    case "link":
      return t.link;
    case "signoff":
    case "signoff_requested":
    case "signoff_added":
    case "signoff_removed": {
      const who = signoffLabel(d, String(e.approver));
      if (e.kind === "signoff_requested") return t.signoffRequested(who);
      if (e.kind === "signoff_added") return t.signoffAdded(who);
      if (e.kind === "signoff_removed") return t.signoffRemoved(who);
      return t.signoff(who, s.detail.signoff.status[String(e.outcome)] ?? String(e.outcome));
    }
    default:
      return e.kind;
  }
}

function signoffLabel(d: Detail, approver: string) {
  return (
    d.signoffs?.find((x) => x.approver === approver)?.label ??
    d.signoff_options?.find((x) => x.approver === approver)?.label ??
    approver
  );
}

/**
 * POC (no email): copy the owner's one-question link to send by hand (Teams, chat). Each copy makes a new link and
 * retires the previous one, so only the last link sent works.
 */
function CopyLink({ initiativeId, requestId }: { initiativeId: string; requestId: string }) {
  const t = useReviewStrings().detail.link;
  const [busy, setBusy] = useState(false);
  const copy = async () => {
    setBusy(true);
    try {
      const { path } = await api.reviewRequestLink(initiativeId, requestId);
      const url = `${window.location.origin}${path}`;
      try {
        await navigator.clipboard.writeText(url);
        toast.success(t.copied, { description: t.copiedDesc });
      } catch {
        window.prompt(t.prompt, url);
      }
    } catch (e) {
      toast.error(errText(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Button
      variant="ghost"
      size="sm"
      className="h-6 shrink-0 px-2 text-xs"
      disabled={busy}
      onClick={() => void copy()}
    >
      <Copy /> {t.copy}
    </Button>
  );
}

/** "the data owner" → "Data owner": group headings read better without the article. */
function ownerHeading(owner: string) {
  const s = owner.replace(/^the\s+/i, "").trim();
  return s.charAt(0).toUpperCase() + s.slice(1);
}

type WaitItem = { key: string; text: string; question: string; request?: OwnerRequest; contact?: string };

/** Pending rows plus owner requests, grouped by who has to answer. */
function waitingGroups(d: Detail, t: T["detail"]) {
  const groups = new Map<string, WaitItem[]>();
  const add = (g: string, item: WaitItem) => groups.set(g, [...(groups.get(g) ?? []), item]);
  const byQuestion = new Map(d.requests.map((q) => [q.question_id, q]));
  const used = new Set<string>();

  for (const r of d.rows.filter(isPending)) {
    const req = byQuestion.get(r.question_id);
    if (req) used.add(req.request_id);
    const who = r.owner ?? (req ? (t.role[req.owner_role] ?? req.owner_role) : t.notAssigned);
    add(ownerHeading(who), {
      key: r.question_id,
      text: rowText(r),
      question: r.question,
      request: req,
      contact: req?.owner_email ?? undefined,
    });
  }
  // Requests whose row already has an answer (or no row) still need their link and status.
  for (const q of d.requests) {
    if (used.has(q.request_id)) continue;
    const row = d.rows.find((r) => r.question_id === q.question_id);
    add(t.role[q.owner_role] ?? q.owner_role, {
      key: q.request_id,
      text: row ? rowText(row) : q.question_id,
      question: row?.question ?? "",
      request: q,
      contact: q.owner_email ?? undefined,
    });
  }
  return [...groups.entries()].sort((a, b) => b[1].length - a[1].length);
}

const expired = (q: OwnerRequest) => !!q.expires && new Date(q.expires).getTime() < Date.now();

function requestBadge(q: OwnerRequest, t: T["detail"]): { text: string; variant: "success" | "outline" | "warning" } {
  if (q.status === "answered") return { text: t.request.answered, variant: "success" };
  if (q.status === "superseded") return { text: t.request.superseded, variant: "outline" };
  if (expired(q)) return { text: t.request.expired, variant: "warning" };
  return { text: t.request.asked, variant: "outline" };
}

function WaitingList({ d, groups }: { d: Detail; groups: [string, WaitItem[]][] }) {
  const t = useReviewStrings().detail;
  if (groups.length === 0) return <p className="py-4 text-muted-foreground">{t.nothingWaiting}</p>;
  return (
    <div className="space-y-4">
      {groups.map(([who, items]) => (
        <section key={who}>
          <h4 className="mb-1 flex items-center gap-2 text-xs font-semibold uppercase text-muted-foreground">
            {who}
            <Badge variant="outline">{items.length}</Badge>
          </h4>
          <ul className="divide-y rounded-md border">
            {items.map((it) => (
              <li key={it.key} className="flex items-center gap-2 px-3 py-1.5" dir="auto">
                <span className="min-w-0 flex-1" title={it.question}>
                  {it.text}
                  {it.contact && <span className="ms-1 text-xs text-muted-foreground">· {it.contact}</span>}
                </span>
                {it.request && <Badge variant={requestBadge(it.request, t).variant}>{requestBadge(it.request, t).text}</Badge>}
                {it.request?.status === "open" && !expired(it.request) && (
                  <CopyLink initiativeId={d.initiative_id} requestId={it.request.request_id} />
                )}
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}

function AnswersList({ rows }: { rows: ReviewRow[] }) {
  const t = useReviewStrings().detail;
  const sections = useMemo(() => {
    const out = new Map<string, ReviewRow[]>();
    for (const r of rows) out.set(r.section, [...(out.get(r.section) ?? []), r]);
    return [...out.entries()];
  }, [rows]);
  if (sections.length === 0) return <p className="py-4 text-muted-foreground">{t.noAnswers}</p>;
  return (
    <div className="space-y-2">
      {sections.map(([title, list]) => (
        <details key={title} open className="group rounded-md border">
          <summary className="flex cursor-pointer list-none items-center gap-2 bg-muted/40 px-3 py-1.5 text-xs font-semibold uppercase text-muted-foreground [&::-webkit-details-marker]:hidden">
            <ChevronDown className="size-3.5 -rotate-90 transition-transform group-open:rotate-0 rtl:rotate-90 rtl:group-open:rotate-0" />
            <span className="flex-1">{title}</span>
            <span className="font-normal normal-case">{list.length}</span>
          </summary>
          <ul className="divide-y px-3">
            {list.map((r) => (
              <RowItem key={r.question_id} r={r} />
            ))}
          </ul>
        </details>
      ))}
    </div>
  );
}

const VARIANT_TONE: Record<string, Tone> = {
  success: "green",
  warning: "amber",
  destructive: "red",
  info: "blue",
  outline: "grey",
  default: "grey",
};

/** Where the initiative stands for the reviewer, in the header ("Ready to decide · employee confirmed"). */
function readiness(d: Detail, s: T): { text: string; tone: Tone } {
  const t = s.detail.ready;
  if (d.status === "out_of_scope") return { text: t.other, tone: "grey" };
  if (d.review)
    return { text: s.shared.status[d.review.status] ?? d.review.status, tone: VARIANT_TONE[statusVariant(d.review.status)] };
  if (employeeRound(d.status)) return { text: s.shared.status[d.status] ?? d.status, tone: "grey" };
  if (d.awaiting_declaration) return { text: t.waitingConfirm, tone: "amber" };
  if (d.can_deep_dive) return { text: t.step1, tone: "blue" };
  if (d.pending_question) return { text: t.waitingAnswer, tone: "amber" };
  return { text: t.ready, tone: "green" };
}

const LEVEL_TONE: Record<number, Tone> = { 1: "green", 2: "amber", 3: "red" };

export function ReviewDetailView({ d }: { d: Detail }) {
  const s = useReviewStrings();
  const t = s.detail;
  const ago = useAgo();
  const answered = useMemo(() => d.rows.filter((r) => !isPending(r)), [d.rows]);
  const groups = useMemo(() => waitingGroups(d, t), [d, t]);
  const waitCount = groups.reduce((n, [, items]) => n + items.length, 0);
  const [tab, setTab] = useState<DetailTab>("answers");
  const detailsRef = useRef<HTMLDivElement>(null);
  const show = (to: DetailTab) => {
    setTab(to);
    detailsRef.current?.scrollIntoView?.({ behavior: "smooth", block: "start" });
  };
  const events = useMemo(
    () => [...d.history].reverse().map((e) => ({ at: e.at, text: eventText(e, d, s) })),
    [d, s],
  );
  const c = d.classification;
  const platform = c?.status === "done" ? c.result?.recommended_platform : undefined;
  // Step 1 of a Power Platform / AWS idea: the brief is about whether to open the deep dive.
  const step1 = d.phase === 1 && !!platform && platform !== "COPILOT_AGENT" && !d.review;
  const ready = readiness(d, s);
  const similarCount = d.similar?.items.length ?? 0;
  const strongSimilar = d.similar?.items.some((x) => x.strength === "strong") ?? false;
  const [pdfBusy, setPdfBusy] = useState(false);
  const pdf = async () => {
    setPdfBusy(true);
    try {
      const { url } = await api.interviewPdf(d.initiative_id);
      window.open(url, "_blank", "noopener");
    } catch (e) {
      toast.error(t.header.pdfFailed, { description: errText(e) });
    } finally {
      setPdfBusy(false);
    }
  };

  return (
    <div className="mx-auto max-w-6xl space-y-4" data-testid="review-detail">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 space-y-1">
          <h2 className="text-lg font-semibold leading-tight" dir="auto">
            {d.title}
          </h2>
          <p className="text-muted-foreground" dir="auto">
            {d.initiative_id} · {d.owner.name ?? d.owner.email} {d.department && <>· {d.department}</>}
            {d.submitted_at && <>{t.header.submitted(ago(d.submitted_at))}</>}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Chip tone={ready.tone} data-testid="readiness">
            {ready.text}
          </Chip>
          {d.tier !== null && (
            <Chip tone={LEVEL_TONE[d.tier] ?? "blue"} data-testid="suggested-level">
              {d.tier_override ? t.header.levelChanged(d.tier) : t.header.suggestedLevel(d.tier)}
              {d.tier_provisional && !d.tier_override ? t.header.provisional : ""}
            </Chip>
          )}
          {d.tier_override && d.tier_computed !== d.tier && <Chip tone="grey">{t.header.computed(d.tier_computed)}</Chip>}
          {similarCount > 0 && (
            <button
              type="button"
              className="rounded-full focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              onClick={() => show("similar")}
              data-testid="similar-chip"
            >
              <Chip tone={strongSimilar ? "amber" : "blue"}>{t.similar.headerChip(similarCount)}</Chip>
            </button>
          )}
          <Button variant="outline" size="sm" onClick={() => void pdf()} disabled={pdfBusy}>
            <Download /> PDF
          </Button>
        </div>
      </header>

      <FlowTracker d={d} />

      {step1 ? <IdeaBrief d={d} /> : <DecisionBrief d={d} events={events} onShow={show} />}

      <DecideBox key={`${d.initiative_id}-${d.status}-${d.review?.at ?? ""}`} d={d} />

      <SignoffPanel d={d} />

      <div ref={detailsRef} className="scroll-mt-4">
        <Card className="p-4 text-sm" data-testid="review-details">
          <Segmented
            label={t.tabs.label}
            options={[
              { value: "answers", label: t.tabs.answers(answered.length) },
              { value: "waiting", label: t.tabs.waiting(waitCount) },
              { value: "platform", label: c?.status === "pending" ? t.tabs.platformPending : t.tabs.platform },
              {
                value: "similar",
                label: d.similar?.status === "pending" ? t.tabs.similarPending : t.tabs.similar(similarCount),
              },
              { value: "level", label: t.tabs.level },
              { value: "activity", label: t.tabs.activity(d.history.length) },
            ]}
            value={tab}
            onChange={(v) => setTab(v as DetailTab)}
            className="mb-4 flex flex-wrap"
          />
          {tab === "answers" && <AnswersList rows={answered} />}
          {tab === "waiting" && <WaitingList d={d} groups={groups} />}
          {tab === "platform" && <PlatformTab d={d} />}
          {tab === "similar" && <SimilarPanel d={d} />}
          {tab === "level" && <LevelPanel d={d} />}
          {tab === "activity" && <ActivityList d={d} />}
        </Card>
      </div>
    </div>
  );
}
