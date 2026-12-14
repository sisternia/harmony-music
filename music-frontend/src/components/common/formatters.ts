/**
 * Shared Vietnamese formatting helpers used across Admin, Profile, Studio, Songscription, and Piano features.
 */

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "—";
  return d.toLocaleDateString("vi-VN", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function formatDateOnly(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleDateString("vi-VN", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
  });
}

export function formatDuration(sec: number, options?: { compact?: boolean }): string {
  if (!Number.isFinite(sec) || sec <= 0) return "0 giây";
  if (sec < 60) return `${sec.toFixed(1)} giây`;
  const mins = Math.floor(sec / 60);
  const rem = Math.round(sec % 60);
  if (rem <= 0) return `${mins} phút`;
  return options?.compact ? `${mins}p ${rem}s` : `${mins} phút ${rem} giây`;
}

export function formatClock(sec: number): string {
  if (!Number.isFinite(sec) || sec < 0) return "0:00";
  const whole = Math.floor(sec);
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, "0")}`;
}

export function formatHandLabel(hand: string): string {
  if (hand === "R") return "Tay phải";
  if (hand === "L") return "Tay trái";
  return "Hai tay";
}

export function formatStorageQuota(mb: number | undefined): string {
  if (!mb || mb <= 0) return "500 MB";
  return mb >= 1024 ? `${(mb / 1024).toFixed(mb % 1024 === 0 ? 0 : 1)} GB` : `${mb} MB`;
}

export function formatUsd(val: number): string {
  if (!Number.isFinite(val)) return "$0.0000";
  return `$${val.toFixed(4)}`;
}

