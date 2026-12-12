"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AppShell } from "@/components/AppShell";
import {
  ApiError,
  branchConversation,
  completeInterview,
  getInterviewStatus,
  getInterviewLiveToken,
  getPipelineStatus,
  openPublicDemo,
  replyConversation,
  replyInterview,
  startExploration,
  startInterview,
  synthesizeConversationAudio,
  synthesizeInterviewAudio,
  transcribeConversationAudio,
  transcribeInterviewAudio,
  type ConversationHistoryMessage,
  type InterviewBudget,
  type PipelineStatusResponse,
} from "@/lib/api";
import type { SelfCard, UserProfile } from "@/lib/types";
import { ConversationScreen } from "@/screens/ConversationScreen";
import { InterviewScreen } from "@/screens/InterviewScreen";
import { LandingScreen } from "@/screens/LandingScreen";
import { PublicDemoScreen } from "@/screens/PublicDemoScreen";
import { RecruiterInviteScreen } from "@/screens/RecruiterInviteScreen";
import { prepareLiveInterviewCaptions, type LiveInterviewCaptions } from "@/lib/liveInterviewCaptions";
import { isRecruiterLocation, MAX_VOICE_CLIP_SECONDS } from "@/lib/recruiter";
import { ProfileRevealScreen } from "@/screens/ProfileRevealScreen";
import { SelfSelectionScreen } from "@/screens/SelfSelectionScreen";

type Step = "landing" | "interview" | "profile" | "selection" | "conversation";

interface UiMessage {
  id: string;
  role: "user" | "assistant" | "system";
  content: string;
  delivery?: "pending" | "failed";
  failure?: string;
  retryable?: boolean;
  turnId?: string;
}

interface ConversationRecording {
  abort: AbortController;
  stream?: MediaStream;
  recorder?: MediaRecorder;
  captions?: LiveInterviewCaptions | null;
}

function createMessage(role: UiMessage["role"], content: string): UiMessage {
  return {
    id: `${role}_${Date.now()}_${Math.random().toString(16).slice(2, 8)}`,
    role,
    content,
  };
}

function requestErrorMessage(stage: string, error: unknown): string {
  if (error instanceof ApiError) {
    return `${stage}: ${error.message}${error.requestId ? ` (request ${error.requestId})` : ""}`;
  }
  if (error instanceof Error && error.name === "TimeoutError") {
    return `${stage} timed out. Try again.`;
  }
  return `${stage}: ${error instanceof Error ? error.message : "Try again."}`;
}

function mergeSelves(existing: SelfCard[], additions: SelfCard[]): SelfCard[] {
  const map = new Map(existing.map((selfCard) => [selfCard.id, selfCard]));
  for (const selfCard of additions) {
    map.set(selfCard.id, selfCard);
  }
  return Array.from(map.values()).sort((a, b) => a.depthLevel - b.depthLevel);
}

export default function HomePage() {
  const [entryHash, setEntryHash] = useState("");
  const [recruiterSession, setRecruiterSession] = useState("");
  const isRecruiter = isRecruiterLocation(entryHash);
  const isPrivate = entryHash === "#private";

  useEffect(() => {
    const syncEntry = () => {
      const hash = window.location.hash;
      setEntryHash(hash);
    };
    syncEntry();
    window.addEventListener("hashchange", syncEntry);
    return () => window.removeEventListener("hashchange", syncEntry);
  }, []);

  const acceptRecruiterSession = useCallback((id: string) => {
    window.history.replaceState(window.history.state, "", "#invite");
    setEntryHash("#invite");
    setRecruiterSession(id);
  }, []);

  const [step, setStep] = useState<Step>("landing");
  useEffect(() => {
    if (step === "profile" || step === "selection" || step === "conversation") window.scrollTo(0, 0);
  }, [step]);
  const [sessionId, setSessionId] = useState("");

  const [interviewMessages, setInterviewMessages] = useState<UiMessage[]>([]);
  const [profileCompleteness, setProfileCompleteness] = useState(0);
  const [isReadyForGeneration, setIsReadyForGeneration] = useState(false);
  const [interviewBudget, setInterviewBudget] = useState<InterviewBudget | null>(null);
  const [interviewIssue, setInterviewIssue] = useState("");
  const [liveCaption, setLiveCaption] = useState("");
  const [interviewRecordingNotice, setInterviewRecordingNotice] = useState("");
  const [retryInterviewClip, setRetryInterviewClip] = useState<Blob | null>(null);

  const [userProfile, setUserProfile] = useState<UserProfile | null>(null);
  const [currentSelf, setCurrentSelf] = useState<SelfCard | null>(null);
  const [futureSelves, setFutureSelves] = useState<SelfCard[]>([]);

  const [activeSelfId, setActiveSelfId] = useState<string | null>(null);
  const [historiesBySelf, setHistoriesBySelf] = useState<Record<string, ConversationHistoryMessage[]>>({});

  const [isStarting, setIsStarting] = useState(false);
  const [isSendingInterview, setIsSendingInterview] = useState(false);
  const [isRefreshingStatus, setIsRefreshingStatus] = useState(false);
  const [isCompletingOnboarding, setIsCompletingOnboarding] = useState(false);
  const [isRecordingInterview, setIsRecordingInterview] = useState(false);
  const [isStartingInterviewRecording, setIsStartingInterviewRecording] = useState(false);
  const [isTranscribingInterview, setIsTranscribingInterview] = useState(false);
  const [isSynthesizingInterview, setIsSynthesizingInterview] = useState(false);
  const [isPlayingInterviewAudio, setIsPlayingInterviewAudio] = useState(false);
  const [lastReplyAudioBlob, setLastReplyAudioBlob] = useState<Blob | null>(null);
  const [lastAssistantReplyText, setLastAssistantReplyText] = useState("");
  const [isSendingConversation, setIsSendingConversation] = useState(false);
  const [isBranching, setIsBranching] = useState(false);
  const [isRecordingConversation, setIsRecordingConversation] = useState(false);
  const [isStartingConversationRecording, setIsStartingConversationRecording] = useState(false);
  const [conversationLiveCaption, setConversationLiveCaption] = useState("");
  const [conversationCaptionUnavailable, setConversationCaptionUnavailable] = useState(false);
  const [conversationVoiceIssue, setConversationVoiceIssue] = useState("");
  const [isTranscribingConversation, setIsTranscribingConversation] = useState(false);
  const [isSynthesizingConversation, setIsSynthesizingConversation] = useState(false);
  const [isPlayingConversationAudio, setIsPlayingConversationAudio] = useState(false);
  const [lastConversationReplyAudioBlob, setLastConversationReplyAudioBlob] = useState<Blob | null>(null);
  const [lastConversationReplyText, setLastConversationReplyText] = useState("");

  const [pipelineStatus, setPipelineStatus] = useState<PipelineStatusResponse | null>(null);
  const [error, setError] = useState("");
  const [info, setInfo] = useState("");

  const interviewCaptionsRef = useRef<LiveInterviewCaptions | null>(null);
  const interviewRecorderRef = useRef<MediaRecorder | null>(null);
  const interviewStreamRef = useRef<MediaStream | null>(null);
  const interviewChunksRef = useRef<Blob[]>([]);
  const interviewAudioRef = useRef<HTMLAudioElement | null>(null);
  const interviewAudioUrlRef = useRef<string | null>(null);
  const interviewPressActiveRef = useRef(false);
  const interviewRecorderStartingRef = useRef(false);
  const interviewRecorderCancelledRef = useRef(false);
  const interviewRecordingTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const interviewReplyPendingRef = useRef(false);
  const conversationRecordingRef = useRef<ConversationRecording | null>(null);
  const conversationAudioRef = useRef<HTMLAudioElement | null>(null);
  const conversationAudioUrlRef = useRef<string | null>(null);

  const activeSelf = useMemo(() => {
    if (!activeSelfId) {
      return null;
    }
    return futureSelves.find((item) => item.id === activeSelfId) ?? null;
  }, [futureSelves, activeSelfId]);

  const withError = (fallback: string, err: unknown) => {
    const message = err instanceof Error ? err.message : fallback;
    setError(message || fallback);
  };

  const stopInterviewPlayback = () => {
    if (interviewAudioRef.current) {
      interviewAudioRef.current.pause();
      interviewAudioRef.current.currentTime = 0;
      interviewAudioRef.current = null;
    }
    if (interviewAudioUrlRef.current) {
      URL.revokeObjectURL(interviewAudioUrlRef.current);
      interviewAudioUrlRef.current = null;
    }
    setIsPlayingInterviewAudio(false);
  };

  const stopConversationPlayback = () => {
    if (conversationAudioRef.current) {
      conversationAudioRef.current.pause();
      conversationAudioRef.current.currentTime = 0;
      conversationAudioRef.current = null;
    }
    if (conversationAudioUrlRef.current) {
      URL.revokeObjectURL(conversationAudioUrlRef.current);
      conversationAudioUrlRef.current = null;
    }
    setIsPlayingConversationAudio(false);
  };

  const releaseInterviewMic = (keepCaptions = false) => {
    if (!keepCaptions) {
      interviewCaptionsRef.current?.cancel();
      interviewCaptionsRef.current = null;
      setLiveCaption("");
    }
    if (interviewRecordingTimerRef.current !== null) {
      clearTimeout(interviewRecordingTimerRef.current);
      interviewRecordingTimerRef.current = null;
    }
    interviewPressActiveRef.current = false;
    interviewRecorderStartingRef.current = false;
    setIsStartingInterviewRecording(false);
    if (interviewStreamRef.current) {
      for (const track of interviewStreamRef.current.getTracks()) {
        track.stop();
      }
      interviewStreamRef.current = null;
    }
    interviewRecorderRef.current = null;
    interviewChunksRef.current = [];
    setIsRecordingInterview(false);
  };

  const releaseConversationMic = () => {
    const turn = conversationRecordingRef.current;
    conversationRecordingRef.current = null;
    turn?.abort.abort();
    turn?.captions?.cancel();
    if (turn?.recorder && turn.recorder.state !== "inactive") turn.recorder.stop();
    turn?.stream?.getTracks().forEach((track) => track.stop());
    setConversationLiveCaption("");
    setConversationCaptionUnavailable(false);
    setIsStartingConversationRecording(false);
    setIsRecordingConversation(false);
    setIsTranscribingConversation(false);
  };

  const playInterviewAudioBlob = async (blob: Blob) => {
    stopInterviewPlayback();

    const url = URL.createObjectURL(blob);
    const audio = new Audio(url);
    interviewAudioRef.current = audio;
    interviewAudioUrlRef.current = url;

    audio.onended = () => {
      setIsPlayingInterviewAudio(false);
    };
    audio.onerror = () => {
      setIsPlayingInterviewAudio(false);
      setInterviewIssue("Playback failed. You can read the reply in chat.");
    };

    await audio.play();
    setIsPlayingInterviewAudio(true);
  };

  const playConversationAudioBlob = async (blob: Blob) => {
    stopConversationPlayback();

    const url = URL.createObjectURL(blob);
    const audio = new Audio(url);
    conversationAudioRef.current = audio;
    conversationAudioUrlRef.current = url;

    audio.onended = () => {
      setIsPlayingConversationAudio(false);
    };
    audio.onerror = () => {
      setIsPlayingConversationAudio(false);
    };

    await audio.play();
    setIsPlayingConversationAudio(true);
  };

  const synthesizeAndPlayInterviewReply = async (replyText: string, interviewSessionId = sessionId) => {
    if (!interviewSessionId || !replyText.trim()) {
      return;
    }

    setLastAssistantReplyText(replyText);
    setIsSynthesizingInterview(true);
    try {
      const audioBlob = await synthesizeInterviewAudio({
        sessionId: interviewSessionId,
        text: replyText,
      });
      setLastReplyAudioBlob(audioBlob);
      await playInterviewAudioBlob(audioBlob);
    } catch (err) {
      setInterviewIssue(err instanceof DOMException && err.name === "NotAllowedError"
        ? "Tap the playback button to hear the interviewer."
        : requestErrorMessage("Spoken reply unavailable", err));
    } finally {
      setIsSynthesizingInterview(false);
    }
  };

  const synthesizeAndPlayConversationReply = async (
    replyText: string,
    selfId: string,
  ) => {
    if (!sessionId || !replyText.trim()) {
      return;
    }

    setLastConversationReplyText(replyText);
    setIsSynthesizingConversation(true);
    try {
      const audioBlob = await synthesizeConversationAudio({
        sessionId,
        selfId,
        text: replyText,
      });
      setLastConversationReplyAudioBlob(audioBlob);
      await playConversationAudioBlob(audioBlob);
    } catch (err) {
      setConversationVoiceIssue(
        err instanceof DOMException && err.name === "NotAllowedError"
          ? "Tap Play last reply to hear the audio."
          : requestErrorMessage("Spoken reply unavailable", err),
      );
    } finally {
      setIsSynthesizingConversation(false);
    }
  };

  useEffect(() => {
    return () => {
      stopInterviewPlayback();
      releaseInterviewMic();
      stopConversationPlayback();
      releaseConversationMic();
    };
  }, []);

  useEffect(() => {
    stopConversationPlayback();
    releaseConversationMic();
    setLastConversationReplyAudioBlob(null);
    setLastConversationReplyText("");
    setConversationVoiceIssue("");
  }, [activeSelfId]);

  const showExploration = (
    profile: UserProfile,
    self: SelfCard,
    selves: SelfCard[],
    histories: Record<string, ConversationHistoryMessage[]> = {},
  ) => {
    setUserProfile(profile);
    setCurrentSelf(self);
    setFutureSelves(selves);
    setActiveSelfId(null);
    setHistoriesBySelf(histories);
    setInfo("");
    setStep("profile");
  };

  const handleStart = async (params: { sessionId?: string; userName: string }) => {
    setError("");
    setInfo("");
    setIsStarting(true);
    stopInterviewPlayback();
    releaseInterviewMic();
    setLastReplyAudioBlob(null);
    setLastAssistantReplyText("");
    setInterviewIssue("");
    setInterviewRecordingNotice("");
    setRetryInterviewClip(null);

    try {
      const id = params.sessionId ?? (await openPublicDemo()).sessionId;
      const status = await getInterviewStatus(id).catch((err: unknown) => {
        if (err instanceof ApiError && err.status === 404) return null;
        throw err;
      });
      if (status) {
        const saved = await getPipelineStatus(id);
        if (saved.userProfile && saved.currentSelf && saved.futureSelves.length) {
          setSessionId(id);
          setPipelineStatus(saved);
          showExploration(saved.userProfile, saved.currentSelf, saved.futureSelves, saved.conversationHistories);
          return;
        }
      }
      let greeting = "";
      if (status?.messages.length) {
        setInterviewMessages(status.messages);
        setLastAssistantReplyText([...status.messages].reverse().find((message) => message.role === "assistant")?.content ?? "");
        setProfileCompleteness(status.profileCompleteness);
        setIsReadyForGeneration(status.isReadyForGeneration);
        setInterviewBudget(status.budget);
      } else {
        const started = await startInterview(id, params.userName);
        greeting = started.agentMessage;
        setInterviewMessages([createMessage("assistant", greeting)]);
        setProfileCompleteness(started.profileCompleteness);
        setIsReadyForGeneration(started.isReadyForGeneration);
        setInterviewBudget(started.budget);
      }
      setSessionId(id);
      setStep("interview");
      if (greeting) void synthesizeAndPlayInterviewReply(greeting, id);
    } catch (err) {
      if (err instanceof ApiError && err.limit === "public_sessions") {
        setError("Today’s live interview slots are full. You can still explore the guided demo below.");
      } else {
        withError("Could not start interview", err);
      }
    } finally {
      setIsStarting(false);
    }
  };

  const refreshInterviewStatus = async () => {
    if (!sessionId || isRefreshingStatus) return;
    setInterviewIssue("");
    setIsRefreshingStatus(true);
    try {
      const status = await getInterviewStatus(sessionId);
      setProfileCompleteness(status.profileCompleteness);
      setIsReadyForGeneration(status.isReadyForGeneration);
      setInterviewBudget(status.budget);
    } catch (err) {
      setInterviewIssue(requestErrorMessage("Could not refresh status", err));
    } finally {
      setIsRefreshingStatus(false);
    }
  };

  const handleInterviewSend = async (
    text: string,
    options: { turnId?: string; speakReply?: boolean } = {},
  ) => {
    if (!sessionId || interviewReplyPendingRef.current || (!options.turnId && interviewBudget?.replies === 0)) {
      return;
    }
    const turnId = options.turnId ?? crypto.randomUUID();
    const userId = `user_${turnId}`;
    const assistantId = `assistant_${turnId}`;
    const message: UiMessage = { id: userId, role: "user", content: text, delivery: "pending", turnId };
    interviewReplyPendingRef.current = true;
    setInterviewIssue("");
    setIsSendingInterview(true);
    setInterviewMessages((previous) => previous.some((item) => item.id === userId)
      ? previous.map((item) => item.id === userId ? message : item)
      : [...previous, message]);

    let assistantMessage = "";
    try {
      const reply = await replyInterview(sessionId, text, turnId);
      assistantMessage = reply.agentMessage;
      setProfileCompleteness(reply.profileCompleteness);
      setIsReadyForGeneration(reply.isReadyForGeneration);
      if (reply.budget) setInterviewBudget(reply.budget);
      setInterviewMessages((previous) => previous
        .filter((item) => item.id !== assistantId)
        .flatMap((item): UiMessage[] => item.id === userId
          ? [
            { ...message, delivery: undefined },
            { id: assistantId, role: "assistant", content: reply.agentMessage },
          ]
          : [item]));
      stopInterviewPlayback();
      setLastReplyAudioBlob(null);
      setLastAssistantReplyText(reply.agentMessage);
    } catch (err) {
      if (err instanceof ApiError && err.budget) setInterviewBudget(err.budget);
      const retryable = !(err instanceof ApiError) || err.status === 409 || err.status >= 500;
      const failure = requestErrorMessage("Could not get a reply", err);
      setInterviewMessages((previous) => previous.map((item) => item.id === userId
        ? { ...message, delivery: "failed", failure, retryable }
        : item));
    } finally {
      setIsSendingInterview(false);
      interviewReplyPendingRef.current = false;
    }

    if (assistantMessage && options.speakReply !== false) {
      await synthesizeAndPlayInterviewReply(assistantMessage);
    }
  };

  const retryInterviewMessage = (message: UiMessage) => {
    if (message.turnId && message.retryable) {
      void handleInterviewSend(message.content, { turnId: message.turnId });
    }
  };

  const stopInterviewRecording = (cancelled = false) => {
    interviewPressActiveRef.current = false;
    if (interviewRecordingTimerRef.current !== null) {
      clearTimeout(interviewRecordingTimerRef.current);
      interviewRecordingTimerRef.current = null;
    }
    const recorder = interviewRecorderRef.current;
    if (recorder && recorder.state !== "inactive") {
      interviewRecorderCancelledRef.current = cancelled;
      recorder.stop();
    }
  };

  const transcribeInterviewClip = async (clip: Blob) => {
    setInterviewIssue("");
    setRetryInterviewClip(null);
    setIsTranscribingInterview(true);
    let transcript = "";
    try {
      const response = await transcribeInterviewAudio({
        sessionId,
        audioBlob: clip,
        onClipLimit: () => setInterviewRecordingNotice(`Only the first ${MAX_VOICE_CLIP_SECONDS} seconds fit in this recording.`),
      });
      if (response.budget) setInterviewBudget(response.budget);
      transcript = response.transcriptText.trim();
      if (!transcript) {
        setInterviewIssue("No speech was transcribed. Try recording again or type your answer.");
      }
    } catch (err) {
      if (err instanceof ApiError && err.budget) setInterviewBudget(err.budget);
      if (!(err instanceof ApiError) || err.status === 409 || err.status >= 500) {
        setRetryInterviewClip(clip);
      }
      setInterviewIssue(requestErrorMessage("Could not transcribe recording", err));
    } finally {
      setIsTranscribingInterview(false);
    }
    if (transcript) {
      await handleInterviewSend(transcript, { speakReply: true });
    }
  };

  const handleStartInterviewRecording = async () => {
    if (
      !sessionId || interviewBudget?.replies === 0 ||
      interviewRecorderRef.current || interviewRecorderStartingRef.current ||
      isTranscribingInterview || isSynthesizingInterview || interviewReplyPendingRef.current ||
      isCompletingOnboarding
    ) return;

    setInterviewIssue("");
    setInterviewRecordingNotice("");
    setRetryInterviewClip(null);
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
      setInterviewIssue("Microphone recording is unavailable in this browser. You can type your answer.");
      return;
    }

    interviewPressActiveRef.current = true;
    interviewRecorderStartingRef.current = true;
    setIsStartingInterviewRecording(true);
    try {
      stopInterviewPlayback();
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (!interviewPressActiveRef.current) {
        stream.getTracks().forEach((track) => track.stop());
        return;
      }
      interviewStreamRef.current = stream;
      const captions = await prepareLiveInterviewCaptions(
        stream,
        () => getInterviewLiveToken(sessionId),
        setLiveCaption,
        () => {
          setLiveCaption("");
          setInterviewRecordingNotice("Live captions unavailable. The recording will be transcribed after release.");
        },
      );
      if (!interviewPressActiveRef.current || interviewStreamRef.current !== stream) {
        captions?.cancel();
        if (interviewStreamRef.current === stream) releaseInterviewMic();
        return;
      }
      interviewCaptionsRef.current = captions;
      if (!captions) {
        setInterviewRecordingNotice("Live captions unavailable. The recording will be transcribed after release.");
      }

      const mimeType = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4"].find((type) =>
        MediaRecorder.isTypeSupported(type),
      );
      const recorder = new MediaRecorder(stream, mimeType ? { mimeType } : undefined);
      interviewRecorderRef.current = recorder;
      interviewRecorderCancelledRef.current = false;

      recorder.ondataavailable = (event) => {
        if (interviewRecorderRef.current === recorder && event.data.size > 0) {
          interviewChunksRef.current.push(event.data);
        }
      };
      recorder.onstop = async () => {
        if (interviewRecorderRef.current !== recorder) return;
        const cancelled = interviewRecorderCancelledRef.current;
        const blob = new Blob(interviewChunksRef.current, { type: recorder.mimeType || "audio/webm" });
        const finalTranscript = !cancelled && captions ? captions.finish() : null;
        releaseInterviewMic(Boolean(finalTranscript));
        if (cancelled) return;

        if (finalTranscript) {
          setIsTranscribingInterview(true);
          const text = await finalTranscript;
          if (interviewCaptionsRef.current !== captions) return;
          interviewCaptionsRef.current = null;
          setLiveCaption("");
          setIsTranscribingInterview(false);
          if (text) {
            await handleInterviewSend(text, { speakReply: true });
            return;
          }
        }

        if (!blob.size) {
          setInterviewIssue("No audio was captured. Try again or type your answer.");
          return;
        }
        await transcribeInterviewClip(blob);
      };
      recorder.onerror = () => {
        releaseInterviewMic();
        setInterviewIssue("Recording failed. Try again or type your answer.");
      };

      recorder.start();
      captions?.start();
      setIsRecordingInterview(true);
      interviewRecordingTimerRef.current = setTimeout(() => {
        setInterviewRecordingNotice(`Recording stopped at the ${MAX_VOICE_CLIP_SECONDS}-second limit.`);
        stopInterviewRecording();
      }, MAX_VOICE_CLIP_SECONDS * 1_000);
    } catch (err) {
      releaseInterviewMic();
      setInterviewIssue(requestErrorMessage("Microphone unavailable", err));
    } finally {
      interviewRecorderStartingRef.current = false;
      setIsStartingInterviewRecording(false);
    }
  };

  const handleReplayInterviewAudio = async () => {
    if (isSynthesizingInterview || (!lastReplyAudioBlob && !lastAssistantReplyText.trim())) return;
    setInterviewIssue("");
    try {
      if (lastReplyAudioBlob) {
        await playInterviewAudioBlob(lastReplyAudioBlob);
      } else {
        await synthesizeAndPlayInterviewReply(lastAssistantReplyText);
      }
    } catch (err) {
      setInterviewIssue(requestErrorMessage("Playback failed", err));
    }
  };

  const handleComplete = async () => {
    if (!sessionId) {
      return;
    }

    setError("");
    setInfo("");
    setIsCompletingOnboarding(true);

    try {
      const saved = await getPipelineStatus(sessionId);
      if (saved.userProfile && saved.currentSelf && saved.futureSelves.length) {
        setPipelineStatus(saved);
        showExploration(saved.userProfile, saved.currentSelf, saved.futureSelves, saved.conversationHistories);
        return;
      }

      if (!saved.userProfile || !saved.currentSelf) {
        setInfo("Creating your profile…");
      }
      const completed = saved.userProfile && saved.currentSelf
        ? { userProfile: saved.userProfile, currentSelf: saved.currentSelf }
        : await completeInterview(sessionId);
      setInfo("Creating your future selves…");
      const exploration = await startExploration(sessionId, 3);
      showExploration(completed.userProfile, completed.currentSelf, exploration.futureSelves);
      if (isPrivate) {
        void getPipelineStatus(sessionId).then(setPipelineStatus).catch(() => {});
      }
    } catch (err) {
      setInfo("");
      withError("Could not complete onboarding", err);
    } finally {
      setIsCompletingOnboarding(false);
    }
  };


  const handleSendConversation = async (
    message: string,
    options: { speakReply?: boolean } = {},
  ) => {
    if (!sessionId || !activeSelfId) {
      return;
    }

    setError("");
    setInfo("");
    setConversationVoiceIssue("");
    setIsSendingConversation(true);

    const targetSelfId = activeSelfId;
    const existing = historiesBySelf[targetSelfId] || [];
    let assistantMessage = "";

    try {
      const response = await replyConversation({
        sessionId,
        selfId: targetSelfId,
        message,
        history: existing,
      });

      setHistoriesBySelf((prev) => ({
        ...prev,
        [targetSelfId]: response.history,
      }));
      assistantMessage = response.reply;
      setLastConversationReplyAudioBlob(null);
      setLastConversationReplyText(response.reply);

      setInfo(response.branchName ? `Branch: ${response.branchName}` : "Response received");
    } catch (err) {
      withError("Conversation request failed", err);
    } finally {
      setIsSendingConversation(false);
    }

    if (assistantMessage && options.speakReply !== false) {
      await synthesizeAndPlayConversationReply(assistantMessage, targetSelfId);
    }
  };

  const handleStopConversationRecording = () => {
    const turn = conversationRecordingRef.current;
    if (turn?.recorder?.state === "recording") {
      turn.recorder.stop();
    } else if (turn && !turn.recorder) {
      releaseConversationMic();
    }
  };

  const handleStartConversationRecording = async () => {
    if (
      !sessionId || !activeSelfId || conversationRecordingRef.current ||
      isSendingConversation || isSynthesizingConversation || isBranching
    ) return;

    setError("");
    setConversationVoiceIssue("");
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
      setConversationVoiceIssue("Microphone recording is unavailable in this browser. You can type your message.");
      return;
    }

    const selfId = activeSelfId;
    const turn: ConversationRecording = { abort: new AbortController() };
    const isCurrent = () => conversationRecordingRef.current === turn;
    conversationRecordingRef.current = turn;
    setIsStartingConversationRecording(true);
    stopConversationPlayback();

    const showRecordingFallback = () => {
      if (!isCurrent()) return;
      setConversationLiveCaption("");
      setConversationCaptionUnavailable(true);
    };

    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (!isCurrent()) {
        stream.getTracks().forEach((track) => track.stop());
        return;
      }
      turn.stream = stream;
      const captions = await prepareLiveInterviewCaptions(
        stream,
        () => getInterviewLiveToken(sessionId),
        (text) => { if (isCurrent()) setConversationLiveCaption(text); },
        showRecordingFallback,
      );
      if (!isCurrent()) {
        captions?.cancel();
        return;
      }
      turn.captions = captions;
      if (!captions) showRecordingFallback();

      const mimeType = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4"].find((type) =>
        MediaRecorder.isTypeSupported(type),
      );
      const recorder = new MediaRecorder(stream, mimeType ? { mimeType } : undefined);
      const chunks: Blob[] = [];
      turn.recorder = recorder;
      recorder.ondataavailable = (event) => {
        if (isCurrent() && event.data.size > 0) chunks.push(event.data);
      };
      recorder.onerror = () => {
        if (!isCurrent()) return;
        releaseConversationMic();
        setConversationVoiceIssue("Recording failed. Try again or type your message.");
      };
      recorder.onstop = async () => {
        if (!isCurrent()) return;
        const finalTranscript = captions?.finish().catch(() => "");
        stream.getTracks().forEach((track) => track.stop());
        turn.stream = undefined;
        setIsRecordingConversation(false);
        setIsTranscribingConversation(true);

        let transcript = "";
        try {
          transcript = (await finalTranscript)?.trim() ?? "";
          if (!isCurrent()) return;
          if (!transcript) {
            const blob = new Blob(chunks, { type: recorder.mimeType || "audio/webm" });
            if (!blob.size) throw new Error("No audio was captured. Try again or type your message.");
            showRecordingFallback();
            const result = await transcribeConversationAudio({
              sessionId,
              selfId,
              audioBlob: blob,
              signal: turn.abort.signal,
            });
            transcript = result.transcriptText.trim();
            if (!transcript) throw new Error("Couldn't transcribe that turn. Try again or type your message.");
          }
        } catch (err) {
          if (isCurrent()) setConversationVoiceIssue(requestErrorMessage("Could not transcribe recording", err));
        }

        if (!isCurrent()) return;
        releaseConversationMic();
        if (transcript) void handleSendConversation(transcript, { speakReply: true });
      };

      recorder.start();
      captions?.start();
      setIsStartingConversationRecording(false);
      setIsRecordingConversation(true);
    } catch (err) {
      if (!isCurrent()) return;
      releaseConversationMic();
      setConversationVoiceIssue(requestErrorMessage("Microphone unavailable", err));
    }
  };

  const handleReplayConversationAudio = async () => {
    if (!activeSelfId) {
      return;
    }
    if (!lastConversationReplyAudioBlob && !lastConversationReplyText.trim()) {
      return;
    }

    setConversationVoiceIssue("");
    try {
      if (lastConversationReplyAudioBlob) {
        await playConversationAudioBlob(lastConversationReplyAudioBlob);
        return;
      }
      await synthesizeAndPlayConversationReply(lastConversationReplyText, activeSelfId);
    } catch (err) {
      setConversationVoiceIssue(requestErrorMessage("Playback failed", err));
    }
  };

  const handleBranch = async (numFutures: number, branchDecision: string) => {
    if (!sessionId || !activeSelfId || !activeSelf) {
      return;
    }

    setError("");
    setInfo("");
    setIsBranching(true);

    try {
      const result = await branchConversation({
        sessionId,
        parentSelfId: activeSelfId,
        numFutures,
        branchDecision,
      });

      setFutureSelves((prev) => mergeSelves(prev, result.childSelves));

      setHistoriesBySelf((prev) => {
        const next = { ...prev };
        for (const child of result.childSelves) {
          if (!next[child.id]) {
            next[child.id] = [];
          }
        }
        return next;
      });

      const status = await getPipelineStatus(sessionId);
      setPipelineStatus(status);

      setInfo(`${result.childSelves.length} new paths added.`);
      setStep("selection");
    } catch (err) {
      withError("Branching failed", err);
    } finally {
      setIsBranching(false);
    }
  };

  if (isRecruiter && !recruiterSession) {
    return (
      <AppShell>
        <div className="topbar"><p className="brand">Tomorrow You</p></div>
        <RecruiterInviteScreen
          key={entryHash}
          initialCode={entryHash.startsWith("#invite=") ? entryHash.slice(8) : ""}
          onSession={acceptRecruiterSession}
        />
      </AppShell>
    );
  }

  if (entryHash === "#demo") {
    return (
      <AppShell>
        <div className="topbar"><p className="brand">Tomorrow You</p></div>
        <PublicDemoScreen />
      </AppShell>
    );
  }

  return (
    <AppShell>
      <div className="topbar">
        <p className="brand">Tomorrow You</p>
        {isPrivate && sessionId ? <p className="session-chip">Session {sessionId}</p> : null}
      </div>

      {error ? <div className="banner error-banner" role="alert">{error}</div> : null}
      {info && step === "interview" ? <div className="banner info-banner">{info}</div> : null}

      {isPrivate && pipelineStatus ? (
        <div className="banner status-banner">
          <span>Phase: {pipelineStatus.phase}</span>
          <span>Depth: {pipelineStatus.explorationDepth}</span>
          <span>Futures: {pipelineStatus.futureSelvesCount}</span>
        </div>
      ) : null}

      {step === "landing" ? (
        <LandingScreen
          isLoading={isStarting}
          isPrivate={isPrivate}
          onBegin={handleStart}
          recruiterSession={isRecruiter ? recruiterSession : undefined}
        />
      ) : null}

      {step === "interview" ? (
        <InterviewScreen
          sessionId={sessionId}
          profileCompleteness={profileCompleteness}
          isReadyForGeneration={isReadyForGeneration}
          isSending={isSendingInterview}
          isRefreshing={isRefreshingStatus}
          budget={interviewBudget}
          issue={interviewIssue}
          recordingNotice={interviewRecordingNotice}
          liveCaption={liveCaption}
          onRetryClip={retryInterviewClip ? () => transcribeInterviewClip(retryInterviewClip) : undefined}
          onRetryMessage={retryInterviewMessage}
          isCompleting={isCompletingOnboarding}
          isRecording={isRecordingInterview}
          isStartingRecording={isStartingInterviewRecording}
          isTranscribing={isTranscribingInterview}
          isSynthesizing={isSynthesizingInterview}
          isPlaying={isPlayingInterviewAudio}
          canReplayLastAudio={Boolean(lastReplyAudioBlob || lastAssistantReplyText.trim())}
          messages={interviewMessages}
          onSend={handleInterviewSend}
          onRefreshStatus={refreshInterviewStatus}
          onComplete={handleComplete}
          onStartRecording={handleStartInterviewRecording}
          onStopRecording={() => stopInterviewRecording()}
          onCancelRecording={() => stopInterviewRecording(true)}
          onReplayLastAudio={handleReplayInterviewAudio}
        />
      ) : null}

      {step === "profile" && userProfile && currentSelf ? (
        <ProfileRevealScreen
          sessionId={sessionId}
          profile={userProfile}
          currentSelf={currentSelf}
          allowPhotoUpload={isPrivate}
          onContinue={() => setStep("selection")}
        />
      ) : null}

      {step === "selection" ? (
        <SelfSelectionScreen
          futureSelves={futureSelves}
          activeSelfId={activeSelfId}
          dilemma={userProfile?.currentDilemma}
          notice={info}
          onBackToProfile={userProfile && currentSelf ? () => { setInfo(""); setStep("profile"); } : undefined}
          onSelectSelf={setActiveSelfId}
          onStartConversation={() => { setInfo(""); setStep("conversation"); }}
        />
      ) : null}

      {step === "conversation" && activeSelfId ? (
        <ConversationScreen
          futureSelves={futureSelves}
          activeSelfId={activeSelfId}
          historiesBySelf={historiesBySelf}
          isSendingMessage={isSendingConversation}
          isBranching={isBranching}
          isRecording={isRecordingConversation}
          isStartingRecording={isStartingConversationRecording}
          isTranscribing={isTranscribingConversation}
          liveCaption={conversationLiveCaption}
          captionsUnavailable={conversationCaptionUnavailable}
          voiceIssue={conversationVoiceIssue}
          isSynthesizing={isSynthesizingConversation}
          isPlaying={isPlayingConversationAudio}
          canReplayLastAudio={Boolean(lastConversationReplyAudioBlob || lastConversationReplyText.trim())}
          onChangeSelf={(selfId) => {
            releaseConversationMic();
            setActiveSelfId(selfId);
          }}
          onSendMessage={handleSendConversation}
          onBranch={handleBranch}
          onStartRecording={handleStartConversationRecording}
          onStopRecording={handleStopConversationRecording}
          onCancelRecording={releaseConversationMic}
          onReplayLastAudio={handleReplayConversationAudio}
          onBackToSelection={() => {
            releaseConversationMic();
            setInfo("");
            setStep("selection");
          }}
        />
      ) : null}
    </AppShell>
  );
}
