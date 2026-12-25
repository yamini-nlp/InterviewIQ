import { refreshAccessToken } from "@/lib/auth";
import {
  MLIMAnalyzeRequest,
  MLIMAnalysis,
  MLIMSessionSummary,
  MLIMEscalation,
  MLIMComparison,
  MLIMExplanation,
} from "@/types/mlim";

const BASE = "/api/proxy";

export async function authorizedFetch(url: string, init: RequestInit): Promise<Response> {
  const withCredentials = (): RequestInit => ({
    ...init,
    credentials: "include",
  });

  let response = await fetch(url, withCredentials());

  if (response.status === 401) {
    const refreshed = await refreshAccessToken();
    if (refreshed) {
      response = await fetch(url, withCredentials());
    }
  }

  return response;
}

async function mlimGetFetch<T>(path: string): Promise<T> {
  let res: Response;
  try {
    res = await authorizedFetch(`${BASE}${path}`, { method: "GET" });
  } catch (e) {
    throw new Error("Network error connecting to MLIM service");
  }

  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "MLIM request failed" }));
    throw new Error(err.detail || "MLIM request failed");
  }
  return res.json();
}

export async function getSessionAnalyses(sessionId: string): Promise<MLIMAnalysis[]> {
  const data = await mlimGetFetch<{ analyses: MLIMAnalysis[] }>(
    `/api/mlim/session/${sessionId}/analyses`
  );
  return data.analyses;
}

export async function getMLIMSessionSummary(sessionId: string): Promise<MLIMSessionSummary> {
  return mlimGetFetch<MLIMSessionSummary>(`/api/mlim/session/${sessionId}/summary`);
}

async function mlimFetch<T>(path: string, body: unknown): Promise<T> {
  let res: Response;
  try {
    res = await authorizedFetch(`${BASE}${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  } catch (e) {
    throw new Error("Network error connecting to MLIM service");
  }

  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "MLIM request failed" }));
    throw new Error(err.detail || "MLIM request failed");
  }
  return res.json();
}

export async function runMLIMAnalysis(req: MLIMAnalyzeRequest): Promise<MLIMAnalysis> {
  return mlimFetch<MLIMAnalysis>("/api/mlim/analyze", req);
}

export async function getEscalations(): Promise<MLIMEscalation[]> {
  const data = await mlimGetFetch<{ escalations: MLIMEscalation[] }>("/api/mlim/escalations");
  return data.escalations;
}

export async function updateEscalation(id: string, status: "reviewed" | "resolved" | "dismissed") {
  const res = await authorizedFetch(`${BASE}/api/mlim/escalations/${encodeURIComponent(id)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ status }),
  });
  if (!res.ok) throw new Error("Couldn't update the escalation");
}

export async function getMIComparison(sessionId: string): Promise<MLIMComparison> {
  return mlimGetFetch<MLIMComparison>(`/api/mlim/session/${encodeURIComponent(sessionId)}/mi-comparison`);
}

export async function explainAnalysis(analysisId: string): Promise<MLIMExplanation> {
  return mlimGetFetch<MLIMExplanation>(`/api/mlim/analysis/${encodeURIComponent(analysisId)}/explain`);
}
