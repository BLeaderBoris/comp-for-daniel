/**
 * Session 13: the interview's FIXED employee-facing strings in English and Hebrew.
 *
 * Everything the backend sends (card titles, options, summary labels, progress, reply, result text) already
 * arrives in the conversation language; this file only covers the text the frontend writes itself.
 * `he` is typed as `Strings` (the shape of `en`), so both dictionaries always have the same keys.
 * Hebrew: plain, natural Israeli Hebrew, gender-neutral where possible (infinitives, plural, noun phrases);
 * product names stay in English. The reviewer console has its own dictionaries (`features/interview-review/i18n.ts`).
 */
import { createContext, createElement, useContext, type ReactNode } from "react";

export type Lang = "he" | "en";
export type LangMode = "auto" | "he" | "en";

const plural = (n: number, one: string, many: string) => (n === 1 ? one : many);

const en = {
  /* Language selector (header). "עברית" / "English" are always shown in their own script. */
  language: {
    label: "Language",
    auto: "Auto",
    autoWith: (resolved: string) => `Auto (${resolved})`,
    hebrew: "עברית",
    english: "English",
    changed: "Language updated",
    changeFailed: "Couldn't change the language",
  },

  /* InterviewPage */
  page: {
    title: "Request a new AI initiative",
    navLabel: "AI Initiative",
    intro:
      "Tell us about your idea in a few minutes. We'll work out who needs to look at it and what you can do right away.",
    startNew: "Start a new request",
    backAria: "Back to my initiatives",
    back: "Back to my initiatives",
    continueLater: "Continue later",
    continueLaterAria: "Continue later: copy a link",
    showSummaryAria: "Show summary",
    summary: "Summary",
    linkCopied: "Link copied",
    reopenedTitle: "A few more questions for you",
    reopenedBody: "The reviewer needs some more details. The questions are below.",
    linkCopiedDesc: "Open it any time to continue where you left off.",
    answersSaved: "Your answers are saved",
    answersSavedDesc: (url: string) => `Open this page again to continue: ${url}`,
    pdfFailed: "Couldn't make the PDF",
    pdfFailedDesc: "Printing the page instead.",
  },

  /* InterviewChat */
  chat: {
    didntGoThrough: "That didn't go through.",
    retry: "Retry",
    submit: "I'm done — submit",
    thinking: "Thinking…",
    reading: (file: string) => `Reading ${file}…`,
    placeholderCard: "Tap an answer above, or just type it…",
    placeholder: "Type your answer…",
    placeholderIdea: "Describe your idea in your own words…",
    typeAnswer: "Type your answer in the box below.",
    examplesTitle: "Not sure how to start? Tap an example and change it:",
    phase1: "Step 1 of 2: the idea",
    phase2: "Step 2 of 2: the deep dive",
    attachTooltip:
      "Upload what you already have: a deck, a screenshot, a sample, a prototype or an agent export",
    submitTitle: "Submit with open questions?",
    submitDesc: (open: number) =>
      open === 1
        ? "One question is still open. We'll ask the right person for it during the review."
        : `${open} questions are still open. We'll ask the right people for them during the review.`,
    submitConfirm: "Submit",
  },

  /* Errors and toasts from useInterview / the client */
  errors: {
    forbidden: "This request belongs to someone else.",
    notFound: "We couldn't find this request. It may have been removed.",
    somethingWrong: "Something went wrong",
    uploadFailed: "The upload didn't work",
    badShape: "We got an unexpected answer from the server. Please try again.",
  },

  /* CardFrame / GenericCard buttons */
  card: {
    confirm: "Confirm",
    current: "(now)",
    notSure: "Not sure",
    skip: "Skip",
    continue: "Continue",
    yesRight: "Yes, that's right",
    saveChanges: "Save my changes",
    useNumbers: "Use these numbers",
    save: "Save",
    cancel: "Cancel",
  },

  /* ConfirmCard */
  confirm: {
    hint: "Tap anything that's not quite right to change it.",
    changeAria: (label: string, value: string) => `${label}: ${value}. Change`,
    changed: "(changed)",
  },

  /* One-line answer texts (transcript, cardAnswers.ts) */
  answer: {
    notSure: "Not sure",
    skipped: "Skipped",
    none: "None",
    yes: "Yes",
    no: "No",
    fixed: (parts: string) => `Fixed: ${parts}`,
    noneOfThese: "None of these",
    somethingElse: "Something else",
    otherPlaceholder: "Tell us in your own words",
    otherSend: "Send",
    otherAria: "Your answer for Something else",
    personChecks: "a person checks its work",
    noOneChecks: "no one checks its work",
    roiLine: (people: string, hours: string, value: string | null) =>
      `${people} people · ${hours} h/week${value ? ` · ≈ ${value} a year (estimate)` : ""}`,
  },

  /* AutonomyPickerCard */
  autonomy: {
    levels: {
      inform: { label: "Shows information", hint: "It finds or summarises; people take it from there." },
      suggest: { label: "Suggests, I decide", hint: "It proposes an answer; a person approves it." },
      decide: { label: "Decides itself", hint: "It makes the call without a person checking each one." },
      act: { label: "Acts in systems", hint: "It sends, updates or creates things in company systems." },
    } as Record<string, { label: string; hint: string }>,
    oversightPrompt: "Does a person check its work before anything goes out?",
  },

  /* AudienceScaleCard */
  audience: {
    sliderLabel: "Who would use it?",
    steps: {
      me: "Just me",
      team: "My team",
      department: "My department",
      multi_department: "Several departments",
      company: "Whole company",
      customers: "Customers",
    } as Record<string, string>,
  },

  /* SystemPickerCard */
  systems: {
    access: { read: "Only look", write: "Also change" } as Record<string, string>,
    accessAria: (system: string) => `${system}: only look or also change`,
  },

  /* DataCheckerCard */
  data: {
    lights: {
      green: "General information, fine to use with approved tools.",
      amber: "Internal data — your department's champion will check it.",
      red: "Personal or customer data — the central AI team will review it.",
    },
    tickPrompt: "Tick what the information includes.",
    classificationPrompt: "Would it be a problem if this reached the whole company? Or a customer?",
    classificationNotSure: "Classification: not sure",
    /** Labels for the local fallback items (used only when a spec arrives without items). */
    items: {
      names: "Names",
      id_numbers: "ID numbers",
      contact_details: "Phone numbers, emails or addresses",
      salaries: "Salaries",
      health: "Health details",
      financials: "Financials, prices or board material",
      customer_contracts: "Customer information under a contract",
      source_code: "Source code or company know-how",
      none: "None of these",
    } as Record<string, string>,
  },

  /* RoiCalculatorCard */
  roi: {
    people: "People affected",
    hoursPerWeek: "Hours per week, each",
    share: "Share of that time saved",
    peopleText: (n: string, count: number) => `${n} ${plural(count, "person", "people")}`,
    hoursUnit: (h: string) => `${h} h`,
    hoursText: (h: string, count: number) => `${h} ${plural(count, "hour", "hours")} per week`,
    percentText: (p: number) => `${p} percent`,
    hoursSavedYear: "Hours saved a year",
    valueYear: "Value a year",
    estimate: (people: string, hours: string, share: number, weeks: number, cost: string) =>
      `Estimate: ${people} × ${hours} h × ${share}% × ${weeks} working weeks, at ${cost} an hour.`,
    otherValue: "Any other value?",
    otherValueAria: "Other value",
    howSure: "How sure are you?",
    answered: (
      people: string,
      count: number,
      hours: string,
      yearlyHours: string | null,
      value: string,
      confidence: string | null,
    ) =>
      `${people} ${plural(count, "person", "people")} · ${hours} h a week each` +
      (yearlyHours !== null ? ` · ${yearlyHours} hours a year` : "") +
      ` · ≈ ${value} a year (estimate${confidence ? `, ${confidence.toLowerCase()} confidence` : ""})`,
    valueChips: {
      quality: "Better quality",
      risk: "Lower risk",
      revenue: "More revenue",
      customer_experience: "Customer experience",
    } as Record<string, string>,
    confidence: { low: "Low", medium: "Medium", high: "High" } as Record<string, string>,
  },

  /* SummaryPanel */
  summary: {
    empty: "Your answers will appear here.",
    confirmedAria: "confirmed",
    pleaseCheck: "please check",
    weWillAsk: (owner: string) => `we'll ask ${owner}`,
    notSureYet: "Not sure yet",
    change: "Change",
    changeAria: (label: string) => `Change: ${label}`,
  },

  /* ResultView + resultText.ts */
  result: {
    submitted: "Your request was submitted",
    ideaSent: "Your idea was sent",
    ideaHeadline: (decider: string) => `${decider.charAt(0).toUpperCase()}${decider.slice(1)} will read your idea`,
    ideaReviewed: "Your idea was reviewed",
    ideaNext:
      "We're working out which platform fits it best. For Power Platform or a custom AWS app, the reviewer may ask you for a deep dive: a few deeper questions about how it will work. You can bring someone from IT along for those.",
    ideaNextCopilot:
      "It fits a Copilot agent, so there's no deep dive. Your ready-to-paste prompts are below; the reviewer will still read the idea.",
    ideaDeepDive: "What the next step will cover",
    tier: {
      outOfScope: "This goes to a different process",
      1: "No approval needed — you can go ahead",
      2: "Needs a quick check by your AI champion",
      3: "Needs a review by the central AI team",
      unknown: "We need a few more details to say who reviews it",
    },
    reviewLevel: (tier: number) => `Review level ${tier} of 3`,
    why: "Why",
    whoDecides: "Who decides",
    decidesWithin: (decider: string, days: string) =>
      `${decider} decides, usually within ${days} business days.`,
    noWaiting: "No waiting time.",
    canStartToday: "What you can start today",
    stillOpen: "Still open",
    askedToConfirm: (owner: string, label: string) => `We've asked ${owner} to confirm: ${label}.`,
    someone: "someone",
    similar: "Similar initiatives",
    connectMe: "Connect me",
    connectToast: "We'll connect you",
    connectToastDesc: (title: string) => `We'll introduce you to the owner of "${title}".`,
    yourAnswers: "Your answers",
    download: "Download summary",
    preparing: "Preparing…",
    back: "Back to my initiatives",
    decision: {
      approved: "Approved",
      conditional: "Approved with conditions",
      rejected: "Not approved",
      deferred: "Deferred for now",
      pilot: "Approved, now being built",
    } as Record<string, string>,
    questionBy: (by: string) => `${by} has a question`,
    questionReviewer: "The reviewer has a question",
    answerAria: "Your answer to the reviewer",
    typeAnswer: "Type your answer…",
    send: "Send",
    sent: "Sent",
    sentDesc: "The reviewer will see your answer.",
    declarationTitle: "One last thing: your confirmation",
    declarationItems: [
      "The details I gave are accurate, as far as I know.",
      "I haven't used production data, customer data or passwords and keys to try it out.",
      "I'm accountable for this initiative, or I've named the person who is.",
    ],
    declarationConfirm: "I confirm",
    declarationEditHint:
      "Something not right? Click any answer in the summary to change it. Once you confirm, your answers are locked and the reviewer can decide.",
    declarationDone: "You confirmed the details. Thanks.",
    leftoversTitle: (n: number) => (n === 1 ? "One detail is still open" : `${n} details are still open`),
    leftoversText: 'Answer them now to speed up the review. "Not sure" is a fine answer too.',
    leftoversContinue: "Continue",
  },

  /* Copilot prompts (Copilot ideas: no deep dive) */
  prompts: {
    title: "Your Copilot prompts",
    intro: "Your idea fits a Copilot agent. Copy each prompt and paste it where it says.",
    writing: "Writing your prompts…",
    failed: "We couldn't write your prompts.",
    unavailable: "AI-written prompts aren't available right now.",
    tryAgain: "Try again",
    rewrite: "Rewrite prompts",
    pasteHere: (where: string) => `Paste it here: ${where}`,
    promptAria: (title: string) => `Prompt: ${title}`,
    copy: "Copy",
    copied: "Copied",
    copyFallback: "Selected: press Ctrl+C to copy",
  },

  /* Power Platform build guide (approved Power Platform initiatives) */
  guide: {
    title: "Your Power Platform build guide",
    intro:
      "Your initiative is approved. Follow these steps to build it and tick each one off as you go. Each step links to the Microsoft documentation it is based on.",
    reviewNote: "The employee's build checklist and how far they are (read-only).",
    writing: "Writing your build guide. The agent is reading the Microsoft documentation, which takes a few minutes…",
    failed: "We couldn't write your build guide.",
    none: "Get a step-by-step checklist for building this on Power Platform.",
    notYet: "No build guide yet.",
    build: "Build my guide",
    tryAgain: "Try again",
    rewrite: "Write the guide again",
    rewriteNote: "Steps the new guide keeps stay ticked.",
    progress: (done: number, total: number) => `${done} of ${total} steps done`,
    complete: "Every step is done. Well done!",
    optional: "Optional",
    why: "Why",
    how: "How",
    docs: "Microsoft documentation",
    after: "Do first:",
    doneBy: (who: string, when: string) => (who ? `Done by ${who}, ${when}` : `Done ${when}`),
    stepAria: (title: string) => `Done: ${title}`,
    tickFailed: "That tick wasn't saved. Please try again.",
    kinds: {
      environment: "Environment",
      data: "Data",
      app: "App",
      flow: "Flow",
      ai: "AI",
      security: "Security",
      alm: "Deployment",
      test: "Testing",
      other: "Other",
    },
  },

  /* MyInitiatives */
  initiatives: {
    heading: "My initiatives",
    filterLabel: "Filter by status",
    filters: { all: "All", draft: "Drafts", active: "In progress", closed: "Closed" },
    status: {
      draft: "Draft",
      deep_dive: "Deep dive: your turn",
      idea_submitted: "Idea sent",
      submitted: "Submitted",
      in_review: "In review",
      referred: "With the central AI team",
      committee: "With the AI Committee",
      pilot_approved: "Limited pilot approved",
      approved: "Approved",
      conditional: "Approved with conditions",
      pilot: "Building",
      rejected: "Not approved",
      deferred: "Deferred",
      out_of_scope: "Other process",
    } as Record<string, string>,
    steps: ["Submitted", "In review", "Approved", "Building", "Live"],
    progressAria: (status: string) => `Progress: ${status}`,
    untitled: "Untitled request",
    with: (holder: string) => `with: ${holder}`,
    updated: (when: string) => `updated ${when}`,
    updateAria: "Update this initiative",
    updateTitle: "Update this initiative: something changed since you sent it",
    loadError: "Could not load your initiatives.",
    retry: "Retry",
    empty: "No requests yet. Have an idea for using AI in your work?",
    startFirst: "Start your first request",
    nothingHere: "Nothing here with this filter.",
    sheetTitle: "Update this initiative",
    sheetDesc: (title: string) => `What changed in "${title}"?`,
    whatChanged: "What changed",
    reassessHint: "I'll ask again only about what this affects, then work out who needs to look at it now.",
    reopening: "Reopening…",
    continue: "Continue",
    reopenFailed: "Couldn't reopen this request",
    reassess: {
      sharing: { label: "It's shared with more people", hint: "Another team, the whole department, or wider" },
      connector: { label: "A new connector, API or integration", hint: "It now connects to another system" },
      source: { label: "A new knowledge or data source", hint: "New files, sites or databases" },
      action: { label: "It now takes actions", hint: "Sends emails, updates records, starts flows" },
    },
  },

  /* UploadPanel */
  upload: {
    title: "Upload anonymized examples",
    intro: "Already have something? I'll read it and fill in what I can. You check it before it counts.",
    closeAria: "Close upload",
    kinds: [
      "A deck or document about the idea",
      "A screenshot of how it's done today",
      "A sample input or output file",
      "An HTML prototype",
      "A Copilot Studio, Power Automate or n8n export",
      "A spreadsheet with today's numbers",
    ],
    privacy:
      "Please use fake names and numbers. I check every file for personal details before I read it, and I'll ask you if I find any.",
    drop: "Drop a file here, or",
    choose: "Choose a file",
    cantTake: (ext: string, types: string) => `I can't take .${ext} files. These work: ${types}.`,
    tooLarge: (mb: number) => `That file is larger than ${mb} MB.`,
    upTo: (mb: number) => `Up to ${mb} MB`,
    maxPages: (n: number) => `I read up to ${n} pages or slides`,
    keepFiles: "the file is kept for the review",
    dontKeep: "I keep what I find, not the file",
  },

  /* PiiWarningDialog */
  pii: {
    titles: {
      found: "This file may contain personal details",
      image: "Check the picture first",
      unchecked: "I couldn't check this file",
    },
    foundAria: "What I found",
    notSent: (file: string) => `${file} · nothing has been sent to the AI yet.`,
    replace: "Upload an anonymized copy",
    madeUp: "They're made up, continue",
    anonymized: "It's anonymized, continue",
  },
};

export type Strings = typeof en;

const he: Strings = {
  language: {
    label: "שפה",
    auto: "אוטומטי",
    autoWith: (resolved) => `אוטומטי (${resolved})`,
    hebrew: "עברית",
    english: "English",
    changed: "השפה עודכנה",
    changeFailed: "לא הצלחנו להחליף את השפה",
  },

  page: {
    title: "בקשה ליוזמת AI חדשה",
    navLabel: "יוזמת AI",
    intro: "ספרו לנו על הרעיון בכמה דקות. נבין מי צריך לבדוק אותו ומה אפשר להתחיל לעשות כבר עכשיו.",
    startNew: "פתיחת בקשה חדשה",
    backAria: "חזרה ליוזמות שלי",
    back: "חזרה ליוזמות שלי",
    continueLater: "להמשיך אחר כך",
    continueLaterAria: "להמשיך אחר כך: העתקת קישור",
    showSummaryAria: "הצגת הסיכום",
    summary: "סיכום",
    linkCopied: "הקישור הועתק",
    reopenedTitle: "עוד כמה שאלות בשבילך",
    reopenedBody: "הבודק/ת צריכים עוד כמה פרטים. השאלות מחכות למטה.",
    linkCopiedDesc: "אפשר לפתוח אותו בכל זמן ולהמשיך מאותה נקודה.",
    answersSaved: "התשובות נשמרו",
    answersSavedDesc: (url) => `כדי להמשיך, פשוט לפתוח שוב את הדף: ${url}`,
    pdfFailed: "לא הצלחנו להכין PDF",
    pdfFailedDesc: "במקום זה נדפיס את הדף.",
  },

  chat: {
    didntGoThrough: "זה לא עבר.",
    retry: "לנסות שוב",
    submit: "סיימתי, לשליחה",
    thinking: "חושב…",
    reading: (file) => `קורא את ${file}…`,
    placeholderCard: "אפשר לבחור תשובה למעלה, או פשוט לכתוב אותה…",
    placeholder: "כתבו כאן את התשובה…",
    placeholderIdea: "ספרו על הרעיון במילים שלכם…",
    typeAnswer: "כתבו את התשובה בתיבה למטה.",
    examplesTitle: "לא בטוחים איך להתחיל? אפשר לבחור דוגמה ולשנות אותה:",
    phase1: "שלב 1 מתוך 2: הרעיון",
    phase2: "שלב 2 מתוך 2: בדיקה מעמיקה",
    attachTooltip: "אפשר להעלות מה שכבר יש: מצגת, צילום מסך, דוגמה, אב־טיפוס או ייצוא של סוכן",
    submitTitle: "לשלוח עם שאלות פתוחות?",
    submitDesc: (open) =>
      open === 1
        ? "שאלה אחת עדיין פתוחה. נשאל עליה את האדם המתאים במהלך הבדיקה."
        : `${open} שאלות עדיין פתוחות. נשאל עליהן את האנשים המתאימים במהלך הבדיקה.`,
    submitConfirm: "שליחה",
  },

  errors: {
    forbidden: "הבקשה הזו שייכת למישהו אחר.",
    notFound: "לא מצאנו את הבקשה. ייתכן שהיא נמחקה.",
    somethingWrong: "משהו השתבש",
    uploadFailed: "ההעלאה לא הצליחה",
    badShape: "קיבלנו מהשרת תשובה לא צפויה. כדאי לנסות שוב.",
  },

  card: {
    confirm: "אישור",
    current: "(כרגע)",
    notSure: "לא בטוח",
    skip: "דלג",
    continue: "המשך",
    yesRight: "כן, נכון",
    saveChanges: "שמירת השינויים",
    useNumbers: "להשתמש במספרים האלה",
    save: "שמירה",
    cancel: "ביטול",
  },

  confirm: {
    hint: "אפשר ללחוץ על כל פרט שלא מדויק כדי לשנות אותו.",
    changeAria: (label, value) => `${label}: ${value}. שינוי`,
    changed: "(שונה)",
  },

  answer: {
    notSure: "לא בטוח",
    skipped: "דילגתי",
    none: "אין",
    yes: "כן",
    no: "לא",
    fixed: (parts) => `תוקן: ${parts}`,
    noneOfThese: "אף אחד מאלה",
    somethingElse: "משהו אחר",
    otherPlaceholder: "כתבו כאן במילים שלכם",
    otherSend: "שליחה",
    otherAria: "התשובה שלכם ל'משהו אחר'",
    personChecks: "אדם בודק את העבודה שלו",
    noOneChecks: "אף אחד לא בודק את העבודה שלו",
    roiLine: (people, hours, value) =>
      `${people} אנשים · ${hours} שעות בשבוע${value ? ` · כ־${value} בשנה (הערכה)` : ""}`,
  },

  autonomy: {
    levels: {
      inform: { label: "מציג מידע", hint: "מוצא או מסכם, ומשם אנשים ממשיכים." },
      suggest: { label: "מציע, ואני מחליט/ה", hint: "מציע תשובה, ואדם מאשר אותה." },
      decide: { label: "מחליט בעצמו", hint: "מחליט בלי שאדם בודק כל החלטה." },
      act: { label: "פועל במערכות", hint: "שולח, מעדכן או יוצר דברים במערכות של החברה." },
    },
    oversightPrompt: "האם אדם בודק את העבודה שלו לפני שמשהו יוצא?",
  },

  audience: {
    sliderLabel: "מי ישתמש בזה?",
    steps: {
      me: "רק אני",
      team: "הצוות שלי",
      department: "המחלקה שלי",
      multi_department: "כמה מחלקות",
      company: "כל החברה",
      customers: "לקוחות",
    },
  },

  systems: {
    access: { read: "רק לקרוא", write: "גם לשנות" },
    accessAria: (system) => `${system}: רק לקרוא או גם לשנות`,
  },

  data: {
    lights: {
      green: "מידע כללי, אפשר להשתמש בו עם כלים מאושרים.",
      amber: "מידע פנימי: נציג ה־AI של המחלקה יבדוק אותו.",
      red: "מידע אישי או מידע של לקוחות: צוות ה־AI המרכזי יבדוק אותו.",
    },
    tickPrompt: "יש לסמן מה המידע כולל.",
    classificationPrompt: "תהיה בעיה אם המידע הזה יגיע לכל החברה? או ללקוח?",
    classificationNotSure: "סיווג: לא בטוח",
    items: {
      names: "שמות",
      id_numbers: "מספרי תעודת זהות",
      contact_details: "טלפונים, מיילים או כתובות",
      salaries: "שכר",
      health: "מידע רפואי",
      financials: "נתונים כספיים, מחירים או חומרי הנהלה",
      customer_contracts: "מידע של לקוחות לפי חוזה",
      source_code: "קוד מקור או ידע של החברה",
      none: "אף אחד מאלה",
    },
  },

  roi: {
    people: "כמה אנשים זה משפיע עליהם",
    hoursPerWeek: "שעות בשבוע, לכל אחד",
    share: "כמה מהזמן הזה נחסך",
    peopleText: (n, count) => (count === 1 ? "אדם אחד" : `${n} אנשים`),
    hoursUnit: (h) => `${h} ש׳`,
    hoursText: (h, count) => (count === 1 ? "שעה אחת בשבוע" : `${h} שעות בשבוע`),
    percentText: (p) => `${p} אחוז`,
    hoursSavedYear: "שעות שנחסכות בשנה",
    valueYear: "שווי בשנה",
    estimate: (people, hours, share, weeks, cost) =>
      `הערכה: ${people} × ${hours} ש׳ × ${share}% × ${weeks} שבועות עבודה, לפי ${cost} לשעה.`,
    otherValue: "יש עוד ערך?",
    otherValueAria: "ערך נוסף",
    howSure: "עד כמה זה בטוח?",
    answered: (people, count, hours, yearlyHours, value, confidence) =>
      `${count === 1 ? "אדם אחד" : `${people} אנשים`} · ${hours} שעות בשבוע לכל אחד` +
      (yearlyHours !== null ? ` · ${yearlyHours} שעות בשנה` : "") +
      ` · כ־${value} בשנה (הערכה${confidence ? `, ודאות ${confidence}` : ""})`,
    valueChips: {
      quality: "איכות טובה יותר",
      risk: "פחות סיכון",
      revenue: "יותר הכנסות",
      customer_experience: "חוויית לקוח",
    },
    confidence: { low: "נמוכה", medium: "בינונית", high: "גבוהה" },
  },

  summary: {
    empty: "התשובות יופיעו כאן.",
    confirmedAria: "אושר",
    pleaseCheck: "כדאי לבדוק",
    weWillAsk: (owner) => `נשאל את ${owner}`,
    notSureYet: "עוד לא ידוע",
    change: "שינוי",
    changeAria: (label) => `שינוי: ${label}`,
  },

  result: {
    ideaSent: "הרעיון נשלח",
    ideaHeadline: (decider: string) => `${decider} יקרא את הרעיון שלך`,
    ideaReviewed: "הרעיון שלך נבדק",
    ideaNext:
      "אנחנו בודקים איזו פלטפורמה מתאימה לזה. ל־Power Platform או לאפליקציה ייעודית ב־AWS, הבודק/ת עשויים לבקש שלב העמקה: כמה שאלות מעמיקות יותר על איך זה יעבוד. אפשר להיעזר בהן במישהו מ-IT.",
    ideaNextCopilot:
      "זה מתאים לסוכן Copilot, ולכן אין שלב העמקה. הפרומפטים שלך מוכנים להדבקה למטה; הבודק/ת עדיין יעברו על הרעיון.",
    ideaDeepDive: "מה ייבדק בשלב הבא",
    submitted: "הבקשה נשלחה",
    tier: {
      outOfScope: "הבקשה עוברת לתהליך אחר",
      1: "לא צריך אישור, אפשר להתחיל",
      2: "צריך בדיקה קצרה של נציג ה־AI שלך",
      3: "צריך בדיקה של צוות ה־AI המרכזי",
      unknown: "נצטרך עוד כמה פרטים כדי לדעת מי בודק",
    },
    reviewLevel: (tier) => `רמת בדיקה ${tier} מתוך 3`,
    why: "למה",
    whoDecides: "מי מחליט",
    decidesWithin: (decider, days) => `${decider} מחליט, בדרך כלל תוך ${days} ימי עבודה.`,
    noWaiting: "בלי זמן המתנה.",
    canStartToday: "מה אפשר להתחיל כבר היום",
    stillOpen: "עדיין פתוח",
    askedToConfirm: (owner, label) => `פנינו אל ${owner} כדי לאשר: ${label}.`,
    someone: "מישהו",
    similar: "יוזמות דומות",
    connectMe: "לחבר אותי",
    connectToast: "נחבר ביניכם",
    connectToastDesc: (title) => `נכיר לך את הבעלים של "${title}".`,
    yourAnswers: "התשובות שלך",
    download: "הורדת הסיכום",
    preparing: "מכין…",
    back: "חזרה ליוזמות שלי",
    decision: {
      approved: "אושר",
      conditional: "אושר בתנאים",
      rejected: "לא אושר",
      deferred: "נדחה לבינתיים",
      pilot: "אושר, ונמצא עכשיו בבנייה",
    },
    questionBy: (by) => `שאלה מאת ${by}`,
    questionReviewer: "לבודק/ת יש שאלה",
    answerAria: "התשובה שלך לבודק/ת",
    typeAnswer: "כתבו כאן את התשובה…",
    send: "שליחה",
    sent: "נשלח",
    sentDesc: "הבודק/ת יראו את התשובה שלך.",
    declarationTitle: "עוד דבר אחד: האישור שלך",
    declarationItems: [
      "הפרטים שמסרתי נכונים, למיטב ידיעתי.",
      "לא השתמשתי בנתוני ייצור, בנתוני לקוחות או בסיסמאות ומפתחות כדי לנסות את זה.",
      "אני אחראי/ת על היוזמה הזו, או שציינתי מי אחראי/ת.",
    ],
    declarationConfirm: "אני מאשר/ת",
    declarationEditHint:
      "משהו לא מדויק? אפשר ללחוץ על כל תשובה בסיכום כדי לשנות אותה. אחרי האישור התשובות ננעלות והבודק/ת יכולים להחליט.",
    declarationDone: "אישרת את הפרטים. תודה.",
    leftoversTitle: (n) => (n === 1 ? "פרט אחד עדיין פתוח" : `${n} פרטים עדיין פתוחים`),
    leftoversText: 'אפשר לענות עליהם עכשיו כדי לזרז את הבדיקה. גם "לא בטוח/ה" זו תשובה.',
    leftoversContinue: "להמשיך",
  },

  prompts: {
    title: "הפרומפטים שלך ל־Copilot",
    intro: "הרעיון שלך מתאים לסוכן Copilot. מעתיקים כל פרומפט ומדביקים במקום שמצוין.",
    writing: "כותבים את הפרומפטים שלך…",
    failed: "לא הצלחנו לכתוב את הפרומפטים.",
    unavailable: "פרומפטים שנכתבים ב־AI לא זמינים כרגע.",
    tryAgain: "לנסות שוב",
    rewrite: "לכתוב מחדש",
    pasteHere: (where) => `להדביק כאן: ${where}`,
    promptAria: (title) => `פרומפט: ${title}`,
    copy: "העתקה",
    copied: "הועתק",
    copyFallback: "הטקסט מסומן: הקישו Ctrl+C כדי להעתיק",
  },

  guide: {
    title: "מדריך הבנייה שלך ב־Power Platform",
    intro:
      "היוזמה שלך אושרה. אפשר לבנות אותה לפי השלבים האלה ולסמן כל שלב שהושלם. כל שלב מקשר לתיעוד של Microsoft שעליו הוא מבוסס.",
    reviewNote: "רשימת השלבים של העובד/ת והתקדמותם (לקריאה בלבד).",
    writing: "כותבים את מדריך הבנייה שלך. הסוכן קורא את התיעוד של Microsoft, וזה לוקח כמה דקות…",
    failed: "לא הצלחנו לכתוב את מדריך הבנייה.",
    none: "אפשר לקבל רשימת שלבים מסודרת לבנייה ב־Power Platform.",
    notYet: "עדיין אין מדריך בנייה.",
    build: "ליצור את המדריך",
    tryAgain: "לנסות שוב",
    rewrite: "לכתוב את המדריך מחדש",
    rewriteNote: "שלבים שיישארו במדריך החדש יישארו מסומנים.",
    progress: (done, total) => `${done} מתוך ${total} שלבים הושלמו`,
    complete: "כל השלבים הושלמו. כל הכבוד!",
    optional: "רשות",
    why: "למה",
    how: "איך",
    docs: "תיעוד של Microsoft",
    after: "קודם צריך:",
    doneBy: (who, when) => (who ? `סומן על ידי ${who}, ${when}` : `סומן ${when}`),
    stepAria: (title) => `הושלם: ${title}`,
    tickFailed: "הסימון לא נשמר. כדאי לנסות שוב.",
    kinds: {
      environment: "סביבה",
      data: "נתונים",
      app: "אפליקציה",
      flow: "תהליך",
      ai: "AI",
      security: "אבטחה",
      alm: "פריסה",
      test: "בדיקות",
      other: "אחר",
    },
  },

  initiatives: {
    heading: "היוזמות שלי",
    filterLabel: "סינון לפי סטטוס",
    filters: { all: "הכול", draft: "טיוטות", active: "בתהליך", closed: "סגורות" },
    status: {
      draft: "טיוטה",
      deep_dive: "שלב ההעמקה: תורך",
      idea_submitted: "הרעיון נשלח",
      submitted: "נשלחה",
      in_review: "בבדיקה",
      referred: "אצל צוות ה-AI המרכזי",
      committee: "אצל ועדת ה-AI",
      pilot_approved: "פיילוט מוגבל אושר",
      approved: "אושרה",
      conditional: "אושרה בתנאים",
      pilot: "בבנייה",
      rejected: "לא אושרה",
      deferred: "נדחתה",
      out_of_scope: "תהליך אחר",
    },
    steps: ["נשלחה", "בבדיקה", "אושרה", "בבנייה", "באוויר"],
    progressAria: (status) => `התקדמות: ${status}`,
    untitled: "בקשה ללא שם",
    with: (holder) => `אצל: ${holder}`,
    updated: (when) => `עודכן ${when}`,
    updateAria: "עדכון היוזמה",
    updateTitle: "עדכון היוזמה: משהו השתנה מאז ששלחת אותה",
    loadError: "לא הצלחנו לטעון את היוזמות שלך.",
    retry: "לנסות שוב",
    empty: "עוד אין בקשות. יש רעיון לשימוש ב־AI בעבודה?",
    startFirst: "פתיחת הבקשה הראשונה",
    nothingHere: "אין כאן כלום בסינון הזה.",
    sheetTitle: "עדכון היוזמה",
    sheetDesc: (title) => `מה השתנה ב"${title}"?`,
    whatChanged: "מה השתנה",
    reassessHint: "אשאל שוב רק על מה שזה משפיע עליו, ואז אבדוק מי צריך להסתכל על זה עכשיו.",
    reopening: "פותח מחדש…",
    continue: "המשך",
    reopenFailed: "לא הצלחנו לפתוח מחדש את הבקשה",
    reassess: {
      sharing: { label: "זה משותף עם יותר אנשים", hint: "צוות אחר, כל המחלקה או יותר" },
      connector: { label: "מחבר, API או אינטגרציה חדשים", hint: "עכשיו זה מתחבר למערכת נוספת" },
      source: { label: "מקור ידע או מידע חדש", hint: "קבצים, אתרים או מאגרי מידע חדשים" },
      action: { label: "עכשיו זה מבצע פעולות", hint: "שולח מיילים, מעדכן רשומות, מפעיל תהליכים" },
    },
  },

  upload: {
    title: "העלאת דוגמאות אנונימיות",
    intro: "כבר יש משהו? אקרא אותו ואמלא מה שאפשר. הכול נבדק על ידך לפני שזה נחשב.",
    closeAria: "סגירת ההעלאה",
    kinds: [
      "מצגת או מסמך על הרעיון",
      "צילום מסך של איך זה נעשה היום",
      "קובץ קלט או פלט לדוגמה",
      "אב־טיפוס ב־HTML",
      "ייצוא מ־Copilot Studio, Power Automate או n8n",
      "גיליון עם המספרים של היום",
    ],
    privacy: "נא להשתמש בשמות ובמספרים בדויים. אני בודק כל קובץ לפרטים אישיים לפני שאני קורא אותו, ואשאל אם אמצא כאלה.",
    drop: "אפשר לגרור קובץ לכאן, או",
    choose: "לבחור קובץ",
    cantTake: (ext, types) => `אי אפשר להעלות קובצי ‎.${ext}. הסוגים שעובדים: ${types}.`,
    tooLarge: (mb) => `הקובץ גדול מ־${mb} MB.`,
    upTo: (mb) => `עד ${mb} MB`,
    maxPages: (n) => `אני קורא עד ${n} עמודים או שקפים`,
    keepFiles: "הקובץ נשמר לצורך הבדיקה",
    dontKeep: "אני שומר את מה שמצאתי, לא את הקובץ",
  },

  pii: {
    titles: {
      found: "ייתכן שיש בקובץ פרטים אישיים",
      image: "כדאי לבדוק את התמונה קודם",
      unchecked: "לא הצלחתי לבדוק את הקובץ",
    },
    foundAria: "מה מצאתי",
    notSent: (file) => `${file} · עוד לא נשלח כלום ל־AI.`,
    replace: "להעלות עותק אנונימי",
    madeUp: "הם בדויים, להמשיך",
    anonymized: "זה אנונימי, להמשיך",
  },
};

export const STRINGS: Record<Lang, Strings> = { en, he };

export const stringsFor = (lang: Lang | null | undefined): Strings => STRINGS[lang === "he" ? "he" : "en"];

/** The locale for numbers and currency: `he-IL` in Hebrew, `en-US` otherwise. */
export const localeOf = (lang: Lang | null | undefined) => (lang === "he" ? "he-IL" : "en-US");

/** Numbers in the conversation's locale (the ROI card, the end screen). */
export const formatNum = (n: number, lang: Lang = "en") =>
  new Intl.NumberFormat(localeOf(lang), { maximumFractionDigits: 2 }).format(n);

/** "3 days ago" / "לפני 3 ימים". */
export function relativeTime(ts: string | number | null | undefined, lang: Lang, now = Date.now()): string {
  if (ts === null || ts === undefined || ts === "") return "";
  const d = new Date(ts);
  if (isNaN(d.getTime())) return "";
  const diff = d.getTime() - now;
  const abs = Math.abs(diff);
  const rtf = new Intl.RelativeTimeFormat(localeOf(lang), { numeric: "auto", style: "short" });
  if (abs < 60_000) return rtf.format(0, "minute");
  if (abs < 3_600_000) return rtf.format(Math.round(diff / 60_000), "minute");
  if (abs < 86_400_000) return rtf.format(Math.round(diff / 3_600_000), "hour");
  if (abs < 30 * 86_400_000) return rtf.format(Math.round(diff / 86_400_000), "day");
  return d.toLocaleDateString(localeOf(lang));
}

/* ── Language context: provided at the interview page root, read by the cards and panels ── */

const LanguageContext = createContext<Lang>("en");

export function LanguageProvider({ lang, children }: { lang: Lang; children: ReactNode }) {
  return createElement(LanguageContext.Provider, { value: lang }, children);
}

/** The interview's resolved language (English outside a provider). */
export const useLang = (): Lang => useContext(LanguageContext);

/** The fixed strings for `lang`, or for the surrounding `LanguageProvider` when `lang` is omitted. */
export function useStrings(lang?: Lang): Strings {
  const ctx = useContext(LanguageContext);
  return stringsFor(lang ?? ctx);
}

/* ── The language before the first response, and the stored mode ── */

export const LANG_STORAGE_KEY = "interview.lang";

const isMode = (x: unknown): x is LangMode => x === "auto" || x === "he" || x === "en";

/** The stored MODE (`auto|he|en`); `auto` when nothing (or something invalid) is stored or storage throws. */
export function readStoredMode(): LangMode {
  try {
    const v = globalThis.localStorage?.getItem(LANG_STORAGE_KEY);
    return isMode(v) ? v : "auto";
  } catch {
    return "auto";
  }
}

export function storeMode(mode: LangMode): void {
  try {
    globalThis.localStorage?.setItem(LANG_STORAGE_KEY, mode);
  } catch {
    /* private mode / blocked storage: the choice just isn't remembered */
  }
}

/** The browser's language: Hebrew when `navigator.language` starts with "he", else English. */
export function browserLang(): Lang {
  try {
    return (globalThis.navigator?.language ?? "").toLowerCase().startsWith("he") ? "he" : "en";
  } catch {
    return "en";
  }
}

/** A pinned mode gives that language; auto follows the browser. */
export const langForMode = (mode: LangMode): Lang => (mode === "auto" ? browserLang() : mode);
