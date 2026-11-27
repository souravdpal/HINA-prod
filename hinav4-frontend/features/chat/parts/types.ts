import type { Part } from "../state";
export interface PartProps<K extends Part["kind"]> { part: Extract<Part, { kind: K }>; live: boolean }
