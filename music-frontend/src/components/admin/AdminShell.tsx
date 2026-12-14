import { useQuery } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";

import { labelBackend } from "@/components/common";
import {
  loadAuthSession,
  subscribeAuthSession,
  type AuthUserSession,
} from "@/features/auth/api";
import { api } from "@/features/user/studio/api";
import "./admin-shell.css";

export type AdminToastState = { message: string; tone: "ok" | "error" } | null;

export function useAdminSession() {
  const [authUser, setAuthUser] = useState<AuthUserSession | null>(() => loadAuthSession());

  useEffect(() => {
    return subscribeAuthSession(() => setAuthUser(loadAuthSession()));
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

  return { authUser, isAdmin };
}

export function useAdminToast() {
  const [toast, setToast] = useState<AdminToastState>(null);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const showToast = useCallback((message: string, tone: "ok" | "error" = "ok") => {
    setToast({ message, tone });
    if (timerRef.current) clearTimeout(timerRef.current);
    timerRef.current = setTimeout(() => setToast(null), 3400);
  }, []);

  useEffect(() => {
    return () => {
      if (timerRef.current) clearTimeout(timerRef.current);
    };
  }, []);

  return { toast, showToast };
}

export interface AdminShellProps {
  title: string;
  subtitle: string;
  navigate: (to: string) => void;
  onAuth: () => void;
  authUser: AuthUserSession | null;
  isAdmin: boolean;
  onRefresh?: () => Promise<void>;
  toast?: AdminToastState;
  onToast?: (message: string, tone?: "ok" | "error") => void;
  errorBanner?: { message: string; onRetry: () => void } | null;
  children: ReactNode;
}

export function AdminShell({
  title,
  subtitle,
  navigate,
  onAuth,
  authUser,
  isAdmin,
  onRefresh,
  toast,
  onToast,
  errorBanner,
  children,
}: AdminShellProps) {
  const [refreshing, setRefreshing] = useState(false);
  const [unloadBusy, setUnloadBusy] = useState(false);

  const configQuery = useQuery({
    queryKey: ["config"],
    queryFn: api.config,
    enabled: isAdmin,
    staleTime: 10_000,
    retry: false,
  });

  const serverStatusQuery = useQuery({
    queryKey: ["admin-server-status", authUser?.user_id],
    queryFn: api.adminGetServerStatus,
    enabled: isAdmin,
    refetchInterval: 10_000,
    retry: false,
  });

  const monitoringSummaryQuery = useQuery({
    queryKey: ["admin-monitoring", authUser?.user_id],
    queryFn: () => api.adminMonitoring(40),
    enabled: isAdmin,
    refetchInterval: 30_000,
    retry: false,
  });

  const activeJobsQuery = useQuery({
    queryKey: ["admin-jobs", authUser?.user_id],
    queryFn: api.jobs,
    enabled: isAdmin,
    staleTime: 5_000,
    retry: false,
  });

  const hasActiveJobs = (activeJobsQuery.data ?? []).some(
    j => j.state === "queued" || j.state === "running",
  );

  const handleRefresh = async () => {
    setRefreshing(true);
    try {
      await Promise.all([
        configQuery.refetch(),
        serverStatusQuery.refetch(),
        monitoringSummaryQuery.refetch(),
        onRefresh?.(),
      ]);
      onToast?.("Đã cập nhật dữ liệu quản trị mới nhất.");
    } finally {
      setRefreshing(false);
    }
  };

  const handleUnloadEngine = async () => {
    setUnloadBusy(true);
    try {
      await api.unload();
      await configQuery.refetch();
      onToast?.("Đã giải phóng bộ nhớ mô hình AI khỏi GPU.");
    } catch (err) {
      onToast?.(
        err instanceof Error ? err.message : "Không thể giải phóng bộ nhớ GPU.",
        "error",
      );
    } finally {
      setUnloadBusy(false);
    }
  };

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

  const unackAlerts = monitoringSummaryQuery.data?.alerts_summary.unacknowledged_total ?? 0;

  return (
    <div className="admin-page">
      <div className="admin-container">
        <header className="admin-header">
          <div className="admin-header-copy">
            <h1>{title}</h1>
            <p>{subtitle}</p>
          </div>
          <div className="admin-header-actions">
            <button
              type="button"
              className={`admin-engine-pill admin-server-pill-btn ${
                serverStatusQuery.data?.is_closed ? "is-closed" : "is-open"
              }`}
              title="Trạng thái đóng/mở máy chủ hiện tại (nhấn để đi tới mục điều khiển)"
              onClick={() => navigate("/admin")}
            >
              <span className={`admin-server-dot ${serverStatusQuery.data?.is_closed ? "closed" : "open"}`} />
              <span>{serverStatusQuery.data?.is_closed ? "Server đang đóng" : "Server đang mở"}</span>
            </button>
            {unackAlerts > 0 && (
              <button
                type="button"
                className="admin-engine-pill admin-server-pill-btn is-closed"
                title="Có cảnh báo vận hành chưa xử lý — nhấn để xem mục Tác vụ & Giám sát"
                onClick={() => navigate("/admin/jobs")}
              >
                <span className="admin-server-dot closed" />
                <span>{unackAlerts} cảnh báo</span>
              </button>
            )}
            <div className="admin-engine-pill" title="Trạng thái hạ tầng xử lý AI hiện tại">
              <span className={`admin-engine-dot ${configQuery.data?.busy || hasActiveJobs ? "busy" : ""}`} />
              <span>
                {labelBackend(configQuery.data?.compute_backend, { technical: true })}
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
              onClick={() => void handleRefresh()}
            >
              {refreshing ? "Đang tải..." : "Làm mới"}
            </button>
          </div>
        </header>

        {errorBanner && (
          <div className="admin-notice error" role="alert">
            <span>{errorBanner.message}</span>
            <button type="button" className="admin-btn admin-btn-sm" onClick={errorBanner.onRetry}>
              Thử lại
            </button>
          </div>
        )}

        {children}
      </div>

      {toast && typeof document !== "undefined" && createPortal(
        <div className={`admin-toast ${toast.tone === "error" ? "error" : ""}`} role="status">
          {toast.message}
        </div>,
        document.body,
      )}
    </div>
  );
}

export default AdminShell;

