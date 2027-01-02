import { MLIMAnalysis } from "@/types/mlim";

const COLORS = ["#6c63ff", "#14b8a6", "#f59e0b", "#ec4899", "#3b82f6", "#22c55e", "#ef4444", "#a855f7", "#94a3b8"];
const TRACK = "rgb(var(--color-neutral-200))";

const percent = (value: number) => Math.round(Math.min(1, Math.max(0, value)) * 100);

function Card({ title, help, children }: { title: string; help: string; children: React.ReactNode }) {
  return (
    <section className="glass rounded-2xl p-6">
      <h2 className="font-display text-lg font-bold">{title}</h2>
      <p className="text-xs text-neutral-500 mb-5">{help}</p>
      {children}
    </section>
  );
}

function AnswerMix({ analyses, titleOf }: { analyses: MLIMAnalysis[]; titleOf: (label: string) => string }) {
  const counts = new Map<string, number>();
  analyses.forEach((a) => counts.set(a.ifl.intent_label, (counts.get(a.ifl.intent_label) ?? 0) + 1));
  let offset = 0;
  const slices = Array.from(counts, ([label, count], i) => {
    const share = (count / analyses.length) * 100;
    const slice = { label, count, share, offset, color: COLORS[i % COLORS.length] };
    offset += share;
    return slice;
  });

  return (
    <Card title="Answer mix" help="How your answers came across, by type.">
      <div className="flex flex-wrap items-center gap-6">
        <div className="relative h-36 w-36 shrink-0">
          <svg viewBox="0 0 42 42" className="h-full w-full -rotate-90" aria-hidden="true">
            <circle cx="21" cy="21" r="16" fill="none" stroke={TRACK} strokeWidth="6" />
            {slices.map((s) => (
              <circle
                key={s.label}
                cx="21"
                cy="21"
                r="16"
                fill="none"
                stroke={s.color}
                strokeWidth="6"
                pathLength={100}
                strokeDasharray={`${s.share} ${100 - s.share}`}
                strokeDashoffset={-s.offset}
              />
            ))}
          </svg>
          <div className="absolute inset-0 flex flex-col items-center justify-center">
            <span className="font-display text-2xl font-bold text-neutral-900">{analyses.length}</span>
            <span className="text-xs text-neutral-500">{analyses.length === 1 ? "answer" : "answers"}</span>
          </div>
        </div>
        <ul className="space-y-2 text-sm">
          {slices.map((s) => (
            <li key={s.label} className="flex items-center gap-2 text-neutral-600">
              <span className="h-2.5 w-2.5 rounded-full" style={{ backgroundColor: s.color }} />
              {titleOf(s.label)} <span className="text-neutral-500">({s.count})</span>
            </li>
          ))}
        </ul>
      </div>
    </Card>
  );
}

function GoalBars({ beliefs, goalOf }: { beliefs: Record<string, number>; goalOf: (goal: string) => string }) {
  const rows = Object.entries(beliefs).sort((a, b) => b[1] - a[1]);
  return (
    <Card title="What you seemed to be aiming for" help="Estimated from your answers so far. Longer means more likely.">
      <ul className="space-y-3">
        {rows.map(([goal, value], i) => (
          <li key={goal}>
            <div className="flex justify-between text-xs text-neutral-600 mb-1">
              <span>{goalOf(goal)}</span>
              <span>{percent(value)}%</span>
            </div>
            <div className="h-2 rounded-full" style={{ backgroundColor: TRACK }}>
              <div
                className="h-2 rounded-full"
                style={{ width: `${percent(value)}%`, backgroundColor: COLORS[i % COLORS.length] }}
              />
            </div>
          </li>
        ))}
      </ul>
    </Card>
  );
}

function Columns({
  title,
  help,
  values,
  top,
  bottom,
  color,
}: {
  title: string;
  help: string;
  values: { height: number; label: string }[];
  top: string;
  bottom: string;
  color: string;
}) {
  return (
    <Card title={title} help={help}>
      <div className="flex gap-3">
        <div className="flex h-32 flex-col justify-between text-xs text-neutral-500">
          <span>{top}</span>
          <span>{bottom}</span>
        </div>
        <ol className="flex flex-1 gap-2 overflow-x-auto">
          {values.map((v, i) => (
            <li key={i} className="flex min-w-[2rem] flex-1 flex-col items-center gap-2">
              <div
                className="flex h-32 w-full max-w-[3rem] items-end overflow-hidden rounded-lg"
                style={{ backgroundColor: TRACK }}
                role="img"
                aria-label={`Answer ${i + 1}: ${v.label}`}
                title={`Answer ${i + 1}: ${v.label}`}
              >
                <div className="w-full rounded-lg" style={{ height: `${Math.max(4, v.height)}%`, backgroundColor: color }} />
              </div>
              <span className="text-xs text-neutral-500">A{i + 1}</span>
            </li>
          ))}
        </ol>
      </div>
    </Card>
  );
}

export function InsightCharts({
  analyses,
  titleOf,
  goalOf,
  toneOf,
  energyOf,
}: {
  analyses: MLIMAnalysis[];
  titleOf: (label: string) => string;
  goalOf: (goal: string) => string;
  toneOf: (valence: number) => string;
  energyOf: (arousal: number) => string;
}) {
  return (
    <div className="grid gap-4 md:grid-cols-2">
      <AnswerMix analyses={analyses} titleOf={titleOf} />
      <GoalBars beliefs={analyses[analyses.length - 1].gstl.goal_belief_distribution} goalOf={goalOf} />
      <Columns
        title="Tone by answer"
        help="A half-filled bar is neutral wording."
        top="Positive"
        bottom="Negative"
        color="#6c63ff"
        values={analyses.map((a) => ({ height: percent((a.asl.valence + 1) / 2), label: toneOf(a.asl.valence) }))}
      />
      <Columns
        title="Energy by answer"
        help="Taller bars mean more intense wording."
        top="Intense"
        bottom="Calm"
        color="#14b8a6"
        values={analyses.map((a) => ({ height: percent(a.asl.arousal), label: energyOf(a.asl.arousal) }))}
      />
    </div>
  );
}
