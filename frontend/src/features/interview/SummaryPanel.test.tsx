import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { SummaryPanel } from "./SummaryPanel";
import type { SummarySection } from "./types";

const summary: SummarySection[] = [
  {
    title: "Data",
    items: [
      { question_id: "DS1", label: "Where the documents live", value: "SharePoint", status: "confirmed" },
      {
        question_id: "SN1",
        label: "Personal details",
        value: "Not sure yet",
        status: "routed",
        owner: "the SharePoint site owner",
      },
      { question_id: "SN4", label: "Classification", value: "Not sure yet", status: "unsure" },
    ],
  },
];

describe("SummaryPanel", () => {
  it("shows 'we'll ask {owner}' from the owner field, and the value as the server sends it", () => {
    render(<SummaryPanel summary={summary} />);
    expect(screen.getByText("we'll ask the SharePoint site owner")).toBeInTheDocument();
    expect(screen.getAllByText("Not sure yet")).toHaveLength(2);
    expect(screen.queryByText(/we'll ask Not sure yet/)).not.toBeInTheDocument();
  });

  it("an open row without an owner has no 'we'll ask' chip", () => {
    render(<SummaryPanel summary={[{ title: "Data", items: [summary[0].items[2]] }]} />);
    expect(screen.queryByText(/we'll ask/)).not.toBeInTheDocument();
    expect(screen.getByText("Not sure yet")).toBeInTheDocument();
  });

  it("while the request is open, clicking an answer asks to change that question", () => {
    const onEdit = vi.fn();
    render(<SummaryPanel summary={summary} onEdit={onEdit} />);
    fireEvent.click(screen.getByRole("button", { name: "Change: Where the documents live" }));
    expect(onEdit).toHaveBeenCalledWith("DS1");
  });

  it("answers are plain text without onEdit (after submitting), and disabled during a turn", () => {
    const { rerender } = render(<SummaryPanel summary={summary} />);
    expect(screen.queryByRole("button", { name: /Change:/ })).not.toBeInTheDocument();
    rerender(<SummaryPanel summary={summary} onEdit={() => {}} editDisabled />);
    expect(screen.getByRole("button", { name: "Change: Where the documents live" })).toBeDisabled();
  });
});
