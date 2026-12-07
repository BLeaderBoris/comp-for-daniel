/* The approval procedure of the governance policy (Appendix D, B.4) in the decision box:
 * - StageTrack: BU AI Champion → AI CoE → AI Committee → Steering → Decided, with the current step marked.
 * - RecordFields: the decision record the CoE fills in (D.4): delivery model, scope, next stage, review date,
 *   IT / CoE resources, the limited pilot's terms (D.3), and the Committee's meeting date.
 * - RecordSummary: the same record, read-only, under the current decision.
 * - SteeringPanel: the Strategic Steering Committee's priority (B.4), recorded by the CoE.
 * The Committee and the Steering Committee have no role in the app: the CoE records their decisions. */
import { useState } from "react";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Segmented } from "@/components/ui/segmented";
import { useReviewStrings } from "./i18n";
import type { DecisionRecord, DeliveryModel, NextStage, PilotTerms, Stage, Steering } from "./types";

const STAGES: Stage[] = ["champion", "coe", "committee", "steering", "decided"];
const DELIVERY: DeliveryModel[] = ["bu_led", "champion_led", "coe_led"];
const NEXT: NextStage[] = ["research", "design", "development", "testing", "launch"];
const PILOT_KEYS: (keyof PilotTerms)[] = ["scope", "duration", "users", "data_boundary", "success_criteria"];
/** Decisions that let it go ahead, and so carry the decision record. */
export const GO_AHEAD = new Set(["approve", "conditional", "limited_pilot"]);

const inputCls =
  "h-9 w-full rounded-md border bg-background px-3 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring";

export function StageTrack({ stage }: { stage: Stage }) {
  const t = useReviewStrings().detail.stage;
  const at = STAGES.indexOf(stage);
  return (
    <ol aria-label={t.aria} className="flex flex-wrap items-center gap-1 text-xs" data-testid="stage-track">
      {STAGES.map((s, i) => (
        <li key={s} className="flex items-center gap-1">
          <span
            aria-current={i === at ? "step" : undefined}
            className={cn(
              "rounded-full border px-2 py-0.5",
              i === at && "border-primary bg-primary/10 font-semibold text-primary",
              i < at && "text-muted-foreground",
              i > at && "border-dashed text-muted-foreground",
            )}
          >
            {t[s]}
          </span>
          {i < STAGES.length - 1 && <span className="text-muted-foreground">›</span>}
        </li>
      ))}
    </ol>
  );
}

export type RecordState = {
  delivery_model: DeliveryModel | "";
  scope: string;
  next_stage: NextStage | "";
  review_date: string;
  needs_resources: boolean;
  meeting_date: string;
  pilot: PilotTerms;
};

export const emptyRecord = (): RecordState => ({
  delivery_model: "",
  scope: "",
  next_stage: "",
  review_date: "",
  needs_resources: false,
  meeting_date: "",
  pilot: { scope: "", duration: "", users: "", data_boundary: "", success_criteria: "" },
});

/** Everything the server requires for this decision is filled in. */
export function recordReady(decision: string, atCommittee: boolean, r: RecordState) {
  if (atCommittee && !r.meeting_date) return false;
  if (decision === "limited_pilot") return PILOT_KEYS.every((k) => r.pilot[k].trim());
  return true;
}

/** What is sent with the decision: only the fields that apply (the server sets `body` itself). */
export function toRecord(decision: string, atCommittee: boolean, coe: boolean, r: RecordState): DecisionRecord {
  const out: DecisionRecord = {};
  if (atCommittee) out.meeting_date = r.meeting_date;
  if (coe && GO_AHEAD.has(decision)) {
    if (r.delivery_model) out.delivery_model = r.delivery_model;
    if (r.scope.trim()) out.scope = r.scope.trim();
    if (r.next_stage) out.next_stage = r.next_stage;
    if (r.review_date) out.review_date = r.review_date;
    out.needs_resources = r.needs_resources;
  }
  if (decision === "limited_pilot")
    out.pilot = Object.fromEntries(PILOT_KEYS.map((k) => [k, r.pilot[k].trim()])) as PilotTerms;
  return out;
}

export function RecordFields({
  decision,
  atCommittee,
  coe,
  value,
  onChange,
}: {
  decision: string;
  atCommittee: boolean;
  coe: boolean;
  value: RecordState;
  onChange: (r: RecordState) => void;
}) {
  const t = useReviewStrings().detail.record;
  const set = (patch: Partial<RecordState>) => onChange({ ...value, ...patch });
  const goAhead = coe && GO_AHEAD.has(decision);
  if (!atCommittee && !goAhead) return null;
  return (
    <div className="space-y-3 rounded-md border p-3" data-testid="record-fields">
      {atCommittee && (
        <label className="block space-y-1">
          <span className="font-medium">{t.meetingDate}</span>
          <input
            type="date"
            className={inputCls}
            aria-label={t.meetingDate}
            value={value.meeting_date}
            onChange={(e) => set({ meeting_date: e.target.value })}
          />
        </label>
      )}
      {goAhead && (
        <>
          <Segmented
            label={t.delivery}
            options={DELIVERY.map((m) => ({ value: m, label: t.deliveryModel[m] }))}
            value={value.delivery_model}
            onChange={(v) => set({ delivery_model: v as DeliveryModel, needs_resources: value.needs_resources || v === "coe_led" })}
            className="flex w-full"
          />
          {decision === "limited_pilot" && (
            <fieldset className="space-y-2" data-testid="pilot-terms">
              <legend className="mb-1 font-semibold">{t.pilotTitle}</legend>
              {PILOT_KEYS.map((k) => (
                <label key={k} className="block space-y-1">
                  <span className="text-xs font-medium">{t.pilot[k]}</span>
                  <input
                    className={inputCls}
                    aria-label={t.pilot[k]}
                    dir="auto"
                    value={value.pilot[k]}
                    onChange={(e) => set({ pilot: { ...value.pilot, [k]: e.target.value } })}
                  />
                </label>
              ))}
            </fieldset>
          )}
          <label className="block space-y-1">
            <span className="font-medium">
              {t.scope} <span className="font-normal text-muted-foreground">{t.scopeHint}</span>
            </span>
            <input
              className={inputCls}
              aria-label={t.scope}
              dir="auto"
              value={value.scope}
              onChange={(e) => set({ scope: e.target.value })}
            />
          </label>
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="block space-y-1">
              <span className="font-medium">{t.nextStage}</span>
              <select
                className={inputCls}
                aria-label={t.nextStage}
                value={value.next_stage}
                onChange={(e) => set({ next_stage: e.target.value as NextStage | "" })}
              >
                <option value="">—</option>
                {NEXT.map((s) => (
                  <option key={s} value={s}>
                    {t.stages[s]}
                  </option>
                ))}
              </select>
            </label>
            <label className="block space-y-1">
              <span className="font-medium">{t.reviewDate}</span>
              <input
                type="date"
                className={inputCls}
                aria-label={t.reviewDate}
                value={value.review_date}
                onChange={(e) => set({ review_date: e.target.value })}
              />
            </label>
          </div>
          <label className="flex items-start gap-2.5">
            <input
              type="checkbox"
              className="mt-0.5 size-4 shrink-0 accent-primary"
              checked={value.needs_resources}
              onChange={(e) => set({ needs_resources: e.target.checked })}
            />
            <span>{t.needsResources}</span>
          </label>
        </>
      )}
    </div>
  );
}

export function RecordSummary({ review }: { review: DecisionRecord }) {
  const t = useReviewStrings().detail.record;
  const parts = [
    review.body === "committee" && review.meeting_date ? t.byCommittee(review.meeting_date) : null,
    review.delivery_model ? t.summaryDelivery(t.deliveryModel[review.delivery_model]) : null,
    review.scope ?? null,
    review.next_stage ? t.summaryNext(t.stages[review.next_stage]) : null,
    review.review_date ? t.summaryReview(review.review_date) : null,
  ].filter(Boolean);
  return (
    <div className="mt-1 space-y-1 text-muted-foreground" data-testid="decision-record">
      {parts.length > 0 && <p>{parts.join(" · ")}</p>}
      {review.pilot && (
        <ul className="list-disc ps-4">
          {PILOT_KEYS.map((k) => (
            <li key={k}>
              {t.pilot[k]}: {review.pilot?.[k]}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function SteeringPanel({
  steering,
  canPrioritize,
  pending,
  onSave,
}: {
  steering: Steering;
  canPrioritize: boolean;
  pending: boolean;
  onSave: (priority: string, quarter: string, note: string) => void;
}) {
  const t = useReviewStrings().detail.steering;
  const [priority, setPriority] = useState(steering.priority ?? "");
  const [quarter, setQuarter] = useState(steering.quarter ?? "");
  const [note, setNote] = useState("");
  const done = steering.status === "prioritized";
  return (
    <div className="space-y-2 rounded-md border p-3" data-testid="steering" dir="auto">
      <p className="font-semibold">{t.title}</p>
      {done && steering.priority ? (
        <p>{t.done(t.priorities[steering.priority], steering.quarter ?? null)}</p>
      ) : (
        <p className="text-muted-foreground">{canPrioritize ? t.waiting : t.waitingChampion}</p>
      )}
      {canPrioritize && (
        <>
          <Segmented
            label={t.priority}
            options={["high", "medium", "low"].map((p) => ({ value: p, label: t.priorities[p] }))}
            value={priority}
            onChange={setPriority}
            className="flex w-full"
          />
          <div className="grid gap-2 sm:grid-cols-2">
            <input
              className={inputCls}
              aria-label={t.quarter}
              placeholder={t.quarterPlaceholder}
              value={quarter}
              onChange={(e) => setQuarter(e.target.value)}
            />
            <input
              className={inputCls}
              aria-label={t.note}
              placeholder={t.note}
              dir="auto"
              value={note}
              onChange={(e) => setNote(e.target.value)}
            />
          </div>
          <Button variant="outline" disabled={pending || !priority} onClick={() => onSave(priority, quarter, note)}>
            {t.save}
          </Button>
        </>
      )}
    </div>
  );
}
