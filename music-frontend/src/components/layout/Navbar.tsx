import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { clearAuthSession, loadAuthSession, subscribeAuthSession, type AuthUserSession } from "@/features/auth/api";
import { api, type ProjectSummary } from "@/features/user/studio/api";
import { playNavbarFeedback } from "./navbar-feedback";

type WorkspaceNavbarProps = {
  path: string;
  navigate: (to: string) => void;
  collapsed: boolean;
  onToggle: () => void;
  onAuth: () => void;
  projects?: ProjectSummary[];
};

function PianoMark() {
  return <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true"><rect x="2" y="3" width="20" height="18" rx="2" /><path d="M7 3v18M12 3v18M17 3v18M5.5 3v9h3V3m2 0v9h3V3m2 0v9h3V3" /></svg>;
}

function SongscriptionMark() {
  return <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><rect x="4" y="3" width="16" height="18" rx="2" /><path d="M8 8h8M8 12h5M8 16h4M16.5 11.5v5" /><circle cx="15.1" cy="16.8" r="1.5" fill="currentColor" stroke="none" /></svg>;
}

function ExploreMark() {
  return <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9" /><polygon points="16.24 7.76 14.12 14.12 7.76 16.24 9.88 9.88 16.24 7.76" /></svg>;
}

function ComposeMark() {
  return <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M12 3l1.8 4.4L18 9.2l-4.2 1.8L12 15.4l-1.8-4.4L6 9.2l4.2-1.8L12 3z" /><path d="M18.5 14.5l.9 2.1 2.1.9-2.1.9-.9 2.1-.9-2.1-2.1-.9 2.1-.9.9-2.1z" /></svg>;
}

function OverviewMark() {
  return <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><rect x="3" y="3" width="7" height="8" rx="1.5" /><rect x="14" y="3" width="7" height="5" rx="1.5" /><rect x="14" y="12" width="7" height="9" rx="1.5" /><rect x="3" y="15" width="7" height="6" rx="1.5" /></svg>;
}

function UsersMark() {
  return <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><circle cx="9" cy="8" r="3.5" /><path d="M3 19c0-3 2.7-5 6-5s6 2 6 5" /><path d="M16 5.5a3 3 0 0 1 0 5.5" /><path d="M18.5 14.3c1.6.7 2.5 2 2.5 4.2" /></svg>;
}

function JobsMark() {
  return <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><rect x="4" y="5" width="16" height="14" rx="2" /><path d="M8 10h8M8 14h5" /></svg>;
}

function ContentMark() {
  return <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M4 6a2 2 0 0 1 2-2h4l2 2h6a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6z" /></svg>;
}

function LogoutMark() {
  return <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" /><polyline points="16 17 21 12 16 7" /><line x1="21" y1="12" x2="9" y2="12" /></svg>;
}

export default function Navbar({ path, navigate, collapsed, onToggle, onAuth, projects }: WorkspaceNavbarProps) {
  const projectList = Array.isArray(projects) ? projects : [];
  const isStudioHome = path === "/studio" || path === "/new";
  const isProject = path === "/projects" || path.startsWith("/p/");
  const isSongscription = path === "/songscription" || path.startsWith("/songscription/");
  const isExplore = path === "/explore" || path.startsWith("/explore/");
  const isCompose = path === "/compose" || path.startsWith("/compose/");
  const isProfileRoute = path === "/profile" || path.startsWith("/profile/") || path === "/admin/account";
  const [authUser, setAuthUser] = useState<AuthUserSession | null>(() => loadAuthSession());
  const [drawerPath, setDrawerPath] = useState<string | null>(null);
  const mobileOpen = drawerPath === path;
  const closeMobile = () => setDrawerPath(null);
  const toggleMobile = () => setDrawerPath(prev => (prev === path ? null : path));

  useEffect(() => {
    return subscribeAuthSession(() => setAuthUser(loadAuthSession()));
  }, []);

  useEffect(() => {
    if (!mobileOpen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setDrawerPath(null);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [mobileOpen]);

  const usageQuery = useQuery({
    queryKey: ["usage-me", authUser?.user_id ?? "guest"],
    queryFn: api.myUsage,
    staleTime: 15_000,
    retry: false,
  });

  const configQuery = useQuery({
    queryKey: ["config"],
    queryFn: api.config,
    staleTime: 30_000,
    retry: false,
  });
  const commercialSafe = Boolean(configQuery.data?.commercial_safe_mode);
  const complianceLabel = configQuery.data?.compliance?.mode_label;

  const isAdmin =
    (authUser?.role || usageQuery.data?.user?.role || "").toUpperCase() === "ADMIN";

  const handleProfileClick = () => {
    closeMobile();
    if (!authUser) {
      onAuth();
      return;
    }
    navigate(isAdmin ? "/admin/account" : "/profile");
  };

  const handleLogout = () => {
    closeMobile();
    clearAuthSession();
    setAuthUser(null);
    if (typeof window !== "undefined") {
      window.location.replace("/");
      return;
    }
    navigate("/");
  };

  const avatarChar = authUser?.email ? authUser.email.trim()[0].toUpperCase() : "A";
  const creditsBalance = usageQuery.data?.wallet?.credits_balance;
  const planName = usageQuery.data?.wallet?.plan;

  const isAdminOverview = path === "/admin" || path === "/admin/";
  const isAdminUsers = path === "/admin/users";
  const isAdminJobs = path === "/admin/jobs";
  const isAdminContent = path === "/admin/content";

  const mobileSectionTitle = isAdmin
    ? isAdminUsers
      ? "Người dùng"
      : isAdminJobs
        ? "Tác vụ GPU"
        : isAdminContent
          ? "Nội dung & Chia sẻ"
          : path === "/admin/account"
            ? "Tài khoản"
            : "Quản trị"
    : isStudioHome
      ? "Tạo bản nhạc mới"
      : path === "/piano"
        ? "Đàn Piano 88 phím"
        : isSongscription
          ? "Songscription"
          : isExplore
            ? "Khám phá"
            : isCompose
              ? "Viết nhạc"
              : path === "/projects"
              ? "Dự án"
              : path.startsWith("/p/")
                ? "Phòng thu"
                : isProfileRoute
                  ? "Hồ sơ & Cài đặt"
                  : "Harmony Auralis";

  return (
    <>
      <header className={`studio-mobile-bar ${mobileOpen ? "is-open" : ""}`}>
        <div className="studio-mobile-bar-center">
          <button
            type="button"
            className="studio-mobile-brand-btn"
            onClick={() => {
              closeMobile();
              if (isAdmin) {
                navigate("/admin");
              } else {
                navigate("/");
              }
            }}
            aria-label="Harmony Auralis"
          >
            <img src="/images/harmony-auralis-logo.png" alt="Harmony Auralis" />
          </button>
          <span className="studio-mobile-bar-sep" aria-hidden="true">/</span>
          <span className="studio-mobile-bar-title">{mobileSectionTitle}</span>
        </div>

        <div className="studio-mobile-bar-actions">
          <button
            type="button"
            className={`studio-mobile-account-btn ${isProfileRoute ? "active" : ""}`}
            onClick={handleProfileClick}
            aria-label={authUser ? "Mở hồ sơ tài khoản" : "Đăng nhập"}
          >
            <span className="studio-mobile-avatar">{avatarChar}</span>
            {authUser ? (
              !isAdmin && creditsBalance != null ? (
                <span className="studio-mobile-credit">{creditsBalance} cr</span>
              ) : null
            ) : (
              <span className="studio-mobile-login-label">Đăng nhập</span>
            )}
          </button>

          <button
            type="button"
            className={`studio-mobile-menu-btn ${mobileOpen ? "is-open" : ""}`}
            onClick={toggleMobile}
            aria-label={mobileOpen ? "Đóng menu điều hướng" : "Mở menu điều hướng"}
            aria-expanded={mobileOpen}
          >
            <span className="studio-hamburger" aria-hidden="true">
              <i />
              <i />
              <i />
            </span>
          </button>
        </div>
      </header>

      {mobileOpen && (
        <div
          className="studio-mobile-backdrop"
          aria-hidden="true"
          onClick={closeMobile}
        />
      )}

      <aside className={`studio-sidebar ${mobileOpen ? "mobile-open" : ""}`} onClickCapture={playNavbarFeedback}>
        <div className="studio-brand">
          <img
            src="/images/harmony-auralis-logo.png"
            alt="Harmony Auralis"
            style={{ cursor: "pointer" }}
            title={isAdmin ? "Tổng quan quản trị" : "Về trang chủ Harmony Auralis"}
            onClick={() => {
              closeMobile();
              navigate(isAdmin ? "/admin" : "/");
            }}
          />
          <button
            type="button"
            className="studio-collapse-btn"
            onClick={onToggle}
            aria-label={collapsed ? "Mở thanh bên" : "Thu gọn thanh bên"}
            aria-expanded={!collapsed}
          >
            ◫
          </button>
          <button
            type="button"
            className="studio-drawer-close"
            onClick={closeMobile}
            aria-label="Đóng menu điều hướng"
          >
            ✕
          </button>
        </div>

        {isAdmin ? (
          <>
            {!collapsed && <div className="studio-section-label">QUẢN TRỊ HỆ THỐNG</div>}
            <nav className="studio-navigation" aria-label="Quản trị hệ thống">
              <button
                className={isAdminOverview ? "active" : ""}
                aria-current={isAdminOverview ? "page" : undefined}
                onClick={() => { closeMobile(); navigate("/admin"); }}
              >
                <b><OverviewMark /></b>
                <span>Tổng quan</span>
              </button>
              <button
                className={isAdminUsers ? "active" : ""}
                aria-current={isAdminUsers ? "page" : undefined}
                onClick={() => { closeMobile(); navigate("/admin/users"); }}
              >
                <b><UsersMark /></b>
                <span>Người dùng</span>
              </button>
              <button
                className={isAdminJobs ? "active" : ""}
                aria-current={isAdminJobs ? "page" : undefined}
                onClick={() => { closeMobile(); navigate("/admin/jobs"); }}
              >
                <b><JobsMark /></b>
                <span>Tác vụ GPU</span>
              </button>
              <button
                className={isAdminContent ? "active" : ""}
                aria-current={isAdminContent ? "page" : undefined}
                onClick={() => { closeMobile(); navigate("/admin/content"); }}
              >
                <b><ContentMark /></b>
                <span>Nội dung &amp; Chia sẻ</span>
              </button>
            </nav>
          </>
        ) : (
          <>
            <nav className="studio-navigation" aria-label="Không gian âm nhạc">
              <button className={isStudioHome ? "active" : ""} aria-current={isStudioHome ? "page" : undefined} onClick={() => { closeMobile(); navigate("/studio"); }}><b>＋</b><span>Tạo bản nhạc mới</span></button>
              <button className={path === "/piano" ? "active" : ""} aria-current={path === "/piano" ? "page" : undefined} onClick={() => { closeMobile(); navigate("/piano"); }}><b><PianoMark /></b><span>Piano</span></button>
              <button className={isSongscription ? "active" : ""} aria-current={isSongscription ? "page" : undefined} onClick={() => { closeMobile(); navigate("/songscription"); }}><b><SongscriptionMark /></b><span>Songscription</span></button>
              <button className={isCompose ? "active" : ""} aria-current={isCompose ? "page" : undefined} onClick={() => { closeMobile(); navigate("/compose"); }}><b><ComposeMark /></b><span>Viết nhạc</span></button>
              <button className={isExplore ? "active" : ""} aria-current={isExplore ? "page" : undefined} onClick={() => { closeMobile(); navigate("/explore"); }}><b><ExploreMark /></b><span>Khám phá</span></button>
              <div className="studio-nav-divider" />
              <button className={isProject ? "active" : ""} aria-current={isProject ? "page" : undefined} onClick={() => { closeMobile(); navigate("/projects"); }}><b>♫</b><span>Dự án</span><em>{projectList.length}</em></button>
            </nav>
            <div className="studio-recent">
              <div className="studio-section-label">DỰ ÁN GẦN ĐÂY</div>
              {projectList.slice(0, 5).map(project => <button key={project.id} onClick={() => { closeMobile(); navigate(`/p/${encodeURIComponent(project.id)}`); }} title={project.title}><i>♫</i><span>{project.title}</span></button>)}
              {!projectList.length && <p>Bản nhạc của bạn sẽ xuất hiện ở đây.</p>}
            </div>
          </>
        )}

        <div className="studio-sidebar-bottom">
          {!collapsed && !isAdmin && (
            <button
              type="button"
              className="studio-landing-link"
              onClick={() => { closeMobile(); navigate("/"); }}
              title="Về trang chủ giới thiệu dịch vụ Harmony Auralis"
            >
              <span>Trang giới thiệu</span>
              <span aria-hidden="true">↗</span>
            </button>
          )}
          {!collapsed && configQuery.data && (
            <div
              className={`studio-compliance-pill ${commercialSafe ? "is-commercial" : "is-research"}`}
              title={
                complianceLabel ||
                (commercialSafe
                  ? "Commercial-Safe: chỉ dùng mã nguồn & trọng số hợp pháp thương mại"
                  : "Research Prototype: bao gồm trọng số nghiên cứu CC BY-NC 4.0")
              }
            >
              <span className="studio-compliance-dot" aria-hidden="true" />
              <span>{commercialSafe ? "Chế độ Thương mại" : "Bản thử nghiệm"}</span>
            </div>
          )}
          <button
            className={`studio-profile ${isProfileRoute ? "active" : ""}`}
            aria-current={isProfileRoute ? "page" : undefined}
            onClick={handleProfileClick}
            title={
              authUser
                ? isAdmin
                  ? `${authUser.email} · Tài khoản Quản trị & Cài đặt`
                  : `${authUser.email} · Hồ sơ, Credit & Cài đặt`
                : "Đăng nhập / Đăng ký"
            }
          >
            <span className="studio-avatar">{avatarChar}</span>
            <span>
              {authUser ? authUser.email.split("@")[0] : "Đăng nhập"}
              <small>
                {authUser
                  ? isAdmin
                    ? "Quản trị viên"
                    : creditsBalance != null
                      ? `${creditsBalance} credit`
                      : (planName || "Hồ sơ & Cài đặt")
                  : "Tạo tài khoản miễn phí"}
              </small>
            </span>
            <b>{authUser ? "⚙" : "⌄"}</b>
          </button>
          {authUser && (
            <button
              type="button"
              className="studio-logout-btn"
              onClick={handleLogout}
              title="Đăng xuất khỏi tài khoản hiện tại"
              aria-label="Đăng xuất"
            >
              <LogoutMark />
              <span>Đăng xuất</span>
            </button>
          )}
        </div>
      </aside>
    </>
  );
}
