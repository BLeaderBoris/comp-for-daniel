import { Check, Pencil } from "lucide-react";
import { Badge } from "@/components/ui/primitives";
import { EvidenceLabel } from "./EvidenceLabel";
import { useStrings } from "./i18n";
import type { SummarySection } from "./types";

type Item = SummarySection["items"][number];

/**
 * Status chip. For `unsure`/`routed` items "we'll ask …" shows only when the server sends `owner`
 * (CONTRACT 5.1); `value` is the display text ("Not sure yet") and is shown as sent.
 */
function StatusChip({ item }: { item: Item }) {
  const t = useStrings().summary;
  switch (item.status) {
    case "confirmed":
      return (
        <Badge variant="success" aria-label={t.confirmedAria} className="shrink-0">
          <Check className="size-3" />
        </Badge>
      );
    case "inferred":
    case "needs_confirmation":
      return (
        <Badge variant="warning" className="shrink-0">
          {t.pleaseCheck}
        </Badge>
      );
    case "unsure":
    case "routed":
      return item.owner ? (
        <Badge variant="info" dir="auto" className="shrink-0">
          {t.weWillAsk(item.owner)}
        </Badge>
      ) : null;
    default:
      return null;
  }
}

const isOpen = (i: Item) => i.status === "unsure" || i.status === "routed";

function ItemBody({ item: i }: { item: Item }) {
  const t = useStrings().summary;
  return (
    <>
      <div className="flex items-start justify-between gap-2">
        <span className="text-muted-foreground" dir="auto">
          {i.label}
        </span>
        <StatusChip item={i} />
      </div>
      <div className="break-words font-medium" dir="auto">
        {isOpen(i) ? (
          <span className="font-normal italic text-muted-foreground">{i.value || t.notSureYet}</span>
        ) : (
          i.value
        )}
      </div>
    </>
  );
}

/**
 * The live summary: what we have so far, by section. Never shows a tier.
 * With `onEdit` (the request is still open), each answer is a button: clicking it asks that question again in the
 * chat so the employee can give a new answer (UI test, 2026-11-29). `editDisabled` while a turn is in flight.
 */
export function SummaryPanel({
  summary,
  onEdit,
  editDisabled = false,
}: {
  summary: SummarySection[];
  onEdit?: (questionId: string) => void;
  editDisabled?: boolean;
}) {
  const t = useStrings().summary;
  const sections = summary.filter((s) => s.items.length > 0);
  if (!sections.length) return <p className="p-4 text-sm text-muted-foreground">{t.empty}</p>;
  return (
    <div className="space-y-5 p-4" data-testid="summary-panel">
      {sections.map((s) => (
        <section key={s.title}>
          <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground" dir="auto">
            {s.title}
          </h3>
          <ul className="space-y-2">
            {s.items.map((i) => (
              <li key={i.question_id} className="text-sm">
                {onEdit ? (
                  <button
                    type="button"
                    onClick={() => onEdit(i.question_id)}
                    disabled={editDisabled}
                    aria-label={t.changeAria(i.label)}
                    className="group -mx-1.5 block w-full rounded-md px-1.5 py-1 text-start transition-colors hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40 disabled:cursor-not-allowed disabled:opacity-60"
                  >
                    <ItemBody item={i} />
                    <span className="mt-0.5 hidden items-center gap-1 text-xs text-primary group-hover:inline-flex group-focus-visible:inline-flex">
                      <Pencil className="size-3" aria-hidden />
                      {t.change}
                    </span>
                  </button>
                ) : (
                  <ItemBody item={i} />
                )}
                {i.evidence && <EvidenceLabel text={i.evidence} />}
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}
