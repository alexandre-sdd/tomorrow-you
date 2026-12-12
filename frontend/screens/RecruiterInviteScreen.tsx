"use client";

import { FormEvent, useEffect, useState } from "react";
import { ScreenHeader } from "@/components/ScreenHeader";
import { redeemRecruiterInvite, getRecruiterSession } from "@/lib/api";

interface RecruiterInviteScreenProps {
  initialCode: string;
  onSession: (sessionId: string) => void;
}

export function RecruiterInviteScreen({ initialCode, onSession }: RecruiterInviteScreenProps) {
  const [code, setCode] = useState(initialCode);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (initialCode) return;
    let mounted = true;
    void getRecruiterSession(true).then(({ sessionId }) => {
      if (mounted) onSession(sessionId);
    }).catch(() => {});
    return () => { mounted = false; };
  }, [initialCode, onSession]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setIsSubmitting(true);
    try {
      const { sessionId } = await redeemRecruiterInvite(code.trim());
      onSession(sessionId);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not open this invite.");
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <section className="hero-card">
      <ScreenHeader
        title="Open your Tomorrow You invite"
        subtitle="Enter the code you received to try the interview, talk to a future self, and branch from a decision."
      />
      <form className="hero-form" onSubmit={submit}>
        <label>
          <span>Invite code</span>
          <input
            value={code}
            onChange={(event) => setCode(event.target.value)}
            type="password"
            autoComplete="off"
            maxLength={43}
            required
          />
        </label>
        {error && <div role="alert" className="banner error-banner">{error}</div>}
        <button type="submit" disabled={isSubmitting || !code.trim()}>
          {isSubmitting ? "Opening…" : "Open invite"}
        </button>
      </form>
      <p className="hero-demo-link"><a href="#demo">Explore the guided demo</a></p>
    </section>
  );
}
