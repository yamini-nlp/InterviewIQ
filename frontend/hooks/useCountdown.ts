"use client";
import { useCallback, useEffect, useState } from "react";

export function useCountdown(duration: number, running: boolean) {
  const [secondsLeft, setSecondsLeft] = useState(duration);

  useEffect(() => {
    if (!running || secondsLeft <= 0) return;
    const timeout = setTimeout(() => setSecondsLeft((s) => Math.max(0, s - 1)), 1000);
    return () => clearTimeout(timeout);
  }, [running, secondsLeft]);

  const reset = useCallback(() => setSecondsLeft(duration), [duration]);

  const restore = useCallback(
    (seconds: number) => setSecondsLeft(Math.min(duration, Math.max(0, Math.round(seconds)))),
    [duration]
  );

  return { secondsLeft, reset, restore };
}
