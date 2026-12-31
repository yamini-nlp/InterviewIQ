"use client";
import { cleanText } from "@/lib/clean-text";
import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { getReport, generateReport, downloadReportPDF } from "@/lib/api";
import { Report } from "@/types";
import { Card, CardHeader, CardTitle } from "@/components/ui/Card";
import { Badge, Progress } from "@/components/ui/Badge";
import { scoreColor } from "@/lib/utils";
import { Button } from "@/components/ui/Button";
import { useToast } from "@/hooks/useToast";
import { MLIMReportSection } from "@/components/mlim/MLIMReportSection";
import {
  Download, BookOpen, Target, TrendingUp, Loader2, ChevronDown, ChevronUp,
  MessageCircle, ShieldAlert, Gauge, Brain, Lightbulb,
} from "lucide-react";

const SENTIMENT_VARIANT: Record<string, "success" | "warning" | "error" | "default"> = {
  confident: "success",
  calm: "success",
  stressed: "warning",
  anxious: "warning",
  uncertain: "warning",
  evasive: "error",
  cheated: "error",
  neutral: "default",
};

export default function ReportPage() {
  const { id } = useParams();
  const { toast } = useToast();
  const [report, setReport] = useState<Report | null>(null);
  const [loading, setLoading] = useState(true);
  const [exporting, setExporting] = useState(false);
  const [generating, setGenerating] = useState(false);
  const [expandedIndex, setExpandedIndex] = useState<number | null>(null);

  useEffect(() => {
    getReport(id as string)
      .then((r) => { setReport(r); setLoading(false); })
      .catch(() => setLoading(false));
  }, [id]);

  const regenerate = async () => {
    setGenerating(true);
    try {
      setReport(await generateReport(id as string));
    } catch (err) {
      toast({
        title: "Could not generate report",
        description: err instanceof Error ? err.message : "Please try again.",
        variant: "error",
      });
    } finally {
      setGenerating(false);
    }
  };

  const exportPDF = async () => {
    setExporting(true);
    try {
      const blob = await downloadReportPDF(id as string);
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `InterviewIQ_Report_${id}.pdf`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
    } catch (err) {
      toast({
        title: "Export failed",
        description: err instanceof Error ? err.message : "Please try again.",
        variant: "error",
      });
    } finally {
      setExporting(false);
    }
  };

  if (loading) return (
    <div className="min-h-screen bg-neutral-50 flex items-center justify-center">
      <Loader2 className="animate-spin text-accent" size={32} />
    </div>
  );
  if (!report) return (
    <div className="min-h-screen bg-neutral-50 flex flex-col items-center justify-center gap-4 text-neutral-500">
      <p>No report is available for this session yet.</p>
      <div className="flex gap-2">
        <Button onClick={regenerate} disabled={generating}>
          {generating && <Loader2 size={14} className="animate-spin" />}
          {generating ? "Generating..." : "Generate Report"}
        </Button>
        <Button variant="outline" onClick={() => window.location.reload()} disabled={generating}>
          Retry Loading
        </Button>
      </div>
    </div>
  );

  const integrity = report.integrity_summary;

  return (
    <div className="min-h-screen bg-neutral-50">
      <main className="pt-24 pb-16 px-6 max-w-5xl mx-auto">
        <div className="flex items-center justify-between mb-8">
          <div>
            <h1 className="font-display text-3xl font-bold">Interview Report</h1>
            <p className="text-neutral-500 mt-1">{report.completed_questions} of {report.total_questions} questions completed</p>
          </div>
          <div className="flex gap-2">
            {(report.not_scored_questions ?? 0) > 0 && (
              <Button onClick={regenerate} disabled={generating}>
                {generating && <Loader2 size={14} className="animate-spin" />}
                {generating ? "Scoring..." : "Retry Scoring"}
              </Button>
            )}
            <Button onClick={exportPDF} variant="outline" disabled={exporting}>
              {exporting ? <Loader2 size={14} className="animate-spin" /> : <Download size={14} />}
              {exporting ? "Preparing PDF..." : "Export PDF"}
            </Button>
          </div>
        </div>

        <div id="report-content" className="space-y-6">
          <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
            <Card className="md:col-span-2 flex flex-col items-center justify-center text-center py-8">
              <p className="text-neutral-500 text-sm mb-2">Overall Score</p>
              <p className={`font-display text-7xl font-bold ${scoreColor(report.overall_score)}`}>
                {report.overall_score ?? "—"}
              </p>
              <p className="text-neutral-500 text-sm mt-1">out of 10</p>
              {report.hiring_recommendation && (
                <Badge className="mt-3" variant={
                  report.hiring_recommendation === "Strong Hire" || report.hiring_recommendation === "Hire"
                    ? "success" : report.hiring_recommendation === "Maybe" ? "warning" : "error"
                } text={report.hiring_recommendation} />
              )}
            </Card>
            <Card className="md:col-span-2 flex flex-col justify-center gap-2 text-sm text-neutral-600">
              <p className="font-medium text-neutral-800">Coverage</p>
              <p>Scored: {report.scored_questions ?? report.completed_questions} of {report.total_questions}</p>
              <p>Skipped (counted as 0): {report.skipped_questions ?? 0}</p>
              <p>Not scored (left out of the score): {report.not_scored_questions ?? 0}</p>
            </Card>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {(["technical_knowledge", "communication"] as const).map((key) => {
              const val = report.category_scores[key];
              return (
                <Card key={key} className="flex items-center gap-4 py-4">
                  <div className="flex-1">
                    <p className="text-sm capitalize text-neutral-500 mb-1.5">{key.replace(/_/g, " ")}</p>
                    <Progress value={val ?? 0} />
                  </div>
                  <span className={`font-display font-bold text-lg ${scoreColor(val)}`}>
                    {val === null ? "Not assessed" : val.toFixed(1)}
                  </span>
                </Card>
              );
            })}
          </div>

          {integrity && (
            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2 text-accent">
                  <ShieldAlert size={14} /> Integrity & Session Behavior (advisory)
                </CardTitle>
              </CardHeader>
              <p className="text-xs text-neutral-500 mb-3">
                Reported by your browser. These signals can be incomplete or altered and do not prove cheating.
              </p>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
                <div className="bg-neutral-100 rounded-xl p-3 text-center">
                  <p className="text-[10px] text-neutral-500 uppercase tracking-wider mb-1">Integrity Score</p>
                  <p className={`font-display font-bold text-xl ${scoreColor(integrity.integrity_score / 10)}`}>
                    {integrity.integrity_score}
                  </p>
                </div>
                <div className="bg-neutral-100 rounded-xl p-3 text-center">
                  <p className="text-[10px] text-neutral-500 uppercase tracking-wider mb-1">Tab Switches</p>
                  <p className="font-display font-bold text-xl text-neutral-900">{integrity.tab_switches}</p>
                </div>
                <div className="bg-neutral-100 rounded-xl p-3 text-center">
                  <p className="text-[10px] text-neutral-500 uppercase tracking-wider mb-1">Cheating Signals</p>
                  <p className="font-display font-bold text-xl text-neutral-900">{integrity.cheating_detection_count}</p>
                </div>
                <div className="bg-neutral-100 rounded-xl p-3 text-center">
                  <p className="text-[10px] text-neutral-500 uppercase tracking-wider mb-1">Total Flags</p>
                  <p className="font-display font-bold text-xl text-neutral-900">{integrity.total_violations}</p>
                </div>
              </div>
            </Card>
          )}

          {(report.overall_sentiment || report.overall_intent) && (
            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2 text-accent">
                  <Brain size={14} /> Overall Sentiment & Intent — Entire Session
                </CardTitle>
              </CardHeader>
              <div className="space-y-3">
                {report.overall_sentiment && (
                  <p className="text-sm text-neutral-700 leading-relaxed">
                    <span className="font-semibold text-neutral-900">Sentiment: </span>
                    {report.overall_sentiment}
                  </p>
                )}
                {report.overall_intent && (
                  <p className="text-sm text-neutral-700 leading-relaxed">
                    <span className="font-semibold text-neutral-900">Intent: </span>
                    {report.overall_intent}
                  </p>
                )}
              </div>
            </Card>
          )}

          <MLIMReportSection sessionId={id as string} />

          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2 text-error-500">
                  <Target size={14} /> Areas of Improvement
                </CardTitle>
              </CardHeader>
              <ul className="space-y-2">
                {report.weak_areas.map((a, i) => (
                  <li key={i} className="text-sm text-neutral-600 flex gap-2">
                    <span className="text-error-500 mt-0.5">•</span>{a}
                  </li>
                ))}
              </ul>
            </Card>
            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2 text-accent">
                  <BookOpen size={14} /> Study Topics
                </CardTitle>
              </CardHeader>
              <ul className="space-y-2">
                {report.recommended_topics.map((t, i) => (
                  <li key={i} className="text-sm text-neutral-600 flex gap-2">
                    <span className="text-accent">→</span>{t}
                  </li>
                ))}
              </ul>
            </Card>
            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2 text-success-500">
                  <TrendingUp size={14} /> Improvements
                </CardTitle>
              </CardHeader>
              <ul className="space-y-2">
                {report.suggested_improvements.map((s, i) => (
                  <li key={i} className="text-sm text-neutral-600 flex gap-2">
                    <span className="text-success-500">✓</span>{s}
                  </li>
                ))}
              </ul>
            </Card>
          </div>

          <div className="grid grid-cols-1 gap-4">
            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2 text-accent">
                  <MessageCircle size={14} /> How to Improve Communication Skills
                </CardTitle>
              </CardHeader>
              <ul className="space-y-2">
                {report.communication_improvement.map((c, i) => (
                  <li key={i} className="text-sm text-neutral-600 flex gap-2">
                    <span className="text-accent mt-0.5">•</span>{c}
                  </li>
                ))}
              </ul>
            </Card>
          </div>

          {report.brutal_assessment && (
            <Card className="border border-warning-500/30 bg-warning-500/5">
              <CardHeader>
                <CardTitle className="flex items-center gap-2 text-warning-600">
                  <Gauge size={14} /> Honest, Brutal Assessment
                </CardTitle>
              </CardHeader>
              <p className="text-sm text-neutral-700 leading-relaxed">{report.brutal_assessment}</p>
            </Card>
          )}

          <Card>
            <CardHeader><CardTitle>Question Breakdown</CardTitle></CardHeader>
            <div className="space-y-3">
              {report.question_breakdown.map((q, i) => (
                <div key={i} className="border border-neutral-200 rounded-xl overflow-hidden">
                  <button
                    onClick={() => setExpandedIndex(expandedIndex === i ? null : i)}
                    className="w-full text-left p-4 hover:bg-neutral-100 transition-colors"
                  >
                    <div className="flex items-start justify-between gap-4">
                      <div className="flex items-start gap-3 flex-1">
                        <span className="text-xs text-neutral-500 font-mono mt-0.5 flex-shrink-0">Q{i + 1}</span>
                        <p className="text-sm text-neutral-800 leading-relaxed">{q.question}</p>
                      </div>
                      <div className="flex items-center gap-2 flex-shrink-0">
                        <Badge text={q.category} type="category" />
                        <Badge text={q.difficulty} type="difficulty" />
                        <span className={`font-bold text-sm min-w-[40px] text-right ${scoreColor(q.score)}`}>
                          {q.score === null ? "Not scored" : `${q.score}/10`}
                        </span>
                        {expandedIndex === i
                          ? <ChevronUp size={14} className="text-neutral-500" />
                          : <ChevronDown size={14} className="text-neutral-500" />
                        }
                      </div>
                    </div>
                  </button>

                  {expandedIndex === i && (
                    <div className="border-t border-neutral-200 p-4 space-y-4 bg-neutral-100">
                      <div>
                        <p className="text-xs font-medium text-accent mb-2">Your Answer</p>
                        <div className="bg-neutral-100 rounded-xl p-4 border border-neutral-200">
                          <p className="text-sm text-neutral-800 leading-relaxed whitespace-pre-wrap">{cleanText(q.answer)}</p>
                        </div>
                      </div>

                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-xs text-neutral-500">Result:</span>
                        <Badge text={q.correctness} type="correctness" />
                        {q.sentiment && (
                          <>
                            <span className="text-xs text-neutral-500 ml-2">Sentiment:</span>
                            <Badge text={q.sentiment} variant={SENTIMENT_VARIANT[q.sentiment] ?? "default"} />
                          </>
                        )}
                      </div>

                      {q.intent && (
                        <p className="text-sm text-neutral-600">
                          <span className="font-medium text-neutral-800">Intent detected: </span>
                          {q.intent.replace(/_/g, " ")}
                        </p>
                      )}

                      {q.answer_tips?.length > 0 && (
                        <div>
                          <p className="text-xs font-medium text-accent mb-2 flex items-center gap-1.5">
                            <Lightbulb size={12} /> How This Question Should Be Answered
                          </p>
                          <ul className="space-y-1.5">
                            {q.answer_tips.map((tip, ti) => (
                              <li key={ti} className="text-sm text-neutral-600 flex gap-2">
                                <span className="text-accent mt-0.5">•</span>{tip}
                              </li>
                            ))}
                          </ul>
                        </div>
                      )}

                      {q.ideal_answer && (
                        <div>
                          <p className="text-xs font-medium text-success-600 mb-2">
                            Ideal Answer That Scores Well & Impresses the Interviewer
                          </p>
                          <div className="bg-success-500/5 rounded-xl p-4 border border-success-500/20">
                            <p className="text-sm text-neutral-800 leading-relaxed whitespace-pre-wrap">{cleanText(q.ideal_answer)}</p>
                          </div>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              ))}
            </div>
          </Card>
        </div>
      </main>
    </div>
  );
}
