import { useState } from "react";
import { cn } from "@/lib/utils";
import type { CardProps } from "../cardRegistry";
import type { PatternPickerCardSpec } from "../types";
import { AnsweredLine, CardFrame } from "./CardFrame";
import { CardIcon } from "./icons";
import { OTHER, OtherText, otherKey } from "./OtherText";
import { useStrings } from "../i18n";

export const SOMETHING_ELSE = OTHER;

const tileClass = cn(
  "flex min-h-16 min-w-0 flex-col items-center justify-center gap-1.5 rounded-lg border border-border bg-background p-2 text-center text-xs transition-colors sm:text-sm",
  "hover:border-primary/50 hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40",
  "disabled:cursor-not-allowed disabled:opacity-50",
);

/**
 * Up to 8 pattern tiles plus "Something else" (unless the spec sets `allow_other: false`).
 * Tapping a tile answers `{ST1: pattern_id}` at once. "Something else" opens a text box first and answers
 * `{ST1: "other", ST1_other: "<what they typed>"}`.
 */
export function PatternPickerCard(props: CardProps<PatternPickerCardSpec>) {
  const { spec, onAnswer, busy, answered } = props;
  const qid = spec.question_ids[0] ?? "ST1";
  const patterns = spec.patterns.slice(0, 8);
  const t = useStrings();
  const other = { id: SOMETHING_ELSE, title: t.answer.somethingElse, icon: "lightbulb" };
  const tiles = spec.allow_other === false ? patterns : [...patterns, other];
  const [typing, setTyping] = useState(false);
  const [text, setText] = useState("");

  const chosen = answered?.[qid];
  const typed = answered?.[otherKey(qid)];
  const chosenTitle =
    chosen === SOMETHING_ELSE && typeof typed === "string" && typed.trim()
      ? typed.trim()
      : ([...tiles, other].find((p) => p.id === chosen)?.title ?? String(chosen));

  const send = () => onAnswer({ [qid]: SOMETHING_ELSE, [otherKey(qid)]: text.trim() });

  return (
    <CardFrame {...props} answeredView={<AnsweredLine>{chosenTitle}</AnsweredLine>}>
      <div role="group" aria-label={spec.title} className="grid grid-cols-2 gap-2 sm:grid-cols-3">
        {tiles.map((p) => {
          const isOther = p.id === SOMETHING_ELSE;
          return (
            <button
              key={p.id}
              type="button"
              disabled={busy}
              aria-expanded={isOther ? typing : undefined}
              className={cn(tileClass, isOther && "border-dashed", isOther && typing && "border-primary bg-primary/10")}
              onClick={() => (isOther ? setTyping(true) : onAnswer({ [qid]: p.id }))}
            >
              <CardIcon name={p.icon} className="size-5 text-primary" />
              <span dir="auto" className="break-words leading-tight">
                {p.title}
              </span>
            </button>
          );
        })}
      </div>
      {typing && (
        <OtherText value={text} onChange={setText} onSend={send} onCancel={() => setTyping(false)} busy={busy} />
      )}
    </CardFrame>
  );
}
