"use client";

import { ChatPanel, type ChatMessage } from "@/components/ChatPanel";
import { InputBar } from "@/components/InputBar";
import { ScreenHeader } from "@/components/ScreenHeader";

import type { InterviewBudget } from "@/lib/api";
import { MAX_VOICE_CLIP_SECONDS } from "@/lib/recruiter";

interface InterviewScreenProps {
  sessionId: string;
  profileCompleteness: number;
  isReadyForGeneration: boolean;
  isSending: boolean;
  isRefreshing: boolean;
  isStartingRecording: boolean;
  budget: InterviewBudget | null;
  issue: string;
  recordingNotice: string;
  liveCaption: string;
  onRetryClip?: () => Promise<void>;
  onRetryMessage: (message: ChatMessage) => void;
  isCompleting: boolean;
  isRecording: boolean;
  isTranscribing: boolean;
  isSynthesizing: boolean;
  isPlaying: boolean;
  canReplayLastAudio: boolean;
  messages: ChatMessage[];
  onSend: (text: string) => Promise<void>;
  onRefreshStatus: () => Promise<void>;
  onComplete: () => Promise<void>;
  onStartRecording: () => Promise<void>;
  onStopRecording: () => void;
  onCancelRecording: () => void;
  onReplayLastAudio: () => Promise<void>;
}

export function InterviewScreen({
  sessionId,
  profileCompleteness,
  isReadyForGeneration,
  isSending,
  isRefreshing,
  isStartingRecording,
  budget,
  issue,
  recordingNotice,
  liveCaption,
  onRetryClip,
  onRetryMessage,
  isCompleting,
  isRecording,
  isTranscribing,
  isSynthesizing,
  isPlaying,
  canReplayLastAudio,
  messages,
  onSend,
  onRefreshStatus,
  onComplete,
  onStartRecording,
  onStopRecording,
  onCancelRecording,
  onReplayLastAudio,
}: InterviewScreenProps) {
  const completionPct = profileCompleteness * 100;
  const canComplete = isReadyForGeneration;
  const repliesExhausted = budget?.replies === 0;
  const inReserve = Boolean(budget && budget.regularReplies === 0 && budget.replies > 0);
  const isVoiceBusy = isTranscribing || isSynthesizing;
  const mutationBusy = isSending || isCompleting || isVoiceBusy;
  const isBusy = mutationBusy || isRecording || isStartingRecording;
  const recordButtonLabel = isRecording ? "■" : "🎙";
  const isGreeting = messages.length === 1 && messages[0].role === "assistant";
  const recordButtonTitle = isRecording ? "Release to send recording" : "Hold to talk";
  const voiceStatus = isRecording
    ? `Recording · up to ${MAX_VOICE_CLIP_SECONDS} seconds`
    : isStartingRecording
      ? "Waiting for microphone…"
      : isTranscribing
        ? "Finalizing transcript…"
        : isSending
          ? "Waiting for reply…"
          : isSynthesizing
            ? "Preparing spoken reply…"
            : isPlaying
              ? "Playing reply…"
              : repliesExhausted
                ? ""
                : `Hold to talk · up to ${MAX_VOICE_CLIP_SECONDS} seconds`;

  return (
    <section className="stack-screen">
      <ScreenHeader
        eyebrow={`Session ${sessionId}`}
        title="Your Multiverse Interview"
        subtitle="Answer naturally. The interviewer builds your profile in real time."
      />

      <div className="surface-card status-card">
        <div className="status-row">
          <span>Profile completeness</span>
          <strong>{completionPct.toFixed(1)}%</strong>
        </div>
        <div className="progress-track" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(completionPct)}>
          <span style={{ width: `${Math.max(4, Math.round(completionPct))}%` }} />
        </div>
        <div className="status-actions">
          <button type="button" className="ghost-button" onClick={onRefreshStatus} disabled={isBusy || isRefreshing}>
            {isRefreshing ? "Refreshing…" : "Refresh status"}
          </button>
          <button
            type="button"
            onClick={onComplete}
            disabled={isBusy || !canComplete}
            title={canComplete ? "" : "Complete unlocks at 50% profile completeness"}
          >
            {isCompleting ? "Generating current self..." : "Complete and generate futures"}
          </button>
        </div>
        <div className="voice-actions">
          <button
            type="button"
            className="ghost-button"
            onClick={onReplayLastAudio}
            disabled={!canReplayLastAudio || isBusy}
          >
            {isGreeting ? "Play greeting" : "Play last reply"}
          </button>
          {voiceStatus ? <p className="voice-status" role="status">{voiceStatus}</p> : null}
        </div>
        {!canComplete && !repliesExhausted ? (
          <p className="status-hint">Reach 50% to unlock completion.</p>
        ) : null}
        {budget ? (
          <p className="status-hint">
            {repliesExhausted
              ? canComplete
                ? "All replies used. You can still generate futures."
                : "This session has used all its replies and is below 50%. Your conversation is still here."
              : inReserve
                ? `${budget.replies} reserved ${budget.replies === 1 ? "reply" : "replies"} left for focused follow-up questions.`
                : `${budget.regularReplies} regular ${budget.regularReplies === 1 ? "reply" : "replies"} left.`}
          </p>
        ) : null}
        {recordingNotice ? <p className="status-hint" role="status">{recordingNotice}</p> : null}
        {issue ? <p className="status-hint" role="alert">{issue}</p> : null}
        {onRetryClip && !repliesExhausted ? (
          <button type="button" className="ghost-button" disabled={isBusy} onClick={onRetryClip}>
            Retry transcription
          </button>
        ) : null}
      </div>

      <ChatPanel
        messages={messages}
        emptyText="Interview will appear here after session starts."
        onRetry={onRetryMessage}
        retryDisabled={isBusy}
      />

      <InputBar
        placeholder="Type your response..."
        liveCaption={isRecording || (isTranscribing && liveCaption) ? liveCaption : undefined}
        submitLabel={isSending ? "Sending..." : "Send"}
        clearOnSubmit
        disabled={isBusy || repliesExhausted}
        secondaryActionLabel={recordButtonLabel}
        secondaryActionTitle={recordButtonTitle}
        secondaryActionClassName={isRecording ? "recording-button icon-button" : "ghost-button icon-button"}
        secondaryActionDisabled={mutationBusy || repliesExhausted}
        onSecondaryActionPressStart={onStartRecording}
        onSecondaryActionPressEnd={onStopRecording}
        onSecondaryActionPressCancel={onCancelRecording}
        onSubmit={onSend}
      />
    </section>
  );
}
