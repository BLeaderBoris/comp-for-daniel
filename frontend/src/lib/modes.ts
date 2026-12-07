import { ClipboardCheck, Lightbulb } from "lucide-react";

/** Navigation entries of the two AI initiative tabs (the host app's sidebar renders them). */
export const INTERVIEW_NAV = {
  path: "/interview",
  label: "AI Initiative",
  title: "Request a new AI initiative",
  icon: Lightbulb,
};

/** Reviewer console. Shown only to the Cognito reviewer groups (see features/interview-review/access.ts). */
export const REVIEW_NAV = {
  path: "/interview-review",
  label: "AI Reviews",
  title: "Review AI initiatives",
  icon: ClipboardCheck,
};
