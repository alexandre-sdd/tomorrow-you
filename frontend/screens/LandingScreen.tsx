"use client";

import { FormEvent, useState } from "react";
import { ScreenHeader } from "@/components/ScreenHeader";

interface LandingScreenProps {
  isLoading: boolean;
  recruiterSession?: string;
  onBegin: (params: { sessionId: string; userName: string }) => Promise<void>;
}

function defaultSessionId(): string {
  return `web_${Date.now()}`;
}

export function LandingScreen({ isLoading, recruiterSession, onBegin }: LandingScreenProps) {
  const [sessionId, setSessionId] = useState(defaultSessionId());
  const [userName, setUserName] = useState(recruiterSession ? "Guest" : "User");

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    await onBegin({ sessionId: recruiterSession ?? sessionId.trim(), userName: userName.trim() || "User" });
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
      {recruiterSession
        ? <p className="status-hint">This invite includes one interview and one decision branch. Voice input captures the first 30 seconds per recording. You can use a fictional name and situation.</p>
        : <a href="#invite">Have a recruiter invite?</a>}
      <form className="hero-form" onSubmit={submit}>
        {!recruiterSession && <label>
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
            maxLength={recruiterSession ? 60 : undefined}
            onChange={(event) => setUserName(event.target.value)}
            disabled={isLoading}
            required
          />
        </label>
        <button type="submit" disabled={isLoading || !sessionId.trim()}>
          {isLoading ? "Starting..." : "Begin your journey"}
        </button>
      </form>
    </section>
  );
}
