import { useRef, useState, type DragEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import { FileUp, ShieldCheck, X } from "lucide-react";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import type { InterviewApi } from "./interviewClient";
import { useStrings, type Strings } from "./i18n";
import type { UploadLimits } from "./types";

/** Used until the server's limits arrive (the default pack's). The server checks the real ones anyway. */
const FALLBACK_ACCEPT = ".pdf,.docx,.pptx,.xlsx,.csv,.txt,.png,.jpg,.jpeg,.webp,.html,.htm,.json,.zip";

function limitsLine(l: UploadLimits | undefined, t: Strings["upload"]): string {
  if (!l) return "";
  const parts = [t.upTo(l.max_mb)];
  if (l.max_pages) parts.push(t.maxPages(l.max_pages));
  parts.push(l.keep_files ? t.keepFiles : t.dontKeep);
  return parts.join(" · ");
}

/**
 * The upload card: "Upload anonymized examples". Opened from the composer's paperclip. The pick or drop goes to
 * `onFile`; size and type are checked here for a quick message and again on the server (the pack decides).
 */
export function UploadPanel({
  initiativeId,
  client,
  busy,
  onFile,
  onClose,
}: {
  initiativeId: string;
  client: InterviewApi;
  busy: boolean;
  onFile: (file: File) => void;
  onClose: () => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [drag, setDrag] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const t = useStrings().upload;
  const limits = useQuery({
    queryKey: ["interview", "upload-limits", initiativeId],
    queryFn: () => client.interviewUploadLimits(initiativeId),
    staleTime: Infinity,
    retry: false,
  });
  const l = limits.data;

  const take = (file: File | undefined) => {
    if (!file || busy) return;
    const ext = file.name.split(".").pop()?.toLowerCase() ?? "";
    if (l && !l.allowed_types.includes(ext)) {
      setProblem(t.cantTake(ext, l.allowed_types.join(", ")));
      return;
    }
    if (l && file.size > l.max_mb * 1024 * 1024) {
      setProblem(t.tooLarge(l.max_mb));
      return;
    }
    setProblem(null);
    onFile(file);
  };

  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setDrag(false);
    take(e.dataTransfer.files?.[0]);
  };

  return (
    <div className="rounded-lg border bg-card p-4 shadow-sm animate-fade-in" data-testid="upload-panel">
      <div className="flex items-start justify-between gap-2">
        <div>
          <div className="font-medium">{t.title}</div>
          <p className="mt-0.5 text-sm text-muted-foreground">{t.intro}</p>
        </div>
        <Button variant="ghost" size="icon-sm" onClick={onClose} aria-label={t.closeAria}>
          <X />
        </Button>
      </div>

      <ul className="mt-3 grid gap-1 text-sm sm:grid-cols-2">
        {t.kinds.map((k) => (
          <li key={k} className="flex items-start gap-1.5 text-muted-foreground">
            <span aria-hidden className="mt-1.5 size-1 shrink-0 rounded-full bg-muted-foreground/60" />
            {k}
          </li>
        ))}
      </ul>

      <div className="mt-3 flex items-start gap-2 rounded-md bg-amber-500/10 px-3 py-2 text-sm">
        <ShieldCheck className="mt-0.5 size-4 shrink-0 text-amber-600" aria-hidden />
        <span>{t.privacy}</span>
      </div>

      <div
        onDragOver={(e) => {
          e.preventDefault();
          setDrag(true);
        }}
        onDragLeave={() => setDrag(false)}
        onDrop={onDrop}
        className={cn(
          "mt-3 flex flex-col items-center gap-2 rounded-md border-2 border-dashed px-4 py-5 text-center text-sm transition-colors",
          drag ? "border-primary bg-primary/5" : "border-muted-foreground/25",
        )}
      >
        <FileUp className="size-5 text-muted-foreground" aria-hidden />
        <span className="text-muted-foreground">{t.drop}</span>
        <Button size="sm" onClick={() => input.current?.click()} disabled={busy}>
          {t.choose}
        </Button>
        <input
          ref={input}
          type="file"
          className="hidden"
          accept={l?.accept ?? FALLBACK_ACCEPT}
          data-testid="upload-input"
          onChange={(e) => {
            take(e.target.files?.[0]);
            e.target.value = "";
          }}
        />
      </div>
      {problem && (
        <p className="mt-2 text-sm text-destructive" role="alert">
          {problem}
        </p>
      )}
      {l && <p className="mt-2 text-xs text-muted-foreground">{limitsLine(l, t)}</p>}
    </div>
  );
}
