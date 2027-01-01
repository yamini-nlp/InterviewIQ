"use client";
import Link from "next/link";
import { useState } from "react";
import { LandingHeader } from "@/components/layout/LandingHeader";

const samples = [
  {
    answer: "I’d say I’m pretty confident with system design, we mostly just followed the usual patterns.",
    reads: ["Positive wording, hedged delivery", "Representative speech act", "Goal: pass the screening", "Face-saving assertion"],
  },
  {
    answer: "Sorry, do you mean scaling the database or the whole service?",
    reads: ["Uncertain tone", "Directive, phrased as a question", "Goal: explore the role", "Expressing confusion"],
  },
  {
    answer: "That wasn’t my best. Can I try again and start with the trade-offs?",
    reads: ["Mildly negative, engaged", "Directive speech act", "Goal: demonstrate competence", "Committed retry"],
  },
];

const layers = [
  { key: "ASL", name: "Affective signal", tone: "bg-[#c9c4ff]", text: "A word-list pass plus a language model estimate sentiment, valence, arousal and affective masking. Your dominant facial expression and voice features can feed in." },
  { key: "PEL", name: "Pragmatics", tone: "bg-[#ffd0bd]", text: "Classifies the speech act (Searle’s five types) and checks for sarcasm and broken Gricean maxims, using recent turns as context." },
  { key: "GSTL", name: "Goal tracking", tone: "bg-[#bfeedd]", text: "Keeps a belief over five goals through a fixed, hand-set transition matrix and flags drift across the session." },
  { key: "IFL", name: "Intent fusion", tone: "bg-[#fbe7a1]", text: "Combines the other three into one of eight intent labels, with an entropy score that says how unsure the reading is." },
];

const intents = ["genuine answer", "face-saving assertion", "request for challenge", "expressing confusion", "sarcastic response", "seeking validation", "committed retry", "off-topic"];

const steps = [
  ["Set up", "Pick a role, paste the job description and optionally upload a resume. By default you get 4 technical, 3 behavioral and 3 scenario questions."],
  ["Answer", "The on-screen interviewer reads each question aloud. Reply by typing or speaking against a timer."],
  ["Get read", "The four layers analyse every answer and a live panel shows what they found."],
  ["Review", "Finish with a score out of 10, weak areas, topics to revisit, model answers and a PDF."],
];

const faqs = [
  ["How do practice and simulation differ?", "Practice gives a feedback card after each answer. Simulation keeps the interviewer to short replies, may ask one clarifying follow-up on an unclear answer, and scores you in the final report. The live analysis panel appears in both."],
  ["How does voice answering work?", "Where your browser supports it, you see live captions. Your recording is then transcribed by Whisper Large v3 on Groq. Press Done, say “that’s all” or “I’m done”, or let the timer end. Browser captions may send audio to your browser vendor."],
  ["What does the integrity monitor do?", "Switching tabs or leaving the window pauses the camera, microphone and timer until you return. Copy and paste, right-click, developer tools and inactivity are logged. These signals can be incomplete and do not prove cheating. Face count is not checked."],
  ["Which resume files work?", "PDF, DOCX, ODT, RTF, TXT, HTML or a photo, up to 4 MB. The first 5,000 characters are used."],
  ["What happens to my data?", "Sessions are deleted after 90 days, followed by their reports and analyses. In Settings you can export everything as a PDF or delete your account sooner."],
  ["How reliable are the scores?", "They are language-model judgements for practice, not a validated hiring rubric, and can vary between runs."],
];

const primary = "inline-block rounded-full bg-accent px-7 py-3.5 text-sm font-semibold text-white transition hover:bg-accent-light focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-white";
const h2 = "font-display text-3xl sm:text-5xl font-bold tracking-tight text-white";
const tile = "rounded-3xl border border-white/10 bg-white/[0.03] p-7";
const wrap = "mx-auto max-w-6xl px-6 py-20 scroll-mt-16";

export default function Home() {
  const [pick, setPick] = useState(0);
  const sample = samples[pick];

  return (
    <div className="min-h-screen overflow-x-hidden bg-night-950 font-sans text-[#b7bac6]">
      <LandingHeader />

      <section className="mx-auto max-w-6xl px-6 pb-20 pt-32">
        <h1 className="max-w-4xl font-display text-5xl font-extrabold leading-[1.02] tracking-tight text-white sm:text-7xl">
          Practise the interview. See how your answers come across.
        </h1>
        <p className="mt-6 max-w-2xl text-lg leading-relaxed">
          InterviewIQ writes questions for your target role, interviews you by voice or text, scores your answers and reads the intent behind them.
        </p>
        <div className="mt-8 flex flex-wrap items-center gap-5">
          <Link href="/register" className={primary}>Start session</Link>
          <Link href="/login" className="text-sm font-medium text-white underline underline-offset-4">Sign in</Link>
        </div>

        <div className="mt-14 rounded-[2rem] bg-[#eceaff] p-5 text-[#15152a] sm:p-8">
          <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Example answers">
            {samples.map((s, i) => (
              <button key={s.answer} onClick={() => setPick(i)} aria-pressed={pick === i} className={`rounded-full px-4 py-2 text-sm font-medium ${pick === i ? "bg-[#15152a] text-white" : "bg-white"}`}>
                Example {i + 1}
              </button>
            ))}
            <span className="ml-auto text-sm text-[#55556e]">Illustrative, not live output</span>
          </div>
          <p className="my-8 max-w-3xl font-display text-2xl font-semibold leading-snug sm:text-3xl" aria-live="polite">“{sample.answer}”</p>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {layers.map((l, i) => (
              <div key={l.key} className={`${l.tone} rounded-2xl p-4`}>
                <p className="text-sm font-medium">{l.name}</p>
                <p className="mt-3 font-display text-lg font-bold leading-tight">{sample.reads[i]}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      <section id="architecture" className={wrap}>
        <h2 className={h2}>Four layers read every answer</h2>
        <p className="mt-4 max-w-2xl">The Multi-Layer Intent Model (MLIM) runs on typed and spoken answers alike. If a model call fails, that layer shows a placeholder.</p>
        <div className="mt-10 divide-y divide-white/10 border-y border-white/10">
          {layers.map((l) => (
            <div key={l.key} className="grid gap-3 py-6 md:grid-cols-[14rem_1fr]">
              <h3 className="font-display text-xl font-bold text-white">
                <span className={`${l.tone} mr-3 inline-block h-3 w-3 rounded-full`} />
                {l.name} ({l.key})
              </h3>
              <p className="max-w-2xl leading-relaxed">{l.text}</p>
            </div>
          ))}
        </div>
        <ul className="mt-8 flex flex-wrap gap-2">
          {intents.map((i) => (
            <li key={i} className="rounded-full border border-white/15 px-4 py-2 text-sm text-white">{i}</li>
          ))}
        </ul>
      </section>

      <section id="capabilities" className={wrap}>
        <h2 className={h2}>What happens in the room</h2>
        <div className="mt-10 grid gap-4 md:grid-cols-6">
          <div className="relative min-h-[22rem] overflow-hidden rounded-3xl md:col-span-3 md:row-span-2">
            <img src="/interviewer.jpg" alt="The InterviewIQ on-screen interviewer" className="absolute inset-0 h-full w-full object-cover object-top" />
            <div className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/90 to-transparent p-7 pt-24">
              <h3 className="font-display text-xl font-bold text-white">An animated interviewer</h3>
              <p className="mt-2 text-sm text-white/80">Reads questions aloud using your browser’s speech voice, with mouth movement to match.</p>
            </div>
          </div>
          <div className={`${tile} md:col-span-3`}>
            <h3 className="font-display text-xl font-bold text-white">Voice or keyboard</h3>
            <p className="mt-2">Speak with live captions where supported, transcribed by Whisper Large v3, or just type.</p>
          </div>
          <div className={`${tile} md:col-span-3`}>
            <h3 className="font-display text-xl font-bold text-white">Expression reading</h3>
            <p className="mt-2">face-api.js estimates seven expressions in your browser and passes the reading to the affect layer.</p>
          </div>
          <div className={`${tile} md:col-span-2`}>
            <h3 className="font-display text-xl font-bold text-white">Practice mode</h3>
            <p className="mt-2">Score, strengths, weaknesses, a model answer and suggestions after each question.</p>
          </div>
          <div className={`${tile} md:col-span-2`}>
            <h3 className="font-display text-xl font-bold text-white">Simulation mode</h3>
            <p className="mt-2">Short interviewer replies and clarifying follow-ups, with scoring saved for the end.</p>
          </div>
          <div className={`${tile} md:col-span-2`}>
            <h3 className="font-display text-xl font-bold text-white">Plain-language insights</h3>
            <p className="mt-2">See how each answer came across, what to work on next and which answers deserve a second look.</p>
          </div>
        </div>
      </section>

      <section id="process" className={wrap}>
        <h2 className={h2}>From job description to report</h2>
        <ol className="mt-10 grid gap-8 md:grid-cols-4">
          {steps.map(([title, text], i) => (
            <li key={title} className="border-t-2 border-accent pt-5">
              <h3 className="font-display text-xl font-bold text-white">{i + 1}. {title}</h3>
              <p className="mt-2 text-sm leading-relaxed">{text}</p>
            </li>
          ))}
        </ol>
      </section>

      <section id="faq" className={wrap}>
        <h2 className={h2}>Questions</h2>
        <div className="mt-8 max-w-3xl divide-y divide-white/10">
          {faqs.map(([q, a]) => (
            <details key={q} className="py-5">
              <summary className="cursor-pointer font-medium text-white">{q}</summary>
              <p className="mt-3 leading-relaxed">{a}</p>
            </details>
          ))}
        </div>
      </section>

      <section className="mx-auto max-w-6xl px-6 pb-16">
        <div className="rounded-[2rem] bg-accent p-10 sm:p-14">
          <h2 className={h2}>Try your first answer</h2>
          <Link href="/register" className="mt-8 inline-block rounded-full bg-white px-7 py-3.5 text-sm font-semibold text-[#15152a]">Create account</Link>
        </div>
        <div className="mt-10 flex flex-wrap gap-6 text-sm">
          <span>Built with Next.js, FastAPI and Groq</span>
          <a href="https://github.com/yamini-nlp/InterviewIQ" className="underline underline-offset-4">Source code</a>
          <a href="https://www.techrxiv.org/doi/full/10.36227/techrxiv.177274129.99249714/v1" className="underline underline-offset-4">Preprint</a>
        </div>
      </section>
    </div>
  );
}
