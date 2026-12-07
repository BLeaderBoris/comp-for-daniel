/**
 * In-browser mock of the interview API (CONTRACT 4). Replays the "Dana" example from the
 * knowledge map so the tab works end to end before the backend (sessions 01–05) exists.
 *
 * State lives in memory per initiative id. After a page refresh an unknown id is re-seeded
 * from the start under the same id (acceptable for the mock).
 */
import { ApiError } from "@/lib/api";
import type { CopilotPrompts } from "./prompts/types";
import type { InterviewApi } from "./interviewClient";
import { answerText, confirmValueText, valueText } from "./cardAnswers";
import { formatNum, stringsFor, type Lang, type LangMode } from "./i18n";
import {
  SKIP,
  UNSURE,
  type CardAnswers,
  type CardSpec,
  type ConfirmCardSpec,
  type DataCheckerItem,
  type PiiWarning,
  type UploadLimits,
  type InitiativeListItem,
  type InterviewResult,
  type SummarySection,
  type SummaryStatus,
  type TurnResponse,
} from "./types";

type Item = SummarySection["items"][number];
/** A stored summary row: the label, section title and owner are rendered per language in `summaryOf`. */
type Row = { question_id: string; value: string; status: SummaryStatus; owner?: { en: string; he: string }; evidence?: string | null };
type StoredTurn = NonNullable<TurnResponse["turns"]>[number];

interface MockState {
  id: string;
  step: number;
  title: string;
  status: string;
  /** null = still with the employee (rendered per language). */
  holder: { en: string; he: string } | null;
  tier: number | null;
  updated_at: string;
  turns: StoredTurn[];
  /** section key → (question_id → row), insertion-ordered */
  summary: Map<string, Map<string, Row>>;
  result: InterviewResult | null;
  /** The last `client_turn_id` seen: a repeat is a retry and is ignored (CONTRACT 5.1). */
  lastTurnId?: string;
  /** Session 10: a reviewer's open question (the mock never sets one by itself; tests may). */
  pending?: { text: string; by: string | null; at: string | null } | null;
  declared_at?: string | null;
  leftovers?: number;
  continued?: boolean;
  /** Session 09: the confirm card of an upload's findings, shown before the current step's card. */
  uploadCard?: ConfirmCardSpec | null;
  /** Session 13: the resolved language and the employee's mode (auto follows typed messages). */
  language: Lang;
  mode: LangMode;
  /** The Dana idea is a Copilot agent: its ready-to-paste prompts after submit ("pending" until the next read). */
  prompts?: CopilotPrompts["status"] | null;
}

/* ── Session 09: uploads ── */

export const MOCK_UPLOAD_LIMITS: UploadLimits = {
  allowed_types: [
    "pdf",
    "docx",
    "pptx",
    "xlsx",
    "csv",
    "txt",
    "png",
    "jpg",
    "jpeg",
    "webp",
    "html",
    "htm",
    "json",
    "zip",
  ],
  accept: ".pdf,.docx,.pptx,.xlsx,.csv,.txt,.png,.jpg,.jpeg,.webp,.html,.htm,.json,.zip",
  max_mb: 10,
  max_pages: 20,
  keep_files: false,
};
/** s3_key → filename of uploads waiting for a PII decision. */
const pendingUploads = new Map<string, string>();

function mockWarning(reason: PiiWarning["reason"], s3_key: string, filename: string): PiiWarning {
  return reason === "image"
    ? {
        reason,
        found: [],
        message:
          "I can't check a picture for personal details before reading it. Please make sure no names, ID numbers or other personal details are visible.",
        s3_key,
        filename,
      }
    : {
        reason,
        found: ["ID numbers", "names"],
        message:
          "This file seems to contain ID numbers and names. Please upload an anonymized example instead: fake names and numbers are fine. If these details are made up, you can continue.",
        s3_key,
        filename,
      };
}

/** Like the server: findings land as "please check" rows and come back on a confirm card with where they came from. */
function ingestUpload(s: MockState, key: string, turnId?: string): TurnResponse {
  if (turnId && s.lastTurnId === turnId) return respond(s);
  if (turnId) s.lastTurnId = turnId;
  const filename = pendingUploads.get(key) ?? key.split("/").pop() ?? "file";
  pendingUploads.delete(key);
  const exportFile = /\.(zip|json)$/i.test(filename);
  const where = exportFile
    ? "your Copilot Studio export"
    : /\.(csv|xlsx)$/i.test(filename)
      ? "your spreadsheet"
      : "your deck";
  const items: ConfirmCardSpec["items"] = exportFile
    ? [
        {
          question_id: "CP5",
          label: "Who can use it",
          value: "Specific people or groups",
          raw: "specific_people",
          evidence: `From ${where}, sharing settings`,
        },
        {
          question_id: "CP6",
          label: "What it can do",
          value: "Power Platform connectors, writes",
          raw: ["power_platform_connectors", "writes"],
          evidence: `From ${where}, action “Send an email”`,
        },
        {
          question_id: "CP7",
          label: "Whose access it uses",
          value: "Your account",
          raw: "builder_account",
          evidence: `From ${where}, action “Send an email”`,
        },
      ]
    : [
        {
          question_id: "BP1",
          label: "The idea",
          value: "Invoices are retyped from PDF by hand",
          raw: "Invoices are retyped from PDF by hand",
          evidence: `From ${where}, slide 2`,
        },
        {
          question_id: "US2",
          label: "People affected",
          value: "12",
          raw: 12,
          evidence: `From ${where}, slide 3`,
        },
      ];
  s.turns.push({ role: "user", text: `📎 ${filename}` });
  for (const i of items) {
    put(s, i.question_id, i.value, "inferred");
    const section = [...s.summary.values()].find((m) => m.has(i.question_id));
    const row = section?.get(i.question_id);
    if (row) row.evidence = i.evidence;
  }
  s.uploadCard = {
    card_id: `confirm:upload:${items.map((i) => i.question_id).join("+")}`,
    type: "confirm",
    title: `Here's what I found in ${where}. Is this right?`,
    why: null,
    question_ids: items.map((i) => i.question_id),
    allow_unsure: true,
    allow_skip: true,
    items,
  };
  s.turns.push({
    role: "agent",
    text: `Thanks, I read ${where} (${filename}). I found ${items.length} things. Please check them below and fix anything that's off.`,
    card: s.uploadCard,
  });
  s.updated_at = new Date().toISOString();
  return respond(s);
}

let delayMs = 300;
/** Tests set this to 0. */
export const setMockDelay = (ms: number) => {
  delayMs = ms;
};
const wait = () => new Promise<void>((r) => setTimeout(r, delayMs));

const store = new Map<string, MockState>();
export const __resetMock = () => store.clear();

const newId = () => `AIN-2026-${Math.floor(1000 + Math.random() * 9000)}`;

/* ── Session 13: language. Like the server: auto follows the employee's free text, a pinned mode never moves. ── */

/** Text in both languages. */
type T2 = { en: string; he: string };
const tr = (x: T2, lang: Lang) => x[lang];

const SYSTEM_NAMES =
  /\b(excel|sharepoint|onedrive|teams|outlook|copilot|chatgpt|claude|power ?bi|power automate|servicenow|salesforce|sap|jira|confluence|slack|gmail|drive|n8n|api|ai|hr|it)\b/gi;

/**
 * The server's rule (session 13 §6), cut down: count Hebrew and Latin letters; only a message with ≥ 3 letters
 * whose majority script is the other one switches, not counting system names ("Excel", "SharePoint").
 */
export function detectMockLanguage(text: string, current: Lang): Lang {
  // Product and system names are neutral: "Excel" on its own never flips a Hebrew conversation.
  const plain = text.replace(SYSTEM_NAMES, " ");
  const he = (plain.match(/[א-ת]/g) ?? []).length;
  const en = (plain.match(/[A-Za-z]/g) ?? []).length;
  if (he + en < 3) return current;
  if (he > en) return "he";
  if (en > he) return "en";
  return current;
}

/* ── Where each question lands in the summary, and who we'd ask when unsure ── */

const SECTIONS: Record<string, T2> = {
  about: { en: "About you", he: "עליך" },
  idea: { en: "The idea", he: "הרעיון" },
  users: { en: "Who uses it", he: "מי משתמש בזה" },
  data: { en: "Data", he: "מידע" },
  tools: { en: "Tools", he: "כלים" },
  value: { en: "Value", he: "ערך" },
  other: { en: "Other", he: "אחר" },
};

const Q: Record<string, { section: string; label: T2; owner?: T2 }> = {
  ID1: { section: "about", label: { en: "Requested by", he: "מגיש/ה" } },
  ID2: { section: "about", label: { en: "Department", he: "מחלקה" } },
  BP1: { section: "idea", label: { en: "Problem today", he: "הבעיה היום" } },
  ST1: { section: "idea", label: { en: "Kind of solution", he: "סוג הפתרון" } },
  BP2: { section: "idea", label: { en: "What it does", he: "מה זה עושה" } },
  US1: { section: "users", label: { en: "Users", he: "משתמשים" } },
  US2: { section: "users", label: { en: "People affected", he: "כמה אנשים זה משפיע עליהם" } },
  US3: {
    section: "users",
    label: { en: "Audience", he: "קהל" },
    owner: { en: "your AI champion", he: "נציג ה־AI שלך" },
  },
  ST6: {
    section: "users",
    label: { en: "Shared with", he: "משותף עם" },
    owner: { en: "your AI champion", he: "נציג ה־AI שלך" },
  },
  ST4: { section: "data", label: { en: "Uses", he: "משתמש ב" } },
  DS1: { section: "data", label: { en: "Where the documents live", he: "איפה המסמכים נמצאים" }, owner: { en: "IT", he: "IT" } },
  DS1_access: { section: "data", label: { en: "Access", he: "גישה" } },
  SN1: {
    section: "data",
    label: { en: "Personal details", he: "פרטים אישיים" },
    owner: { en: "the data owner", he: "בעלי המידע" },
  },
  SN2: {
    section: "data",
    label: { en: "Contracts or financials", he: "חוזים או נתונים כספיים" },
    owner: { en: "the data owner", he: "בעלי המידע" },
  },
  SN3: {
    section: "data",
    label: { en: "Code or designs", he: "קוד או תכנון" },
    owner: { en: "the data owner", he: "בעלי המידע" },
  },
  SN4: {
    section: "data",
    label: { en: "How widely it may be shared", he: "עד כמה מותר לשתף" },
    owner: { en: "the data owner", he: "בעלי המידע" },
  },
  SN5: {
    section: "data",
    label: { en: "Customer contract data", he: "מידע של לקוחות לפי חוזה" },
    owner: { en: "the data owner", he: "בעלי המידע" },
  },
  "M1.2": { section: "data", label: { en: "Personal details included", he: "אילו פרטים אישיים" } },
  AU1: {
    section: "idea",
    label: { en: "How much it does on its own", he: "כמה זה עושה לבד" },
    owner: { en: "your AI champion", he: "נציג ה־AI שלך" },
  },
  AU2: {
    section: "idea",
    label: { en: "A person checks its work", he: "אדם בודק את העבודה" },
    owner: { en: "your AI champion", he: "נציג ה־AI שלך" },
  },
  ST5: { section: "tools", label: { en: "AI tool", he: "כלי AI" }, owner: { en: "IT", he: "IT" } },
  CP4: { section: "tools", label: { en: "Shared or uploaded", he: "שיתוף או העלאה" }, owner: { en: "IT", he: "IT" } },
  CP5: { section: "tools", label: { en: "Who can use it", he: "מי יכול להשתמש" } },
  CP6: { section: "tools", label: { en: "What it can do", he: "מה זה יכול לעשות" } },
  CP7: { section: "tools", label: { en: "Whose access it uses", he: "באיזו הרשאה זה פועל" } },
  VL1: { section: "value", label: { en: "Other value", he: "ערך נוסף" } },
  VL2: {
    section: "value",
    label: { en: "Hours per week each", he: "שעות בשבוע לכל אחד" },
    owner: { en: "your manager", he: "המנהל/ת שלך" },
  },
  VL3: { section: "value", label: { en: "Share of time saved", he: "כמה מהזמן נחסך" } },
  VL4: { section: "value", label: { en: "Yearly value (estimate)", he: "שווי שנתי (הערכה)" } },
  VL5: { section: "value", label: { en: "Confidence", he: "ודאות" } },
};

const NOT_SURE_YET: T2 = { en: "Not sure yet", he: "עוד לא ידוע" };
const DEFAULT_OWNER: T2 = { en: "your AI champion", he: "נציג ה־AI שלך" };

const base = { allow_unsure: true, allow_skip: true } as const;

/* ── The script: step n shows reply[n] + card[n]; the answer to step n is applied by apply[n]. ── */

interface Step {
  reply: (s: MockState, lang: Lang) => string;
  card?: (lang: Lang) => CardSpec;
}

const opt = (value: string, en: string, he: string, lang: Lang) => ({ value, label: lang === "he" ? he : en });

const STEPS: Step[] = [
  {
    reply: (_s, l) =>
      tr(
        {
          en: "Hi Dana. Tell me in your own words what you'd like AI to do for you. Write it the way you'd tell a colleague; I'll only ask about what's missing.",
          he: "היי דנה. ספרי לי במילים שלך מה היית רוצה שה-AI יעשה בשבילך. אפשר לכתוב כמו שמספרים לחברה לעבודה, ואני אשאל רק את מה שחסר.",
        },
        l,
      ),
  },
  {
    reply: (_s, l) =>
      tr(
        {
          en: "Got it, thanks. Which of these is closest to what you have in mind?",
          he: "הבנתי, תודה. מה מאלה הכי קרוב למה שחשבת עליו?",
        },
        l,
      ),
    card: (l) => ({
      ...base,
      card_id: "c-pattern",
      type: "pattern_picker",
      title: tr({ en: "Pick the closest kind of solution", he: "איזה סוג פתרון הכי קרוב?" }, l),
      question_ids: ["ST1"],
      patterns: [
        { id: "P01", title: tr({ en: "Q&A over documents", he: "שאלות ותשובות על מסמכים" }, l), icon: "book-open" },
        { id: "P02", title: tr({ en: "Summarise long texts", he: "סיכום טקסטים ארוכים" }, l), icon: "file-text" },
        { id: "P03", title: tr({ en: "Draft emails or replies", he: "ניסוח מיילים ותשובות" }, l), icon: "mail" },
        { id: "P07", title: tr({ en: "Extract data from forms", he: "שליפת נתונים מטפסים" }, l), icon: "scan" },
        { id: "P12", title: tr({ en: "Classify and route requests", he: "מיון וניתוב פניות" }, l), icon: "git-branch" },
        { id: "P19", title: tr({ en: "Meeting notes and actions", he: "סיכומי פגישות ומשימות" }, l), icon: "mic" },
      ],
    }),
  },
  {
    reply: (_s, l) =>
      tr(
        {
          en: "A benefits Q&A assistant. Here's what I understood. Is this right?",
          he: "עוזר שאלות ותשובות על הטבות. זה מה שהבנתי. נכון?",
        },
        l,
      ),
    card: (l) => ({
      ...base,
      card_id: "c-confirm",
      type: "confirm",
      title: tr({ en: "Did I get this right?", he: "הבנתי נכון?" }, l),
      question_ids: ["BP2", "ST4", "US1"],
      items: [
        {
          question_id: "BP2",
          label: tr(Q.BP2.label, l),
          value: tr({ en: "Answers employee questions", he: "עונה על שאלות של עובדים" }, l),
        },
        {
          question_id: "ST4",
          label: tr(Q.ST4.label, l),
          value: tr({ en: "HR policies, Benefits guides", he: "נהלי משאבי אנוש, מדריכי הטבות" }, l),
          raw: ["policies", "benefits"],
          multi: true,
          options: [
            opt("policies", "HR policies", "נהלי משאבי אנוש", l),
            opt("benefits", "Benefits guides", "מדריכי הטבות", l),
            opt("payroll", "Payroll FAQs", "שאלות נפוצות על שכר", l),
            opt("forms", "HR forms", "טפסי משאבי אנוש", l),
          ],
        },
        {
          question_id: "US1",
          label: tr(Q.US1.label, l),
          value: tr({ en: "All employees", he: "כל העובדים" }, l),
          options: [
            opt("My team", "My team", "הצוות שלי", l),
            opt("HR staff", "HR staff", "צוות משאבי אנוש", l),
            opt("All employees", "All employees", "כל העובדים", l),
          ],
        },
      ],
    }),
  },
  {
    reply: (_s, l) =>
      tr(
        {
          en: "Where do the policy documents live today? Pick the systems you open to do this work.",
          he: "איפה מסמכי הנהלים נמצאים היום? אפשר לבחור את המערכות שפותחים כדי לעשות את העבודה.",
        },
        l,
      ),
    card: (l) => {
      const docs = tr({ en: "Documents", he: "מסמכים" }, l);
      const comms = tr({ en: "Email and chat", he: "מייל וצ׳אט" }, l);
      const biz = tr({ en: "Business systems", he: "מערכות עסקיות" }, l);
      return {
        ...base,
        card_id: "c-ds1",
        type: "system_picker",
        title: tr({ en: "Where does this information live?", he: "איפה המידע הזה נמצא?" }, l),
        question_ids: ["DS1"],
        systems: [
          { value: "sharepoint", label: tr({ en: "HR SharePoint site", he: "אתר SharePoint של משאבי אנוש" }, l), category: "documents", category_label: docs },
          { value: "shared_drive", label: tr({ en: "Shared drive", he: "כונן משותף" }, l), category: "documents", category_label: docs },
          { value: "outlook", label: "Outlook", category: "comms", category_label: comms },
          { value: "teams", label: "Teams", category: "comms", category_label: comms },
          { value: "hris", label: tr({ en: "HR system", he: "מערכת משאבי אנוש" }, l), category: "hr", category_label: biz },
          { value: "servicenow", label: "ServiceNow", category: "itsm", category_label: biz },
        ],
      };
    },
  },
  {
    reply: (_s, l) =>
      tr(
        { en: "Will it see any of these? Tick everything that applies.", he: "האם הוא יראה משהו מאלה? אפשר לסמן כל מה שמתאים." },
        l,
      ),
    card: (l) => {
      const label = (v: string) => stringsFor(l).data.items[v];
      return {
        ...base,
        card_id: "c-sn1",
        type: "data_checker",
        title: tr({ en: "What does the information include?", he: "מה המידע כולל?" }, l),
        why: tr({ en: "This tells me who needs to approve it.", he: "ככה אדע מי צריך לאשר." }, l),
        question_ids: ["SN1", "SN2", "SN3", "SN5", "SN4"],
        // Mirrors the server's planner.DATA_ITEMS (including its own "None of these" item).
        items: [
          { value: "names", label: label("names"), icon: "user", sensitive: true, question_id: "SN1", fields: { "M1.2": ["name"] } },
          { value: "id_numbers", label: label("id_numbers"), icon: "id-card", sensitive: true, question_id: "SN1", fields: { "M1.2": ["national_id"] } },
          {
            value: "contact_details",
            label: label("contact_details"),
            icon: "phone",
            sensitive: true,
            question_id: "SN1",
            fields: { "M1.2": ["phone", "email", "address"] },
          },
          { value: "salaries", label: label("salaries"), icon: "wallet", sensitive: true, question_id: "SN1", fields: { "M1.3": ["financial"] } },
          { value: "health", label: label("health"), icon: "heart-pulse", sensitive: true, question_id: "SN1", fields: { "M1.3": ["health"] } },
          { value: "financials", label: label("financials"), icon: "banknote", sensitive: true, question_id: "SN2", fields: {} },
          { value: "customer_contracts", label: label("customer_contracts"), icon: "file-lock", sensitive: true, question_id: "SN5", fields: {} },
          { value: "source_code", label: label("source_code"), icon: "code", sensitive: true, question_id: "SN3", fields: {} },
          { value: "none", label: label("none"), icon: "check", sensitive: false, question_id: null, fields: {} },
        ] as DataCheckerItem[],
        classification: [
          opt("public", "Public: fine for anyone", "ציבורי: מותר לכולם", l),
          opt("internal", "Internal: fine inside the company", "פנימי: מותר בתוך החברה", l),
          opt("confidential", "Confidential: only some people", "סודי: רק לחלק מהאנשים", l),
          opt("restricted", "Restricted: very few people", "מוגבל: למעט מאוד אנשים", l),
        ],
      };
    },
  },
  {
    reply: (_s, l) => tr({ en: "Do you have an AI tool in mind?", he: "יש כלי AI שחשבת עליו?" }, l),
    card: (l) => ({
      ...base,
      card_id: "c-st5",
      type: "choice",
      title: tr({ en: "Which AI tool?", he: "איזה כלי AI?" }, l),
      question_ids: ["ST5"],
      multi: false,
      options: [
        { value: "copilot", label: "Microsoft Copilot" },
        { value: "chatgpt", label: "ChatGPT" },
        opt("none", "No preference", "אין העדפה", l),
        opt("other", "Something else", "משהו אחר", l),
      ],
    }),
  },
  {
    reply: (_s, l) =>
      tr(
        { en: "Nice. Did you share it with anyone, or upload files into it?", he: "יופי. שיתפת את זה עם מישהו, או העלית אליו קבצים?" },
        l,
      ),
    card: (l) => ({
      ...base,
      card_id: "c-cp4",
      type: "choice",
      title: tr({ en: "Shared or uploaded anything?", he: "שיתפת או העלית משהו?" }, l),
      question_ids: ["CP4"],
      multi: true,
      options: [
        opt("shared", "Shared it", "שיתפתי", l),
        opt("uploaded", "Uploaded files", "העליתי קבצים", l),
        opt("neither", "Neither", "אף אחד מהם", l),
        opt("other", "Something else", "משהו אחר", l),
      ],
    }),
  },
  {
    reply: (_s, l) =>
      tr(
        {
          en: "Roughly how much time does this take today? Move the sliders. A rough guess is fine.",
          he: "בערך כמה זמן זה לוקח היום? אפשר להזיז את המחוונים. הערכה גסה זה מספיק.",
        },
        l,
      ),
    card: (l) => ({
      ...base,
      card_id: "c-roi",
      type: "roi_calculator",
      title: tr({ en: "Time and value", he: "זמן וערך" }, l),
      question_ids: ["US2", "VL2", "VL3", "VL4", "VL5", "VL1"],
      defaults: { people: 3, hours_per_week: 2, share_saved: 0.6 },
      hourly_cost: 50,
      hourly_cost_by_role: { default: 50, hr: 55 },
      role: "hr",
      working_weeks: 46,
      value_chips: ["quality", "risk", "revenue", "customer_experience"],
    }),
  },
  {
    reply: (_s, l) => tr({ en: "Thanks. What should it do with its answers?", he: "תודה. מה הוא אמור לעשות עם התשובות שלו?" }, l),
    card: (l) => {
      const levels = stringsFor(l).autonomy.levels;
      return {
        ...base,
        card_id: "c-au1",
        type: "autonomy_picker",
        title: tr({ en: "How much should it do on its own?", he: "כמה הוא אמור לעשות לבד?" }, l),
        question_ids: ["AU1", "AU2"],
        levels: ["inform", "suggest", "decide", "act"],
        labels: {
          inform: levels.inform.label,
          suggest: levels.suggest.label,
          decide: levels.decide.label,
          act: levels.act.label,
        },
        oversight_question: "AU2",
      };
    },
  },
  {
    reply: (_s, l) => tr({ en: "Last one: who would use it?", he: "שאלה אחרונה: מי ישתמש בזה?" }, l),
    card: (l) => ({
      ...base,
      card_id: "c-aud",
      type: "audience_scale",
      title: stringsFor(l).audience.sliderLabel,
      question_ids: ["US3", "ST6"],
      steps: ["me", "team", "department", "multi_department", "company", "customers"],
      labels: { ...stringsFor(l).audience.steps },
    }),
  },
  {
    reply: (_s, l) =>
      tr(
        {
          en: "Thanks, Dana. That's everything I need. Check the summary on the side, then press **Submit request** when you're ready.",
          he: "תודה, דנה. זה כל מה שהייתי צריך. כדאי לעבור על הסיכום בצד, ואז ללחוץ **שליחה** כשמוכנים.",
        },
        l,
      ),
  },
];

const LAST = STEPS.length - 1;

/** The step's card in the conversation language (same `card_id` in both). */
const cardOf = (s: MockState, step = s.step) => STEPS[step].card?.(s.language);

function progressFor(step: number, lang: Lang): TurnResponse["progress"] {
  const answered = step;
  const remaining = Math.max(0, LAST - step);
  const label =
    remaining === 0
      ? tr({ en: "All done. Ready to submit", he: "סיימנו. אפשר לשלוח" }, lang)
      : remaining === 1
        ? tr({ en: "One last question", he: "שאלה אחרונה" }, lang)
        : remaining === 2
          ? tr({ en: "Two quick questions left", he: "נשארו עוד שתי שאלות קצרות" }, lang)
          : lang === "he"
            ? `נשארו עוד כ־${remaining} שאלות`
            : `About ${remaining} questions left`;
  return { answered, remaining, label };
}

/* ── Summary helpers: rows keep the question, value and status; titles and labels render per language ── */

function put(s: MockState, qid: string, value: string, status: SummaryStatus, owner?: T2) {
  const section = Q[qid]?.section ?? "other";
  if (!s.summary.has(section)) s.summary.set(section, new Map());
  s.summary.get(section)!.set(qid, { question_id: qid, value, status, ...(owner ? { owner } : {}) });
}

/** Like the real backend (CONTRACT 5.1): open rows keep display text in `value` and who we'll ask in `owner`. */
function putAnswer(s: MockState, spec: CardSpec, qid: string, raw: unknown) {
  const lang = s.language;
  const owner = Q[qid]?.owner ?? DEFAULT_OWNER;
  if (raw === UNSURE) return put(s, qid, "", "routed", owner);
  if (raw === SKIP) return put(s, qid, "", "unsure", owner);
  if (spec.type === "roi_calculator" && qid === "VL4")
    return put(s, qid, `≈ ${formatNum(Number(raw), lang)} / ${tr({ en: "year", he: "שנה" }, lang)}`, "confirmed");
  if (spec.type === "roi_calculator" && qid === "VL3")
    return put(s, qid, `${Math.round(Number(raw) * 100)}%`, "confirmed");
  if (spec.type === "roi_calculator") return put(s, qid, String(raw), "confirmed");
  if (spec.type === "confirm") {
    const item = spec.items.find((i) => i.question_id === qid);
    return put(s, qid, item ? confirmValueText(item, raw, lang) : String(raw), "confirmed");
  }
  if (spec.type === "data_checker" && qid === "SN4")
    return put(s, qid, spec.classification?.find((o) => o.value === raw)?.label ?? String(raw), "confirmed");
  put(s, qid, valueText(spec, raw, lang), "confirmed");
}

/**
 * The server's data checker translation (orchestrator `_normalise`, CONTRACT 5.1), cut down for the mock:
 * each ticked item sets its question to "yes", the card's other questions are "no", "none" sets all to "no".
 */
function translateDataChecker(
  spec: Extract<CardSpec, { type: "data_checker" }>,
  answers: CardAnswers,
): CardAnswers {
  if (!Array.isArray(answers._items)) return answers;
  const picked = answers._items as unknown[];
  const ticked = spec.items.filter((i) => picked.includes(i.value));
  const out: CardAnswers = {};
  for (const q of spec.question_ids)
    if (q !== "SN4") out[q] = ticked.some((i) => i.question_id === q) ? "yes" : "no";
  const personal = ticked.filter((i) => i.question_id === "SN1").map((i) => i.value);
  if (personal.length) out["M1.2"] = personal;
  if (answers.SN4 !== undefined) out.SN4 = answers.SN4;
  return out;
}

function summaryOf(s: MockState): SummarySection[] {
  const l = s.language;
  return [...s.summary.entries()].map(([section, rows]) => ({
    title: tr(SECTIONS[section] ?? SECTIONS.other, l),
    items: [...rows.values()].map((r) => {
      const open = r.status === "unsure" || r.status === "routed";
      const item: Item = {
        question_id: r.question_id,
        label: Q[r.question_id] ? tr(Q[r.question_id].label, l) : r.question_id,
        value: open ? r.value || tr(NOT_SURE_YET, l) : r.value,
        status: r.status,
      };
      if (r.owner) item.owner = tr(r.owner, l);
      if (r.evidence) item.evidence = r.evidence;
      return item;
    }),
  }));
}

function seed(id: string, language: Lang = "en", mode: LangMode = "auto"): MockState {
  const s: MockState = {
    id,
    step: 0,
    title: "",
    status: "draft",
    holder: null,
    tier: null,
    updated_at: new Date().toISOString(),
    turns: [],
    summary: new Map(),
    result: null,
    language,
    mode,
  };
  put(s, "ID1", "Dana Cohen", "confirmed");
  put(s, "ID2", tr({ en: "HR", he: "משאבי אנוש" }, language), "confirmed");
  s.turns.push({ role: "agent", text: STEPS[0].reply(s, language) });
  store.set(id, s);
  return s;
}

const EXAMPLES: Record<Lang, string[]> = {
  en: [
    "I'd like Copilot to draft replies to customer emails for me and my team.",
    "Every month I copy numbers from three Excel files into one report. I want that done for me.",
    "New employees ask HR the same questions all the time. A bot could answer them from our policies.",
  ],
  he: [
    "הייתי רוצה ש-Copilot ינסח לי ולצוות טיוטות תשובה למיילים של לקוחות.",
    "כל חודש אני מעתיק מספרים משלושה קובצי Excel לדוח אחד. הייתי רוצה שזה ייעשה בשבילי.",
    "עובדים חדשים שואלים את משאבי אנוש את אותן שאלות כל הזמן. בוט יכול לענות להם לפי הנהלים.",
  ],
};

function respond(s: MockState, withTurns = false): TurnResponse {
  const l = s.language;
  return {
    initiative_id: s.id,
    reply: s.turns.at(-1)?.role === "agent" ? s.turns.at(-1)!.text : STEPS[s.step].reply(s, l),
    card: s.result ? null : (s.uploadCard ?? cardOf(s) ?? null),
    summary: summaryOf(s),
    progress: s.result
      ? { answered: LAST, remaining: 0, label: tr({ en: "Submitted", he: "נשלח" }, l) }
      : progressFor(s.step, l),
    done: !!s.result,
    language: l,
    language_mode: s.mode,
    phase: 1,
    ...(s.step === 0 && !s.result ? { examples: EXAMPLES[l] } : {}),
    result: s.result ? DANA_RESULT[l] : null,
    ...(withTurns ? { turns: s.turns.map((t) => ({ ...t })) } : {}),
    ...(s.result
      ? {
          status: s.status,
          review: null,
          pending_question: s.pending ?? null,
          declared_at: s.declared_at ?? null,
          leftovers: s.leftovers ?? 0,
          copilot_prompts: s.prompts ? promptsOf(s.prompts, l) : null,
        }
      : {}),
  };
}

/** The mock's Copilot prompts for the Dana idea (the benefits Q&A agent). */
function promptsOf(status: CopilotPrompts["status"], l: Lang): CopilotPrompts {
  const done = status === "done";
  return {
    status,
    at: new Date().toISOString(),
    error: null,
    option: { key: "agent_builder", label: tr({ en: "Agent Builder (declarative agent)", he: "Agent Builder (סוכן הצהרתי)" }, l) },
    links: [
      { label: tr({ en: "Open Microsoft 365 Copilot", he: "פתיחת Microsoft 365 Copilot" }, l), url: "https://m365.cloud.microsoft/chat" },
      {
        label: tr({ en: "How to build an agent", he: "איך בונים סוכן" }, l),
        url: "https://learn.microsoft.com/microsoft-365-copilot/extensibility/agent-builder",
      },
    ],
    items: done
      ? [
          {
            id: "description",
            title: tr({ en: "Agent description", he: "תיאור הסוכן" }, l),
            where: tr({ en: "Agent Builder › Configure › Description", he: "Agent Builder › הגדרה › תיאור" }, l),
            text: tr(
              {
                en: "Answers employees' questions about benefits from the HR policy documents.",
                he: "עונה על שאלות של עובדים על הטבות לפי מסמכי הנהלים של משאבי אנוש.",
              },
              l,
            ),
          },
          {
            id: "instructions",
            title: tr({ en: "Instructions", he: "הנחיות" }, l),
            where: tr({ en: "Agent Builder › Configure › Instructions", he: "Agent Builder › הגדרה › הנחיות" }, l),
            text: tr(
              {
                en: "You answer questions about employee benefits.\nUse only the HR policy documents.\nIf you're not sure, say so and point to HR.",
                he: "אתה עונה על שאלות על הטבות לעובדים.\nהשתמש רק במסמכי הנהלים של משאבי אנוש.\nאם אינך בטוח, אמור זאת והפנה למשאבי אנוש.",
              },
              l,
            ),
          },
        ]
      : [],
  };
}

/** Tests: put a reviewer question on a submitted mock initiative. */
export const __askMock = (id: string, text: string) => {
  const s = get(id);
  s.pending = { text, by: "Rina Champion", at: new Date().toISOString() };
  s.status = "in_review";
  s.turns.push({ role: "agent", text: `**Rina Champion (reviewer) asks:** ${text}` });
};

function pushStep(s: MockState) {
  const card = cardOf(s);
  s.turns.push({ role: "agent", text: STEPS[s.step].reply(s, s.language), ...(card ? { card } : {}) });
}

function advance(s: MockState) {
  if (s.step < LAST) s.step += 1;
  s.updated_at = new Date().toISOString();
  pushStep(s);
}

function get(id: string): MockState {
  return store.get(id) ?? seed(id);
}

const DANA_RESULT: Record<Lang, InterviewResult> = {
  en: {
    tier: 3,
    in_scope: true,
    explanation: [
      "It's meant for all employees, so it is shared beyond one business unit.",
      "It uses internal HR documents that haven't been classified yet.",
      "Copilot agents shared company-wide need a central review.",
    ],
    decider: "Central AI team (CoE)",
    sla_days: 10,
    can_start_now: "Keep testing your draft with your own team while the review runs.",
    similar: [{ id: "AIN-2025-0412", title: "Finance policy assistant" }],
    open_items: [
      { label: "Confirm the HR documents can be shared company-wide", owner: "SharePoint site owner" },
      { label: "Check Copilot licences for all employees", owner: "IT" },
    ],
  },
  he: {
    tier: 3,
    in_scope: true,
    explanation: [
      "זה מיועד לכל העובדים, ולכן משותף מעבר ליחידה עסקית אחת.",
      "זה משתמש במסמכי משאבי אנוש פנימיים שעוד לא סווגו.",
      "סוכני Copilot שמשותפים לכל החברה צריכים בדיקה מרכזית.",
    ],
    decider: "צוות ה־AI המרכזי (CoE)",
    sla_days: 10,
    can_start_now: "אפשר להמשיך לבדוק את הטיוטה עם הצוות שלך בזמן שהבדיקה מתבצעת.",
    similar: [{ id: "AIN-2025-0412", title: "עוזר נהלי כספים" }],
    open_items: [
      { label: "לאשר שאפשר לשתף את מסמכי משאבי אנוש עם כל החברה", owner: "בעלי אתר ה־SharePoint" },
      { label: "לבדוק רישיונות Copilot לכל העובדים", owner: "IT" },
    ],
  },
};

/** `holder` per status, in the asked language (`?lang=`). */
const HOLDER: Record<string, T2> = {
  draft: { en: "You", he: "אני" },
  idea_submitted: { en: "your AI champion", he: "אחראי ה-AI שלך" },
  submitted: { en: "Central AI team (CoE)", he: "צוות ה־AI המרכזי (CoE)" },
  in_review: { en: "Central AI team (CoE)", he: "צוות ה־AI המרכזי (CoE)" },
};

const UNTITLED: T2 = { en: "New AI initiative", he: "יוזמת AI חדשה" };

export const mockApi: InterviewApi = {
  async interviewStart(opts = {}) {
    await wait();
    let id = newId();
    while (store.has(id)) id = newId();
    const mode: LangMode = opts.language_mode ?? "auto";
    const language: Lang = mode === "auto" ? (opts.language === "he" ? "he" : "en") : mode;
    return respond(seed(id, language, mode));
  },

  async interviewSetLanguage(id, mode) {
    await wait();
    const s = get(id);
    s.mode = mode;
    // Auto keeps the current language until the next free-text message.
    const next: Lang = mode === "auto" ? s.language : mode;
    if (next !== s.language) {
      s.language = next;
      if (s.uploadCard) s.uploadCard = null; // the upload's findings can't be re-rendered here; ask again
      if (!s.result) {
        s.turns.push({
          role: "agent",
          text: tr({ en: "Sure, let's continue in English.", he: "בטח, נמשיך בעברית." }, next),
          ...(cardOf(s) ? { card: cardOf(s) } : {}),
        });
      }
      s.updated_at = new Date().toISOString();
    }
    return respond(s);
  },

  async interviewTurn(id, message, turnId) {
    await wait();
    const s = get(id);
    if (s.result) return respond(s);
    if (turnId && s.lastTurnId === turnId) return respond(s); // a retry of the turn we already took
    if (turnId) s.lastTurnId = turnId;
    s.turns.push({ role: "user", text: message });
    if (s.mode === "auto") s.language = detectMockLanguage(message, s.language);
    const card = cardOf(s);
    if (s.step === 0) {
      s.title = message.length > 60 ? `${message.slice(0, 57).trimEnd()}…` : message;
      put(s, "BP1", message, "inferred");
    } else if (card) {
      // Free text instead of tapping: record it as an inferred answer to the card's first question.
      put(s, card.question_ids[0], message, "inferred");
    } else {
      s.turns.push({
        role: "agent",
        text: tr(
          {
            en: "Noted. Press **Submit request** when you're ready, or fix anything in the summary.",
            he: "רשמתי. אפשר ללחוץ **שליחה** כשמוכנים, או לתקן משהו בסיכום.",
          },
          s.language,
        ),
      });
      s.updated_at = new Date().toISOString();
      return respond(s);
    }
    advance(s);
    return respond(s);
  },

  async interviewCardAnswer(id, card_id, answers: CardAnswers, turnId) {
    await wait();
    const s = get(id);
    if (turnId && s.lastTurnId === turnId) return respond(s); // a retry of the answer we already took
    if (s.uploadCard && s.uploadCard.card_id === card_id) {
      // The upload's findings were confirmed: store them, then ask the current step again.
      const upload = s.uploadCard;
      if (turnId) s.lastTurnId = turnId;
      s.uploadCard = null;
      s.turns.push({ role: "card", text: answerText(upload, answers, s.language), card: upload });
      for (const [qid, v] of Object.entries(answers)) putAnswer(s, upload, qid, v);
      pushStep(s);
      return respond(s);
    }
    const spec = cardOf(s);
    if (!spec || spec.card_id !== card_id || s.result) return respond(s);
    if (turnId) s.lastTurnId = turnId;
    s.turns.push({ role: "card", text: answerText(spec, answers, s.language), card: spec });
    const stored = spec.type === "data_checker" ? translateDataChecker(spec, answers) : answers;
    for (const [qid, v] of Object.entries(stored)) putAnswer(s, spec, qid, v);
    if (spec.type === "pattern_picker" && answers.ST1 === "P01")
      s.title = tr({ en: "Benefits Q&A assistant", he: "עוזר שאלות ותשובות על הטבות" }, s.language);
    advance(s);
    return respond(s);
  },

  async interviewSubmit(id) {
    await wait();
    const s = get(id);
    s.result = DANA_RESULT[s.language];
    s.status = "submitted";
    s.holder = HOLDER.submitted;
    s.tier = 3;
    s.leftovers = s.continued ? 0 : 3; // the mock hands 3 details to the review the first time
    s.prompts = "done"; // classified as a Copilot agent: the prompts come with the submit
    s.updated_at = new Date().toISOString();
    s.turns.push({
      role: "agent",
      text: tr(
        { en: "Submitted. I've sent it to the central AI team.", he: "נשלח. העברתי את זה לצוות ה־AI המרכזי." },
        s.language,
      ),
    });
    return respond(s);
  },

  async interviewGet(id) {
    await wait();
    const s = get(id);
    const r = respond(s, true);
    if (s.prompts === "pending") s.prompts = "done"; // written by the next read
    return r;
  },

  async interviewPrompts(id) {
    await wait();
    const s = get(id);
    if (!s.result || !s.prompts) throw new ApiError("This idea has no Copilot prompts.", 409);
    s.prompts = "pending";
    return respond(s);
  },

  // The mock has no reviewer, so nothing is approved and there is no build guide.
  async interviewPpGuide() {
    await wait();
    throw new ApiError("The build guide is for approved Power Platform initiatives.", 409);
  },

  async interviewPpStep() {
    await wait();
    throw new ApiError("There is no build guide to tick off yet.", 409);
  },

  async interviewEditAnswer(id, questionId) {
    await wait();
    const s = get(id);
    if (s.result) throw new Error("This initiative was already submitted.");
    const label = summaryOf(s).flatMap((sec) => sec.items).find((i) => i.question_id === questionId)?.label;
    s.turns.push({
      role: "agent",
      text: tr({ en: `Sure, let's change that. ${label ?? ""}`, he: `בטח, בואו נשנה את זה. ${label ?? ""}` }, s.language),
    });
    return respond(s);
  },

  async interviewReply(id, message) {
    await wait();
    const s = get(id);
    if (!s.pending) throw new Error("There is no open question from the reviewer.");
    s.turns.push({ role: "user", text: message });
    s.pending = null;
    s.updated_at = new Date().toISOString();
    return respond(s, true);
  },

  async interviewDeclare(id) {
    await wait();
    const s = get(id);
    if (!s.result) throw new Error("Submit the request before confirming the declaration.");
    s.declared_at ??= new Date().toISOString();
    return respond(s, true);
  },

  async interviewContinue(id) {
    await wait();
    const s = get(id);
    if (!s.result || !s.leftovers) throw new Error("There are no open questions left to answer.");
    const n = s.leftovers;
    s.result = null;
    s.status = "draft";
    s.holder = null;
    s.leftovers = 0;
    s.continued = true;
    s.step = Math.max(0, LAST - 1);
    s.turns.push({
      role: "agent",
      text: tr(
        {
          en: `Let's finish the open details: ${n} questions. Answer what you know; "not sure" is fine too.`,
          he: `בואו נשלים את הפרטים הפתוחים: ${n} שאלות. עונים על מה שיודעים, וגם "לא בטוח/ה" זו תשובה.`,
        },
        s.language,
      ),
    });
    advance(s);
    return respond(s, true);
  },

  async interviewReassess(id) {
    await wait();
    const s = get(id);
    s.result = null;
    s.status = "draft";
    s.holder = null;
    s.tier = null;
    s.step = Math.max(0, LAST - 1);
    s.turns.push({
      role: "agent",
      text: tr(
        {
          en: "Let's update this request. I'll re-check only the answers that depend on it.",
          he: "בואו נעדכן את הבקשה. אבדוק שוב רק את התשובות שתלויות בשינוי.",
        },
        s.language,
      ),
    });
    advance(s);
    return respond(s, true);
  },

  async interviewPdf() {
    await wait();
    return { url: "" };
  },

  /* Session 09: uploads (same rules as the server: a sample with personal details or a picture asks first). */
  async interviewUploadLimits() {
    await wait();
    return MOCK_UPLOAD_LIMITS;
  },

  async interviewUpload(id, file, turnId) {
    await wait();
    const s = get(id);
    const ext = file.name.split(".").pop()?.toLowerCase() ?? "";
    if (!MOCK_UPLOAD_LIMITS.allowed_types.includes(ext))
      throw new ApiError(`I can't take .${ext} files.`, 400);
    const key = `uploads/interview/${id}/${Date.now()}/${file.name}`;
    pendingUploads.set(key, file.name);
    if (["png", "jpg", "jpeg", "webp"].includes(ext))
      return { initiative_id: id, pii_warning: mockWarning("image", key, file.name) };
    if (/(^|[^a-z])(ids?|customers?|personal)([^a-z]|$)/i.test(file.name))
      return { initiative_id: id, pii_warning: mockWarning("found", key, file.name) };
    return ingestUpload(s, key, turnId);
  },

  async interviewUploadResolve(id, key, decision, turnId) {
    await wait();
    const s = get(id);
    if (decision === "discard") {
      pendingUploads.delete(key);
      return respond(s);
    }
    return ingestUpload(s, key, turnId);
  },

  async interviewsMine(lang: Lang = "en"): Promise<InitiativeListItem[]> {
    await wait();
    return [...store.values()]
      .sort((a, b) => b.updated_at.localeCompare(a.updated_at))
      .map((s) => ({
        initiative_id: s.id,
        title: s.title || tr(UNTITLED, lang),
        status: s.status,
        tier: s.tier,
        updated_at: s.updated_at,
        holder: tr(s.holder ?? HOLDER.draft, lang),
      }));
  },
};
