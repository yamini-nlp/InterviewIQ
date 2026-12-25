export interface VoiceFeatures {
  pace: "slow" | "moderate" | "fast";
  words_per_minute: number;
  energy: number;
}

export interface VoiceStats {
  speakingMs: number;
  energySum: number;
  samples: number;
}

let pending: { answer: string; features: VoiceFeatures } | null = null;

export const emptyVoiceStats = (): VoiceStats => ({ speakingMs: 0, energySum: 0, samples: 0 });

export function rememberVoiceFeatures(answer: string, stats: VoiceStats) {
  const text = answer.trim();
  const words = text ? text.split(/\s+/).length : 0;
  if (words === 0 || stats.speakingMs < 2000 || stats.samples === 0) {
    pending = null;
    return;
  }
  const wordsPerMinute = Math.round(words / (stats.speakingMs / 60000));
  pending = {
    answer: text,
    features: {
      pace: wordsPerMinute < 110 ? "slow" : wordsPerMinute > 170 ? "fast" : "moderate",
      words_per_minute: wordsPerMinute,
      energy: Number(Math.min(1, (stats.energySum / stats.samples) * 4).toFixed(2)),
    },
  };
}

export function takeVoiceFeatures(answer: string): Record<string, unknown> | null {
  const match = pending?.answer === answer.trim() ? pending.features : null;
  pending = null;
  return match ? { ...match } : null;
}
