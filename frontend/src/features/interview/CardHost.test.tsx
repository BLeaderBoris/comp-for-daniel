import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { CardHost } from "./CardHost";
import { getCard, registerCard } from "./cardRegistry";
import type { CardSpec } from "./types";

const choice: CardSpec = {
  card_id: "c1",
  type: "choice",
  title: "Which AI tool?",
  question_ids: ["ST5"],
  allow_unsure: true,
  allow_skip: true,
  multi: false,
  options: [
    { value: "copilot", label: "Microsoft Copilot" },
    { value: "chatgpt", label: "ChatGPT" },
  ],
};

/** A type nobody registered, so CardHost must use the GenericCard fallback. */
const unknown = {
  ...choice,
  card_id: "c0",
  type: "unknown_card",
  title: "Something new?",
} as unknown as CardSpec;

describe("CardHost", () => {
  it("falls back to the generic card for an unregistered type: Not sure and Skip send CONTRACT 5 answers", () => {
    const onAnswer = vi.fn();
    render(<CardHost spec={unknown} busy={false} onAnswer={onAnswer} />);
    // GenericCard, not a registered card: no CardFrame test id attributes for a card type.
    expect(screen.getByTestId("interview-card")).not.toHaveAttribute("data-card-type");
    expect(screen.getByText("Something new?")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Not sure" }));
    fireEvent.click(screen.getByRole("button", { name: "Skip" }));
    expect(onAnswer.mock.calls).toEqual([[{ ST5: "__unsure__" }], [{ ST5: "__skip__" }]]);
  });

  it("renders the registered ChoiceCard for choice", () => {
    const onAnswer = vi.fn();
    render(<CardHost spec={choice} busy={false} onAnswer={onAnswer} />);
    expect(screen.getByTestId("interview-card")).toHaveAttribute("data-card-type", "choice");
    fireEvent.click(screen.getByRole("button", { name: "Microsoft Copilot" }));
    expect(onAnswer).toHaveBeenCalledWith({ ST5: "copilot" });
  });

  it("disables the buttons while busy and shows the answer read-only once answered", () => {
    const { rerender } = render(<CardHost spec={choice} busy onAnswer={() => {}} />);
    expect(screen.getByRole("button", { name: "Skip" })).toBeDisabled();
    rerender(<CardHost spec={choice} busy={false} answered={{ ST5: "chatgpt" }} onAnswer={() => {}} />);
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
    expect(screen.getByText("ChatGPT")).toBeInTheDocument();
  });

  it("uses a registered card component instead of the fallback (and restores the real one)", () => {
    const original = getCard("autonomy_picker");
    registerCard("autonomy_picker", ({ spec }) => <div>custom {spec.levels.length}</div>);
    try {
      render(
        <CardHost
          spec={{
            card_id: "c2",
            type: "autonomy_picker",
            title: "How much should it do?",
            question_ids: ["AU1"],
            allow_unsure: true,
            allow_skip: true,
            levels: ["inform", "suggest", "decide", "act"],
          }}
          busy={false}
          onAnswer={() => {}}
        />,
      );
      expect(screen.getByText("custom 4")).toBeInTheDocument();
    } finally {
      if (original) registerCard("autonomy_picker", original);
    }
  });
});
