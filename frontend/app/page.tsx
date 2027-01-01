"use client";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import {
  ArrowRight, GitBranch, Target, Activity, Eye, Shield, Mic, Check, ChevronDown,
  Volume2, MessageSquare, FileCheck2, Radio, ClipboardList, BarChart3, FileText, Lightbulb, Lock,
} from "lucide-react";
import { LandingHeader } from "@/components/layout/LandingHeader";

const mlimLayers = [
  {
    id: "01", label: "ASL", name: "Affective Signal Layer",
    desc: "Valence-arousal extraction, sentiment polarity classification, emotional uncertainty estimation, and affective masking detection across voice transcripts and typed responses.",
    color: "#a78bfa",
    tags: ["Valence", "Arousal", "Masking Detection", "Sentiment Polarity"],
  },
  {
    id: "02", label: "PEL", name: "Pragmatic Encoding Layer",
    desc: "Austin/Searle speech act classification, Gricean maxim-violation analysis, sarcasm detection, and pragmatic inversion flagging, resolved against the prior conversation turns.",
    color: "#60a5fa",
    tags: ["Speech Acts", "Sarcasm", "Gricean Maxims", "Pragmatic Inversion"],
  },
  {
    id: "03", label: "GSTL", name: "Goal-State Tracking Layer",
    desc: "Hidden Markov belief estimator tracking evolving candidate goals across the full session via a Bayesian update over a fixed transition matrix — detecting drift, trajectory shifts, and stress escalation.",
    color: "#34d399",
    tags: ["HMM Belief", "Goal Drift", "Trajectory", "Engagement"],
  },
  {
    id: "04", label: "IFL", name: "Intent Fusion Layer",
    desc: "Fuses ASL, PEL, and GSTL outputs with longitudinal session history into a final intent label across 8 categories, with entropy-based uncertainty scoring and automatic clarification triggering.",
    color: "#fb923c",
    tags: ["Signal Fusion", "Intent Prediction", "Entropy", "Clarification Gate"],
  },
];

const interviewerFeatures = [
  { icon: Volume2, title: "Speaks every question aloud", desc: "A lip-synced animated avatar reads each question through your browser's speech synthesis, mouth and gaze moving in real time." },
  { icon: Mic, title: "Listens to your real voice", desc: "Answer out loud. Groq Whisper Large v3 transcribes your recording when you finish and feeds it straight into the evaluation pipeline." },
  { icon: Eye, title: "Watches your expressions", desc: "Your webcam feed is read continuously across 7 emotion classes, fused alongside what you actually say." },
  { icon: MessageSquare, title: "Follows up when unsure", desc: "In Simulation mode, if your answer's intent is ambiguous, the interviewer asks a targeted clarification instead of moving on blind." },
];

const capabilities = [
  { icon: Activity, title: "Real-Time Affect Engine", desc: "Valence-arousal estimation, stress indicators, and affective-masking detection computed on every submitted answer.", accent: "#a78bfa" },
  { icon: Eye, title: "Facial Expression Analysis", desc: "Live detection across 7 emotion classes via face-api.js, fused into the MLIM affective pipeline alongside your typed or spoken answer.", accent: "#60a5fa" },
  { icon: GitBranch, title: "Goal-State Belief Tracker", desc: "An HMM belief distribution maintained across the full interview session, tracking goal drift and trajectory shifts turn by turn.", accent: "#34d399" },
  { icon: Shield, title: "Session Integrity Monitor", desc: "Tab-switch, window-blur, copy-paste, right-click, and DevTools detection, with camera/mic suspension and an integrity score in your final report.", accent: "#fb923c" },
  { icon: Mic, title: "Whisper Voice Transcription", desc: "Groq Whisper Large v3 transcribes your recorded answer and feeds the identical text into the same MLIM pipeline as typed responses.", accent: "#f472b6" },
  { icon: Target, title: "Entropy Clarification Gate", desc: "In Simulation mode, when IFL uncertainty crosses the threshold, the interviewer asks a targeted follow-up instead of moving on blind.", accent: "#38bdf8" },
  { icon: FileText, title: "Resume-Aware Questions", desc: "Upload a resume in common document or photo formats and the questions draw on your background as well as the job description.", accent: "#a78bfa" },
  { icon: Lightbulb, title: "Plain-Language Insights", desc: "See how each answer came across, what to work on next and which answers are worth a second look.", accent: "#60a5fa" },
  { icon: Lock, title: "Your Data, Your Call", desc: "Export everything tied to your account as a PDF, or delete the account and its sessions from Settings.", accent: "#34d399" },
];

const intents = [
  { label: "genuine_answer", pct: 64, color: "#10b981" },
  { label: "face_saving_assertion", pct: 14, color: "#f59e0b" },
  { label: "seeking_validation", pct: 11, color: "#a78bfa" },
  { label: "expressing_confusion", pct: 7, color: "#fb923c" },
  { label: "committed_retry", pct: 4, color: "#60a5fa" },
];

const modes = [
  {
    name: "Practice Mode", color: "#34d399", icon: ClipboardList,
    tagline: "Learn as you go",
    points: [
      "Structured feedback card after every single answer",
      "See your MLIM read on tone, clarity, and confidence immediately",
      "Type or speak against a timer, and skip a question if you need to",
    ],
  },
  {
    name: "Simulation Mode", color: "#fb923c", icon: Radio,
    tagline: "Feel the real thing",
    points: [
      "Interviewer stays neutral — brief acknowledgements only",
      "No mid-session scores, though the live analysis panel stays visible",
      "Full evaluation and report generated only once you finish",
    ],
  },
];

const steps = [
  { n: "01", title: "Configure your session", desc: "Select your target role, paste the job description and optionally upload your resume. By default you get 4 technical, 3 behavioral and 3 scenario questions.", color: "#6c63ff" },
  { n: "02", title: "AI interviewer takes over", desc: "An animated avatar reads each question aloud through your browser's speech synthesis, with mouth movement synced to speech. Camera and microphone activate for the session.", color: "#a78bfa" },
  { n: "03", title: "Answer by voice or text", desc: "Speak naturally into your mic or type your answer. Live captions appear where your browser supports them, and Groq Whisper Large v3 transcribes the recording when you finish. Both inputs feed the identical MLIM pipeline.", color: "#60a5fa" },
  { n: "04", title: "MLIM pipeline processes", desc: "ASL and PEL run first. GSTL updates the HMM goal belief state. IFL fuses every signal with your session history into a final intent label.", color: "#34d399" },
  { n: "05", title: "Live analytics refresh", desc: "The live panel shows each layer’s reading. Practice mode also scores your answer, while Simulation mode saves scoring for the end.", color: "#fb923c" },
  { n: "06", title: "Report generated", desc: "Your session closes with a full breakdown: overall score, weak areas, recommended topics, per-question detail, and an MLIM summary — exportable as PDF.", color: "#f472b6" },
];

const reportHighlights = [
  { icon: BarChart3, label: "Overall Score", value: "8.2/10" },
  { icon: Shield, label: "Integrity Score", value: "93%" },
  { icon: Target, label: "Weak Areas", value: "3 flagged" },
  { icon: FileCheck2, label: "Export", value: "PDF ready" },
];

const faqs = [
  { q: "What is MLIM?", a: "Multi-Layer Intent Modeling is a 4-layer pipeline that processes each answer through an Affective Signal Layer, Pragmatic Encoding Layer, Goal-State Tracking Layer, and Intent Fusion Layer to infer the communicative intent behind what's being said — not just surface sentiment." },
  { q: "Is there an actual AI interviewer, or just text analysis?", a: "There's a live animated interviewer avatar that speaks every question aloud with synced mouth movement, listens to your voice via Whisper transcription, and watches your facial expressions through your webcam — MLIM runs underneath that live session, not instead of it." },
  { q: "How is this different from basic sentiment analysis?", a: "MLIM extracts valence-arousal vectors, detects affective masking, classifies speech acts using Austin/Searle theory, maintains an HMM belief state over your goals across the session, and fuses all of it with entropy-based uncertainty scoring. Sentiment analysis gives you positive or negative. MLIM gives you intent." },
  { q: "What happens if I switch tabs during an interview?", a: "Camera and microphone are suspended immediately, the event is logged, and you'll see a warning. Tab switches, window blur, copy-paste, and DevTools access all count toward your integrity score in the final report." },
  { q: "Can I answer by voice?", a: "Yes. Groq Whisper Large v3 transcribes your recorded audio and feeds it directly into the same MLIM evaluation pipeline as a typed answer." },
  { q: "What's the difference between Practice and Simulation mode?", a: "Practice mode gives you a structured feedback card after every answer. Simulation mode behaves like a real interviewer — brief acknowledgements only, no hints — and evaluates everything at once when the session ends." },
  { q: "Can I use my resume?", a: "Yes. Upload a PDF, DOCX, ODT, RTF, TXT, HTML file or a photo up to 4 MB. The first 5,000 characters are used to tailor your questions." },
  { q: "How long is my data kept?", a: "Sessions are deleted after 90 days, followed by their reports and analyses. From Settings you can export your data as a PDF or delete your account at any time." },
  { q: "Do I need to create an account?", a: "Yes. Accounts keep your sessions, reports, and MLIM analytics isolated to you." },
];

function AnimatedCounter({ target, suffix = "" }: { target: number; suffix?: string }) {
  const [count, setCount] = useState(0);
  const ref = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    const obs = new IntersectionObserver(([e]) => {
      if (e.isIntersecting) {
        let start = 0;
        const step = target / 40;
        const t = setInterval(() => {
          start += step;
          if (start >= target) { setCount(target); clearInterval(t); }
          else setCount(Math.floor(start));
        }, 30);
        obs.disconnect();
      }
    }, { threshold: 0.5 });
    if (ref.current) obs.observe(ref.current);
    return () => obs.disconnect();
  }, [target]);
  return <span ref={ref}>{count}{suffix}</span>;
}

export default function Home() {
  const [openFaq, setOpenFaq] = useState<number | null>(null);
  const [activeLayer, setActiveLayer] = useState(0);

  useEffect(() => {
    const t = setInterval(() => setActiveLayer((i) => (i + 1) % 4), 2800);
    return () => clearInterval(t);
  }, []);

  return (
    <div className="min-h-screen bg-night-950 overflow-x-hidden font-sans">
      <LandingHeader />

      <section
        className="relative pt-40 pb-24 px-6 overflow-hidden"
        style={{
          backgroundImage: "radial-gradient(ellipse 800px 420px at 15% 0%, rgba(108,99,255,0.14), transparent 60%)",
        }}
      >
        <div
          aria-hidden="true"
          className="absolute inset-0 pointer-events-none"
          style={{
            backgroundImage: "linear-gradient(rgba(255,255,255,0.05) 1px, transparent 1px), linear-gradient(90deg, rgba(255,255,255,0.05) 1px, transparent 1px)",
            backgroundSize: "56px 56px",
            maskImage: "radial-gradient(ellipse at 50% 20%, black, transparent 72%)",
            WebkitMaskImage: "radial-gradient(ellipse at 50% 20%, black, transparent 72%)",
          }}
        />
        <div aria-hidden="true" className="absolute -top-24 right-0 h-[30rem] w-[30rem] rounded-full pointer-events-none blur-3xl" style={{ background: "rgba(56,189,248,0.10)" }} />
        <div className="relative z-10 max-w-7xl mx-auto grid lg:grid-cols-[1.05fr_1fr] gap-16 items-center">
          <div>
            <div className="flex items-center gap-2 mb-6">
              <span className="w-1.5 h-1.5 rounded-full bg-[#6c63ff]" />
              <span className="text-[11px] font-mono uppercase tracking-[0.2em]" style={{ color: "#8b85ff" }}>
                Performance analytics, built in
              </span>
            </div>

            <h1 className="font-display font-extrabold text-white leading-[0.98] tracking-tight" style={{ fontSize: "clamp(3rem, 7vw, 5.5rem)" }}>
              InterviewIQ
            </h1>

            <p className="font-display font-semibold mt-4 text-xl sm:text-2xl tracking-tight bg-clip-text text-transparent bg-gradient-to-r from-[#a78bfa] via-[#60a5fa] to-[#34d399]">
              A live AI interviewer that reads the answer behind your answer.
            </p>

            <p className="font-sans mt-6 max-w-md text-base leading-relaxed" style={{ color: "#9ca3af" }}>
              Practise for a specific role with an on-screen interviewer. Answer by voice or text, get scored feedback, and see the tone, speech act, goal and intent behind each answer through the MLIM pipeline.
            </p>

            <div className="mt-9 flex flex-col sm:flex-row items-start sm:items-center gap-4">
              <a
                href="/register"
                className="group inline-flex items-center gap-2 px-7 py-3.5 rounded-xl font-sans font-semibold text-white text-sm transition-all duration-200 hover:-translate-y-0.5 bg-accent"
                style={{ boxShadow: "0 0 40px rgba(108,99,255,0.3), 0 4px 16px rgba(0,0,0,0.4)" }}
              >
                Start session
                <ArrowRight size={15} className="transition-transform duration-200 group-hover:translate-x-1" />
              </a>
              <Link
                href="/login"
                className="font-sans text-sm font-medium transition-colors"
                style={{ color: "#e5e7eb" }}
              >
                Sign in →
              </Link>
            </div>

            <div className="mt-12 flex flex-wrap items-center gap-x-6 gap-y-2">
              {["4-layer intent model", "7 emotion classes", "Live voice & camera"].map((t) => (
                <span key={t} className="text-xs font-mono" style={{ color: "#6b7280" }}>{t}</span>
              ))}
            </div>
          </div>

          <div className="relative">
            <div className="rounded-3xl p-6 transition-transform duration-500 lg:[transform:perspective(1400px)_rotateY(-7deg)_rotateX(2deg)] lg:hover:[transform:none] motion-reduce:transition-none" style={{ background: "#0d0e14", border: "1px solid rgba(255,255,255,0.08)", boxShadow: "0 30px 80px -20px rgba(0,0,0,0.6)" }}>
              <div className="flex items-center justify-between mb-6">
                <span className="text-xs font-semibold text-white">Session report</span>
                <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-full" style={{ background: "rgba(108,99,255,0.1)", border: "1px solid rgba(108,99,255,0.2)" }}>
                  <span className="w-1.5 h-1.5 rounded-full bg-[#6c63ff] animate-pulse" />
                  <span className="text-[9px] font-mono uppercase tracking-widest" style={{ color: "#a78bfa" }}>Live session</span>
                </div>
              </div>

              <p className="text-[10px] font-mono uppercase tracking-widest mb-3" style={{ color: "#9ca3af" }}>Illustrative preview</p>
              <div className="flex items-center gap-6 mb-6">
                <div className="relative w-24 h-24 flex-shrink-0">
                  <svg viewBox="0 0 100 100" className="w-24 h-24 -rotate-90">
                    <circle cx="50" cy="50" r="42" fill="none" stroke="rgba(255,255,255,0.08)" strokeWidth="8" />
                    <circle cx="50" cy="50" r="42" fill="none" stroke="#6c63ff" strokeWidth="8" strokeLinecap="round" strokeDasharray="216 264" pathLength={264} />
                  </svg>
                  <div className="absolute inset-0 flex flex-col items-center justify-center">
                    <span className="text-xl font-display font-bold text-white">8.2</span>
                    <span className="text-[9px] font-mono" style={{ color: "#6b7280" }}>/ 10</span>
                  </div>
                </div>
                <div className="flex-1 space-y-2.5">
                  <div className="flex items-center justify-between">
                    <span className="text-[11px]" style={{ color: "#9ca3af" }}>Integrity score</span>
                    <span className="text-[11px] font-mono font-semibold" style={{ color: "#34d399" }}>93%</span>
                  </div>
                  <div className="flex items-center justify-between">
                    <span className="text-[11px]" style={{ color: "#9ca3af" }}>Weak areas flagged</span>
                    <span className="text-[11px] font-mono font-semibold" style={{ color: "#fb923c" }}>3</span>
                  </div>
                  <div className="flex items-center justify-between">
                    <span className="text-[11px]" style={{ color: "#9ca3af" }}>Questions answered</span>
                    <span className="text-[11px] font-mono font-semibold text-white">10 / 10</span>
                  </div>
                </div>
              </div>

              <div className="rounded-2xl p-4 mb-4" style={{ background: "rgba(255,255,255,0.02)", border: "1px solid rgba(255,255,255,0.06)" }}>
                <div className="flex items-center justify-between mb-3">
                  <span className="text-[10px] font-mono uppercase tracking-widest" style={{ color: "#6b7280" }}>Example score trend</span>
                  <Activity size={12} style={{ color: "#6c63ff" }} />
                </div>
                <svg viewBox="0 0 240 70" className="w-full h-14">
                  <polyline points="0,58 48,46 96,50 144,30 192,22 240,8" fill="none" stroke="#6c63ff" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" />
                  <circle cx="0" cy="58" r="3" fill="#6c63ff" />
                  <circle cx="240" cy="8" r="3" fill="#6c63ff" />
                </svg>
                <div className="flex items-center justify-between mt-1">
                  <span className="text-[9px] font-mono" style={{ color: "#6b7280" }}>Session 1</span>
                  <span className="text-[9px] font-mono" style={{ color: "#6b7280" }}>Session 5</span>
                </div>
              </div>

              <div className="space-y-3">
                {[
                  { label: "Technical knowledge", pct: 85 },
                  { label: "Communication", pct: 78 },
                ].map((row) => (
                  <div key={row.label}>
                    <div className="flex items-center justify-between mb-1">
                      <span className="text-[11px]" style={{ color: "#b0b4bd" }}>{row.label}</span>
                      <span className="text-[11px] font-mono" style={{ color: "#6b7280" }}>{row.pct}%</span>
                    </div>
                    <div className="h-1 rounded-full overflow-hidden" style={{ background: "rgba(255,255,255,0.05)" }}>
                      <div className="h-full rounded-full" style={{ width: `${row.pct}%`, background: "#6c63ff" }} />
                    </div>
                  </div>
                ))}
              </div>
            </div>

            <div className="absolute -bottom-5 -left-5 rounded-2xl px-4 py-3 hidden sm:flex items-center gap-2" style={{ background: "#0d0e14", border: "1px solid rgba(255,255,255,0.08)", boxShadow: "0 20px 50px -15px rgba(0,0,0,0.6)" }}>
              <Check size={13} style={{ color: "#34d399" }} />
              <span className="text-[11px] font-medium text-white">Report exported as PDF</span>
            </div>
          </div>
        </div>
      </section>

      <section id="interviewer" className="py-28 px-6 max-w-7xl mx-auto">
        <div className="grid lg:grid-cols-2 gap-16 items-center">
          <div>
            <span className="text-[10px] font-mono uppercase tracking-[0.2em] block mb-5" style={{ color: "#6c63ff" }}>Meet Your Interviewer</span>
            <h2 className="font-display font-bold text-white mb-5 leading-tight" style={{ fontSize: "clamp(1.8rem, 3vw, 2.5rem)" }}>
              This isn&apos;t a form.<br />
              <span style={{ color: "#6c63ff" }}>It&apos;s an interview.</span>
            </h2>
            <p className="leading-relaxed mb-8" style={{ color: "#9ca3af", fontSize: "0.95rem" }}>
              An animated avatar runs the session end to end — reading each question aloud, waiting on your spoken or typed answer, and reacting in real time. Your camera and microphone stay active the whole way through.
            </p>
            <div className="space-y-4">
              {interviewerFeatures.map((f) => (
                <div key={f.title} className="flex items-start gap-4">
                  <div className="w-9 h-9 rounded-xl flex items-center justify-center flex-shrink-0" style={{ background: "rgba(108,99,255,0.12)", border: "1px solid rgba(108,99,255,0.22)" }}>
                    <f.icon size={15} style={{ color: "#8b85ff" }} />
                  </div>
                  <div>
                    <h3 className="font-display font-semibold text-white text-sm mb-1">{f.title}</h3>
                    <p className="text-xs leading-relaxed" style={{ color: "#9ca3af" }}>{f.desc}</p>
                  </div>
                </div>
              ))}
            </div>
          </div>

          <div className="rounded-3xl p-10 flex flex-col items-center justify-center" style={{ background: "rgba(255,255,255,0.02)", border: "1px solid rgba(255,255,255,0.06)" }}>
            <div className="relative w-full max-w-sm aspect-[4/5] overflow-hidden rounded-2xl" style={{ boxShadow: "0 30px 80px -30px rgba(108,99,255,0.6)" }}>
              <img src="/interviewer.jpg" alt="The InterviewIQ on-screen interviewer" className="h-full w-full object-cover object-top" />
            </div>
            <div className="mt-8 flex items-center gap-2 px-4 py-1.5 rounded-full" style={{ background: "rgba(108,99,255,0.1)", border: "1px solid rgba(108,99,255,0.2)" }}>
              <span className="w-1.5 h-1.5 rounded-full bg-[#6c63ff] animate-pulse" />
              <span className="text-[10px] font-mono uppercase tracking-widest" style={{ color: "#a78bfa" }}>Speaking now</span>
            </div>
            <p className="mt-5 text-xs text-center leading-relaxed max-w-xs" style={{ color: "#6b7280" }}>
              &ldquo;Tell me about a time you had to push back on a technical decision.&rdquo;
            </p>
          </div>
        </div>
      </section>

      <div className="max-w-7xl mx-auto px-6">
        <div style={{ height: "1px", background: "linear-gradient(90deg, transparent, rgba(108,99,255,0.2), transparent)" }} />
      </div>

      <section id="modes" className="py-28 px-6 max-w-6xl mx-auto">
        <div className="text-center mb-16">
          <span className="text-[10px] font-mono uppercase tracking-[0.2em] block mb-5" style={{ color: "#6c63ff" }}>Two Ways To Train</span>
          <h2 style={{ fontSize: "clamp(1.8rem, 3vw, 2.5rem)" }} className="font-display font-bold text-white leading-tight">
            Practice mode to learn.<br />Simulation mode to prove it.
          </h2>
        </div>
        <div className="grid md:grid-cols-2 gap-6">
          {modes.map((m) => (
            <div key={m.name} className="rounded-2xl p-8" style={{ background: "rgba(255,255,255,0.02)", border: `1px solid ${m.color}25` }}>
              <div className="flex items-center gap-3 mb-2">
                <div className="w-10 h-10 rounded-xl flex items-center justify-center" style={{ background: `${m.color}15`, border: `1px solid ${m.color}30` }}>
                  <m.icon size={17} style={{ color: m.color }} />
                </div>
                <div>
                  <h3 className="font-display font-semibold text-white text-base">{m.name}</h3>
                  <span className="text-[11px] font-mono" style={{ color: m.color }}>{m.tagline}</span>
                </div>
              </div>
              <div className="space-y-3 mt-6">
                {m.points.map((p) => (
                  <div key={p} className="flex items-start gap-3">
                    <div className="w-5 h-5 rounded-full flex items-center justify-center flex-shrink-0 mt-0.5" style={{ background: `${m.color}15`, border: `1px solid ${m.color}30` }}>
                      <Check size={10} style={{ color: m.color }} />
                    </div>
                    <span className="text-sm" style={{ color: "#b0b4bd" }}>{p}</span>
                  </div>
                ))}
              </div>
            </div>
          ))}
        </div>
      </section>

      <section id="architecture" className="py-28 px-6 max-w-7xl mx-auto">
        <div className="grid lg:grid-cols-2 gap-16 items-stretch">
          <div className="lg:sticky lg:top-28 h-full flex flex-col justify-between">
            <div>
              <span className="text-[10px] font-mono uppercase tracking-[0.2em] block mb-5" style={{ color: "#6c63ff" }}>Running Underneath</span>
              <h2 className="font-display font-bold text-white mb-5 leading-tight" style={{ fontSize: "clamp(1.8rem, 3vw, 2.5rem)" }}>
                <span className="block">The 4-Layer</span>
                <span className="block" style={{ color: "#6c63ff" }}>Intent Pipeline</span>
              </h2>
              <p className="leading-relaxed mb-8" style={{ color: "#9ca3af", fontSize: "0.95rem" }}>
                Every spoken or typed answer in your interview passes through all four layers. ASL and PEL run first, then GSTL updates the HMM belief state, and IFL fuses everything into a final intent prediction with entropy-based uncertainty scoring.
              </p>
              <div className="space-y-3">
                {[
                  "ASL and PEL run on the fast gpt-oss-20b model for low latency",
                  "HMM belief state persisted across the full session",
                  "Entropy threshold triggers a clarification question in Simulation mode",
                  "IFL fuses every layer with your recent session history",
                ].map((item) => (
                  <div key={item} className="flex items-start gap-3">
                    <div className="w-5 h-5 rounded-full flex items-center justify-center flex-shrink-0 mt-0.5" style={{ background: "rgba(108,99,255,0.15)", border: "1px solid rgba(108,99,255,0.3)" }}>
                      <Check size={10} style={{ color: "#6c63ff" }} />
                    </div>
                    <span className="text-sm" style={{ color: "#b0b4bd" }}>{item}</span>
                  </div>
                ))}
              </div>
            </div>
            <div className="rounded-2xl p-6 mt-10 hidden lg:block" style={{ background: "rgba(255,255,255,0.02)", border: "1px solid rgba(255,255,255,0.06)" }}>
              <div className="flex items-center gap-2 mb-3">
                <span className="w-1.5 h-1.5 rounded-full bg-[#6c63ff] animate-pulse" />
                <span className="text-[10px] font-mono uppercase tracking-widest" style={{ color: "#6b7280" }}>Pipeline Summary</span>
              </div>
              <p className="text-xs leading-relaxed" style={{ color: "#9ca3af" }}>
                Four layers, one continuous read on every answer — from raw affect to a fused, entropy-scored intent label.
              </p>
            </div>
          </div>

          <div className="space-y-3 flex flex-col">
            {mlimLayers.map((layer, i) => {
              const active = activeLayer === i;
              return (
                <div
                  key={layer.id}
                  onClick={() => setActiveLayer(i)}
                  className="rounded-2xl p-5 cursor-pointer transition-all duration-300 flex-1"
                  style={{
                    background: active ? `linear-gradient(135deg, ${layer.color}0a 0%, rgba(255,255,255,0.02) 100%)` : "rgba(255,255,255,0.02)",
                    border: `1px solid ${active ? layer.color + "30" : "rgba(255,255,255,0.06)"}`,
                    transform: active ? "translateX(4px)" : "translateX(0)",
                  }}
                >
                  <div className="flex items-start gap-4">
                    <div className="flex-shrink-0">
                      <div className="w-10 h-10 rounded-xl flex items-center justify-center font-mono font-bold text-xs" style={{ background: `${layer.color}15`, border: `1px solid ${layer.color}25`, color: layer.color }}>
                        {layer.id}
                      </div>
                    </div>
                    <div className="flex-1 min-w-0">
                      <div className="flex items-center justify-between mb-1">
                        <div className="flex items-center gap-2">
                          <span className="text-[10px] font-mono font-bold" style={{ color: layer.color }}>{layer.label}</span>
                          <span className="text-sm font-semibold text-white">{layer.name}</span>
                        </div>
                        {active && <span className="w-1.5 h-1.5 rounded-full animate-pulse" style={{ background: layer.color }} />}
                      </div>
                      {active && (
                        <div>
                          <p className="text-xs leading-relaxed mb-3" style={{ color: "#9ca3af" }}>{layer.desc}</p>
                          <div className="flex flex-wrap gap-1.5">
                            {layer.tags.map((tag) => (
                              <span key={tag} className="text-[9px] font-mono px-2 py-0.5 rounded-full" style={{ background: `${layer.color}10`, border: `1px solid ${layer.color}20`, color: layer.color }}>
                                {tag}
                              </span>
                            ))}
                          </div>
                        </div>
                      )}
                    </div>
                  </div>
                </div>
              );
            })}

            <div className="rounded-2xl p-4 mt-2" style={{ background: "rgba(255,255,255,0.02)", border: "1px solid rgba(255,255,255,0.06)" }}>
              <div className="flex items-center gap-2 mb-3">
                <span className="w-1.5 h-1.5 rounded-full bg-[#6c63ff] animate-pulse" />
                <span className="text-[9px] font-mono uppercase tracking-widest" style={{ color: "#6b7280" }}>IFL Output — Sample Intent Distribution</span>
              </div>
              <div className="space-y-2">
                {intents.map((intent) => (
                  <div key={intent.label} className="flex items-center gap-3">
                    <span className="text-[9px] font-mono w-36 flex-shrink-0" style={{ color: "#9ca3af" }}>{intent.label}</span>
                    <div className="flex-1 h-1 rounded-full overflow-hidden" style={{ background: "rgba(255,255,255,0.05)" }}>
                      <div className="h-full rounded-full transition-all duration-700" style={{ width: `${intent.pct}%`, background: intent.color }} />
                    </div>
                    <span className="text-[9px] font-mono w-6 text-right" style={{ color: intent.color }}>{intent.pct}%</span>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>
      </section>

      <div className="max-w-7xl mx-auto px-6">
        <div style={{ height: "1px", background: "linear-gradient(90deg, transparent, rgba(108,99,255,0.2), transparent)" }} />
      </div>

      <section id="capabilities" className="py-28 px-6 max-w-7xl mx-auto">
        <div className="max-w-2xl mb-16">
          <span className="text-[10px] font-mono uppercase tracking-[0.2em] block mb-5" style={{ color: "#6c63ff" }}>Capabilities</span>
          <h2 style={{ fontSize: "clamp(1.8rem, 3vw, 2.5rem)" }} className="font-display font-bold text-white mb-5 leading-tight">
            Every layer of intelligence,<br />running on your interview.
          </h2>
          <p style={{ color: "#9ca3af", fontSize: "0.95rem" }} className="leading-relaxed">
            From facial expression to pragmatic speech acts — the full analysis stack activates live during your session.
          </p>
        </div>

        <div className="grid md:grid-cols-2 lg:grid-cols-3 gap-px" style={{ background: "rgba(255,255,255,0.06)", borderRadius: "1.25rem", overflow: "hidden" }}>
          {capabilities.map((cap) => (
            <div key={cap.title} className="group p-7 transition-all duration-300 hover:z-10 relative" style={{ background: "#08090c" }}>
              <div className="absolute inset-0 opacity-0 group-hover:opacity-100 transition-opacity duration-300 pointer-events-none" style={{ background: `radial-gradient(ellipse at 30% 30%, ${cap.accent}08, transparent 70%)` }} />
              <div className="relative">
                <div className="w-9 h-9 rounded-xl flex items-center justify-center mb-5" style={{ background: `${cap.accent}15`, border: `1px solid ${cap.accent}20` }}>
                  <cap.icon size={15} style={{ color: cap.accent }} />
                </div>
                <h3 className="font-display font-semibold text-white mb-2 text-sm">{cap.title}</h3>
                <p className="text-xs leading-relaxed" style={{ color: "#9ca3af" }}>{cap.desc}</p>
              </div>
            </div>
          ))}
        </div>
      </section>

      <div className="max-w-7xl mx-auto px-6">
        <div style={{ height: "1px", background: "linear-gradient(90deg, transparent, rgba(108,99,255,0.2), transparent)" }} />
      </div>

      <section id="process" className="py-28 px-6 max-w-5xl mx-auto">
        <div className="text-center mb-16">
          <span className="text-[10px] font-mono uppercase tracking-[0.2em] block mb-5" style={{ color: "#6c63ff" }}>Process</span>
          <h2 style={{ fontSize: "clamp(1.8rem, 3vw, 2.5rem)" }} className="font-display font-bold text-white leading-tight">
            From job description<br />to full assessment report.
          </h2>
        </div>

        <div className="grid md:grid-cols-2 gap-6">
          {steps.map((step) => (
            <div key={step.n} className="flex gap-5 p-6 rounded-2xl transition-all duration-200 hover:border-white/10" style={{ background: "rgba(255,255,255,0.02)", border: "1px solid rgba(255,255,255,0.05)" }}>
              <div className="flex-shrink-0 w-9 h-9 rounded-xl flex items-center justify-center font-mono font-bold text-xs" style={{ background: `${step.color}15`, border: `1px solid ${step.color}25`, color: step.color }}>
                {step.n}
              </div>
              <div>
                <h3 className="font-display font-semibold text-white text-sm mb-1.5">{step.title}</h3>
                <p className="text-xs leading-relaxed" style={{ color: "#9ca3af" }}>{step.desc}</p>
              </div>
            </div>
          ))}
        </div>
      </section>

      <section id="report" className="py-28 px-6 max-w-5xl mx-auto">
        <div className="grid lg:grid-cols-2 gap-16 items-center">
          <div>
            <span className="text-[10px] font-mono uppercase tracking-[0.2em] block mb-5" style={{ color: "#6c63ff" }}>The Payoff</span>
            <h2 style={{ fontSize: "clamp(1.8rem, 3vw, 2.5rem)" }} className="font-display font-bold text-white mb-5 leading-tight">
              Walk away with a<br />graded interview report.
            </h2>
            <p className="leading-relaxed mb-6" style={{ color: "#9ca3af", fontSize: "0.95rem" }}>
              Every session closes with an overall score, an integrity score, per-question detail, flagged weak areas, recommended topics to revisit, and a full MLIM summary — exportable as a PDF.
            </p>
            <Link href="/register">
              <button
                className="group inline-flex items-center gap-2 px-6 py-3 rounded-xl font-sans font-semibold text-white text-sm transition-all duration-200 hover:-translate-y-0.5 bg-accent"
                style={{ boxShadow: "0 0 40px rgba(108,99,255,0.3), 0 4px 16px rgba(0,0,0,0.4)" }}
              >
                Create your first report
                <ArrowRight size={15} className="transition-transform duration-200 group-hover:translate-x-1" />
              </button>
            </Link>
          </div>
          <div className="rounded-2xl p-6" style={{ background: "rgba(255,255,255,0.02)", border: "1px solid rgba(255,255,255,0.06)" }}>
            <p className="text-[10px] font-mono uppercase tracking-widest mb-4" style={{ color: "#9ca3af" }}>Illustrative example, not real results</p>
            <div className="grid grid-cols-2 gap-4">
              {reportHighlights.map((r) => (
                <div key={r.label} className="rounded-xl p-4" style={{ background: "rgba(255,255,255,0.02)", border: "1px solid rgba(255,255,255,0.06)" }}>
                  <r.icon size={14} style={{ color: "#8b85ff" }} className="mb-3" />
                  <div className="text-white font-display font-bold text-lg mb-0.5">{r.value}</div>
                  <div className="text-[10px] font-mono uppercase tracking-widest" style={{ color: "#6b7280" }}>{r.label}</div>
                </div>
              ))}
            </div>
          </div>
        </div>
      </section>

      <section className="py-20 px-6" style={{ background: "rgba(255,255,255,0.02)", borderTop: "1px solid rgba(255,255,255,0.05)", borderBottom: "1px solid rgba(255,255,255,0.05)" }}>
        <div className="max-w-5xl mx-auto grid grid-cols-2 md:grid-cols-4 gap-8 text-center">
          {[
            { target: 4, suffix: "", label: "MLIM Layers", sub: "ASL · PEL · GSTL · IFL" },
            { target: 8, suffix: "", label: "Intent Labels", sub: "Fused by the IFL layer" },
            { target: 7, suffix: "", label: "Expressions", sub: "face-api.js detection" },
            { target: 2, suffix: "", label: "Groq Models", sub: "gpt-oss-20b · gpt-oss-120b" },
          ].map((m) => (
            <div key={m.label}>
              <div style={{ color: "#6c63ff" }} className="font-display font-extrabold text-5xl leading-none mb-2">
                <AnimatedCounter target={m.target} suffix={m.suffix} />
              </div>
              <div className="font-semibold text-white text-sm mb-1">{m.label}</div>
              <div className="text-[11px] font-mono" style={{ color: "#6b7280" }}>{m.sub}</div>
            </div>
          ))}
        </div>
      </section>

      <section id="faq" className="py-28 px-6 max-w-3xl mx-auto">
        <div className="text-center mb-14">
          <span className="text-[10px] font-mono uppercase tracking-[0.2em] block mb-5" style={{ color: "#6c63ff" }}>FAQ</span>
          <h2 style={{ fontSize: "clamp(1.8rem, 3vw, 2.2rem)" }} className="font-display font-bold text-white">Common questions</h2>
        </div>
        <div className="space-y-2">
          {faqs.map((faq, i) => (
            <div key={i} className="rounded-xl overflow-hidden transition-all duration-200" style={{ background: "rgba(255,255,255,0.02)", border: `1px solid ${openFaq === i ? "rgba(108,99,255,0.2)" : "rgba(255,255,255,0.05)"}` }}>
              <button onClick={() => setOpenFaq(openFaq === i ? null : i)} className="w-full px-6 py-4 flex items-center justify-between text-left gap-4">
                <span className="text-sm font-medium text-white">{faq.q}</span>
                <ChevronDown size={15} className={`flex-shrink-0 transition-transform duration-200 ${openFaq === i ? "rotate-180" : ""}`} style={{ color: "#6b7280" }} />
              </button>
              {openFaq === i && (
                <div className="px-6 pb-5">
                  <p className="text-sm leading-relaxed" style={{ color: "#b0b4bd" }}>{faq.a}</p>
                </div>
              )}
            </div>
          ))}
        </div>
      </section>

      <section className="py-20 px-6 max-w-5xl mx-auto">
        <div className="relative rounded-2xl p-14 text-center overflow-hidden" style={{ background: "rgba(108,99,255,0.04)", border: "1px solid rgba(108,99,255,0.15)" }}>
          <div className="absolute inset-0 pointer-events-none" style={{ background: "radial-gradient(ellipse at 50% 0%, rgba(108,99,255,0.1), transparent 70%)" }} />
          <div className="relative">
            <div className="inline-flex items-center gap-2 mb-6 px-4 py-1.5 rounded-full" style={{ background: "rgba(108,99,255,0.1)", border: "1px solid rgba(108,99,255,0.2)" }}>
              <span className="w-1 h-1 rounded-full bg-[#6c63ff] animate-pulse" />
              <span className="text-[10px] font-mono uppercase tracking-widest" style={{ color: "#a78bfa" }}>10 questions per session by default</span>
            </div>
            <h2 style={{ fontSize: "clamp(1.6rem, 3vw, 2.2rem)" }} className="font-display font-bold text-white mb-4 leading-tight">
              Ready to face your AI interviewer?
            </h2>
            <p className="mb-10 text-sm leading-relaxed max-w-lg mx-auto" style={{ color: "#9ca3af" }}>
              Create an account and start your first session. Watch the interviewer speak, listen, and read your intent across all four MLIM layers, live.
            </p>
            <div className="flex flex-col sm:flex-row items-center justify-center gap-4">
              <Link href="/register">
                <button className="group flex items-center gap-2.5 px-8 py-3.5 rounded-xl font-semibold text-white transition-all duration-200 hover:-translate-y-0.5" style={{ background: "linear-gradient(135deg, #6c63ff, #8b85ff)", boxShadow: "0 0 40px rgba(108,99,255,0.3), 0 4px 16px rgba(0,0,0,0.4)" }}>
                  Create Account <ArrowRight size={15} className="transition-transform group-hover:translate-x-0.5" />
                </button>
              </Link>
              <Link href="/login">
                <button className="px-8 py-3.5 rounded-xl font-medium text-sm transition-all duration-200 hover:border-white/15" style={{ border: "1px solid rgba(255,255,255,0.08)", color: "#9ca3af", background: "transparent" }}>
                  Already have an account? Sign in
                </button>
              </Link>
            </div>
          </div>
        </div>
      </section>
    </div>
  );
}
