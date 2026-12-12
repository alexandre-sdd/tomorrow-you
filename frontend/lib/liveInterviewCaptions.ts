const SUPPORTED_SAMPLE_RATES = new Set([8000, 16000, 22050, 24000, 44100, 48000]);
const FINAL_TRANSCRIPT_TIMEOUT_MS = 2_500;
const AUDIO_SETUP_TIMEOUT_MS = 750;
const SOCKET_SETUP_TIMEOUT_MS = 3_500;

export interface LiveInterviewCaptions {
  start: () => void;
  finish: () => Promise<string>;
  cancel: () => void;
}

export async function prepareLiveInterviewCaptions(
  stream: MediaStream,
  getToken: () => Promise<string>,
  onCaption: (text: string) => void,
  onUnavailable: () => void,
): Promise<LiveInterviewCaptions | null> {
  let audio: AudioContext | undefined;
  let setupTimer: ReturnType<typeof setTimeout> | undefined;
  let source: MediaStreamAudioSourceNode;
  let pcm: AudioWorkletNode;
  try {
    audio = new AudioContext({ sampleRate: 16000 });
    if (!SUPPORTED_SAMPLE_RATES.has(audio.sampleRate) || !audio.audioWorklet) {
      throw new Error("Audio streaming is unavailable.");
    }
    await Promise.race([
      Promise.all([audio.resume(), audio.audioWorklet.addModule(new URL("./interview-pcm.js", import.meta.url))]),
      new Promise<never>((_, reject) => {
        setupTimer = setTimeout(() => reject(new Error("Audio setup timed out.")), AUDIO_SETUP_TIMEOUT_MS);
      }),
    ]);
    source = audio.createMediaStreamSource(stream);
    pcm = new AudioWorkletNode(audio, "interview-pcm", { channelCount: 1, channelCountMode: "explicit" });
  } catch {
    if (audio) void audio.close().catch(() => {});
    return null;
  } finally {
    clearTimeout(setupTimer);
  }

  const context = audio;
  const chunks: ArrayBuffer[] = [];
  const committed: string[] = [];
  let socket: WebSocket | undefined;
  let tokenRequest: Promise<void> | undefined;
  let socketTimer: ReturnType<typeof setTimeout> | undefined;
  let finalTimer: ReturnType<typeof setTimeout> | undefined;
  let complete: ((text: string) => void) | undefined;
  let ready = false;
  let closed = false;
  let finishing = false;
  let sentAudio = false;
  let sentCommit = false;

  function close() {
    if (closed) return;
    closed = true;
    clearTimeout(socketTimer);
    clearTimeout(finalTimer);
    source.disconnect();
    pcm.disconnect();
    pcm.port.close();
    socket?.close();
    void context.close().catch(() => {});
    chunks.length = 0;
  }

  function settle(text: string) {
    close();
    complete?.(text);
  }

  function fail() {
    if (closed) return;
    onUnavailable();
    settle("");
  }

  function send(buffer: ArrayBuffer, commit = false) {
    if (!socket || socket.readyState !== WebSocket.OPEN) {
      fail();
      return;
    }
    const audioBase64 = btoa(String.fromCharCode(...new Uint8Array(buffer)));
    try {
      socket.send(JSON.stringify({
        message_type: "input_audio_chunk",
        audio_base_64: audioBase64,
        sample_rate: context.sampleRate,
        commit,
      }));
      sentAudio ||= buffer.byteLength > 0;
      sentCommit ||= commit;
    } catch {
      fail();
    }
  }

  pcm.onprocessorerror = fail;
  pcm.port.onmessage = ({ data }) => {
    if (closed) return;
    if (data === "flushed") {
      if (sentAudio) send(new ArrayBuffer(0), true);
      else fail();
    } else if (data instanceof ArrayBuffer) {
      if (ready) send(data);
      else chunks.push(data);
    }
  };

  return {
    start() {
      if (closed || tokenRequest) return;
      try {
        source.connect(pcm);
        pcm.connect(context.destination);
      } catch {
        fail();
        return;
      }
      socketTimer = setTimeout(fail, SOCKET_SETUP_TIMEOUT_MS);
      tokenRequest = getToken().then((token) => {
        if (closed) return;
        const url = new URL("wss://api.elevenlabs.io/v1/speech-to-text/realtime");
        url.search = new URLSearchParams({
          model_id: "scribe_v3_live",
          audio_format: `pcm_${context.sampleRate}`,
          commit_strategy: "manual",
          token,
        }).toString();
        socket = new WebSocket(url);
        socket.onerror = fail;
        socket.onclose = fail;
        socket.onmessage = ({ data }) => {
          if (closed) return;
          try {
            const event = JSON.parse(data);
            if (event.message_type === "session_started") {
              ready = true;
              clearTimeout(socketTimer);
              for (const chunk of chunks.splice(0)) {
                if (closed) break;
                send(chunk);
              }
            } else if (event.message_type === "partial_transcript" && typeof event.text === "string") {
              onCaption([...committed, event.text].join(" ").trim());
            } else if (event.message_type === "committed_transcript" && typeof event.text === "string") {
              if (event.text.trim()) committed.push(event.text.trim());
              if (sentCommit) settle(committed.join(" "));
              else onCaption(committed.join(" "));
            } else if (typeof event.error === "string" || event.message_type === "rate_limited") {
              fail();
            }
          } catch {
            fail();
          }
        };
      }).catch(fail);
    },
    async finish() {
      if (finishing) return "";
      finishing = true;
      if (!ready || closed) {
        if (!closed) fail();
        // The token endpoint shares the session lease with the recording fallback.
        await tokenRequest;
        return "";
      }
      return new Promise((resolve) => {
        complete = resolve;
        finalTimer = setTimeout(fail, FINAL_TRANSCRIPT_TIMEOUT_MS);
        pcm.port.postMessage("flush");
      });
    },
    cancel() {
      settle("");
    },
  };
}
