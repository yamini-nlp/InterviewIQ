"use client";
import { useState, useEffect, useRef, useCallback } from "react";
import { useRouter } from "next/navigation";
import { saveSession } from "@/lib/storage";
import { useResumableSession } from "@/hooks/useResumableSession";
import { ErrorState } from "@/components/ui/ErrorState";
import { simulateRespond, generateReport } from "@/lib/api";
import { Question } from "@/types";
import { VideoPanel } from "@/components/interview/VideoPanel";
import { TimerBar } from "@/components/interview/TimerBar";
import { InterviewerAvatar } from "@/components/interview/InterviewerAvatar";
import { LiveAnalyticsPanel } from "@/components/interview/LiveAnalyticsPanel";
import { VoiceAnswerPanel } from "@/components/interview/VoiceAnswerPanel";
import { Button } from "@/components/ui/Button";
import { Skeleton } from "@/components/ui/Skeleton";
import { useToast } from "@/hooks/useToast";
import { useMLIM } from "@/hooks/useMLIM";
import { useCheatingDetection } from "@/hooks/useCheatingDetection";
import { useCountdown } from "@/hooks/useCountdown";
import { useAnswerDraft } from "@/hooks/useAnswerDraft";
import { unlockSpeechSynthesis } from "@/lib/speech";
import type { FinalizeReason } from "@/hooks/useInterviewVoiceInput";
import { Loader2, ChevronRight, AlertTriangle, Send, Keyboard, Mic, Volume2, SkipForward, Play } from "lucide-react";

interface Message {
  role: "ai" | "user";
  text: string;
}

type InputMode = "voice" | "text";

const ANSWER_TIME_LIMIT_SECONDS = 120;

export default function Simulation() {
  const router = useRouter();
  const { toast } = useToast();
  const { session, startIndex, error: sessionError, retry: retrySession } = useResumableSession("simulation");
  const [currentIndex, setCurrentIndex] = useState(0);
  const [answer, setAnswer] = useState("");
  const [messages, setMessages] = useState<Message[]>([]);
  const [loading, setLoading] = useState(false);
  const [timerKey, setTimerKey] = useState(0);
  const [answered, setAnswered] = useState(false);
  const [generatingReport, setGeneratingReport] = useState(false);
  const [inputMode, setInputMode] = useState<InputMode>("text");
  const [voiceLimit, setVoiceLimit] = useState(ANSWER_TIME_LIMIT_SECONDS);
  const [voiceListening, setVoiceListening] = useState(false);
  const [voiceBusy, setVoiceBusy] = useState(false);
  const [avatarSpeaking, setAvatarSpeaking] = useState(false);
  const [avatarText, setAvatarText] = useState("");
  const [speakEnabled, setSpeakEnabled] = useState(true);
  const [faceData, setFaceData] = useState<any>(null);
  const [timerActive, setTimerActive] = useState(false);
  const [started, setStarted] = useState(false);

  const audioStreamRef = useRef<MediaStream | null>(null);
  const videoStreamRef = useRef<MediaStream | null>(null);
  const submittingRef = useRef(false);
  const mlim = useMLIM();
  const indexRef = useRef(0);
  const followUpRef = useRef<{ questionId: string; original: string } | null>(null);
  const askedRef = useRef<Set<string>>(new Set());
  const cheating = useCheatingDetection(started, audioStreamRef, videoStreamRef, session?.session_id);
  const countdownRunning = started && timerActive && !answered && !loading;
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

  const speakText = useCallback((text: string) => {
    if (!speakEnabled) { setTimerActive(true); return; }
    setAvatarText(text);
    setAvatarSpeaking(true);
  }, [speakEnabled]);

  useEffect(() => {
    indexRef.current = currentIndex;
  }, [currentIndex]);

  const askFollowUp = useCallback(async (questionIndex: number, original: string, clarification: string) => {
    if (!session) return;
    const question: Question = session.questions[questionIndex];
    if (indexRef.current !== questionIndex || askedRef.current.has(question.id)) return;
    askedRef.current.add(question.id);
    let followUp = clarification;
    try {
      const { response } = await simulateRespond({
        session_id: session.session_id,
        question_id: question.id,
        question_text: question.text,
        answer_text: original,
        clarification_prompt: clarification.slice(0, 500),
      });
      followUp = response;
    } catch {
      followUp = clarification;
    }
    if (indexRef.current !== questionIndex) return;
    followUpRef.current = { questionId: question.id, original };
    setAnswered(false);
    setTimerActive(false);
    setTimerKey((k) => k + 1);
    resetCountdown();
    setVoiceLimit(ANSWER_TIME_LIMIT_SECONDS);
    setMessages((m) => [...m, { role: "ai", text: followUp }]);
    speakText(followUp);
  }, [session, resetCountdown, speakText]);

  const handleFaceIssue = useCallback((issue: "no_face" | "multiple_faces") => {
    if (started) cheating.recordEvent(issue);
  }, [started, cheating]);

  const handleBegin = useCallback(() => {
    if (!session) return;
    unlockSpeechSynthesis();
    setStarted(true);
    const firstQ = session.questions?.[currentIndex]?.text || "";
    const fullIntro = `Welcome. I'll be conducting your ${session.job_role} interview today. Let's begin.\n\n${firstQ}`;
    setMessages([{ role: "ai", text: fullIntro }]);
    if (speakEnabled) {
      setAvatarText(fullIntro);
      setAvatarSpeaking(true);
    } else {
      setTimerActive(true);
    }
  }, [session, speakEnabled, currentIndex]);

  const handleAvatarSpeakEnd = useCallback(() => {
    setAvatarSpeaking(false);
    setTimerActive(true);
  }, []);

  const handleSubmit = useCallback(async (submittedAnswer?: string) => {
    const answerToSubmit = submittedAnswer ?? answer;
    if (!answerToSubmit.trim() || submittingRef.current || !session) return;
    submittingRef.current = true;
    setLoading(true);
    setTimerActive(false);
    const questions: Question[] = session.questions;
    const current = questions[currentIndex];
    setMessages((m) => [...m, { role: "user", text: answerToSubmit }]);
    setAnswer("");
    const pending = followUpRef.current?.questionId === current.id ? followUpRef.current : null;
    followUpRef.current = null;
    const savedAnswer = pending
      ? `${pending.original}\n\nFollow-up answer: ${answerToSubmit}`.slice(0, 8000)
      : answerToSubmit;

    try {
      const { response } = await simulateRespond({
        session_id: session.session_id,
        question_id: current.id,
        question_text: current.text,
        answer_text: savedAnswer,
        interviewer_style: "professional",
      });

      setMessages((m) => [...m, { role: "ai", text: response }]);
      setAnswered(true);
      speakText(response);

      mlim.analyze({
        sessionId: session.session_id,
        questionId: current.id,
        questionText: current.text,
        answerText: answerToSubmit,
        jobRole: session.job_role,
        faceSnapshot: faceData,
      }).then((mlimResult) => {
        const prompt = mlimResult?.ifl.should_solicit_clarification ? mlimResult.ifl.clarification_prompt : null;
        if (prompt && !pending) {
          askFollowUp(currentIndex, answerToSubmit, prompt);
        }
        if (!mlimResult) {
          toast({
            title: "Analytics not captured",
            description: "This answer's MLIM analysis couldn't be recorded, but your interview continues normally.",
            variant: "warning",
          });
        }
      });
    } catch (e) {
      const fallback = "Noted. Thank you for your response.";
      setMessages((m) => [...m, { role: "ai", text: fallback }]);
      setAnswered(true);
      speakText(fallback);
      toast({
        title: "Response failed",
        description: e instanceof Error ? e.message : "Continuing with a default response.",
        variant: "warning",
      });
    } finally {
      setLoading(false);
      submittingRef.current = false;
    }
  }, [answer, session, currentIndex, mlim, speakText, faceData, toast, askFollowUp]);

  const handleNext = useCallback(async () => {
    if (!session) return;
    setAvatarSpeaking(false);
    followUpRef.current = null;
    const questions: Question[] = session.questions;
    const isLast = currentIndex === questions.length - 1;
    if (isLast) {
      indexRef.current = -1;
      setGeneratingReport(true);
      try {
        await cheating.flushEvents(session.session_id);
        const report = await generateReport(session.session_id);
        saveSession({ ...session, report });
        router.push(`/report/${session.session_id}`);
      } catch (e) {
        toast({ title: "Could not generate report", description: e instanceof Error ? e.message : "Please try again.", variant: "error" });
        router.push(`/report/${session.session_id}`);
      } finally {
        setGeneratingReport(false);
      }
    } else {
      const next = questions[currentIndex + 1];
      indexRef.current = currentIndex + 1;
      setCurrentIndex((i) => i + 1);
      setAnswer("");
      setAnswered(false);
      setTimerKey((k) => k + 1);
      resetCountdown();
      setVoiceLimit(ANSWER_TIME_LIMIT_SECONDS);
      setTimerActive(false);
      setMessages((m) => [...m, { role: "ai", text: next.text }]);
      speakText(next.text);
      cheating.flushEvents(session.session_id);
    }
  }, [session, currentIndex, router, speakText, cheating, toast]);

  const handleSkip = useCallback(() => {
    if (answered || loading || submittingRef.current || !session) return;
    setTimerActive(false);
    setMessages((m) => [...m, { role: "user", text: "(Question skipped)" }]);
    setAnswer("");
    handleNext();
  }, [answered, loading, session, handleNext]);

  const handleTimeout = useCallback(() => {
    if (answered || loading) return;
    if (answer.trim()) {
      handleSubmit();
    } else {
      setMessages((m) => [...m, { role: "user", text: "(No answer provided)" }]);
      const aiMsg = "Alright, let's move on to the next question.";
      setMessages((m) => [...m, { role: "ai", text: aiMsg }]);
      setAnswered(true);
      speakText(aiMsg);
    }
  }, [answered, loading, answer, handleSubmit, speakText]);

  const handleVoiceFinalize = useCallback((finalAnswer: string, _reason: FinalizeReason) => {
    const ans = finalAnswer.trim() || "(No answer provided)";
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
  const cheatingData = cheating.getSummary();

  return (
    <div className="min-h-screen bg-neutral-50 flex flex-col">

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
            <Play size={16} /> {startIndex > 0 ? "Resume Interview" : "Begin Interview"}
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

      {generatingReport && (
        <div className="fixed inset-0 bg-black/70 backdrop-blur-sm flex items-center justify-center z-50">
          <div className="glass rounded-2xl p-8 flex flex-col items-center gap-4 w-72">
            <Loader2 size={32} className="animate-spin text-primary-400" />
            <p className="text-neutral-900 font-display text-lg">Generating your report...</p>
            <div className="w-full space-y-2">
              <Skeleton height={10} />
              <Skeleton height={10} width="80%" />
            </div>
          </div>
        </div>
      )}

      <div className="flex-1 flex lg:h-[calc(100vh-64px)] lg:overflow-hidden">
        <div className="flex w-full flex-col lg:h-full lg:flex-row">
          <div className="flex-1 flex flex-col p-4 gap-3 min-w-0">
            <div className="relative flex-1 min-h-[240px] rounded-2xl overflow-hidden lg:min-h-0">
              <VideoPanel
                isSpeaking={voiceListening}
                mlimAnalysis={mlim.latestAnalysis}
                mlimAnalyzing={mlim.isAnalyzing}
                onFaceData={setFaceData}
                onFaceIssue={handleFaceIssue}
                suspended={cheating.suspended}
                streamRef={videoStreamRef}
              />

              <div className="absolute top-3 right-3 w-36 h-28 rounded-xl overflow-hidden border border-neutral-200 shadow-2xl bg-neutral-100 z-20">
                <InterviewerAvatar
                  text={avatarText}
                  speaking={avatarSpeaking && !cheating.suspended}
                  onSpeakEnd={handleAvatarSpeakEnd}
                  thinking={loading && !avatarSpeaking}
                  listening={voiceListening && !avatarSpeaking}
                />
                <div className="absolute bottom-1 left-1/2 -translate-x-1/2">
                  <span className="text-[8px] text-white/80 bg-black/50 px-1.5 py-0.5 rounded font-mono border border-neutral-200">AI INTERVIEWER</span>
                </div>
              </div>

              <div className="absolute top-3 left-3 z-10">
                <button
                  onClick={() => setSpeakEnabled((v) => !v)}
                  className={`flex items-center gap-1.5 px-2 py-1 rounded-lg text-[9px] font-mono border backdrop-blur-sm transition-all active:scale-95 ${speakEnabled ? "bg-primary-500/20 border-primary-500/30 text-primary-300" : "bg-black/50 border-white/20 text-white/70"}`}
                >
                  <Volume2 size={10} />
                  {speakEnabled ? "VOICE ON" : "VOICE OFF"}
                </button>
              </div>
            </div>

            <div className="glass rounded-2xl flex-shrink-0 transition-shadow duration-300 hover:shadow-lg lg:h-[220px] lg:overflow-hidden">
              <div className="flex items-start gap-3 px-4 pt-3 pb-2 border-b border-neutral-200">
                <span className="text-[10px] text-neutral-600 font-mono mt-0.5 flex-shrink-0">Q{currentIndex + 1}</span>
                <p className="text-sm text-neutral-800 leading-snug line-clamp-2">{current?.text}</p>
              </div>

              <div className="px-4 py-2 space-y-1 max-h-20 overflow-y-auto">
                {messages.slice(-4).map((m, i) => (
                  <p
                    key={i}
                    className={`text-xs leading-relaxed animate-fade-in ${m.role === "ai" ? "text-neutral-500" : "text-neutral-800 font-medium"}`}
                  >
                    <span className="text-[9px] uppercase tracking-wide text-neutral-400 mr-1">
                      {m.role === "ai" ? "Interviewer:" : "You:"}
                    </span>
                    {m.text}
                  </p>
                ))}
              </div>

              <div className="px-4 pb-3 space-y-2">
                <div className="flex items-center justify-between">
                  <div className="flex gap-1.5">
                    <button
                      onClick={selectTextMode}
                      disabled={voiceBusy || (voiceListening && !captionsSupported)}
                      className={`flex items-center gap-1 px-2.5 py-1 rounded-lg text-[10px] font-mono border transition-all active:scale-95 ${inputMode === "text" ? "bg-primary-500/20 border-primary-500/30 text-primary-600 dark:text-primary-300" : "bg-neutral-100 border-neutral-200 text-neutral-500 hover:text-neutral-700"}`}
                    >
                      <Keyboard size={10} /> TEXT
                    </button>
                    <button
                      onClick={selectVoiceMode}
                      className={`flex items-center gap-1 px-2.5 py-1 rounded-lg text-[10px] font-mono border transition-all active:scale-95 ${inputMode === "voice" ? "bg-primary-500/20 border-primary-500/30 text-primary-600 dark:text-primary-300" : "bg-neutral-100 border-neutral-200 text-neutral-500 hover:text-neutral-700"}`}
                    >
                      <Mic size={10} /> VOICE
                    </button>
                  </div>
                  <div className="flex items-center gap-2">
                    {!answered && (
                      <button
                        onClick={handleSkip}
                        disabled={loading || voiceListening || voiceBusy || cheating.suspended}
                        className="flex items-center gap-1 px-2 py-1 rounded-lg text-[10px] font-mono border border-neutral-200 text-neutral-500 hover:text-neutral-700 transition-all active:scale-95 disabled:opacity-50"
                      >
                        <SkipForward size={10} /> SKIP
                      </button>
                    )}
                    {timerActive && !answered && inputMode === "text" && (
                      <div className="w-28">
                        <TimerBar key={timerKey} duration={ANSWER_TIME_LIMIT_SECONDS} remaining={secondsLeft} />
                      </div>
                    )}
                    <span className="text-[10px] text-neutral-600 font-mono">{currentIndex + 1}/{questions.length}</span>
                  </div>
                </div>

                {inputMode === "text" ? (
                  <div className="flex gap-2">
                    <textarea
                      value={answer}
                      onChange={(e) => setAnswer(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" && !e.shiftKey && !answered && answer.trim()) {
                          e.preventDefault();
                          handleSubmit();
                        }
                      }}
                      placeholder="Type your answer... (Enter to submit)"
                      rows={2}
                      maxLength={8000}
                      disabled={answered || loading || cheating.suspended}
                      className="flex-1 rounded-xl px-3 py-2 text-sm focus:outline-none resize-none disabled:opacity-50"
                    />
                    {!answered ? (
                      <Button
                        onClick={() => handleSubmit()}
                        disabled={loading || !answer.trim() || cheating.suspended}
                        loading={loading}
                        size="icon"
                        className="flex-shrink-0 active:scale-95"
                        aria-label="Submit answer"
                      >
                        {!loading && <Send size={16} />}
                      </Button>
                    ) : (
                      <Button
                        onClick={handleNext}
                        disabled={generatingReport || cheating.suspended}
                        variant="secondary"
                        className="flex-shrink-0 active:scale-95"
                      >
                        {generatingReport ? (
                          <Loader2 size={14} className="animate-spin" />
                        ) : isLast ? "Report" : <><ChevronRight size={14} /> Next</>}
                      </Button>
                    )}
                  </div>
                ) : (
                  <div className="flex items-center gap-3">
                    {!answered ? (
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
                        streamRef={audioStreamRef}
                        onMicUnavailable={() => setInputMode("text")}
                      />
                    ) : (
                      <Button
                        onClick={handleNext}
                        disabled={generatingReport || cheating.suspended}
                        variant="secondary"
                        className="flex-1 justify-center active:scale-95"
                      >
                        {generatingReport ? (
                          <><Loader2 size={14} className="animate-spin" /> Generating...</>
                        ) : isLast ? "View Report" : <><ChevronRight size={14} /> Next Question</>}
                      </Button>
                    )}
                  </div>
                )}
              </div>
            </div>
          </div>

          <div className="w-full flex-shrink-0 border-t border-neutral-200 p-3 pt-4 flex flex-col bg-neutral-100 lg:w-64 lg:border-l lg:border-t-0 lg:overflow-hidden">
            <LiveAnalyticsPanel
              mlimAnalysis={mlim.latestAnalysis}
              mlimAnalyzing={mlim.isAnalyzing}
              faceData={faceData}
              currentQuestionIndex={currentIndex}
              totalQuestions={questions.length}
              integrityScore={cheatingData.integrity_score}
              tabSwitches={cheatingData.tab_switches}
              windowBlurs={cheatingData.window_blurs}
              copyPastes={cheatingData.copy_pastes}
              suspended={cheating.suspended}
            />
          </div>
        </div>
      </div>
    </div>
  );
}
