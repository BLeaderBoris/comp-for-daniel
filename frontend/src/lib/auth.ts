/**
 * Cognito login (user pool aws-arch-agent-users), called directly with fetch on
 * the Cognito Identity Provider JSON API: no Hosted UI, no SDK. Users are
 * created by an admin (no self sign-up); a new user signs in with a temporary
 * password and must set their own (NEW_PASSWORD_REQUIRED).
 *
 * The id token goes on every /api request as `Authorization`; API Gateway's
 * Cognito authorizer validates it. Region + client id come from /config.json,
 * written next to index.html by the deploy (dev: VITE_COGNITO_CLIENT_ID).
 */

export interface AuthConfig {
  region: string;
  clientId: string;
}

interface Tokens {
  idToken: string;
  refreshToken: string;
  expiresAt: number; // epoch ms
  username: string;
}

export type SignInResult =
  | { kind: "signedIn" }
  | { kind: "newPasswordRequired"; session: string; username: string };

const STORAGE_KEY = "auth.tokens";
let config: AuthConfig | null = null;
const listeners = new Set<() => void>();

export async function loadAuthConfig(): Promise<AuthConfig> {
  if (config) return config;
  try {
    const res = await fetch("/config.json", { cache: "no-store" });
    if (res.ok) {
      const c = await res.json();
      if (c.cognitoClientId) config = { region: c.region, clientId: c.cognitoClientId };
    }
  } catch {
    /* fall through to the dev env */
  }
  if (!config) {
    config = {
      region: import.meta.env.VITE_COGNITO_REGION || "eu-west-1",
      clientId: import.meta.env.VITE_COGNITO_CLIENT_ID || "",
    };
  }
  return config;
}

async function cognito<T>(target: string, body: Record<string, unknown>): Promise<T> {
  const c = await loadAuthConfig();
  if (!c.clientId) throw new Error("Login is not configured (missing Cognito client id).");
  const res = await fetch(`https://cognito-idp.${c.region}.amazonaws.com/`, {
    method: "POST",
    headers: {
      "Content-Type": "application/x-amz-json-1.1",
      "X-Amz-Target": `AWSCognitoIdentityProviderService.${target}`,
    },
    body: JSON.stringify({ ClientId: c.clientId, ...body }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.message || data.__type || `Login failed (${res.status})`);
  return data as T;
}

interface AuthResponse {
  AuthenticationResult?: { IdToken: string; RefreshToken?: string; ExpiresIn: number };
  ChallengeName?: string;
  Session?: string;
}

function readTokens(): Tokens | null {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    return raw ? (JSON.parse(raw) as Tokens) : null;
  } catch {
    return null;
  }
}

function writeTokens(t: Tokens | null) {
  try {
    if (t) localStorage.setItem(STORAGE_KEY, JSON.stringify(t));
    else localStorage.removeItem(STORAGE_KEY);
  } catch {
    /* storage unavailable: session lives in memory only */
  }
  memory = t;
  listeners.forEach((l) => l());
}

/**
 * Local preview only (`npm run dev` with VITE_DEV_AUTH_BYPASS=1): signed in as a made-up central-AI-team reviewer,
 * without Cognito. The token is unsigned, so the real API would refuse it: use it with the mocks (VITE_INTERVIEW_MOCK,
 * VITE_REVIEW_MOCK). Never in a build: import.meta.env.DEV is false there.
 */
function devBypassTokens(): Tokens | null {
  if (!import.meta.env.DEV || import.meta.env.VITE_DEV_AUTH_BYPASS !== "1") return null;
  const b64 = (o: object) => btoa(JSON.stringify(o)).replace(/=+$/, "").replace(/\+/g, "-").replace(/\//g, "_");
  const claims = { sub: "local-dev", name: "Local Reviewer", email: "reviewer@example.com", "cognito:groups": ["ai-coe"] };
  return {
    idToken: `${b64({ alg: "none", typ: "JWT" })}.${b64(claims)}.local`,
    refreshToken: "local-dev",
    expiresAt: Date.now() + 365 * 86_400_000,
    username: "local-reviewer",
  };
}

const DEV_BYPASS = devBypassTokens();
let memory: Tokens | null = DEV_BYPASS ?? readTokens();

function store(r: AuthResponse, username: string, refreshToken?: string) {
  const a = r.AuthenticationResult!;
  writeTokens({
    idToken: a.IdToken,
    refreshToken: a.RefreshToken || refreshToken || "",
    expiresAt: Date.now() + a.ExpiresIn * 1000,
    username,
  });
}

export async function signIn(username: string, password: string): Promise<SignInResult> {
  const r = await cognito<AuthResponse>("InitiateAuth", {
    AuthFlow: "USER_PASSWORD_AUTH",
    AuthParameters: { USERNAME: username, PASSWORD: password },
  });
  if (r.ChallengeName === "NEW_PASSWORD_REQUIRED" && r.Session) {
    return { kind: "newPasswordRequired", session: r.Session, username };
  }
  if (!r.AuthenticationResult) throw new Error(`Unsupported login step: ${r.ChallengeName}`);
  store(r, username);
  return { kind: "signedIn" };
}

export async function completeNewPassword(username: string, session: string, newPassword: string) {
  const r = await cognito<AuthResponse>("RespondToAuthChallenge", {
    ChallengeName: "NEW_PASSWORD_REQUIRED",
    Session: session,
    ChallengeResponses: { USERNAME: username, NEW_PASSWORD: newPassword },
  });
  if (!r.AuthenticationResult) throw new Error("Could not set the new password.");
  store(r, username);
}

export function signOut() {
  if (DEV_BYPASS) return; // the local preview stays signed in (a refused real-API call must not end it)
  writeTokens(null);
}

export function currentUser(): string | null {
  return memory?.username ?? null;
}

export function isSignedIn(): boolean {
  return !!memory?.refreshToken || (!!memory && memory.expiresAt > Date.now());
}

let refreshing: Promise<string | null> | null = null;

/** A valid id token (refreshed when it is about to expire), or null when signed out. */
export async function getIdToken(forceRefresh = false): Promise<string | null> {
  const t = memory;
  if (!t) return null;
  if (DEV_BYPASS) return t.idToken; // nothing to refresh
  if (!forceRefresh && t.expiresAt - 60_000 > Date.now()) return t.idToken;
  if (!t.refreshToken) {
    signOut();
    return null;
  }
  refreshing ??= cognito<AuthResponse>("InitiateAuth", {
    AuthFlow: "REFRESH_TOKEN_AUTH",
    AuthParameters: { REFRESH_TOKEN: t.refreshToken },
  })
    .then((r) => {
      store(r, t.username, t.refreshToken);
      return r.AuthenticationResult!.IdToken;
    })
    .catch(() => {
      signOut();
      return null;
    })
    .finally(() => {
      refreshing = null;
    });
  return refreshing;
}

export function onAuthChange(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}
