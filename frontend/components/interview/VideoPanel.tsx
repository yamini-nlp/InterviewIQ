"use client";
import { useEffect, useRef, useState } from "react";
import { useCamera } from "@/hooks/useCamera";
import { VideoOff, PauseCircle, CameraOff } from "lucide-react";
import { MLIMAnalysis } from "@/types/mlim";
import { EmptyState } from "@/components/ui/EmptyState";
import { ErrorState } from "@/components/ui/ErrorState";

export interface FaceDetectionData {
  x: number; y: number; width: number; height: number;
  expressions: Record<string, number>;
  dominantExpression: string;
  confidence: number;
}

interface Props {
  isSpeaking?: boolean;
  mlimAnalysis?: MLIMAnalysis | null;
  mlimAnalyzing?: boolean;
  onFaceData?: (data: FaceDetectionData | null) => void;
  onFaceIssue?: (issue: "no_face" | "multiple_faces") => void;
  suspended?: boolean;
  streamRef?: React.MutableRefObject<MediaStream | null>;
  compact?: boolean;
}

export const EXPRESSION_KEYS = ["neutral", "happy", "sad", "angry", "fearful", "disgusted", "surprised"];
const EC: Record<string, string> = { happy: "#10b981", sad: "#60a5fa", angry: "#ef4444", fearful: "#f59e0b", disgusted: "#a855f7", surprised: "#06b6d4", neutral: "#9ca3af" };
function ec(e: string) { return EC[e] || "#9ca3af"; }

const SMOOTHING_ALPHA = 0.4;
const DETECT_INTERVAL_MS = 160;
const EMIT_INTERVAL_MS = 350;
const DOMINANT_SWITCH_MARGIN = 0.12;
const DOMINANT_SWITCH_STREAK = 3;
const FACE_ISSUE_SUSTAIN_MS = 4000;
const FACE_ISSUE_COOLDOWN_MS = 30000;

type FaceIssue = "no_face" | "multiple_faces";

export function VideoPanel({ isSpeaking = false, mlimAnalysis = null, mlimAnalyzing = false, onFaceData, onFaceIssue, suspended = false, streamRef, compact = false }: Props) {
  const { videoRef, streamRef: internalStreamRef, active, error, startCamera, stopCamera } = useCamera();
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const faceApiRef = useRef<any>(null);
  const [faceData, setFaceData] = useState<FaceDetectionData | null>(null);
  const [modelsLoaded, setModelsLoaded] = useState(false);
  const onFaceDataRef = useRef(onFaceData);
  useEffect(() => { onFaceDataRef.current = onFaceData; }, [onFaceData]);
  const onFaceIssueRef = useRef(onFaceIssue);
  useEffect(() => { onFaceIssueRef.current = onFaceIssue; }, [onFaceIssue]);
  const faceIssueRef = useRef<{ type: FaceIssue | null; since: number }>({ type: null, since: 0 });
  const lastIssueReportedRef = useRef<Record<FaceIssue, number>>({ no_face: -Infinity, multiple_faces: -Infinity });

  const smoothedRef = useRef<Record<string, number>>(
    EXPRESSION_KEYS.reduce((acc, k) => ({ ...acc, [k]: k === "neutral" ? 1 : 0 }), {} as Record<string, number>)
  );
  const dominantRef = useRef("neutral");
  const dominantCandidateRef = useRef<{ label: string; streak: number }>({ label: "neutral", streak: 0 });
  const lastEmitRef = useRef(0);

  const [recAnnouncement, setRecAnnouncement] = useState("");
  const wasRecordingRef = useRef(false);

  useEffect(() => { startCamera(); return () => { stopCamera(); }; }, [startCamera, stopCamera]);

  useEffect(() => {
    if (streamRef) streamRef.current = internalStreamRef.current;
  }, [active, streamRef, internalStreamRef]);

  useEffect(() => {
    const isCurrentlyRecording = active && !suspended;
    if (isCurrentlyRecording !== wasRecordingRef.current) {
      wasRecordingRef.current = isCurrentlyRecording;
      setRecAnnouncement(isCurrentlyRecording ? "Recording started" : "Recording paused");
    }
  }, [active, suspended]);

  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      try {
        const faceapi = await import("face-api.js");
        if (cancelled) return;
        faceApiRef.current = faceapi;
        await Promise.all([
          faceapi.nets.tinyFaceDetector.loadFromUri("/models"),
          faceapi.nets.faceExpressionNet.loadFromUri("/models"),
        ]);
        if (!cancelled) setModelsLoaded(true);
      } catch {
      }
    };
    load();
    return () => { cancelled = true; };
  }, []);

  useEffect(() => {
    if (!active || !modelsLoaded || !faceApiRef.current || suspended) {
      if (timerRef.current) clearTimeout(timerRef.current);
      return;
    }
    const faceapi = faceApiRef.current;
    const video = videoRef.current;
    const canvas = canvasRef.current;
    if (!video || !canvas) return;
    faceIssueRef.current = { type: null, since: 0 };
    let cancelled = false;

    const schedule = () => {
      if (!cancelled) timerRef.current = setTimeout(detect, DETECT_INTERVAL_MS);
    };

    const detect = async () => {
      if (cancelled) return;
      if (video.readyState < 2) { schedule(); return; }
      let detections: any[];
      try {
        detections = await faceapi.detectAllFaces(video, new faceapi.TinyFaceDetectorOptions({ inputSize: 224, scoreThreshold: 0.4 })).withFaceExpressions();
      } catch {
        schedule();
        return;
      }
      if (cancelled) return;
      const detection = detections.length > 0
        ? detections.reduce((largest, d) => (d.detection.box.area > largest.detection.box.area ? d : largest))
        : null;

      const nowMs = performance.now();
      const currentIssue: FaceIssue | null = detections.length === 0 ? "no_face" : detections.length > 1 ? "multiple_faces" : null;
      if (currentIssue !== faceIssueRef.current.type) {
        faceIssueRef.current = { type: currentIssue, since: nowMs };
      } else if (
        currentIssue &&
        nowMs - faceIssueRef.current.since >= FACE_ISSUE_SUSTAIN_MS &&
        nowMs - lastIssueReportedRef.current[currentIssue] >= FACE_ISSUE_COOLDOWN_MS
      ) {
        lastIssueReportedRef.current[currentIssue] = nowMs;
        onFaceIssueRef.current?.(currentIssue);
      }
      const ctx = canvas.getContext("2d");
      if (!ctx) { schedule(); return; }
      canvas.width = video.videoWidth || canvas.offsetWidth;
      canvas.height = video.videoHeight || canvas.offsetHeight;
      ctx.clearRect(0, 0, canvas.width, canvas.height);

      if (detection) {
        const raw = detection.detection.box;
        const box = { x: canvas.width - raw.x - raw.width, y: raw.y, width: raw.width, height: raw.height };
        const rawExprs = detection.expressions as Record<string, number>;

        for (const key of EXPRESSION_KEYS) {
          const rawVal = rawExprs[key] ?? 0;
          smoothedRef.current[key] = smoothedRef.current[key] + SMOOTHING_ALPHA * (rawVal - smoothedRef.current[key]);
        }

        const smoothedSorted = EXPRESSION_KEYS.map((k) => [k, smoothedRef.current[k]] as [string, number]).sort((a, b) => b[1] - a[1]);
        const topLabel = smoothedSorted[0][0];
        const topVal = smoothedSorted[0][1];
        const currentDominantVal = smoothedRef.current[dominantRef.current];

        if (topLabel !== dominantRef.current && topVal - currentDominantVal > DOMINANT_SWITCH_MARGIN) {
          if (dominantCandidateRef.current.label === topLabel) {
            dominantCandidateRef.current.streak += 1;
          } else {
            dominantCandidateRef.current = { label: topLabel, streak: 1 };
          }
          if (dominantCandidateRef.current.streak >= DOMINANT_SWITCH_STREAK) {
            dominantRef.current = topLabel;
          }
        } else {
          dominantCandidateRef.current = { label: dominantRef.current, streak: 0 };
        }

        const color = ec(dominantRef.current);
        ctx.strokeStyle = color;
        ctx.lineWidth = 1.5;
        ctx.shadowColor = color;
        ctx.shadowBlur = 6;
        ctx.strokeRect(box.x, box.y, box.width, box.height);
        ctx.shadowBlur = 0;
        const cl = 12;
        ctx.lineWidth = 2.5;
        [[box.x, box.y, cl, 0, 0, cl], [box.x + box.width, box.y, -cl, 0, 0, cl], [box.x, box.y + box.height, cl, 0, 0, -cl], [box.x + box.width, box.y + box.height, -cl, 0, 0, -cl]].forEach(([cx, cy, dx1, dy1, dx2, dy2]) => {
          ctx.beginPath(); ctx.moveTo(cx + dx1, cy + dy1); ctx.lineTo(cx, cy); ctx.lineTo(cx + dx2, cy + dy2); ctx.stroke();
        });
        ctx.font = "bold 9px monospace"; ctx.fillStyle = "#facc15"; ctx.shadowColor = "#000"; ctx.shadowBlur = 3;
        ctx.fillText(`${dominantRef.current.toUpperCase()} ${(smoothedRef.current[dominantRef.current] * 100).toFixed(0)}%`, box.x, box.y - 5);
        ctx.shadowBlur = 0;

        const now = performance.now();
        if (now - lastEmitRef.current >= EMIT_INTERVAL_MS) {
          lastEmitRef.current = now;
          const stableExpressions = EXPRESSION_KEYS.reduce((acc, k) => ({ ...acc, [k]: smoothedRef.current[k] }), {} as Record<string, number>);
          const fd: FaceDetectionData = {
            x: Math.round(box.x),
            y: Math.round(box.y),
            width: Math.round(box.width),
            height: Math.round(box.height),
            expressions: stableExpressions,
            dominantExpression: dominantRef.current,
            confidence: detection.detection.score,
          };
          setFaceData(fd);
          onFaceDataRef.current?.(fd);
        }
      } else {
        const now = performance.now();
        if (now - lastEmitRef.current >= EMIT_INTERVAL_MS) {
          lastEmitRef.current = now;
          setFaceData(null);
          onFaceDataRef.current?.(null);
        }
      }
      schedule();
    };
    detect();
    return () => {
      cancelled = true;
      if (timerRef.current) clearTimeout(timerRef.current);
    };
  }, [active, modelsLoaded, suspended, videoRef]);

  return (
    <div className="relative rounded-2xl overflow-hidden bg-night-800 border border-white/5 shadow-lg w-full h-full">
      <video ref={videoRef} autoPlay muted playsInline className="w-full h-full object-cover scale-x-[-1]" />
      <canvas ref={canvasRef} className="absolute inset-0 w-full h-full object-cover pointer-events-none" />

      <span className="sr-only" role="status" aria-live="polite">{recAnnouncement}</span>

      {compact && (suspended || !active) && (
        <div className="absolute inset-0 flex flex-col items-center justify-center gap-1 bg-night-900 z-20 p-2 text-center">
          {suspended ? <PauseCircle size={18} className="text-error-400" /> : <VideoOff size={18} className="text-white/70" />}
          <p className="text-[9px] font-mono text-white/80">{suspended ? "Camera paused" : error || "Starting camera..."}</p>
        </div>
      )}

      {!compact && suspended && (
        <div className="absolute inset-0 bg-night-900/95 flex flex-col items-center justify-center gap-3 z-20">
          <PauseCircle size={36} className="text-error-400" />
          <p className="text-sm text-error-400 font-mono font-bold">CAMERA & MIC DISABLED</p>
          <p className="text-xs text-white/70 font-mono">Tab switch flagged — return to window to resume</p>
        </div>
      )}

      {!compact && !active && !suspended && error && (
        <div className="absolute inset-0 flex items-center justify-center bg-night-800 z-20">
          <ErrorState
            icon={CameraOff}
            message={error}
            className="text-white [&_p]:text-white [&_h3]:text-white"
          />
        </div>
      )}

      {!compact && !active && !suspended && !error && (
        <div className="absolute inset-0 flex items-center justify-center bg-night-800 z-20">
          <EmptyState
            icon={VideoOff}
            title="Starting camera..."
            description="Waiting for camera access"
            className="text-white [&_h3]:text-white [&_p]:text-white/70"
          />
        </div>
      )}

      {active && !suspended && (
        <div
          className="absolute top-2 right-2 z-10 flex items-center gap-1.5 bg-black/60 backdrop-blur-sm px-2 py-1 rounded-lg border border-white/10"
          aria-hidden="true"
        >
          <span className="relative flex h-1.5 w-1.5">
            <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-error-500 opacity-75" />
            <span className="relative inline-flex rounded-full h-1.5 w-1.5 bg-error-500" />
          </span>
          <span className="text-[9px] text-error-400 font-mono font-bold">REC</span>
        </div>
      )}

      {mlimAnalyzing && !suspended && (
        <div className="absolute top-2 left-2 flex items-center gap-1.5 bg-black/70 backdrop-blur-sm px-2 py-1 rounded-lg border border-primary-500/20">
          <div className="w-1.5 h-1.5 rounded-full bg-primary-400 animate-pulse" />
          <span className="text-[9px] text-primary-300 font-mono">ANALYZING</span>
        </div>
      )}

      {!compact && faceData && !suspended && (
        <div className="absolute top-9 left-2 bg-black/60 backdrop-blur-sm px-1.5 py-0.5 rounded border border-white/10">
          <span className="text-[9px] font-bold font-mono uppercase" style={{ color: ec(faceData.dominantExpression) }}>{faceData.dominantExpression}</span>
          <span className="text-[8px] text-white/70 font-mono ml-1">{(faceData.confidence * 100).toFixed(0)}%</span>
        </div>
      )}

      {mlimAnalysis && !suspended && (
        <div className="absolute bottom-0 left-0 right-0 bg-gradient-to-t from-black/90 via-black/60 to-transparent px-2 pt-6 pb-2 space-y-1">
          <div className="grid grid-cols-3 gap-1.5">
            {[
              { l: "SENTIMENT", v: mlimAnalysis.asl.sentiment.toUpperCase(), c: mlimAnalysis.asl.sentiment === "positive" ? "#10b981" : mlimAnalysis.asl.sentiment === "negative" ? "#ef4444" : "#9ca3af" },
              { l: "ENGAGEMENT", v: `${(mlimAnalysis.gstl.engagement_level * 100).toFixed(0)}%`, c: "#60a5fa" },
              { l: "READINESS", v: `${(mlimAnalysis.gstl.readiness_estimate * 100).toFixed(0)}%`, c: "#10b981" },
            ].map((x) => (
              <div key={x.l} className="text-center">
                <p className="text-[7px] text-white/70 font-mono">{x.l}</p>
                <p className="text-[10px] font-bold font-mono" style={{ color: x.c }}>{x.v}</p>
              </div>
            ))}
          </div>
          <div className="flex items-center justify-between">
            <span className="text-[8px] font-mono font-bold uppercase" style={{ color: (() => { const m: Record<string, string> = { genuine_answer: "#10b981", face_saving_assertion: "#f59e0b", sarcastic_response: "#ef4444" }; return m[mlimAnalysis.ifl.intent_label] || "#a78bfa"; })() }}>{mlimAnalysis.ifl.intent_label.replace(/_/g, " ")}</span>
            {mlimAnalysis.gstl.stress_indicators > 0.6 && <span className="text-[8px] text-error-400 font-mono bg-error-500/15 px-1 py-0.5 rounded">HIGH STRESS</span>}
          </div>
        </div>
      )}

      <div className="absolute bottom-1.5 left-2 z-10">
        <span className="text-[8px] text-white/80 bg-black/50 px-1 py-0.5 rounded font-mono border border-white/10">YOU</span>
      </div>
      {isSpeaking && !suspended && (
        <div className="absolute bottom-1.5 right-2 z-10 flex items-center gap-1 bg-primary-500/20 border border-primary-500/30 px-1.5 py-0.5 rounded backdrop-blur-sm">
          <div className="w-1 h-1 rounded-full bg-primary-400 animate-pulse" />
          <span className="text-[8px] text-primary-300 font-mono">MIC ON</span>
        </div>
      )}
      <div className={`absolute inset-0 border-2 rounded-2xl transition-all duration-300 pointer-events-none ${isSpeaking && !suspended ? "border-primary-500/60" : "border-transparent"}`} />
    </div>
  );
}
