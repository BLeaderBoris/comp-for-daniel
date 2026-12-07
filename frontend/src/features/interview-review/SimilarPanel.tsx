import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { Copy, Lock, RefreshCw } from "lucide-react";
import { toast } from "sonner";
import { api } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Badge, Spinner } from "@/components/ui/primitives";
import { Chip } from "./DecisionBrief";
import { useReviewStrings } from "./i18n";
import { reviewKeys, statusVariant } from "./reviewText";
import type { ReviewDetail as Detail, SimilarItem } from "./types";

/** While the check runs, the detail query checks back this often. */
export const SIMILAR_POLL_MS = 4_000;

function Item({ it }: { it: SimilarItem }) {
  const s = useReviewStrings();
  const t = s.detail.similar;
  const [, setSearch] = useSearchParams();
  const status = it.decision ?? it.status ?? "";
  return (
    <li className="space-y-1.5 rounded-lg border p-3" data-testid="similar-item">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          {it.in_scope ? (
            <button
              type="button"
              className="text-start font-semibold text-primary hover:underline"
              onClick={() => setSearch({ initiative: it.initiative_id })}
              aria-label={t.open(it.title)}
              dir="auto"
            >
              {it.title}
            </button>
          ) : (
            <span className="font-semibold" dir="auto">
              {it.title}
            </span>
          )}
          <div className="text-xs text-muted-foreground" dir="auto">
            {[it.owner_name, it.department, it.platform ? s.shared.platform[it.platform] : null]
              .filter(Boolean)
              .join(" · ")}
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          <Chip tone={it.strength === "strong" ? "amber" : "blue"} pill={false}>
            {it.strength === "strong" ? t.strong : t.likely}
          </Chip>
          {status && <Badge variant={statusVariant(status)}>{s.shared.status[status] ?? status}</Badge>}
        </div>
      </div>
      {it.reason && (
        <p className="text-sm" dir="auto">
          {it.reason}
        </p>
      )}
      {!it.in_scope && (
        <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <Lock className="size-3 shrink-0" /> {t.otherUnit}
        </p>
      )}
    </li>
  );
}

/** The company's initiatives that address the same need (backend similar.py), with "Check again". */
export function SimilarPanel({ d }: { d: Detail }) {
  const s = useReviewStrings();
  const t = s.detail.similar;
  const qc = useQueryClient();
  const run = useMutation({
    mutationFn: () => api.reviewSimilar(d.initiative_id),
    onSuccess: (fresh) => {
      qc.setQueryData(reviewKeys.detail(d.initiative_id), fresh);
      toast.success(t.started);
    },
    onError: (e: unknown) => toast.error(e instanceof Error ? e.message : String(e)),
  });
  const c = d.similar;
  const items = c?.items ?? [];
  return (
    <div className="space-y-3" data-testid="similar-panel">
      <p className="flex items-start gap-2 text-xs text-muted-foreground">
        <Copy className="mt-0.5 size-3.5 shrink-0" /> {t.note}
      </p>
      {c?.status === "pending" && (
        <p className="flex items-center gap-2 text-muted-foreground">
          <Spinner className="size-4" /> {t.pending}
        </p>
      )}
      {c?.status === "failed" && <p className="text-destructive">{c.error || t.failed}</p>}
      {!c?.status && <p className="text-muted-foreground">{t.notYet}</p>}
      {items.length > 0 ? (
        <ul className="space-y-2">
          {items.map((it) => (
            <Item key={it.initiative_id} it={it} />
          ))}
        </ul>
      ) : (
        c?.status === "done" && <p className="text-muted-foreground">{t.none}</p>
      )}
      {c?.status && (
        <div className="flex items-center justify-between gap-2 border-t pt-3">
          <span className="text-xs text-muted-foreground">{c.at && t.checked(s.brief.ago(c.at))}</span>
          <Button
            variant="outline"
            size="sm"
            className="shrink-0"
            disabled={c.status === "pending" || run.isPending}
            onClick={() => run.mutate()}
          >
            <RefreshCw /> {t.checkAgain}
          </Button>
        </div>
      )}
    </div>
  );
}
