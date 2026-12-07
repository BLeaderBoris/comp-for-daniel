import type { ReactNode } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ChevronDown, Compass, RefreshCw } from "lucide-react";
import { api } from "@/lib/api";
import { toast } from "sonner";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Badge, Card, Spinner } from "@/components/ui/primitives";
import { useReviewStrings } from "./i18n";
import { reviewKeys } from "./reviewText";
import type {
  AwsService,
  Classification,
  ClassificationResult,
  Platform,
  ReviewDetail as Detail,
  ReviewRow,
  Sourced,
} from "./types";

/** While a classification runs, the detail query checks back this often. */
export const CLASSIFY_POLL_MS = 5_000;

const PLATFORMS: Platform[] = ["COPILOT_AGENT", "POWER_PLATFORM", "AWS_CUSTOM_APP"];

const CONFIDENCE_VARIANT = { high: "success", medium: "info", low: "warning" } as const;

/** A platform's name in the console language (the code itself when it's unknown). */
function usePlatformName() {
  const names = useReviewStrings().shared.platform;
  return (p: string) => names[p] ?? p;
}

/** One labelled list. `open` sections show at once; the rest fold to keep the panel scannable. */
function Section({ title, items, open }: { title: string; items: ReactNode[]; open?: boolean }) {
  if (items.length === 0) return null;
  return (
    <details className="group border-t pt-2" open={open}>
      <summary className="flex cursor-pointer list-none items-center gap-1.5 text-xs font-semibold uppercase text-muted-foreground hover:text-foreground [&::-webkit-details-marker]:hidden">
        <ChevronDown className="size-3.5 -rotate-90 transition-transform group-open:rotate-0 rtl:rotate-90" />
        <span className="flex-1">{title}</span>
        <span className="font-normal normal-case">{items.length}</span>
      </summary>
      <ul className="mt-1 list-disc space-y-0.5 ps-5 text-xs">
        {items.map((it, i) => (
          <li key={i} dir="auto">
            {it}
          </li>
        ))}
      </ul>
    </details>
  );
}

/** The AWS services around a custom AWS app (or the AWS part of a hybrid), each with what it does here. */
export function AwsServices({ services }: { services: AwsService[] }) {
  const t = useReviewStrings().brief;
  if (services.length === 0) return null;
  return (
    <ul className="divide-y rounded-md border text-xs" aria-label={t.awsServices} data-testid="aws-services">
      {services.map((s) => (
        <li key={s.service} className="grid grid-cols-[minmax(0,10rem)_minmax(0,1fr)] gap-3 px-3 py-1.5" dir="auto">
          <span className="font-medium">{s.service}</span>
          <span className="text-muted-foreground">{s.purpose}</span>
        </li>
      ))}
    </ul>
  );
}

function Scores({ r }: { r: ClassificationResult }) {
  const t = useReviewStrings().brief;
  const platformName = usePlatformName();
  return (
    <ul className="space-y-1" aria-label={t.scores} data-testid="classification-scores">
      {PLATFORMS.map((p) => {
        const v = Math.max(0, Math.min(10, Number(r.scores?.[p] ?? 0)));
        const top = p === r.recommended_platform;
        return (
          <li key={p} className="grid grid-cols-[7.5rem_minmax(0,1fr)_1.5rem] items-center gap-2 text-xs">
            <span className={cn(top ? "font-medium" : "text-muted-foreground")}>{platformName(p)}</span>
            <span
              className="h-1.5 overflow-hidden rounded-full bg-muted"
              role="meter"
              aria-label={t.scoreAria(platformName(p))}
              aria-valuenow={v}
              aria-valuemin={0}
              aria-valuemax={10}
            >
              <span
                className={cn("block h-full rounded-full", top ? "bg-primary" : "bg-muted-foreground/40")}
                style={{ width: `${v * 10}%` }}
              />
            </span>
            <span className={cn("text-end tabular-nums", top ? "font-medium" : "text-muted-foreground")}>{v}</span>
          </li>
        );
      })}
    </ul>
  );
}

/** A statement and, under it, the answers it rests on by their plain label (the full question on hover). Question
 * IDs never show: one without a row on this initiative is left out. */
function sourced(s: Sourced, rows: ReviewRow[], from_: string): ReactNode {
  if (typeof s === "string") return s;
  const from = s.sources.map((id) => rows.find((r) => r.question_id === id)).filter((r): r is ReviewRow => !!r);
  return (
    <>
      {s.text}
      {from.length > 0 && (
        <span className="block text-muted-foreground" data-testid="classification-sources">
          {from_}{" "}
          {from.map((r, i) => (
            <span key={r.question_id} title={r.question}>
              {i > 0 && " · "}
              {r.label}
            </span>
          ))}
        </span>
      )}
    </>
  );
}

function Result({ r, rows }: { r: ClassificationResult; rows: ReviewRow[] }) {
  const t = useReviewStrings().brief;
  const platformName = usePlatformName();
  const whyNot = Object.entries(r.why_not_others ?? {}).map(([p, why]) => (
    <span key={p}>
      <span className="font-medium">{platformName(p)}:</span> <bdi>{why}</bdi>
    </span>
  ));
  return (
    <div className="space-y-3" data-testid="classification-result">
      <div>
        <p className="text-base font-semibold">{platformName(r.recommended_platform)}</p>
        {r.platform_option && (
          <p className="text-xs text-muted-foreground" dir="auto">
            {r.platform_option}
          </p>
        )}
        <div className="mt-1.5 flex flex-wrap gap-1.5">
          <Badge variant={CONFIDENCE_VARIANT[r.confidence] ?? "outline"}>{t.confidence(r.confidence)}</Badge>
          <Badge variant="outline">{t.complexity(r.estimated_complexity)}</Badge>
        </div>
      </div>
      {r.summary && (
        <p className="text-xs" dir="auto">
          {r.summary}
        </p>
      )}
      <Scores r={r} />
      {(r.aws_services?.length ?? 0) > 0 && (
        <div className="space-y-1.5">
          <p className="text-xs font-semibold uppercase text-muted-foreground">
            {r.recommended_platform === "AWS_CUSTOM_APP" ? t.awsServices : t.awsServicesHybrid}
          </p>
          <AwsServices services={r.aws_services ?? []} />
        </div>
      )}
      <div className="space-y-2">
        <Section title={t.sections.drivers} items={(r.key_drivers ?? []).map((s) => sourced(s, rows, t.from))} open />
        <Section title={t.sections.whyNot} items={whyNot} />
        <Section title={t.sections.hardRules} items={r.hard_rules_triggered ?? []} open />
        <Section title={t.sections.hybrid} items={r.hybrid_option ? [r.hybrid_option] : []} />
        <Section title={t.sections.components} items={r.suggested_components ?? []} />
        <Section
          title={t.sections.risks}
          items={(r.risks_and_governance ?? []).map((s) => sourced(s, rows, t.from))}
        />
        <Section title={t.sections.missing} items={r.missing_information ?? []} />
        <Section title={t.sections.followUp} items={r.follow_up_questions ?? []} />
      </div>
    </div>
  );
}

function Body({ c, rows }: { c: Classification; rows: ReviewRow[] }) {
  const t = useReviewStrings().brief;
  if (c.status === "pending")
    return (
      <p className="flex items-center gap-2 text-muted-foreground" role="status">
        <Spinner /> {t.classifying}
      </p>
    );
  if (c.status === "done" && c.result) return <Result r={c.result} rows={rows} />;
  return (
    <p className="text-xs text-muted-foreground" dir="auto" data-testid="classification-error">
      {c.error || t.didntFinish}
    </p>
  );
}

/** The AI platform recommendation (Copilot agent / Power Platform / custom app on AWS), with a re-run. */
export function ClassificationPanel({ d }: { d: Detail }) {
  const t = useReviewStrings().brief;
  const qc = useQueryClient();
  const run = useMutation({
    mutationFn: () => api.reviewClassify(d.initiative_id),
    onSuccess: (fresh) => {
      qc.setQueryData(reviewKeys.detail(d.initiative_id), fresh);
      toast.success(t.started);
    },
    onError: (e: unknown) => toast.error(e instanceof Error ? e.message : String(e)),
  });
  const c = d.classification;
  if (!c) return null;
  const who = c.by?.name || c.by?.email;

  return (
    <div className="space-y-1.5">
      <Card className="p-4 text-sm" data-testid="classification">
        <h3 className="mb-3 flex items-center gap-2 font-medium">
          <Compass className="size-4 shrink-0 text-primary" />
          {t.platformTitle}
        </h3>
        <Body c={c} rows={d.rows ?? []} />
        <div className="mt-3 flex items-center justify-between gap-2 border-t pt-3">
          <span className="min-w-0 text-xs text-muted-foreground" dir="auto">
            {c.at && t.updated(t.ago(c.at))}
            {who && t.by(who)}
          </span>
          <Button
            variant="outline"
            size="sm"
            className="shrink-0"
            disabled={c.status === "pending" || run.isPending}
            onClick={() => run.mutate()}
          >
            <RefreshCw /> {t.runAgain}
          </Button>
        </div>
      </Card>
      <p className="px-1 text-xs text-muted-foreground">{t.disclaimer}</p>
    </div>
  );
}
