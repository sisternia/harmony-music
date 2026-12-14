import { useRouter, type Href } from "expo-router";
import { useCallback, useEffect, useState } from "react";
import {
  loadAuthSession,
  subscribeAuthSession,
  type AuthUserSession,
} from "@/features/auth/api";
import type { ServerStatus } from "@/features/studio/api";
import { getApiBase } from "@/components/dom/StudioRouteScreen";
import "./server-maintenance.css";

export const SERVER_STATUS_EVENT = "harmony:server-status-changed";
const SERVER_STATUS_CACHE_KEY = "harmony_auralis_server_status_cache";

function readCachedServerStatus(): ServerStatus | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = window.sessionStorage.getItem(SERVER_STATUS_CACHE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<ServerStatus>;
    if (parsed && typeof parsed.is_closed === "boolean") {
      return parsed as ServerStatus;
    }
  } catch {
    // ignore storage errors
  }
  return null;
}

function writeCachedServerStatus(status: ServerStatus) {
  if (typeof window === "undefined") return;
  try {
    window.sessionStorage.setItem(SERVER_STATUS_CACHE_KEY, JSON.stringify(status));
  } catch {
    // ignore storage errors
  }
}

export function emitServerStatusChanged(status: ServerStatus) {
  writeCachedServerStatus(status);
  if (typeof window !== "undefined") {
    window.dispatchEvent(new CustomEvent<ServerStatus>(SERVER_STATUS_EVENT, { detail: status }));
  }
}

export function ServerMaintenanceGate({ path }: { path: string }) {
  const router = useRouter();
  const [status, setStatus] = useState<ServerStatus | null>(() => readCachedServerStatus());
  const [checking, setChecking] = useState(false);
  const [authUser, setAuthUser] = useState<AuthUserSession | null>(() => loadAuthSession());

  useEffect(() => {
    return subscribeAuthSession(() => {
      setAuthUser(loadAuthSession());
    });
  }, []);

  const pollStatus = useCallback(async () => {
    try {
      const base = getApiBase().replace(/\/$/, "");
      const res = await fetch(`${base}/api/system/status`, { cache: "no-store" });
      if (!res.ok) return;
      const data = (await res.json()) as ServerStatus;
      if (typeof data?.is_closed === "boolean") {
        writeCachedServerStatus(data);
        setStatus(data);
      }
    } catch {
      // Network unreachable handled by individual screens
    }
  }, []);

  const handleManualCheck = async () => {
    setChecking(true);
    try {
      await pollStatus();
    } finally {
      setChecking(false);
    }
  };

  useEffect(() => {
    let active = true;
    const run = async () => {
      try {
        const base = getApiBase().replace(/\/$/, "");
        const res = await fetch(`${base}/api/system/status`, { cache: "no-store" });
        if (!res.ok || !active) return;
        const data = (await res.json()) as ServerStatus;
        if (active && typeof data?.is_closed === "boolean") {
          writeCachedServerStatus(data);
          setStatus(data);
        }
      } catch {
        // Ignore transient network errors
      }
    };
    void run();
    const interval = window.setInterval(() => {
      void run();
    }, 15_000);
    const onFocus = () => void run();
    const onCustom = (e: Event) => {
      const detail = (e as CustomEvent<ServerStatus>).detail;
      if (detail && typeof detail.is_closed === "boolean") {
        writeCachedServerStatus(detail);
        setStatus(detail);
      }
    };
    window.addEventListener("focus", onFocus);
    window.addEventListener(SERVER_STATUS_EVENT, onCustom);
    return () => {
      active = false;
      window.clearInterval(interval);
      window.removeEventListener("focus", onFocus);
      window.removeEventListener(SERVER_STATUS_EVENT, onCustom);
    };
  }, []);

  if (!status?.is_closed) return null;

  const isAdmin = (authUser?.role || "").toUpperCase() === "ADMIN";
  const isLandingRoute = path === "/" || path === "/landing";
  const isAuthRoute = path === "/auth" || path.startsWith("/auth/");
  const isAdminRoute = path === "/admin" || path.startsWith("/admin/");

  if (isAdmin) {
    if (isAdminRoute) return null;
    return (
      <div className="srv-admin-pill" role="status" aria-live="polite">
        <span className="srv-maint-dot" aria-hidden="true" />
        <span>
          <strong>Server đang đóng</strong> với người dùng thường
        </span>
        <button
          type="button"
          className="srv-admin-pill-btn"
          onClick={() => router.push("/admin" as Href)}
        >
          Mở lại server
        </button>
      </div>
    );
  }

  // Keep Landing (/) and Login (/auth) accessible even when server is closed:
  // - Opening Studio / Piano / Profile or logging in as a regular USER triggers the maintenance screen.
  // - Logging in as ADMIN proceeds straight to /admin normally.
  if (isLandingRoute || isAuthRoute) return null;

  return (
    <div className="srv-maint-overlay" role="dialog" aria-modal="true" aria-labelledby="srv-maint-heading">
      <section className="srv-maint-card">
        <img src="/images/Logo_HA.png" alt="Harmony Auralis" className="srv-maint-logo" />
        <span className="srv-maint-pill">
          <span className="srv-maint-dot" aria-hidden="true" />
          Đang tạm đóng bảo trì
        </span>
        <h1 id="srv-maint-heading">Harmony Auralis đang tạm đóng</h1>
        <p className="srv-maint-msg">
          {status.message || "Hệ thống Harmony Auralis đang tạm đóng để bảo trì và nâng cấp. Vui lòng quay lại sau!"}
        </p>

        {status.estimated_reopen ? (
          <div className="srv-maint-eta">
            <span>Dự kiến mở lại:</span>
            <strong>{status.estimated_reopen}</strong>
          </div>
        ) : null}

        <div className="srv-maint-actions">
          <button
            type="button"
            className="srv-maint-btn primary"
            disabled={checking}
            onClick={() => void handleManualCheck()}
          >
            {checking ? "Đang kiểm tra..." : "↻ Kiểm tra lại trạng thái"}
          </button>
          <button
            type="button"
            className="srv-maint-btn"
            onClick={() => router.push("/" as Href)}
          >
            ← Về trang chủ
          </button>
        </div>
      </section>
    </div>
  );
}

