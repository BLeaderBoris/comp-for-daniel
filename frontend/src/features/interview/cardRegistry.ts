import type { ComponentType } from "react";
import type { CardAnswers, CardSpec, CardType } from "./types";

/** Props every card component receives from CardHost. */
export type CardProps<T extends CardSpec = CardSpec> = {
  spec: T;
  /** Send the answers (CONTRACT 5 shape). Called once; the card becomes read-only afterwards. */
  onAnswer: (answers: CardAnswers) => void;
  /** A call is in flight: disable the controls. */
  busy: boolean;
  /** Set when rendering an already-answered card in the transcript (read-only). */
  answered?: CardAnswers;
};

// eslint-disable-next-line @typescript-eslint/no-explicit-any
const registry = new Map<CardType, ComponentType<CardProps<any>>>();

/** Session 07: `registerCard("choice", ChoiceCard)` from `cards/index.ts`. Last registration wins. */
export function registerCard<T extends CardType>(
  type: T,
  Component: ComponentType<CardProps<Extract<CardSpec, { type: T }>>>,
) {
  registry.set(type, Component);
}

export const getCard = (type: CardType) => registry.get(type);
