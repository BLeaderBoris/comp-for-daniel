import * as AlertDialogPrimitive from "@radix-ui/react-alert-dialog";
import { ShieldAlert } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useLang, useStrings } from "./i18n";
import type { PiiWarning } from "./types";

/**
 * Shown when `interview_upload_done` answers with a PII warning. Nothing has reached the AI yet. The employee
 * either uploads an anonymized copy instead (the file is deleted) or confirms the details are made up / not
 * visible and continues (the server hides what it found before reading).
 */
export function PiiWarningDialog({
  warning,
  busy,
  onContinue,
  onReplace,
}: {
  warning: PiiWarning | null;
  busy: boolean;
  onContinue: () => void;
  onReplace: () => void;
}) {
  const lang = useLang();
  const t = useStrings().pii;
  return (
    // Open while there is a warning; Cancel or Escape means "upload an anonymized copy instead".
    <AlertDialogPrimitive.Root open={!!warning} onOpenChange={(o) => !o && !busy && onReplace()}>
      <AlertDialogPrimitive.Portal>
        <AlertDialogPrimitive.Overlay className="fixed inset-0 z-50 bg-black/40 animate-fade-in" />
        <AlertDialogPrimitive.Content
          className="fixed left-1/2 top-1/2 z-50 w-[calc(100%-2rem)] max-w-md -translate-x-1/2 -translate-y-1/2 rounded-lg border bg-background p-6 shadow-xl animate-fade-in focus:outline-none"
          data-testid="pii-dialog"
          dir={lang === "he" ? "rtl" : "ltr"}
          lang={lang}
        >
          {warning && (
            <>
              <AlertDialogPrimitive.Title className="flex items-center gap-2 text-base font-semibold">
                <ShieldAlert className="size-5 shrink-0 text-amber-600" aria-hidden />
                {t.titles[warning.reason]}
              </AlertDialogPrimitive.Title>
              <AlertDialogPrimitive.Description className="mt-2 text-sm text-muted-foreground" dir="auto">
                {warning.message}
              </AlertDialogPrimitive.Description>
              {warning.found.length > 0 && (
                <ul className="mt-3 flex flex-wrap gap-1.5" aria-label={t.foundAria}>
                  {warning.found.map((f) => (
                    <li
                      key={f}
                      className="rounded-full border bg-amber-500/10 px-2.5 py-0.5 text-xs"
                      dir="auto"
                    >
                      {f}
                    </li>
                  ))}
                </ul>
              )}
              <p className="mt-3 text-xs text-muted-foreground" dir="auto">
                {t.notSent(warning.filename)}
              </p>
              <div className="mt-6 flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
                <AlertDialogPrimitive.Cancel asChild>
                  <Button variant="outline" disabled={busy}>
                    {t.replace}
                  </Button>
                </AlertDialogPrimitive.Cancel>
                {/* A plain button, not AlertDialog.Action: closing must not also fire onOpenChange → discard. */}
                <Button onClick={onContinue} disabled={busy}>
                  {warning.reason === "found" ? t.madeUp : t.anonymized}
                </Button>
              </div>
            </>
          )}
        </AlertDialogPrimitive.Content>
      </AlertDialogPrimitive.Portal>
    </AlertDialogPrimitive.Root>
  );
}
