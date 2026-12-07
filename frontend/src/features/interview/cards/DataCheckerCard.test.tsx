import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { DataCheckerCard } from "./DataCheckerCard";
import { LIGHT_TEXT } from "./dataChecker";
import type { DataCheckerCardSpec } from "../types";
import { cardOptions } from "../cardAnswers";
import { CLASSIFICATION_PROMPT, DEFAULT_DATA_ITEMS } from "./labels";

/** As the server sends it (CONTRACT 5.1): items carry question_id/fields; the server's own "none" item is last. */
const serverItems: DataCheckerCardSpec["items"] = [
  ...DEFAULT_DATA_ITEMS,
  { value: "none", label: "None of these", icon: "check", sensitive: false, question_id: null, fields: {} },
];

const spec: DataCheckerCardSpec = {
  card_id: "c-sn1",
  type: "data_checker",
  title: "What does the information include?",
  why: "This tells me who needs to approve it.",
  question_ids: ["SN1", "SN2", "SN3", "SN5"],
  allow_unsure: true,
  allow_skip: true,
  items: serverItems,
};

const withSn4: DataCheckerCardSpec = {
  ...spec,
  question_ids: [...spec.question_ids, "SN4"],
  classification: [
    { value: "public", label: "Public: fine for anyone" },
    { value: "internal", label: "Internal: fine inside the company" },
  ],
};

const light = () => screen.getByRole("status");
const confirm = () => screen.getByRole("button", { name: "Confirm" });

describe("DataCheckerCard", () => {
  it("sends only the ticked item values as _items; personal data turns the light red", () => {
    const onAnswer = vi.fn();
    render(<DataCheckerCard spec={spec} busy={false} onAnswer={onAnswer} />);
    expect(confirm()).toBeDisabled();
    fireEvent.click(screen.getByRole("checkbox", { name: "Salaries" }));
    expect(light()).toHaveAttribute("data-light", "red");
    expect(light()).toHaveTextContent(LIGHT_TEXT.red);
    fireEvent.click(screen.getByRole("checkbox", { name: "Names" }));
    fireEvent.click(confirm());
    expect(onAnswer).toHaveBeenCalledWith({ _items: ["salaries", "names"] });
  });

  it("sensitive items that are not personal (SN2/SN3/SN5) are amber; nothing is mapped on the client", () => {
    const onAnswer = vi.fn();
    render(<DataCheckerCard spec={spec} busy={false} onAnswer={onAnswer} />);
    fireEvent.click(screen.getByRole("checkbox", { name: "Source code or company know-how" }));
    expect(light()).toHaveAttribute("data-light", "amber");
    expect(light()).toHaveTextContent(LIGHT_TEXT.amber);
    fireEvent.click(screen.getByRole("checkbox", { name: "Customer information under a contract" }));
    expect(light()).toHaveAttribute("data-light", "amber");
    fireEvent.click(confirm());
    expect(onAnswer).toHaveBeenCalledWith({ _items: ["source_code", "customer_contracts"] });
  });

  it("shows the server's 'None of these' once (no duplicate tile); it clears the others and sends ['none']", () => {
    const onAnswer = vi.fn();
    render(<DataCheckerCard spec={spec} busy={false} onAnswer={onAnswer} />);
    expect(screen.getAllByRole("checkbox", { name: "None of these" })).toHaveLength(1);
    fireEvent.click(screen.getByRole("checkbox", { name: "Health details" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "None of these" }));
    expect(screen.getByRole("checkbox", { name: "Health details" })).toHaveAttribute("aria-checked", "false");
    expect(light()).toHaveAttribute("data-light", "green");
    expect(light()).toHaveTextContent(LIGHT_TEXT.green);
    // Ticking something again clears "None of these".
    fireEvent.click(screen.getByRole("checkbox", { name: "Names" }));
    expect(screen.getByRole("checkbox", { name: "None of these" })).toHaveAttribute("aria-checked", "false");
    fireEvent.click(screen.getByRole("checkbox", { name: "None of these" }));
    fireEvent.click(confirm());
    expect(onAnswer).toHaveBeenCalledWith({ _items: ["none"] });
  });

  it("adds a local 'None of these' only when the server sent none; cardOptions agrees", () => {
    const bare = { ...spec, items: DEFAULT_DATA_ITEMS };
    render(<DataCheckerCard spec={bare} busy={false} onAnswer={() => {}} />);
    expect(screen.getAllByRole("checkbox", { name: "None of these" })).toHaveLength(1);
    expect(cardOptions(bare).filter((o) => o.value === "none")).toHaveLength(1);
    expect(cardOptions(spec).filter((o) => o.value === "none")).toHaveLength(1);
  });

  it("with SN4 on the card: Confirm waits for the classification, which is sent as SN4", () => {
    const onAnswer = vi.fn();
    render(<DataCheckerCard spec={withSn4} busy={false} onAnswer={onAnswer} />);
    const group = screen.getByRole("radiogroup", { name: CLASSIFICATION_PROMPT });
    expect(group).toBeInTheDocument();
    fireEvent.click(screen.getByRole("checkbox", { name: "Names" }));
    expect(confirm()).toBeDisabled();
    fireEvent.click(screen.getByRole("radio", { name: "Internal: fine inside the company" }));
    expect(confirm()).toBeEnabled();
    fireEvent.click(confirm());
    expect(onAnswer).toHaveBeenCalledWith({ _items: ["names"], SN4: "internal" });
  });

  it("the classification row's 'Not sure' sends SN4 __unsure__", () => {
    const onAnswer = vi.fn();
    render(<DataCheckerCard spec={withSn4} busy={false} onAnswer={onAnswer} />);
    fireEvent.click(screen.getByRole("checkbox", { name: "None of these" }));
    fireEvent.click(screen.getByRole("radio", { name: "Not sure" }));
    fireEvent.click(confirm());
    expect(onAnswer).toHaveBeenCalledWith({ _items: ["none"], SN4: "__unsure__" });
  });

  it("card-level Not sure and Skip send the markers for every question id", () => {
    const onAnswer = vi.fn();
    render(<DataCheckerCard spec={withSn4} busy={false} onAnswer={onAnswer} />);
    fireEvent.click(screen.getByRole("button", { name: "Not sure" }));
    fireEvent.click(screen.getByRole("button", { name: "Skip" }));
    const marks = (m: string) => Object.fromEntries(withSn4.question_ids.map((q) => [q, m]));
    expect(onAnswer.mock.calls).toEqual([[marks("__unsure__")], [marks("__skip__")]]);
  });

  it("answered: read-only chips, the light and the classification, with no question ids", () => {
    render(
      <DataCheckerCard
        spec={withSn4}
        busy={false}
        onAnswer={() => {}}
        answered={{ _items: ["salaries"], SN4: "internal" }}
      />,
    );
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
    expect(screen.getByText("Salaries")).toBeInTheDocument();
    expect(screen.getByText("Internal: fine inside the company")).toBeInTheDocument();
    expect(screen.getByTestId("light")).toHaveAttribute("data-light", "red");
    expect(screen.getByTestId("interview-card").textContent).not.toMatch(/SN\d|M1\.\d|_items/);
  });

  it("'Something else sensitive' opens a text box; Confirm waits for it and sends it as _items_other", () => {
    const onAnswer = vi.fn();
    const other = {
      value: "other",
      label: "Something else sensitive",
      icon: "lightbulb",
      sensitive: true,
      question_id: null,
      fields: {},
    };
    render(
      <DataCheckerCard
        spec={{ ...spec, items: [...DEFAULT_DATA_ITEMS, other, serverItems.at(-1)!] }}
        busy={false}
        onAnswer={onAnswer}
      />,
    );
    fireEvent.click(screen.getByRole("checkbox", { name: "Something else sensitive" }));
    expect(light()).toHaveAttribute("data-light", "amber");
    expect(confirm()).toBeDisabled();
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "Exam grades" } });
    fireEvent.click(confirm());
    expect(onAnswer).toHaveBeenCalledWith({ _items: ["other"], _items_other: "Exam grades" });
  });
});
