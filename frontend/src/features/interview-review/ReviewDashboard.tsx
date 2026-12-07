/* The reviewers' overview: what the review tab shows when no initiative is open. A top-down
 * view of every initiative in scope: what needs a reviewer now, what is with employees, the pipeline, levels, platforms, the value
 * asked for (the employees' estimates) and recent decisions. Built from the review queue only (`all`). */
import { useMemo, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { RefreshCw } from "lucide-react";
import { api } from "@/lib/api";
import { useSearchParams } from "react-router-dom";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Card, Skeleton } from "@/components/ui/primitives";
import { formatNum, relativeTime, useLang } from "@/features/interview/i18n";
import { Chip, type Tone } from "./DecisionBrief";
import { useReviewStrings, type ReviewStrings } from "./i18n";
import { reviewKeys } from "./reviewText";
import type { ReviewListItem } from "./types";

const DAY_MS = 86_400_000;
const DEFAULT_SLA_DAYS = 10;
const RECENT_DAYS = 30;
const DECIDED = new Set(["approved", "conditional", "pilot", "pilot_approved", "rejected", "deferred"]);

/** Where an initiative is, from the reviewer's point of view. */
export type Stage =
  | "decide"          // a reviewer decides
  | "open_deep_dive"  // a reviewer opens the deep dive (Power Platform / AWS, step 1)
  | "confirm"         // the employee hasn't clicked "I confirm"
  | "answer"          // the employee owes an answer to a reviewer's question
  | "deep_dive"       // the employee is answering the deep dive
  | "updating"        // the employee reopened it
  | "decided"
  | "other";          // another process

/** Whether the stage is the reviewer's move (the labels are in strings/dashboard.ts). */
export const STAGE_MINE: Record<Stage, boolean> = {
  decide: true,
  open_deep_dive: true,
  confirm: false,
  answer: false,
  deep_dive: false,
  updating: false,
  decided: false,
  other: false,
};
const PIPELINE: Stage[] = ["confirm", "open_deep_dive", "deep_dive", "updating", "answer", "decide", "decided"];

export function stageOfItem(it: ReviewListItem): Stage {
  if (it.status === "out_of_scope") return "other";
  if (it.decision || DECIDED.has(it.status)) return "decided";
  if (it.status === "deep_dive") return "deep_dive";
  if (it.status === "reopened") return "updating";
  if (it.confirmed === false) return "confirm";
  if (it.pending_question) return "answer";
  if (it.phase === 1 && it.platform && it.platform !== "COPILOT_AGENT") return "open_deep_dive";
  return "decide";
}

const daysSince = (iso: string | null | undefined, now: number) =>
  iso ? Math.max(0, Math.floor((now - Date.parse(iso)) / DAY_MS)) : 0;
const LEVEL_TONE: Record<number, Tone> = { 1: "green", 2: "amber", 3: "red" };
const DECISION_TONE: Record<string, Tone> = {
  approved: "green",
  pilot: "green",
  conditional: "amber",
  deferred: "amber",
  rejected: "red",
};
const platformName = (t: ReviewStrings, p: string | null | undefined) =>
  p ? (t.shared.platform[p] ?? p) : t.shared.platformUnknown;

function Panel({
  title,
  note,
  children,
  className,
  testId,
}: {
  title: string;
  note?: string;
  children: ReactNode;
  className?: string;
  testId?: string;
}) {
  return (
    <Card
      className={cn("flex min-w-0 flex-col gap-3 rounded-lg p-4 text-sm", className)}
      data-testid={testId}
    >
      <h3 className="text-xs font-semibold uppercase tracking-[0.06em] text-muted-foreground">
        {title}
        {note && <span className="font-medium normal-case tracking-normal"> · {note}</span>}
      </h3>
      {children}
    </Card>
  );
}

function Stat({
  id,
  label,
  value,
  sub,
  alert,
}: {
  id: string;
  label: string;
  value: number;
  sub?: string;
  alert?: boolean;
}) {
  return (
    <Card className="flex min-w-0 flex-col gap-1 rounded-lg px-5 py-4" data-testid={`stat-${id}`}>
      <span className="text-sm text-muted-foreground">{label}</span>
      <span className={cn("text-2xl font-semibold leading-tight", alert && value > 0 && "text-destructive")}>{value}</span>
      {sub && <span className="text-xs text-muted-foreground">{sub}</span>}
    </Card>
  );
}

function Bars({ rows }: { rows: { label: string; value: number; tone?: string }[] }) {
  const max = Math.max(1, ...rows.map((r) => r.value));
  return (
    <ul className="space-y-2.5">
      {rows.map((r) => (
        <li key={r.label} className="space-y-1">
          <div className="flex justify-between gap-3 text-sm">
            <span className="min-w-0 truncate" dir="auto">
              {r.label}
            </span>
            <span className="font-semibold">{r.value}</span>
          </div>
          {/* A block-level fill starts at the inline start, so the bars grow from the right in Hebrew. */}
          <div className="h-2 rounded-full bg-border">
            <div
              className={cn("h-2 rounded-full", r.tone ?? "bg-primary")}
              style={{ width: `${r.value ? Math.max(3, (r.value / max) * 100) : 0}%` }}
            />
          </div>
        </li>
      ))}
    </ul>
  );
}

/** Open one initiative in the review console (?initiative=<id>). */
function useOpen() {
  const [, setSearch] = useSearchParams();
  return (id: string) => setSearch({ initiative: id });
}

function NeedsYou({ items, now }: { items: ReviewListItem[]; now: number }) {
  const open = useOpen();
  const t = useReviewStrings();
  const o = t.dashboard.overview;
  if (!items.length)
    return (
      <Panel title={o.needsYou} testId="needs-you">
        <p className="text-muted-foreground">{o.nothingForYou}</p>
      </Panel>
    );
  return (
    <Panel title={o.needsYou} note={o.needsYouNote(items.length)} testId="needs-you">
      <div className="overflow-x-auto">
        <table className="w-full min-w-[44rem] text-start">
          <thead>
            <tr className="text-xs text-muted-foreground">
              <th className="pb-2 text-start font-medium">{o.colInitiative}</th>
              <th className="pb-2 text-start font-medium">{o.colNeeded}</th>
              <th className="pb-2 text-start font-medium">{o.colLevel}</th>
              <th className="pb-2 text-start font-medium">{o.colPlatform}</th>
              <th className="pb-2 text-end font-medium">{o.colWaiting}</th>
            </tr>
          </thead>
          <tbody>
            {items.map((it) => {
              const days = daysSince(it.submitted_at, now);
              const sla = it.sla_days ?? DEFAULT_SLA_DAYS;
              const late = days > sla;
              return (
                <tr key={it.initiative_id} className="border-t border-muted align-top">
                  <td className="py-2.5 pe-3">
                    <button
                      type="button"
                      className="text-start font-semibold text-primary hover:underline"
                      onClick={() => open(it.initiative_id)}
                      dir="auto"
                    >
                      {it.title}
                    </button>
                    <div className="text-xs text-muted-foreground" dir="auto">
                      {it.owner_name}
                      {it.department && <> · {it.department}</>}
                    </div>
                  </td>
                  <td className="py-2.5 pe-3">{t.dashboard.stage[stageOfItem(it)]}</td>
                  <td className="py-2.5 pe-3">
                    {it.tier ? (
                      <Chip tone={LEVEL_TONE[it.tier] ?? "grey"} pill={false}>
                        {t.shared.level(it.tier)}
                        {it.tier_provisional ? " ?" : ""}
                      </Chip>
                    ) : (
                      "–"
                    )}
                  </td>
                  <td className="py-2.5 pe-3">{platformName(t, it.platform)}</td>
                  <td className={cn("py-2.5 text-end", late ? "font-semibold text-destructive" : "text-muted-foreground")}>
                    {o.waitingDays(days, sla)}
                    {late ? o.overdue : ""}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </Panel>
  );
}

function ItemList({
  title,
  items,
  right,
  empty,
  testId,
}: {
  title: string;
  items: ReviewListItem[];
  right: (it: ReviewListItem) => ReactNode;
  empty: string;
  testId: string;
}) {
  const open = useOpen();
  return (
    <Panel title={title} testId={testId}>
      {items.length === 0 ? (
        <p className="text-muted-foreground">{empty}</p>
      ) : (
        <ul className="flex flex-col">
          {items.map((it) => (
            <li
              key={it.initiative_id}
              className="flex items-start justify-between gap-3 border-t border-muted py-2 first:border-t-0"
            >
              <span className="min-w-0">
                <button
                  type="button"
                  className="text-start font-medium text-primary hover:underline"
                  onClick={() => open(it.initiative_id)}
                  dir="auto"
                >
                  {it.title}
                </button>
                <span className="block text-xs text-muted-foreground" dir="auto">
                  {it.owner_name}
                  {it.department && <> · {it.department}</>}
                </span>
              </span>
              <span className="shrink-0 text-end text-sm">{right(it)}</span>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

/** Everything the overview shows, from the queue items (exported for tests). */
export function summarize(items: ReviewListItem[], now: number) {
  const withStage = items.map((it) => ({ it, stage: stageOfItem(it) }));
  const of = (...s: Stage[]) => withStage.filter((x) => s.includes(x.stage)).map((x) => x.it);
  const mine = of("decide", "open_deep_dive").sort(
    (a, b) => Date.parse(a.submitted_at ?? "") - Date.parse(b.submitted_at ?? ""),
  );
  const employees = of("confirm", "answer", "deep_dive", "updating").sort(
    (a, b) => Date.parse(a.updated_at ?? "") - Date.parse(b.updated_at ?? ""),
  );
  const decided = of("decided").sort((a, b) => Date.parse(b.decided_at ?? "") - Date.parse(a.decided_at ?? ""));
  const recent = decided.filter((it) => it.decided_at && now - Date.parse(it.decided_at) <= RECENT_DAYS * DAY_MS);
  const overdue = mine.filter((it) => daysSince(it.submitted_at, now) > (it.sla_days ?? DEFAULT_SLA_DAYS));
  const active = withStage.filter((x) => x.stage !== "decided" && x.stage !== "other").map((x) => x.it);
  const sum = (xs: ReviewListItem[], key: "hours_saved" | "value_per_year" | "budget") =>
    xs.reduce((n, it) => n + (it[key] ?? 0), 0);
  const approved = decided.filter((it) =>
    ["approved", "conditional", "pilot", "pilot_approved"].includes(it.decision ?? it.status),
  );
  const count = <T extends string | number>(xs: ReviewListItem[], key: (it: ReviewListItem) => T) => {
    const m = new Map<T, number>();
    for (const it of xs) m.set(key(it), (m.get(key(it)) ?? 0) + 1);
    return m;
  };
  return { withStage, mine, employees, decided, recent, overdue, active, approved, sum, count };
}

export function ReviewDashboard() {
  const lang = useLang();
  const t = useReviewStrings();
  const o = t.dashboard.overview;
  const list = useQuery({ queryKey: reviewKeys.list("all"), queryFn: () => api.reviewList("all") });
  const now = Date.now();
  const s = useMemo(() => summarize(list.data?.items ?? [], now), [list.data, now]);
  const fmt = (n: number) => formatNum(Math.round(n), lang);

  if (list.isLoading)
    return (
      <div className="mx-auto max-w-6xl space-y-4 px-4 py-4">
        <Skeleton className="h-24" />
        <Skeleton className="h-64" />
      </div>
    );
  if (list.isError)
    return (
      <div className="flex items-center gap-2 p-6 text-destructive">
        {o.loadError}
        <Button size="sm" variant="outline" onClick={() => void list.refetch()}>
          <RefreshCw /> {t.shared.retry}
        </Button>
      </div>
    );

  const items = list.data?.items ?? [];
  const byStage = s.count(items, stageOfItem);
  const byLevel = s.count(s.active, (it) => it.tier ?? 0);
  const byPlatform = s.count(s.active, (it): string => it.platform ?? "");
  const byDept = [...s.count(items, (it) => it.department || o.noDepartment).entries()]
    .sort((a, b) => b[1] - a[1])
    .slice(0, 6);
  const outcome = s.count(s.decided, (it) => it.decision ?? it.status);
  const withNumbers = s.active.filter((it) => it.hours_saved || it.value_per_year || it.budget).length;

  return (
    <div className="mx-auto max-w-6xl space-y-4 px-4 py-4" data-testid="review-dashboard">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold leading-tight">{o.title}</h2>
          <p className="text-muted-foreground">
            {t.shared.initiatives(items.length)} · {o.pick}
          </p>
        </div>
        <Button variant="outline" className="bg-card" onClick={() => void list.refetch()} disabled={list.isFetching}>
          <RefreshCw /> {t.shared.refresh}
        </Button>
      </header>

      {items.length === 0 ? (
        <Card className="rounded-lg px-6 py-10 text-center text-muted-foreground">{o.empty}</Card>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-5">
            <Stat id="decide" label={o.statDecide} value={byStage.get("decide") ?? 0} />
            <Stat id="open_deep_dive" label={o.statDeepDive} value={byStage.get("open_deep_dive") ?? 0} />
            <Stat id="employees" label={o.statEmployees} value={s.employees.length} sub={o.statEmployeesSub} />
            <Stat id="overdue" label={o.statOverdue} value={s.overdue.length} sub={o.statOverdueSub} alert />
            <Stat
              id="recent"
              label={o.statRecent(RECENT_DAYS)}
              value={s.recent.length}
              sub={o.statRecentSub(s.decided.length)}
            />
          </div>

          <NeedsYou items={s.mine} now={now} />

          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            <Panel title={o.pipeline} testId="pipeline">
              <Bars rows={PIPELINE.map((st) => ({ label: t.dashboard.stage[st], value: byStage.get(st) ?? 0,
                tone: STAGE_MINE[st] ? "bg-primary" : st === "decided" ? "bg-success" : "bg-muted-foreground" }))} />
            </Panel>
            <Panel title={o.byLevel} testId="by-level">
              <Bars
                rows={[3, 2, 1].map((l) => ({
                  label: t.shared.level(l),
                  value: byLevel.get(l) ?? 0,
                  tone: l === 3 ? "bg-destructive" : l === 2 ? "bg-warning" : "bg-success",
                }))}
              />
            </Panel>
            <Panel title={o.byPlatform} testId="by-platform">
              <Bars
                rows={[...Object.keys(t.shared.platform), ""].map((p) => ({
                  label: platformName(t, p || null),
                  value: byPlatform.get(p) ?? 0,
                }))}
              />
            </Panel>
          </div>

          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            <Panel title={o.value} note={o.valueNote} testId="value">
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <div className="text-sm text-muted-foreground">{o.hoursSaved}</div>
                  <div className="text-xl font-semibold">{fmt(s.sum(s.active, "hours_saved"))}</div>
                </div>
                <div>
                  <div className="text-sm text-muted-foreground">{o.valueYear}</div>
                  <div className="text-xl font-semibold">≈ {fmt(s.sum(s.active, "value_per_year"))}</div>
                </div>
                <div>
                  <div className="text-sm text-muted-foreground">{o.budget}</div>
                  <div className="text-xl font-semibold">{fmt(s.sum(s.active, "budget"))}</div>
                </div>
                <div>
                  <div className="text-sm text-muted-foreground">{o.valueApproved}</div>
                  <div className="text-xl font-semibold">≈ {fmt(s.sum(s.approved, "value_per_year"))}</div>
                </div>
              </div>
              <p className="text-xs text-muted-foreground">{o.withNumbers(withNumbers, s.active.length)}</p>
            </Panel>
            <Panel title={o.outcomes} testId="outcomes">
              <Bars
                rows={[
                  { label: o.approved, value: (outcome.get("approved") ?? 0) + (outcome.get("pilot") ?? 0),
                    tone: "bg-success" },
                  { label: o.conditional, value: outcome.get("conditional") ?? 0, tone: "bg-warning" },
                  { label: o.deferred, value: outcome.get("deferred") ?? 0, tone: "bg-muted-foreground" },
                  { label: o.rejected, value: outcome.get("rejected") ?? 0, tone: "bg-destructive" },
                ]}
              />
            </Panel>
            <Panel title={o.byDepartment} testId="by-department">
              <Bars rows={byDept.map(([label, value]) => ({ label, value }))} />
            </Panel>
          </div>

          <div className="grid gap-4 md:grid-cols-2">
            <ItemList
              title={o.withEmployees}
              testId="with-employees"
              items={s.employees.slice(0, 8)}
              empty={o.withEmployeesEmpty}
              right={(it) => (
                <>
                  <span className="block">{t.dashboard.stage[stageOfItem(it)]}</span>
                  <span className="text-xs text-muted-foreground">
                    {it.updated_at ? o.since(relativeTime(it.updated_at, lang)) : ""}
                  </span>
                </>
              )}
            />
            <ItemList
              title={o.recent}
              testId="recent-decisions"
              items={s.decided.slice(0, 8)}
              empty={o.recentEmpty}
              right={(it) => {
                const d = it.decision ?? it.status;
                return (
                  <>
                    <Chip tone={DECISION_TONE[d] ?? "grey"} pill={false}>
                      {t.shared.status[d] ?? d}
                    </Chip>
                    <span className="block text-xs text-muted-foreground">
                      {it.decided_by ? `${it.decided_by} · ` : ""}
                      {it.decided_at ? relativeTime(it.decided_at, lang) : ""}
                    </span>
                    {it.build_progress && (
                      <span className="block text-xs text-muted-foreground" data-testid="build-progress">
                        {o.buildProgress(it.build_progress.done, it.build_progress.total)}
                      </span>
                    )}
                  </>
                );
              }}
            />
          </div>
        </>
      )}
    </div>
  );
}
