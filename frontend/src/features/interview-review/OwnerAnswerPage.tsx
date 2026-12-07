import { useState } from "react";
import { useParams } from "react-router-dom";
import { useMutation, useQuery } from "@tanstack/react-query";
import { CheckCircle2, CircleHelp, Lock } from "lucide-react";
import { api, ApiError } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Card, Input, Spinner } from "@/components/ui/primitives";
import { ChipGroup } from "@/components/ui/chip-group";
import { LanguageProvider } from "@/features/interview/i18n";
import { LanguageSelector } from "@/features/interview/LanguageSelector";
import { useReviewLanguage, useReviewStrings } from "./i18n";
import { SignoffAnswer } from "./SignoffAnswer";

const UNSURE = "__unsure__";

function Shell({ children }: { children: React.ReactNode }) {
  return <div className="w-full max-w-lg space-y-4">{children}</div>;
}

/**
 * The page behind the link in an owner's email (/interview/answer/:token), or a specialist's sign-off link. No sign-in: the token in the link is
 * the permission, checked by the server for each call, and it works for one answer only.
 */
export function OwnerAnswerPage() {
  // No sign-in and no stored interview: the page language is the browser's unless the owner picks one.
  const { mode, lang, dir, setMode } = useReviewLanguage();
  return (
    <LanguageProvider lang={lang}>
      <div
        className="flex min-h-full flex-col items-center gap-4 bg-background px-4 py-6"
        dir={dir}
        lang={lang}
        data-testid="owner-root"
      >
        <div className="flex w-full max-w-lg justify-end">
          <LanguageSelector mode={mode} language={lang} onChange={setMode} className="flex items-center gap-1.5" />
        </div>
        <OwnerAnswer />
      </div>
    </LanguageProvider>
  );
}

function OwnerAnswer() {
  const t = useReviewStrings().dashboard.owner;
  const { token = "" } = useParams();
  const view = useQuery({
    queryKey: ["owner-request", token],
    queryFn: () => api.ownerRequest(token),
    retry: false,
  });
  const [one, setOne] = useState<string | null>(null);
  const [many, setMany] = useState<string[]>([]);
  const [text, setText] = useState("");
  const [comment, setComment] = useState("");
  const send = useMutation({
    mutationFn: (value: string | string[]) => api.ownerAnswer(token, value, comment),
  });

  if (view.isLoading) {
    return (
      <Shell>
        <div className="flex justify-center py-10">
          <Spinner />
        </div>
      </Shell>
    );
  }
  if (view.isError || !view.data) {
    const e = view.error;
    return (
      <Shell>
        <Card className="flex flex-col items-center gap-2 p-6 text-center text-sm" role="alert">
          <Lock className="size-6 text-muted-foreground" />
          {e instanceof ApiError ? e.message : t.cantOpen}
        </Card>
      </Shell>
    );
  }
  // A specialist's sign-off link (signoff.py) uses the same page and endpoint.
  if (view.data.kind === "signoff") {
    return (
      <Shell>
        <SignoffAnswer token={token} v={view.data} />
      </Shell>
    );
  }
  if (send.isSuccess) {
    return (
      <Shell>
        <Card className="flex flex-col items-center gap-2 p-6 text-center text-sm" role="status">
          <CheckCircle2 className="size-6 text-emerald-600" />
          {send.data.message}
        </Card>
      </Shell>
    );
  }

  const { question: q, initiative_title, employee } = view.data;
  const hasOptions = q.options.length > 0;
  const value: string | string[] | null = hasOptions
    ? q.multi
      ? many.length
        ? many
        : null
      : one
    : text.trim() || null;

  return (
    <Shell>
      <header className="space-y-1">
        <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
          {t.kicker}
        </p>
        <h1 className="text-lg font-semibold" dir="auto">
          {initiative_title}
        </h1>
        <p className="text-sm text-muted-foreground" dir="auto">
          {t.intro(employee)}
        </p>
      </header>
      <Card className="space-y-4 p-5 text-sm">
        <div className="space-y-1">
          <p className="font-medium" dir="auto">
            {q.text}
          </p>
          {q.why && (
            <p className="flex items-start gap-1.5 text-xs text-muted-foreground" dir="auto">
              <CircleHelp className="mt-0.5 size-3.5 shrink-0" /> {q.why}
            </p>
          )}
        </div>
        {hasOptions ? (
          q.multi ? (
            <ChipGroup multiple label={q.label} options={q.options} value={many} onChange={setMany} />
          ) : (
            <ChipGroup label={q.label} options={q.options} value={one} onChange={setOne} />
          )
        ) : (
          <Input aria-label={q.label} dir="auto" value={text} onChange={(e) => setText(e.target.value)} />
        )}
        <textarea
          className="min-h-[64px] w-full rounded-md border bg-background px-3 py-2 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          aria-label={t.commentAria}
          placeholder={t.commentPlaceholder}
          dir="auto"
          value={comment}
          onChange={(e) => setComment(e.target.value)}
        />
        {send.isError && (
          <p className="text-xs text-destructive" role="alert">
            {send.error instanceof Error ? send.error.message : t.saveFailed}
          </p>
        )}
        <div className="flex flex-wrap gap-2">
          <Button disabled={!value || send.isPending} onClick={() => value && send.mutate(value)}>
            {t.send}
          </Button>
          <Button variant="ghost" disabled={send.isPending} onClick={() => send.mutate(UNSURE)}>
            {t.dontKnow}
          </Button>
        </div>
      </Card>
    </Shell>
  );
}
