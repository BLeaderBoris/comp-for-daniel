import { createElement, type ReactNode } from "react";
import { act, fireEvent, render, renderHook, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { TooltipProvider } from "@/components/ui/overlays";
import { InterviewPage } from "./InterviewPage";
import { ResultView } from "./ResultView";
import { SummaryPanel } from "./SummaryPanel";
import { ConfirmCard } from "./cards/ConfirmCard";
import { RoiCalculatorCard } from "./cards/RoiCalculatorCard";
import { interviewClient } from "./interviewClient";
import { LANG_STORAGE_KEY, LanguageProvider, STRINGS, readStoredMode, type Lang } from "./i18n";
import { __resetMock, detectMockLanguage, mockApi, setMockDelay } from "./mockApi";
import { useInterview } from "./useInterview";
import { isTurnResponse, langModeOf, langOf, type ConfirmCardSpec, type InterviewResult } from "./types";

vi.mock("sonner", () => ({
  toast: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn(), info: vi.fn(), warning: vi.fn() }),
}));

const inLang = (lang: Lang, ui: ReactNode) => render(<LanguageProvider lang={lang}>{ui}</LanguageProvider>);

function renderPage(path = "/interview") {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <TooltipProvider>
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route path="/interview" element={<InterviewPage />} />
          </Routes>
        </MemoryRouter>
      </TooltipProvider>
    </QueryClientProvider>,
  );
}

function wrapper({ children }: { children: ReactNode }) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return createElement(QueryClientProvider, { client: qc }, children);
}

beforeAll(() => {
  Element.prototype.scrollIntoView = () => {};
});

beforeEach(() => {
  __resetMock();
  setMockDelay(0);
  localStorage.clear();
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe("i18n dictionaries", () => {
  it("en and he have exactly the same keys (deep)", () => {
    const keys = (o: unknown, p = ""): string[] =>
      o && typeof o === "object" && !Array.isArray(o)
        ? Object.entries(o).flatMap(([k, v]) => keys(v, `${p}${k}.`))
        : [p];
    expect(keys(STRINGS.he).sort()).toEqual(keys(STRINGS.en).sort());
    expect(STRINGS.he.initiatives.steps).toHaveLength(STRINGS.en.initiatives.steps.length);
    expect(STRINGS.he.upload.kinds).toHaveLength(STRINGS.en.upload.kinds.length);
  });

  it("older servers: language/language_mode are optional and default to en/auto", () => {
    const r = {
      initiative_id: "A",
      reply: "hi",
      summary: [],
      progress: { answered: 0, remaining: 3, label: "x" },
      done: false,
    };
    expect(isTurnResponse(r)).toBe(true);
    expect(langOf(r)).toBe("en");
    expect(langModeOf(r)).toBe("auto");
    expect(langOf({ language: "he" })).toBe("he");
    expect(langModeOf({ language_mode: "he" })).toBe("he");
  });
});

describe("Hebrew fixed text", () => {
  const confirm: ConfirmCardSpec = {
    card_id: "c",
    type: "confirm",
    title: "הבנתי נכון?",
    question_ids: ["BP2"],
    allow_unsure: true,
    allow_skip: true,
    items: [{ question_id: "BP2", label: "מה זה עושה", value: "עונה על שאלות" }],
  };

  it("CardFrame buttons read כן, נכון / לא בטוח / דלג", () => {
    const onAnswer = vi.fn();
    inLang("he", <ConfirmCard spec={confirm} busy={false} onAnswer={onAnswer} />);
    expect(screen.getByRole("button", { name: "כן, נכון" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "לא בטוח" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "דלג" })).toBeInTheDocument();
    expect(screen.getByText(STRINGS.he.confirm.hint)).toBeInTheDocument();
    expect(screen.queryByText(/Yes, that's right|Not sure|Skip/)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "דלג" }));
    expect(onAnswer).toHaveBeenCalledWith({ BP2: "__skip__" });
  });

  it("the ROI card uses Hebrew labels, he-IL numbers, and keeps the sliders left-to-right", () => {
    inLang(
      "he",
      <RoiCalculatorCard
        spec={{
          card_id: "r",
          type: "roi_calculator",
          title: "זמן וערך",
          question_ids: ["US2", "VL2", "VL3", "VL4", "VL5"],
          allow_unsure: true,
          allow_skip: true,
          defaults: { people: 100, hours_per_week: 10, share_saved: 1 },
          hourly_cost: 50,
          working_weeks: 46,
          value_chips: [],
        }}
        busy={false}
        onAnswer={() => {}}
      />,
    );
    expect(screen.getByRole("button", { name: "להשתמש במספרים האלה" })).toBeInTheDocument();
    expect(screen.getByText(STRINGS.he.roi.valueYear)).toBeInTheDocument();
    expect(screen.getByTestId("roi-value")).toHaveTextContent(new Intl.NumberFormat("he-IL").format(2_300_000));
    const slider = screen.getByLabelText(STRINGS.he.roi.people);
    expect(slider.closest("[dir]")).toHaveAttribute("dir", "ltr");
  });

  it("the summary panel's fixed text is Hebrew", () => {
    const { rerender } = inLang("he", <SummaryPanel summary={[]} />);
    expect(screen.getByText("התשובות יופיעו כאן.")).toBeInTheDocument();
    rerender(
      <LanguageProvider lang="he">
        <SummaryPanel
          summary={[
            {
              title: "מידע",
              items: [
                { question_id: "SN1", label: "פרטים אישיים", value: "", status: "routed", owner: "בעלי המידע" },
                { question_id: "DS1", label: "איפה", value: "SharePoint", status: "inferred" },
              ],
            },
          ]}
        />
      </LanguageProvider>,
    );
    expect(screen.getByText("נשאל את בעלי המידע")).toBeInTheDocument();
    expect(screen.getByText("עוד לא ידוע")).toBeInTheDocument();
    expect(screen.getByText("כדאי לבדוק")).toBeInTheDocument();
  });

  it("the end screen's fixed text is Hebrew, with he-IL numbers", () => {
    const result: InterviewResult = {
      tier: 3,
      in_scope: true,
      explanation: ["זה משותף לכל החברה."],
      decider: "צוות ה־AI המרכזי",
      sla_days: 10,
      can_start_now: "אפשר להמשיך לבדוק עם הצוות.",
      similar: [],
      open_items: [{ label: "לבדוק רישיונות", owner: "IT" }],
    };
    inLang("he", <ResultView result={result} onBack={() => {}} />);
    expect(screen.getByText("הבקשה נשלחה")).toBeInTheDocument();
    expect(screen.getByText("צריך בדיקה של צוות ה־AI המרכזי")).toBeInTheDocument();
    expect(screen.getByText("רמת בדיקה 3 מתוך 3")).toBeInTheDocument();
    expect(screen.getByText("למה")).toBeInTheDocument();
    expect(screen.getByText("מי מחליט")).toBeInTheDocument();
    expect(screen.getByText(/צוות ה־AI המרכזי מחליט, בדרך כלל תוך 10 ימי עבודה/)).toBeInTheDocument();
    expect(screen.getByText("פנינו אל IT כדי לאשר: לבדוק רישיונות.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /הורדת הסיכום/ })).toBeInTheDocument();
    expect(screen.queryByText(/Why|Who decides|Your request was submitted/)).not.toBeInTheDocument();
  });
});

describe("language selector and page direction", () => {
  it("has 3 states and shows the resolved language on Auto", async () => {
    renderPage();
    const group = await screen.findByRole("radiogroup", { name: "Language" });
    const radios = within(group).getAllByRole("radio");
    expect(radios).toHaveLength(3);
    // jsdom's navigator.language is en-US: Auto resolves to English.
    expect(radios[0]).toHaveTextContent("Auto (English)");
    expect(radios[0]).toHaveAttribute("aria-checked", "true");
    expect(radios[1]).toHaveTextContent("עברית");
    expect(radios[2]).toHaveTextContent("English");
    expect(screen.getByTestId("interview-root")).toHaveAttribute("dir", "ltr");
  });

  it("before an interview, pinning עברית persists the mode, flips the page to RTL and starts in Hebrew", async () => {
    const start = vi.spyOn(interviewClient, "interviewStart");
    renderPage();
    fireEvent.click(await screen.findByRole("radio", { name: "עברית" }));
    expect(localStorage.getItem(LANG_STORAGE_KEY)).toBe("he");
    const root = screen.getByTestId("interview-root");
    expect(root).toHaveAttribute("dir", "rtl");
    expect(root).toHaveAttribute("lang", "he");
    expect(screen.getByRole("radiogroup", { name: "שפה" })).toBeInTheDocument();
    expect(within(screen.getByRole("radiogroup", { name: "שפה" })).getAllByRole("radio")[0]).toHaveTextContent(
      "אוטומטי",
    );

    fireEvent.click(screen.getByRole("button", { name: /פתיחת בקשה חדשה/ }));
    expect(await screen.findByText(/היי דנה/)).toBeInTheDocument();
    expect(start).toHaveBeenCalledWith({ language_mode: "he", language: "he" });
    expect(screen.getByTestId("interview-root")).toHaveAttribute("dir", "rtl");
  });

  it("a stored mode is read on load (try/catch around storage)", () => {
    localStorage.setItem(LANG_STORAGE_KEY, "he");
    expect(readStoredMode()).toBe("he");
    localStorage.setItem(LANG_STORAGE_KEY, "nonsense");
    expect(readStoredMode()).toBe("auto");
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    expect(readStoredMode()).toBe("auto");
  });

  it("mid-interview it calls interview_set_language and re-renders the card in Hebrew", async () => {
    const r = await mockApi.interviewStart();
    await mockApi.interviewTurn(r.initiative_id, "A benefits Q&A bot");
    const setLang = vi.spyOn(interviewClient, "interviewSetLanguage");
    renderPage(`/interview?initiative=${r.initiative_id}`);

    const card = await screen.findByTestId("interview-card");
    expect(within(card).getByRole("button", { name: "Not sure" })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("radio", { name: "עברית" }));
    await waitFor(() => expect(setLang).toHaveBeenCalledWith(r.initiative_id, "he"));
    expect(localStorage.getItem(LANG_STORAGE_KEY)).toBe("he");

    // Same card id, now in Hebrew, with the Hebrew buttons; the short reply joins the chat.
    const heCard = await screen.findByText("איזה סוג פתרון הכי קרוב?");
    const frame = heCard.closest("[data-testid=interview-card]") as HTMLElement;
    expect(within(frame).getByRole("button", { name: "לא בטוח" })).toBeInTheDocument();
    expect(within(frame).getByRole("button", { name: "דלג" })).toBeInTheDocument();
    expect(screen.getByText("בטח, נמשיך בעברית.")).toBeInTheDocument();
    expect(screen.getByTestId("interview-root")).toHaveAttribute("dir", "rtl");
    expect(screen.getAllByTestId("interview-card")).toHaveLength(1);
  });
});

describe("useInterview language state", () => {
  it("defaults from navigator on auto, keeps a pinned mode, and stores language/mode from each response", async () => {
    const { result } = renderHook(() => useInterview(mockApi), { wrapper });
    expect(result.current.language).toBe("en");
    expect(result.current.languageMode).toBe("auto");

    await act(async () => {
      await result.current.start();
    });
    expect(result.current.language).toBe("en");
    await act(async () => {
      await result.current.send("אני רוצה ליצור אפליקציה שטוענת קובץ אקסל ויוצרת דשבורד");
    });
    // Auto: the Hebrew message switched the conversation.
    expect(result.current.language).toBe("he");
    expect(result.current.languageMode).toBe("auto");
    expect(result.current.card?.title).toBe("איזה סוג פתרון הכי קרוב?");
    expect(result.current.progress.label).toMatch(/נשארו/);
  });

  it("navigator Hebrew gives Hebrew before the first response", () => {
    vi.spyOn(navigator, "language", "get").mockReturnValue("he-IL");
    const { result } = renderHook(() => useInterview(mockApi), { wrapper });
    expect(result.current.language).toBe("he");
  });

  it("a pinned English mode stays English whatever the employee types", async () => {
    localStorage.setItem(LANG_STORAGE_KEY, "en");
    vi.spyOn(navigator, "language", "get").mockReturnValue("he-IL");
    const { result } = renderHook(() => useInterview(mockApi), { wrapper });
    expect(result.current.language).toBe("en");
    expect(result.current.languageMode).toBe("en");
    await act(async () => {
      await result.current.start();
    });
    await act(async () => {
      await result.current.send("אני רוצה בוט שעונה על שאלות");
    });
    expect(result.current.language).toBe("en");
    expect(result.current.card?.title).toBe("Pick the closest kind of solution");
  });

  it("on a finished interview, switching re-renders the result without adding a chat turn", async () => {
    const { result } = renderHook(() => useInterview(mockApi), { wrapper });
    await act(async () => {
      await result.current.start();
    });
    await act(async () => {
      await result.current.submit();
    });
    const turns = result.current.turns.length;
    expect(result.current.result?.decider).toBe("Central AI team (CoE)");
    await act(async () => {
      await result.current.setLanguage("he");
    });
    expect(result.current.language).toBe("he");
    expect(result.current.languageMode).toBe("he");
    expect(result.current.result?.decider).toBe("צוות ה־AI המרכזי (CoE)");
    expect(result.current.turns).toHaveLength(turns);
  });
});

describe("mock API in both languages", () => {
  it("starts in the hinted language on auto, or in the pinned one", async () => {
    const he = await mockApi.interviewStart({ language_mode: "auto", language: "he" });
    expect(he).toMatchObject({ language: "he", language_mode: "auto" });
    expect(he.reply).toMatch(/היי דנה/);
    expect(he.summary[0].title).toBe("עליך");

    const en = await mockApi.interviewStart({ language_mode: "en", language: "he" });
    expect(en).toMatchObject({ language: "en", language_mode: "en" });
    expect(en.reply).toMatch(/Hi Dana/);
  });

  it("detects the language only on ≥ 3 letters with the other script in the majority", () => {
    expect(detectMockLanguage("Excel", "he")).toBe("he"); // a system name on its own is neutral
    expect(detectMockLanguage("Excel and SharePoint please", "he")).toBe("en");
    expect(detectMockLanguage("אני רוצה לחבר את Excel ל-SharePoint", "he")).toBe("he");
    expect(detectMockLanguage("ok", "he")).toBe("he");
    expect(detectMockLanguage("12345", "en")).toBe("en");
    expect(detectMockLanguage("שלום לכולם", "en")).toBe("he");
  });

  it("auto follows typed messages; a Hebrew sentence with English system names stays Hebrew", async () => {
    const r = await mockApi.interviewStart({ language_mode: "auto", language: "en" });
    const a = await mockApi.interviewTurn(r.initiative_id, "אני רוצה ליצור אפליקציה שטוענת קובץ Excel ויוצרת דשבורד");
    expect(a.language).toBe("he");
    expect(a.card?.title).toBe("איזה סוג פתרון הכי קרוב?");
    expect(a.summary.map((s) => s.title)).toContain("הרעיון");
    const b = await mockApi.interviewTurn(r.initiative_id, "It answers questions about benefits");
    expect(b.language).toBe("en");
    expect(b.summary.map((s) => s.title)).toContain("The idea");
  });

  it("interview_set_language re-renders the same card and adds a short reply only when the language changes", async () => {
    const r = await mockApi.interviewStart();
    const a = await mockApi.interviewTurn(r.initiative_id, "A benefits bot");
    const b = await mockApi.interviewSetLanguage(r.initiative_id, "he");
    expect(b).toMatchObject({ language: "he", language_mode: "he" });
    expect(b.card?.card_id).toBe(a.card?.card_id);
    expect(b.reply).toBe("בטח, נמשיך בעברית.");
    expect(b.progress.label).toMatch(/נשארו/);
    // Auto keeps the current language until the next free-text message.
    const c = await mockApi.interviewSetLanguage(r.initiative_id, "auto");
    expect(c).toMatchObject({ language: "he", language_mode: "auto" });
    // Pinned Hebrew: English messages don't switch.
    await mockApi.interviewSetLanguage(r.initiative_id, "he");
    const d = await mockApi.interviewTurn(r.initiative_id, "Q and A over our HR documents");
    expect(d.language).toBe("he");
  });

  it("returns the holder in the asked language", async () => {
    await mockApi.interviewStart();
    expect((await mockApi.interviewsMine("he"))[0].holder).toBe("אני");
    expect((await mockApi.interviewsMine("en"))[0].holder).toBe("You");
  });
});
