import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { RoiCalculatorCard } from "./RoiCalculatorCard";
import type { RoiCalculatorCardSpec } from "../types";

const spec: RoiCalculatorCardSpec = {
  card_id: "c-roi",
  type: "roi_calculator",
  title: "Time and value",
  question_ids: ["US2", "VL2", "VL4", "VL5", "VL1"],
  allow_unsure: true,
  allow_skip: true,
  defaults: { people: 5, hours_per_week: 1, share_saved: 1 },
  hourly_cost: 50,
  working_weeks: 46,
  value_chips: ["quality", "risk", "revenue", "customer_experience"],
};

const marks = (m: string) => Object.fromEntries(spec.question_ids.map((q) => [q, m]));

describe("RoiCalculatorCard", () => {
  it("shows 5 × 1 h × 100% × 46 weeks = 230 h and the value from hourly_cost, labelled as an estimate", () => {
    render(<RoiCalculatorCard spec={spec} busy={false} onAnswer={() => {}} />);
    expect(screen.getByTestId("roi-hours")).toHaveTextContent("230");
    expect(screen.getByTestId("roi-value")).toHaveTextContent("11,500");
    expect(screen.getByTestId("roi-figures")).toHaveTextContent(/Estimate/);
  });

  it("updates live as the sliders move, with aria-valuetext on each slider", () => {
    render(<RoiCalculatorCard spec={spec} busy={false} onAnswer={() => {}} />);
    const hours = screen.getByLabelText("Hours per week, each");
    fireEvent.change(hours, { target: { value: "2" } });
    expect(hours).toHaveAttribute("aria-valuetext", "2 hours per week");
    expect(screen.getByTestId("roi-hours")).toHaveTextContent("460");
    expect(screen.getByTestId("roi-value")).toHaveTextContent("23,000");

    const share = screen.getByLabelText("Share of that time saved");
    fireEvent.change(share, { target: { value: "50" } });
    expect(share).toHaveAttribute("aria-valuetext", "50 percent");
    expect(screen.getByTestId("roi-hours")).toHaveTextContent("230");

    expect(screen.getByLabelText("People affected")).toHaveAttribute("aria-valuetext", "5 people");
  });

  it("sends US2, VL2, VL3 (share 0..1), VL4, VL5, and VL1 as text (chip labels joined)", () => {
    const onAnswer = vi.fn();
    render(<RoiCalculatorCard spec={spec} busy={false} onAnswer={onAnswer} />);
    fireEvent.click(screen.getByRole("checkbox", { name: "Better quality" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Lower risk" }));
    fireEvent.click(screen.getByRole("radio", { name: "High" }));
    fireEvent.change(screen.getByLabelText("Share of that time saved"), { target: { value: "60" } });
    fireEvent.click(screen.getByRole("button", { name: "Use these numbers" }));
    expect(onAnswer).toHaveBeenCalledWith({
      US2: 5,
      VL2: 1,
      VL3: 0.6,
      VL4: 6900,
      VL5: "high",
      VL1: "Better quality, Lower risk",
    });
  });

  it("leaves VL1 out when no chip was picked", () => {
    const onAnswer = vi.fn();
    render(<RoiCalculatorCard spec={spec} busy={false} onAnswer={onAnswer} />);
    fireEvent.click(screen.getByRole("button", { name: "Use these numbers" }));
    expect(onAnswer).toHaveBeenCalledWith({ US2: 5, VL2: 1, VL3: 1, VL4: 11500, VL5: "medium" });
  });

  it("prefers hourly_cost_by_role[role] over hourly_cost", () => {
    const onAnswer = vi.fn();
    const byRole = { ...spec, hourly_cost_by_role: { default: 50, engineer: 100 }, role: "engineer" };
    render(<RoiCalculatorCard spec={byRole} busy={false} onAnswer={onAnswer} />);
    expect(screen.getByTestId("roi-value")).toHaveTextContent("23,000");
    fireEvent.click(screen.getByRole("button", { name: "Use these numbers" }));
    expect(onAnswer.mock.calls[0][0]).toMatchObject({ VL4: 23000 });
  });

  it("people slider uses log-ish steps up to 500", () => {
    const onAnswer = vi.fn();
    render(<RoiCalculatorCard spec={spec} busy={false} onAnswer={onAnswer} />);
    const people = screen.getByLabelText("People affected") as HTMLInputElement;
    fireEvent.change(people, { target: { value: people.max } });
    expect(people).toHaveAttribute("aria-valuetext", "500 people");
    fireEvent.click(screen.getByRole("button", { name: "Use these numbers" }));
    expect(onAnswer.mock.calls[0][0]).toMatchObject({ US2: 500, VL4: 500 * 46 * 50 });
  });

  it("Not sure and Skip cover every question id; answered is read-only", () => {
    const onAnswer = vi.fn();
    const { rerender } = render(<RoiCalculatorCard spec={spec} busy={false} onAnswer={onAnswer} />);
    fireEvent.click(screen.getByRole("button", { name: "Not sure" }));
    fireEvent.click(screen.getByRole("button", { name: "Skip" }));
    expect(onAnswer.mock.calls).toEqual([[marks("__unsure__")], [marks("__skip__")]]);

    rerender(
      <RoiCalculatorCard
        spec={spec}
        busy={false}
        onAnswer={onAnswer}
        answered={{ US2: 5, VL2: 1, VL3: 1, VL4: 11500, VL5: "high", VL1: "Better quality" }}
      />,
    );
    expect(screen.queryByRole("slider")).not.toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
    expect(screen.getByTestId("card-answered")).toHaveTextContent(
      "5 people · 1 h a week each · 230 hours a year · ≈ 11,500 a year (estimate, high confidence)",
    );
    expect(screen.getByText("Better quality")).toBeInTheDocument();
    expect(screen.getByTestId("interview-card").textContent).not.toMatch(/US2|VL\d/);
  });
});
