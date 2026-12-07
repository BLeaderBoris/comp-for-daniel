import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ChevronRight, PencilLine, Plus, RefreshCw } from "lucide-react";
import { toast } from "sonner";
import { qk } from "@/lib/queryClient";
import { cn } from "@/lib/utils";
import { Badge, Card, Skeleton } from "@/components/ui/primitives";
import { Button } from "@/components/ui/button";
import { Segmented } from "@/components/ui/segmented";
import { Sheet } from "@/components/ui/overlays";
import { interviewClient } from "./interviewClient";
import { relativeTime, useLang, useStrings } from "./i18n";
import type { InitiativeListItem, ReassessChange } from "./types";

/** What can change after submit (knowledge map, *Shared agents and new APIs*: "Changes re-open the interview"). */
const REASSESS_VALUES: ReassessChange[] = ["sharing", "connector", "source", "action"];

/** Pick what changed; only the answers that depend on it are asked again, then the review level is recomputed. */
function UpdateSheet({
  item,
  onClose,
  onDone,
}: {
  item: InitiativeListItem | null;
  onClose: () => void;
  onDone: (id: string) => void;
}) {
  const [picked, setPicked] = useState<ReassessChange[]>([]);
  const [busy, setBusy] = useState(false);
  const lang = useLang();
  const t = useStrings().initiatives;
  const toggle = (v: ReassessChange) =>
    setPicked((p) => (p.includes(v) ? p.filter((x) => x !== v) : [...p, v]));
  const go = async () => {
    if (!item || !picked.length) return;
    setBusy(true);
    try {
      await interviewClient.interviewReassess(item.initiative_id, picked);
      setPicked([]);
      onDone(item.initiative_id);
    } catch (e) {
      toast.error(t.reopenFailed, {
        description: e instanceof Error ? e.message : String(e),
      });
    } finally {
      setBusy(false);
    }
  };
  return (
    <Sheet
      open={!!item}
      onOpenChange={(o) => !o && onClose()}
      title={t.sheetTitle}
      description={item ? t.sheetDesc(item.title) : undefined}
    >
      <fieldset className="space-y-2 p-4" dir={dirOf(lang)}>
        <legend className="sr-only">{t.whatChanged}</legend>
        {REASSESS_VALUES.map((value) => ({ value, ...t.reassess[value] })).map((o) => (
          <label
            key={o.value}
            className="flex cursor-pointer items-start gap-3 rounded-lg border p-3 text-sm hover:bg-muted/50 has-[:checked]:border-primary has-[:checked]:bg-primary/5"
          >
            <input
              type="checkbox"
              className="mt-0.5 size-4 accent-[hsl(var(--primary))]"
              checked={picked.includes(o.value)}
              onChange={() => toggle(o.value)}
            />
            <span>
              <span className="block font-medium">{o.label}</span>
              <span className="block text-xs text-muted-foreground">{o.hint}</span>
            </span>
          </label>
        ))}
        <p className="pt-1 text-xs text-muted-foreground">
          {t.reassessHint}
        </p>
        <Button className="w-full" onClick={() => void go()} disabled={busy || !picked.length}>
          {busy ? t.reopening : t.continue}
        </Button>
      </fieldset>
    </Sheet>
  );
}

type Variant = "default" | "outline" | "success" | "warning" | "destructive" | "info";

const STATUS_VARIANT: Record<string, Variant> = {
  draft: "outline",
  deep_dive: "warning",
  idea_submitted: "info",
  submitted: "info",
  in_review: "info",
  referred: "info",
  committee: "info",
  approved: "success",
  pilot_approved: "success",
  conditional: "warning",
  pilot: "success",
  rejected: "destructive",
  deferred: "warning",
  out_of_scope: "destructive",
};

/** Status codes stay codes on the wire; the text comes from the dictionary (session 13). */
const statusLabel = (labels: Record<string, string>, s: string) => labels[s] ?? s.replace(/_/g, " ");

const dirOf = (lang: string) => (lang === "he" ? "rtl" : "ltr");

/** The tracker steps. `pilot` is "building"; there is no `live` status yet (the last step stays future). */
const STEP_OF: Record<string, number> = {
  idea_submitted: 0,
  submitted: 0,
  in_review: 1,
  referred: 1,
  committee: 1,
  deep_dive: 1,
  approved: 2,
  conditional: 2,
  pilot_approved: 2,
  pilot: 3,
  live: 4,
};
const CLOSED = new Set(["rejected", "deferred", "out_of_scope"]);

type Filter = "all" | "draft" | "active" | "closed";
const FILTERS: Filter[] = ["all", "draft", "active", "closed"];

const groupOf = (s: string): Exclude<Filter, "all"> =>
  s === "draft" ? "draft" : CLOSED.has(s) ? "closed" : "active";

/** The status to show: a deep dive waiting for the employee is "your turn", not an unfinished draft. */
const shownStatus = (it: InitiativeListItem) => (it.deep_dive_open ? "deep_dive" : it.status);

/** submitted → in review → approved → building → live. Hidden for drafts and closed requests. */
export function StatusStepper({ status }: { status: string }) {
  const t = useStrings().initiatives;
  const at = STEP_OF[status];
  if (at === undefined) return null;
  const steps = t.steps;
  return (
    <ol
      className="mt-2 flex flex-wrap items-center gap-x-1 gap-y-1 text-[11px]"
      aria-label={t.progressAria(statusLabel(t.status, status))}
    >
      {steps.map((label, i) => (
        <li key={label} className="flex items-center gap-1" aria-current={i === at ? "step" : undefined}>
          <span
            className={cn(
              "size-1.5 shrink-0 rounded-full",
              i < at
                ? "bg-primary"
                : i === at
                  ? "bg-primary ring-2 ring-primary/30"
                  : "bg-muted-foreground/30",
            )}
          />
          <span className={cn(i === at ? "font-medium text-foreground" : "text-muted-foreground")}>
            {label}
          </span>
          {i < steps.length - 1 && <span className="mx-0.5 text-muted-foreground/50 rtl:rotate-180">›</span>}
        </li>
      ))}
    </ol>
  );
}

function Row({
  it,
  onOpen,
  onUpdate,
}: {
  it: InitiativeListItem;
  onOpen: (id: string) => void;
  onUpdate: (it: InitiativeListItem) => void;
}) {
  const lang = useLang();
  const t = useStrings().initiatives;
  const status = shownStatus(it);
  // "Update this initiative" is for a submitted assessment; an idea (phase 1) or an open round has nothing to update.
  const canUpdate = it.status !== "draft" && it.phase !== 1;
  return (
    <div className="flex items-center">
      <button
        type="button"
        onClick={() => onOpen(it.initiative_id)}
        className="flex min-w-0 flex-1 items-center gap-3 px-4 py-3 text-start transition-colors hover:bg-muted/50 focus-visible:bg-muted/50 focus-visible:outline-none"
      >
        <div className="min-w-0 flex-1">
          <div className="truncate text-sm font-medium" dir="auto">
            {it.title || t.untitled}
          </div>
          <div className="mt-0.5 truncate text-xs text-muted-foreground" dir="auto">
            {t.with(it.holder || "—")}
            {it.updated_at && <> · {t.updated(relativeTime(it.updated_at, lang))}</>}
          </div>
          <StatusStepper status={status} />
        </div>
        <Badge variant={STATUS_VARIANT[status] ?? "default"} className="shrink-0">
          {statusLabel(t.status, status)}
        </Badge>
        <ChevronRight className="size-4 shrink-0 text-muted-foreground rtl:rotate-180" />
      </button>
      {canUpdate && (
        <Button
          variant="ghost"
          size="icon-sm"
          className="me-2 shrink-0"
          aria-label={t.updateAria}
          title={t.updateTitle}
          onClick={() => onUpdate(it)}
        >
          <PencilLine />
        </Button>
      )}
    </div>
  );
}

export function MyInitiatives({ onOpen, onStart }: { onOpen: (id: string) => void; onStart?: () => void }) {
  const lang = useLang();
  const t = useStrings().initiatives;
  // The holder text comes back in the page language (`?lang=`); the language is part of the key, so a
  // switch refetches, and invalidating `qk.interviews` still matches by prefix.
  const q = useQuery({
    queryKey: [...qk.interviews, lang],
    queryFn: () => interviewClient.interviewsMine(lang),
  });
  const [filter, setFilter] = useState<Filter>("all");
  const [updating, setUpdating] = useState<InitiativeListItem | null>(null);

  const items = useMemo(
    () => [...(q.data ?? [])].sort((a, b) => (b.updated_at ?? "").localeCompare(a.updated_at ?? "")),
    [q.data],
  );
  const shown = filter === "all" ? items : items.filter((i) => groupOf(shownStatus(i)) === filter);

  return (
    <section aria-labelledby="my-initiatives">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h2 id="my-initiatives" className="text-sm font-semibold">
          {t.heading}
        </h2>
        {items.length > 0 && (
          <Segmented
            label={t.filterLabel}
            options={FILTERS.map((value) => ({ value, label: t.filters[value] }))}
            value={filter}
            onChange={(v) => setFilter(v as Filter)}
          />
        )}
      </div>
      {q.isLoading ? (
        <div className="space-y-2">
          <Skeleton className="h-14" />
          <Skeleton className="h-14" />
        </div>
      ) : q.isError ? (
        <div className="flex items-center gap-2 text-sm text-destructive">
          {t.loadError}
          <Button size="sm" variant="outline" onClick={() => void q.refetch()}>
            <RefreshCw /> {t.retry}
          </Button>
        </div>
      ) : !items.length ? (
        <Card className="flex flex-col items-center gap-3 p-6 text-center text-sm">
          <p className="text-muted-foreground">{t.empty}</p>
          {onStart && (
            <Button variant="outline" onClick={onStart}>
              <Plus /> {t.startFirst}
            </Button>
          )}
        </Card>
      ) : !shown.length ? (
        <p className="text-sm text-muted-foreground">{t.nothingHere}</p>
      ) : (
        <Card className="divide-y overflow-hidden">
          {shown.map((it) => (
            <Row key={it.initiative_id} it={it} onOpen={onOpen} onUpdate={setUpdating} />
          ))}
        </Card>
      )}
      <UpdateSheet
        item={updating}
        onClose={() => setUpdating(null)}
        onDone={(id) => {
          setUpdating(null);
          void q.refetch();
          onOpen(id);
        }}
      />
    </section>
  );
}
