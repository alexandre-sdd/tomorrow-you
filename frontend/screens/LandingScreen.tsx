"use client";

import { FormEvent, useEffect, useState } from "react";
import { getRecruiterSession } from "@/lib/api";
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
  const [resumeSession, setResumeSession] = useState<string>();
  const isPublicEntry = !isPrivate && !recruiterSession;

  useEffect(() => {
    if (!isPublicEntry) return;
    let active = true;
    void getRecruiterSession().then(({ sessionId }) => {
      if (active) setResumeSession(sessionId);
    }).catch(() => {
      if (active) setResumeSession(undefined);
    });
    return () => { active = false; };
  }, [isPublicEntry]);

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
          {isLoading ? "Starting…" : resumeSession ? "Start a new interview" : "Start live interview"}
        </button>
        {isPublicEntry && resumeSession ? (
          <button
            type="button"
            className="ghost-button"
            disabled={isLoading}
            onClick={() => void onBegin({ sessionId: resumeSession, userName: "Guest" })}
          >
            Continue previous interview
          </button>
        ) : null}
      </form>
      {!isPrivate ? (
        <div className="hero-demo-link">
          <a href="#demo">Explore the guided demo</a>
          {isPublicEntry ? <a href="#invite">Use an invite code</a> : null}
        </div>
      ) : null}
    </section>
  );
}
