import { streamLabel } from "../../utils/lyricsUtils";

export const PLAYBACK_SPEEDS = [0.5, 0.75, 1, 1.25, 1.5] as const;

export type ReviewFilter = "all" | "adlib" | "overlap" | "needs_review" | "edited";
export type AudioSourceMode = "original" | "vocal" | "instrumental" | `stream:${string}`;
export type YtPanelTab = "lyrics" | "review" | "plain";

export type ConfirmDialogState = {
  title: string;
  message: string;
  confirmLabel: string;
  tone?: "danger" | "primary";
  onConfirm: () => void | Promise<void>;
};

export type IsolatedStreamInfo = {
  id: string;
  label: string;
  has_isolated_audio?: boolean;
};

export function getChannelLabel(mode: AudioSourceMode): string {
  if (mode === "vocal") return "Kênh vocal";
  if (mode === "instrumental") return "Instrumental";
  if (mode.startsWith("stream:")) return streamLabel(mode.slice(7));
  return "Bản gốc";
}

export function getStemAudioHint(mode: AudioSourceMode, volume01: number, isMuted: boolean): string {
  const channelLabel =
    mode === "instrumental"
      ? "nhạc nền không lời"
      : mode === "vocal"
        ? "kênh vocal"
        : mode.startsWith("stream:")
          ? "solo luồng"
          : "";
  if (!channelLabel) return "";
  if (isMuted || volume01 <= 0.001) {
    return `Đã tắt tiếng ${channelLabel}`;
  }
  const pct = Math.round(Math.min(1, Math.max(0, volume01)) * 100);
  return `Đang phát ${channelLabel} (${pct}%)`;
}

export function parseSongscriptionRoute(path: string): { mode: "library" | "new" | "detail"; sessionId: string | null } {
  const clean = path.replace(/\/+$/, "") || "/songscription";
  if (clean === "/songscription") return { mode: "library", sessionId: null };
  if (clean === "/songscription/new") return { mode: "new", sessionId: null };
  const m = clean.match(/^\/songscription\/([^/]+)$/);
  if (m) return { mode: "detail", sessionId: decodeURIComponent(m[1]) };
  return { mode: "library", sessionId: null };
}
