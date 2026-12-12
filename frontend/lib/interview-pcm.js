class InterviewPcmProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.samples = new Int16Array(Math.round(sampleRate / 10));
    this.length = 0;
    this.flushed = false;

    this.port.onmessage = (event) => {
      if (event.data === "flush") {
        this.flushed = true;
        this.sendAudio();
        this.port.postMessage("flushed");
      }
    };
  }

  sendAudio() {
    if (!this.length) return;
    const bytes = new ArrayBuffer(this.length * 2);
    const pcm = new DataView(bytes);
    for (let i = 0; i < this.length; i++) {
      pcm.setInt16(i * 2, this.samples[i], true);
    }
    this.port.postMessage(bytes, [bytes]);
    this.length = 0;
  }

  process(inputs) {
    if (this.flushed) return false;
    const channel = inputs[0]?.[0];
    if (channel) {
      for (const sample of channel) {
        const clipped = Math.max(-1, Math.min(1, sample));
        this.samples[this.length++] = clipped * (clipped < 0 ? 32768 : 32767);
        if (this.length === this.samples.length) this.sendAudio();
      }
    }
    return true;
  }
}

registerProcessor("interview-pcm", InterviewPcmProcessor);
