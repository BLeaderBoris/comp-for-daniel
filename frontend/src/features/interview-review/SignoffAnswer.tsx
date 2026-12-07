import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { CheckCircle2 } from "lucide-react";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Card, Input } from "@/components/ui/primitives";
import { Segmented } from "@/components/ui/segmented";
import { useReviewStrings } from "./i18n";
import type { SignoffOutcome, SignoffRequestView } from "./types";

const areaCls =
  "min-h-[64px] w-full rounded-md border bg-background px-3 py-2 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring";

/**
 * A specialist's sign-off behind a link (no sign-in; the token is the permission, for one answer). They read the
 * initiative, its risk level and the decision so far, then sign off, sign off with conditions, or say why not.
 */
export function SignoffAnswer({ token, v }: { token: string; v: SignoffRequestView }) {
  const t = useReviewStrings().dashboard.signoff;
  const [outcome, setOutcome] = useState<SignoffOutcome>("approved");
  const [conds, setConds] = useState("");
  const [note, setNote] = useState("");
  const [name, setName] = useState("");
  const conditions = conds.split("\n").map((c) => c.trim()).filter(Boolean);
  const send = useMutation({
    mutationFn: () => api.signoffAnswer(token, outcome, note.trim(), conditions, name.trim()),
  });
  const ready =
    (outcome !== "conditional" || conditions.length > 0) && (outcome !== "rejected" || note.trim().length > 0);

  if (send.isSuccess) {
    return (
      <Card className="flex flex-col items-center gap-2 p-6 text-center text-sm" role="status">
        <CheckCircle2 className="size-6 text-emerald-600" />
        {send.data.message}
      </Card>
    );
  }
  const r = v.risk;
  return (
    <div className="space-y-4" data-testid="signoff-answer">
      <header className="space-y-1">
        <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">{t.kicker(v.specialist)}</p>
        <h1 className="text-lg font-semibold" dir="auto">
          {v.initiative_title}
        </h1>
        <p className="text-sm text-muted-foreground" dir="auto">
          {t.intro(v.requested_by, v.employee)}
        </p>
      </header>
      <Card className="space-y-3 p-5 text-sm" dir="auto">
        {r && (
          <div className="space-y-1">
            <p className="font-medium">{t.risk(r.level, r.name)}</p>
            {r.reason && <p className="text-muted-foreground">{r.reason.replace(/^to confirm: /, "")}</p>}
            {r.system_labels.length > 0 && (
              <p>
                <span className="font-medium">{t.systems}:</span> {r.system_labels.join(", ")}
              </p>
            )}
            {r.requirement_labels.length > 0 && (
              <div>
                <span className="font-medium">{t.needs}:</span>
                <ul className="list-disc ps-4">
                  {r.requirement_labels.map((x) => (
                    <li key={x}>{x}</li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}
        {v.decision?.status && (
          <div className="space-y-1">
            <p className="font-medium">{t.decision}</p>
            {v.decision.scope && (
              <p>
                {t.scope}: {v.decision.scope}
              </p>
            )}
            {v.decision.conditions.length > 0 && (
              <ul className="list-disc ps-4 text-muted-foreground">
                {v.decision.conditions.map((c, i) => (
                  <li key={i}>{c}</li>
                ))}
              </ul>
            )}
          </div>
        )}
        <details>
          <summary className="cursor-pointer font-medium">{t.answers}</summary>
          <div className="mt-2 space-y-3">
            {v.sections.map((sec) => (
              <div key={sec.title}>
                <p className="text-xs font-semibold text-muted-foreground">{sec.title}</p>
                <dl className="space-y-0.5 text-xs">
                  {sec.items.map((i, n) => (
                    <div key={i.question_id ?? n} className="flex gap-2">
                      <dt className="text-muted-foreground">{i.label}:</dt>
                      <dd>{i.value}</dd>
                    </div>
                  ))}
                </dl>
              </div>
            ))}
          </div>
        </details>
      </Card>
      <Card className="space-y-3 p-5 text-sm">
        <Segmented
          label={t.outcome}
          options={(["approved", "conditional", "rejected"] as const).map((o) => ({ value: o, label: t.outcomes[o] }))}
          value={outcome}
          onChange={(o) => setOutcome(o as SignoffOutcome)}
          className="flex w-full"
        />
        {outcome === "conditional" && (
          <textarea
            className={areaCls}
            aria-label={t.conditionsLabel}
            placeholder={t.conditionsLabel}
            dir="auto"
            value={conds}
            onChange={(e) => setConds(e.target.value)}
          />
        )}
        <textarea
          className={cn(areaCls, "min-h-[48px]")}
          aria-label={outcome === "rejected" ? t.reason : t.note}
          placeholder={outcome === "rejected" ? t.reason : t.note}
          dir="auto"
          value={note}
          onChange={(e) => setNote(e.target.value)}
        />
        <Input aria-label={t.name} placeholder={t.name} dir="auto" value={name} onChange={(e) => setName(e.target.value)} />
        {send.isError && (
          <p className="text-xs text-destructive" role="alert">
            {send.error instanceof Error ? send.error.message : t.saveFailed}
          </p>
        )}
        <Button disabled={!ready || send.isPending} onClick={() => send.mutate()}>
          {t.send}
        </Button>
      </Card>
    </div>
  );
}
