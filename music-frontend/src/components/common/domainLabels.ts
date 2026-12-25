/**
 * Shared domain labels & status mappings for Harmony Auralis jobs, compute backends, and subscription plans.
 */

export type SemanticTone = "ok" | "warn" | "danger" | "accent" | "lavender" | "muted";

export const JOB_KIND_LABELS: Record<string, string> = {
  transcribe: "Tách nốt âm thanh",
  generate: "Phối piano AI",
  score: "Xuất bản nhạc",
  style: "Học phong cách",
  lyrics: "Trích xuất lời",
  songscription: "Songscription",
  retranscribe: "Tách lại đoạn lỗi",
};

const USER_BACKEND_LABELS: Record<string, string> = {
  "modal-l4": "Xử lý đám mây",
  "local-cuda": "Xử lý trực tiếp",
  "local-cpu": "Xử lý tiêu chuẩn",
};

const TECHNICAL_BACKEND_LABELS: Record<string, string> = {
  "modal-l4": "Modal GPU L4",
  "local-cuda": "GPU cục bộ (CUDA)",
  "local-cpu": "CPU cục bộ",
};

export interface PlanDisplayMeta {
  /** Short badge label (e.g. "Miễn phí", "Pro", "Học viện") */
  shortLabel: string;
  /** Full user-facing plan title (e.g. "Gói Miễn phí", "Gói Pro", "Gói Học viện") */
  label: string;
  /** Marketing / billing display title (e.g. "Pro Studio") */
  marketingLabel: string;
  /** Baseline monthly credit quota */
  monthly: number;
}

export const PLAN_CONFIG: Record<string, PlanDisplayMeta> = {
  free: { shortLabel: "Miễn phí", label: "Gói Miễn phí", marketingLabel: "Miễn phí", monthly: 10 },
  pro: { shortLabel: "Pro", label: "Gói Pro", marketingLabel: "Pro Studio", monthly: 200 },
  academy: { shortLabel: "Học viện", label: "Gói Học viện", marketingLabel: "Học viện", monthly: 1200 },
};

export function labelJobKind(kind: string): string {
  return JOB_KIND_LABELS[kind] ?? kind;
}

export function labelBackend(
  backend: string | null | undefined,
  options?: { technical?: boolean },
): string {
  const technical = Boolean(options?.technical);
  if (!backend) return technical ? "Chưa xác định" : "Hệ thống";
  const table = technical ? TECHNICAL_BACKEND_LABELS : USER_BACKEND_LABELS;
  return table[backend] ?? backend;
}

export function getPlanMeta(plan: string | null | undefined): PlanDisplayMeta {
  if (plan && PLAN_CONFIG[plan]) return PLAN_CONFIG[plan];
  return PLAN_CONFIG.free;
}

export function labelPlan(
  plan: string | null | undefined,
  style: "short" | "full" | "marketing" = "short",
): string {
  const meta = plan ? PLAN_CONFIG[plan] : undefined;
  if (!meta) return plan || PLAN_CONFIG.free.shortLabel;
  if (style === "full") return meta.label;
  if (style === "marketing") return meta.marketingLabel;
  return meta.shortLabel;
}

export function getJobStatusMeta(status: string): {
  text: string;
  tone: "ok" | "warn" | "danger" | "accent" | "lavender";
} {
  switch (status) {
    case "done":
      return { text: "Hoàn tất", tone: "ok" };
    case "running":
      return { text: "Đang chạy", tone: "accent" };
    case "queued":
      return { text: "Đang chờ", tone: "lavender" };
    case "error":
      return { text: "Lỗi", tone: "danger" };
    case "cancelled":
      return { text: "Đã hủy", tone: "warn" };
    default:
      return { text: status, tone: "lavender" };
  }
}

