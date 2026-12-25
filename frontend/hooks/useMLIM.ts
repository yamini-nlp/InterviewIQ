"use client";
import { useState, useCallback, useEffect } from "react";
import { runMLIMAnalysis, getSessionAnalyses } from "@/lib/mlim-api";
import { MLIMAnalysis, MLIMAnalyzeRequest } from "@/types/mlim";

export interface MLIMAnalyzeParams {
  sessionId: string;
  questionId: string;
  questionText: string;
  answerText: string;
  jobRole: string;
  faceSnapshot?: Record<string, unknown> | null;
  voiceFeatures?: Record<string, unknown> | null;
}

export interface UseMLIMState {
  latestAnalysis: MLIMAnalysis | null;
  analysisHistory: MLIMAnalysis[];
  isAnalyzing: boolean;
  error: string | null;
  analyze: (params: MLIMAnalyzeParams) => Promise<MLIMAnalysis | null>;
  clearSession: () => void;
}

export function useMLIM(): UseMLIMState {
  const [latestAnalysis, setLatestAnalysis] = useState<MLIMAnalysis | null>(null);
  const [analysisHistory, setAnalysisHistory] = useState<MLIMAnalysis[]>([]);
  const [isAnalyzing, setIsAnalyzing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const buildRequest = useCallback((params: MLIMAnalyzeParams): MLIMAnalyzeRequest => ({
    session_id: params.sessionId,
    question_id: params.questionId,
    question_text: params.questionText,
    answer_text: params.answerText,
    job_role: params.jobRole,
    face_snapshot: params.faceSnapshot ?? null,
    voice_features: params.voiceFeatures ?? null,
  }), []);

  const recordResult = useCallback((result: MLIMAnalysis) => {
    setLatestAnalysis(result);
    setAnalysisHistory((prev) => [...prev, result]);
  }, []);

  const analyze = useCallback(async (params: MLIMAnalyzeParams): Promise<MLIMAnalysis | null> => {
    setIsAnalyzing(true);
    setError(null);
    try {
      const req = buildRequest(params);
      const result = await runMLIMAnalysis(req);
      recordResult(result);
      return result;
    } catch (e) {
      setError(e instanceof Error ? e.message : "MLIM analysis failed");
      return null;
    } finally {
      setIsAnalyzing(false);
    }
  }, [buildRequest, recordResult]);

  const clearSession = useCallback(() => {
    setLatestAnalysis(null);
    setAnalysisHistory([]);
    setError(null);
  }, []);

  return {
    latestAnalysis,
    analysisHistory,
    isAnalyzing,
    error,
    analyze,
    clearSession,
  };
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
