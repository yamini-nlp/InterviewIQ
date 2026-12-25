"use client";
import { useCallback, useEffect, useRef, useState, type MutableRefObject } from "react";
import { Button } from "@/components/ui/Button";
import { Progress } from "@/components/ui/Progress";
import { Mic, MicOff, Loader2, CheckCircle2 } from "lucide-react";
import { useInterviewVoiceInput, type FinalizeReason } from "@/hooks/useInterviewVoiceInput";
import { useToast } from "@/hooks/useToast";
import { cn } from "@/lib/utils";
import { emptyVoiceStats, rememberVoiceFeatures } from "@/lib/voice-features";

interface VoiceAnswerPanelProps {
  active: boolean;
  resetKey: string | number;
  timeLimitSeconds?: number;
  paused?: boolean;
  onFinalize: (answer: string, reason: FinalizeReason) => void;
  onListeningChange?: (listening: boolean) => void;
  onBusyChange?: (busy: boolean) => void;
  streamRef?: MutableRefObject<MediaStream | null>;
  onMicUnavailable?: () => void;
  onTranscriptChange?: (transcript: string) => void;
  onTypeInstead?: () => void;
}

const BAR_COUNT = 28;
const VOICE_COMMANDS_KEY = "iq_voice_commands";
const ANNOUNCE_THRESHOLDS = [50, 20, 5];

export function VoiceAnswerPanel({
  active,
  resetKey,
  timeLimitSeconds = 120,
  paused = false,
  onFinalize,
  onListeningChange,
  onBusyChange,
  streamRef,
  onMicUnavailable,
  onTranscriptChange,
  onTypeInstead,
}: VoiceAnswerPanelProps) {
  const { toast } = useToast();
  const [voiceCommands, setVoiceCommands] = useState(false);
  const statsRef = useRef(emptyVoiceStats());
  const handleFinalize = useCallback(
    (answer: string, reason: FinalizeReason) => {
      rememberVoiceFeatures(answer, statsRef.current);
      onFinalize(answer, reason);
    },
    [onFinalize]
  );
  const voice = useInterviewVoiceInput({ timeLimitSeconds, onFinalize: handleFinalize, voiceCommands });
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const rafRef = useRef<number | null>(null);
  const lastResetKeyRef = useRef(resetKey);
  const erroredNotifiedRef = useRef(false);
  const announcedRef = useRef<Set<number>>(new Set());
  const [announcement, setAnnouncement] = useState("");

  useEffect(() => {
    try {
      setVoiceCommands(localStorage.getItem(VOICE_COMMANDS_KEY) === "on");
    } catch {
    }
  }, []);

  const toggleVoiceCommands = useCallback((enabled: boolean) => {
    setVoiceCommands(enabled);
    try {
      localStorage.setItem(VOICE_COMMANDS_KEY, enabled ? "on" : "off");
    } catch {
    }
  }, []);

  useEffect(() => {
    if (voice.phase === "idle") statsRef.current = emptyVoiceStats();
  }, [voice.phase]);

  useEffect(() => {
    if (!voice.isListening || voice.isPaused) return;
    let last = Date.now();
    const interval = setInterval(() => {
      const now = Date.now();
      const stats = statsRef.current;
      stats.speakingMs += now - last;
      last = now;
      const analyser = voice.analyserRef.current;
      if (!analyser) return;
      const samples = new Uint8Array(analyser.fftSize);
      analyser.getByteTimeDomainData(samples);
      let squares = 0;
      for (let i = 0; i < samples.length; i++) squares += ((samples[i] - 128) / 128) ** 2;
      stats.energySum += Math.sqrt(squares / samples.length);
      stats.samples += 1;
    }, 200);
    return () => clearInterval(interval);
  }, [voice.isListening, voice.isPaused, voice.analyserRef]);

  useEffect(() => {
    onTranscriptChange?.(voice.liveTranscript);
  }, [voice.liveTranscript, onTranscriptChange]);

  useEffect(() => {
    onListeningChange?.(voice.isListening);
  }, [voice.isListening, onListeningChange]);

  useEffect(() => {
    onBusyChange?.(voice.isFinalizing);
  }, [voice.isFinalizing, onBusyChange]);

  useEffect(() => {
    if (streamRef) streamRef.current = voice.streamRef.current;
  }, [voice.isListening, streamRef, voice.streamRef]);

  useEffect(() => {
    if (lastResetKeyRef.current !== resetKey) {
      lastResetKeyRef.current = resetKey;
      erroredNotifiedRef.current = false;
      voice.reset();
    }
  }, [resetKey, voice.reset]);

  useEffect(() => {
    if (active && !paused && voice.phase === "idle") {
      voice.begin();
    }
  }, [active, paused, voice.phase, voice.begin]);

  useEffect(() => {
    if (!voice.isListening) return;
    if (paused) voice.pause();
    else if (voice.isPaused) voice.resume();
  }, [paused, voice.isListening, voice.isPaused, voice.pause, voice.resume]);

  useEffect(() => {
    if ((voice.phase === "mic_error" || voice.phase === "unsupported") && !erroredNotifiedRef.current) {
      erroredNotifiedRef.current = true;
      toast({ title: "Microphone issue", description: voice.micError || "Voice input is unavailable.", variant: "error" });
      onMicUnavailable?.();
    }
  }, [voice.phase, voice.micError, toast, onMicUnavailable]);

  useEffect(() => {
    if (!voice.isListening) {
      announcedRef.current = new Set();
      return;
    }
    const pct = (voice.secondsRemaining / voice.timeLimitSeconds) * 100;
    for (const threshold of ANNOUNCE_THRESHOLDS) {
      if (pct <= threshold && !announcedRef.current.has(threshold)) {
        announcedRef.current.add(threshold);
        setAnnouncement(`${voice.secondsRemaining} seconds remaining`);
      }
    }
  }, [voice.secondsRemaining, voice.isListening, voice.timeLimitSeconds]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!voice.isListening || !canvas) {
      if (rafRef.current) cancelAnimationFrame(rafRef.current);
      const ctx = canvas?.getContext("2d");
      ctx?.clearRect(0, 0, canvas?.width ?? 0, canvas?.height ?? 0);
      return;
    }
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const [r, g, b] = getComputedStyle(canvas)
      .getPropertyValue("--color-primary-500")
      .trim()
      .split(/\s+/);
    const barColor = `rgba(${r}, ${g}, ${b}, 0.85)`;
    const draw = () => {
      const analyser = voice.analyserRef.current;
      const W = canvas.width;
      const H = canvas.height;
      ctx.clearRect(0, 0, W, H);
      if (analyser) {
        const bufferLength = analyser.frequencyBinCount;
        const dataArray = new Uint8Array(bufferLength);
        analyser.getByteFrequencyData(dataArray);
        const step = Math.max(1, Math.floor(bufferLength / BAR_COUNT));
        const barWidth = W / BAR_COUNT;
        for (let i = 0; i < BAR_COUNT; i++) {
          const value = dataArray[i * step] || 0;
          const barHeight = Math.max(3, (value / 255) * H);
          ctx.fillStyle = barColor;
          ctx.beginPath();
          ctx.roundRect(i * barWidth + 1, H - barHeight, Math.max(1, barWidth - 2), barHeight, 2);
          ctx.fill();
        }
      }
      rafRef.current = requestAnimationFrame(draw);
    };
    draw();
    return () => {
      if (rafRef.current) cancelAnimationFrame(rafRef.current);
    };
  }, [voice.isListening, voice.analyserRef]);

  const handleDone = useCallback(() => {
    voice.done();
  }, [voice]);

  const handleRetry = useCallback(() => {
    erroredNotifiedRef.current = false;
    voice.reset();
    voice.begin();
  }, [voice]);

  const mm = String(Math.floor(voice.secondsRemaining / 60)).padStart(2, "0");
  const ss = String(voice.secondsRemaining % 60).padStart(2, "0");
  const pct = (voice.secondsRemaining / voice.timeLimitSeconds) * 100;
  const timeColor = pct > 50 ? "text-success-600" : pct > 20 ? "text-warning-600" : "text-error-600";
  const progressColor = pct > 50 ? "success" : pct > 20 ? "warning" : "error";

  if (voice.phase === "mic_error" || voice.phase === "unsupported") {
    return (
      <div className="flex items-center gap-2 text-sm text-error-600">
        <MicOff size={14} />
        <span>{voice.micError || "Voice input is unavailable."}</span>
        {voice.phase === "mic_error" && (
          <Button variant="outline" size="sm" onClick={handleRetry} className="active:scale-95">
            Try again
          </Button>
        )}
      </div>
    );
  }

  if (voice.phase === "finalizing") {
    return (
      <div className="flex items-center gap-2 text-sm text-neutral-400" role="status" aria-live="polite">
        <Loader2 size={14} className="animate-spin" />
        Processing your answer...
      </div>
    );
  }

  if (voice.phase === "transcribe_failed") {
    return (
      <div className="flex flex-col gap-2 w-full" role="alert">
        <p className="text-sm text-error-600">Transcription failed. Your recording is still here.</p>
        <div className="flex flex-wrap gap-2">
          <Button size="sm" onClick={voice.retryTranscription}>Retry transcription</Button>
          {onTypeInstead && (
            <Button size="sm" variant="outline" onClick={onTypeInstead}>Type instead</Button>
          )}
          <Button size="sm" variant="ghost" onClick={voice.skipTranscription}>Submit as unanswered</Button>
        </div>
      </div>
    );
  }

  if (voice.phase === "completed") {
    return (
      <div className="flex items-center gap-2 text-sm text-success-600" role="status" aria-live="polite">
        <CheckCircle2 size={14} />
        Answer submitted
      </div>
    );
  }

  if (voice.phase !== "listening") {
    return (
      <div className="flex items-center gap-2 text-sm text-neutral-500" role="status" aria-live="polite">
        <Loader2 size={14} className="animate-spin" />
        Activating microphone...
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-1.5 w-full">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-1.5">
          <span className="relative flex h-2 w-2">
            <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-error-400 opacity-75" />
            <span className="relative inline-flex rounded-full h-2 w-2 bg-error-500" />
          </span>
          <span className="text-xs font-mono text-neutral-600">
            <Mic size={11} className="inline -mt-0.5 mr-1" />
            {voice.isPaused ? "Paused" : "Listening"}
          </span>
        </div>
        <span className={cn("font-mono text-xs tabular-nums transition-colors duration-500", timeColor)}>
          {mm}:{ss} remaining
        </span>
      </div>

      <Progress value={pct} max={100} size="sm" color={progressColor} />

      <canvas
        ref={canvasRef}
        width={280}
        height={30}
        className="rounded-md bg-neutral-200 w-full"
        role="img"
        aria-label="Microphone audio level"
      />

      {!voice.speechSupported && (
        <span className="text-[10px] text-neutral-500">
          Live captions unavailable in this browser — your answer is still being recorded.
        </span>
      )}

      <div className="bg-neutral-100 rounded-lg px-3 py-2 border border-neutral-200 max-h-20 overflow-y-auto">
        {voice.liveTranscript ? (
          <p className="text-xs text-neutral-700">{voice.liveTranscript}</p>
        ) : (
          <p className="text-xs text-neutral-400 italic">Start speaking, your answer will appear here...</p>
        )}
      </div>

      <div className="flex items-center justify-between gap-2">
        <label className="flex items-center gap-1.5 text-[10px] text-neutral-600 cursor-pointer">
          <input type="checkbox" checked={voiceCommands} onChange={(e) => toggleVoiceCommands(e.target.checked)} />
          {voiceCommands ? "Say \"That's all\" or press Done" : "Press Done when finished · enable voice command"}
        </label>
        <Button variant="primary" size="sm" onClick={handleDone} disabled={voice.isFinalizing || voice.isPaused} className="active:scale-95">
          Done
        </Button>
      </div>

      {voice.speechSupported && (
        <span className="text-[10px] text-neutral-600">
          Live captions use your browser's speech service, which may send audio to the browser vendor.
        </span>
      )}

      <span className="sr-only" role="status" aria-live="polite">
        {announcement}
      </span>
    </div>
  );
}
