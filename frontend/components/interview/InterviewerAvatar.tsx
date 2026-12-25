"use client";
import { useEffect, useRef, useState } from "react";

interface Props {
  text: string;
  speaking: boolean;
  onSpeakEnd?: () => void;
  thinking?: boolean;
  listening?: boolean;
}

type Mouth = { open: number; wide: number };

const REST: Mouth = { open: 0, wide: 0 };
const SPEECH_RATE = 0.96;
const MS_PER_CHAR = 68;
const VOICE_PREFERENCE = [
  /microsoft (aria|jenny|sonia|libby).*natural/i,
  /google uk english female/i,
  /^samantha/i,
  /google us english/i,
  /microsoft (zira|hazel|susan)/i,
  /female|karen|moira|tessa|veena/i,
];

function visemeFor(char: string): Mouth {
  const c = char.toLowerCase();
  if ("a".includes(c)) return { open: 1, wide: 0.3 };
  if ("e".includes(c)) return { open: 0.6, wide: 0.8 };
  if ("iy".includes(c)) return { open: 0.4, wide: 1 };
  if ("o".includes(c)) return { open: 0.85, wide: -0.6 };
  if ("uwq".includes(c)) return { open: 0.45, wide: -1 };
  if ("mbp".includes(c)) return REST;
  if ("fv".includes(c)) return { open: 0.15, wide: 0.2 };
  if (/[a-z0-9]/.test(c)) return { open: 0.3, wide: 0.25 };
  return REST;
}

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

function mouthPaths({ open, wide }: Mouth, smile: number) {
  const half = 25 + wide * 5;
  const left = 200 - half;
  const right = 200 + half;
  const corner = 247 - smile * 4;
  const top = 246 - open * 3;
  const bottom = 249 + open * 17;
  return {
    cavity: `M${left} ${corner} Q200 ${top - 1} ${right} ${corner} Q200 ${bottom + 3} ${left} ${corner}Z`,
    upper: `M${left} ${corner} C${200 - half * 0.55} ${top - 6} 194 ${top - 9} 200 ${top - 5} C206 ${top - 9} ${200 + half * 0.55} ${top - 6} ${right} ${corner} Q200 ${top + 2} ${left} ${corner}Z`,
    lower: `M${left} ${corner} Q200 ${bottom - 1} ${right} ${corner} Q200 ${bottom + 12} ${left} ${corner}Z`,
    teeth: `M${left + 8} ${top + 1} Q200 ${top - 1} ${right - 8} ${top + 1} L${right - 11} ${top + 2 + open * 5} Q200 ${top + 4 + open * 5} ${left + 11} ${top + 2 + open * 5}Z`,
  };
}

export function InterviewerAvatar({ text, speaking, onSpeakEnd, thinking = false, listening = false }: Props) {
  const [isSpeaking, setIsSpeaking] = useState(false);
  const onSpeakEndRef = useRef(onSpeakEnd);
  const speechRef = useRef({ active: false, chunk: "", index: 0, since: 0 });
  const moodRef = useRef({ thinking, listening });

  const headRef = useRef<SVGGElement>(null);
  const bodyRef = useRef<SVGGElement>(null);
  const eyesRef = useRef<SVGGElement>(null);
  const figureRef = useRef<SVGSVGElement>(null);
  const browsRef = useRef<SVGGElement>(null);
  const cavityRef = useRef<SVGPathElement>(null);
  const upperRef = useRef<SVGPathElement>(null);
  const lowerRef = useRef<SVGPathElement>(null);
  const teethRef = useRef<SVGPathElement>(null);
  const clipRef = useRef<SVGPathElement>(null);

  onSpeakEndRef.current = onSpeakEnd;
  moodRef.current = { thinking, listening };

  useEffect(() => {
    if (!speaking || !text) return;
    let cancelled = false;
    let watchdog: ReturnType<typeof setTimeout> | undefined;
    let starter: ReturnType<typeof setTimeout> | undefined;
    const synth = typeof window !== "undefined" ? window.speechSynthesis : undefined;
    const utterances: SpeechSynthesisUtterance[] = [];

    const finish = () => {
      if (cancelled) return;
      cancelled = true;
      if (watchdog) clearTimeout(watchdog);
      speechRef.current.active = false;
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
        if (watchdog) clearTimeout(watchdog);
        speechRef.current.active = false;
        starter = setTimeout(() => speakChunk(position + 1), 220);
      };
      utterance.onstart = () => {
        if (cancelled) return;
        speechRef.current = { active: true, chunk, index: 0, since: performance.now() };
        setIsSpeaking(true);
      };
      utterance.onboundary = (event) => {
        if (cancelled) return;
        speechRef.current.index = event.charIndex;
        speechRef.current.since = performance.now();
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
      speechRef.current.active = false;
      setIsSpeaking(false);
      synth.cancel();
    };
  }, [speaking, text]);

  useEffect(() => {
    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const mouth: Mouth = { open: 0, wide: 0 };
    const gaze = { x: 0, y: 0, tx: 0, ty: 0, next: 0 };
    let smile = 0.6;
    let brow = 0;
    let blinkAt = performance.now() + 2000;
    let frame = 0;

    const draw = (now: number) => {
      const speech = speechRef.current;
      const mood = moodRef.current;
      let target = REST;
      if (speech.active) {
        const index = speech.index + Math.floor((now - speech.since) / MS_PER_CHAR);
        target = visemeFor(speech.chunk[index] || " ");
      }
      mouth.open += (target.open - mouth.open) * 0.32;
      mouth.wide += (target.wide - mouth.wide) * 0.22;
      smile += ((mood.listening ? 0.9 : mood.thinking ? 0.1 : speech.active ? 0.45 : 0.65) - smile) * 0.05;
      brow += ((mood.thinking ? 3.5 : mood.listening ? 1.8 : speech.active ? mouth.open * 2 : 0) - brow) * 0.08;

      if (now > gaze.next) {
        gaze.next = now + 1200 + Math.random() * 2600;
        const away = mood.thinking ? 1 : Math.random() < 0.12 ? 0.8 : 0.15;
        gaze.tx = (Math.random() * 2 - 1) * 3.2 * away;
        gaze.ty = mood.thinking ? -2 : (Math.random() * 2 - 1) * away;
      }
      gaze.x += (gaze.tx - gaze.x) * 0.18;
      gaze.y += (gaze.ty - gaze.y) * 0.18;

      let lid = 0;
      if (now > blinkAt) {
        const progress = (now - blinkAt) / 160;
        if (progress >= 1) blinkAt = now + 2200 + Math.random() * 3600;
        else lid = Math.sin(progress * Math.PI);
      }

      const sway = reducedMotion ? 0 : 1;
      const nod = mood.listening ? Math.max(0, Math.sin(now / 1900)) ** 8 * 5 : 0;
      const talk = speech.active ? Math.sin(now / 420) * 1.2 + mouth.open * 1.1 : 0;
      const tilt = (Math.sin(now / 3100) * 1.1 + (mood.thinking ? 2.2 : 0) + (mood.listening ? -1.2 : 0)) * sway;
      const breathe = Math.sin(now / 1500) * 1.4 * sway;

      headRef.current?.setAttribute(
        "transform",
        `translate(${Math.sin(now / 2300) * 1.5 * sway} ${breathe * 0.7 + (nod + talk) * sway}) rotate(${tilt} 200 285)`
      );
      bodyRef.current?.setAttribute("transform", `translate(0 ${breathe * 0.5})`);
      eyesRef.current?.setAttribute("transform", `translate(${gaze.x} ${gaze.y})`);
      figureRef.current?.querySelectorAll("[data-lid]").forEach((node) => node.setAttribute("transform", `translate(0 ${lid * 15})`));
      browsRef.current?.setAttribute("transform", `translate(0 ${-brow})`);

      const paths = mouthPaths(mouth, smile);
      cavityRef.current?.setAttribute("d", paths.cavity);
      clipRef.current?.setAttribute("d", paths.cavity);
      upperRef.current?.setAttribute("d", paths.upper);
      lowerRef.current?.setAttribute("d", paths.lower);
      teethRef.current?.setAttribute("d", paths.teeth);

      frame = requestAnimationFrame(draw);
    };
    frame = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(frame);
  }, []);

  const initial = mouthPaths(REST, 0.6);
  const status = isSpeaking ? "Speaking" : thinking ? "Thinking" : listening ? "Listening" : "";

  return (
    <div className="relative w-full h-full overflow-hidden bg-[#d9d4cc]">
      <svg className="absolute inset-0 w-full h-full" viewBox="0 0 800 450" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
        <defs>
          <linearGradient id="iqWall" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor="#e9e4dc" />
            <stop offset="1" stopColor="#bdb8b0" />
          </linearGradient>
          <linearGradient id="iqSky" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor="#cfe3f2" />
            <stop offset="1" stopColor="#eef4f6" />
          </linearGradient>
          <filter id="iqBlur" x="-10%" y="-10%" width="120%" height="120%">
            <feGaussianBlur stdDeviation="4" />
          </filter>
        </defs>
        <rect width="800" height="450" fill="url(#iqWall)" />
        <g filter="url(#iqBlur)">
          <rect x="40" y="30" width="200" height="270" rx="4" fill="#8d8a86" />
          <rect x="48" y="38" width="184" height="254" fill="url(#iqSky)" />
          <path d="M48 230h40v-60h34v90h30v-120h38v80h42v72H48Z" fill="#a9bccb" />
          <path d="M138 38v254M48 160h184" stroke="#8d8a86" strokeWidth="6" />
          <rect x="560" y="90" width="210" height="10" fill="#8a6f55" />
          <rect x="560" y="200" width="210" height="10" fill="#8a6f55" />
          <path d="M578 90V42h16v48M598 90V52h14v38M616 90V36h18v54M660 200v-52h16v52M680 200v-44h14v44M698 200v-58h18v58" stroke="none" fill="#5f7385" />
          <rect x="690" y="62" width="44" height="28" rx="4" fill="#c0a27c" />
          <rect x="590" y="300" width="56" height="76" rx="8" fill="#b7795a" />
          <path d="M618 302c-50-30-52-78-30-92 22 14 34 50 30 92 4-54 26-86 54-90 6 36-18 72-54 90Z" fill="#5d7f5c" />
        </g>
      </svg>

      <svg
        ref={figureRef}
        className="absolute inset-0 w-full h-full"
        viewBox="0 0 400 420"
        preserveAspectRatio="xMidYMax meet"
        role="img"
        aria-label="AI interviewer"
      >
        <defs>
          <radialGradient id="iqSkin" cx="0.42" cy="0.36" r="0.72">
            <stop offset="0" stopColor="#f3cdb0" />
            <stop offset="0.65" stopColor="#e4ae8c" />
            <stop offset="1" stopColor="#c88a68" />
          </radialGradient>
          <linearGradient id="iqNeck" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor="#b87c5c" />
            <stop offset="0.6" stopColor="#dca583" />
          </linearGradient>
          <linearGradient id="iqHair" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor="#4a2f24" />
            <stop offset="0.55" stopColor="#2c1a15" />
            <stop offset="1" stopColor="#1b100d" />
          </linearGradient>
          <linearGradient id="iqSuit" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor="#35476a" />
            <stop offset="1" stopColor="#1c2740" />
          </linearGradient>
          <radialGradient id="iqIris" cx="0.5" cy="0.6" r="0.6">
            <stop offset="0" stopColor="#8a5a36" />
            <stop offset="1" stopColor="#3b2314" />
          </radialGradient>
          <clipPath id="iqEyeL">
            <path d="M149 181q16-13 32 0q-16 11-32 0Z" />
          </clipPath>
          <clipPath id="iqEyeR">
            <path d="M219 181q16-13 32 0q-16 11-32 0Z" />
          </clipPath>
          <clipPath id="iqMouth">
            <path ref={clipRef} d={initial.cavity} />
          </clipPath>
        </defs>

        <path d="M118 170C108 72 170 46 210 50c62 4 88 52 82 126-4 52 8 98 28 132-34 22-70 18-88 0H166c-22 20-58 20-84 0 30-40 40-84 36-138Z" fill="url(#iqHair)" />

        <g ref={bodyRef}>
          <path d="M168 232h64v80q-32 30-64 0Z" fill="url(#iqNeck)" />
          <path d="M40 420c4-70 24-98 72-112l56-22q32 48 64 0l56 22c48 14 68 42 72 112Z" fill="url(#iqSuit)" />
          <path d="M168 288q32 46 64 0l8 4-24 128h-32l-24-128Z" fill="#f6f2ec" />
          <path d="M168 286l-22 12 16 34-12 8 46 80h4l-30-108ZM232 286l22 12-16 34 12 8-46 80h-4l30-108Z" fill="#41557b" />
          <path d="M178 300q22 30 44 0" fill="none" stroke="#c9a24b" strokeWidth="1.6" />
          <circle cx="200" cy="316" r="3.5" fill="#d9b45f" />
        </g>

        <g ref={headRef}>
          <ellipse cx="126" cy="196" rx="11" ry="20" fill="#dca07e" />
          <ellipse cx="274" cy="196" rx="11" ry="20" fill="#dca07e" />
          <circle cx="126" cy="213" r="3.5" fill="#e8c46c" />
          <circle cx="274" cy="213" r="3.5" fill="#e8c46c" />
          <path d="M128 164c0-58 32-88 72-88s72 30 72 88c0 34-6 62-22 84-14 20-34 36-50 36s-36-16-50-36c-16-22-22-50-22-84Z" fill="url(#iqSkin)" />
          <ellipse cx="156" cy="216" rx="17" ry="10" fill="#d9826f" opacity="0.22" />
          <ellipse cx="244" cy="216" rx="17" ry="10" fill="#d9826f" opacity="0.22" />

          <g fill="#fbf7f3">
            <path d="M149 181q16-13 32 0q-16 11-32 0Z" />
            <path d="M219 181q16-13 32 0q-16 11-32 0Z" />
          </g>
          <g ref={eyesRef}>
            {[165, 235].map((x) => (
              <g key={x} clipPath={`url(#${x === 165 ? "iqEyeL" : "iqEyeR"})`}>
                <circle cx={x} cy="180" r="7.6" fill="url(#iqIris)" />
                <circle cx={x} cy="180" r="3.4" fill="#120a06" />
                <circle cx={x - 2.6} cy="177.4" r="1.9" fill="#fff" />
              </g>
            ))}
          </g>
          {[146, 216].map((x) => (
            <g key={x} clipPath={`url(#${x === 146 ? "iqEyeL" : "iqEyeR"})`}>
              <g data-lid="">
                <rect x={x} y="159" width="38" height="15" fill="#dba07f" />
                <path d={`M${x} 174h38`} stroke="#2c1a15" strokeWidth="2.4" />
              </g>
            </g>
          ))}
          <g fill="none" stroke="#2c1a15" strokeLinecap="round">
            <path d="M148 181q17-14 34 0M218 181q17-14 34 0" strokeWidth="2.6" />
            <path d="M153 187q12 6 24 0M223 187q12 6 24 0" strokeWidth="0.8" opacity="0.5" />
            <path d="M153 170q12-7 25-2M222 168q13-5 25 2" strokeWidth="0.9" opacity="0.35" />
          </g>
          <g ref={browsRef} fill="none" stroke="#3b251b" strokeWidth="4.2" strokeLinecap="round">
            <path d="M146 163q17-10 37-3" />
            <path d="M217 160q20-7 37 3" />
          </g>

          <path d="M203 184q1 20 8 32" fill="none" stroke="#bd8163" strokeWidth="2" strokeLinecap="round" opacity="0.55" />
          <path d="M188 219q4 7 12 6q8 1 12-6" fill="none" stroke="#a8694e" strokeWidth="2" strokeLinecap="round" />

          <path ref={cavityRef} d={initial.cavity} fill="#4d1c1c" />
          <path ref={teethRef} d={initial.teeth} fill="#f4eee6" clipPath="url(#iqMouth)" />
          <path ref={upperRef} d={initial.upper} fill="#a95556" />
          <path ref={lowerRef} d={initial.lower} fill="#bd6765" />

          <path d="M124 186c-12-86 30-132 82-130 46 0 80 34 72 126-8-40-14-60-30-76-22 22-66 34-100 34-12 10-20 24-24 46Z" fill="url(#iqHair)" />
          <path d="M150 122c34-4 66-20 82-46M140 116c10-30 34-48 62-50" fill="none" stroke="#7a5241" strokeWidth="2" opacity="0.45" />
        </g>

        <rect x="-200" y="392" width="800" height="28" fill="#7b5c43" />
        <rect x="-200" y="392" width="800" height="4" fill="#9a7758" />
        <g fill="#dfa885">
          <path d="M148 394c4-16 24-20 42-14l20 6c8 4 6 10-2 10Z" />
          <path d="M252 394c-4-18-26-22-44-14l-22 8c-6 4-4 8 4 8Z" />
        </g>
        <path d="M188 388l18 6M196 383l18 7" stroke="#c48a68" strokeWidth="1.4" fill="none" />
      </svg>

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
