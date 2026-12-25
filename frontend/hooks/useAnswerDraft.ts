"use client";
import { useEffect, useRef } from "react";

const PREFIX = "iq_draft:";
const MINIMUM_RESTORED_SECONDS = 10;

interface Options {
  draftKey: string | null;
  answer: string;
  secondsLeft: number;
  setAnswer: (answer: string) => void;
  restoreCountdown: (seconds: number) => void;
}

export function useAnswerDraft({ draftKey, answer, secondsLeft, setAnswer, restoreCountdown }: Options) {
  const loadedKeyRef = useRef<string | null>(null);

  useEffect(() => {
    if (!draftKey) return;
    try {
      if (loadedKeyRef.current !== draftKey) {
        loadedKeyRef.current = draftKey;
        const raw = sessionStorage.getItem(PREFIX + draftKey);
        if (raw) {
          const saved = JSON.parse(raw);
          if (typeof saved.answer === "string") setAnswer(saved.answer);
          if (typeof saved.secondsLeft === "number") {
            restoreCountdown(Math.max(MINIMUM_RESTORED_SECONDS, saved.secondsLeft));
          }
          return;
        }
      }
      sessionStorage.setItem(PREFIX + draftKey, JSON.stringify({ answer, secondsLeft }));
    } catch {
    }
  }, [draftKey, answer, secondsLeft, setAnswer, restoreCountdown]);
}
