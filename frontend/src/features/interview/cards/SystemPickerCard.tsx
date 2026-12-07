import { useState } from "react";
import { Check } from "lucide-react";
import { cn } from "@/lib/utils";
import { Segmented } from "@/components/ui/segmented";
import type { CardProps } from "../cardRegistry";
import { systemQid } from "../cardAnswers";
import type { SystemPickerCardSpec } from "../types";
import { CardFrame, ValueChips } from "./CardFrame";
import { CardIcon } from "./icons";
import { categoryIcon } from "./labels";
import { OTHER, OtherText, otherKey } from "./OtherText";
import { useStrings } from "../i18n";

type Access = "read" | "write";

/**
 * System tiles grouped by category; each selected one gets an "Only look / Also change" toggle, except in step 1
 * (`ask_access: false`), where only the systems are asked.
 * Sends `{[qid]: [...], [qid + "_access"]: {system: "read"|"write"}}` for the list question only (DS1, else CP3).
 * Ticking "Something else" opens a text box; what is typed goes along as `[qid + "_other"]`.
 */
export function SystemPickerCard(props: CardProps<SystemPickerCardSpec>) {
  const { spec, onAnswer, busy, answered } = props;
  const t = useStrings();
  const qid = systemQid(spec);
  const askAccess = spec.ask_access !== false;
  // Changing an answer: the systems picked before start ticked ("Only look"; the employee sets the rest again).
  const [access, setAccess] = useState<Record<string, Access>>(() => {
    const now = spec.current?.[qid];
    const known = new Set(spec.systems.map((s) => s.value));
    return Array.isArray(now)
      ? Object.fromEntries(now.filter((v): v is string => typeof v === "string" && known.has(v)).map((v) => [v, "read"]))
      : {};
  });
  const picked = spec.systems.map((s) => s.value).filter((v) => v in access);
  const [text, setText] = useState("");
  const otherPicked = picked.includes(OTHER);

  const groups = new Map<string, SystemPickerCardSpec["systems"]>();
  for (const s of spec.systems) groups.set(s.category, [...(groups.get(s.category) ?? []), s]);

  const toggle = (v: string) =>
    setAccess((a) => {
      if (v in a) {
        const { [v]: _drop, ...rest } = a;
        void _drop;
        return rest;
      }
      return { ...a, [v]: "read" };
    });

  const submit = () =>
    onAnswer({
      [qid]: picked,
      ...(askAccess ? { [`${qid}_access`]: Object.fromEntries(picked.map((v) => [v, access[v]])) } : {}),
      ...(otherPicked && text.trim() ? { [otherKey(qid)]: text.trim() } : {}),
    });

  return (
    <CardFrame
      {...props}
      answeredView={answered && <SystemsAnswered spec={spec} qid={qid} answers={answered} />}
      confirm={{ disabled: picked.length === 0 || (otherPicked && !text.trim()), onClick: submit }}
    >
      <div className="space-y-3">
        {[...groups.entries()].map(([category, systems]) => (
          <section key={category} className="space-y-1.5" aria-label={systems[0]?.category_label ?? category}>
            <h4
              className="flex items-center gap-1.5 text-xs font-medium uppercase tracking-wide text-muted-foreground"
              dir="auto"
            >
              <CardIcon name={categoryIcon(category)} className="size-3.5" />
              {systems[0]?.category_label ?? category}
            </h4>
            <ul className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              {systems.map((s) => {
                const on = s.value in access;
                return (
                  <li
                    key={s.value}
                    className={cn(
                      "flex min-w-0 flex-wrap items-center gap-2 rounded-lg border p-1.5 transition-colors",
                      on ? "border-primary bg-primary/10" : "border-border bg-background",
                    )}
                  >
                    <button
                      type="button"
                      role="checkbox"
                      aria-checked={on}
                      disabled={busy}
                      onClick={() => toggle(s.value)}
                      className="flex min-h-8 min-w-0 flex-1 items-center gap-2 rounded-md px-1.5 text-start text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40 disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      <span
                        className={cn(
                          "flex size-4 shrink-0 items-center justify-center rounded border",
                          on
                            ? "border-primary bg-primary text-primary-foreground"
                            : "border-muted-foreground/40",
                        )}
                        aria-hidden
                      >
                        {on && <Check className="size-3" />}
                      </span>
                      <span dir="auto" className="min-w-0 break-words">
                        {s.label}
                      </span>
                    </button>
                    {on && askAccess && (
                      <Segmented
                        label={t.systems.accessAria(s.label)}
                        options={[
                          { value: "read", label: t.systems.access.read },
                          { value: "write", label: t.systems.access.write },
                        ]}
                        value={access[s.value]}
                        onChange={(v) => setAccess((a) => ({ ...a, [s.value]: v as Access }))}
                        disabled={busy}
                        className="ms-auto"
                      />
                    )}
                  </li>
                );
              })}
            </ul>
          </section>
        ))}
      </div>
      {otherPicked && <OtherText value={text} onChange={setText} busy={busy} />}
    </CardFrame>
  );
}

function SystemsAnswered({
  spec,
  qid,
  answers,
}: {
  spec: SystemPickerCardSpec;
  qid: string;
  answers: Record<string, unknown>;
}) {
  const t = useStrings();
  const list = Array.isArray(answers[qid]) ? (answers[qid] as string[]) : [];
  const acc = (answers[`${qid}_access`] ?? {}) as Record<string, string>;
  const typed = answers[otherKey(qid)];
  const label = (v: string) =>
    v === OTHER && typeof typed === "string" && typed.trim()
      ? typed.trim()
      : (spec.systems.find((s) => s.value === v)?.label ?? v);
  const labels = t.systems.access;
  const access = (v: string) => (labels[acc[v]] ?? labels.read).toLowerCase();
  return (
    <ValueChips values={list.length ? list.map((v) => `${label(v)} · ${access(v)}`) : [t.answer.none]} />
  );
}
