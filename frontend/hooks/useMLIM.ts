"use client";
import { useState, useCallback, useEffect, useRef } from "react";
import { streamMLIMAnalysis, getSessionAnalyses } from "@/lib/mlim-api";
import { startStream, pushLayer, endStream, resetStream } from "@/lib/mlim-stream";
import { takeVoiceFeatures } from "@/lib/voice-features";
import { MLIMAnalysis, MLIMAnalyzeRequest } from "@/types/mlim";

export interface MLIMAnalyzeParams {
  sessionId: string;
  questionId: string;
  questionText: string;
  answerText: string;
  jobRole: string;
  faceSnapshot?: Record<string, unknown> | null;
}

export interface UseMLIMState {
  latestAnalysis: MLIMAnalysis | null;
  isAnalyzing: boolean;
  error: string | null;
  analyze: (params: MLIMAnalyzeParams) => Promise<MLIMAnalysis | null>;
}

export function useMLIM(): UseMLIMState {
  const [latestAnalysis, setLatestAnalysis] = useState<MLIMAnalysis | null>(null);
  const [isAnalyzing, setIsAnalyzing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const activeRef = useRef(0);

  useEffect(() => resetStream, []);

  const analyze = useCallback(async (params: MLIMAnalyzeParams): Promise<MLIMAnalysis | null> => {
    const request: MLIMAnalyzeRequest = {
      session_id: params.sessionId,
      question_id: params.questionId,
      question_text: params.questionText,
      answer_text: params.answerText,
      job_role: params.jobRole,
      face_snapshot: params.faceSnapshot ?? null,
      voice_features: takeVoiceFeatures(params.answerText),
    };
    activeRef.current += 1;
    setIsAnalyzing(true);
    setError(null);
    const run = startStream();
    try {
      const result = await streamMLIMAnalysis(request, (event) => pushLayer(run, event));
      setLatestAnalysis(result);
      return result;
    } catch (e) {
      setError(e instanceof Error ? e.message : "MLIM analysis failed");
      return null;
    } finally {
      endStream(run);
      activeRef.current -= 1;
      setIsAnalyzing(activeRef.current > 0);
    }
  }, []);

  return { latestAnalysis, isAnalyzing, error, analyze };
}

export interface UseSessionAnalysesState {
  analyses: MLIMAnalysis[];
  loading: boolean;
  error: string | null;
  refetch: () => void;
}

export function useSessionAnalyses(sessionId: string | null | undefined): UseSessionAnalysesState {
  const [analyses, setAnalyses] = useState<MLIMAnalysis[]>([]);
  const [loading, setLoading] = useState<boolean>(!!sessionId);
  const [error, setError] = useState<string | null>(null);
  const [refetchIndex, setRefetchIndex] = useState(0);

  useEffect(() => {
    if (!sessionId) {
      setAnalyses([]);
      setLoading(false);
      setError(null);
      return;
    }

    let cancelled = false;
    setLoading(true);
    setError(null);

    getSessionAnalyses(sessionId)
      .then((result) => {
        if (cancelled) return;
        setAnalyses(result);
      })
      .catch((e) => {
        if (cancelled) return;
        setError(e instanceof Error ? e.message : "Failed to load MLIM analyses");
      })
      .finally(() => {
        if (cancelled) return;
        setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [sessionId, refetchIndex]);

  const refetch = useCallback(() => {
    setRefetchIndex((i) => i + 1);
  }, []);

  return { analyses, loading, error, refetch };
}
