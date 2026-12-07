import { act, fireEvent, render, renderHook, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";
import { LanguageProvider, type Lang } from "@/features/interview/i18n";
import type { InterviewApi } from "@/features/interview/interviewClient";
import type { TurnResponse } from "@/features/interview/types";
import { useInterview } from "@/features/interview/useInterview";
import { PowerPlatformGuideCard, PowerPlatformGuideView } from "./PowerPlatformGuide";
import { withTick, type GuideStep, type PpGuide } from "./types";

vi.mock("sonner", () => ({
  toast: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn(), info: vi.fn(), warning: vi.fn() }),
}));

const step = (id: string, title: string, extra: Partial<GuideStep> = {}): GuideStep => ({
  id,
  title,
  kind: "other",
  why: "",
  how: "",
  docs: [],
  optional: false,
  depends_on: [],
  done: false,
  done_at: null,
  done_by: null,
  ...extra,
});

const GUIDE: PpGuide = {
  status: "done",
  at: "2026-12-01T10:00:00Z",
  option: "Canvas app + Power Automate",
  phases: [
    {
      id: "setup",
      title: "Set up",
      steps: [
        step("env", "Create a developer environment", {
          kind: "environment",
          done: true,
          done_at: "2026-12-01T10:00:00Z",
          done_by: "Dana Cohen",
        }),
        step("dlp", "Ask for a DLP policy", { kind: "security", depends_on: ["env"] }),
      ],
    },
    {
      id: "build",
      title: "Build",
      steps: [
        step("app", "Build the canvas app", {
          kind: "app",
          why: "Employees file requests here",
          how: "1. Open make.powerapps.com\n2. Create › Canvas app",
          docs: [{ title: "Create a canvas app", url: "https://learn.microsoft.com/en-us/power-apps/maker/canvas-apps/" }],
        }),
        step("flow", "Add the approval flow", { kind: "flow", optional: true }),
      ],
    },
  ],
  progress: { done: 1, total: 4 },
};

const wrap = (ui: ReactNode, lang: Lang = "en") => render(<LanguageProvider lang={lang}>{ui}</LanguageProvider>);

describe("PowerPlatformGuideView", () => {
  it("shows the progress, the phases and the owner's checkboxes", () => {
    const onTick = vi.fn();
    wrap(<PowerPlatformGuideCard guide={GUIDE} onTick={onTick} onRewrite={vi.fn()} />);
    expect(screen.getByText("Your Power Platform build guide")).toBeInTheDocument();
    expect(screen.getByText("1 of 4 steps done")).toBeInTheDocument();
    expect(screen.getByText("25%")).toBeInTheDocument();
    expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "25");
    expect(screen.getAllByTestId("guide-phase")).toHaveLength(2);
    expect(screen.getByText("1/2")).toBeInTheDocument();
    expect(screen.getByText("Optional")).toBeInTheDocument();

    const env = screen.getByRole("checkbox", { name: "Done: Create a developer environment" });
    expect(env).toBeChecked();
    fireEvent.click(screen.getByRole("checkbox", { name: "Done: Build the canvas app" }));
    expect(onTick).toHaveBeenCalledWith("app", true);
    fireEvent.click(env);
    expect(onTick).toHaveBeenCalledWith("env", false);
  });

  it("shows a step's how-to, its prerequisite and its Microsoft docs", () => {
    wrap(<PowerPlatformGuideView guide={GUIDE} />);
    const app = screen.getAllByTestId("guide-step")[2];
    expect(within(app).getByText(/Create › Canvas app/)).toBeInTheDocument();
    expect(within(app).getByRole("link", { name: /Create a canvas app/ })).toHaveAttribute(
      "href",
      "https://learn.microsoft.com/en-us/power-apps/maker/canvas-apps/",
    );
    const dlp = screen.getAllByTestId("guide-step")[1];
    expect(within(dlp).getByText(/Do first: Create a developer environment/)).toBeInTheDocument();
    expect(screen.getByText(/Done by Dana Cohen/)).toBeInTheDocument();
  });

  it("is read-only for reviewers", () => {
    wrap(<PowerPlatformGuideView guide={GUIDE} collapsed />);
    expect(screen.queryByRole("checkbox")).toBeNull();
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.getByLabelText("Done: Create a developer environment")).toBeInTheDocument();
  });

  it("says when everything is done", () => {
    const all = GUIDE.phases.flatMap((p) => p.steps).reduce((g, s) => withTick(g, s.id, true), GUIDE);
    wrap(<PowerPlatformGuideView guide={all} />);
    expect(screen.getByText("Every step is done. Well done!")).toBeInTheDocument();
    expect(screen.getByText("100%")).toBeInTheDocument();
  });

  it("shows the guide being written, a failure and a missing guide", () => {
    const onRewrite = vi.fn();
    const empty = { ...GUIDE, phases: [], progress: { done: 0, total: 0 } };
    const { rerender } = wrap(<PowerPlatformGuideView guide={{ ...empty, status: "pending" }} onRewrite={onRewrite} />);
    expect(screen.getByTestId("guide-pending")).toHaveTextContent("reading the Microsoft documentation");
    expect(screen.queryByRole("progressbar")).toBeNull();

    rerender(
      <LanguageProvider lang="en">
        <PowerPlatformGuideView guide={{ ...empty, status: "failed" }} onRewrite={onRewrite} />
      </LanguageProvider>,
    );
    fireEvent.click(screen.getByRole("button", { name: /Try again/ }));
    expect(onRewrite).toHaveBeenCalledTimes(1);

    rerender(
      <LanguageProvider lang="en">
        <PowerPlatformGuideView guide={{ ...empty, status: "none" }} onRewrite={onRewrite} />
      </LanguageProvider>,
    );
    fireEvent.click(screen.getByRole("button", { name: /Build my guide/ }));
    expect(onRewrite).toHaveBeenCalledTimes(2);
  });

  it("speaks Hebrew", () => {
    wrap(<PowerPlatformGuideCard guide={GUIDE} onTick={vi.fn()} />, "he");
    expect(screen.getByText("מדריך הבנייה שלך ב־Power Platform")).toBeInTheDocument();
    expect(screen.getByText("1 מתוך 4 שלבים הושלמו")).toBeInTheDocument();
    expect(screen.getByText("רשות")).toBeInTheDocument();
  });
});

describe("withTick", () => {
  it("ticks one step and counts again", () => {
    const g = withTick(GUIDE, "app", true);
    expect(g.progress).toEqual({ done: 2, total: 4 });
    expect(withTick(g, "env", false).progress).toEqual({ done: 1, total: 4 });
    expect(GUIDE.progress.done).toBe(1); // not changed in place
  });
});

describe("useInterview tickStep", () => {
  const done: TurnResponse = {
    initiative_id: "i1",
    reply: "",
    card: null,
    summary: [],
    progress: { answered: 1, total: 1 },
    done: true,
    result: null,
    status: "approved",
    pp_guide: GUIDE,
  } as unknown as TurnResponse;

  function setup(step: InterviewApi["interviewPpStep"]) {
    const client = { interviewGet: vi.fn().mockResolvedValue(done), interviewPpStep: vi.fn(step) } as unknown as InterviewApi;
    const qc = new QueryClient();
    const hook = renderHook(() => useInterview(client), {
      wrapper: ({ children }) => <QueryClientProvider client={qc}>{children}</QueryClientProvider>,
    });
    return { client, hook };
  }

  it("shows the tick at once and saves the ticks one after another", async () => {
    const answers: Array<(v: { pp_guide: PpGuide }) => void> = [];
    const { client, hook } = setup(() => new Promise((resolve) => answers.push(resolve)));
    await act(() => hook.result.current.resume("i1"));
    let first!: Promise<boolean>;
    act(() => {
      first = hook.result.current.tickStep("app", true);
      void hook.result.current.tickStep("flow", true);
    });
    expect(hook.result.current.followUp.ppGuide?.progress.done).toBe(3);
    await waitFor(() => expect(answers).toHaveLength(1)); // the second waits for the first
    const one = withTick(GUIDE, "app", true);
    await act(async () => answers[0]({ pp_guide: one })); // an older answer: what is shown stays
    expect(hook.result.current.followUp.ppGuide?.progress.done).toBe(3);
    await expect(first).resolves.toBe(true);
    await waitFor(() => expect(answers).toHaveLength(2));
    await act(async () => answers[1]({ pp_guide: withTick(one, "flow", true) }));
    expect(client.interviewPpStep).toHaveBeenNthCalledWith(2, "i1", "flow", true);
    expect(hook.result.current.followUp.ppGuide?.progress.done).toBe(3);
  });

  it("undoes a tick that wasn't saved", async () => {
    const { hook } = setup(() => Promise.reject(new Error("offline")));
    await act(() => hook.result.current.resume("i1"));
    let ok!: boolean;
    await act(async () => {
      ok = await hook.result.current.tickStep("app", true);
    });
    expect(ok).toBe(false);
    expect(hook.result.current.followUp.ppGuide?.progress.done).toBe(1);
  });
});
