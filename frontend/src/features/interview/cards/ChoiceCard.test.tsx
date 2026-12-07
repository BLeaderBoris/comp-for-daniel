import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ChoiceCard } from "./ChoiceCard";
import type { ChoiceCardSpec } from "../types";

const single: ChoiceCardSpec = {
  card_id: "c-st5",
  type: "choice",
  title: "Which AI tool?",
  why: "So I know who sets it up.",
  question_ids: ["ST5"],
  allow_unsure: true,
  allow_skip: true,
  multi: false,
  options: [
    { value: "copilot", label: "Microsoft Copilot" },
    { value: "chatgpt", label: "ChatGPT" },
  ],
};

const multi: ChoiceCardSpec = {
  ...single,
  card_id: "c-cp4",
  title: "Shared or uploaded anything?",
  question_ids: ["CP4"],
  multi: true,
  options: [
    { value: "shared", label: "Shared it" },
    { value: "uploaded", label: "Uploaded files" },
    { value: "neither", label: "Neither" },
  ],
};

describe("ChoiceCard", () => {
  it("changing an answer: a single choice marks the current option, a multi choice starts with the current picks", () => {
    const { unmount } = render(
      <ChoiceCard spec={{ ...single, current: { ST5: "copilot" } }} busy={false} onAnswer={vi.fn()} />,
    );
    const now = screen.getByRole("button", { name: /Microsoft Copilot/ });
    expect(now).toHaveAttribute("aria-current", "true");
    expect(now).toHaveTextContent("(now)");
    expect(screen.getByRole("button", { name: "ChatGPT" })).not.toHaveAttribute("aria-current");
    unmount();

    const onAnswer = vi.fn();
    render(<ChoiceCard spec={{ ...multi, current: { CP4: ["uploaded", "gone"] } }} busy={false} onAnswer={onAnswer} />);
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    expect(onAnswer).toHaveBeenCalledWith({ CP4: ["uploaded"] });
  });

  it("moves focus to the card, shows the why line, and a single tap answers at once", () => {
    const onAnswer = vi.fn();
    render(<ChoiceCard spec={single} busy={false} onAnswer={onAnswer} />);
    const card = screen.getByTestId("interview-card");
    expect(card).toHaveFocus();
    expect(card).toHaveAccessibleName("Which AI tool?");
    expect(card).toHaveAccessibleDescription("So I know who sets it up.");
    fireEvent.click(screen.getByRole("button", { name: "ChatGPT" }));
    expect(onAnswer).toHaveBeenCalledWith({ ST5: "chatgpt" });
  });

  it("multi: checkbox chips plus Confirm; 'Neither' clears the others", () => {
    const onAnswer = vi.fn();
    render(<ChoiceCard spec={multi} busy={false} onAnswer={onAnswer} />);
    const confirm = screen.getByRole("button", { name: "Confirm" });
    expect(confirm).toBeDisabled();
    fireEvent.click(screen.getByRole("checkbox", { name: "Shared it" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Uploaded files" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Neither" }));
    expect(screen.getByRole("checkbox", { name: "Shared it" })).toHaveAttribute("aria-checked", "false");
    fireEvent.click(screen.getByRole("checkbox", { name: "Uploaded files" }));
    expect(screen.getByRole("checkbox", { name: "Neither" })).toHaveAttribute("aria-checked", "false");
    fireEvent.click(confirm);
    expect(onAnswer).toHaveBeenCalledWith({ CP4: ["uploaded"] });
  });

  it("Not sure / Skip send the markers for every question id", () => {
    const onAnswer = vi.fn();
    render(<ChoiceCard spec={single} busy={false} onAnswer={onAnswer} />);
    fireEvent.click(screen.getByRole("button", { name: "Not sure" }));
    fireEvent.click(screen.getByRole("button", { name: "Skip" }));
    expect(onAnswer.mock.calls).toEqual([[{ ST5: "__unsure__" }], [{ ST5: "__skip__" }]]);
  });

  it("disables everything while busy", () => {
    render(<ChoiceCard spec={single} busy onAnswer={() => {}} />);
    for (const b of screen.getAllByRole("button")) expect(b).toBeDisabled();
    expect(screen.getByTestId("interview-card")).toHaveAttribute("aria-busy", "true");
  });

  it("answered: read-only with the chosen labels, no IDs, no focus grab", () => {
    render(
      <ChoiceCard spec={multi} busy={false} onAnswer={() => {}} answered={{ CP4: ["shared", "uploaded"] }} />,
    );
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
    expect(screen.getByText("Shared it")).toBeInTheDocument();
    expect(screen.getByText("Uploaded files")).toBeInTheDocument();
    expect(screen.getByTestId("interview-card").textContent).not.toMatch(/CP4/);
    expect(screen.getByTestId("interview-card")).not.toHaveFocus();
  });

  it("single 'Something else' opens a text box and sends the text with the answer", () => {
    const onAnswer = vi.fn();
    const spec = { ...single, options: [...single.options, { value: "other", label: "Something else" }] };
    render(<ChoiceCard spec={spec} busy={false} onAnswer={onAnswer} />);
    fireEvent.click(screen.getByRole("button", { name: "Something else" }));
    expect(onAnswer).not.toHaveBeenCalled();
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "Gemini" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(onAnswer).toHaveBeenCalledWith({ ST5: "other", ST5_other: "Gemini" });
  });

  it("multi with 'Something else' needs text before Confirm", () => {
    const onAnswer = vi.fn();
    const spec = { ...multi, options: [...multi.options, { value: "other", label: "Something else" }] };
    render(<ChoiceCard spec={spec} busy={false} onAnswer={onAnswer} />);
    fireEvent.click(screen.getByRole("checkbox", { name: "Shared it" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Something else" }));
    const confirm = screen.getByRole("button", { name: "Confirm" });
    expect(confirm).toBeDisabled();
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "Posted it in Teams" } });
    fireEvent.click(confirm);
    expect(onAnswer).toHaveBeenCalledWith({ CP4: ["shared", "other"], CP4_other: "Posted it in Teams" });
  });

  it("answered shows the typed text instead of 'Something else'", () => {
    const spec = { ...single, options: [...single.options, { value: "other", label: "Something else" }] };
    render(<ChoiceCard spec={spec} busy={false} onAnswer={() => {}} answered={{ ST5: "other", ST5_other: "Gemini" }} />);
    expect(screen.getByTestId("card-answered")).toHaveTextContent("Gemini");
    expect(screen.getByTestId("card-answered")).not.toHaveTextContent("Something else");
  });
});
