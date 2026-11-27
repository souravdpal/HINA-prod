"use client";
import { ArtifactCard } from "../rich/ArtifactCard";
import type { PartProps } from "./types";

export function ArtifactPart({ part, live }: PartProps<"artifact">) {
  return (
    <div className="part">
      <ArtifactCard live={live}
        doc={{ id: part.artifactId, title: part.title, kind: part.artifactKind, language: part.language, content: part.content }} />
    </div>
  );
}
