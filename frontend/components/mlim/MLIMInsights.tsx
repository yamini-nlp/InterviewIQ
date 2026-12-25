"use client";
import { useEffect, useState } from "react";
import { Button } from "@/components/ui/Button";
import { explainAnalysis, getEscalations, getMIComparison, getUserMIComparison, updateEscalation } from "@/lib/mlim-api";
import { MLIMAnalysis, MLIMComparison, MLIMEscalation, MLIMExplanation } from "@/types/mlim";

const message = (e: unknown) => (e instanceof Error ? e.message : "Request failed");

export function MLIMInsights({ sessionId, analyses }: { sessionId: string; analyses: MLIMAnalysis[] }) {
  const [escalations, setEscalations] = useState<MLIMEscalation[]>([]);
  const [comparison, setComparison] = useState<MLIMComparison | null>(null);
  const [comparisonNote, setComparisonNote] = useState("");
  const [overall, setOverall] = useState<MLIMComparison | null>(null);
  const [explanation, setExplanation] = useState<MLIMExplanation | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    setComparison(null);
    setComparisonNote("");
    setExplanation(null);
    setError("");
    getEscalations()
      .then((items) => !cancelled && setEscalations(items.filter((i) => i.session_id === sessionId)))
      .catch((e) => !cancelled && setError(message(e)));
    getMIComparison(sessionId)
      .then((result) => !cancelled && setComparison(result))
      .catch((e) => !cancelled && setComparisonNote(message(e)));
    getUserMIComparison()
      .then((result) => !cancelled && setOverall(result))
      .catch(() => !cancelled && setOverall(null));
    return () => {
      cancelled = true;
    };
  }, [sessionId]);

  const resolve = async (id: string, status: "resolved" | "dismissed") => {
    try {
      await updateEscalation(id, status);
      setEscalations((items) => items.filter((i) => i.id !== id));
    } catch (e) {
      setError(message(e));
    }
  };

  const explain = async (id: string) => {
    try {
      setExplanation(await explainAnalysis(id));
    } catch (e) {
      setError(message(e));
    }
  };

  return (
    <div className="space-y-6">
      {error && <p className="text-sm text-error-500">{error}</p>}

      <section className="glass rounded-2xl p-6">
        <h2 className="font-display text-lg font-bold mb-3">Open escalations</h2>
        {escalations.length === 0 ? (
          <p className="text-sm text-neutral-500">No open escalations for this session.</p>
        ) : (
          <ul className="space-y-3">
            {escalations.map((item) => (
              <li key={item.id} className="flex flex-wrap items-center justify-between gap-2 text-sm">
                <span>
                  {item.reason.replace(/_/g, " ")} · {item.intent_label.replace(/_/g, " ")}
                </span>
                <span className="flex gap-2">
                  <Button variant="outline" size="sm" onClick={() => resolve(item.id, "resolved")}>Resolve</Button>
                  <Button variant="ghost" size="sm" onClick={() => resolve(item.id, "dismissed")}>Dismiss</Button>
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="glass rounded-2xl p-6">
        <h2 className="font-display text-lg font-bold mb-3">Sentiment only vs. full signal</h2>
        {comparison ? (
          <p className="text-sm text-neutral-600">
            Mutual information: {comparison.mi_sentiment_only.toFixed(3)} (sentiment only) vs.{" "}
            {comparison.mi_full_signal.toFixed(3)} (full signal), across {comparison.sample_size} answers.
          </p>
        ) : (
          <p className="text-sm text-neutral-500">{comparisonNote || "Loading..."}</p>
        )}
        {overall && (
          <p className="text-sm text-neutral-600 mt-2">
            All sessions: {overall.mi_sentiment_only.toFixed(3)} (sentiment only) vs.{" "}
            {overall.mi_full_signal.toFixed(3)} (full signal), across {overall.sample_size} answers. Small random
            noise is added when more than one session is included.
          </p>
        )}
      </section>

      <section className="glass rounded-2xl p-6">
        <h2 className="font-display text-lg font-bold mb-3">Explain an answer</h2>
        {analyses.length === 0 && <p className="text-sm text-neutral-500">No analyses yet.</p>}
        <div className="flex flex-wrap gap-2 mb-3">
          {analyses.map((a, i) => (
            <Button key={a.id} variant="outline" size="sm" onClick={() => explain(a.id)}>
              Answer {i + 1}
            </Button>
          ))}
        </div>
        {explanation && (
          <div className="space-y-2 text-sm">
            <ul className="space-y-1">
              {explanation.attributions.map((a) => (
                <li key={a.feature} className="flex justify-between gap-3">
                  <span>{a.feature.replace(/_/g, " ")}</span>
                  <span className="font-mono">{a.contribution.toFixed(3)}</span>
                </li>
              ))}
            </ul>
            <p className="text-neutral-600">{explanation.counterfactual}</p>
          </div>
        )}
      </section>
    </div>
  );
}
