"use client";
import { useEffect, useRef, useState, useCallback } from "react";
import { authorizedFetch } from "@/lib/mlim-api";
import { isMediaPromptOpen } from "@/lib/media-permission";

export interface CheatingEvent {
  type: "tab_switch" | "copy_paste" | "window_blur" | "right_click" | "devtools_open" | "inactivity" | "multiple_faces" | "no_face" | "mic_muted";
  timestamp: number;
  count: number;
  metadata?: Record<string, any>;
}

const INTEGRITY_WEIGHTS: Record<CheatingEvent["type"], number> = {
  right_click: 0,
  mic_muted: 0,
  inactivity: 2,
  window_blur: 3,
  no_face: 3,
  tab_switch: 7,
  multiple_faces: 7,
  devtools_open: 7,
  copy_paste: 10,
};

export function useCheatingDetection(
  active: boolean,
  micStreamRef?: React.MutableRefObject<MediaStream | null>,
  videoStreamRef?: React.MutableRefObject<MediaStream | null>,
  sessionId?: string | null
) {
  const [events, setEvents] = useState<CheatingEvent[]>([]);
  const [showWarning, setShowWarning] = useState(false);
  const [warningMessage, setWarningMessage] = useState("");
  const [suspended, setSuspended] = useState(false);
  const countsRef = useRef<Record<string, number>>({});
  const warningTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const devtoolsRef = useRef(false);
  const inactivityTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const pendingEventsRef = useRef<CheatingEvent[]>([]);
  const sendQueueRef = useRef<Promise<void>>(Promise.resolve());
  const activeRef = useRef(active);
  const sessionIdRef = useRef(sessionId);
  const mutedRef = useRef(false);
  const blurTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  activeRef.current = active;
  sessionIdRef.current = sessionId;

  const sendPending = useCallback(async (targetSessionId: string) => {
    const toFlush = pendingEventsRef.current.slice(0, 100);
    if (toFlush.length === 0) return;
    pendingEventsRef.current = pendingEventsRef.current.slice(toFlush.length);
    const requeue = () => {
      pendingEventsRef.current = [...toFlush, ...pendingEventsRef.current];
    };
    try {
      const res = await authorizedFetch("/api/proxy/api/integrity/events", {
        method: "POST",
        keepalive: true,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          events: toFlush.map((e) => ({
            session_id: targetSessionId,
            event_type: e.type,
            timestamp: e.timestamp,
            count: e.count,
            metadata: e.metadata || {},
          })),
        }),
      });
      if (!res.ok && (res.status >= 500 || res.status === 401)) requeue();
    } catch {
      requeue();
    }
  }, []);

  const flushEvents = useCallback(
    (targetSessionId: string) => {
      sendQueueRef.current = sendQueueRef.current.then(() => sendPending(targetSessionId));
      return sendQueueRef.current;
    },
    [sendPending]
  );

  const triggerWarning = useCallback((msg: string) => {
    setWarningMessage(msg);
    setShowWarning(true);
    if (warningTimerRef.current) clearTimeout(warningTimerRef.current);
    warningTimerRef.current = setTimeout(() => setShowWarning(false), 4000);
  }, []);

  const recordEvent = useCallback((type: CheatingEvent["type"], metadata?: Record<string, any>) => {
    if (!activeRef.current) return;
    countsRef.current[type] = (countsRef.current[type] || 0) + 1;
    const ev: CheatingEvent = { type, timestamp: Date.now(), count: countsRef.current[type], metadata };
    setEvents((prev) => [...prev, ev]);
    pendingEventsRef.current.push(ev);
    if (sessionIdRef.current) flushEvents(sessionIdRef.current);
    const messages: Record<string, string> = {
      tab_switch: `⚠ Tab switch flagged (${countsRef.current[type]}x) — camera & mic disabled`,
      copy_paste: `⚠ Copy/paste detected (${countsRef.current[type]}x)`,
      window_blur: `⚠ Window lost focus (${countsRef.current[type]}x) — camera & mic disabled`,
      right_click: `⚠ Right-click disabled during interview`,
      devtools_open: `⚠ DevTools detected — flagged`,
      inactivity: `⚠ Inactivity detected — are you still there?`,
      multiple_faces: `⚠ Multiple faces detected in frame`,
      no_face: `⚠ Face not visible — please face the camera`,
      mic_muted: `⚠ Microphone appears to be muted`,
    };
    triggerWarning(messages[type] || `⚠ Suspicious activity detected`);
  }, [triggerWarning, flushEvents]);

  const suspendMedia = useCallback(() => {
    if (micStreamRef?.current) {
      micStreamRef.current.getAudioTracks().forEach((t) => { t.enabled = false; });
    }
    if (videoStreamRef?.current) {
      videoStreamRef.current.getVideoTracks().forEach((t) => { t.enabled = false; });
    }
    setSuspended(true);
  }, [micStreamRef, videoStreamRef]);

  const resumeMedia = useCallback(() => {
    if (micStreamRef?.current) {
      micStreamRef.current.getAudioTracks().forEach((t) => { t.enabled = true; });
    }
    if (videoStreamRef?.current) {
      videoStreamRef.current.getVideoTracks().forEach((t) => { t.enabled = true; });
    }
    setSuspended(false);
  }, [micStreamRef, videoStreamRef]);

  const resetInactivityTimer = useCallback(() => {
    if (inactivityTimerRef.current) clearTimeout(inactivityTimerRef.current);
    inactivityTimerRef.current = setTimeout(() => {
      recordEvent("inactivity");
    }, 120000);
  }, [recordEvent]);

  useEffect(() => {
    if (!active) return;

    const onVisibilityChange = () => {
      if (document.hidden) {
        if (blurTimerRef.current) clearTimeout(blurTimerRef.current);
        recordEvent("tab_switch");
        suspendMedia();
      } else {
        resumeMedia();
      }
    };
    const onBlur = () => {
      if (isMediaPromptOpen()) return;
      if (blurTimerRef.current) clearTimeout(blurTimerRef.current);
      blurTimerRef.current = setTimeout(() => {
        if (!document.hidden) recordEvent("window_blur");
      }, 300);
      suspendMedia();
    };
    const onFocus = () => resumeMedia();
    const onPaste = (e: ClipboardEvent) => {
      const text = e.clipboardData?.getData("text") || "";
      if (text.length > 20) recordEvent("copy_paste", { textLength: text.length });
    };
    const onContextMenu = (e: MouseEvent) => {
      e.preventDefault();
      recordEvent("right_click");
    };
    const onActivity = () => resetInactivityTimer();
    const onPageHide = () => {
      if (sessionIdRef.current) sendPending(sessionIdRef.current);
    };

    let baseline: { ratio: number; width: number; height: number } | null = null;
    const onZoomKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && ["+", "-", "=", "0"].includes(e.key)) baseline = null;
    };
    const devtoolsCheck = setInterval(() => {
      const threshold = 160;
      const ratio = window.devicePixelRatio;
      const width = window.outerWidth - window.innerWidth;
      const height = window.outerHeight - window.innerHeight;
      if (!baseline || baseline.ratio !== ratio) {
        baseline = { ratio, width, height };
        return;
      }
      baseline.width = Math.min(baseline.width, width);
      baseline.height = Math.min(baseline.height, height);
      if (width - baseline.width > threshold || height - baseline.height > threshold) {
        if (!devtoolsRef.current) { devtoolsRef.current = true; recordEvent("devtools_open"); }
      } else {
        devtoolsRef.current = false;
      }
    }, 1000);

    const micCheck = setInterval(() => {
      const muted = !!micStreamRef?.current?.getAudioTracks().some((t) => t.readyState === "live" && t.muted);
      if (muted && !mutedRef.current) recordEvent("mic_muted");
      mutedRef.current = muted;
    }, 2000);

    document.addEventListener("visibilitychange", onVisibilityChange);
    window.addEventListener("blur", onBlur);
    window.addEventListener("focus", onFocus);
    window.addEventListener("pagehide", onPageHide);
    document.addEventListener("paste", onPaste);
    document.addEventListener("contextmenu", onContextMenu);
    document.addEventListener("mousemove", onActivity);
    document.addEventListener("keydown", onActivity);
    document.addEventListener("keydown", onZoomKey);

    resetInactivityTimer();

    return () => {
      clearInterval(devtoolsCheck);
      clearInterval(micCheck);
      if (inactivityTimerRef.current) clearTimeout(inactivityTimerRef.current);
      document.removeEventListener("visibilitychange", onVisibilityChange);
      window.removeEventListener("blur", onBlur);
      window.removeEventListener("focus", onFocus);
      window.removeEventListener("pagehide", onPageHide);
      if (blurTimerRef.current) clearTimeout(blurTimerRef.current);
      document.removeEventListener("paste", onPaste);
      document.removeEventListener("contextmenu", onContextMenu);
      document.removeEventListener("mousemove", onActivity);
      document.removeEventListener("keydown", onActivity);
      document.removeEventListener("keydown", onZoomKey);
    };
  }, [active, recordEvent, suspendMedia, resumeMedia, resetInactivityTimer, sendPending, micStreamRef]);

  useEffect(() => {
    return () => { if (warningTimerRef.current) clearTimeout(warningTimerRef.current); };
  }, []);

  const getSummary = useCallback(() => ({
    tab_switches: countsRef.current["tab_switch"] || 0,
    window_blurs: countsRef.current["window_blur"] || 0,
    copy_pastes: countsRef.current["copy_paste"] || 0,
    devtools: countsRef.current["devtools_open"] || 0,
    inactivity: countsRef.current["inactivity"] || 0,
    multiple_faces: countsRef.current["multiple_faces"] || 0,
    total_events: events.length,
    integrity_score: Math.max(0, 100 - events.reduce((sum, e) => sum + INTEGRITY_WEIGHTS[e.type], 0)),
  }), [events]);

  return { events, showWarning, warningMessage, suspended, getSummary, flushEvents, recordEvent };
}
