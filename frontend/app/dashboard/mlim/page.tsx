"use client";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { Button } from "@/components/ui/Button";
import { useSessionAnalyses } from "@/hooks/useMLIM";
import {
  ValenceArousalPlot,
  GoalBeliefAreaChart,
  EntropyLineChart,
  FailureModeTimeline,
} from "@/components/mlim/MLIMAnalyticsCharts";
import { MLIMInsights } from "@/components/mlim/MLIMInsights";
import { AlertTriangle, ChevronRight, Loader2 } from "lucide-react";
import { getSessions } from "@/lib/api";
import { formatDate } from "@/lib/utils";
import { Session } from "@/types";
import Link from "next/link";

function SessionPicker() {
  const [sessions, setSessions] = useState<Session[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    getSessions()
      .then((data) => {
        if (!cancelled) setSessions(data.sessions);
      })
      .catch((e) => {
        if (!cancelled) setError(e instanceof Error ? e.message : "Couldn't load your sessions.");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  if (loading) {
    return (
      <div className="flex items-center justify-center py-20">
        <Loader2 className="animate-spin text-accent" />
      </div>
    );
  }

  if (error) {
    return (
      <div className="glass rounded-2xl p-6 flex items-center gap-3 text-sm text-error-500">
        <AlertTriangle size={16} />
        {error}
      </div>
    );
  }

  if (sessions.length === 0) {
    return (
      <div className="glass rounded-2xl p-6 text-sm text-neutral-500">
        No sessions yet.{" "}
        <Link href="/setup" className="text-primary-500 underline">
          Start an interview
        </Link>{" "}
        to see MLIM analytics.
      </div>
    );
  }

  return (
    <ul className="space-y-2">
      {sessions.map((session) => (
        <li key={session.id}>
          <Link
            href={`/dashboard/mlim?session=${session.id}`}
            className="glass rounded-2xl p-4 flex items-center justify-between gap-3 hover:border-primary-500/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-500"
          >
            <span className="min-w-0">
              <span className="block truncate font-medium text-neutral-900">{session.job_role}</span>
              <span className="block text-xs text-neutral-500">
                {formatDate(session.created_at)} · {session.mode}
              </span>
            </span>
            <ChevronRight size={16} className="shrink-0 text-neutral-400" />
          </Link>
        </li>
      ))}
    </ul>
  );
}

function MLIMDashboardContent() {
  const searchParams = useSearchParams();
  const sessionId = searchParams.get("session");
  const { analyses, loading, error } = useSessionAnalyses(sessionId);

  return (
    <div className="min-h-screen bg-neutral-50">
      <div className="pt-8 pb-16 px-6 max-w-5xl mx-auto">
        <div className="flex items-center justify-between mb-8">
          <div>
            <h1 className="font-display text-3xl font-bold">MLIM Analytics</h1>
            <p className="text-neutral-500 mt-1">
              {sessionId ? `Session ${sessionId}` : "Select a session to view MLIM analytics"}
            </p>
          </div>
          <Link href="/dashboard">
            <Button variant="outline" size="sm">Back to Dashboard</Button>
          </Link>
        </div>

        {!sessionId ? (
          <SessionPicker />
        ) : error ? (
          <div className="glass rounded-2xl p-6 flex items-center gap-3 text-sm text-error-500">
            <AlertTriangle size={16} />
            {error}
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-6">
            <ValenceArousalPlot analyses={analyses} loading={loading} />
            <GoalBeliefAreaChart analyses={analyses} loading={loading} />
            <EntropyLineChart analyses={analyses} loading={loading} />
            <FailureModeTimeline analyses={analyses} loading={loading} />
            <MLIMInsights sessionId={sessionId} analyses={analyses} />
          </div>
        )}
      </div>
    </div>
  );
}

export default function MLIMDashboardPage() {
  return (
    <Suspense fallback={null}>
      <MLIMDashboardContent />
    </Suspense>
  );
}
