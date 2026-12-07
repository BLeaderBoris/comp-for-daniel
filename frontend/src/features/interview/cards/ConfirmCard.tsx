import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { Pencil } from "lucide-react";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/primitives";
import { ChipGroup } from "@/components/ui/chip-group";
import type { CardProps } from "../cardRegistry";
import { confirmChanged, confirmValueText } from "../cardAnswers";
import type { ConfirmCardSpec } from "../types";
import { EvidenceLabel } from "../EvidenceLabel";
import { useLang, useStrings } from "../i18n";
import { AnsweredLine, CardFrame } from "./CardFrame";
import { tapChipClass } from "./styles";

type Item = ConfirmCardSpec["items"][number];
/** A display string (unchanged, or a free-text / single-option edit) or a list of option values (multi edit). */
type Value = string | string[];

const sameSet = (a: string[], b: string[]) => a.length === b.length && a.every((x) => b.includes(x));

/** The option values a multi item starts with: the current edit, else the stored `raw` list, else matched labels. */
function initialPicks(item: Item, current: Value): string[] {
  const values = new Set((item.options ?? []).map((o) => o.value));
  if (Array.isArray(current)) return current;
  if (Array.isArray(item.raw))
    return item.raw.filter((v): v is string => typeof v === "string" && values.has(v));
  const parts = current.split(",").map((p) => p.trim());
  return (item.options ?? [])
    .filter((o) => parts.includes(o.label) || parts.includes(o.value))
    .map((o) => o.value);
}

/**
 * Inferred items as editable chips. [Yes, that's right] sends every value; a tapped chip opens an inline
 * edit: free text, the item's options (single), or a multi-select chip group plus Save (`multi`). Edited
 * values are sent as is (a multi edit as a list of option values); the rest go back unchanged.
 */
export function ConfirmCard(props: CardProps<ConfirmCardSpec>) {
  const { spec, onAnswer, busy, answered } = props;
  const [values, setValues] = useState<Record<string, Value>>(() =>
    Object.fromEntries(spec.items.map((i) => [i.question_id, i.value])),
  );
  const [editing, setEditing] = useState<string | null>(null);
  const lang = useLang();
  const t = useStrings();
  const chipRefs = useRef<Record<string, HTMLButtonElement | null>>({});
  const returnFocus = useRef<string | null>(null);

  useEffect(() => {
    if (editing === null && returnFocus.current) {
      chipRefs.current[returnFocus.current]?.focus();
      returnFocus.current = null;
    }
  }, [editing]);

  const edited = spec.items.some((i) => confirmChanged(i, values[i.question_id]));
  const close = (qid: string) => {
    returnFocus.current = qid;
    setEditing(null);
  };
  const save = (item: Item, v: Value) => {
    const qid = item.question_id;
    if (Array.isArray(v)) {
      // Picking exactly what was stored is no change: send the original display value back.
      const raw = Array.isArray(item.raw) ? item.raw.map(String) : null;
      if (v.length) setValues((s) => ({ ...s, [qid]: raw && sameSet(v, raw) ? item.value : v }));
    } else {
      const t = v.trim();
      if (t) setValues((s) => ({ ...s, [qid]: t }));
    }
    close(qid);
  };

  const answeredView = answered && (
    <ul className="space-y-1">
      {spec.items.map((i) => {
        const v = answered[i.question_id];
        const changed = confirmChanged(i, v);
        return (
          <li key={i.question_id}>
            <AnsweredLine>
              <span className="text-muted-foreground">{i.label}: </span>
              <span className={cn(changed && "font-medium")}>{confirmValueText(i, v, lang)}</span>
              {changed && <span className="text-xs text-muted-foreground"> {t.confirm.changed}</span>}
            </AnsweredLine>
          </li>
        );
      })}
    </ul>
  );

  return (
    <CardFrame
      {...props}
      answeredView={answeredView}
      confirm={{
        label: edited ? t.card.saveChanges : t.card.yesRight,
        disabled: editing !== null,
        onClick: () => onAnswer({ ...values }),
      }}
    >
      <p className="mb-2 text-xs text-muted-foreground" dir="auto">
        {t.confirm.hint}
      </p>
      <ul className="flex flex-col gap-2">
        {spec.items.map((i) =>
          editing === i.question_id ? (
            <li key={i.question_id}>
              <ItemEditor
                item={i}
                value={values[i.question_id]}
                busy={busy}
                onSave={(v) => save(i, v)}
                onCancel={() => close(i.question_id)}
              />
            </li>
          ) : (
            <li key={i.question_id} className="min-w-0">
              <button
                ref={(el) => {
                  chipRefs.current[i.question_id] = el;
                }}
                type="button"
                disabled={busy}
                onClick={() => setEditing(i.question_id)}
                aria-label={t.confirm.changeAria(i.label, confirmValueText(i, values[i.question_id], lang))}
                className={cn(
                  tapChipClass,
                  "w-full justify-between rounded-lg text-start sm:w-auto",
                  confirmChanged(i, values[i.question_id]) && "border-primary/60",
                )}
              >
                <span dir="auto" className="min-w-0 break-words">
                  <span className="text-muted-foreground">{i.label}: </span>
                  {confirmValueText(i, values[i.question_id], lang)}
                </span>
                <Pencil className="size-3.5 shrink-0 text-muted-foreground" aria-hidden />
              </button>
              {i.evidence && <EvidenceLabel text={i.evidence} />}
            </li>
          ),
        )}
      </ul>
    </CardFrame>
  );
}

function ItemEditor({
  item,
  value,
  busy,
  onSave,
  onCancel,
}: {
  item: Item;
  value: Value;
  busy: boolean;
  onSave: (v: Value) => void;
  onCancel: () => void;
}) {
  const t = useStrings();
  const multi = !!item.multi && !!item.options?.length;
  const [draft, setDraft] = useState(Array.isArray(value) ? value.join(", ") : value);
  const [picks, setPicks] = useState<string[]>(() => (multi ? initialPicks(item, value) : []));
  const inputRef = useRef<HTMLInputElement>(null);
  const firstOptionRef = useRef<HTMLButtonElement>(null);
  const groupRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    (inputRef.current ?? firstOptionRef.current ?? groupRef.current?.querySelector("button"))?.focus();
  }, []);

  const onKeyDown = (e: KeyboardEvent) => {
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      onCancel();
    } else if (e.key === "Enter" && !item.options?.length) {
      e.preventDefault();
      onSave(draft);
    }
  };

  return (
    <div className="space-y-2 rounded-lg border border-primary/40 bg-background p-2" onKeyDown={onKeyDown}>
      {multi ? (
        <div ref={groupRef} className="space-y-1">
          <span className="block text-xs text-muted-foreground" dir="auto">
            {item.label}
          </span>
          <ChipGroup
            multiple
            label={item.label}
            options={item.options ?? []}
            value={picks}
            onChange={setPicks}
            disabled={busy}
          />
        </div>
      ) : item.options?.length ? (
        <div role="group" aria-label={item.label} className="flex flex-wrap gap-2">
          <span className="w-full text-xs text-muted-foreground" dir="auto">
            {item.label}
          </span>
          {item.options.map((o, idx) => (
            <button
              key={o.value}
              ref={idx === 0 ? firstOptionRef : undefined}
              type="button"
              disabled={busy}
              aria-pressed={o.value === value || o.label === value}
              onClick={() => onSave(o.value)}
              className={cn(
                tapChipClass,
                (o.value === value || o.label === value) && "border-primary bg-primary/10",
              )}
            >
              <span dir="auto">{o.label}</span>
            </button>
          ))}
        </div>
      ) : (
        <label className="block space-y-1">
          <span className="text-xs text-muted-foreground" dir="auto">
            {item.label}
          </span>
          <Input
            ref={inputRef}
            dir="auto"
            value={draft}
            disabled={busy}
            onChange={(e) => setDraft(e.target.value)}
          />
        </label>
      )}
      <div className="flex gap-2">
        {multi && (
          <Button size="sm" disabled={busy || picks.length === 0} onClick={() => onSave(picks)}>
            {t.card.save}
          </Button>
        )}
        {!item.options?.length && (
          <Button size="sm" disabled={busy || !draft.trim()} onClick={() => onSave(draft)}>
            {t.card.save}
          </Button>
        )}
        <Button size="sm" variant="ghost" disabled={busy} onClick={onCancel}>
          {t.card.cancel}
        </Button>
      </div>
    </div>
  );
}
