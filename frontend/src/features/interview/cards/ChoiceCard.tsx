import { useState } from "react";
import { cn } from "@/lib/utils";
import { useStrings } from "../i18n";
import { ChipGroup } from "@/components/ui/chip-group";
import type { CardProps } from "../cardRegistry";
import type { ChoiceCardSpec } from "../types";
import { CardFrame, ValueChips } from "./CardFrame";
import { EXCLUSIVE_VALUES } from "./labels";
import { OTHER, OtherText, otherKey, withOtherText } from "./OtherText";
import { tapChipClass } from "./styles";

/**
 * Single choice: each option is a button that answers at once (a radio group would submit on every arrow key).
 * Multi choice: checkbox chips plus [Confirm]. Options like "Neither" / "None" clear the others.
 * "Something else" (`other`) opens a text box; what is typed goes along as `<qid>_other`.
 */
export function ChoiceCard(props: CardProps<ChoiceCardSpec>) {
  const { spec, onAnswer, busy, answered } = props;
  const t = useStrings();
  const qid = spec.question_ids[0];
  const now = spec.current?.[qid];
  const optionValues = new Set(spec.options.map((o) => o.value));
  const [picked, setPicked] = useState<string[]>(() =>
    Array.isArray(now) ? now.filter((v): v is string => typeof v === "string" && optionValues.has(v)) : [],
  );
  const [typing, setTyping] = useState(false);
  const [text, setText] = useState("");
  const withText = (answer: Record<string, unknown>) => (text.trim() ? { ...answer, [otherKey(qid)]: text.trim() } : answer);
  const otherPicked = spec.multi ? picked.includes(OTHER) : typing;

  const onMultiChange = (next: string[]) => {
    const added = next.find((v) => !picked.includes(v));
    if (added && EXCLUSIVE_VALUES.has(added)) return setPicked([added]);
    setPicked(added ? next.filter((v) => !EXCLUSIVE_VALUES.has(v)) : next);
  };

  const label = (v: unknown) => spec.options.find((o) => o.value === v)?.label ?? String(v);
  const chosen = answered?.[qid];
  const chosenList = Array.isArray(chosen) ? chosen : [chosen];
  const answeredView = (
    <ValueChips values={withOtherText(chosenList.map(label), chosenList, answered?.[otherKey(qid)])} />
  );

  return (
    <CardFrame
      {...props}
      answeredView={answeredView}
      confirm={
        spec.multi
          ? {
              disabled: picked.length === 0 || (otherPicked && !text.trim()),
              onClick: () => onAnswer(otherPicked ? withText({ [qid]: picked }) : { [qid]: picked }),
            }
          : undefined
      }
    >
      {spec.multi ? (
        <ChipGroup
          multiple
          label={spec.title}
          options={spec.options}
          value={picked}
          onChange={onMultiChange}
          disabled={busy}
        />
      ) : (
        <div role="group" aria-label={spec.title} className="flex flex-wrap gap-2">
          {spec.options.map((o) => (
            <button
              key={o.value}
              type="button"
              disabled={busy}
              aria-expanded={o.value === OTHER ? typing : undefined}
              aria-current={o.value === now ? "true" : undefined}
              className={cn(tapChipClass, o.value === now && "border-primary bg-primary/10")}
              onClick={() => (o.value === OTHER ? setTyping(true) : onAnswer({ [qid]: o.value }))}
            >
              <span dir="auto" className="break-words">
                {o.label}
              </span>
              {o.value === now && <span className="ms-1.5 text-xs font-normal text-primary">{t.card.current}</span>}
            </button>
          ))}
        </div>
      )}
      {otherPicked && (
        <OtherText
          value={text}
          onChange={setText}
          onSend={spec.multi ? undefined : () => onAnswer(withText({ [qid]: OTHER }))}
          onCancel={spec.multi ? undefined : () => setTyping(false)}
          busy={busy}
        />
      )}
    </CardFrame>
  );
}
