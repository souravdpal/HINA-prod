"use client";
import { createContext, useContext } from "react";
import type { MusicPlayback } from "./state";

export const MusicPlaybackContext = createContext<MusicPlayback | null>(null);

export function useMusicPlayback() {
  return useContext(MusicPlaybackContext);
}
