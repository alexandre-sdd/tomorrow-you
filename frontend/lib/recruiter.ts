export const RECRUITER_API = "/recruiter-api";
export const MAX_VOICE_CLIP_SECONDS = 30;
const RECRUITER_HASH = /^#invite(?:=|$)/;

export function isRecruiterLocation(hash: string): boolean {
  return RECRUITER_HASH.test(hash);
}

export async function recruiterAudio(
  blob: Blob, onClipLimit?: () => void,
): Promise<Blob> {
  const decoder = new AudioContext();
  try {
    const buffer = await decoder.decodeAudioData(await blob.arrayBuffer());
    const rate = 16000;
    const maxFrames = MAX_VOICE_CLIP_SECONDS * rate;
    const actualFrames = Math.floor(buffer.duration * rate);
    if (!actualFrames) throw new Error("No audio was captured.");
    if (actualFrames > maxFrames) onClipLimit?.();
    const frameCount = Math.min(actualFrames, maxFrames);
    const renderer = new OfflineAudioContext(1, frameCount, rate);
    const source = renderer.createBufferSource();
    source.buffer = buffer;
    source.connect(renderer.destination);
    source.start();
    const samples = (await renderer.startRendering()).getChannelData(0);
    const data = new DataView(new ArrayBuffer(44 + samples.length * 2));

    function writeTag(offset: number, text: string) {
      Array.from(text).forEach((letter, index) => data.setUint8(offset + index, letter.charCodeAt(0)));
    }

    writeTag(0, "RIFF");
    data.setUint32(4, data.byteLength - 8, true);
    writeTag(8, "WAVE");
    writeTag(12, "fmt ");
    data.setUint32(16, 16, true);
    data.setUint16(20, 1, true);
    data.setUint16(22, 1, true);
    data.setUint32(24, rate, true);
    data.setUint32(28, rate * 2, true);
    data.setUint16(32, 2, true);
    data.setUint16(34, 16, true);
    writeTag(36, "data");
    data.setUint32(40, samples.length * 2, true);
    samples.forEach((sample, index) => {
      const clipped = Math.min(1, Math.max(-1, sample));
      data.setInt16(44 + index * 2, clipped * (clipped < 0 ? 32768 : 32767), true);
    });
    return new Blob([data.buffer], { type: "audio/wav" });
  } finally {
    await decoder.close();
  }
}
