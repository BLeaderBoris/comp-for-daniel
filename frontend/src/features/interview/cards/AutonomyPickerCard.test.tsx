import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { AutonomyPickerCard } from "./AutonomyPickerCard";
import type { AutonomyPickerCardSpec } from "../types";
import { OVERSIGHT_PROMPT } from "../cardAnswers";

const spec: AutonomyPickerCardSpec = {
  card_id: "c-au1",
  type: "autonomy_picker",
  title: "How much should it do on its own?",
  question_ids: ["AU1"],
  allow_unsure: true,
  allow_skip: true,
  levels: ["inform", "suggest", "decide", "act"],
};

describe("AutonomyPickerCard", () => {
  it("shows four picture cards in plain words; a tap sends {AU1: level}", () => {
    const onAnswer = vi.fn();
    render(<AutonomyPickerCard spec={spec} busy={false} onAnswer={onAnswer} />);
    for (const name of ["Shows information", "Suggests, I decide", "Decides itself", "Acts in systems"])
      expect(screen.getByRole("button", { name: new RegExp(name) })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Suggests, I decide/ }));
    expect(onAnswer).toHaveBeenCalledWith({ AU1: "suggest" });
  });

  it("always answers AU1, even when another id comes first", () => {
    const onAnswer = vi.fn();
    render(<AutonomyPickerCard spec={{ ...spec, question_ids: ["M8.1", "AU1"] }} busy={false} onAnswer={onAnswer} />);
    fireEvent.click(screen.getByRole("button", { name: /Acts in systems/ }));
    expect(onAnswer).toHaveBeenCalledWith({ AU1: "act" });
  });

  it("uses the server's labels when present", () => {
    render(
      <AutonomyPickerCard
        spec={{ ...spec, labels: { inform: "Only shows answers" } }}
        busy={false}
        onAnswer={() => {}}
      />,
    );
    expect(screen.getByRole("button", { name: /Only shows answers/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Suggests, I decide/ })).toBeInTheDocument();
  });

  it("with AU2: a tap selects, the oversight row is required, and Confirm sends AU1 + AU2", () => {
    const onAnswer = vi.fn();
    const withAu2 = { ...spec, question_ids: ["AU1", "AU2"], oversight_question: "AU2" };
    const { rerender } = render(<AutonomyPickerCard spec={withAu2} busy={false} onAnswer={onAnswer} />);
    fireEvent.click(screen.getByRole("button", { name: /Decides itself/ }));
    expect(onAnswer).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: /Decides itself/ })).toHaveAttribute("aria-pressed", "true");
    const confirm = screen.getByRole("button", { name: "Confirm" });
    expect(confirm).toBeDisabled();
    const row = screen.getByRole("radiogroup", { name: OVERSIGHT_PROMPT });
    expect(row).toBeInTheDocument();
    fireEvent.click(screen.getByRole("radio", { name: "Yes" }));
    fireEvent.click(confirm);
    expect(onAnswer).toHaveBeenCalledWith({ AU1: "decide", AU2: "yes" });

    rerender(<AutonomyPickerCard spec={withAu2} busy={false} onAnswer={onAnswer} answered={{ AU1: "decide", AU2: "yes" }} />);
    expect(screen.getByTestId("card-answered")).toHaveTextContent("Decides itself · a person checks its work");
  });

  it("with AU2 in question_ids only, the row still shows; 'Not sure' sends AU2 __unsure__", () => {
    const onAnswer = vi.fn();
    render(<AutonomyPickerCard spec={{ ...spec, question_ids: ["AU1", "AU2"] }} busy={false} onAnswer={onAnswer} />);
    fireEvent.click(screen.getByRole("button", { name: /Shows information/ }));
    fireEvent.click(screen.getByRole("radio", { name: "Not sure" }));
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    expect(onAnswer).toHaveBeenCalledWith({ AU1: "inform", AU2: "__unsure__" });
  });

  it("Not sure sends __unsure__; answered is read-only", () => {
    const onAnswer = vi.fn();
    const { rerender } = render(<AutonomyPickerCard spec={spec} busy={false} onAnswer={onAnswer} />);
    fireEvent.click(screen.getByRole("button", { name: "Not sure" }));
    expect(onAnswer).toHaveBeenCalledWith({ AU1: "__unsure__" });
    rerender(<AutonomyPickerCard spec={spec} busy={false} onAnswer={onAnswer} answered={{ AU1: "act" }} />);
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
    expect(screen.getByTestId("card-answered")).toHaveTextContent("Acts in systems");
  });

  it("'Something else' opens a text box; Send answers {AU1: other, AU1_other: what they typed}", () => {
    const onAnswer = vi.fn();
    render(<AutonomyPickerCard spec={spec} busy={false} onAnswer={onAnswer} />);
    fireEvent.click(screen.getByRole("button", { name: /Something else/ }));
    expect(onAnswer).not.toHaveBeenCalled();
    const send = screen.getByRole("button", { name: "Send" });
    expect(send).toBeDisabled();
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "  Drafts, then waits for me  " } });
    fireEvent.click(send);
    expect(onAnswer).toHaveBeenCalledWith({ AU1: "other", AU1_other: "Drafts, then waits for me" });
  });

  it("with AU2: 'Something else' needs its text before Confirm", () => {
    const onAnswer = vi.fn();
    render(
      <AutonomyPickerCard
        spec={{ ...spec, question_ids: ["AU1", "AU2"], oversight_question: "AU2" }}
        busy={false}
        onAnswer={onAnswer}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: /Something else/ }));
    fireEvent.click(screen.getByRole("radio", { name: "Yes" }));
    expect(screen.getByRole("button", { name: "Confirm" })).toBeDisabled();
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "Depends on the case" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    expect(onAnswer).toHaveBeenCalledWith({ AU1: "other", AU2: "yes", AU1_other: "Depends on the case" });
  });

  it("answered 'Something else' shows what was typed", () => {
    render(
      <AutonomyPickerCard
        spec={spec}
        busy={false}
        onAnswer={() => {}}
        answered={{ AU1: "other", AU1_other: "Drafts, then waits for me" }}
      />,
    );
    expect(screen.getByTestId("card-answered")).toHaveTextContent("Drafts, then waits for me");
  });
});
