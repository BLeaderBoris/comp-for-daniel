/* Specialist sign-offs (governance policy sections 3 and 7, D.3): IT Apps, IT Security, the system owner... as the
 * risk level requires, plus any the central AI team (CoE) adds (Privacy, Legal, Architecture, Procurement, SAM).
 * Committee approval doesn't replace them: an approval waits for them (conditional), and so does building.
 * The CoE copies a sign-off link for the specialist (like an owner's question link), or records an outcome it got
 * elsewhere (a ServiceNow ticket, an email). A Champion sees the list read-only. */
import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { ShieldCheck } from "lucide-react";
import { api } from "@/lib/api";
import { cn, fmtRelative } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Badge, Card } from "@/components/ui/primitives";
import { Segmented } from "@/components/ui/segmented";
import { relativeTime, useLang } from "@/features/interview/i18n";
import { useReviewStrings } from "./i18n";
import { reviewKeys } from "./reviewText";
import type { ReviewDetail as Detail, Signoff, SignoffOutcome } from "./types";

const fieldCls =
  "w-full rounded-md border bg-background px-3 py-2 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring";

const VARIANT: Record<string, "success" | "outline" | "warning"> = {
  approved: "success",
  conditional: "success",
  rejected: "warning",
};

type Op = { op: "request" | "record" | "add" | "remove"; approver: string; outcome?: string; note?: string; conditions?: string[] };

export function SignoffPanel({ d }: { d: Detail }) {
  const t = useReviewStrings().detail.signoff;
  const qc = useQueryClient();
  const lang = useLang();
  const ago = (ts: string | null) => (lang === "he" ? relativeTime(ts, lang) : fmtRelative(ts));
  const [recording, setRecording] = useState<string | null>(null);
  const [adding, setAdding] = useState("");
  const list = d.signoffs ?? [];
  const can = d.can_signoff === true;

  const call = useMutation({
    mutationFn: (o: Op) =>
      api.reviewSignoff(d.initiative_id, o.op, o.approver, { outcome: o.outcome, note: o.note, conditions: o.conditions }),
    onSuccess: async (fresh, o) => {
      qc.setQueryData(reviewKeys.detail(d.initiative_id), { ...fresh, signoff_link: undefined });
      void qc.invalidateQueries({ queryKey: reviewKeys.all });
      if (o.op === "record") {
        setRecording(null);
        toast.success(t.saved);
      }
      if (o.op === "add") setAdding("");
      const link = fresh.signoff_link;
      if (!link) return;
      if (link.emailed) {
        toast.success(t.emailed);
        return;
      }
      const url = `${window.location.origin}${link.path}`;
      try {
        await navigator.clipboard.writeText(url);
        toast.success(t.copied, { description: t.copiedDesc });
      } catch {
        window.prompt(t.prompt, url);
      }
    },
    onError: (e) => toast.error(e instanceof Error ? e.message : String(e)),
  });

  if (!list.length && !can) return null;
  return (
    <Card className="space-y-3 p-4 text-sm" data-testid="signoffs">
      <div className="space-y-1">
        <h3 className="flex items-center gap-2 text-base font-semibold">
          <ShieldCheck className="size-4 text-primary" /> {t.title}
        </h3>
        <p className="text-xs text-muted-foreground">{list.length ? t.intro : t.none}</p>
      </div>
      {list.length > 0 && (
        <ul className="divide-y rounded-md border">
          {list.map((x) => (
            <li key={x.approver} className="space-y-2 p-2" data-testid={`signoff-${x.approver}`}>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="min-w-0" dir="auto">
                  <span className="font-medium">{x.label}</span>{" "}
                  <span className="text-xs text-muted-foreground">· {x.required ? t.required : t.added}</span>
                  <SignoffLine x={x} ago={ago} />
                </div>
                <div className="flex flex-wrap items-center gap-1">
                  <Badge variant={VARIANT[x.status] ?? "outline"}>{t.status[x.status] ?? x.status}</Badge>
                  {can && (
                    <>
                      <Button
                        variant="ghost"
                        size="sm"
                        className="h-7 px-2 text-xs"
                        disabled={call.isPending}
                        onClick={() => call.mutate({ op: "request", approver: x.approver })}
                      >
                        {x.status === "not_requested" ? t.request : t.requestAgain}
                      </Button>
                      <Button
                        variant="ghost"
                        size="sm"
                        className="h-7 px-2 text-xs"
                        disabled={call.isPending}
                        onClick={() => setRecording(recording === x.approver ? null : x.approver)}
                      >
                        {t.record}
                      </Button>
                      {!x.required && (x.status === "not_requested" || x.status === "requested") && (
                        <Button
                          variant="ghost"
                          size="sm"
                          className="h-7 px-2 text-xs"
                          disabled={call.isPending}
                          onClick={() => call.mutate({ op: "remove", approver: x.approver })}
                        >
                          {t.remove}
                        </Button>
                      )}
                    </>
                  )}
                </div>
              </div>
              {recording === x.approver && (
                <RecordForm
                  x={x}
                  pending={call.isPending}
                  onCancel={() => setRecording(null)}
                  onSave={(outcome, note, conditions) =>
                    call.mutate({ op: "record", approver: x.approver, outcome, note, conditions })
                  }
                />
              )}
            </li>
          ))}
        </ul>
      )}
      {can && (d.signoff_options ?? []).length > 0 && (
        <div className="flex flex-wrap items-center gap-2">
          <label className="text-xs font-medium" htmlFor="signoff-add">
            {t.add}
          </label>
          <select
            id="signoff-add"
            className={cn(fieldCls, "h-8 w-auto py-0")}
            value={adding}
            onChange={(e) => setAdding(e.target.value)}
          >
            <option value="">{t.addPick}</option>
            {(d.signoff_options ?? []).map((o) => (
              <option key={o.approver} value={o.approver}>
                {o.label}
              </option>
            ))}
          </select>
          <Button
            variant="outline"
            size="sm"
            disabled={!adding || call.isPending}
            onClick={() => call.mutate({ op: "add", approver: adding })}
          >
            {t.addButton}
          </Button>
        </div>
      )}
    </Card>
  );
}

function SignoffLine({ x, ago }: { x: Signoff; ago: (ts: string | null) => string }) {
  const t = useReviewStrings().detail.signoff;
  if (!x.at || !x.by?.name) return null;
  return (
    <div className="text-xs text-muted-foreground" dir="auto">
      <p>
        {t.by(x.by.name, ago(x.at))}
        {x.via === "recorded" ? t.recorded : ""}
      </p>
      {x.conditions.length > 0 && (
        <ul className="list-disc ps-4">
          {x.conditions.map((c, i) => (
            <li key={i}>{c}</li>
          ))}
        </ul>
      )}
      {x.note && <p>{x.note}</p>}
    </div>
  );
}

function RecordForm({
  x,
  pending,
  onSave,
  onCancel,
}: {
  x: Signoff;
  pending: boolean;
  onSave: (outcome: SignoffOutcome, note: string, conditions: string[]) => void;
  onCancel: () => void;
}) {
  const t = useReviewStrings().detail.signoff;
  const [outcome, setOutcome] = useState<SignoffOutcome>("approved");
  const [note, setNote] = useState("");
  const [conds, setConds] = useState("");
  const conditions = conds.split("\n").map((c) => c.trim()).filter(Boolean);
  const ready = note.trim().length >= 5 && (outcome !== "conditional" || conditions.length > 0);
  return (
    <div className="space-y-2 rounded-md bg-muted/30 p-2" data-testid="signoff-record">
      <p className="text-xs font-medium">{t.recordTitle(x.label)}</p>
      <Segmented
        label={t.outcome}
        options={(["approved", "conditional", "rejected"] as const).map((v) => ({ value: v, label: t.outcomes[v] }))}
        value={outcome}
        onChange={(v) => setOutcome(v as SignoffOutcome)}
        className="flex w-full"
      />
      {outcome === "conditional" && (
        <textarea
          className={cn(fieldCls, "min-h-[56px]")}
          aria-label={t.conditions}
          placeholder={t.conditions}
          dir="auto"
          value={conds}
          onChange={(e) => setConds(e.target.value)}
        />
      )}
      <input
        className={cn(fieldCls, "h-9 py-0")}
        aria-label={t.source}
        placeholder={t.source}
        dir="auto"
        value={note}
        onChange={(e) => setNote(e.target.value)}
      />
      <div className="flex gap-2">
        <Button size="sm" disabled={!ready || pending} onClick={() => onSave(outcome, note.trim(), conditions)}>
          {t.save}
        </Button>
        <Button size="sm" variant="ghost" onClick={onCancel}>
          {t.cancel}
        </Button>
      </div>
    </div>
  );
}

/** Under the current decision: which sign-offs an approval still waits for. */
export function PendingSignoffs({ d }: { d: Detail }) {
  const t = useReviewStrings().detail.signoff;
  const open = d.review?.pending_signoffs ?? [];
  if (!open.length) return null;
  const names = open.map((a) => d.signoffs?.find((x) => x.approver === a)?.label ?? a).join(", ");
  return (
    <p className="text-xs text-warning" data-testid="pending-signoffs" dir="auto">
      {t.waitingFor(names)}
    </p>
  );
}
