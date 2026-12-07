import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { SystemPickerCard } from "./SystemPickerCard";
import type { SystemPickerCardSpec } from "../types";

const spec: SystemPickerCardSpec = {
  card_id: "c-ds1",
  type: "system_picker",
  title: "Where does this information live?",
  question_ids: ["DS1"],
  allow_unsure: true,
  allow_skip: true,
  systems: [
    { value: "sharepoint", label: "SharePoint", category: "Documents" },
    { value: "drive", label: "Shared drive", category: "Documents" },
    { value: "salesforce", label: "Salesforce", category: "CRM" },
  ],
};

describe("SystemPickerCard", () => {
  it("groups systems by category", () => {
    render(<SystemPickerCard spec={spec} busy={false} onAnswer={() => {}} />);
    const docs = screen.getByRole("region", { name: "Documents" });
    expect(within(docs).getAllByRole("checkbox")).toHaveLength(2);
    expect(within(screen.getByRole("region", { name: "CRM" })).getAllByRole("checkbox")).toHaveLength(1);
  });

  it("selecting SharePoint read-only sends DS1 and DS1_access", () => {
    const onAnswer = vi.fn();
    render(<SystemPickerCard spec={spec} busy={false} onAnswer={onAnswer} />);
    expect(screen.queryByRole("radiogroup")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("checkbox", { name: "SharePoint" }));
    // The toggle appears on the selected tile, defaulting to "Only look".
    expect(screen.getByRole("radio", { name: "Only look" })).toHaveAttribute("aria-checked", "true");
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    expect(onAnswer).toHaveBeenCalledWith({ DS1: ["sharepoint"], DS1_access: { sharepoint: "read" } });
  });

  it("in step 1 (ask_access: false) there is no 'Only look / Also change' and only the systems are sent", () => {
    const onAnswer = vi.fn();
    render(<SystemPickerCard spec={{ ...spec, ask_access: false }} busy={false} onAnswer={onAnswer} />);
    fireEvent.click(screen.getByRole("checkbox", { name: "SharePoint" }));
    expect(screen.queryByRole("radiogroup")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    expect(onAnswer).toHaveBeenCalledWith({ DS1: ["sharepoint"] });
  });

  it("changing an answer: the systems picked before start ticked", () => {
    const onAnswer = vi.fn();
    render(<SystemPickerCard spec={{ ...spec, current: { DS1: ["sharepoint", "gone"] } }} busy={false} onAnswer={onAnswer} />);
    expect(screen.getByRole("checkbox", { name: "SharePoint" })).toBeChecked();
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    expect(onAnswer).toHaveBeenCalledWith({ DS1: ["sharepoint"], DS1_access: { sharepoint: "read" } });
  });

  it("'Also change' sends write; unticking removes the system", () => {
    const onAnswer = vi.fn();
    render(<SystemPickerCard spec={spec} busy={false} onAnswer={onAnswer} />);
    fireEvent.click(screen.getByRole("checkbox", { name: "SharePoint" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Salesforce" }));
    const sf = screen.getByRole("radiogroup", { name: /Salesforce/ });
    fireEvent.click(within(sf).getByRole("radio", { name: "Also change" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "SharePoint" }));
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    expect(onAnswer).toHaveBeenCalledWith({ DS1: ["salesforce"], DS1_access: { salesforce: "write" } });
  });

  it("answers under CP3 when the card carries CP3 instead of DS1, and never sends other ids", () => {
    const onAnswer = vi.fn();
    const cp3 = { ...spec, question_ids: ["M5.1", "CP3"] };
    render(<SystemPickerCard spec={cp3} busy={false} onAnswer={onAnswer} />);
    fireEvent.click(screen.getByRole("checkbox", { name: "Salesforce" }));
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    expect(onAnswer).toHaveBeenCalledWith({ CP3: ["salesforce"], CP3_access: { salesforce: "read" } });
  });

  it("prefers DS1 when it is not the first id on the card", () => {
    const onAnswer = vi.fn();
    render(<SystemPickerCard spec={{ ...spec, question_ids: ["DS2", "DS1"] }} busy={false} onAnswer={onAnswer} />);
    fireEvent.click(screen.getByRole("checkbox", { name: "SharePoint" }));
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    expect(onAnswer).toHaveBeenCalledWith({ DS1: ["sharepoint"], DS1_access: { sharepoint: "read" } });
  });

  it("Skip sends __skip__; answered shows the systems read-only", () => {
    const onAnswer = vi.fn();
    const { rerender } = render(<SystemPickerCard spec={spec} busy={false} onAnswer={onAnswer} />);
    fireEvent.click(screen.getByRole("button", { name: "Skip" }));
    expect(onAnswer).toHaveBeenCalledWith({ DS1: "__skip__" });
    rerender(
      <SystemPickerCard
        spec={spec}
        busy={false}
        onAnswer={onAnswer}
        answered={{ DS1: ["sharepoint"], DS1_access: { sharepoint: "write" } }}
      />,
    );
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
    expect(screen.getByText("SharePoint · also change")).toBeInTheDocument();
  });
});
