"use client";
import type { ComponentType } from "react";
import type { ModelConfig } from "../model.config";
import type { Part } from "../state";
import { useModelConfig } from "../config-context";
import { ArtifactPart } from "./ArtifactPart";
import { ErrorPart } from "./ErrorPart";
import { ImagePart } from "./ImagePart";
import { LinksPart } from "./LinksPart";
import { StatusPart } from "./StatusPart";
import { TablePart } from "./TablePart";
import { TextPart } from "./TextPart";
import { ToolPart } from "./ToolPart";
import { QuestionPart } from "./QuestionPart";

/**
 * THE detection map: part kind -> component, and which config feature switches it on.
 * New event type? Add it to protocol.ts + state.ts, build a component, register it here.
 */
type Entry = { feature: keyof ModelConfig["features"] | null; Component: ComponentType<{ part: never; live: boolean; onQuestionAnswer?: (questionId: string, answer: string) => void }> };
const registry: Record<Part["kind"], Entry> = {
  text: { feature: null, Component: TextPart as Entry["Component"] },
  question: { feature: null, Component: QuestionPart as Entry["Component"] },
  status: { feature: "status", Component: StatusPart as Entry["Component"] },
  tool: { feature: "toolCalls", Component: ToolPart as Entry["Component"] },
  table: { feature: "tables", Component: TablePart as Entry["Component"] },
  image: { feature: "images", Component: ImagePart as Entry["Component"] },
  links: { feature: "links", Component: LinksPart as Entry["Component"] },
  artifact: { feature: "artifacts", Component: ArtifactPart as Entry["Component"] },
  error: { feature: "errors", Component: ErrorPart as Entry["Component"] },
};

export function PartView({ part, live, onQuestionAnswer }: { part: Part; live: boolean; onQuestionAnswer?: (questionId: string, answer: string) => void }) {
  const { config } = useModelConfig();
  const entry = registry[part.kind];
  if (!entry || (entry.feature && !config.features[entry.feature])) return null;
  return <entry.Component part={part as never} live={live} onQuestionAnswer={onQuestionAnswer} />;
}
