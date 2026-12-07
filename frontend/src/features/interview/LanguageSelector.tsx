import { Languages } from "lucide-react";
import { Segmented } from "@/components/ui/segmented";
import { STRINGS, useStrings, type Lang, type LangMode } from "./i18n";

/** Each language's name in its own script, whatever the page language. */
const NATIVE: Record<Lang, string> = { he: STRINGS.he.language.hebrew, en: STRINGS.en.language.english };

/**
 * Session 13: the 3-state language selector in the interview header: Auto · עברית · English.
 * On Auto it shows the resolved language, e.g. "Auto (עברית)" / "אוטומטי (English)".
 */
export function LanguageSelector({
  mode,
  language,
  onChange,
  disabled,
  className,
}: {
  mode: LangMode;
  language: Lang;
  onChange: (mode: LangMode) => void;
  disabled?: boolean;
  className?: string;
}) {
  const t = useStrings().language;
  const options = [
    { value: "auto", label: mode === "auto" ? t.autoWith(NATIVE[language]) : t.auto },
    { value: "he", label: <span lang="he">{NATIVE.he}</span> },
    { value: "en", label: <span lang="en">{NATIVE.en}</span> },
  ];
  return (
    <div className={className} data-testid="language-selector">
      <Languages className="hidden size-4 shrink-0 text-muted-foreground sm:block" aria-hidden />
      <Segmented
        label={t.label}
        options={options}
        value={mode}
        onChange={(v) => v !== mode && onChange(v as LangMode)}
        disabled={disabled}
        className="text-xs"
      />
    </div>
  );
}
