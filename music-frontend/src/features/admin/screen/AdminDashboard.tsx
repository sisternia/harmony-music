import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useGlobalSearchParams } from "expo-router";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";

import {
  loadAuthSession,
  subscribeAuthSession,
  type AuthUserSession,
} from "@/features/auth/api";
import { api } from "@/features/studio/api";
import { emitServerStatusChanged } from "@/components/layout/ServerMaintenanceGate";
import { formatVnd } from "@/features/studio/utils/credits";
import { ProfilePage } from "@/features/user/profile";
import { AdminServerControlCard } from "../components/AdminServerControlCard";
import {
  adminApi,
  mergeAccountsAndWallets,
  type AdminPublicShareRecord,
  type MergedAdminUser,
  type PaymentOrder,
  type ProjectSummary,
  type RefundRequestRecord,
  type RoleCode,
  type WalletPlan,
} from "../api";
import "../styles/admin.css";

type AdminSection = "overview" | "users" | "jobs" | "content";
type ContentSection = "projects" | "shares";
type ToastState = { message: string; tone: "ok" | "error" } | null;

type ConfirmAction =
  | { kind: "delete-project"; project: ProjectSummary }
  | { kind: "revoke-share"; share: AdminPublicShareRecord }
  | { kind: "toggle-lock"; user: MergedAdminUser; locked: boolean }
  | null;

type RefundModalState =
  | { mode: "approve"; refund: RefundRequestRecord }
  | { mode: "reject"; refund: RefundRequestRecord }
  | { mode: "direct"; order: PaymentOrder; currentBalance: number }
  | null;

const SECTION_META: Record<AdminSection, { title: string; subtitle: string }> = {
  overview: {
    title: "Tổng quan hệ thống",
    subtitle: "Theo dõi số lượng tài khoản, chi phí hạ tầng GPU và mức độ luyện tập toàn hệ thống.",
  },
  users: {
    title: "Người dùng & Phân quyền",
    subtitle: "Quản lý tài khoản đăng ký, vai trò truy cập, gói dịch vụ và ví credit AI.",
  },
  jobs: {
    title: "Tác vụ & Nhật ký GPU",
    subtitle: "Giám sát hàng đợi xử lý AI trực tiếp và lịch sử tiêu thụ GPU kèm hoàn credit.",
  },
  content: {
    title: "Nội dung & Liên kết chia sẻ",
    subtitle: "Kiểm duyệt dự án của người dùng và thu hồi các liên kết chia sẻ công khai.",
  },
};

const JOB_KIND_LABELS: Record<string, string> = {
  transcribe: "Tách nốt âm thanh",
  generate: "Phối piano AI",
  score: "Xuất bản nhạc",
  style: "Học phong cách",
  lyrics: "Trích xuất lời",
  songscription: "Songscription",
  retranscribe: "Tách lại đoạn lỗi",
};

const BACKEND_LABELS: Record<string, string> = {
  "modal-l4": "Modal GPU L4",
  "local-cuda": "GPU cục bộ (CUDA)",
  "local-cpu": "CPU cục bộ",
};

const PLAN_LABELS: Record<WalletPlan, string> = {
  free: "Miễn phí",
  pro: "Pro",
  academy: "Học viện",
};

const CREDIT_PRESETS = [-50, 50, 200, 500];

function resolveAdminSection(path: string): AdminSection {
  if (path === "/admin/users") return "users";
  if (path === "/admin/jobs") return "jobs";
  if (path === "/admin/content") return "content";
  return "overview";
}

function labelJobKind(kind: string): string {
  return JOB_KIND_LABELS[kind] ?? kind;
}

function labelBackend(backend: string | null | undefined): string {
  if (!backend) return "Chưa xác định";
  return BACKEND_LABELS[backend] ?? backend;
}

function labelStatus(status: string): { text: string; tone: "ok" | "warn" | "danger" | "accent" | "lavender" } {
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

function formatUsd(val: number): string {
  if (!Number.isFinite(val)) return "$0.0000";
  return `$${val.toFixed(4)}`;
}

function formatDuration(sec: number): string {
  if (!Number.isFinite(sec) || sec <= 0) return "0 giây";
  if (sec < 60) return `${sec.toFixed(1)} giây`;
  const mins = Math.floor(sec / 60);
  const rem = Math.round(sec % 60);
  return rem > 0 ? `${mins} phút ${rem} giây` : `${mins} phút`;
}

function formatDateTime(iso: string | null | undefined): string {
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

function formatHandLabel(hand: string): string {
  if (hand === "R") return "Tay phải";
  if (hand === "L") return "Tay trái";
  return "Hai tay";
}

export function AdminDashboard({
  path,
  navigate,
  onAuth,
}: {
  path: string;
  navigate: (to: string) => void;
  onAuth: () => void;
}) {
  const qc = useQueryClient();
  const searchParams = useGlobalSearchParams<{ tab?: string | string[] }>();
  const [authUser, setAuthUser] = useState<AuthUserSession | null>(() => loadAuthSession());
  const section = resolveAdminSection(path);
  const rawContentTab = Array.isArray(searchParams.tab) ? searchParams.tab[0] : searchParams.tab;
  const contentSection: ContentSection = section === "content" && rawContentTab === "shares" ? "shares" : "projects";

  const selectContentSection = useCallback(
    (next: ContentSection) => {
      navigate(next === "shares" ? "/admin/content?tab=shares" : "/admin/content");
    },
    [navigate],
  );

  // Filters
  const [userSearch, setUserSearch] = useState("");
  const [roleFilter, setRoleFilter] = useState<"all" | RoleCode>("all");
  const [planFilter, setPlanFilter] = useState<"all" | WalletPlan>("all");
  const [statusFilter, setStatusFilter] = useState<"all" | "active" | "locked" | "unverified">("all");
  const [jobStatusFilter, setJobStatusFilter] = useState<string>("all");
  const [jobSearch, setJobSearch] = useState("");
  const [contentSearch, setContentSearch] = useState("");

  // Action states
  const [roleBusyId, setRoleBusyId] = useState<number | null>(null);
  const [cancelBusyId, setCancelBusyId] = useState<string | null>(null);
  const [unloadBusy, setUnloadBusy] = useState(false);
  const [refreshing, setRefreshing] = useState(false);

  // Modals
  const [walletTarget, setWalletTarget] = useState<MergedAdminUser | null>(null);
  const [walletPlan, setWalletPlan] = useState<WalletPlan>("free");
  const [walletDelta, setWalletDelta] = useState<string>("50");
  const [walletSaving, setWalletSaving] = useState(false);

  const [confirmAction, setConfirmAction] = useState<ConfirmAction>(null);
  const [confirmBusy, setConfirmBusy] = useState(false);
  const [lockReason, setLockReason] = useState("");

  const [refundModal, setRefundModal] = useState<RefundModalState>(null);
  const [refundTxRef, setRefundTxRef] = useState("");
  const [refundAdminNote, setRefundAdminNote] = useState("");
  const [refundForce, setRefundForce] = useState(false);
  const [refundBusy, setRefundBusy] = useState(false);

  // Transient toast
  const [toast, setToast] = useState<ToastState>(null);
  const toastTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const showToast = useCallback((message: string, tone: "ok" | "error" = "ok") => {
    setToast({ message, tone });
    if (toastTimer.current) clearTimeout(toastTimer.current);
    toastTimer.current = setTimeout(() => setToast(null), 3400);
  }, []);

  useEffect(() => {
    const unsub = subscribeAuthSession(() => setAuthUser(loadAuthSession()));
    return () => {
      unsub();
      if (toastTimer.current) clearTimeout(toastTimer.current);
    };
  }, []);

  const meUsageQuery = useQuery({
    queryKey: ["usage-me", authUser?.user_id ?? "guest"],
    queryFn: api.myUsage,
    enabled: Boolean(authUser),
    staleTime: 15_000,
    retry: false,
  });

  const resolvedRole = (authUser?.role || meUsageQuery.data?.user?.role || "").toUpperCase();
  const isAdmin = resolvedRole === "ADMIN";

  const analyticsQuery = useQuery({
    queryKey: ["admin-usage", authUser?.user_id],
    queryFn: adminApi.getAnalytics,
    enabled: isAdmin,
    staleTime: 10_000,
    retry: false,
  });

  const accountsQuery = useQuery({
    queryKey: ["admin-accounts", authUser?.user_id],
    queryFn: adminApi.listAccounts,
    enabled: isAdmin,
    staleTime: 15_000,
    retry: false,
  });

  const jobsQuery = useQuery({
    queryKey: ["admin-jobs", authUser?.user_id],
    queryFn: adminApi.listJobs,
    enabled: isAdmin,
    refetchInterval: q =>
      q.state.data?.some(j => j.state === "queued" || j.state === "running") ? 2500 : false,
    retry: false,
  });

  const projectsQuery = useQuery({
    queryKey: ["admin-projects", authUser?.user_id],
    queryFn: adminApi.listProjects,
    enabled: isAdmin,
    staleTime: 10_000,
    retry: false,
  });

  const configQuery = useQuery({
    queryKey: ["config"],
    queryFn: adminApi.getConfig,
    enabled: isAdmin,
    staleTime: 10_000,
    retry: false,
  });

  const serverStatusQuery = useQuery({
    queryKey: ["admin-server-status", authUser?.user_id],
    queryFn: adminApi.getServerStatus,
    enabled: isAdmin,
    refetchInterval: 10_000,
    retry: false,
  });
  const [serverToggleBusy, setServerToggleBusy] = useState(false);

  const mergedUsers = useMemo(
    () => mergeAccountsAndWallets(accountsQuery.data ?? [], analyticsQuery.data?.wallets ?? []),
    [accountsQuery.data, analyticsQuery.data?.wallets],
  );

  const filteredUsers = useMemo(() => {
    const q = userSearch.trim().toLowerCase();
    return mergedUsers.filter(u => {
      if (roleFilter !== "all" && u.role_code !== roleFilter) return false;
      if (planFilter !== "all" && u.plan !== planFilter) return false;
      if (statusFilter === "locked" && !u.is_locked) return false;
      if (statusFilter === "active" && (u.is_locked || u.verify_status !== "VERIFIED")) return false;
      if (statusFilter === "unverified" && (u.is_locked || u.verify_status !== "UNVERIFIED")) return false;
      if (!q) return true;
      return u.email.toLowerCase().includes(q) || String(u.user_id).includes(q);
    });
  }, [mergedUsers, userSearch, roleFilter, planFilter, statusFilter]);

  const activeJobs = useMemo(
    () => (jobsQuery.data ?? []).filter(j => j.state === "queued" || j.state === "running"),
    [jobsQuery.data],
  );

  const filteredLogs = useMemo(() => {
    const logs = analyticsQuery.data?.recent_logs ?? [];
    const q = jobSearch.trim().toLowerCase();
    return logs.filter(log => {
      if (jobStatusFilter !== "all" && log.status !== jobStatusFilter) return false;
      if (!q) return true;
      return (
        (log.user_email || "").toLowerCase().includes(q) ||
        log.job_kind.toLowerCase().includes(q) ||
        log.project_id.toLowerCase().includes(q) ||
        log.job_id.toLowerCase().includes(q)
      );
    });
  }, [analyticsQuery.data?.recent_logs, jobStatusFilter, jobSearch]);

  const filteredProjects = useMemo(() => {
    const list = projectsQuery.data ?? [];
    const q = contentSearch.trim().toLowerCase();
    if (!q) return list;
    return list.filter(
      p =>
        p.title.toLowerCase().includes(q) ||
        (p.owner_email || "").toLowerCase().includes(q) ||
        p.id.toLowerCase().includes(q),
    );
  }, [projectsQuery.data, contentSearch]);

  const filteredShares = useMemo(() => {
    const list = analyticsQuery.data?.public_shares ?? [];
    const q = contentSearch.trim().toLowerCase();
    if (!q) return list;
    return list.filter(
      s =>
        s.title.toLowerCase().includes(q) ||
        s.subtitle.toLowerCase().includes(q) ||
        (s.owner_email || "").toLowerCase().includes(q) ||
        s.token.toLowerCase().includes(q),
    );
  }, [analyticsQuery.data?.public_shares, contentSearch]);

  const handleRefreshAll = async () => {
    setRefreshing(true);
    try {
      await Promise.all([
        analyticsQuery.refetch(),
        accountsQuery.refetch(),
        jobsQuery.refetch(),
        projectsQuery.refetch(),
        configQuery.refetch(),
        serverStatusQuery.refetch(),
      ]);
      showToast("Đã cập nhật dữ liệu quản trị mới nhất.");
    } finally {
      setRefreshing(false);
    }
  };

  const handleUnloadEngine = async () => {
    setUnloadBusy(true);
    try {
      await adminApi.unloadEngine();
      await configQuery.refetch();
      showToast("Đã giải phóng bộ nhớ mô hình AI khỏi GPU.");
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Không thể giải phóng bộ nhớ GPU.", "error");
    } finally {
      setUnloadBusy(false);
    }
  };

  const handleSetServerStatus = async (payload: {
    is_closed: boolean;
    message: string;
    estimated_reopen: string;
    cancel_queued_jobs: boolean;
  }) => {
    setServerToggleBusy(true);
    try {
      const updated = await adminApi.setServerStatus(payload);
      qc.setQueryData(["admin-server-status", authUser?.user_id], updated);
      emitServerStatusChanged(updated);
      void configQuery.refetch();
      void jobsQuery.refetch();
      if (updated.is_closed) {
        const extra =
          updated.cancelled_queued_jobs && updated.cancelled_queued_jobs > 0
            ? ` (đã hủy ${updated.cancelled_queued_jobs} tác vụ đang chờ)`
            : "";
        showToast(`Đã tạm đóng server đối với người dùng thường${extra}.`);
      } else {
        showToast("Đã mở lại server — toàn bộ người dùng có thể truy cập bình thường.");
      }
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Không thể cập nhật trạng thái server.", "error");
    } finally {
      setServerToggleBusy(false);
    }
  };

  const handleRoleChange = async (user: MergedAdminUser, nextRole: RoleCode) => {
    if (user.role_code === nextRole) return;
    if (authUser && user.user_id === authUser.user_id && nextRole !== "ADMIN") {
      showToast("Không thể tự hạ quyền tài khoản quản trị đang đăng nhập.", "error");
      return;
    }
    setRoleBusyId(user.user_id);
    try {
      await adminApi.updateAccountRole(user.user_id, nextRole);
      await qc.invalidateQueries({ queryKey: ["admin-accounts"] });
      showToast(`Đã cập nhật vai trò ${user.email} thành ${nextRole === "ADMIN" ? "Quản trị" : "Người dùng"}.`);
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Không cập nhật được vai trò.", "error");
    } finally {
      setRoleBusyId(null);
    }
  };

  const openWalletModal = (user: MergedAdminUser) => {
    setWalletTarget(user);
    setWalletPlan(user.plan);
    setWalletDelta("50");
  };

  const handleWalletSave = async () => {
    if (!walletTarget || walletSaving) return;
    const delta = Number.parseInt(walletDelta.trim() || "0", 10);
    if (Number.isNaN(delta) || delta < -10000 || delta > 100000) {
      showToast("Số credit điều chỉnh không hợp lệ (trong khoảng -10.000 đến 100.000).", "error");
      return;
    }
    setWalletSaving(true);
    try {
      await adminApi.topupWallet(walletTarget.user_id, {
        add_credits: delta,
        plan: walletPlan,
        email: walletTarget.email,
      });
      await Promise.all([
        qc.invalidateQueries({ queryKey: ["admin-usage"] }),
        qc.invalidateQueries({ queryKey: ["usage-me"] }),
      ]);
      showToast(`Đã cập nhật gói ${PLAN_LABELS[walletPlan]} và ví credit cho ${walletTarget.email}.`);
      setWalletTarget(null);
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Không cập nhật được ví credit.", "error");
    } finally {
      setWalletSaving(false);
    }
  };

  const handleCancelJob = async (jobId: string) => {
    setCancelBusyId(jobId);
    try {
      await adminApi.cancelJob(jobId);
      await Promise.all([
        qc.invalidateQueries({ queryKey: ["admin-jobs"] }),
        qc.invalidateQueries({ queryKey: ["admin-usage"] }),
        qc.invalidateQueries({ queryKey: ["admin-projects"] }),
      ]);
      showToast("Đã gửi yêu cầu dừng tác vụ và hoàn credit tự động.");
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Không thể dừng tác vụ.", "error");
    } finally {
      setCancelBusyId(null);
    }
  };

  const handleCopyShareLink = async (token: string) => {
    const shareUrl =
      typeof window !== "undefined"
        ? `${window.location.origin}/piano?share=${encodeURIComponent(token)}`
        : `/piano?share=${encodeURIComponent(token)}`;
    try {
      await navigator.clipboard.writeText(shareUrl);
      showToast("Đã sao chép liên kết chia sẻ vào bộ nhớ tạm.");
    } catch {
      showToast(`Liên kết chia sẻ: ${shareUrl}`);
    }
  };

  const handleConfirmDestructive = async () => {
    if (!confirmAction || confirmBusy) return;
    setConfirmBusy(true);
    try {
      if (confirmAction.kind === "delete-project") {
        await adminApi.deleteProject(confirmAction.project.id);
        await qc.invalidateQueries({ queryKey: ["admin-projects"] });
        showToast(`Đã xóa dự án "${confirmAction.project.title}".`);
      } else if (confirmAction.kind === "toggle-lock") {
        await adminApi.updateAccountLock(
          confirmAction.user.user_id,
          confirmAction.locked,
          confirmAction.locked ? lockReason.trim() : "",
        );
        await qc.invalidateQueries({ queryKey: ["admin-accounts"] });
        showToast(
          confirmAction.locked
            ? `Đã khóa tài khoản ${confirmAction.user.email}.`
            : `Đã mở khóa tài khoản ${confirmAction.user.email}.`,
        );
        setLockReason("");
      } else {
        await adminApi.revokeShare(confirmAction.share.token);
        await qc.invalidateQueries({ queryKey: ["admin-usage"] });
        showToast(`Đã thu hồi liên kết chia sẻ "${confirmAction.share.title}".`);
      }
      setConfirmAction(null);
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Thao tác thất bại.", "error");
    } finally {
      setConfirmBusy(false);
    }
  };

  const openRefundReview = (next: RefundModalState) => {
    setRefundModal(next);
    setRefundTxRef("");
    setRefundAdminNote("");
    setRefundForce(false);
  };

  const handleCopyText = async (text: string, label: string) => {
    try {
      await navigator.clipboard.writeText(text);
      showToast(`Đã sao chép ${label}.`);
    } catch {
      showToast(`${label}: ${text}`);
    }
  };

  const handleSubmitAdminRefund = async () => {
    if (!refundModal || refundBusy) return;
    if (refundModal.mode === "reject" && refundAdminNote.trim().length < 3) {
      showToast("Vui lòng nhập lý do từ chối rõ ràng để gửi cho người dùng.", "error");
      return;
    }
    setRefundBusy(true);
    try {
      if (refundModal.mode === "approve") {
        await adminApi.approveRefund(refundModal.refund.id, {
          admin_note: refundAdminNote.trim(),
          refund_tx_ref: refundTxRef.trim(),
          force_if_insufficient_credits: refundForce,
        });
        showToast(
          `Đã duyệt hoàn tiền đơn ${refundModal.refund.order_code} và gửi biên lai qua email tới ${refundModal.refund.user_email}.`,
        );
      } else if (refundModal.mode === "reject") {
        await adminApi.rejectRefund(refundModal.refund.id, {
          admin_note: refundAdminNote.trim(),
        });
        showToast(
          `Đã từ chối yêu cầu hoàn tiền đơn ${refundModal.refund.order_code} và gửi email thông báo.`,
        );
      } else {
        await adminApi.directRefundOrder(refundModal.order.order_code, {
          admin_note: refundAdminNote.trim(),
          refund_tx_ref: refundTxRef.trim(),
          force_if_insufficient_credits: refundForce,
        });
        showToast(
          `Đã hoàn tiền trực tiếp đơn ${refundModal.order.order_code} và gửi email thông báo tới khách hàng.`,
        );
      }
      await Promise.all([
        qc.invalidateQueries({ queryKey: ["admin-usage"] }),
        qc.invalidateQueries({ queryKey: ["usage-me"] }),
        qc.invalidateQueries({ queryKey: ["billing-orders"] }),
      ]);
      setRefundModal(null);
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Không thể xử lý hoàn tiền.", "error");
    } finally {
      setRefundBusy(false);
    }
  };

  // Access control gate
  if (!authUser) {
    return (
      <div className="admin-page">
        <div className="admin-gate">
          <section className="admin-gate-card">
            <span className="admin-eyebrow">QUẢN TRỊ HỆ THỐNG</span>
            <h2>Đăng nhập tài khoản Quản trị</h2>
            <p>
              Trang quản trị dùng để theo dõi chi phí GPU, quản lý người dùng, cấp gói credit và kiểm duyệt nội dung.
              Hãy đăng nhập bằng tài khoản có quyền quản trị để tiếp tục.
            </p>
            <div className="admin-gate-actions">
              <button type="button" className="admin-btn admin-btn-primary" onClick={onAuth}>
                Đăng nhập
              </button>
              <button type="button" className="admin-btn" onClick={() => navigate("/")}>
                Về trang chủ
              </button>
            </div>
          </section>
        </div>
      </div>
    );
  }

  if (!isAdmin) {
    return (
      <div className="admin-page">
        <div className="admin-gate">
          <section className="admin-gate-card">
            <span className="admin-eyebrow">PHÂN QUYỀN TRUY CẬP</span>
            <h2>Không có quyền quản trị</h2>
            <p>
              Tài khoản <strong>{authUser.email}</strong> hiện đang có vai trò{" "}
              <strong>{authUser.role || "USER"}</strong>. Chỉ tài khoản Quản trị viên mới được phép mở trang này.
            </p>
            <div className="admin-gate-actions">
              <button type="button" className="admin-btn admin-btn-primary" onClick={() => navigate("/studio")}>
                Quay lại không gian làm việc
              </button>
            </div>
          </section>
        </div>
      </div>
    );
  }

  if (path === "/admin/account") {
    return <ProfilePage navigate={navigate} onAuth={onAuth} isAdminMode />;
  }

  const analytics = analyticsQuery.data;
  const summary = analytics?.summary;
  const revenue = analytics?.revenue_summary;
  const practice = analytics?.practice_summary;
  const sharesSummary = analytics?.shares_summary;
  const accountsList = accountsQuery.data ?? [];
  const verifiedCount = accountsList.filter(a => a.verify_status === "VERIFIED").length;
  const adminCount = accountsList.filter(a => (a.role_code || "").toUpperCase() === "ADMIN").length;
  const maxKindJobs = Math.max(1, ...(analytics?.breakdown_by_kind ?? []).map(b => b.jobs));
  const maxBackendSec = Math.max(1, ...(analytics?.breakdown_by_backend ?? []).map(b => b.total_sec));

  const parsedDelta = Number.parseInt(walletDelta.trim() || "0", 10);
  const previewBalance = walletTarget
    ? Math.max(0, walletTarget.credits_balance + (Number.isNaN(parsedDelta) ? 0 : parsedDelta))
    : 0;

  const refundModalInfo = refundModal
    ? {
        isReject: refundModal.mode === "reject",
        isDirect: refundModal.mode === "direct",
        code: refundModal.mode === "direct" ? refundModal.order.order_code : refundModal.refund.order_code,
        userEmail: refundModal.mode === "direct" ? refundModal.order.user_email : refundModal.refund.user_email,
        title: refundModal.mode === "direct" ? refundModal.order.title : refundModal.refund.order_title,
        amountVnd: refundModal.mode === "direct" ? refundModal.order.amount_vnd : refundModal.refund.amount_vnd,
        creditsGrant:
          refundModal.mode === "direct" ? refundModal.order.credits_grant : refundModal.refund.credits_grant,
        curBal:
          refundModal.mode === "direct" ? refundModal.currentBalance : refundModal.refund.current_credits_balance,
        bankInfo: refundModal.mode === "direct" ? null : refundModal.refund,
      }
    : null;

  const meta = SECTION_META[section];

  return (
    <div className="admin-page">
      <div className="admin-container">
        <header className="admin-header">
          <div className="admin-header-copy">
            <h1>{meta.title}</h1>
            <p>{meta.subtitle}</p>
          </div>
          <div className="admin-header-actions">
            <button
              type="button"
              className={`admin-engine-pill admin-server-pill-btn ${serverStatusQuery.data?.is_closed ? "is-closed" : "is-open"}`}
              title="Trạng thái đóng/mở máy chủ hiện tại (nhấn để đi tới mục điều khiển)"
              onClick={() => navigate("/admin")}
            >
              <span className={`admin-server-dot ${serverStatusQuery.data?.is_closed ? "closed" : "open"}`} />
              <span>{serverStatusQuery.data?.is_closed ? "Server đang đóng" : "Server đang mở"}</span>
            </button>
            <div className="admin-engine-pill" title="Trạng thái hạ tầng xử lý AI hiện tại">
              <span className={`admin-engine-dot ${configQuery.data?.busy || activeJobs.length > 0 ? "busy" : ""}`} />
              <span>
                {labelBackend(configQuery.data?.compute_backend)}
                {configQuery.data?.loaded ? ` · Đang nạp ${configQuery.data.loaded}` : " · Sẵn sàng"}
              </span>
            </div>
            {configQuery.data?.loaded && (
              <button
                type="button"
                className="admin-btn"
                disabled={unloadBusy}
                onClick={() => void handleUnloadEngine()}
              >
                {unloadBusy ? "Đang giải phóng..." : "Giải phóng GPU"}
              </button>
            )}
            <button
              type="button"
              className="admin-btn admin-btn-primary"
              disabled={refreshing}
              onClick={() => void handleRefreshAll()}
            >
              {refreshing ? "Đang tải..." : "Làm mới"}
            </button>
          </div>
        </header>

        {analyticsQuery.isError && (
          <div className="admin-notice error" role="alert">
            <span>
              Không thể tải thống kê từ Cover Studio (:8100):{" "}
              {analyticsQuery.error instanceof Error ? analyticsQuery.error.message : "Lỗi kết nối."}
            </span>
            <button type="button" className="admin-btn admin-btn-sm" onClick={() => void analyticsQuery.refetch()}>
              Thử lại
            </button>
          </div>
        )}

        {/* SECTION 1: OVERVIEW */}
        {section === "overview" && (
          <>
            <AdminServerControlCard
              status={serverStatusQuery.data ?? configQuery.data?.server_status}
              loading={serverStatusQuery.isPending}
              busy={serverToggleBusy}
              formatDateTime={formatDateTime}
              onSubmit={handleSetServerStatus}
            />

            <section className="admin-kpi-grid" aria-label="Chỉ số tổng quan">
              <article className="admin-kpi-card">
                <span className="admin-kpi-label">Tài khoản đăng ký</span>
                <strong className="admin-kpi-value">
                  {accountsQuery.isSuccess ? accountsList.length : (summary?.active_wallets ?? 0)}
                </strong>
                <span className="admin-kpi-meta">
                  {accountsQuery.isSuccess
                    ? `${verifiedCount} đã xác thực · ${adminCount} quản trị`
                    : `${summary?.active_wallets ?? 0} ví đang hoạt động`}
                </span>
              </article>

              <article className="admin-kpi-card">
                <span className="admin-kpi-label">Tác vụ AI đã xử lý</span>
                <strong className="admin-kpi-value">{summary?.total_jobs ?? 0}</strong>
                <span className="admin-kpi-meta">
                  {summary?.completed_jobs ?? 0} hoàn tất · {summary?.failed_jobs ?? 0} lỗi · {summary?.cancelled_jobs ?? 0} hủy
                </span>
              </article>

              <article className="admin-kpi-card">
                <span className="admin-kpi-label">Chi phí GPU ước tính</span>
                <strong className="admin-kpi-value">{formatUsd(summary?.total_estimated_cost_usd ?? 0)}</strong>
                <span className="admin-kpi-meta">
                  TB {formatUsd(summary?.avg_cost_per_completed_job_usd ?? 0)} / tác vụ · {formatDuration(summary?.total_gpu_sec ?? 0)}
                </span>
              </article>

              <article className="admin-kpi-card">
                <span className="admin-kpi-label">Doanh thu &amp; Biên lợi nhuận</span>
                <strong className="admin-kpi-value">{formatVnd(revenue?.total_revenue_vnd ?? 0)}</strong>
                <span className="admin-kpi-meta">
                  {revenue?.paid_orders ?? 0} đơn đã thu
                  {(revenue?.refunded_orders ?? 0) > 0 ? ` · ${revenue?.refunded_orders} đã hoàn` : ""}
                  {(revenue?.pending_refunds ?? 0) > 0
                    ? ` · ${revenue?.pending_refunds} chờ hoàn tiền`
                    : revenue?.gross_margin_pct != null
                      ? ` · Biên gộp ${revenue.gross_margin_pct}%`
                      : ` · ${practice?.total_sessions ?? 0} phiên tập`}
                </span>
              </article>
            </section>

            <section className="admin-two-col">
              <article className="admin-card">
                <div className="admin-card-head">
                  <div>
                    <h2>Phân bổ theo tác vụ AI</h2>
                    <p>Số lượt chạy, thời gian xử lý và chi phí ước tính từng tính năng</p>
                  </div>
                  <span className="admin-badge lavender">
                    {summary?.net_credits_consumed ?? 0} credit đã dùng
                  </span>
                </div>

                {analytics?.breakdown_by_kind?.length ? (
                  <div className="admin-bars">
                    {analytics.breakdown_by_kind.map(row => (
                      <div key={row.job_kind} className="admin-bar-item">
                        <div className="admin-bar-row">
                          <span className="admin-bar-name">{labelJobKind(row.job_kind)}</span>
                          <span className="admin-bar-stats">
                            {row.jobs} lượt · {formatDuration(row.total_sec)} · {formatUsd(row.total_cost_usd)}
                          </span>
                        </div>
                        <div className="admin-bar-track">
                          <div
                            className="admin-bar-fill"
                            style={{ width: `${Math.max(4, Math.round((row.jobs / maxKindJobs) * 100))}%` }}
                          />
                        </div>
                      </div>
                    ))}
                  </div>
                ) : (
                  <div className="admin-empty">Chưa có dữ liệu tác vụ AI nào được ghi nhận.</div>
                )}
              </article>

              <article className="admin-card">
                <div className="admin-card-head">
                  <div>
                    <h2>Hạ tầng tính toán &amp; Biểu phí Credit</h2>
                    <p>Phân bổ thời gian GPU theo máy chủ thực thi và định mức credit</p>
                  </div>
                </div>

                {analytics?.breakdown_by_backend?.length ? (
                  <div className="admin-bars">
                    {analytics.breakdown_by_backend.map(row => {
                      const hourly = analytics.rates_usd_per_hour[row.compute_backend];
                      return (
                        <div key={row.compute_backend} className="admin-bar-item">
                          <div className="admin-bar-row">
                            <span className="admin-bar-name">
                              {labelBackend(row.compute_backend)}
                              {hourly != null ? ` (${formatUsd(hourly).slice(0, 5)}/giờ)` : ""}
                            </span>
                            <span className="admin-bar-stats">
                              {row.jobs} lượt · {formatDuration(row.total_sec)} · {formatUsd(row.total_cost_usd)}
                            </span>
                          </div>
                          <div className="admin-bar-track">
                            <div
                              className="admin-bar-fill secondary"
                              style={{ width: `${Math.max(4, Math.round((row.total_sec / maxBackendSec) * 100))}%` }}
                            />
                          </div>
                        </div>
                      );
                    })}
                  </div>
                ) : (
                  <div className="admin-empty">Chưa có nhật ký sử dụng hạ tầng GPU.</div>
                )}

                {analytics?.credit_costs && (
                  <div className="admin-rate-grid">
                    {Object.entries(analytics.credit_costs).map(([kind, cost]) => {
                      const scaled = analytics.credit_pricing?.duration_scaled_kinds?.includes(kind);
                      const unitMin = analytics.credit_pricing?.tier_unit_min ?? 4;
                      return (
                        <div key={kind} className="admin-rate-chip">
                          <span>{labelJobKind(kind)}</span>
                          <strong>
                            {cost} cr{scaled ? `/${unitMin}p` : ""}
                          </strong>
                        </div>
                      );
                    })}
                  </div>
                )}
              </article>
            </section>

            {/* Refund Requests Queue (Admin Verification & Execution) */}
            <section className="admin-card">
              <div className="admin-card-head">
                <div>
                  <h2>Yêu cầu Hoàn tiền (Refund)</h2>
                  <p>
                    Kiểm tra số dư credit chưa dùng và thông tin ngân hàng trước khi duyệt hoàn tiền — hệ thống tự động
                    thu hồi credit, hoàn tác gói và gửi email biên lai cho khách hàng.
                  </p>
                </div>
                <span className={`admin-badge ${(revenue?.pending_refunds ?? 0) > 0 ? "warn" : "ok"}`}>
                  {revenue?.pending_refunds ?? 0} yêu cầu chờ duyệt
                </span>
              </div>

              {analytics?.refund_requests?.length ? (
                <div className="admin-table-wrap">
                  <table className="admin-table">
                    <thead>
                      <tr>
                        <th>Mã đơn</th>
                        <th>Người dùng</th>
                        <th>Gói / Số tiền</th>
                        <th>Kiểm tra ví</th>
                        <th>Tài khoản nhận hoàn</th>
                        <th>Lý do</th>
                        <th>Trạng thái</th>
                        <th>Thao tác</th>
                      </tr>
                    </thead>
                    <tbody>
                      {analytics.refund_requests.map(ref => (
                        <tr key={ref.id}>
                          <td className="admin-mono">{ref.order_code}</td>
                          <td>
                            <div className="admin-cell-main">{ref.user_email || `#${ref.user_id}`}</div>
                            <div className="admin-cell-sub">{formatDateTime(ref.created_at)}</div>
                          </td>
                          <td>
                            <div className="admin-cell-main">{ref.order_title}</div>
                            <div className="admin-cell-sub">
                              {formatVnd(ref.amount_vnd)} · {ref.credits_grant.toLocaleString("vi-VN")} cr
                            </div>
                          </td>
                          <td>
                            <div className="admin-cell-main">
                              Còn {ref.current_credits_balance.toLocaleString("vi-VN")} cr
                            </div>
                            <span className={`admin-badge ${ref.can_full_reclaim ? "ok" : "warn"}`}>
                              {ref.can_full_reclaim
                                ? "Đủ thu hồi"
                                : `Thiếu ${ref.shortfall_credits.toLocaleString("vi-VN")} cr`}
                            </span>
                          </td>
                          <td>
                            {ref.bank_account_no ? (
                              <>
                                <div className="admin-cell-main">
                                  {ref.bank_name} · <span className="admin-mono">{ref.bank_account_no}</span>
                                </div>
                                <div className="admin-cell-sub">{ref.bank_account_name}</div>
                              </>
                            ) : (
                              <span className="admin-cell-sub">Hoàn trực tiếp</span>
                            )}
                          </td>
                          <td>
                            <div className="admin-cell-sub">{ref.reason}</div>
                            {ref.admin_note && (
                              <div className="admin-cell-sub">
                                <strong>Admin:</strong> {ref.admin_note}
                              </div>
                            )}
                          </td>
                          <td>
                            <span
                              className={`admin-badge ${
                                ref.status === "approved"
                                  ? "ok"
                                  : ref.status === "pending"
                                    ? "warn"
                                    : "lavender"
                              }`}
                            >
                              {ref.status === "approved"
                                ? "Đã hoàn tiền"
                                : ref.status === "pending"
                                  ? "Chờ duyệt"
                                  : "Đã từ chối"}
                            </span>
                            {ref.refund_tx_ref && (
                              <div className="admin-cell-sub admin-mono">{ref.refund_tx_ref}</div>
                            )}
                          </td>
                          <td>
                            {ref.status === "pending" ? (
                              <div className="admin-row-actions">
                                <button
                                  type="button"
                                  className="admin-btn admin-btn-sm admin-btn-primary"
                                  onClick={() => openRefundReview({ mode: "approve", refund: ref })}
                                >
                                  Duyệt &amp; Hoàn
                                </button>
                                <button
                                  type="button"
                                  className="admin-btn admin-btn-sm"
                                  onClick={() => openRefundReview({ mode: "reject", refund: ref })}
                                >
                                  Từ chối
                                </button>
                              </div>
                            ) : (
                              <span className="admin-cell-sub">
                                {ref.reviewed_at ? formatDateTime(ref.reviewed_at) : "—"}
                              </span>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <div className="admin-empty">Chưa có yêu cầu hoàn tiền nào từ người dùng.</div>
              )}
            </section>

            {/* Recent Self-Serve Payment Orders (Unit Economics & Revenue Tracking) */}
            <section className="admin-card">
              <div className="admin-card-head">
                <div>
                  <h2>Đơn thanh toán &amp; Nạp Credit gần đây</h2>
                  <p>
                    {revenue?.paid_orders ?? 0} đơn thành công · {revenue?.pending_orders ?? 0} chờ chuyển khoản
                    {(revenue?.refunded_orders ?? 0) > 0
                      ? ` · ${revenue?.refunded_orders} đã hoàn (${formatVnd(revenue?.total_refunded_vnd ?? 0)})`
                      : ""}{" "}
                    · Doanh thu ròng {formatVnd(revenue?.total_revenue_vnd ?? 0)} (COGS ước tính{" "}
                    {formatVnd(revenue?.estimated_cogs_vnd ?? 0)})
                  </p>
                </div>
                <span className={`admin-badge ${(revenue?.gross_margin_pct ?? 0) >= 60 ? "ok" : "lavender"}`}>
                  {revenue?.gross_margin_pct != null ? `Biên gộp ${revenue.gross_margin_pct}%` : "Unit Economics"}
                </span>
              </div>

              {analytics?.recent_orders?.length ? (
                <div className="admin-table-wrap">
                  <table className="admin-table">
                    <thead>
                      <tr>
                        <th>Mã đơn</th>
                        <th>Người dùng</th>
                        <th>Gói / Nạp lẻ</th>
                        <th>Số tiền</th>
                        <th>Credit</th>
                        <th>Cổng</th>
                        <th>Trạng thái</th>
                        <th>Thời gian</th>
                        <th>Thao tác</th>
                      </tr>
                    </thead>
                    <tbody>
                      {analytics.recent_orders.slice(0, 15).map(ord => {
                        const matchedPendingRef = (analytics.refund_requests ?? []).find(
                          r => r.order_code === ord.order_code && r.status === "pending",
                        );
                        const userWallet = (analytics.wallets ?? []).find(w => w.user_id === ord.user_id);
                        return (
                          <tr key={ord.order_code}>
                            <td className="admin-mono">{ord.order_code}</td>
                            <td>{ord.user_email || `#${ord.user_id}`}</td>
                            <td>{ord.title}</td>
                            <td className="admin-num">{formatVnd(ord.amount_vnd)}</td>
                            <td className="admin-num">+{ord.credits_grant.toLocaleString("vi-VN")}</td>
                            <td>{ord.provider}</td>
                            <td>
                              <span
                                className={`admin-badge ${
                                  ord.status === "paid"
                                    ? "ok"
                                    : ord.status === "pending"
                                      ? "warn"
                                      : "lavender"
                                }`}
                              >
                                {ord.status === "paid"
                                  ? "Đã thanh toán"
                                  : ord.status === "pending"
                                    ? "Chờ CK"
                                    : ord.status === "refunded"
                                      ? "Đã hoàn tiền"
                                      : ord.status === "cancelled"
                                        ? "Đã hủy"
                                        : ord.status === "expired"
                                          ? "Hết hạn"
                                          : ord.status}
                              </span>
                            </td>
                            <td>{formatDateTime(ord.paid_at || ord.created_at)}</td>
                            <td>
                              {ord.status === "paid" ? (
                                <button
                                  type="button"
                                  className="admin-btn admin-btn-sm"
                                  onClick={() =>
                                    matchedPendingRef
                                      ? openRefundReview({ mode: "approve", refund: matchedPendingRef })
                                      : openRefundReview({
                                          mode: "direct",
                                          order: ord,
                                          currentBalance: userWallet?.credits_balance ?? 0,
                                        })
                                  }
                                >
                                  {matchedPendingRef ? "Duyệt hoàn" : "Hoàn tiền"}
                                </button>
                              ) : (
                                <span className="admin-cell-sub">—</span>
                              )}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              ) : (
                <div className="admin-empty">Chưa có đơn nạp credit hoặc nâng cấp gói tự phục vụ nào.</div>
              )}
            </section>

            <section className="admin-card">
              <div className="admin-card-head">
                <div>
                  <h2>Hoạt động luyện tập Piano gần đây</h2>
                  <p>
                    {practice?.unique_learners ?? 0} học viên · Tổng thời lượng{" "}
                    {formatDuration(practice?.total_practice_sec ?? 0)}
                  </p>
                </div>
              </div>

              {practice?.recent_sessions?.length ? (
                <div className="admin-table-wrap">
                  <table className="admin-table">
                    <thead>
                      <tr>
                        <th>Học viên</th>
                        <th>Bản nhạc</th>
                        <th>Chế độ</th>
                        <th>Điểm số</th>
                        <th>Đúng nốt / Nhịp</th>
                        <th>Thời lượng</th>
                        <th>Thời gian</th>
                      </tr>
                    </thead>
                    <tbody>
                      {practice.recent_sessions.map(s => (
                        <tr key={s.id}>
                          <td>{s.user_email || "Khách"}</td>
                          <td>
                            <span className="admin-cell-title">{s.song_title || s.project_id || "Bài luyện"}</span>
                          </td>
                          <td>
                            <span className="admin-badge lavender">
                              {s.mode === "wait" ? "Chờ đúng phím" : "Giữ nhịp"} · {formatHandLabel(s.practice_hand)}
                            </span>
                          </td>
                          <td className="admin-num">
                            <span className={`admin-badge ${s.score_total >= 80 ? "ok" : s.score_total >= 55 ? "warn" : "danger"}`}>
                              {s.score_total}/100
                            </span>
                          </td>
                          <td className="admin-num">
                            {s.pitch_accuracy}% / {s.timing_accuracy}%
                          </td>
                          <td className="admin-num">{formatDuration(s.duration_sec)}</td>
                          <td className="admin-num">{formatDateTime(s.created_at)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <div className="admin-empty">Chưa có phiên luyện tập nào được lưu từ người dùng.</div>
              )}
            </section>
          </>
        )}

        {/* SECTION 2: USERS & ROLES */}
        {section === "users" && (
          <section className="admin-card">
            {accountsQuery.isError && (
              <div className="admin-notice" role="status">
                <span>
                  Không kết nối được dịch vụ tài khoản Django (:8000). Hiện chỉ hiển thị các ví credit đã phát sinh giao dịch.
                </span>
                <button type="button" className="admin-btn admin-btn-sm" onClick={() => void accountsQuery.refetch()}>
                  Kết nối lại
                </button>
              </div>
            )}

            <div className="admin-toolbar">
              <div className="admin-toolbar-group">
                <input
                  className="admin-input"
                  value={userSearch}
                  onChange={e => setUserSearch(e.target.value)}
                  placeholder="Tìm theo email hoặc ID người dùng..."
                  aria-label="Tìm kiếm tài khoản"
                />
                <select
                  className="admin-select"
                  value={roleFilter}
                  onChange={e => setRoleFilter(e.target.value as "all" | RoleCode)}
                  aria-label="Lọc theo vai trò"
                >
                  <option value="all">Tất cả vai trò</option>
                  <option value="ADMIN">Quản trị viên</option>
                  <option value="USER">Người dùng</option>
                </select>
                <select
                  className="admin-select"
                  value={planFilter}
                  onChange={e => setPlanFilter(e.target.value as "all" | WalletPlan)}
                  aria-label="Lọc theo gói dịch vụ"
                >
                  <option value="all">Tất cả gói</option>
                  <option value="free">Miễn phí</option>
                  <option value="pro">Pro</option>
                  <option value="academy">Học viện</option>
                </select>
                <select
                  className="admin-select"
                  value={statusFilter}
                  onChange={e => setStatusFilter(e.target.value as "all" | "active" | "locked" | "unverified")}
                  aria-label="Lọc theo trạng thái tài khoản"
                >
                  <option value="all">Tất cả trạng thái</option>
                  <option value="active">Đang hoạt động</option>
                  <option value="locked">Đang bị khóa</option>
                  <option value="unverified">Chưa xác thực</option>
                </select>
              </div>
              <span className="admin-cell-sub">
                Hiển thị {filteredUsers.length} / {mergedUsers.length} tài khoản
              </span>
            </div>

            {filteredUsers.length ? (
              <div className="admin-table-wrap">
                <table className="admin-table">
                  <thead>
                    <tr>
                      <th>Tài khoản</th>
                      <th>Trạng thái</th>
                      <th>Vai trò</th>
                      <th>Gói dịch vụ</th>
                      <th>Số dư Credit</th>
                      <th>Đã sử dụng</th>
                      <th>Thao tác</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filteredUsers.map(u => {
                      const isSelf = authUser.user_id === u.user_id;
                      return (
                        <tr key={u.user_id}>
                          <td>
                            <div className="admin-cell-main">
                              <span className="admin-cell-title">
                                {u.email} {isSelf ? "(Bạn)" : ""}
                              </span>
                              <span className="admin-cell-sub">
                                ID {u.user_id}
                                {u.create_time ? ` · Tạo ${formatDateTime(u.create_time)}` : ""}
                              </span>
                            </div>
                          </td>
                          <td>
                            {u.is_locked || u.verify_status === "LOCKED" ? (
                              <span className="admin-badge danger">Đang bị khóa</span>
                            ) : u.verify_status === "VERIFIED" ? (
                              <span className="admin-badge ok">Đã xác thực</span>
                            ) : u.verify_status === "UNVERIFIED" ? (
                              <span className="admin-badge warn">Chưa xác thực</span>
                            ) : (
                              <span className="admin-badge">Chưa đồng bộ</span>
                            )}
                          </td>
                          <td>
                            {u.has_django_account ? (
                              <select
                                className="admin-select admin-select-sm"
                                value={u.role_code}
                                disabled={roleBusyId === u.user_id || isSelf}
                                aria-label={`Vai trò của ${u.email}`}
                                title={isSelf ? "Không thể tự thay đổi quyền của chính mình" : "Đổi vai trò tài khoản"}
                                onChange={e => void handleRoleChange(u, e.target.value as RoleCode)}
                              >
                                <option value="USER">Người dùng</option>
                                <option value="ADMIN">Quản trị</option>
                              </select>
                            ) : (
                              <span className={`admin-badge ${u.role_code === "ADMIN" ? "accent" : ""}`}>
                                {u.role_code === "ADMIN" ? "Quản trị" : "Người dùng"}
                              </span>
                            )}
                          </td>
                          <td>
                            <span
                              className={`admin-badge ${
                                u.plan === "academy" ? "accent" : u.plan === "pro" ? "lavender" : ""
                              }`}
                            >
                              {PLAN_LABELS[u.plan] ?? u.plan}
                            </span>
                          </td>
                          <td className="admin-num">
                            <strong>{u.credits_balance.toLocaleString("vi-VN")}</strong>
                          </td>
                          <td className="admin-num">{u.credits_used.toLocaleString("vi-VN")}</td>
                          <td>
                            <div className="admin-row-actions">
                              <button
                                type="button"
                                className="admin-btn admin-btn-sm"
                                onClick={() => openWalletModal(u)}
                              >
                                Điều chỉnh ví
                              </button>
                              {u.has_django_account && !isSelf && u.role_code !== "ADMIN" && (
                                <button
                                  type="button"
                                  className={`admin-btn admin-btn-sm ${u.is_locked ? "admin-btn-ok" : "admin-btn-danger"}`}
                                  onClick={() => {
                                    setLockReason("");
                                    setConfirmAction({
                                      kind: "toggle-lock",
                                      user: u,
                                      locked: !u.is_locked,
                                    });
                                  }}
                                >
                                  {u.is_locked ? "Mở khóa" : "Khóa"}
                                </button>
                              )}
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            ) : (
              <div className="admin-empty">Không tìm thấy tài khoản nào khớp với bộ lọc hiện tại.</div>
            )}
          </section>
        )}

        {/* SECTION 3: JOBS & GPU LOGS */}
        {section === "jobs" && (
          <>
            <section className="admin-card">
              <div className="admin-card-head">
                <div>
                  <h2>Hàng đợi tác vụ AI đang chạy</h2>
                  <p>Tự động cập nhật tiến độ mỗi 2,5 giây khi có tác vụ hoạt động</p>
                </div>
                <span className={`admin-badge ${activeJobs.length > 0 ? "accent" : "ok"}`}>
                  {activeJobs.length > 0 ? `${activeJobs.length} tác vụ đang chạy` : "Hàng đợi trống"}
                </span>
              </div>

              {activeJobs.length > 0 ? (
                <div className="admin-queue-list">
                  {activeJobs.map(job => {
                    const st = labelStatus(job.state);
                    const pct = job.progress != null ? Math.round(Math.max(0, Math.min(1, job.progress)) * 100) : null;
                    return (
                      <div key={job.id} className="admin-queue-row">
                        <div className="admin-queue-info">
                          <div className="admin-queue-title">
                            <span>{labelJobKind(job.kind)}</span>
                            <span className={`admin-badge ${st.tone}`}>{st.text}</span>
                            <span className="admin-cell-sub">{labelBackend(job.compute_backend)}</span>
                          </div>
                          <span className="admin-cell-sub">
                            {job.message || "Đang xử lý..."}
                            {job.project ? ` · Dự án ${job.project}` : ""}
                            {pct != null ? ` · ${pct}%` : ""}
                          </span>
                          {pct != null && (
                            <div className="admin-progress-bar">
                              <div className="admin-progress-fill" style={{ width: `${pct}%` }} />
                            </div>
                          )}
                        </div>
                        <button
                          type="button"
                          className="admin-btn admin-btn-sm admin-btn-danger"
                          disabled={cancelBusyId === job.id}
                          onClick={() => void handleCancelJob(job.id)}
                        >
                          {cancelBusyId === job.id ? "Đang dừng..." : "Dừng tác vụ"}
                        </button>
                      </div>
                    );
                  })}
                </div>
              ) : (
                <div className="admin-empty">Hiện không có tác vụ AI nào đang chờ hoặc đang thực thi.</div>
              )}
            </section>

            <section className="admin-card">
              <div className="admin-card-head">
                <div>
                  <h2>Nhật ký thực thi GPU gần đây</h2>
                  <p>Hiển thị tối đa 100 tác vụ gần nhất kèm chi phí ước tính và hoàn credit</p>
                </div>
              </div>

              <div className="admin-toolbar">
                <div className="admin-toolbar-group">
                  <input
                    className="admin-input"
                    value={jobSearch}
                    onChange={e => setJobSearch(e.target.value)}
                    placeholder="Lọc theo email, loại tác vụ hoặc mã dự án..."
                    aria-label="Tìm trong nhật ký GPU"
                  />
                  <select
                    className="admin-select"
                    value={jobStatusFilter}
                    onChange={e => setJobStatusFilter(e.target.value)}
                    aria-label="Lọc theo trạng thái tác vụ"
                  >
                    <option value="all">Tất cả trạng thái</option>
                    <option value="done">Hoàn tất</option>
                    <option value="running">Đang chạy</option>
                    <option value="queued">Đang chờ</option>
                    <option value="error">Lỗi</option>
                    <option value="cancelled">Đã hủy</option>
                  </select>
                </div>
                <span className="admin-cell-sub">{filteredLogs.length} bản ghi</span>
              </div>

              {filteredLogs.length ? (
                <div className="admin-table-wrap">
                  <table className="admin-table">
                    <thead>
                      <tr>
                        <th>Thời gian</th>
                        <th>Người dùng</th>
                        <th>Tác vụ</th>
                        <th>Hạ tầng</th>
                        <th>Trạng thái</th>
                        <th>Thời lượng</th>
                        <th>Chi phí</th>
                        <th>Credit</th>
                      </tr>
                    </thead>
                    <tbody>
                      {filteredLogs.map(log => {
                        const st = labelStatus(log.status);
                        return (
                          <tr key={log.job_id}>
                            <td className="admin-num">{formatDateTime(log.created_at)}</td>
                            <td>
                              <div className="admin-cell-main">
                                <span className="admin-cell-title">{log.user_email || "Khách"}</span>
                                {log.project_id && <span className="admin-cell-sub">{log.project_id}</span>}
                              </div>
                            </td>
                            <td>{labelJobKind(log.job_kind)}</td>
                            <td>{labelBackend(log.compute_backend)}</td>
                            <td>
                              <span className={`admin-badge ${st.tone}`}>{st.text}</span>
                              {log.error && (
                                <span className="admin-error-detail" title={log.error}>
                                  {log.error}
                                </span>
                              )}
                            </td>
                            <td className="admin-num">{formatDuration(log.duration_sec)}</td>
                            <td className="admin-num">{formatUsd(log.estimated_cost_usd)}</td>
                            <td className="admin-num">
                              {log.credits_refunded > 0
                                ? `Hoàn ${log.credits_refunded}`
                                : log.credits_charged > 0
                                  ? `-${log.credits_charged}`
                                  : "0"}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              ) : (
                <div className="admin-empty">Không có nhật ký GPU nào phù hợp với bộ lọc.</div>
              )}
            </section>
          </>
        )}

        {/* SECTION 4: CONTENT & PUBLIC SHARES */}
        {section === "content" && (
          <section className="admin-card">
            <div className="admin-toolbar">
              <div className="admin-segmented" role="tablist" aria-label="Phân mục nội dung">
                <button
                  type="button"
                  role="tab"
                  aria-selected={contentSection === "projects"}
                  className={contentSection === "projects" ? "active" : ""}
                  onClick={() => selectContentSection("projects")}
                >
                  Dự án ({projectsQuery.data?.length ?? 0})
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={contentSection === "shares"}
                  className={contentSection === "shares" ? "active" : ""}
                  onClick={() => selectContentSection("shares")}
                >
                  Liên kết chia sẻ ({sharesSummary?.total_shares ?? 0})
                </button>
              </div>
              <input
                className="admin-input"
                value={contentSearch}
                onChange={e => setContentSearch(e.target.value)}
                placeholder={
                  contentSection === "projects"
                    ? "Tìm dự án theo tên hoặc chủ sở hữu..."
                    : "Tìm liên kết theo tên bài hoặc tác giả..."
                }
                aria-label="Tìm kiếm nội dung"
              />
            </div>

            {contentSection === "projects" ? (
              filteredProjects.length ? (
                <div className="admin-table-wrap">
                  <table className="admin-table">
                    <thead>
                      <tr>
                        <th>Tên dự án</th>
                        <th>Chủ sở hữu</th>
                        <th>Bản phối</th>
                        <th>Trạng thái</th>
                        <th>Ngày tạo</th>
                        <th>Thao tác</th>
                      </tr>
                    </thead>
                    <tbody>
                      {filteredProjects.map(project => {
                        const status = project.busy
                          ? { text: "Đang xử lý", tone: "accent" as const }
                          : project.transcribe?.state === "error"
                            ? { text: "Lỗi tách nốt", tone: "danger" as const }
                            : project.takes > 0
                              ? { text: "Đã có bản phối", tone: "ok" as const }
                              : { text: "Bản nháp", tone: "warn" as const };
                        return (
                          <tr key={project.id}>
                            <td>
                              <div className="admin-cell-main">
                                <span className="admin-cell-title">{project.title}</span>
                                <span className="admin-cell-sub">{project.id}</span>
                              </div>
                            </td>
                            <td>{project.owner_email || (project.owner_id != null ? `ID ${project.owner_id}` : "Khách")}</td>
                            <td className="admin-num">
                              {project.takes} bản phối
                              {project.favorites > 0 ? ` · ${project.favorites} yêu thích` : ""}
                            </td>
                            <td>
                              <span className={`admin-badge ${status.tone}`}>{status.text}</span>
                            </td>
                            <td className="admin-num">{formatDateTime(project.created)}</td>
                            <td>
                              <button
                                type="button"
                                className="admin-btn admin-btn-sm admin-btn-danger"
                                disabled={project.busy}
                                title={project.busy ? "Đang xử lý, hãy dừng tác vụ trước khi xóa" : "Xóa dự án"}
                                onClick={() => setConfirmAction({ kind: "delete-project", project })}
                              >
                                Xóa
                              </button>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              ) : (
                <div className="admin-empty">Chưa có dự án nào trong hệ thống.</div>
              )
            ) : filteredShares.length ? (
              <div className="admin-table-wrap">
                <table className="admin-table">
                  <thead>
                    <tr>
                      <th>Bản nhạc chia sẻ</th>
                      <th>Người tạo</th>
                      <th>Độ khó / Công thái học</th>
                      <th>Lượt xem</th>
                      <th>Ngày tạo</th>
                      <th>Thao tác</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filteredShares.map(share => (
                      <tr key={share.token}>
                        <td>
                          <div className="admin-cell-main">
                            <span className="admin-cell-title">{share.title}</span>
                            <span className="admin-cell-sub">
                              {share.subtitle || share.take_id} · Mã {share.token}
                            </span>
                          </div>
                        </td>
                        <td>{share.owner_email || "Khách"}</td>
                        <td className="admin-num">
                          {share.difficulty_score != null ? `${share.difficulty_score.toFixed(1)}/10` : "—"}
                          {share.ergonomic_score != null ? ` · ${share.ergonomic_score}/100` : ""}
                        </td>
                        <td className="admin-num">
                          <strong>{share.views}</strong>
                        </td>
                        <td className="admin-num">{formatDateTime(share.created_at)}</td>
                        <td>
                          <div className="admin-row-actions">
                            <button
                              type="button"
                              className="admin-btn admin-btn-sm"
                              onClick={() => void handleCopyShareLink(share.token)}
                            >
                              Sao chép link
                            </button>
                            <button
                              type="button"
                              className="admin-btn admin-btn-sm admin-btn-danger"
                              onClick={() => setConfirmAction({ kind: "revoke-share", share })}
                            >
                              Thu hồi
                            </button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <div className="admin-empty">Chưa có liên kết chia sẻ công khai nào đang hoạt động.</div>
            )}
          </section>
        )}
      </div>

      {/* WALLET / PLAN MODAL */}
      {walletTarget && typeof document !== "undefined" && createPortal(
        <div
          className="admin-modal-backdrop"
          onMouseDown={e => {
            if (e.target === e.currentTarget && !walletSaving) setWalletTarget(null);
          }}
        >
          <section className="admin-modal" role="dialog" aria-modal="true" aria-label="Điều chỉnh ví credit và gói dịch vụ">
            <header className="admin-modal-head">
              <div>
                <h3>Điều chỉnh ví &amp; gói dịch vụ</h3>
                <p>
                  {walletTarget.email} · ID {walletTarget.user_id}
                </p>
              </div>
              <button
                type="button"
                className="admin-modal-close"
                disabled={walletSaving}
                onClick={() => setWalletTarget(null)}
                aria-label="Đóng"
              >
                ×
              </button>
            </header>

            <div className="admin-modal-body">
              <div className="admin-field">
                <label htmlFor="admin-plan-select">Gói dịch vụ</label>
                <select
                  id="admin-plan-select"
                  className="admin-select"
                  value={walletPlan}
                  onChange={e => setWalletPlan(e.target.value as WalletPlan)}
                >
                  <option value="free">Miễn phí (50 credit khởi tạo)</option>
                  <option value="pro">Pro (500 credit/tháng)</option>
                  <option value="academy">Học viện (3.000 credit/tháng)</option>
                </select>
              </div>

              <div className="admin-field">
                <label htmlFor="admin-credit-input">Cộng hoặc trừ Credit AI (nhập 0 nếu chỉ đổi gói)</label>
                <div className="admin-preset-row">
                  {CREDIT_PRESETS.map(amount => {
                    const str = String(amount);
                    return (
                      <button
                        key={amount}
                        type="button"
                        className={`admin-preset-chip ${walletDelta === str ? "active" : ""}`}
                        onClick={() => setWalletDelta(str)}
                      >
                        {amount > 0 ? `+${amount}` : amount}
                      </button>
                    );
                  })}
                  <button
                    type="button"
                    className={`admin-preset-chip ${walletDelta === "0" ? "active" : ""}`}
                    onClick={() => setWalletDelta("0")}
                  >
                    Chỉ đổi gói
                  </button>
                </div>
                <input
                  id="admin-credit-input"
                  className="admin-input"
                  type="number"
                  value={walletDelta}
                  onChange={e => setWalletDelta(e.target.value)}
                  min={-10000}
                  max={100000}
                />
              </div>

              <div className="admin-balance-preview">
                <span>Số dư sau cập nhật</span>
                <strong>
                  {walletTarget.credits_balance.toLocaleString("vi-VN")} → {previewBalance.toLocaleString("vi-VN")} credit
                </strong>
              </div>
            </div>

            <footer className="admin-modal-foot">
              <button
                type="button"
                className="admin-btn admin-btn-ghost"
                disabled={walletSaving}
                onClick={() => setWalletTarget(null)}
              >
                Hủy
              </button>
              <button
                type="button"
                className="admin-btn admin-btn-primary"
                disabled={walletSaving}
                onClick={() => void handleWalletSave()}
              >
                {walletSaving ? "Đang lưu..." : "Lưu thay đổi"}
              </button>
            </footer>
          </section>
        </div>,
        document.body,
      )}

      {/* DESTRUCTIVE CONFIRMATION MODAL */}
      {confirmAction && typeof document !== "undefined" && createPortal(
        <div
          className="admin-modal-backdrop"
          onMouseDown={e => {
            if (e.target === e.currentTarget && !confirmBusy) setConfirmAction(null);
          }}
        >
          <section className="admin-modal" role="dialog" aria-modal="true" aria-label="Xác nhận thao tác">
            <header className="admin-modal-head">
              <div>
                <h3>
                  {confirmAction.kind === "delete-project"
                    ? "Xóa dự án này?"
                    : confirmAction.kind === "toggle-lock"
                      ? confirmAction.locked
                        ? "Khóa tài khoản người dùng?"
                        : "Mở khóa tài khoản người dùng?"
                      : "Thu hồi liên kết chia sẻ?"}
                </h3>
                <p>
                  {confirmAction.kind === "toggle-lock"
                    ? confirmAction.locked
                      ? "Tài khoản bị khóa sẽ không thể đăng nhập hoặc sử dụng Studio cho đến khi được mở lại."
                      : "Người dùng sẽ có thể đăng nhập và tiếp tục sử dụng hệ thống ngay lập tức."
                    : "Thao tác này không thể hoàn tác."}
                </p>
              </div>
              <button
                type="button"
                className="admin-modal-close"
                disabled={confirmBusy}
                onClick={() => setConfirmAction(null)}
                aria-label="Đóng"
              >
                ×
              </button>
            </header>

            <div className="admin-modal-body">
              {confirmAction.kind === "delete-project" ? (
                <p className="admin-cell-sub">
                  Toàn bộ tệp âm thanh, MIDI, bản phối và bản nhạc của dự án{" "}
                  <strong>{confirmAction.project.title}</strong> sẽ bị xóa khỏi hệ thống.
                </p>
              ) : confirmAction.kind === "toggle-lock" ? (
                <>
                  <p className="admin-cell-sub">
                    {confirmAction.locked ? "Bạn sắp khóa tài khoản " : "Bạn sắp mở khóa tài khoản "}
                    <strong>{confirmAction.user.email}</strong> (ID {confirmAction.user.user_id}).
                  </p>
                  {confirmAction.locked && (
                    <div className="admin-field">
                      <label htmlFor="admin-lock-reason">Lý do khóa (tùy chọn)</label>
                      <input
                        id="admin-lock-reason"
                        className="admin-input"
                        type="text"
                        maxLength={240}
                        value={lockReason}
                        onChange={e => setLockReason(e.target.value)}
                        placeholder="Ví dụ: Vi phạm điều khoản hoặc tạm ngừng theo yêu cầu"
                      />
                    </div>
                  )}
                </>
              ) : (
                <p className="admin-cell-sub">
                  Liên kết công khai của bản nhạc <strong>{confirmAction.share.title}</strong> (mã{" "}
                  <code>{confirmAction.share.token}</code>) sẽ ngừng hoạt động ngay lập tức.
                </p>
              )}
            </div>

            <footer className="admin-modal-foot">
              <button
                type="button"
                className="admin-btn admin-btn-ghost"
                disabled={confirmBusy}
                onClick={() => setConfirmAction(null)}
              >
                Hủy
              </button>
              <button
                type="button"
                className={`admin-btn ${
                  confirmAction.kind === "toggle-lock" && !confirmAction.locked
                    ? "admin-btn-ok"
                    : "admin-btn-danger"
                }`}
                disabled={confirmBusy}
                onClick={() => void handleConfirmDestructive()}
              >
                {confirmBusy
                  ? "Đang xử lý..."
                  : confirmAction.kind === "delete-project"
                    ? "Xác nhận xóa"
                    : confirmAction.kind === "toggle-lock"
                      ? confirmAction.locked
                        ? "Xác nhận khóa"
                        : "Xác nhận mở khóa"
                      : "Xác nhận thu hồi"}
              </button>
            </footer>
          </section>
        </div>,
        document.body,
      )}

      {/* ADMIN REFUND REVIEW / DIRECT REFUND MODAL */}
      {refundModalInfo && typeof document !== "undefined" && createPortal(
        <div
          className="admin-modal-backdrop"
          onMouseDown={e => {
            if (e.target === e.currentTarget && !refundBusy) setRefundModal(null);
          }}
        >
          <section className="admin-modal" role="dialog" aria-modal="true" aria-label="Xử lý hoàn tiền đơn hàng">
            <header className="admin-modal-head">
              <div>
                <h3>
                  {refundModalInfo.isReject
                    ? "Từ chối yêu cầu hoàn tiền"
                    : refundModalInfo.isDirect
                      ? "Hoàn tiền trực tiếp đơn hàng"
                      : "Duyệt & Thực hiện hoàn tiền"}
                </h3>
                <p>
                  {refundModalInfo.title} · <code className="admin-mono">{refundModalInfo.code}</code> ·{" "}
                  {refundModalInfo.userEmail}
                </p>
              </div>
              <button
                type="button"
                className="admin-modal-close"
                disabled={refundBusy}
                onClick={() => setRefundModal(null)}
                aria-label="Đóng"
              >
                ×
              </button>
            </header>

            <div className="admin-modal-body">
              <div className="admin-balance-preview">
                <span>Giá trị hoàn · Thu hồi credit</span>
                <strong>
                  {formatVnd(refundModalInfo.amountVnd)} · −
                  {Math.min(refundModalInfo.curBal, refundModalInfo.creditsGrant).toLocaleString("vi-VN")} /{" "}
                  {refundModalInfo.creditsGrant.toLocaleString("vi-VN")} cr (ví còn{" "}
                  {refundModalInfo.curBal.toLocaleString("vi-VN")})
                </strong>
              </div>

              {refundModalInfo.bankInfo && refundModalInfo.bankInfo.bank_account_no && (
                <div className="admin-field">
                  <label>Thông tin tài khoản nhận tiền hoàn của khách</label>
                  <div className="admin-balance-preview">
                    <span>
                      {refundModalInfo.bankInfo.bank_name} ·{" "}
                      <strong className="admin-mono">{refundModalInfo.bankInfo.bank_account_no}</strong> ·{" "}
                      {refundModalInfo.bankInfo.bank_account_name}
                    </span>
                    <button
                      type="button"
                      className="admin-btn admin-btn-sm"
                      onClick={() =>
                        void handleCopyText(refundModalInfo.bankInfo!.bank_account_no, "số tài khoản")
                      }
                    >
                      Chép STK
                    </button>
                  </div>
                  <p className="admin-cell-sub">Lý do khách gửi: {refundModalInfo.bankInfo.reason}</p>
                </div>
              )}

              {!refundModalInfo.isReject && (
                <>
                  {refundModalInfo.curBal < refundModalInfo.creditsGrant && (
                    <div className="admin-notice error" role="alert">
                      <label style={{ display: "flex", alignItems: "flex-start", gap: 8, cursor: "pointer" }}>
                        <input
                          type="checkbox"
                          checked={refundForce}
                          onChange={e => setRefundForce(e.target.checked)}
                        />
                        <span>
                          Khách chỉ còn <strong>{refundModalInfo.curBal.toLocaleString("vi-VN")} credit</strong> (thiếu{" "}
                          {(refundModalInfo.creditsGrant - refundModalInfo.curBal).toLocaleString("vi-VN")} credit so với
                          đơn hàng). Xác nhận vẫn hoàn tiền và trừ số dư về 0.
                        </span>
                      </label>
                    </div>
                  )}

                  <div className="admin-field">
                    <label htmlFor="admin-refund-txref">Mã giao dịch hoàn tiền ngân hàng (tùy chọn)</label>
                    <input
                      id="admin-refund-txref"
                      className="admin-input"
                      type="text"
                      value={refundTxRef}
                      onChange={e => setRefundTxRef(e.target.value)}
                      placeholder="VD: FT261213REFUND01 (sẽ hiển thị trên biên lai email)"
                    />
                  </div>

                  <div className="admin-field">
                    <label htmlFor="admin-refund-note">Ghi chú gửi khách hàng qua Email</label>
                    <input
                      id="admin-refund-note"
                      className="admin-input"
                      type="text"
                      value={refundAdminNote}
                      onChange={e => setRefundAdminNote(e.target.value)}
                      placeholder="VD: Đã chuyển hoàn qua BIDV lúc 14:30"
                    />
                  </div>
                </>
              )}

              {refundModalInfo.isReject && (
                <div className="admin-field">
                  <label htmlFor="admin-refund-reject-note">Lý do từ chối (bắt buộc — gửi qua Email)</label>
                  <input
                    id="admin-refund-reject-note"
                    className="admin-input"
                    type="text"
                    value={refundAdminNote}
                    onChange={e => setRefundAdminNote(e.target.value)}
                    placeholder="VD: Tài khoản đã sử dụng gần hết credit của đơn hàng này"
                  />
                </div>
              )}
            </div>

            <footer className="admin-modal-foot">
              <button
                type="button"
                className="admin-btn admin-btn-ghost"
                disabled={refundBusy}
                onClick={() => setRefundModal(null)}
              >
                Hủy
              </button>
              <button
                type="button"
                className={`admin-btn ${refundModalInfo.isReject ? "admin-btn-danger" : "admin-btn-primary"}`}
                disabled={
                  refundBusy ||
                  (!refundModalInfo.isReject &&
                    refundModalInfo.curBal < refundModalInfo.creditsGrant &&
                    !refundForce)
                }
                onClick={() => void handleSubmitAdminRefund()}
              >
                {refundBusy
                  ? "Đang xử lý..."
                  : refundModalInfo.isReject
                    ? "Xác nhận từ chối & Gửi mail"
                    : "Xác nhận đã hoàn tiền & Gửi mail"}
              </button>
            </footer>
          </section>
        </div>,
        document.body,
      )}

      {toast && typeof document !== "undefined" && createPortal(
        <div className={`admin-toast ${toast.tone === "error" ? "error" : ""}`} role="status">
          {toast.message}
        </div>,
        document.body,
      )}
    </div>
  );
}

export default AdminDashboard;
