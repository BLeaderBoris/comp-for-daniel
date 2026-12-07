/* Strings used across the review console: statuses, platforms, the flow steps, decisions, levels and common words.
 * Glossary (keep it consistent across strings/*.ts): initiative = יוזמה · deep dive = בדיקה מעמיקה ·
 * review level = רמת בדיקה · reviewer = הבודק/ת · employee = העובד/ת · Central AI team = צוות ה-AI המרכזי.
 * Product names (Copilot, Power Platform, AWS) stay in English. */

const plural = (n: number, one: string, many: string) => (n === 1 ? one : many);

export const en = {
  status: {
    draft: "Draft",
    submitted: "New",
    idea_submitted: "New idea",
    in_review: "In review",
    referred: "Referred to the CoE",
    committee: "With the AI Committee",
    deep_dive: "Deep dive in progress",
    reopened: "Employee is updating",
    approved: "Approved",
    conditional: "Approved with conditions",
    pilot: "Building",
    pilot_approved: "Limited pilot approved",
    rejected: "Rejected",
    deferred: "Deferred",
    out_of_scope: "Other process",
  } as Record<string, string>,

  /** The decision words (flow, timeline, employee-facing decision). */
  decision: {
    approved: "Approved",
    conditional: "Approved with conditions",
    pilot: "Approved",
    pilot_approved: "Limited pilot",
    rejected: "Rejected",
    deferred: "Deferred",
  } as Record<string, string>,

  platform: {
    COPILOT_AGENT: "Copilot agent",
    POWER_PLATFORM: "Power Platform",
    AWS_CUSTOM_APP: "Custom app on AWS",
  } as Record<string, string>,
  platformUnknown: "Not known yet",

  level: (n: number) => `Level ${n}`,
  levelOf3: (n: number) => `Level ${n} of 3`,

  needsDeepDive: "Power Platform and custom AWS app ideas need the deep dive before approval.",
  needsDeclaration:
    "Waiting for the employee to confirm the details. Until then they can still change answers, so no decision yet: once they confirm you can open the deep dive, approve, reject or defer.",
  round: {
    deep_dive: "The employee is answering the deep dive. You can act once they submit it.",
    reopened: "The employee is updating this initiative. You can act once they submit it again.",
  } as Record<string, string>,

  retry: "Retry",
  refresh: "Refresh",
  cancel: "Cancel",
  untitled: "Untitled idea",
  initiatives: (n: number) => `${n} ${plural(n, "initiative", "initiatives")}`,
  days: (n: number) => `${n} ${plural(n, "day", "days")}`,
};

export type SharedStrings = typeof en;

export const he: SharedStrings = {
  status: {
    draft: "טיוטה",
    submitted: "חדשה",
    idea_submitted: "רעיון חדש",
    in_review: "בבדיקה",
    referred: "הופנתה ל-CoE",
    committee: "אצל ועדת ה-AI",
    deep_dive: "בדיקה מעמיקה בתהליך",
    reopened: "העובד/ת מעדכנים",
    approved: "אושרה",
    conditional: "אושרה בתנאים",
    pilot: "בבנייה",
    pilot_approved: "פיילוט מוגבל אושר",
    rejected: "נדחתה",
    deferred: "הושהתה",
    out_of_scope: "תהליך אחר",
  },

  decision: {
    pilot_approved: "פיילוט מוגבל",
    approved: "אושרה",
    conditional: "אושרה בתנאים",
    pilot: "אושרה",
    rejected: "נדחתה",
    deferred: "הושהתה",
  },

  platform: {
    COPILOT_AGENT: "סוכן Copilot",
    POWER_PLATFORM: "Power Platform",
    AWS_CUSTOM_APP: "אפליקציה ייעודית ב-AWS",
  },
  platformUnknown: "עוד לא ידוע",

  level: (n) => `רמה ${n}`,
  levelOf3: (n) => `רמה ${n} מתוך 3`,

  needsDeepDive: "רעיונות ל-Power Platform ולאפליקציה ייעודית ב-AWS צריכים בדיקה מעמיקה לפני אישור.",
  needsDeclaration:
    "מחכים שהעובד/ת יאשרו את הפרטים. עד אז עוד אפשר לשנות תשובות, ולכן אין עדיין החלטה: אחרי האישור אפשר לפתוח בדיקה מעמיקה, לאשר, לדחות או להשהות.",
  round: {
    deep_dive: "העובד/ת עונים על הבדיקה המעמיקה. אפשר יהיה לפעול אחרי שישלחו אותה.",
    reopened: "העובד/ת מעדכנים את היוזמה. אפשר יהיה לפעול אחרי שישלחו אותה שוב.",
  },

  retry: "לנסות שוב",
  refresh: "רענון",
  cancel: "ביטול",
  untitled: "רעיון ללא שם",
  initiatives: (n) => (n === 1 ? "יוזמה אחת" : `${n} יוזמות`),
  days: (n) => (n === 1 ? "יום אחד" : `${n} ימים`),
};
