import { useEffect, useState } from "react";
import { getIdToken, onAuthChange } from "@/lib/auth";

/**
 * Cognito groups that open the reviewer console (backend config INTERVIEW_REVIEWER_GROUP / INTERVIEW_COE_GROUP).
 * The nav item is only a convenience: every review action checks the group again on the server.
 */
export const REVIEWER_GROUPS = ["ai-reviewers", "ai-coe"];

/** `cognito:groups` from an id token (a JWT), or [] when there is none. */
export function groupsFromToken(token: string | null | undefined): string[] {
  if (!token) return [];
  try {
    const part = token.split(".")[1] ?? "";
    const json = atob(
      part
        .replace(/-/g, "+")
        .replace(/_/g, "/")
        .padEnd(Math.ceil(part.length / 4) * 4, "="),
    );
    const groups = (JSON.parse(json) as Record<string, unknown>)["cognito:groups"];
    return Array.isArray(groups) ? groups.map(String) : [];
  } catch {
    return [];
  }
}

export const isReviewer = (groups: string[]) => groups.some((g) => REVIEWER_GROUPS.includes(g));

/** True when the signed-in user is in a reviewer group. Re-checked when the sign-in changes. */
export function useIsReviewer(): boolean {
  const [ok, setOk] = useState(false);
  useEffect(() => {
    let live = true;
    const check = () =>
      void getIdToken()
        .then((t) => live && setOk(isReviewer(groupsFromToken(t))))
        .catch(() => live && setOk(false));
    check();
    const off = onAuthChange(check);
    return () => {
      live = false;
      off();
    };
  }, []);
  return ok;
}
