"use client";
import { useEffect, useState } from "react";
import { InsightCharts } from "@/components/mlim/InsightCharts";
import { Button } from "@/components/ui/Button";
import { cleanText } from "@/lib/clean-text";
import { getEscalations, updateEscalation } from "@/lib/mlim-api";
import { MLIMAnalysis, MLIMEscalation } from "@/types/mlim";

const STYLES: Record<string, { title: string; meaning: string; tip: string }> = {
  genuine_answer: {
    title: "A direct answer",
    meaning: "You answered the question in a straightforward way.",
    tip: "Make it stronger with a real example and the result you achieved.",
  },
  face_saving_assertion: {
    title: "Covering a gap",
    meaning: "It sounded as if you were protecting yourself where you were unsure.",
    tip: "Say what you know, what you don't, and how you would find out.",
  },
  request_for_challenge: {
    title: "Ready for more",
    meaning: "It sounded as if you wanted a harder question.",
    tip: "Show that depth by explaining the trade-offs in your answer.",
  },
  expressing_confusion: {
    title: "Unsure about the question",
    meaning: "It sounded as if the question or topic was unclear to you.",
    tip: "It is fine to ask the interviewer to explain or repeat the question.",
  },
  sarcastic_response: {
    title: "Possibly sarcastic",
    meaning: "Some wording could be read as sarcasm.",
    tip: "Keep a sincere, professional tone.",
  },
  seeking_validation: {
    title: "Looking for reassurance",
    meaning: "It sounded as if you were checking whether you were right.",
    tip: "State your answer confidently, then stop.",
  },
  committed_retry: {
    title: "Trying again",
    meaning: "You showed that you wanted another go at it.",
    tip: "Restart with your main point first.",
  },
  off_topic: {
    title: "Off the question",
    meaning: "The answer moved away from what was asked.",
    tip: "Repeat the question in your head and answer it in your first sentence.",
  },
  pasted_answer: {
    title: "Pasted text",
    meaning: "The text was pasted in, so it doesn't show how you would answer.",
    tip: "Answer in your own words to get useful feedback.",
  },
};

const GOALS: Record<string, string> = {
  demonstrate_competence: "Showing what you know",
  seek_feedback: "Looking for feedback",
  pass_screening: "Getting through the screening",
  build_confidence: "Building your confidence",
  explore_role: "Learning about the role",
};

const TRENDS: Record<string, string> = {
  improving: "Getting better",
  declining: "Slipping a little",
  stable: "Steady",
  volatile: "Up and down",
  insufficient_data: "Too early to tell",
};

const readable = (key: string) => key.replace(/_/g, " ");
const styleOf = (label: string) =>
  STYLES[label] ?? { title: readable(label), meaning: "", tip: "Answer the question directly, with an example." };
const goalOf = (goal: string) => GOALS[goal] ?? readable(goal);
const toneOf = (valence: number) => (valence > 0.2 ? "Positive" : valence < -0.2 ? "Negative" : "Neutral");
const energyOf = (arousal: number) => (arousal < 0.35 ? "Calm" : arousal < 0.65 ? "Lively" : "Intense");
const average = (values: number[]) => values.reduce((sum, v) => sum + v, 0) / values.length;

function Stat({ label, value, help }: { label: string; value: string; help: string }) {
  return (
    <div className="glass rounded-2xl p-5">
      <p className="text-sm text-neutral-500">{label}</p>
      <p className="font-display text-2xl font-bold text-neutral-900 my-1">{value}</p>
      <p className="text-xs text-neutral-500">{help}</p>
    </div>
  );
}

export function PlainInsights({
  sessionId,
  analyses,
  loading,
}: {
  sessionId: string;
  analyses: MLIMAnalysis[];
  loading: boolean;
}) {
  const [flags, setFlags] = useState<MLIMEscalation[]>([]);
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    getEscalations()
      .then((items) => !cancelled && setFlags(items.filter((i) => i.session_id === sessionId)))
      .catch(() => !cancelled && setError("Flagged answers couldn't be loaded."));
    return () => {
      cancelled = true;
    };
  }, [sessionId]);

  const review = async (id: string) => {
    try {
      await updateEscalation(id, "resolved");
      setFlags((items) => items.filter((i) => i.id !== id));
    } catch {
      setError("That couldn't be saved. Please try again.");
    }
  };

  if (loading) return <p className="text-sm text-neutral-500">Loading your results...</p>;
  if (analyses.length === 0) {
    return (
      <div className="glass rounded-2xl p-6 text-sm text-neutral-500">
        There is nothing to show yet. Answer at least one question in this interview and come back.
      </div>
    );
  }

  const total = analyses.length;
  const direct = analyses.filter((a) => a.ifl.intent_label === "genuine_answer").length;
  const latest = analyses[total - 1].gstl;
  const labels = Array.from(new Set(analyses.map((a) => a.ifl.intent_label))).filter((l) => l !== "genuine_answer");

  return (
    <div className="space-y-6">
      <div className="glass rounded-2xl p-6 text-sm text-neutral-600">
        This page shows how your answers <strong>came across</strong>, based on the words you used. These are computer
        estimates to help you practise. They are not marks and not a hiring decision, and they can be wrong.
      </div>

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <Stat label="Direct answers" value={`${direct} of ${total}`} help="Answers that tackled the question head on." />
        <Stat label="Tone of your words" value={toneOf(average(analyses.map((a) => a.asl.valence)))} help="Positive, neutral or negative wording." />
        <Stat label="Energy of your words" value={energyOf(average(analyses.map((a) => a.asl.arousal)))} help="How calm or intense your wording was." />
        <Stat label="Progress" value={TRENDS[latest.session_trajectory] ?? "Too early to tell"} help="How things changed as you went on." />
      </div>

      <InsightCharts
        analyses={analyses}
        titleOf={(label) => styleOf(label).title}
        goalOf={goalOf}
        toneOf={toneOf}
        energyOf={energyOf}
      />

      <section className="glass rounded-2xl p-6">
        <h2 className="font-display text-lg font-bold mb-3">What to work on next</h2>
        <ul className="list-disc pl-5 space-y-2 text-sm text-neutral-600">
          {(labels.length ? labels : ["genuine_answer"]).map((label) => (
            <li key={label}>{styleOf(label).tip}</li>
          ))}
        </ul>
        <p className="mt-3 text-sm text-neutral-500">
          Your main aim appeared to be: {goalOf(latest.dominant_goal)}.
        </p>
      </section>

      <section className="space-y-4">
        <h2 className="font-display text-lg font-bold">Answer by answer</h2>
        {analyses.map((a, index) => {
          const style = styleOf(a.ifl.intent_label);
          return (
            <article key={a.id} className="glass rounded-2xl p-6 text-sm space-y-3">
              <p className="text-neutral-500">Answer {index + 1}</p>
              <h3 className="font-medium text-neutral-900">{a.question_text}</h3>
              <div>
                <p className="text-base font-semibold text-accent">{style.title}</p>
                <p className="text-neutral-600">{style.meaning}</p>
              </div>
              <div className="flex flex-wrap gap-2 text-xs text-neutral-600">
                <span className="rounded-lg border border-neutral-200 px-2 py-1">Tone: {toneOf(a.asl.valence)}</span>
                <span className="rounded-lg border border-neutral-200 px-2 py-1">Energy: {energyOf(a.asl.arousal)}</span>
                <span className="rounded-lg border border-neutral-200 px-2 py-1">
                  {a.ifl.entropy > 1.5 ? "Mixed signals, so treat this with caution" : "Fairly clear reading"}
                </span>
              </div>
              <p className="text-neutral-600">
                <strong>Tip:</strong> {style.tip}
              </p>
              <details className="text-neutral-500">
                <summary className="cursor-pointer">See what you wrote or said</summary>
                <p className="mt-2 whitespace-pre-wrap">{cleanText(a.utterance)}</p>
              </details>
            </article>
          );
        })}
      </section>

      {flags.length > 0 && (
        <section className="glass rounded-2xl p-6">
          <h2 className="font-display text-lg font-bold mb-1">Worth a second look</h2>
          <p className="text-sm text-neutral-500 mb-3">The system was unsure or noticed signs of difficulty here.</p>
          <ul className="space-y-3">
            {flags.map((item) => (
              <li key={item.id} className="flex flex-wrap items-center justify-between gap-2 text-sm">
                <span>{styleOf(item.intent_label).title}</span>
                <Button variant="outline" size="sm" onClick={() => review(item.id)}>
                  Mark as reviewed
                </Button>
              </li>
            ))}
          </ul>
        </section>
      )}

      {error && <p role="alert" className="text-sm text-error-500">{error}</p>}
    </div>
  );
}
