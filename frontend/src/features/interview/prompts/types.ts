/* Ready-to-paste Copilot prompts: written right after the idea is classified as a Copilot agent (no deep dive).
 * Shape from the backend contract: `copilot_prompts` on the employee TurnResponse and on the review detail. */

export type CopilotPrompt = {
  id: string;
  /** Localized (en / he). */
  title: string;
  /** Where to paste it, localized. */
  where: string;
  /** In the initiative's language. */
  text: string;
};

export type CopilotPrompts = {
  status: "pending" | "done" | "failed" | "unavailable";
  at: string | null;
  error: string | null;
  /** e.g. "Agent Builder (declarative agent)" / "Copilot Studio agent". */
  option: { key: string; label: string };
  items: CopilotPrompt[];
  /** One or two "open the tool / how-to" links. */
  links: { label: string; url: string }[];
};

/** While the prompts are being written, the page checks back this often. */
export const PROMPTS_POLL_MS = 5_000;
