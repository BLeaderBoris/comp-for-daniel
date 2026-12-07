import { useEffect, useState, type ReactNode } from "react";
import { useSearchParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, ClipboardCheck, LayoutDashboard, Lock, MessageCircleQuestion, RefreshCw } from "lucide-react";
import { api, ApiError } from "@/lib/api";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Badge, Skeleton } from "@/components/ui/primitives";
import { Segmented } from "@/components/ui/segmented";
import { LanguageProvider, relativeTime, useLang } from "@/features/interview/i18n";
import { LanguageSelector } from "@/features/interview/LanguageSelector";
import { CLASSIFY_POLL_MS } from "./ClassificationPanel";
import { SIMILAR_POLL_MS } from "./SimilarPanel";
import { PROMPTS_POLL_MS } from "@/features/interview/prompts/types";
import { GUIDE_POLL_MS } from "@/features/interview/ppguide/types";
import { ReviewDashboard } from "./ReviewDashboard";
import { ReviewDetailView } from "./ReviewDetail";
import { FlowBar } from "./FlowTracker";
import { useReviewLanguage, useReviewStrings } from "./i18n";
import { employeeRound, reviewKeys, statusVariant } from "./reviewText";
import type { ReviewListFilter, ReviewListItem } from "./types";

export const ROUND_POLL_MS = 20_000;

const FILTERS: ReviewListFilter[] = ["open", "decided", "all"];

function QueueRow({ it, active, onOpen }: { it: ReviewListItem; active: boolean; onOpen: () => void }) {
  const lang = useLang();
  const t = useReviewStrings();
  const p = t.dashboard.page;
  return (
    <button
      type="button"
      onClick={onOpen}
      aria-current={active ? "true" : undefined}
      className={cn(
        "flex w-full flex-col gap-1 px-4 py-3 text-start transition-colors hover:bg-muted/50 focus-visible:bg-muted/50 focus-visible:outline-none",
        active && "bg-primary/5",
      )}
    >
      <span className="truncate text-sm font-medium" dir="auto">
        {it.title}
      </span>
      <span className="truncate text-xs text-muted-foreground" dir="auto">
        {it.owner_name}
        {it.department && <> · {it.department}</>}
        {it.updated_at && <> · {relativeTime(it.updated_at, lang)}</>}
      </span>
      <span className="flex flex-wrap gap-1">
        <Badge variant={statusVariant(it.status)}>{t.shared.status[it.status] ?? it.status}</Badge>
        {it.phase === 1 && it.status === "in_review" && <Badge variant="outline">{p.idea}</Badge>}
        {it.tier !== null && (
          <Badge variant="outline">
            {t.shared.level(it.tier)}
            {it.tier_overridden ? p.changed : it.tier_provisional ? p.provisional : ""}
          </Badge>
        )}
        {it.waiting_for_employee && (
          <Badge variant="outline">
            <MessageCircleQuestion className="size-3" /> {p.waiting}
          </Badge>
        )}
      </span>
      <FlowBar it={it} />
    </button>
  );
}

function Detail({ id }: { id: string }) {
  const qc = useQueryClient();
  const t = useReviewStrings();
  const q = useQuery({
    queryKey: reviewKeys.detail(id),
    queryFn: () => api.reviewGet(id),
    // While the employee is answering (deep dive, or another round), check back so the page unlocks by itself
    // once they submit. Returning to the tab also refreshes it.
    // A running platform classification (or Copilot prompts being written) is checked more often, until it finishes.
    refetchInterval: (query) =>
      query.state.data?.classification?.status === "pending"
        ? CLASSIFY_POLL_MS
        : query.state.data?.copilot_prompts?.status === "pending"
          ? PROMPTS_POLL_MS
          : query.state.data?.pp_guide?.status === "pending"
          ? GUIDE_POLL_MS
          : query.state.data?.similar?.status === "pending"
          ? SIMILAR_POLL_MS
          : employeeRound(query.state.data?.status ?? "")
          ? ROUND_POLL_MS
          : false,
    refetchOnWindowFocus: true,
  });
  // Opening an item can move it to "In review": refresh the queue so its badge follows.
  const status = q.data?.status;
  useEffect(() => {
    if (status) void qc.invalidateQueries({ queryKey: ["review", "list"] });
  }, [qc, id, status]);
  if (q.isLoading) return <Skeleton className="h-64" />;
  if (q.isError) {
    const status = q.error instanceof ApiError ? q.error.status : 0;
    return (
      <div className="flex flex-col items-center gap-2 p-6 text-center text-sm" role="alert">
        <Lock className="size-5 text-muted-foreground" />
        {status === 403
          ? t.dashboard.page.otherUnit
          : status === 404
            ? t.dashboard.page.notFound
            : t.dashboard.page.loadFailed}
        {status !== 403 && status !== 404 && (
          <Button size="sm" variant="outline" onClick={() => void q.refetch()}>
            <RefreshCw /> {t.shared.retry}
          </Button>
        )}
      </div>
    );
  }
  return q.data ? <ReviewDetailView d={q.data} /> : null;
}

/** Reviewer console: a queue of submitted initiatives in the reviewer's scope, the overview, and one initiative.
 * The console has its own language (Auto · עברית · English); the server's text follows it too. */
export function ReviewPage() {
  const { mode, lang, dir, setMode } = useReviewLanguage();
  return (
    <LanguageProvider lang={lang}>
      <div className="h-full min-h-0" dir={dir} lang={lang} data-testid="review-root">
        <Console
          selector={
            <LanguageSelector
              mode={mode}
              language={lang}
              onChange={setMode}
              className="flex min-w-0 items-center gap-1.5"
            />
          }
        />
      </div>
    </LanguageProvider>
  );
}

function Console({ selector }: { selector: ReactNode }) {
  const t = useReviewStrings();
  const p = t.dashboard.page;
  const [search, setSearch] = useSearchParams();
  const selected = search.get("initiative");
  const [filter, setFilter] = useState<ReviewListFilter>("open");
  const list = useQuery({ queryKey: reviewKeys.list(filter), queryFn: () => api.reviewList(filter) });
  const forbidden = list.error instanceof ApiError && list.error.status === 403;

  if (forbidden) {
    return (
      <div
        className="flex h-full flex-col items-center justify-center gap-2 p-6 text-center text-sm"
        role="alert"
      >
        <Lock className="size-6 text-muted-foreground" />
        {p.forbidden}
        <div className="pt-2">{selector}</div>
      </div>
    );
  }

  return (
    <div className="flex h-full min-h-0">
      <aside
        className={cn(
          "w-full shrink-0 flex-col border-e md:flex md:w-80",
          selected ? "hidden md:flex" : "flex",
        )}
        aria-label={p.queueAria}
      >
        <header className="space-y-2 border-b px-4 py-3">
          <div className="flex items-center justify-between gap-2">
            <h1 className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 text-sm font-semibold">
              <span className="flex items-center gap-2 whitespace-nowrap">
                <ClipboardCheck className="size-4 shrink-0 text-primary" /> {p.title}
              </span>
              {list.data?.role === "coe" && <Badge variant="outline">{p.coe}</Badge>}
            </h1>
            <Button
              className="shrink-0"
              size="sm"
              variant={selected ? "outline" : "secondary"}
              aria-current={selected ? undefined : "page"}
              onClick={() => setSearch({})}
            >
              <LayoutDashboard /> {p.overview}
            </Button>
          </div>
          <Segmented
            label={p.filterLabel}
            options={FILTERS.map((value) => ({ value, label: p.filters[value] }))}
            value={filter}
            onChange={(v) => setFilter(v as ReviewListFilter)}
          />
          {selector}
        </header>
        <div className="min-h-0 flex-1 divide-y overflow-y-auto scrollbar-thin">
          {list.isLoading ? (
            <div className="space-y-2 p-4">
              <Skeleton className="h-14" />
              <Skeleton className="h-14" />
            </div>
          ) : list.isError ? (
            <div className="flex items-center gap-2 p-4 text-sm text-destructive">
              {p.queueError}
              <Button size="sm" variant="outline" onClick={() => void list.refetch()}>
                <RefreshCw /> {t.shared.retry}
              </Button>
            </div>
          ) : !list.data?.items.length ? (
            <p className="p-4 text-sm text-muted-foreground">{p.queueEmpty}</p>
          ) : (
            list.data.items.map((it) => (
              <QueueRow
                key={it.initiative_id}
                it={it}
                active={it.initiative_id === selected}
                onOpen={() => setSearch({ initiative: it.initiative_id })}
              />
            ))
          )}
        </div>
      </aside>
      <section
        className={cn("min-w-0 flex-1 overflow-y-auto scrollbar-thin", !selected && "hidden md:block")}
      >
        {selected ? (
          <div className="mx-auto max-w-6xl space-y-3 px-4 py-4">
            <Button variant="ghost" size="sm" className="md:hidden" onClick={() => setSearch({})}>
              <ArrowLeft className="rtl:rotate-180" /> {p.backToQueue}
            </Button>
            {/* key: each initiative gets fresh form state (a note typed for one never goes to another) */}
            <Detail key={selected} id={selected} />
          </div>
        ) : (
          <ReviewDashboard />
        )}
      </section>
    </div>
  );
}
