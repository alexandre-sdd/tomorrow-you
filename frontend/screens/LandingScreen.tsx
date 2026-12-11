"use client";

import { FormEvent, useState } from "react";
import { ScreenHeader } from "@/components/ScreenHeader";

interface LandingScreenProps {
  isLoading: boolean;
  isPrivate: boolean;
  recruiterSession?: string;
  onBegin: (params: { sessionId?: string; userName: string }) => Promise<void>;
}

function defaultSessionId(): string {
  return `web_${Date.now()}`;
}

export function LandingScreen({ isLoading, isPrivate, recruiterSession, onBegin }: LandingScreenProps) {
  const [sessionId, setSessionId] = useState(defaultSessionId());
  const [userName, setUserName] = useState(isPrivate ? "User" : "");

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    await onBegin({ sessionId: isPrivate ? sessionId.trim() : recruiterSession, userName: userName.trim() || "Guest" });
  };

  return (
    <section className="hero-card">
      <div className="hero-icon" aria-hidden="true">
        ✧
      </div>
      <ScreenHeader
        title="Meet the future versions of you"
        subtitle="An AI gets to know your values and crossroads, then helps you explore your multiverse one path at a time."
      />
      <form className="hero-form" onSubmit={submit}>
        {isPrivate && <label>
          <span>Session ID</span>
          <input
            value={sessionId}
            onChange={(event) => setSessionId(event.target.value)}
            disabled={isLoading}
            required
          />
        </label>}
        <label>
          <span>Name</span>
          <input
            value={userName}
            placeholder="What should we call you?"
            maxLength={isPrivate ? undefined : 60}
            onChange={(event) => setUserName(event.target.value)}
            disabled={isLoading}
            required
          />
        </label>
        <button type="submit" disabled={isLoading || (isPrivate && !sessionId.trim())}>
          {isLoading ? "Starting..." : "Begin your journey"}
        </button>
      </form>
    </section>
  );
}
