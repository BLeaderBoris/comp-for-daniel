import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ConfirmCard } from "./ConfirmCard";
import type { ConfirmCardSpec } from "../types";
import { answerText } from "../cardAnswers";

const spec: ConfirmCardSpec = {
  card_id: "c-confirm",
  type: "confirm",
  title: "Did I get this right?",
  question_ids: ["BP2", "ST4", "US1"],
  allow_unsure: true,
  allow_skip: true,
  items: [
    { question_id: "BP2", label: "What it does", value: "Answers employee questions" },
    { question_id: "ST4", label: "Uses", value: "HR policy documents" },
    {
      question_id: "US1",
      label: "Users",
      value: "All employees",
      options: [
        { value: "My team", label: "My team" },
        { value: "All employees", label: "All employees" },
      ],
    },
  ],
};

const ORIGINAL = { BP2: "Answers employee questions", ST4: "HR policy documents", US1: "All employees" };

describe("ConfirmCard", () => {
  it("'Yes, that's right' confirms every item as is", () => {
    const onAnswer = vi.fn();
    render(<ConfirmCard spec={spec} busy={false} onAnswer={onAnswer} />);
    fireEvent.click(screen.getByRole("button", { name: "Yes, that's right" }));
    expect(onAnswer).toHaveBeenCalledWith(ORIGINAL);
  });

  it("editing one chip sends the edited value for that question and the originals for the rest", () => {
    const onAnswer = vi.fn();
    render(<ConfirmCard spec={spec} busy={false} onAnswer={onAnswer} />);
    fireEvent.click(screen.getByRole("button", { name: /^Uses: HR policy documents/ }));
    const input = screen.getByRole("textbox", { name: "Uses" });
    expect(input).toHaveFocus();
    fireEvent.change(input, { target: { value: "HR and payroll policies" } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(screen.getByRole("button", { name: /^Uses: HR and payroll policies/ })).toHaveFocus();
    fireEvent.click(screen.getByRole("button", { name: "Save my changes" }));
    expect(onAnswer).toHaveBeenCalledWith({ ...ORIGINAL, ST4: "HR and payroll policies" });
  });

  it("items with options are edited by picking one; Escape cancels a text edit", () => {
    const onAnswer = vi.fn();
    render(<ConfirmCard spec={spec} busy={false} onAnswer={onAnswer} />);
    fireEvent.click(screen.getByRole("button", { name: /^What it does/ }));
    const input = screen.getByRole("textbox", { name: "What it does" });
    fireEvent.change(input, { target: { value: "Something else" } });
    // The primary button waits until the edit is closed.
    expect(screen.getByRole("button", { name: "Yes, that's right" })).toBeDisabled();
    fireEvent.keyDown(input, { key: "Escape" });
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /^Users: All employees/ }));
    fireEvent.click(screen.getByRole("button", { name: "My team" }));
    fireEvent.click(screen.getByRole("button", { name: "Save my changes" }));
    expect(onAnswer).toHaveBeenCalledWith({ ...ORIGINAL, US1: "My team" });
  });

  it("a multi item opens a multi-select chip group plus Save and sends the list of values", () => {
    const onAnswer = vi.fn();
    const multi: ConfirmCardSpec = {
      ...spec,
      question_ids: ["DS1"],
      items: [
        {
          question_id: "DS1",
          label: "Where the data lives",
          value: "SharePoint, CRM",
          raw: ["sharepoint", "crm"],
          multi: true,
          options: [
            { value: "sharepoint", label: "SharePoint" },
            { value: "crm", label: "CRM" },
            { value: "drive", label: "Shared drive" },
          ],
        },
      ],
    };
    render(<ConfirmCard spec={multi} busy={false} onAnswer={onAnswer} />);
    fireEvent.click(screen.getByRole("button", { name: /^Where the data lives/ }));
    // Starts from the stored list; ticking one more keeps the rest (no single-value replace).
    expect(screen.getByRole("checkbox", { name: "SharePoint" })).toHaveAttribute("aria-checked", "true");
    expect(screen.getByRole("checkbox", { name: "CRM" })).toHaveAttribute("aria-checked", "true");
    fireEvent.click(screen.getByRole("checkbox", { name: "Shared drive" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "SharePoint" }));
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(screen.getByRole("button", { name: /^Where the data lives: CRM, Shared drive/ })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Save my changes" }));
    const sent = onAnswer.mock.calls[0][0];
    expect(sent).toEqual({ DS1: ["crm", "drive"] });
    // The transcript line shows labels, not codes.
    expect(answerText(multi, sent)).toBe("Fixed: Where the data lives → CRM, Shared drive");
  });

  it("re-picking exactly the stored list counts as no change", () => {
    const onAnswer = vi.fn();
    const multi: ConfirmCardSpec = {
      ...spec,
      question_ids: ["DS1"],
      items: [
        {
          question_id: "DS1",
          label: "Where the data lives",
          value: "SharePoint",
          raw: ["sharepoint"],
          multi: true,
          options: [
            { value: "sharepoint", label: "SharePoint" },
            { value: "crm", label: "CRM" },
          ],
        },
      ],
    };
    render(<ConfirmCard spec={multi} busy={false} onAnswer={onAnswer} />);
    fireEvent.click(screen.getByRole("button", { name: /^Where the data lives/ }));
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    fireEvent.click(screen.getByRole("button", { name: "Yes, that's right" }));
    expect(onAnswer).toHaveBeenCalledWith({ DS1: "SharePoint" });
  });

  it("the transcript line for a changed single-option item uses the label, not the code", () => {
    const coded: ConfirmCardSpec = {
      ...spec,
      items: [
        {
          question_id: "ST5",
          label: "AI tool",
          value: "Copilot",
          options: [
            { value: "copilot", label: "Copilot" },
            { value: "crm", label: "CRM" },
          ],
        },
      ],
    };
    expect(answerText(coded, { ST5: "crm" })).toBe("Fixed: AI tool → CRM");
  });

  it("answered: read-only list, edited values marked", () => {
    render(
      <ConfirmCard spec={spec} busy={false} onAnswer={() => {}} answered={{ ...ORIGINAL, US1: "My team" }} />,
    );
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
    expect(screen.getByText("My team")).toBeInTheDocument();
    expect(screen.getByText("(changed)")).toBeInTheDocument();
    expect(screen.getByTestId("interview-card").textContent).not.toMatch(/BP2|ST4|US1/);
  });
});
