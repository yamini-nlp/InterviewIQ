"use client";
import { useEffect, useRef, useState } from "react";
import { createMotion, type AvatarMood } from "@/lib/avatar/motion";
import { createAvatarRenderer, type AvatarRenderer } from "@/lib/avatar/renderer";
import { VisemeTrack } from "@/lib/avatar/visemes";

interface Props {
  text: string;
  speaking: boolean;
  onSpeakEnd?: () => void;
  thinking?: boolean;
  listening?: boolean;
}

const SPEECH_RATE = 0.96;
const VOICE_PREFERENCE = [
  /microsoft (aria|jenny|sonia|libby).*natural/i,
  /google uk english female/i,
  /^samantha/i,
  /google us english/i,
  /microsoft (zira|hazel|susan)/i,
  /female|karen|moira|tessa|veena/i,
];

function pickVoice(voices: SpeechSynthesisVoice[]): SpeechSynthesisVoice | undefined {
  const english = voices.filter((v) => v.lang.toLowerCase().startsWith("en"));
  for (const pattern of VOICE_PREFERENCE) {
    const match = english.find((v) => pattern.test(v.name));
    if (match) return match;
  }
  return english[0] || voices[0];
}

function splitSentences(text: string): string[] {
  const parts = text.match(/[^.!?\n]+[.!?]*/g) || [text];
  return parts.map((p) => p.trim()).filter(Boolean);
}

const BARS = [18, 30, 46, 64, 40, 78, 96, 70, 110, 70, 96, 78, 40, 64, 46, 30, 18];

export function InterviewerAvatar({ text, speaking, onSpeakEnd, thinking = false, listening = false }: Props) {
  const [isSpeaking, setIsSpeaking] = useState(false);
  const [isAnimated, setIsAnimated] = useState(false);
  const onSpeakEndRef = useRef(onSpeakEnd);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const trackRef = useRef<VisemeTrack>(new VisemeTrack());
  const moodRef = useRef<AvatarMood>("idle");

  onSpeakEndRef.current = onSpeakEnd;
  moodRef.current = isSpeaking ? "speaking" : thinking ? "thinking" : listening ? "listening" : "idle";

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    let renderer: AvatarRenderer | null = null;
    let frame = 0;
    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const motion = createMotion(trackRef.current, reducedMotion);
    const image = new Image();

    const loop = (now: number) => {
      renderer?.draw(motion(now, moodRef.current));
      frame = requestAnimationFrame(loop);
    };

    const handleLost = (event: Event) => {
      event.preventDefault();
      cancelAnimationFrame(frame);
      setIsAnimated(false);
    };

    const handleReady = () => {
      renderer?.destroy();
      renderer = createAvatarRenderer(canvas, image);
      if (!renderer) return;
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(loop);
      setIsAnimated(true);
    };

    image.onload = handleReady;
    canvas.addEventListener("webglcontextlost", handleLost);
    canvas.addEventListener("webglcontextrestored", handleReady);
    image.src = "/interviewer.jpg";

    return () => {
      image.onload = null;
      canvas.removeEventListener("webglcontextlost", handleLost);
      canvas.removeEventListener("webglcontextrestored", handleReady);
      cancelAnimationFrame(frame);
      renderer?.destroy();
    };
  }, []);

  useEffect(() => {
    if (!speaking || !text) return;
    let cancelled = false;
    let watchdog: ReturnType<typeof setTimeout> | undefined;
    let starter: ReturnType<typeof setTimeout> | undefined;
    const synth = typeof window !== "undefined" ? window.speechSynthesis : undefined;
    const utterances: SpeechSynthesisUtterance[] = [];
    const track = trackRef.current;

    const finish = () => {
      if (cancelled) return;
      cancelled = true;
      if (watchdog) clearTimeout(watchdog);
      track.stop();
      setIsSpeaking(false);
      onSpeakEndRef.current?.();
    };

    if (!synth) {
      starter = setTimeout(finish, 800);
      return () => clearTimeout(starter);
    }

    const chunks = splitSentences(text);

    const speakChunk = (position: number) => {
      if (cancelled) return;
      if (position >= chunks.length) {
        finish();
        return;
      }
      const chunk = chunks[position];
      const utterance = new SpeechSynthesisUtterance(chunk);
      utterances.push(utterance);
      utterance.rate = SPEECH_RATE;
      utterance.pitch = 1;
      const voice = pickVoice(synth.getVoices());
      if (voice) {
        utterance.voice = voice;
        utterance.lang = voice.lang;
      }
      let settled = false;
      const advance = () => {
        if (settled || cancelled) return;
        settled = true;
        track.stop();
        if (watchdog) clearTimeout(watchdog);
        starter = setTimeout(() => speakChunk(position + 1), 220);
      };
      utterance.onstart = () => {
        if (cancelled) return;
        track.start(chunk, performance.now(), SPEECH_RATE);
        setIsSpeaking(true);
      };
      utterance.onboundary = (event) => {
        if (cancelled || settled) return;
        track.sync(event.charIndex, performance.now());
      };
      utterance.onend = advance;
      utterance.onerror = advance;
      watchdog = setTimeout(advance, chunk.length * 120 + 4000);
      synth.speak(utterance);
    };

    let begun = false;
    const begin = () => {
      if (begun || cancelled) return;
      begun = true;
      synth.cancel();
      starter = setTimeout(() => {
        synth.resume();
        speakChunk(0);
      }, 150);
    };

    if (synth.getVoices().length > 0) begin();
    else {
      synth.addEventListener("voiceschanged", begin);
      starter = setTimeout(begin, 600);
    }

    return () => {
      cancelled = true;
      synth.removeEventListener("voiceschanged", begin);
      if (watchdog) clearTimeout(watchdog);
      if (starter) clearTimeout(starter);
      track.stop();
      setIsSpeaking(false);
      synth.cancel();
    };
  }, [speaking, text]);

  const status = isSpeaking ? "Speaking" : thinking ? "Thinking" : listening ? "Listening" : "";
  const color = isSpeaking ? "#a5a0ff" : thinking ? "#7dd3fc" : listening ? "#6ee7b7" : "#6b6b80";

  return (
    <div className="relative w-full h-full overflow-hidden bg-[#14131f]">
      <style>{`@keyframes iq-wave { 0%, 100% { transform: scaleY(0.25); } 50% { transform: scaleY(1); } }
@media (prefers-reduced-motion: reduce) { .iq-bar { animation: none !important; } }`}</style>
      <img src="/interviewer.jpg" alt="" aria-hidden="true" className="absolute inset-0 w-full h-full object-cover scale-110 blur-2xl brightness-75" />
      <img src="/interviewer.jpg" alt="AI interviewer" className="absolute inset-y-0 left-1/2 -translate-x-1/2 h-full w-auto max-w-full object-cover object-top" />
      <canvas
        ref={canvasRef}
        aria-hidden="true"
        className={`absolute inset-y-0 left-1/2 -translate-x-1/2 h-full w-auto max-w-full object-cover object-top transition-opacity duration-300 ${isAnimated ? "opacity-100" : "opacity-0"}`}
      />
      <div
        className="absolute inset-0 pointer-events-none border-2 transition-colors duration-500"
        style={{ borderColor: status ? color : "transparent" }}
      />
      {status && (
        <div className="absolute bottom-3 left-1/2 -translate-x-1/2 flex items-center gap-1 rounded-full bg-black/55 px-4 py-2 backdrop-blur-sm" aria-hidden="true">
          {BARS.map((height, i) => (
            <span
              key={i}
              className="iq-bar w-1 rounded-full"
              style={{
                height: height / 5,
                backgroundColor: color,
                animation: `iq-wave ${isSpeaking ? 0.9 : 2}s ease-in-out ${(i % 6) * 0.12}s infinite`,
              }}
            />
          ))}
        </div>
      )}

      <div className="absolute left-2 bottom-2 flex items-center gap-2 rounded-lg bg-black/60 px-2.5 py-1 backdrop-blur-sm">
        <span className="text-[10px] font-medium text-white">AI Interviewer</span>
        {status && (
          <span className="flex items-center gap-1 text-[10px] text-white/80" role="status" aria-live="polite">
            <span className={`h-1.5 w-1.5 rounded-full animate-pulse ${isSpeaking ? "bg-amber-300" : thinking ? "bg-sky-300" : "bg-emerald-300"}`} />
            {status}
          </span>
        )}
      </div>
    </div>
  );
}
