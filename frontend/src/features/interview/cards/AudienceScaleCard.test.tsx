import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { AudienceScaleCard } from "./AudienceScaleCard";
import type { AudienceScaleCardSpec } from "../types";

const spec: AudienceScaleCardSpec = {
  card_id: "c-aud",
  type: "audience_scale",
  title: "Who would use it?",
  question_ids: ["US3", "ST6"],
  allow_unsure: true,
  allow_skip: true,
  steps: ["me", "team", "department", "multi_department", "company", "customers"],
};

describe("AudienceScaleCard", () => {
  it("is a 6-step slider with plain aria-valuetext, and sends the step for US3 and ST6", () => {
    const onAnswer = vi.fn();
    render(<AudienceScaleCard spec={spec} busy={false} onAnswer={onAnswer} />);
    const slider = screen.getByRole("slider");
    expect(slider).toHaveAttribute("max", "5");
    expect(slider).toHaveAttribute("aria-valuetext", "Just me");
    fireEvent.change(slider, { target: { value: "3" } });
    expect(slider).toHaveAttribute("aria-valuetext", "Several departments");
    fireEvent.change(slider, { target: { value: "4" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    expect(onAnswer).toHaveBeenCalledWith({ US3: "company", ST6: "company" });
  });

  it("Skip covers both questions; answered is read-only", () => {
    const onAnswer = vi.fn();
    const { rerender } = render(<AudienceScaleCard spec={spec} busy={false} onAnswer={onAnswer} />);
    fireEvent.click(screen.getByRole("button", { name: "Skip" }));
    expect(onAnswer).toHaveBeenCalledWith({ US3: "__skip__", ST6: "__skip__" });
    rerender(
      <AudienceScaleCard
        spec={spec}
        busy={false}
        onAnswer={onAnswer}
        answered={{ US3: "customers", ST6: "customers" }}
      />,
    );
    expect(screen.queryByRole("slider")).not.toBeInTheDocument();
    expect(screen.getByTestId("card-answered")).toHaveTextContent("Customers");
  });
});
