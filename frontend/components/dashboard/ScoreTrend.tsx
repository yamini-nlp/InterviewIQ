import { Card } from "@/components/ui/Card";
import { Session } from "@/types";
import { formatDate, scoreColor } from "@/lib/utils";

const WIDTH = 600;
const HEIGHT = 120;
const PADDING = 10;

export function ScoreTrend({ sessions }: { sessions: Session[] }) {
  const scored = sessions
    .filter((s): s is Session & { overall_score: number } => typeof s.overall_score === "number")
    .sort((a, b) => new Date(a.created_at).getTime() - new Date(b.created_at).getTime())
    .slice(-12);

  if (scored.length < 2) return null;

  const scores = scored.map((s) => s.overall_score);
  const latest = scores[scores.length - 1];
  const change = Math.round((latest - scores[scores.length - 2]) * 10) / 10;
  const best = Math.max(...scores);
  const average = Math.round((scores.reduce((sum, v) => sum + v, 0) / scores.length) * 10) / 10;
  const points = scored.map((s, i) => ({
    id: s.id,
    x: PADDING + (i * (WIDTH - PADDING * 2)) / (scored.length - 1),
    y: HEIGHT - PADDING - (s.overall_score / 10) * (HEIGHT - PADDING * 2),
    label: `${s.job_role}, ${formatDate(s.created_at)}: ${s.overall_score}/10`,
  }));

  const stats = [
    { label: "Latest", value: latest },
    { label: "Best", value: best },
    { label: "Average", value: average },
  ];

  return (
    <Card className="mb-6">
      <div className="flex flex-wrap items-center justify-between gap-4 mb-3">
        <div>
          <p className="font-display font-semibold text-neutral-900">Score trend</p>
          <p className="text-xs text-neutral-500">
            Last {scored.length} scored sessions ·{" "}
            {change === 0 ? "no change" : `${change > 0 ? "up" : "down"} ${Math.abs(change)}`} since the previous one
          </p>
        </div>
        <div className="flex gap-5">
          {stats.map((stat) => (
            <div key={stat.label} className="text-right">
              <p className="text-[10px] uppercase tracking-wider text-neutral-500">{stat.label}</p>
              <p className={`font-display font-bold text-lg ${scoreColor(stat.value)}`}>{stat.value}</p>
            </div>
          ))}
        </div>
      </div>
      <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} className="w-full h-auto text-accent" role="img" aria-label={`Score trend. ${points.map((p) => p.label).join("; ")}`}>
        <polyline
          points={points.map((p) => `${p.x},${p.y}`).join(" ")}
          fill="none"
          stroke="currentColor"
          strokeWidth="2.5"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
        {points.map((p) => (
          <circle key={p.id} cx={p.x} cy={p.y} r="4" fill="currentColor">
            <title>{p.label}</title>
          </circle>
        ))}
      </svg>
    </Card>
  );
}
