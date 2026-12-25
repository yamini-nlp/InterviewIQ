"use client";
import { useSyncExternalStore } from "react";
import type { ASLOutput, PELOutput, GSTLOutput, IFLOutput } from "@/types/mlim";

export interface StreamingLayers {
  asl: ASLOutput | null;
  pel: PELOutput | null;
  gstl: GSTLOutput | null;
  ifl: IFLOutput | null;
}

export type LayerEvent =
  | { layer: "asl"; data: ASLOutput }
  | { layer: "pel"; data: PELOutput }
  | { layer: "gstl"; data: GSTLOutput }
  | { layer: "ifl"; data: IFLOutput };

let layers: StreamingLayers | null = null;
let currentRun = 0;
const listeners = new Set<() => void>();

function publish(next: StreamingLayers | null) {
  layers = next;
  listeners.forEach((listener) => listener());
}

export function startStream(): number {
  currentRun += 1;
  publish({ asl: null, pel: null, gstl: null, ifl: null });
  return currentRun;
}

export function pushLayer(run: number, event: LayerEvent) {
  if (run !== currentRun || !layers) return;
  publish({ ...layers, [event.layer]: event.data });
}

export function endStream(run: number) {
  if (run === currentRun) publish(null);
}

export function resetStream() {
  currentRun += 1;
  publish(null);
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function useStreamingLayers(): StreamingLayers | null {
  return useSyncExternalStore(subscribe, () => layers, () => null);
}
