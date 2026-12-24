"use client";
import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { getSessionState, type SessionState } from "@/lib/api";
import { loadSession, saveSession } from "@/lib/storage";
import type { Mode } from "@/types";

export function useResumableSession(mode: Mode) {
  const router = useRouter();
  const [session, setSession] = useState<SessionState | null>(null);
  const [startIndex, setStartIndex] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    let cancelled = false;
    setError(null);
    const fromUrl = new URLSearchParams(window.location.search).get("session");
    const sessionId = fromUrl || loadSession()?.session_id;
    if (!sessionId) {
      router.replace("/setup");
      return;
    }
    getSessionState(sessionId)
      .then((state) => {
        if (cancelled) return;
        if (state.completed) {
          router.replace(`/report/${state.session_id}`);
          return;
        }
        if (state.mode !== mode) {
          router.replace(`/${state.mode}?session=${state.session_id}`);
          return;
        }
        const answered = new Set(state.answered_question_ids);
        const next = state.questions.reduce((acc, q, i) => (answered.has(q.id) ? i + 1 : acc), 0);
        if (next >= state.questions.length) {
          router.replace(`/report/${state.session_id}`);
          return;
        }
        saveSession({
          session_id: state.session_id,
          mode: state.mode,
          job_role: state.job_role,
          job_description: state.job_description,
        });
        setStartIndex(next);
        setSession(state);
      })
      .catch((e) => {
        if (!cancelled) setError(e instanceof Error ? e.message : "Couldn't load your session.");
      });
    return () => {
      cancelled = true;
    };
  }, [mode, router, reloadKey]);

  const retry = useCallback(() => setReloadKey((k) => k + 1), []);

  return { session, startIndex, error, retry };
}
