"use client";

import { useEffect, useRef } from "react";
import { MessageBubble } from "./MessageBubble";

export interface ChatMessage {
  id: string;
  role: "user" | "assistant" | "system";
  content: string;
  delivery?: "pending" | "failed";
  failure?: string;
  retryable?: boolean;
  turnId?: string;
}

interface ChatPanelProps {
  messages: ChatMessage[];
  emptyText: string;
  onRetry?: (message: ChatMessage) => void;
  retryDisabled?: boolean;
}

export function ChatPanel({ messages, emptyText, onRetry, retryDisabled }: ChatPanelProps) {
  const animatedIdsRef = useRef<Set<string>>(new Set());
  const panelRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    const panel = panelRef.current;
    if (!panel) {
      return;
    }
    panel.scrollTop = panel.scrollHeight;
  }, [messages]);

  return (
    <section ref={panelRef} className="chat-panel" aria-live="polite">
      {messages.length === 0 ? <p className="empty-text">{emptyText}</p> : null}
      {messages.map((message, index) => {
        const isLatestAssistant =
          message.role === "assistant" && index > 0 && index === messages.length - 1;
        const shouldAnimate =
          isLatestAssistant && !animatedIdsRef.current.has(message.id);

        return (
          <div key={message.id} className="chat-turn">
            <MessageBubble
              role={message.role}
              text={message.content}
              animate={shouldAnimate}
              onAnimationComplete={() => {
                animatedIdsRef.current.add(message.id);
              }}
            />
            {message.delivery === "pending" ? <small className="message-delivery">Waiting for reply…</small> : null}
            {message.delivery === "failed" ? (
              <div className="message-delivery">
                <span>{message.failure}</span>
                {message.retryable && onRetry ? (
                  <button type="button" className="ghost-button" disabled={retryDisabled} onClick={() => onRetry(message)}>
                    Retry message
                  </button>
                ) : null}
              </div>
            ) : null}
          </div>
        );
      })}
    </section>
  );
}
