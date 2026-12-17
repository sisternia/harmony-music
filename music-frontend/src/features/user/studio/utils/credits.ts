// Duration-based credit estimation utilities (synced 1:1 with backend usage_store.py P1-02)
import type { CreditPricingMeta } from "../api";

export const DEFAULT_CREDIT_PRICING: CreditPricingMeta = {
  tier_unit_sec: 240,
  tier_unit_min: 4,
  max_tier: 10,
  duration_scaled_kinds: ["compose_song", "generate", "score", "songscription", "transcribe"],
  costs: {
    transcribe: 5,
    generate: 3,
    score: 2,
    style: 5,
    lyrics: 3,
    songscription: 4,
    retranscribe: 2,
    compose_lyrics: 1,
    compose_song: 4,
  },
  generate_per_take: 2,
};

export type LocalCreditEstimate = {
  credits: number;
  baseCredits: number;
  tier: number;
  unitMin: number;
  scalesWithDuration: boolean;
  durationSec: number | null;
  summaryText: string;
};

export function computeDurationTier(
  durationSec: number | null | undefined,
  kind: string,
  meta: CreditPricingMeta = DEFAULT_CREDIT_PRICING,
): number {
  if (!meta.duration_scaled_kinds.includes(kind)) return 1;
  if (durationSec == null || !Number.isFinite(durationSec) || durationSec <= 0) return 1;
  return Math.min(meta.max_tier, Math.max(1, Math.ceil(durationSec / meta.tier_unit_sec)));
}

export function estimateJobCreditsLocal(
  kind: string,
  opts?: { count?: number; durationSec?: number | null; pricing?: CreditPricingMeta | null },
): LocalCreditEstimate {
  const meta = opts?.pricing ?? DEFAULT_CREDIT_PRICING;
  const count = Math.max(1, Math.floor(opts?.count ?? 1));
  const baseCredits =
    kind === "generate" ? Math.max(2, meta.generate_per_take * count) : (meta.costs[kind] ?? 1);
  const scalesWithDuration = meta.duration_scaled_kinds.includes(kind);
  const dur =
    opts?.durationSec != null && Number.isFinite(opts.durationSec) && opts.durationSec > 0
      ? opts.durationSec
      : null;
  const tier = computeDurationTier(dur, kind, meta);
  const credits = baseCredits * tier;
  const unitMin = meta.tier_unit_min || Math.round(meta.tier_unit_sec / 60);

  let summaryText: string;
  if (!scalesWithDuration) {
    summaryText = `${credits} credit`;
  } else if (dur == null) {
    summaryText = `Từ ${credits} credit (mỗi ${unitMin} phút +${baseCredits})`;
  } else {
    const mins = Math.floor(dur / 60);
    const secs = Math.round(dur % 60);
    const durStr = `${mins}:${String(secs).padStart(2, "0")}`;
    summaryText =
      tier > 1
        ? `${credits} credit (${durStr} · bậc ${tier}x)`
        : `${credits} credit (${durStr} · ≤ ${unitMin} phút)`;
  }

  return {
    credits,
    baseCredits,
    tier,
    unitMin,
    scalesWithDuration,
    durationSec: dur,
    summaryText,
  };
}

export function formatVnd(amount: number): string {
  if (!Number.isFinite(amount)) return "0đ";
  return `${Math.round(amount).toLocaleString("vi-VN")}đ`;
}

/** Probe duration of a browser File (audio/video) via HTMLAudioElement metadata without decoding full file. */
export function probeAudioFileDuration(file: File): Promise<number | null> {
  if (typeof window === "undefined" || typeof document === "undefined" || typeof URL === "undefined") {
    return Promise.resolve(null);
  }
  return new Promise((resolve) => {
    const url = URL.createObjectURL(file);
    const audio = document.createElement("audio");
    audio.preload = "metadata";
    let settled = false;
    const finish = (val: number | null) => {
      if (settled) return;
      settled = true;
      audio.src = "";
      URL.revokeObjectURL(url);
      resolve(val);
    };
    const timer = window.setTimeout(() => finish(null), 4000);
    audio.onloadedmetadata = () => {
      window.clearTimeout(timer);
      const dur = Number.isFinite(audio.duration) && audio.duration > 0 ? audio.duration : null;
      finish(dur);
    };
    audio.onerror = () => {
      window.clearTimeout(timer);
      finish(null);
    };
    audio.src = url;
  });
}

