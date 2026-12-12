"use client";

import { useEffect, useState } from "react";
import { ScreenHeader } from "@/components/ScreenHeader";

const priorities = ["Stability", "Creative ownership", "Flexibility"] as const;
type Priority = (typeof priorities)[number];
const horizons = ["Three months", "One year"] as const;
type Horizon = (typeof horizons)[number];
type Topic = "firstStep" | "tradeoff";

const topics = [
  { id: "firstStep", label: "What did you do first?" },
  { id: "tradeoff", label: "What was the hardest trade-off?" },
] as const;

const futures = [
  {
    title: "The new role",
    priority: "Stability",
    summary: "Join a small product team and build design experience with a steady salary.",
    replies: {
      firstStep: "I asked to shadow a design review at work. That gave me a real project to talk about when I applied for junior product roles.",
      tradeoff: "I had less say over what I made. I picked a team that would teach me how to test ideas with customers, even if I couldn't pick every project.",
    },
    branches: [
      { title: "Deepen the craft", outcome: "I found a mentor and became the person our team called when a design needed research." },
      { title: "Lead a small team", outcome: "I volunteered to run a project from kickoff to launch and discovered I liked coaching new designers." },
    ],
  },
  {
    title: "The independent studio",
    priority: "Creative ownership",
    summary: "Build a small design practice around projects you choose.",
    replies: {
      firstStep: "I took one small paid project with a tight scope. I wanted to find out whether I liked doing the work when a client was counting on me.",
      tradeoff: "The creative freedom came with uneven income. I built a financial buffer and learned to price the discovery work as well as the design.",
    },
    branches: [
      { title: "Stay independent", outcome: "I chose a niche and kept the studio small enough to stay involved in every design." },
      { title: "Partner with another designer", outcome: "We split the work by strengths. I led discovery while my partner turned our findings into prototypes." },
    ],
  },
  {
    title: "The side project",
    priority: "Flexibility",
    summary: "Keep your current job and build a portfolio at a pace you control.",
    replies: {
      firstStep: "I set aside two evenings a week to improve a tool my volunteer group was already using. Their feedback kept the project grounded.",
      tradeoff: "Moving slowly was frustrating. I had to protect my evenings and choose one project small enough to finish.",
    },
    branches: [
      { title: "Keep it part-time", outcome: "I kept the parts I enjoyed and used the portfolio to take on more creative work in my current role." },
      { title: "Move into design", outcome: "After a few launches, I had enough examples of my work to apply for a full-time design role." },
    ],
  },
] as const;

const timing: Record<Horizon, string> = {
  "Three months": "I treated the first three months as a trial and set a date to review what I'd learned.",
  "One year": "Over the first year I checked in every few months to see whether the work still fit my priorities.",
};

export function PublicDemoScreen() {
  const [priority, setPriority] = useState<Priority | null>(null);
  const [horizon, setHorizon] = useState<Horizon | null>(null);
  const [future, setFuture] = useState<(typeof futures)[number] | null>(null);
  const [topic, setTopic] = useState<Topic | null>(null);
  const [branch, setBranch] = useState<number | null>(null);
  const [voiceMessage, setVoiceMessage] = useState("");

  useEffect(() => () => window.speechSynthesis?.cancel(), []);

  function resetReply() {
    window.speechSynthesis?.cancel();
    setVoiceMessage("");
    setTopic(null);
    setBranch(null);
  }

  function listen(content: string) {
    const speech = window.speechSynthesis;
    const localVoice = speech?.getVoices().find((voice) => voice.localService && /^en(?:-|_|$)/i.test(voice.lang));
    if (!localVoice) {
      setVoiceMessage("This browser has no on-device English voice available. The full text is shown below.");
      return;
    }
    speech.cancel();
    const utterance = new SpeechSynthesisUtterance(content);
    utterance.voice = localVoice;
    utterance.lang = localVoice.lang;
    utterance.onerror = ({ error }) => {
      if (error !== "interrupted" && error !== "canceled") {
        setVoiceMessage("Audio playback failed. The full text is shown below.");
      }
    };
    setVoiceMessage("");
    speech.speak(utterance);
  }

  const interviewQuestion = priority
    ? "How soon does Sam want to make a change?"
    : "What matters most to Sam in this career change?";
  const reply = future && topic && horizon ? `${future.replies[topic]} ${timing[horizon]}` : null;
  const branchDetail = future && branch !== null ? future.branches[branch] : null;
  const sortedFutures = [...futures].sort((a, b) => Number(b.priority === priority) - Number(a.priority === priority));

  return (
    <section className="stack-screen public-demo">
      <ScreenHeader
        title="Explore Sam’s possible futures"
        subtitle="Try a guided demo with scripted replies and your device’s voice. No account or personal information needed."
      />
      <div className="surface-card demo-panel" aria-live="polite">
        {!horizon ? (
          <>
            <h2>Interview</h2>
            <p>Sam is considering a move into product design.</p>
            <p>{interviewQuestion}</p>
            <div className="demo-actions">
              <button type="button" className="ghost-button" onClick={() => listen(interviewQuestion)}>Listen to the interviewer</button>
              {priority
                ? horizons.map((choice) => (
                    <button type="button" key={choice} onClick={() => { resetReply(); setHorizon(choice); }}>{choice}</button>
                  ))
                : priorities.map((choice) => (
                    <button type="button" key={choice} onClick={() => { resetReply(); setPriority(choice); }}>{choice}</button>
                  ))}
            </div>
          </>
        ) : !future ? (
          <>
            <h2>Choose a future self</h2>
            <p>Sam is prioritizing {priority?.toLowerCase()} and wants to explore a change within {horizon.toLowerCase()}.</p>
            <ul className="demo-options">
              {sortedFutures.map((option) => (
                <li className="demo-option" key={option.title}>
                  <h3>{option.title}</h3>
                  <p>{option.summary}</p>
                  <button type="button" onClick={() => setFuture(option)}>Talk to Sam from {option.title.toLowerCase()}</button>
                </li>
              ))}
            </ul>
          </>
        ) : (
          <>
            <h2>{future.title}</h2>
            <div className="demo-actions">
              {topics.map(({ id, label }) => (
                <button key={id} type="button" className="ghost-button" aria-pressed={id === topic}
                  onClick={() => { resetReply(); setTopic(id); }}>
                  {label}
                </button>
              ))}
            </div>
            {reply && (
              <>
                <p className="demo-reply">{reply}</p>
                <div className="demo-actions">
                  <button type="button" className="ghost-button" onClick={() => listen(reply)}>Listen to future Sam</button>
                </div>
                <h3>Branch this future</h3>
                <div className="demo-actions">
                  {future.branches.map(({ title }, index) => (
                    <button type="button" key={title} aria-pressed={index === branch} onClick={() => setBranch(index)}>{title}</button>
                  ))}
                </div>
                {branchDetail && <p className="demo-reply">{branchDetail.outcome}</p>}
              </>
            )}
            <button type="button" className="ghost-button" onClick={() => { resetReply(); setFuture(null); }}>Choose another future</button>
          </>
        )}
        {voiceMessage && <p role="status">{voiceMessage}</p>}
      </div>
      <div className="demo-actions">
        <button type="button" className="ghost-button"
          onClick={() => { resetReply(); setPriority(null); setHorizon(null); setFuture(null); }}>
          Restart demo
        </button>
        <a href="#">Back to live interviews</a>
      </div>
    </section>
  );
}
