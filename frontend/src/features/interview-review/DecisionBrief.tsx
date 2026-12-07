/* The decision brief: one screen of what a reviewer needs to decide, above the decision box and the full answer list.
 * Two versions: after step 1 of a Power Platform / AWS idea
 * (`IdeaBrief`: should the deep dive be opened?) and when a decision is due (`DecisionBrief`). Everything is read from
 * the review detail the API already returns; numbers are the employee's own estimates and are labelled so. */
import { useEffect, useMemo, type ReactNode } from "react";
import { cn } from "@/lib/utils";
import { Card } from "@/components/ui/primitives";
import { localeOf, useLang, type Lang } from "@/features/interview/i18n";
import { REVIEW_STRINGS, useReviewStrings, type ReviewStrings } from "./i18n";
import type { ReviewDetail as Detail, ReviewRow } from "./types";

const WORKING_WEEKS = 46; // the default pack's working weeks a year (the ROI card uses the same)
const GUESSED = new Set(["inferred", "needs_confirmation"]);
const WAITING = new Set(["routed", "unsure"]);
/** The server's "not sure" in either language (its answers follow the console language). */
const NOT_SURE = /^(not sure|לא בטוח|עוד לא בטוח)/i;

type ShowTab = "answers" | "waiting" | "platform" | "level" | "activity";

const rowOf = (d: Detail, qid: string): ReviewRow | undefined => d.rows.find((r) => r.question_id === qid);
const valueOf = (d: Detail, qid: string): string | undefined => {
  const v = rowOf(d, qid)?.value?.trim();
  return v && !NOT_SURE.test(v) ? v : undefined;
};
/** A number only when the whole answer is one (the ROI card sends plain numbers; typed answers are free text). */
const num = (v: string | undefined): number | undefined => {
  const t = v?.replace(/,/g, "").trim();
  if (!t || !/^\d+(\.\d+)?$/.test(t)) return undefined;
  const n = Number(t);
  return n > 0 ? n : undefined;
};
const fmtIn = (n: number, lang: Lang) => Math.round(n).toLocaleString(localeOf(lang));
const resultOf = (d: Detail) => (d.classification?.status === "done" ? (d.classification.result ?? null) : null);

/** The brief's strings, number formatting and platform names in the console language. */
function useBrief() {
  const lang = useLang();
  const s = useReviewStrings();
  return {
    t: s.brief,
    fmt: (n: number) => fmtIn(n, lang),
    platformName: (p: string) => s.shared.platform[p] ?? p,
  };
}

/** The mock-up's pill colours (green, amber, red, blue, grey). */
export type Tone = "green" | "amber" | "red" | "blue" | "grey";
const TONE: Record<Tone, string> = {
  green: "bg-success/10 text-success",
  amber: "bg-warning/10 text-warning",
  red: "bg-destructive/10 text-destructive",
  blue: "bg-primary/10 text-primary",
  grey: "bg-muted text-foreground",
};

export function Chip({
  tone,
  pill = true,
  className,
  children,
  ...rest
}: { tone: Tone; pill?: boolean; className?: string; children: ReactNode } & Record<`data-${string}`, string>) {
  return (
    <span
      className={cn(
        "inline-flex items-center whitespace-nowrap text-sm font-semibold",
        pill ? "rounded-full px-3 py-1" : "rounded-md px-2 py-0.5",
        TONE[tone],
        className,
      )}
      {...rest}
    >
      {children}
    </span>
  );
}

function BriefCard({
  title,
  note,
  children,
  testId,
  className,
}: {
  title: string;
  note?: string;
  children: ReactNode;
  testId: string;
  className?: string;
}) {
  return (
    <Card
      className={cn("flex min-w-0 flex-col gap-3 rounded-lg p-4 text-sm", className)}
      data-testid={testId}
    >
      <h3 className="text-xs font-semibold uppercase tracking-[0.06em] text-muted-foreground">
        {title}
        {note && <span className="font-medium normal-case tracking-normal">· {note}</span>}
      </h3>
      {children}
    </Card>
  );
}

function MoreLink({ children, onClick }: { children: ReactNode; onClick?: () => void }) {
  if (!onClick) return null;
  return (
    <button type="button" className="self-start text-sm text-primary underline-offset-2 hover:underline" onClick={onClick}>
      {children}
    </button>
  );
}

function Ask({ d, title, quote = false }: { d: Detail; title?: string; quote?: boolean }) {
  const { t, fmt, platformName } = useBrief();
  const idea = valueOf(d, "BP1") ?? d.title;
  const c = resultOf(d);
  const facts = [
    valueOf(d, "US3"),
    valueOf(d, "US1") && t.usedBy(valueOf(d, "US1")!),
    num(valueOf(d, "US2")) && t.people(valueOf(d, "US2")!),
    !quote && c && `${platformName(c.recommended_platform)}${c.platform_option ? `: ${c.platform_option}` : ""}`,
    num(valueOf(d, "CR1")) && t.budgetAbout(fmt(num(valueOf(d, "CR1"))!)),
  ].filter(Boolean) as string[];
  return (
    <BriefCard title={title ?? t.ask} testId="brief-ask">
      <p className="text-lg font-semibold leading-snug" dir="auto">
        {quote ? t.quote(idea) : idea}
      </p>
      {facts.length > 0 && (
        <p className="text-muted-foreground" dir="auto">
          {facts.join(" · ")}
        </p>
      )}
    </BriefCard>
  );
}

function Bar({ label, value, max, tone }: { label: string; value: number; max: number; tone: "value" | "cost" }) {
  const { fmt } = useBrief();
  return (
    <div className="space-y-1">
      <div className="flex justify-between text-sm">
        <span>{label}</span>
        <span className="font-semibold">{fmt(value)}</span>
      </div>
      <div className="h-2.5 rounded-full bg-border">
        <div
          className={cn("h-2.5 rounded-full", tone === "value" ? "bg-primary" : "bg-warning")}
          style={{ width: `${Math.max(3, Math.min(100, (value / max) * 100))}%` }}
        />
      </div>
    </div>
  );
}

function Value({ d }: { d: Detail }) {
  const { t, fmt } = useBrief();
  const people = num(valueOf(d, "US2"));
  const hours = num(valueOf(d, "VL2"));
  const raw = num(valueOf(d, "VL3"));
  const share = raw === undefined ? undefined : raw > 1 ? raw / 100 : raw;
  const value = num(valueOf(d, "VL4"));
  const budget = num(valueOf(d, "CR1"));
  const saved = people && hours && share ? people * hours * share * WORKING_WEEKS : undefined;
  if (!saved && !value && !budget) {
    return (
      <BriefCard title={t.roi} testId="brief-value">
        <p className="text-muted-foreground">{t.noNumbers}</p>
      </BriefCard>
    );
  }
  const max = Math.max(value ?? 0, budget ?? 0, 1);
  return (
    <BriefCard title={t.roi} note={t.estimates} testId="brief-value">
      <div className="grid grid-cols-2 gap-3">
        <div>
          <div className="text-xs text-muted-foreground">{t.hoursSaved}</div>
          <div className="text-2xl font-semibold leading-tight">{saved ? fmt(saved) : "–"}</div>
          {saved && (
            <div className="text-xs text-muted-foreground">
              {t.formula(people!, hours!, Math.round(share! * 100), WORKING_WEEKS)}
            </div>
          )}
        </div>
        <div>
          <div className="text-xs text-muted-foreground">{t.valueYear}</div>
          <div className="text-2xl font-semibold leading-tight">{value ? `≈ ${fmt(value)}` : "–"}</div>
        </div>
      </div>
      {value && <Bar label={t.value} value={value} max={max} tone="value" />}
      {budget ? (
        <Bar label={t.budgetAsked} value={budget} max={max} tone="cost" />
      ) : (
        <p className="text-xs text-muted-foreground">{t.noBudget}</p>
      )}
      {valueOf(d, "VL5") && (
        <p className="text-xs text-muted-foreground">{t.employeeSure(valueOf(d, "VL5")!)}</p>
      )}
    </BriefCard>
  );
}

function Recommendation({ d, onShow }: { d: Detail; onShow?: (t: ShowTab) => void }) {
  const { t, platformName } = useBrief();
  const c = d.classification;
  const r = resultOf(d);
  return (
    <BriefCard title={t.recommendation} testId="brief-recommendation">
      {!c ? (
        <p className="text-muted-foreground">{t.appearsOnce}</p>
      ) : c.status === "pending" ? (
        <p className="text-muted-foreground">{t.workingOut}</p>
      ) : !r ? (
        <p className="text-muted-foreground">{t.noRecommendation}</p>
      ) : (
        <>
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <span className="text-lg font-semibold">{platformName(r.recommended_platform)}</span>
            <Chip tone="blue">{t.scoreChip(r.scores?.[r.recommended_platform] ?? "–", r.confidence)}</Chip>
          </div>
          {r.platform_option && (
            <p className="font-medium" dir="auto">
              {r.platform_option}
            </p>
          )}
          {r.recommended_platform === "AWS_CUSTOM_APP" && (r.aws_services?.length ?? 0) > 0 && (
            <p className="text-muted-foreground" dir="auto" data-testid="brief-aws-services">
              {t.onAws((r.aws_services ?? []).map((s) => s.service).join(" · "))}
            </p>
          )}
          {Object.keys(r.why_not_others ?? {}).length > 0 && (
            <ul className="list-disc space-y-1 ps-5 text-foreground">
              {Object.entries(r.why_not_others).map(([p, why]) => (
                <li key={p} dir="auto">
                  <span className="font-medium">{t.notPlatform(platformName(p))}</span>{" "}
                  <bdi>{why.length > 140 ? `${why.slice(0, 137)}…` : why}</bdi>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
      <MoreLink onClick={onShow && (() => onShow("platform"))}>{t.fullRecommendation}</MoreLink>
    </BriefCard>
  );
}

const RISK_TONE: Record<number, Tone> = { 3: "red", 2: "amber", 1: "green" };

function Risk({ d, onShow }: { d: Detail; onShow?: (t: ShowTab) => void }) {
  const { t } = useBrief();
  const criteria = [...d.criteria].sort((a, b) => b.level - a.level);
  return (
    <BriefCard title={t.riskTitle} testId="brief-risk">
      <ul className="space-y-2.5">
        {criteria.map((c) => {
          const level = RISK_TONE[c.level] ? c.level : 1;
          return (
            <li key={c.criterion} className="flex items-center justify-between gap-3" title={c.reason ?? undefined}>
              <span className="min-w-0" dir="auto">
                {c.criterion}
              </span>
              <Chip tone={RISK_TONE[level]} pill={false} className="shrink-0">
                {t.risk[level]}
                {c.provisional ? t.toConfirm : ""}
              </Chip>
            </li>
          );
        })}
      </ul>
      {d.tier_override && (
        <p className="text-xs" dir="auto">
          {t.levelChanged(d.tier_override.tier, d.tier_override.by.name ?? "", d.tier_override.reason)}
        </p>
      )}
      <MoreLink onClick={onShow && (() => onShow("level"))}>{t.whyLevel}</MoreLink>
    </BriefCard>
  );
}

function Unsettled({ d, onShow }: { d: Detail; onShow?: (t: ShowTab) => void }) {
  const { t } = useBrief();
  const confirmed = d.rows.filter((r) => r.status === "confirmed").length;
  const guessed = d.rows.filter((r) => GUESSED.has(r.status));
  const waiting = d.rows.filter((r) => WAITING.has(r.status));
  const shown: { r: ReviewRow; tag: string; tone: string }[] = [
    ...guessed.slice(0, 4).map((r) => ({ r, tag: t.guessed, tone: "text-warning" })),
    ...waiting.slice(0, 2).map((r) => ({
      r,
      tag: r.owner ? t.asked(r.owner === "it" ? "IT" : r.owner.replace(/_/g, " ")) : t.notSure,
      tone: "text-primary",
    })),
  ];
  const answered = d.rows.length - waiting.length;
  return (
    <BriefCard title={t.unsettled} testId="brief-unsettled">
      <div className="flex flex-wrap gap-x-4 gap-y-1">
        <span>
          <strong className="text-xl">{confirmed}</strong>{" "}
          <span className="text-muted-foreground">{t.confirmedByEmployee}</span>
        </span>
        <span>
          <strong className="text-xl">{guessed.length}</strong>{" "}
          <span className="text-muted-foreground">{t.guessedNotChecked}</span>
        </span>
        <span>
          <strong className="text-xl">{waiting.length}</strong>{" "}
          <span className="text-muted-foreground">{t.waitingOnSomeone}</span>
        </span>
      </div>
      {shown.length > 0 && (
        <ul className="flex flex-col">
          {shown.map(({ r, tag, tone }) => (
            <li key={r.question_id} className="flex items-start justify-between gap-3 border-t border-muted py-2" dir="auto">
              <span className="min-w-0">
                {r.label}
                {r.value && (
                  <>
                    : <span className="font-medium">{r.value}</span>
                  </>
                )}
              </span>
              <span className={cn("shrink-0 text-sm font-semibold", tone)}>{tag}</span>
            </li>
          ))}
        </ul>
      )}
      <MoreLink onClick={onShow && (() => onShow("answers"))}>{t.showAll(answered)}</MoreLink>
    </BriefCard>
  );
}

const SEEN_KEY = (id: string) => `ab.review.seen.${id}`;

/** When this reviewer last opened this initiative (this browser only), so new activity can be marked. */
function useLastSeen(id: string): string | null {
  const prev = useMemo(() => {
    try {
      return localStorage.getItem(SEEN_KEY(id));
    } catch {
      return null;
    }
  }, [id]);
  useEffect(() => {
    try {
      localStorage.setItem(SEEN_KEY(id), new Date().toISOString());
    } catch {
      /* private window: nothing to remember */
    }
  }, [id]);
  return prev;
}

function Changes({
  d,
  events,
  onShow,
}: {
  d: Detail;
  events: { at: string; text: string }[];
  onShow?: (t: ShowTab) => void;
}) {
  const { t } = useBrief();
  const seen = useLastSeen(d.initiative_id);
  const shown = events.slice(0, 5);
  return (
    <BriefCard title={seen ? t.changedSince : t.latestActivity} testId="brief-activity">
      {shown.length === 0 ? (
        <p className="text-muted-foreground">{t.nothingYet}</p>
      ) : (
        <ul className="space-y-2.5">
          {shown.map((e, i) => {
            const fresh = !!seen && e.at > seen;
            return (
              <li key={`${e.at}-${i}`} className="flex gap-3">
                <span className="w-20 shrink-0 text-muted-foreground">{t.ago(e.at)}</span>
                <span className={cn("min-w-0", fresh && "font-medium")} dir="auto">
                  {e.text}
                  {fresh && <span className="ms-2 text-xs font-semibold text-primary">{t.isNew}</span>}
                </span>
              </li>
            );
          })}
        </ul>
      )}
      <MoreLink onClick={onShow && (() => onShow("activity"))}>{t.fullActivity}</MoreLink>
    </BriefCard>
  );
}

/** A decision is due: the ask, then value / recommendation / risk, then what isn't settled and what changed. */
export function DecisionBrief({
  d,
  events,
  onShow,
}: {
  d: Detail;
  events: { at: string; text: string }[];
  onShow?: (t: ShowTab) => void;
}) {
  return (
    <div className="space-y-4" data-testid="decision-brief">
      <Ask d={d} />
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        <Value d={d} />
        <Recommendation d={d} onShow={onShow} />
        <Risk d={d} onShow={onShow} />
      </div>
      <div className="grid gap-4 md:grid-cols-2">
        <Unsettled d={d} onShow={onShow} />
        <Changes d={d} events={events} onShow={onShow} />
      </div>
    </div>
  );
}

/** After step 1 of a Power Platform / AWS idea: what we know, why it needs the deep dive, and what that covers. */
export function IdeaBrief({ d }: { d: Detail }) {
  const { t, platformName } = useBrief();
  const known = d.rows.filter((r) => r.value && !WAITING.has(r.status) && r.question_id !== "BP1").slice(0, 7);
  const r = resultOf(d);
  const topics = d.deep_dive_topics ?? [];
  const questions = topics.reduce((n, x) => n + x.items.length, 0);
  return (
    <div className="space-y-4" data-testid="idea-brief">
      <Ask d={d} title={t.ideaInWords} quote />
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        <BriefCard title={t.knownFromStep1} testId="brief-known">
          {known.length === 0 ? (
            <p className="text-muted-foreground">{t.onlyIdea}</p>
          ) : (
            <ul className="space-y-2">
              {known.map((row) => (
                <li key={row.question_id} className="flex justify-between gap-3" dir="auto">
                  <span className="text-muted-foreground">{row.label}</span>
                  <span className="text-end font-medium">{row.value}</span>
                </li>
              ))}
            </ul>
          )}
        </BriefCard>
        <BriefCard title={t.whyDeepDive} testId="brief-why">
          {r && (
            <p className="text-base font-semibold" dir="auto">
              {t.firstRead} {platformName(r.recommended_platform)}
              {r.platform_option && <span className="font-normal text-muted-foreground"> · {r.platform_option}</span>}
            </p>
          )}
          <ul className="list-disc space-y-1.5 ps-5 text-foreground">
            <li>{t.needsTechnical}</li>
            {(r?.missing_information ?? []).slice(0, 3).map((m) => (
              <li key={m} dir="auto">
                {m}
              </li>
            ))}
          </ul>
          <p className="text-xs text-muted-foreground">{t.confirmedLater}</p>
        </BriefCard>
        <BriefCard title={t.deepDiveCovers} testId="deep-dive-topics">
          {topics.length === 0 ? (
            <p className="text-muted-foreground">{t.deepDiveDefault}</p>
          ) : (
            <ul className="flex flex-wrap gap-2">
              {topics.map((x) => (
                <li key={x.topic} className="rounded-full bg-muted px-2.5 py-1" title={x.items.join(" · ")} dir="auto">
                  {x.topic}
                </li>
              ))}
            </ul>
          )}
          <p className="text-xs text-muted-foreground">
            {questions > 0 ? t.aboutQuestions(questions) : ""}
            {t.technicalNote}
          </p>
        </BriefCard>
      </div>
    </div>
  );
}

/**
 * Conditions to suggest with an approval, from what the employee said: their own limits, the kill switch, the
 * smallest access, a check on its actions when nobody reviews them, and personal data. Plain text, editable, in the
 * console language (`s`, English by default).
 */
export function suggestedConditions(d: Detail, s: ReviewStrings = REVIEW_STRINGS.en): string[] {
  const t = s.brief;
  const out: string[] = [];
  const limits = valueOf(d, "ST7");
  if (limits) out.push(t.condLimits(limits.replace(/\s+/g, " ").slice(0, 200)));
  const stop = valueOf(d, "M6.5");
  if (stop) out.push(t.condStop(stop.replace(/\s+/g, " ").slice(0, 160)));
  const access = valueOf(d, "M6.2");
  if (access) out.push(t.condAccess(access.replace(/\s+/g, " ").slice(0, 160)));
  // The answers come back in the console language: match the English and the Hebrew option labels.
  const acts = /act|decide|מבצע|מחליט/i.test(valueOf(d, "AU1") ?? "");
  if (acts && /^(no|לא$)/i.test(valueOf(d, "AU2") ?? "")) out.push(t.condSample);
  if (/^(yes|כן)/i.test(valueOf(d, "SN1") ?? "")) out.push(t.condPersonal);
  return out;
}
