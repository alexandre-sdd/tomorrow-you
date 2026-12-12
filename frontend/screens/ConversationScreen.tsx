"use client";

import { useMemo, useState } from "react";
import { ChatPanel } from "@/components/ChatPanel";
import { InputBar } from "@/components/InputBar";
import { buildFuturePaths, futurePathTitle } from "@/lib/futurePaths";
import type { SelfCard } from "@/lib/types";
import type { ConversationHistoryMessage } from "@/lib/api";
import { getTimeHorizonLabel } from "@/lib/timeHorizon";

interface ConversationScreenProps {
  futureSelves: SelfCard[];
  activeSelfId: string;
  historiesBySelf: Record<string, ConversationHistoryMessage[]>;
  isSendingMessage: boolean;
  isBranching: boolean;
  isRecording: boolean;
  isStartingRecording: boolean;
  isTranscribing: boolean;
  liveCaption: string;
  captionsUnavailable: boolean;
  voiceIssue: string;
  isSynthesizing: boolean;
  isPlaying: boolean;
  canReplayLastAudio: boolean;
  onChangeSelf: (selfId: string) => void;
  onSendMessage: (message: string) => Promise<void>;
  onBranch: (numFutures: number, decision: string) => Promise<void>;
  onStartRecording: () => Promise<void>;
  onStopRecording: () => void;
  onCancelRecording: () => void;
  onReplayLastAudio: () => Promise<void>;
  onBackToSelection: () => void;
}

export function ConversationScreen({
  futureSelves, activeSelfId, historiesBySelf, isSendingMessage, isBranching, isRecording, isStartingRecording,
  isTranscribing, liveCaption, captionsUnavailable, voiceIssue, isSynthesizing, isPlaying, canReplayLastAudio,
  onChangeSelf, onSendMessage, onBranch, onStartRecording, onStopRecording, onCancelRecording,
  onReplayLastAudio, onBackToSelection,
}: ConversationScreenProps) {
  const [decisionsBySelf, setDecisionsBySelf] = useState<Record<string, string>>({});
  const [branchCount, setBranchCount] = useState(3);
  const tree = useMemo(() => buildFuturePaths(futureSelves), [futureSelves]);
  const activeSelf = tree.byId.get(activeSelfId);
  const messages = (historiesBySelf[activeSelfId] ?? []).map((entry, index) => ({
    id: `${activeSelfId}_${index}`, role: entry.role, content: entry.content,
  }));

  const branchDecision = decisionsBySelf[activeSelfId] ?? "";
  const hasReply = messages.some(({ role }) => role === "assistant");
  const isBusy = isSendingMessage || isBranching || isTranscribing || isSynthesizing;
  const inputDisabled = isBusy || isStartingRecording || isRecording;
  const showLiveCaption = !captionsUnavailable && (isRecording || (isTranscribing && Boolean(liveCaption)));
  let voiceStatus = "";
  if (isStartingRecording) voiceStatus = "Preparing microphone…";
  else if (isRecording) voiceStatus = captionsUnavailable ? "Release to transcribe the recording." : "Recording…";
  else if (isTranscribing) voiceStatus = captionsUnavailable ? "Transcribing recording…" : "Finalizing transcript…";
  else if (isSynthesizing) voiceStatus = "Preparing spoken reply…";
  else if (isPlaying) voiceStatus = "Playing reply…";

  if (!activeSelf) {
    return (
      <section className="exploration-screen">
        <h1>Choose a path first</h1>
        <button type="button" onClick={onBackToSelection}>View paths</button>
      </section>
    );
  }

  const title = futurePathTitle(activeSelf.name);
  const parent = activeSelf.parentSelfId ? tree.byId.get(activeSelf.parentSelfId) : undefined;
  const children = tree.children.get(activeSelf.id) ?? [];

  return (
    <section className="exploration-screen future-conversation">
      <button type="button" className="ghost-button exploration-back" onClick={onBackToSelection}>
        <span aria-hidden="true">←</span> Back to paths
      </button>

      <header className="future-conversation-heading">
        <span className="path-node-mark" aria-hidden="true">
          {activeSelf.avatarUrl ? <img src={activeSelf.avatarUrl} alt="" /> : <span />}
        </span>
        <div>
          <p>{getTimeHorizonLabel(activeSelf.depthLevel)}</p>
          <h1>{title}</h1>
        </div>
      </header>

      <div className="future-conversation-layout">
        <div className="future-conversation-chat">
          <ChatPanel messages={messages} emptyText="Ask what life is like on this path." />

          <InputBar
            placeholder="Ask your future self..."
            liveCaption={showLiveCaption ? liveCaption : undefined}
            submitLabel={isSendingMessage ? "Sending..." : "Send"}
            disabled={inputDisabled}
            secondaryActionLabel={isRecording ? "■" : "🎙"}
            secondaryActionTitle={isRecording || isStartingRecording ? "Release to stop" : "Hold to talk"}
            secondaryActionClassName={isRecording ? "recording-button icon-button" : "ghost-button icon-button"}
            secondaryActionDisabled={isBusy}
            onSecondaryActionPressStart={onStartRecording}
            onSecondaryActionPressEnd={onStopRecording}
            onSecondaryActionPressCancel={onCancelRecording}
            onSubmit={onSendMessage}
          />

          {voiceStatus || voiceIssue || canReplayLastAudio ? (
            <div className="future-voice-actions">
              {canReplayLastAudio ? (
                <button type="button" className="ghost-button" onClick={onReplayLastAudio} disabled={inputDisabled}>
                  Play last reply
                </button>
              ) : null}
              {voiceIssue ? <p className="voice-status" role="alert">{voiceIssue}</p> : null}
              {voiceStatus ? <p className="voice-status" role="status">{voiceStatus}</p> : null}
            </div>
          ) : null}
        </div>

        <aside className="conversation-path-details">
          <details className="exploration-disclosure">
            <summary>About this path</summary>
            <dl>
              <div><dt>What you prioritize</dt><dd>{activeSelf.optimizationGoal}</dd></div>
              <div><dt>The trade-off</dt><dd>{activeSelf.tradeOff}</dd></div>
            </dl>
          </details>

          {parent || children.length ? (
            <div className="related-paths" aria-label="Related paths">
              {parent ? (
                <button type="button" className="ghost-button" onClick={() => onChangeSelf(parent.id)}>
                  <span aria-hidden="true">↑</span> {futurePathTitle(parent.name)}
                </button>
              ) : null}
              {children.map((child) => (
                <button key={child.id} type="button" className="ghost-button" onClick={() => onChangeSelf(child.id)}>
                  <span aria-hidden="true">↳</span> {futurePathTitle(child.name)}
                </button>
              ))}
            </div>
          ) : null}

          {hasReply ? (
            <details className="exploration-disclosure" key={activeSelfId}>
              <summary>Explore another decision</summary>
              <form
                className="future-branch-form"
                onSubmit={(event) => {
                  event.preventDefault();
                  if (branchDecision.trim() && !inputDisabled) void onBranch(branchCount, branchDecision.trim());
                }}
              >
                <label>
                  What would you do differently?
                  <input
                    value={branchDecision}
                    placeholder="I take the job and stay in my city"
                    maxLength={500}
                    disabled={isBranching}
                    onChange={(event) => {
                      const decision = event.target.value;
                      setDecisionsBySelf((previous) => ({ ...previous, [activeSelfId]: decision }));
                    }}
                  />
                </label>
                <label>
                  Outcomes to explore
                  <select value={branchCount} onChange={(event) => setBranchCount(Number(event.target.value))} disabled={isBranching}>
                    <option value={2}>2</option><option value={3}>3</option>
                  </select>
                </label>
                <button type="submit" disabled={inputDisabled || !branchDecision.trim()}>
                  {isBranching ? "Creating paths…" : "Create branches"}
                </button>
              </form>
            </details>
          ) : null}
        </aside>
      </div>
    </section>
  );
}
