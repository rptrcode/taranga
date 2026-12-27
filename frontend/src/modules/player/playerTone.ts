/**
 * Configurable Web Audio chime played when switching between Live Radio stations.
 */

const NOTE_HZ: Record<string, number> = {
  C4: 261.63, D4: 293.66, E4: 329.63, F4: 349.23, G4: 392.0, A4: 440.0, Bb4: 466.16, B4: 493.88,
  C5: 523.25, D5: 587.33, Eb5: 622.25, E5: 659.25, F5: 698.46, Fs5: 739.99, G5: 783.99, Ab5: 830.61,
  A5: 880.0, Bb5: 932.33, B5: 987.77,
  C6: 1046.5, D6: 1174.66, E6: 1318.51,
};

export const SWITCH_TONE_TUNES: Record<string, string[]> = {
  akashvani: ["C5", "G5", "F5", "E5", "G5"],
  railway: ["Bb5", "G5"],
  railway4: ["A5", "F5", "G5", "C5"],
  airport: ["C5", "E5", "G5", "C6"],
  dingdong: ["E5", "C5"],
  rising: ["G5", "B5"],
};

const HARMONIC_PROFILES = {
  pa: [
    { ratio: 1.0, amp: 1.0, decay: 1.0 },
    { ratio: 2.0, amp: 0.12, decay: 0.9 },
  ],
  bell: [
    { ratio: 1.0, amp: 1.0, decay: 1.0 },
    { ratio: 2.0, amp: 0.22, decay: 0.65 },
    { ratio: 3.0, amp: 0.06, decay: 0.4 },
  ],
} as const;

let sharedAudioCtx: AudioContext | null = null;

function getAudioContext(): AudioContext | null {
  if (typeof globalThis === "undefined") return null;
  const AudioCtx =
    globalThis.AudioContext || (globalThis as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
  if (typeof AudioCtx !== "function") return null;
  if (!sharedAudioCtx || sharedAudioCtx.state === "closed") {
    sharedAudioCtx = new AudioCtx();
  }
  return sharedAudioCtx;
}

function clamp(value: unknown, min: number, max: number, fallback: number): number {
  const num = Number(value);
  if (!Number.isFinite(num)) return fallback;
  return Math.min(max, Math.max(min, num));
}

function resolveFrequencies(tune: string | Array<string | number> | undefined): number[] {
  if (Array.isArray(tune)) {
    return tune.map((n) => (typeof n === "number" ? n : NOTE_HZ[String(n).trim()])).filter((f) => f > 0);
  }
  const raw = String(tune ?? "akashvani").trim();
  const key = raw.toLowerCase();
  if (!raw || key === "off" || key === "none") return [];
  if (SWITCH_TONE_TUNES[key]) {
    return SWITCH_TONE_TUNES[key].map((n) => NOTE_HZ[n]);
  }
  if (raw.includes(",")) {
    return raw
      .split(",")
      .map((part) => {
        const token = part.trim();
        const hz = Number(token);
        return Number.isFinite(hz) && hz > 0 ? hz : NOTE_HZ[token];
      })
      .filter((f) => f > 0);
  }
  return SWITCH_TONE_TUNES.akashvani.map((n) => NOTE_HZ[n]);
}

export function playStationSwitchTone({
  tune = "akashvani",
  style = "pa",
  duration = 1.3,
  volume = 0.28,
  handoffMs,
}: {
  tune?: string | Array<string | number>;
  style?: string;
  duration?: number;
  volume?: number;
  handoffMs?: number;
} = {}): Promise<void> {
  const freqs = resolveFrequencies(tune);
  const safeVolume = clamp(volume, 0, 1, 0.28);
  if (!freqs.length || safeVolume <= 0) return Promise.resolve();

  const safeDuration = clamp(duration, 0.2, 3.0, 1.3);
  const resolvedStyle = String(style || "pa").toLowerCase() === "bell" ? "bell" : "pa";
  const harmonics = HARMONIC_PROFILES[resolvedStyle];
  const waitMs = Number.isFinite(Number(handoffMs)) ? Math.max(0, Number(handoffMs)) : Math.round(safeDuration * 880);

  try {
    const ctx = getAudioContext();
    if (!ctx) return Promise.resolve();
    if (ctx.state === "suspended" && typeof ctx.resume === "function") {
      ctx.resume().catch(() => {});
    }
    const step = (safeDuration * 0.82) / freqs.length;
    const baseTime = ctx.currentTime + 0.01;
    const MIN_GAIN = 0.0001;
    const ATTACK_SECONDS = 0.012;

    freqs.forEach((freq, idx) => {
      const isLast = idx === freqs.length - 1;
      const t0 = baseTime + idx * step;
      const hold = step * (isLast ? 0.85 : 0.78);
      const release = isLast ? Math.max(0.14, safeDuration * 0.22) : Math.max(0.06, step * 0.25);
      const tHold = t0 + hold;
      const tEnd = tHold + release;

      for (const h of harmonics) {
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = "sine";
        osc.frequency.setValueAtTime(freq * h.ratio, t0);
        const peak = safeVolume * h.amp;
        gain.gain.setValueAtTime(MIN_GAIN, t0);
        gain.gain.linearRampToValueAtTime(peak, t0 + ATTACK_SECONDS);
        if (resolvedStyle === "bell") {
          gain.gain.exponentialRampToValueAtTime(Math.max(MIN_GAIN, peak * 0.35), tHold);
          gain.gain.exponentialRampToValueAtTime(MIN_GAIN, t0 + (hold + release) * h.decay);
        } else {
          gain.gain.linearRampToValueAtTime(peak * 0.88, tHold);
          gain.gain.exponentialRampToValueAtTime(MIN_GAIN, tEnd);
        }
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start(t0);
        osc.stop(tEnd + 0.02);
      }
    });
  } catch {
    return Promise.resolve();
  }

  return new Promise((resolve) => setTimeout(resolve, waitMs));
}
