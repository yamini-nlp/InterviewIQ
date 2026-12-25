"use client";
import { useEffect, useState } from "react";
import { getSessions } from "@/lib/api";
import { Session } from "@/types";
import { SessionCard } from "@/components/dashboard/SessionCard";
import { ScoreTrend } from "@/components/dashboard/ScoreTrend";
import { Button } from "@/components/ui/Button";
import { ErrorState } from "@/components/ui/ErrorState";
import { Loader2, Plus } from "lucide-react";
import Link from "next/link";

export default function Dashboard() {
  const [sessions, setSessions] = useState<Session[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    getSessions()
      .then((d) => {
        if (cancelled) return;
        setSessions(d.sessions);
      })
      .catch((e) => {
        if (cancelled) return;
        setError(e instanceof Error ? e.message : "Couldn't load your sessions.");
      })
      .finally(() => {
        if (cancelled) return;
        setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [reloadKey]);

  return (
    <div className="min-h-screen bg-neutral-50">
      <div className="pt-8 pb-16 px-6 max-w-5xl mx-auto">
        <div className="flex items-center justify-between mb-8">
          <div>
            <h1 className="font-display text-3xl font-bold">Dashboard</h1>
            <p className="text-neutral-500 mt-1">Your interview history and performance</p>
          </div>
          <Link href="/setup"><Button><Plus size={14} /> New Interview</Button></Link>
        </div>
        {loading ? (
          <div className="flex items-center justify-center py-20">
            <Loader2 className="animate-spin text-accent" />
          </div>
        ) : error ? (
          <ErrorState message={error} onRetry={() => setReloadKey((k) => k + 1)} />
        ) : sessions.length === 0 ? (
          <div className="text-center py-20">
            <p className="text-neutral-500 mb-4">No sessions yet. Start your first interview!</p>
            <Link href="/setup"><Button>Start Practicing</Button></Link>
          </div>
        ) : (
          <>
            <ScoreTrend sessions={sessions} />
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
              {sessions.map((s) => <SessionCard key={s.id} session={s} />)}
            </div>
          </>
        )}
      </div>
    </div>
  );
}
