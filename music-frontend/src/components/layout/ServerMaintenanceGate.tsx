import { useRouter, type Href } from "expo-router";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  clearAuthSession,
  loadAuthSession,
  subscribeAuthSession,
  type AuthUserSession,
} from "@/features/auth/api";
import type { ServerStatus } from "@/features/studio/api";
import { getApiBase } from "@/components/dom/StudioRouteScreen";
import "./server-maintenance.css";

export const SERVER_STATUS_EVENT = "harmony:server-status-changed";
const SERVER_STATUS_CACHE_KEY = "harmony_auralis_server_status_cache";
const MAINTENANCE_VIDEO_SRC = "/audio/Vid%20Ha.mp4";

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

function formatCheckTime(date: Date): string {
  const hh = String(date.getHours()).padStart(2, "0");
  const mm = String(date.getMinutes()).padStart(2, "0");
  return `${hh}:${mm}`;
}

export function ServerMaintenanceGate({ path }: { path: string }) {
  const router = useRouter();
  const [status, setStatus] = useState<ServerStatus | null>(() => readCachedServerStatus());
  const [checking, setChecking] = useState(false);
  const [lastCheckNote, setLastCheckNote] = useState<string | null>(null);
  const [authUser, setAuthUser] = useState<AuthUserSession | null>(() => loadAuthSession());
  const [videoMuted, setVideoMuted] = useState(true);
  const [videoFailed, setVideoFailed] = useState(false);
  const videoRef = useRef<HTMLVideoElement | null>(null);

  useEffect(() => {
    return subscribeAuthSession(() => {
      setAuthUser(loadAuthSession());
    });
  }, []);

  const pollStatus = useCallback(async (): Promise<ServerStatus | null> => {
    try {
      const base = getApiBase().replace(/\/$/, "");
      const res = await fetch(`${base}/api/system/status`, { cache: "no-store" });
      if (!res.ok) return null;
      const data = (await res.json()) as ServerStatus;
      if (typeof data?.is_closed === "boolean") {
        writeCachedServerStatus(data);
        setStatus(data);
        return data;
      }
    } catch {
      // Network unreachable handled by individual screens
    }
    return null;
  }, []);

  const handleManualCheck = async () => {
    setChecking(true);
    try {
      const latest = await pollStatus();
      if (latest?.is_closed) {
        setLastCheckNote(`Đã kiểm tra lúc ${formatCheckTime(new Date())} — Hệ thống vẫn đang tạm đóng.`);
      } else if (!latest) {
        setLastCheckNote("Không thể kiểm tra lúc này. Vui lòng thử lại sau giây lát.");
      } else {
        setLastCheckNote(null);
      }
    } finally {
      setChecking(false);
    }
  };

  const handleLogout = () => {
    clearAuthSession();
    setAuthUser(null);
    if (typeof window !== "undefined") {
      window.location.replace("/");
      return;
    }
    router.replace("/" as Href);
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

  const isAdmin = (authUser?.role || "").toUpperCase() === "ADMIN";
  const isLandingRoute = path === "/" || path === "/landing";
  const isAuthRoute = path === "/auth" || path.startsWith("/auth/");
  const isAdminRoute = path === "/admin" || path.startsWith("/admin/");
  const showOverlay = Boolean(status?.is_closed) && !isAdmin && !isLandingRoute && !isAuthRoute;

  useEffect(() => {
    if (!showOverlay || typeof document === "undefined") return;
    const prevTitle = document.title;
    document.title = "Đang tạm đóng bảo trì - Harmony Auralis";
    return () => {
      if (document.title === "Đang tạm đóng bảo trì - Harmony Auralis") {
        document.title = prevTitle;
      }
    };
  }, [showOverlay]);

  useEffect(() => {
    if (!showOverlay || videoFailed) return;
    const el = videoRef.current;
    if (!el) return;
    el.muted = videoMuted;
    const playPromise = el.play();
    if (playPromise && typeof playPromise.catch === "function") {
      playPromise.catch(() => {
        // Autoplay with audio may be blocked before gesture; keep muted fallback safe
      });
    }
  }, [showOverlay, videoMuted, videoFailed]);

  if (!status?.is_closed) return null;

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
  if (!showOverlay) return null;

  const userEmail = authUser?.email?.trim() || "";
  const userInitial = (userEmail[0] || "U").toUpperCase();

  return (
    <div className="srv-maint-overlay" role="dialog" aria-modal="true" aria-labelledby="srv-maint-heading">
      <div className="srv-maint-ambient" aria-hidden="true">
        <div className="srv-maint-glow" />
        <svg className="srv-maint-staff" viewBox="0 0 1440 280" fill="none" stroke="currentColor" strokeWidth="1.05">
          <path d="M0 78 Q 360 28, 720 78 T 1440 78" />
          <path d="M0 100 Q 360 50, 720 100 T 1440 100" />
          <path d="M0 122 Q 360 72, 720 122 T 1440 122" />
          <path d="M0 144 Q 360 94, 720 144 T 1440 144" />
          <path d="M0 166 Q 360 116, 720 166 T 1440 166" />
        </svg>
      </div>

      <article className="srv-maint-stage">
        {/* Left Editorial Motion Stage showcasing Vid Ha.mp4 */}
        <div className="srv-maint-media">
          <div className="srv-maint-media-bar">
            <span className="srv-maint-brand-tag">HARMONY AURALIS</span>
            <span className="srv-maint-eq-label">
              <span className="srv-maint-eq" aria-hidden="true">
                <i />
                <i />
                <i />
              </span>
              BẢO TRÌ HỆ THỐNG
            </span>
          </div>

          <div className="srv-maint-video-wrap">
            {videoFailed ? (
              <div className="srv-maint-fallback">
                <img src="/images/Logo_HA.png" alt="Harmony Auralis" className="srv-maint-logo" />
              </div>
            ) : (
              <div className="srv-maint-video-frame">
                <video
                  ref={videoRef}
                  className="srv-maint-video"
                  src={MAINTENANCE_VIDEO_SRC}
                  poster="/images/Logo_HA.png"
                  autoPlay
                  loop
                  muted={videoMuted}
                  playsInline
                  preload="auto"
                  aria-label="Hoạt họa biểu trưng Harmony Auralis"
                  onError={() => setVideoFailed(true)}
                />
              </div>
            )}
          </div>

          <div className="srv-maint-media-foot">
            <span className="srv-maint-media-caption">Phòng thu Piano &amp; Chuyển soạn Bản nhạc</span>
            {!videoFailed ? (
              <button
                type="button"
                className="srv-maint-sound-btn"
                onClick={() => setVideoMuted((prev) => !prev)}
                aria-label={videoMuted ? "Bật âm thanh video" : "Tắt âm thanh video"}
                aria-pressed={!videoMuted}
              >
                {videoMuted ? (
                  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                    <path d="M11 5L6 9H2v6h4l5 4V5z" />
                    <line x1="22" y1="9" x2="16" y2="15" />
                    <line x1="16" y1="9" x2="22" y2="15" />
                  </svg>
                ) : (
                  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                    <path d="M11 5L6 9H2v6h4l5 4V5z" />
                    <path d="M15.54 8.46a5 5 0 0 1 0 7.07" />
                    <path d="M19.07 4.93a10 10 0 0 1 0 14.14" />
                  </svg>
                )}
                <span>{videoMuted ? "Bật tiếng" : "Tắt tiếng"}</span>
              </button>
            ) : null}
          </div>
        </div>

        {/* Right Editorial Notice, Signed-in Account Status & Actions */}
        <section className="srv-maint-content">
          <div className="srv-maint-badge">
            <span className="srv-maint-dot" aria-hidden="true" />
            <span>Đang tạm đóng bảo trì</span>
          </div>

          <div className="srv-maint-copy">
            <h1 id="srv-maint-heading">
              Harmony Auralis <em>đang tạm đóng</em>
            </h1>
            <p className="srv-maint-msg">
              {status.message ||
                "Hệ thống Harmony Auralis đang tạm đóng để bảo trì và nâng cấp. Vui lòng quay lại sau!"}
            </p>
          </div>

          {status.estimated_reopen ? (
            <div className="srv-maint-eta">
              <span className="srv-maint-eta-label">Dự kiến mở lại</span>
              <strong>{status.estimated_reopen}</strong>
            </div>
          ) : null}

          {authUser ? (
            <div className="srv-maint-account" role="status">
              <div className="srv-maint-account-head">
                <span className="srv-maint-avatar" aria-hidden="true">
                  {userInitial}
                </span>
                <div className="srv-maint-account-meta">
                  <span className="srv-maint-account-email">{userEmail}</span>
                  <span className="srv-maint-account-role">Đang đăng nhập · Tài khoản thành viên</span>
                </div>
              </div>
              <p className="srv-maint-account-note">
                Quyền truy cập Studio và Hồ sơ tạm ngưng trong lúc máy chủ bảo trì. Toàn bộ bản nhạc và dữ liệu của bạn vẫn được giữ an toàn — bạn có thể quay lại sau hoặc đăng xuất tại đây.
              </p>
            </div>
          ) : null}

          <div className="srv-maint-actions">
            <button
              type="button"
              className="srv-maint-btn primary"
              disabled={checking}
              onClick={() => void handleManualCheck()}
            >
              <svg
                width="15"
                height="15"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
                className={checking ? "srv-maint-spin" : undefined}
                aria-hidden="true"
              >
                <path d="M21 12a9 9 0 1 1-2.64-6.36" />
                <polyline points="21 3 21 9 15 9" />
              </svg>
              <span>{checking ? "Đang kiểm tra..." : "Kiểm tra lại trạng thái"}</span>
            </button>

            <button
              type="button"
              className="srv-maint-btn"
              onClick={() => router.push("/" as Href)}
            >
              <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <line x1="19" y1="12" x2="5" y2="12" />
                <polyline points="12 19 5 12 12 5" />
              </svg>
              <span>Về trang chủ</span>
            </button>

            {authUser ? (
              <button
                type="button"
                className="srv-maint-btn danger"
                onClick={handleLogout}
              >
                <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                  <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" />
                  <polyline points="16 17 21 12 16 7" />
                  <line x1="21" y1="12" x2="9" y2="12" />
                </svg>
                <span>Đăng xuất</span>
              </button>
            ) : null}
          </div>

          <div className="srv-maint-foot" aria-live="polite">
            {lastCheckNote ? (
              <span className="srv-maint-check-note">{lastCheckNote}</span>
            ) : (
              <span>Tự động kiểm tra trạng thái mỗi 15 giây · Hệ thống sẽ tự mở lại khi hoàn tất.</span>
            )}
          </div>
        </section>
      </article>
    </div>
  );
}
