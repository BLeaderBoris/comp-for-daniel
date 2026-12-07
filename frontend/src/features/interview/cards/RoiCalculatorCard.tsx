import { useMemo, useState } from "react";
import { Slider } from "@/components/ui/slider";
import { ChipGroup } from "@/components/ui/chip-group";
import { Segmented } from "@/components/ui/segmented";
import type { CardProps } from "../cardRegistry";
import type { RoiCalculatorCardSpec } from "../types";
import { AnsweredLine, CardFrame, ValueChips } from "./CardFrame";
import { labelOr } from "./labels";
import { useLang, useStrings } from "../i18n";
import { computeRoi, formatNumber, hourlyCostOf, peopleSteps, sharePctFromDefault } from "./roi";

/**
 * Three sliders (people, hours per week each, share of time saved) with live yearly hours and value.
 * Answer: `{US2: people, VL2: hours per week each, VL3: share saved 0..1, VL4: yearly value, VL5: confidence}`,
 * plus `VL1` (a text question) as the picked chips' labels joined with ", " — only when chips were picked.
 * The hourly cost is `hourly_cost_by_role[role]` when the pack has one, else `hourly_cost`.
 */
export function RoiCalculatorCard(props: CardProps<RoiCalculatorCardSpec>) {
  const { spec, onAnswer, busy, answered } = props;
  const steps = useMemo(() => peopleSteps(spec.defaults.people), [spec.defaults.people]);
  const [peopleIdx, setPeopleIdx] = useState(() =>
    steps.indexOf(Math.min(500, Math.max(1, Math.round(spec.defaults.people)))),
  );
  const [hours, setHours] = useState(() => Math.min(40, Math.max(0, spec.defaults.hours_per_week)));
  const [sharePct, setSharePct] = useState(() => sharePctFromDefault(spec.defaults.share_saved));
  const [chips, setChips] = useState<string[]>([]);
  const [confidence, setConfidence] = useState("medium");
  const lang = useLang();
  const t = useStrings();
  const fmt = (n: number) => formatNumber(n, lang);

  const people = steps[peopleIdx] ?? 1;
  const hourlyCost = hourlyCostOf(spec);
  const { yearlyHours, yearlyValue } = computeRoi({
    people,
    hoursPerWeek: hours,
    sharePct,
    workingWeeks: spec.working_weeks,
    hourlyCost,
  });

  const submit = () =>
    onAnswer({
      US2: people,
      VL2: hours,
      VL3: sharePct / 100,
      VL4: yearlyValue,
      VL5: confidence,
      ...(chips.length ? { VL1: chips.map((c) => labelOr(t.roi.valueChips, c)).join(", ") } : {}),
    });

  return (
    <CardFrame
      {...props}
      answeredView={answered && <RoiAnswered spec={spec} answers={answered} />}
      confirm={{ label: t.card.useNumbers, onClick: submit }}
    >
      <div className="space-y-4">
        {/* Sliders stay physical (low on the left) in Hebrew too. */}
        <div dir="ltr" className="space-y-4">
          <Slider
            label={t.roi.people}
            min={0}
            max={steps.length - 1}
            value={peopleIdx}
            onChange={setPeopleIdx}
            format={(i) => fmt(steps[i])}
            valueText={(i) => t.roi.peopleText(fmt(steps[i]), steps[i])}
            disabled={busy}
          />
          <Slider
            label={t.roi.hoursPerWeek}
            min={0}
            max={40}
            step={0.5}
            value={hours}
            onChange={setHours}
            format={(h) => t.roi.hoursUnit(fmt(h))}
            valueText={(h) => t.roi.hoursText(fmt(h), h)}
            disabled={busy}
          />
          <Slider
            label={t.roi.share}
            min={0}
            max={100}
            step={5}
            value={sharePct}
            onChange={setSharePct}
            format={(p) => `${p}%`}
            valueText={(p) => t.roi.percentText(p)}
            disabled={busy}
          />
        </div>

        <div
          className="grid grid-cols-2 gap-2 rounded-lg border bg-background p-3"
          aria-live="polite"
          aria-atomic="true"
          data-testid="roi-figures"
        >
          <div className="min-w-0">
            <div className="text-xs text-muted-foreground" dir="auto">
              {t.roi.hoursSavedYear}
            </div>
            <div className="text-lg font-semibold tabular-nums" data-testid="roi-hours">
              {fmt(yearlyHours)}
            </div>
          </div>
          <div className="min-w-0">
            <div className="text-xs text-muted-foreground" dir="auto">
              {t.roi.valueYear}
            </div>
            <div className="text-lg font-semibold tabular-nums" data-testid="roi-value">
              ≈ {fmt(yearlyValue)}
            </div>
          </div>
          <p className="col-span-2 text-xs text-muted-foreground" dir="auto">
            {t.roi.estimate(fmt(people), fmt(hours), sharePct, spec.working_weeks, fmt(hourlyCost))}
          </p>
        </div>

        {spec.value_chips.length > 0 && (
          <div className="space-y-1.5">
            <div className="text-sm" dir="auto">
              {t.roi.otherValue}
            </div>
            <ChipGroup
              multiple
              label={t.roi.otherValueAria}
              options={spec.value_chips.map((c) => ({ value: c, label: labelOr(t.roi.valueChips, c) }))}
              value={chips}
              onChange={setChips}
              disabled={busy}
            />
          </div>
        )}

        <div className="flex flex-wrap items-center gap-2">
          <span className="text-sm" dir="auto">
            {t.roi.howSure}
          </span>
          <Segmented
            label={t.roi.howSure}
            options={Object.entries(t.roi.confidence).map(([value, label]) => ({ value, label }))}
            value={confidence}
            onChange={setConfidence}
            disabled={busy}
          />
        </div>
      </div>
    </CardFrame>
  );
}

function RoiAnswered({ spec, answers }: { spec: RoiCalculatorCardSpec; answers: Record<string, unknown> }) {
  const lang = useLang();
  const t = useStrings();
  const fmt = (n: number) => formatNumber(n, lang);
  const people = Number(answers.US2);
  const hours = Number(answers.VL2);
  const value = Number(answers.VL4);
  const cost = hourlyCostOf(spec);
  const yearlyHours = cost > 0 ? Math.round(value / cost) : null;
  // VL1 is text now (labels joined); older answers may still carry the chip codes as a list.
  const chips =
    typeof answers.VL1 === "string" && answers.VL1
      ? answers.VL1.split(", ")
      : Array.isArray(answers.VL1)
        ? (answers.VL1 as string[]).map((c) => labelOr(t.roi.valueChips, c))
        : [];
  const conf = typeof answers.VL5 === "string" ? labelOr(t.roi.confidence, answers.VL5) : null;
  return (
    <div className="space-y-2">
      <AnsweredLine>
        {t.roi.answered(
          fmt(people),
          people,
          fmt(hours),
          yearlyHours !== null ? fmt(yearlyHours) : null,
          fmt(value),
          conf,
        )}
      </AnsweredLine>
      {chips.length > 0 && <ValueChips values={chips} />}
    </div>
  );
}
