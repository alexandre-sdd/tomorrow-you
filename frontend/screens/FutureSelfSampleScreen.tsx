"use client";

import { useEffect, useRef, useState } from "react";
import { ScreenHeader } from "@/components/ScreenHeader";
import lines from "@/lib/futureSelfSample.json";

type LineId = keyof typeof lines;
type Choice = { text: string; next: LineId };

const audioSources: Record<LineId, URL> = {
  hello: new URL("../assets/future-self-sample/hello.m4a", import.meta.url),
  afraid: new URL("../assets/future-self-sample/afraid.m4a", import.meta.url),
  quit: new URL("../assets/future-self-sample/quit.m4a", import.meta.url),
  regret: new URL("../assets/future-self-sample/regret.m4a", import.meta.url),
  maya: new URL("../assets/future-self-sample/maya.m4a", import.meta.url),
};

const choices: Partial<Record<LineId, Choice[]>> = {
  hello: [
    { text: "Weren’t you scared to apply?", next: "afraid" },
    { text: "Wait, did you just quit?", next: "quit" },
  ],
  afraid: [{ text: "Do you ever miss the old job?", next: "regret" }],
  quit: [{ text: "How did you ask Maya?", next: "maya" }],
};

export function FutureSelfSampleScreen() {
  const [replies, setReplies] = useState<Choice[]>([]);
  const [playing, setPlaying] = useState<LineId | null>(null);
  const [audioError, setAudioError] = useState(false);
  const screenRef = useRef<HTMLElement>(null);
  const audioRef = useRef<HTMLAudioElement>(null);
  const choicesRef = useRef<HTMLDivElement>(null);
  const latestLine = replies.at(-1)?.next ?? "hello";
  const nextChoices = choices[latestLine];

  useEffect(() => {
    const audio = audioRef.current;
    screenRef.current?.focus();
    return () => audio?.pause();
  }, []);

  useEffect(() => {
    if (replies.length) {
      choicesRef.current?.querySelector("button")?.focus();
    }
  }, [replies]);

  function playLine(line: LineId) {
    const audio = audioRef.current;
    if (!audio) return;
    if (playing === line) {
      audio.pause();
      setPlaying(null);
      return;
    }

    setAudioError(false);
    audio.src = audioSources[line].href;
    setPlaying(line);
    void audio.play().catch((error: unknown) => {
      // A different reply or a reset can interrupt playback before it starts.
      if (error instanceof DOMException && error.name === "AbortError") return;
      setPlaying(null);
      setAudioError(true);
    });
  }

  function restart() {
    audioRef.current?.pause();
    setPlaying(null);
    setAudioError(false);
    setReplies([]);
    screenRef.current?.focus();
  }

  function choose(reply: Choice) {
    setReplies([...replies, reply]);
    playLine(reply.next);
  }

  function futureMessage(line: LineId, description: string) {
    const label = playing === line ? "Pause" : "Play";
    return (
      <li className="sample-message" key={line}>
        <p className="sample-speaker">Future Sam</p>
        <p>{lines[line]}</p>
        <button
          type="button"
          className="sample-play ghost-button"
          aria-label={`${label} ${description}`}
          onClick={() => playLine(line)}
        >
          {label} voice
        </button>
      </li>
    );
  }

  return (
    <section id="talk" ref={screenRef} tabIndex={-1} className="stack-screen public-demo future-sample">
      <ScreenHeader
        title="A chat with future you"
        subtitle="You’re Sam, thinking about a move into product design. Your future self is three years ahead."
      />
      <p className="status-hint">Fictional conversation · Choose a reply to talk back</p>
      <div className="surface-card demo-panel">
        <audio ref={audioRef} preload="none" onEnded={() => setPlaying(null)} />
        <div role="log" aria-label="Conversation with future Sam">
          <ol className="sample-transcript">
            {futureMessage("hello", "future Sam’s opening message")}
            {replies.map((reply) => [
              <li key={`you-${reply.next}`} className="sample-message sample-user">
                <p className="sample-speaker">You</p>
                <p>{reply.text}</p>
              </li>,
              futureMessage(reply.next, `future Sam’s reply to “${reply.text}”`),
            ])}
          </ol>
        </div>
        {audioError && <p role="status">Audio couldn’t play. You can read the reply or try playing it again.</p>}
        <div className="sample-choices" ref={choicesRef}>
          {nextChoices ? nextChoices.map((reply) => (
            <button type="button" key={reply.next} onClick={() => choose(reply)}>{reply.text}</button>
          )) : (
            <>
              <button type="button" className="ghost-button" onClick={restart}>Start over</button>
              <a href="#demo">Explore other futures</a>
            </>
          )}
        </div>
      </div>
      <a className="sample-home" href="#">Back to home</a>
    </section>
  );
}
