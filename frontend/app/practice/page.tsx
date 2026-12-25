"use client";
import { useState, useEffect, useRef, useCallback } from "react";
import { useRouter } from "next/navigation";
import { saveSession } from "@/lib/storage";
import { useResumableSession } from "@/hooks/useResumableSession";
import { ErrorState } from "@/components/ui/ErrorState";
import { evaluateAnswer, generateReport } from "@/lib/api";
import { Question, Feedback } from "@/types";
import { VideoPanel, FaceDetectionData } from "@/components/interview/VideoPanel";
import { FeedbackCard } from "@/components/interview/FeedbackCard";
import { TimerBar } from "@/components/interview/TimerBar";
import { InterviewerAvatar } from "@/components/interview/InterviewerAvatar";
import { LiveAnalyticsPanel } from "@/components/interview/LiveAnalyticsPanel";
import { VoiceAnswerPanel } from "@/components/interview/VoiceAnswerPanel";
import { Button } from "@/components/ui/Button";
import { Badge } from "@/components/ui/Badge";
import { useToast } from "@/hooks/useToast";
import { useMLIM } from "@/hooks/useMLIM";
import { useCheatingDetection } from "@/hooks/useCheatingDetection";
import { useCountdown } from "@/hooks/useCountdown";
import { useAnswerDraft } from "@/hooks/useAnswerDraft";
import { unlockSpeechSynthesis } from "@/lib/speech";
import type { FinalizeReason } from "@/hooks/useInterviewVoiceInput";
import { ChevronRight, AlertTriangle, Keyboard, Mic, Volume2, VolumeX, SkipForward, Play } from "lucide-react";

type InputMode = "text" | "voice";

const ANSWER_TIME_LIMIT_SECONDS = 120;
const NO_ANSWER = "(No answer provided)";

export default function Practice() {
  const router = useRouter();
  const { toast } = useToast();
  const { session, startIndex, error: sessionError, retry: retrySession } = useResumableSession("practice");
  const [currentIndex, setCurrentIndex] = useState(0);
  const [answer, setAnswer] = useState("");
  const [feedback, setFeedback] = useState<Feedback | null>(null);
  const [feedbackError, setFeedbackError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [timerKey, setTimerKey] = useState(0);
  const [timerActive, setTimerActive] = useState(false);
  const [inputMode, setInputMode] = useState<InputMode>("text");
  const [voiceLimit, setVoiceLimit] = useState(ANSWER_TIME_LIMIT_SECONDS);
  const [voiceListening, setVoiceListening] = useState(false);
  const [voiceBusy, setVoiceBusy] = useState(false);
  const [avatarSpeaking, setAvatarSpeaking] = useState(false);
  const [avatarText, setAvatarText] = useState("");
  const [ttsEnabled, setTtsEnabled] = useState(true);
  const [faceData, setFaceData] = useState<FaceDetectionData | null>(null);
  const [started, setStarted] = useState(false);

  const micStreamRef = useRef<MediaStream | null>(null);
  const videoStreamRef = useRef<MediaStream | null>(null);
  const lastAnswerRef = useRef("");
  const submittingRef = useRef(false);
  const mlim = useMLIM();
  const countdownRunning = started && timerActive && !loading && !feedback && !feedbackError;
  const cheating = useCheatingDetection(started, micStreamRef, videoStreamRef, session?.session_id);
  const { secondsLeft, reset: resetCountdown, restore: restoreCountdown } = useCountdown(
    ANSWER_TIME_LIMIT_SECONDS,
    countdownRunning && !cheating.suspended
  );

  useEffect(() => {
    setCurrentIndex(startIndex);
  }, [startIndex]);

  const draftQuestionId = session?.questions?.[currentIndex]?.id;
  useAnswerDraft({
    draftKey: session && draftQuestionId && currentIndex >= startIndex ? `${session.session_id}:${draftQuestionId}` : null,
    answer,
    secondsLeft,
    setAnswer,
    restoreCountdown,
  });

  const transcriptRef = useRef("");
  const handleTranscriptChange = useCallback((transcript: string) => {
    transcriptRef.current = transcript;
  }, []);
  const [captionsSupported, setCaptionsSupported] = useState(false);
  useEffect(() => {
    setCaptionsSupported("SpeechRecognition" in window || "webkitSpeechRecognition" in window);
  }, []);

  const handleFaceIssue = useCallback((issue: "no_face" | "multiple_faces") => {
    if (started) cheating.recordEvent(issue);
  }, [started, cheating]);

  const handleBegin = useCallback(() => {
    if (!session) return;
    unlockSpeechSynthesis();
    setStarted(true);
    const q = session.questions?.[currentIndex]?.text || "";
    const intro = `Welcome. Let's begin your ${session.job_role} practice session.\n\n${q}`;
    if (ttsEnabled) { setAvatarText(intro); setAvatarSpeaking(true); }
    else setTimerActive(true);
  }, [session, ttsEnabled, currentIndex]);

  const speak = useCallback((text: string) => {
    if (!ttsEnabled) { setTimerActive(true); return; }
    setAvatarText(text);
    setAvatarSpeaking(true);
  }, [ttsEnabled]);

  const handleAvatarEnd = useCallback(() => {
    setAvatarSpeaking(false);
    setTimerActive(true);
  }, []);

  useEffect(() => {
    if (ttsEnabled || !avatarSpeaking) return;
    handleAvatarEnd();
  }, [ttsEnabled, avatarSpeaking, handleAvatarEnd]);

  const handleSubmit = useCallback(async (overrideAnswer?: string) => {
    const ans = overrideAnswer ?? answer;
    if (!ans.trim() || submittingRef.current || !session) return;
    submittingRef.current = true;
    lastAnswerRef.current = ans;
    setLoading(true);
    setFeedbackError(null);
    setTimerActive(false);
    const questions: Question[] = session.questions;
    const current = questions[currentIndex];
    try {
      const fb = await evaluateAnswer({ session_id: session.session_id, question_id: current.id, question_text: current.text, question_category: current.category, question_difficulty: current.difficulty, answer_text: ans, job_role: session.job_role });
      setFeedback(fb);
      toast({ title: "Answer submitted", description: "Your feedback is ready.", variant: "success" });
      const spokenHighlights = [fb.strengths?.[0], fb.weaknesses?.[0]].filter(Boolean).join(". ");
      const fbText = `Score: ${fb.score} out of 10. ${spokenHighlights}`;
      speak(fbText.slice(0, 180));

      if (ans !== NO_ANSWER) {
        mlim.analyze({ sessionId: session.session_id, questionId: current.id, questionText: current.text, answerText: ans, jobRole: session.job_role, faceSnapshot: faceData as Record<string, unknown> | null })
          .then((mlimResult) => {
            if (!mlimResult) {
              toast({
                title: "Analytics not captured",
                description: "This answer's MLIM analysis couldn't be recorded, but your feedback is unaffected.",
                variant: "warning",
              });
            }
          });
      }
    } catch (e) {
      const message = e instanceof Error ? e.message : "Could not generate feedback.";
      setFeedbackError(message);
      toast({ title: "Feedback failed", description: message, variant: "error" });
    } finally {
      setLoading(false);
      submittingRef.current = false;
    }
  }, [answer, session, currentIndex, mlim, speak, toast, faceData]);

  const retryFeedback = useCallback(() => {
    handleSubmit(lastAnswerRef.current);
  }, [handleSubmit]);

  const handleNext = useCallback(async () => {
    if (!session) return;
    setAvatarSpeaking(false);
    const questions: Question[] = session.questions;
    const isLast = currentIndex === questions.length - 1;
    if (isLast) {
      try {
        await cheating.flushEvents(session.session_id);
        const report = await generateReport(session.session_id);
        saveSession({ ...session, report });
        router.push(`/report/${session.session_id}`);
      } catch (e) {
        toast({ title: "Could not generate report", description: e instanceof Error ? e.message : "Please try again.", variant: "error" });
        router.push(`/report/${session.session_id}`);
      }
    } else {
      const next = questions[currentIndex + 1];
      setCurrentIndex((i) => i + 1);
      setAnswer("");
      setFeedback(null);
      setFeedbackError(null);
      setTimerKey((k) => k + 1);
      resetCountdown();
      setVoiceLimit(ANSWER_TIME_LIMIT_SECONDS);
      setTimerActive(false);
      speak(next.text);
      cheating.flushEvents(session.session_id);
    }
  }, [session, currentIndex, router, speak, toast, cheating]);

  const handleSkip = useCallback(() => {
    if (feedback || loading || submittingRef.current || !session) return;
    setTimerActive(false);
    handleNext();
  }, [feedback, loading, session, handleNext]);

  const handleTimeout = useCallback(() => {
    if (feedback || loading) return;
    if (answer.trim()) handleSubmit();
    else handleSubmit(NO_ANSWER);
  }, [feedback, loading, answer, handleSubmit]);

  const handleVoiceFinalize = useCallback((finalAnswer: string, _reason: FinalizeReason) => {
    const ans = finalAnswer.trim() || NO_ANSWER;
    handleSubmit(ans);
  }, [handleSubmit]);

  useEffect(() => {
    if (countdownRunning && secondsLeft === 0 && inputMode === "text") handleTimeout();
  }, [countdownRunning, secondsLeft, inputMode, handleTimeout]);

  const selectTextMode = () => {
    if (inputMode === "text") return;
    const spoken = transcriptRef.current.trim();
    transcriptRef.current = "";
    if (spoken) setAnswer((previous) => [previous.trim(), spoken].filter(Boolean).join(" ").slice(0, 8000));
    setVoiceListening(false);
    setVoiceBusy(false);
    setInputMode("text");
  };

  const typeInstead = () => {
    restoreCountdown(Math.max(60, secondsLeft));
    selectTextMode();
  };

  const selectVoiceMode = () => {
    if (inputMode === "voice") return;
    setVoiceLimit(Math.max(1, secondsLeft));
    setInputMode("voice");
  };

  if (sessionError) {
    return (
      <div className="min-h-screen bg-neutral-50 pt-24 px-6">
        <ErrorState message={sessionError} onRetry={retrySession} />
      </div>
    );
  }
  if (!session) return null;
  const questions: Question[] = session.questions;
  const current = questions[currentIndex];
  const isLast = currentIndex === questions.length - 1;
  const summary = cheating.getSummary();
  const showResult = loading || !!feedback || !!feedbackError;

  return (
    <div className="min-h-screen bg-neutral-50 flex flex-col lg:overflow-hidden">

      {cheating.showWarning && (
        <div className="fixed top-20 left-1/2 -translate-x-1/2 z-50 flex items-center gap-2 bg-error-500/90 backdrop-blur-sm text-white px-4 py-2.5 rounded-xl shadow-lg border border-error-400/50 animate-fade-in">
          <AlertTriangle size={16} />
          <span className="text-sm font-medium">{cheating.warningMessage}</span>
        </div>
      )}

      {!started && (
        <div className="fixed inset-0 z-50 bg-black/85 backdrop-blur-md flex flex-col items-center justify-center gap-5 text-center px-6">
          <p className="text-2xl font-bold text-white">Ready to begin?</p>
          <p className="text-white/70 text-sm max-w-sm">
            Your interviewer will read each question out loud. Click below to start — this also enables audio in your browser.
          </p>
          <Button size="lg" onClick={handleBegin} className="active:scale-95">
            <Play size={16} /> {startIndex > 0 ? "Resume Practice" : "Begin Practice"}
          </Button>
        </div>
      )}

      {cheating.suspended && (
        <div className="fixed inset-0 z-40 bg-black/80 backdrop-blur-md flex flex-col items-center justify-center gap-4">
          <AlertTriangle size={48} className="text-error-400" />
          <p className="text-xl font-bold text-error-400">Session Suspended</p>
          <p className="text-white/70 text-sm">Camera, microphone and timer are paused. Your recording is kept — return to this window to resume.</p>
        </div>
      )}

      <main className="flex lg:flex-none lg:h-[calc(100vh-64px)] lg:overflow-hidden">
        <div className="flex w-full flex-col lg:h-full lg:flex-row">
          <div className="flex-1 flex flex-col p-3 gap-3 min-w-0">
            <div className="relative flex-1 min-h-[360px] rounded-2xl overflow-hidden lg:min-h-[240px]">
              <InterviewerAvatar
                text={avatarText}
                speaking={avatarSpeaking && !cheating.suspended}
                onSpeakEnd={handleAvatarEnd}
                thinking={loading && !avatarSpeaking}
                listening={voiceListening && !avatarSpeaking}
              />
              <div className="absolute bottom-2 right-2 w-32 h-24 sm:w-44 sm:h-32 rounded-xl overflow-hidden border border-white/30 shadow-2xl z-20">
                <VideoPanel
                  compact
                  isSpeaking={voiceListening}
                  onFaceData={setFaceData}
                  onFaceIssue={handleFaceIssue}
                  suspended={cheating.suspended}
                  streamRef={videoStreamRef}
                />
              </div>
              <button
                onClick={() => setTtsEnabled((v) => !v)}
                className="absolute top-2 left-2 z-20 flex items-center gap-1 px-2 py-1 rounded-lg text-[9px] font-mono border border-white/20 bg-black/60 text-white backdrop-blur-sm transition-all active:scale-95"
              >
                {ttsEnabled ? <><Volume2 size={9} /> TTS ON</> : <><VolumeX size={9} /> TTS OFF</>}
              </button>
            </div>

            <div className="glass rounded-2xl flex-shrink-0 flex flex-col overflow-hidden transition-shadow duration-300 hover:shadow-lg" style={{ maxHeight: "46vh" }}>
              <div className="px-4 pt-3 pb-2 border-b border-neutral-200 flex-shrink-0">
                <div className="flex items-start gap-2 mb-1.5">
                  <span className="text-[9px] text-neutral-600 font-mono mt-0.5 flex-shrink-0">Q{currentIndex + 1}/{questions.length}</span>
                  <p className="text-sm text-neutral-800 leading-snug line-clamp-2">{current?.text}</p>
                </div>
                <div className="flex items-center gap-1.5">
                  <Badge text={current.category} type="category" size="sm" />
                  <Badge text={current.difficulty} type="difficulty" size="sm" />
                </div>
              </div>

              <div className="overflow-y-auto">
                {!showResult ? (
                  <div className="px-4 py-2.5 space-y-2">
                    <div className="flex items-center justify-between">
                      <div className="flex gap-1.5">
                        <button onClick={selectTextMode} disabled={voiceBusy || (voiceListening && !captionsSupported)} className={`flex items-center gap-1 px-2 py-1 rounded-lg text-[9px] font-mono border transition-all active:scale-95 ${inputMode === "text" ? "bg-primary-500/20 border-primary-500/30 text-primary-600 dark:text-primary-300" : "bg-neutral-100 border-neutral-200 text-neutral-500"}`}>
                          <Keyboard size={9} /> TEXT
                        </button>
                        <button onClick={selectVoiceMode} className={`flex items-center gap-1 px-2 py-1 rounded-lg text-[9px] font-mono border transition-all active:scale-95 ${inputMode === "voice" ? "bg-primary-500/20 border-primary-500/30 text-primary-600 dark:text-primary-300" : "bg-neutral-100 border-neutral-200 text-neutral-500"}`}>
                          <Mic size={9} /> VOICE
                        </button>
                      </div>
                      <div className="flex items-center gap-2">
                        <button
                          onClick={handleSkip}
                          disabled={loading || voiceListening || voiceBusy}
                          className="flex items-center gap-1 px-2 py-1 rounded-lg text-[9px] font-mono border border-neutral-200 text-neutral-500 hover:text-neutral-700 transition-all active:scale-95 disabled:opacity-50"
                        >
                          <SkipForward size={9} /> SKIP
                        </button>
                        {timerActive && inputMode === "text" && (
                          <div className="w-28">
                            <TimerBar key={timerKey} duration={ANSWER_TIME_LIMIT_SECONDS} remaining={secondsLeft} />
                          </div>
                        )}
                      </div>
                    </div>

                    {inputMode === "text" ? (
                      <div className="flex gap-2">
                        <textarea
                          value={answer}
                          onChange={(e) => setAnswer(e.target.value)}
                          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && answer.trim()) { e.preventDefault(); handleSubmit(); } }}
                          placeholder="Type your answer... (Enter to submit)"
                          rows={3}
                          maxLength={8000}
                          disabled={loading || cheating.suspended}
                          className="flex-1 rounded-xl px-3 py-2 text-sm resize-none disabled:opacity-50"
                        />
                        <Button onClick={() => handleSubmit()} disabled={!answer.trim() || loading || cheating.suspended} loading={loading} className="flex-shrink-0 px-3 active:scale-95">
                          Submit
                        </Button>
                      </div>
                    ) : (
                      <VoiceAnswerPanel
                        active={timerActive}
                        resetKey={timerKey}
                        timeLimitSeconds={voiceLimit}
                        paused={cheating.suspended}
                        onFinalize={handleVoiceFinalize}
                        onListeningChange={setVoiceListening}
                        onBusyChange={setVoiceBusy}
                        onTranscriptChange={handleTranscriptChange}
                        onTypeInstead={typeInstead}
                        streamRef={micStreamRef}
                        onMicUnavailable={() => setInputMode("text")}
                      />
                    )}
                  </div>
                ) : (
                  <div className="px-4 py-3 space-y-3">
                    <FeedbackCard feedback={feedback} answer={lastAnswerRef.current} loading={loading} error={feedbackError} onRetry={retryFeedback} onSkip={handleSkip} />
                    {feedback && (
                      <Button
                        onClick={handleNext}
                        className="w-full active:scale-95"
                        size="sm"
                      >
                        {isLast ? "View Report" : <>Next <ChevronRight size={13} /></>}
                      </Button>
                    )}
                  </div>
                )}
              </div>
            </div>
          </div>

          <div className="w-full flex-shrink-0 border-t border-neutral-200 p-2.5 pt-3 flex flex-col bg-neutral-100 lg:w-60 lg:border-l lg:border-t-0 lg:overflow-hidden">
            <LiveAnalyticsPanel
              mlimAnalysis={mlim.latestAnalysis}
              mlimAnalyzing={mlim.isAnalyzing}
              faceData={faceData}
              currentQuestionIndex={currentIndex}
              totalQuestions={questions.length}
              integrityScore={summary.integrity_score}
              tabSwitches={summary.tab_switches}
              windowBlurs={summary.window_blurs}
              copyPastes={summary.copy_pastes}
              suspended={cheating.suspended}
            />
          </div>
        </div>
      </main>
    </div>
  );
}
