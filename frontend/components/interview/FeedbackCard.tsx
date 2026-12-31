"use client";
import { useState } from "react";
import { Feedback } from "@/types";
import { Card, CardHeader } from "@/components/ui/Card";
import { Badge, Progress } from "@/components/ui/Badge";
import { Skeleton } from "@/components/ui/Skeleton";
import { ErrorState } from "@/components/ui/ErrorState";
import { CheckCircle2, XCircle, Lightbulb, TrendingUp, ChevronDown } from "lucide-react";
import { cn, scoreColor } from "@/lib/utils";

import { cleanText } from "@/lib/clean-text";

interface FeedbackCardProps {
  feedback: Feedback | null;
  answer?: string;
  loading?: boolean;
  error?: string | null;
  onRetry?: () => void;
  onSkip?: () => void;
}

function CollapsibleSection({
  title,
  icon,
  accentClass,
  defaultOpen = true,
  children,
}: {
  title: string;
  icon: React.ReactNode;
  accentClass: string;
  defaultOpen?: boolean;
  children: React.ReactNode;
}) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <div>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className={cn(
          "w-full flex items-center justify-between gap-2 text-xs font-medium mb-2 group",
          accentClass
        )}
        aria-expanded={open}
      >
        <span className="flex items-center gap-1.5">
          {icon}
          {title}
        </span>
        <ChevronDown
          size={14}
          className={cn("transition-transform duration-200 text-neutral-400", open && "rotate-180")}
        />
      </button>
      {open && children}
    </div>
  );
}

export function FeedbackCard({ feedback, answer, loading = false, error = null, onRetry, onSkip }: FeedbackCardProps) {
  if (loading) {
    return (
      <Card className="space-y-5 border-neutral-200">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-3">
            <Skeleton width={90} height={22} rounded="full" />
            <Skeleton width={56} height={28} />
          </div>
          <Skeleton width={128} height={10} rounded="full" />
        </div>
        <div className="space-y-2">
          <Skeleton width={100} height={12} />
          <Skeleton height={14} />
          <Skeleton height={14} width="80%" />
        </div>
        <div className="space-y-2">
          <Skeleton width={120} height={12} />
          <Skeleton height={14} />
        </div>
      </Card>
    );
  }

  if (error) {
    return (
      <Card className="border-neutral-200">
        <ErrorState message={error} onRetry={onRetry} retryLabel="Retry feedback" onSkip={onSkip} skipLabel="Skip this question" />
      </Card>
    );
  }

  if (!feedback) return null;

  return (
    <Card className="animate-slide-up space-y-5 border-neutral-200">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-3">
          <Badge text={feedback.correctness} type="correctness" />
          <span className={`font-display text-2xl font-bold ${scoreColor(feedback.score)}`}>
            {feedback.score}
            <span className="text-sm font-normal text-neutral-500">/10</span>
          </span>
        </div>
        <Progress value={feedback.score} max={10} size="sm" className="w-32" />
      </div>

      {answer && answer.trim() && (
        <CollapsibleSection
          title="Your Answer"
          icon={<CheckCircle2 size={12} />}
          accentClass="text-neutral-600"
          defaultOpen
        >
          <div className="bg-neutral-100 rounded-xl p-3 border border-neutral-200">
            <p className="text-sm text-neutral-700 leading-relaxed whitespace-pre-wrap">{cleanText(answer)}</p>
          </div>
        </CollapsibleSection>
      )}

      {feedback.strengths.length > 0 && (
        <CollapsibleSection
          title="Strengths"
          icon={<CheckCircle2 size={12} />}
          accentClass="text-success-600"
          defaultOpen
        >
          <ul className="space-y-1">
            {feedback.strengths.map((s, i) => (
              <li key={i} className="text-sm text-neutral-700 flex gap-2">
                <span className="text-success-500 mt-0.5">•</span>
                {cleanText(s)}
              </li>
            ))}
          </ul>
        </CollapsibleSection>
      )}

      {feedback.weaknesses.length > 0 && (
        <CollapsibleSection
          title="Areas to Improve"
          icon={<XCircle size={12} />}
          accentClass="text-error-600"
          defaultOpen
        >
          <ul className="space-y-1">
            {feedback.weaknesses.map((w, i) => (
              <li key={i} className="text-sm text-neutral-700 flex gap-2">
                <span className="text-error-500 mt-0.5">•</span>
                {cleanText(w)}
              </li>
            ))}
          </ul>
        </CollapsibleSection>
      )}

      <CollapsibleSection
        title="Ideal Answer"
        icon={<Lightbulb size={12} />}
        accentClass="text-primary-600"
        defaultOpen={false}
      >
        <div className="bg-neutral-100 rounded-xl p-4 border border-neutral-200">
          <p className="text-sm text-neutral-700 leading-relaxed whitespace-pre-wrap">{cleanText(feedback.ideal_answer)}</p>
        </div>
      </CollapsibleSection>

      {feedback.suggestions.length > 0 && (
        <CollapsibleSection
          title="Suggestions"
          icon={<TrendingUp size={12} />}
          accentClass="text-warning-600"
          defaultOpen={false}
        >
          <ul className="space-y-1">
            {feedback.suggestions.map((s, i) => (
              <li key={i} className="text-sm text-neutral-700 flex gap-2">
                <span className="text-warning-500 mt-0.5">→</span>
                {cleanText(s)}
              </li>
            ))}
          </ul>
        </CollapsibleSection>
      )}
    </Card>
  );
}
