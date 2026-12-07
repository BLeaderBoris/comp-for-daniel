/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** "1" = AI Initiative tab uses the in-browser mock API; unset (default) = real backend. */
  readonly VITE_INTERVIEW_MOCK?: string;
  /** Dev only: "1" = the review console runs on sample initiatives in the browser (reviewMock.ts). */
  readonly VITE_REVIEW_MOCK?: string;
  /** Dev only: "1" = signed in as a made-up central-AI-team reviewer, no Cognito (pair it with the mocks). */
  readonly VITE_DEV_AUTH_BYPASS?: string;
}
