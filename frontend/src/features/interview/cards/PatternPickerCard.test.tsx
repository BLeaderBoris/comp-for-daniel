import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { PatternPickerCard } from "./PatternPickerCard";
import type { PatternPickerCardSpec } from "../types";

const spec: PatternPickerCardSpec = {
  card_id: "c-pattern",
  type: "pattern_picker",
  title: "Pick the closest kind of solution",
  question_ids: ["ST1"],
  allow_unsure: true,
  allow_skip: true,
  patterns: Array.from({ length: 10 }, (_, i) => ({
    id: `P${i + 1}`,
    title: `Pattern ${i + 1}`,
    icon: "book-open",
  })),
};

describe("PatternPickerCard", () => {
  it("shows at most 8 tiles plus 'Something else'", () => {
    render(<PatternPickerCard spec={spec} busy={false} onAnswer={() => {}} />);
    const tiles = screen
      .getAllByRole("button")
      .filter((b) => /Pattern|Something else/.test(b.textContent ?? ""));
    expect(tiles).toHaveLength(9);
    expect(screen.queryByRole("button", { name: "Pattern 9" })).not.toBeInTheDocument();
  });

  it("a tap answers {ST1: pattern_id}; 'Not sure' sends unsure", () => {
    const onAnswer = vi.fn();
    render(<PatternPickerCard spec={spec} busy={false} onAnswer={onAnswer} />);
    fireEvent.click(screen.getByRole("button", { name: "Pattern 2" }));
    fireEvent.click(screen.getByRole("button", { name: "Not sure" }));
    expect(onAnswer.mock.calls).toEqual([[{ ST1: "P2" }], [{ ST1: "__unsure__" }]]);
  });

  it("'Something else' opens a text box and sends what was typed", () => {
    const onAnswer = vi.fn();
    render(<PatternPickerCard spec={spec} busy={false} onAnswer={onAnswer} />);
    fireEvent.click(screen.getByRole("button", { name: "Something else" }));
    expect(onAnswer).not.toHaveBeenCalled();
    const box = screen.getByRole("textbox", { name: "Your answer for Something else" });
    expect(box).toHaveFocus();
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
    fireEvent.change(box, { target: { value: "  Match invoices to orders " } });
    fireEvent.keyDown(box, { key: "Enter" });
    expect(onAnswer.mock.calls).toEqual([[{ ST1: "other", ST1_other: "Match invoices to orders" }]]);
  });

  it("answered 'Something else' shows the typed idea", () => {
    render(
      <PatternPickerCard spec={spec} busy={false} onAnswer={() => {}} answered={{ ST1: "other", ST1_other: "Match invoices" }} />,
    );
    expect(screen.getByTestId("card-answered")).toHaveTextContent("Match invoices");
  });

  it("answered shows the chosen pattern's title", () => {
    render(<PatternPickerCard spec={spec} busy={false} onAnswer={() => {}} answered={{ ST1: "P3" }} />);
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
    expect(screen.getByTestId("card-answered")).toHaveTextContent("Pattern 3");
  });
});
