import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useGlobalSearchParams } from "expo-router";
import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";

import {
  formatDateOnly,
  formatDuration as formatDurationBase,
  formatHandLabel,
  getPlanMeta,
} from "@/components/common";
import { EyeIcon } from "@/components/ui/EyeIcon";
import { PasswordStrength, validateStrongPassword } from "@/components/ui/PasswordStrength";
import { ToggleSwitch } from "@/components/ui/ToggleSwitch";
import {
  clearAuthSession,
  loadAuthSession,
  saveAuthSession,
  subscribeAuthSession,
  type AuthUserSession,
} from "@/features/auth/api";
import { api, type HandSize, type ProjectSummary } from "@/features/user/studio/api";
import { profileApi } from "../api";
import { ProfileBillingSection } from "../components/ProfileBillingSection";
import {
  resetUserPreferences,
  useUserPreferences,
  type CoachDefaultMode,
  type CoachDefaultSpeed,
  type LyricsDefaultLang,
} from "../preferences";
import "../styles/profile.css";

type ProfileView = "account" | "billing";

type MidiProbeState = {
  supported: boolean;
  status: "idle" | "ready" | "denied" | "unsupported";
  devices: string[];
};

const formatDuration = (sec: number) => formatDurationBase(sec, { compact: true });

const HAND_OPTIONS: { id: HandSize; label: string }[] = [
  { id: "small", label: "Nhỏ" },
  { id: "medium", label: "Vừa" },
  { id: "large", label: "Lớn" },
];

const COACH_MODE_OPTIONS: { id: CoachDefaultMode; label: string }[] = [
  { id: "wait", label: "Chờ đúng phím" },
  { id: "flow", label: "Giữ nhịp" },
];

const COACH_SPEED_OPTIONS: { value: CoachDefaultSpeed; label: string }[] = [
  { value: 0.75, label: "75%" },
  { value: 0.85, label: "85%" },
  { value: 1, label: "100%" },
];

const LYRICS_LANG_OPTIONS: { id: LyricsDefaultLang; label: string }[] = [
  { id: "auto", label: "Tự động nhận diện" },
  { id: "vi", label: "Tiếng Việt" },
  { id: "en", label: "English" },
  { id: "ja", label: "日本語 (Tiếng Nhật)" },
  { id: "ko", label: "한국어 (Tiếng Hàn)" },
];

function playTestPianoTone(): void {
  if (typeof window === "undefined") return;
  const AudioCtx =
    window.AudioContext || (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
  if (!AudioCtx) return;
  try {
    const ctx = new AudioCtx();
    const now = ctx.currentTime;
    const master = ctx.createGain();
    master.gain.setValueAtTime(0.001, now);
    master.gain.exponentialRampToValueAtTime(0.22, now + 0.015);
    master.gain.exponentialRampToValueAtTime(0.0008, now + 0.85);
    master.connect(ctx.destination);

    const osc1 = ctx.createOscillator();
    osc1.type = "triangle";
    osc1.frequency.setValueAtTime(261.63, now);
    osc1.connect(master);

    const osc2 = ctx.createOscillator();
    const g2 = ctx.createGain();
    osc2.type = "sine";
    osc2.frequency.setValueAtTime(523.25, now);
    g2.gain.setValueAtTime(0.28, now);
    osc2.connect(g2);
    g2.connect(master);

    osc1.start(now);
    osc2.start(now);
    osc1.stop(now + 0.9);
    osc2.stop(now + 0.9);
    window.setTimeout(() => void ctx.close(), 1000);
  } catch {
    // ignore autoplay restriction
  }
}

function readInitialProfileParams(): {
  isBilling: boolean;
  sku: string | null;
  payosAction: string | null;
  payosOrderCode: number | null;
} {
  if (typeof window === "undefined") {
    return { isBilling: false, sku: null, payosAction: null, payosOrderCode: null };
  }
  try {
    const qs = new URLSearchParams(window.location.search);
    const rawTab = qs.get("tab");
    const sku = qs.get("sku")?.trim() || null;
    const payosAction = qs.get("payos")?.trim() || null;
    const rawCode = qs.get("orderCode")?.trim() || "";
    const parsedCode = rawCode && /^\d+$/.test(rawCode) ? Number(rawCode) : null;
    const isBilling = rawTab === "billing" || Boolean(sku) || Boolean(parsedCode);
    return { isBilling, sku, payosAction, payosOrderCode: parsedCode };
  } catch {
    return { isBilling: false, sku: null, payosAction: null, payosOrderCode: null };
  }
}

export function ProfilePage({
  navigate,
  onAuth,
  projects = [],
  isAdminMode = false,
}: {
  navigate: (to: string) => void;
  onAuth: () => void;
  projects?: ProjectSummary[];
  isAdminMode?: boolean;
}) {
  const qc = useQueryClient();
  const searchParams = useGlobalSearchParams<{
    tab?: string | string[];
    sku?: string | string[];
    payos?: string | string[];
    orderCode?: string | string[];
  }>();
  const [prefs, updatePrefs] = useUserPreferences();
  const [authUser, setAuthUser] = useState<AuthUserSession | null>(() => loadAuthSession());
  const initialParams = useMemo(() => readInitialProfileParams(), []);
  const [dismissedSku, setDismissedSku] = useState<string | null>(null);
  const [dismissedPayosCode, setDismissedPayosCode] = useState<number | null>(null);

  const rawParamTab = Array.isArray(searchParams.tab) ? searchParams.tab[0] : searchParams.tab;
  const rawParamSku = Array.isArray(searchParams.sku) ? searchParams.sku[0] : searchParams.sku;
  const rawParamPayos = Array.isArray(searchParams.payos) ? searchParams.payos[0] : searchParams.payos;
  const rawParamOrderCode = Array.isArray(searchParams.orderCode) ? searchParams.orderCode[0] : searchParams.orderCode;

  const activeSkuCandidate = (rawParamSku?.trim() || initialParams.sku) ?? null;
  const initialSku = activeSkuCandidate && activeSkuCandidate !== dismissedSku ? activeSkuCandidate : null;

  const parsedOrderCode =
    rawParamOrderCode?.trim() && /^\d+$/.test(rawParamOrderCode.trim())
      ? Number(rawParamOrderCode.trim())
      : initialParams.payosOrderCode;
  const payosReturn =
    parsedOrderCode && parsedOrderCode !== dismissedPayosCode
      ? { action: rawParamPayos?.trim() || initialParams.payosAction, orderCode: parsedOrderCode }
      : { action: null, orderCode: null };

  const view: ProfileView =
    !isAdminMode && (rawParamTab === "billing" || Boolean(initialSku) || Boolean(payosReturn.orderCode))
      ? "billing"
      : "account";

  const goView = useCallback(
    (next: ProfileView, sku?: string) => {
      if (isAdminMode) {
        navigate("/admin/account");
        return;
      }
      if (next === "billing") {
        navigate(sku ? `/profile?tab=billing&sku=${encodeURIComponent(sku)}` : "/profile?tab=billing");
      } else {
        navigate("/profile");
      }
    },
    [isAdminMode, navigate],
  );

  // Collapsible details & password modal
  const [pwModalOpen, setPwModalOpen] = useState(false);
  const [sharesExpanded, setSharesExpanded] = useState(false);
  const [practiceExpanded, setPracticeExpanded] = useState(false);

  // Change password state
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [showCurrent, setShowCurrent] = useState(false);
  const [showNew, setShowNew] = useState(false);
  const [showConfirm, setShowConfirm] = useState(false);
  const [pwBusy, setPwBusy] = useState(false);
  const [pwError, setPwError] = useState("");

  // Transient notice
  const [notice, setNotice] = useState("");
  const [revokingToken, setRevokingToken] = useState<string | null>(null);

  // Web MIDI probe state
  const [midiProbe, setMidiProbe] = useState<MidiProbeState>(() => ({
    supported: typeof navigator !== "undefined" && typeof navigator.requestMIDIAccess === "function",
    status:
      typeof navigator !== "undefined" && typeof navigator.requestMIDIAccess === "function"
        ? "idle"
        : "unsupported",
    devices: [],
  }));

  useEffect(() => {
    return subscribeAuthSession(() => setAuthUser(loadAuthSession()));
  }, []);

  useEffect(() => {
    if (!notice) return;
    const t = window.setTimeout(() => setNotice(""), 3600);
    return () => window.clearTimeout(t);
  }, [notice]);

  const meQuery = useQuery({
    queryKey: ["account-me", authUser?.user_id],
    queryFn: profileApi.getMe,
    enabled: Boolean(authUser),
    staleTime: 30_000,
    retry: false,
  });

  const usageQuery = useQuery({
    queryKey: ["usage-me", authUser?.user_id ?? "guest"],
    queryFn: api.myUsage,
    enabled: Boolean(authUser) && !isAdminMode,
    staleTime: 15_000,
    retry: false,
  });

  const practiceQuery = useQuery({
    queryKey: ["practice-sessions-me", authUser?.user_id],
    queryFn: () => api.practiceSessions(),
    enabled: Boolean(authUser) && !isAdminMode,
    staleTime: 20_000,
    retry: false,
  });

  const storageQuery = useQuery({
    queryKey: ["storage-me", authUser?.user_id],
    queryFn: api.myStorage,
    enabled: Boolean(authUser) && !isAdminMode,
    staleTime: 25_000,
    retry: false,
  });

  const sharesQuery = useQuery({
    queryKey: ["shares-me", authUser?.user_id],
    queryFn: api.myShares,
    enabled: Boolean(authUser) && !isAdminMode,
    staleTime: 15_000,
    retry: false,
  });

  const scanMidiDevices = useCallback(async () => {
    if (typeof navigator === "undefined" || typeof navigator.requestMIDIAccess !== "function") {
      setMidiProbe({ supported: false, status: "unsupported", devices: [] });
      setNotice("Trình duyệt hiện tại không hỗ trợ Web MIDI.");
      return;
    }
    try {
      const access = await navigator.requestMIDIAccess();
      const names: string[] = [];
      access.inputs.forEach(input => {
        if (input.name) names.push(input.name);
      });
      setMidiProbe({ supported: true, status: "ready", devices: names });
      setNotice(
        names.length > 0
          ? `Đã kết nối: ${names.join(", ")}`
          : "Chưa thấy đàn MIDI — hãy cắm dây USB rồi quét lại.",
      );
    } catch {
      setMidiProbe({ supported: true, status: "denied", devices: [] });
      setNotice("Trình duyệt đang chặn quyền Web MIDI.");
    }
  }, []);

  const handleLogout = () => {
    clearAuthSession();
    if (typeof window !== "undefined") {
      window.location.replace("/");
      return;
    }
    navigate("/");
  };

  const closePwModal = () => {
    if (pwBusy) return;
    setPwModalOpen(false);
    setPwError("");
    setCurrentPassword("");
    setNewPassword("");
    setConfirmPassword("");
  };

  const handleChangePassword = async (e: FormEvent) => {
    e.preventDefault();
    if (pwBusy) return;
    setPwError("");

    if (!currentPassword || !newPassword || !confirmPassword) {
      setPwError("Vui lòng nhập đầy đủ các ô mật khẩu.");
      return;
    }
    const pwProblem = validateStrongPassword(newPassword);
    if (pwProblem) {
      setPwError(pwProblem);
      return;
    }
    if (newPassword !== confirmPassword) {
      setPwError("Mật khẩu xác nhận không khớp.");
      return;
    }
    if (newPassword === currentPassword) {
      setPwError("Mật khẩu mới phải khác mật khẩu hiện tại.");
      return;
    }

    setPwBusy(true);
    try {
      const changed = await profileApi.changePassword(currentPassword, newPassword, confirmPassword);
      if (changed.access && changed.refresh) {
        saveAuthSession({
          user_id: changed.user_id,
          email: changed.email,
          role: changed.role ?? authUser?.role ?? "USER",
          access: changed.access,
          refresh: changed.refresh,
        });
      }
      setCurrentPassword("");
      setNewPassword("");
      setConfirmPassword("");
      setPwModalOpen(false);
      setNotice("Đã cập nhật mật khẩu mới thành công.");
      void meQuery.refetch();
    } catch (err) {
      setPwError(err instanceof Error ? err.message : "Không thể đổi mật khẩu lúc này.");
    } finally {
      setPwBusy(false);
    }
  };

  const handleCopyShare = async (token: string) => {
    const shareUrl =
      typeof window !== "undefined"
        ? `${window.location.origin}/piano?share=${encodeURIComponent(token)}`
        : `/piano?share=${encodeURIComponent(token)}`;
    try {
      await navigator.clipboard.writeText(shareUrl);
      setNotice("Đã sao chép liên kết chia sẻ.");
    } catch {
      setNotice(shareUrl);
    }
  };

  const handleRevokeShare = async (token: string, title: string) => {
    setRevokingToken(token);
    try {
      await api.revokeShare(token);
      await qc.invalidateQueries({ queryKey: ["shares-me"] });
      setNotice(`Đã thu hồi liên kết "${title}".`);
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Không thể thu hồi liên kết.");
    } finally {
      setRevokingToken(null);
    }
  };

  const handleExportAccountData = () => {
    const payload = {
      exported_at: new Date().toISOString(),
      account: {
        user_id: authUser?.user_id,
        email: meQuery.data?.email || authUser?.email,
        role: meQuery.data?.role_code || authUser?.role,
        verify_status: meQuery.data?.verify_status,
        created_at: meQuery.data?.create_time,
      },
      wallet: usageQuery.data?.wallet ?? null,
      storage: storageQuery.data ?? null,
      projects: projects.map(p => ({
        id: p.id,
        title: p.title,
        takes: p.takes,
        favorites: p.favorites,
        created: p.created,
      })),
      practice_summary: practiceQuery.data?.summary ?? null,
      recent_practice_sessions: practiceQuery.data?.sessions ?? [],
      shares: sharesQuery.data?.shares ?? [],
    };
    const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `harmony-auralis-account-${authUser?.user_id ?? "me"}.json`;
    a.click();
    URL.revokeObjectURL(url);
    setNotice("Đã tải tệp sao lưu JSON.");
  };

  const handlePrefChange = (patch: Partial<typeof prefs>, msg: string) => {
    updatePrefs(patch);
    setNotice(msg);
  };

  if (!authUser) {
    return (
      <div className="profile-page">
        <div className="profile-gate">
          <section className="profile-gate-card">
            <h2>Cài đặt tài khoản</h2>
            <p>
              Đăng nhập để xem gói dịch vụ, số dư credit, đổi mật khẩu và tùy chỉnh trải nghiệm luyện đàn Piano của bạn.
            </p>
            <div className="profile-gate-actions">
              <button type="button" className="profile-btn profile-btn-primary" onClick={onAuth}>
                Đăng nhập
              </button>
              <button type="button" className="profile-text-btn" onClick={() => navigate("/")}>
                Về trang chủ
              </button>
            </div>
          </section>
        </div>
      </div>
    );
  }

  const email = meQuery.data?.email || authUser.email;
  const roleCode = (meQuery.data?.role_code || authUser.role || "USER").toUpperCase();
  const isAdmin = roleCode === "ADMIN";
  const verifyStatus = meQuery.data?.verify_status;
  const joinedText = formatDateOnly(meQuery.data?.create_time);

  const wallet = usageQuery.data?.wallet;
  const planKey = (wallet?.plan || "free").toLowerCase();
  const planMeta = getPlanMeta(planKey);
  const balance = wallet?.credits_balance ?? 0;

  const storage = storageQuery.data;
  const storagePct = storage ? Math.min(100, Math.round((storage.total_mb / Math.max(1, storage.quota_mb)) * 100)) : 0;

  const practiceSummary = practiceQuery.data?.summary;
  const recentSessions = practiceQuery.data?.sessions ?? [];
  const myShares = sharesQuery.data?.shares ?? [];

  return (
    <div className="profile-page">
      <div className={`acct-shell ${view === "billing" ? "is-billing" : "is-centered"}`}>
        {/* Clean Minimal Page Title Bar */}
        <header className="acct-header">
          <div className="acct-header-left">
            {view === "billing" ? (
              <>
                <button
                  type="button"
                  className="acct-back-btn"
                  onClick={() => goView("account")}
                >
                  ← Quay lại Cài đặt tài khoản
                </button>
                <h1 className="acct-title">Gói dịch vụ &amp; Nạp Credit</h1>
              </>
            ) : (
              <h1 className="acct-title">
                {isAdminMode ? "Tài khoản quản trị" : "Cài đặt tài khoản"}
              </h1>
            )}
          </div>

          {notice && (
            <span className="profile-toast-inline" role="status">
              {notice}
            </span>
          )}
        </header>

        {/* Sub-view: Full Billing & PayOS Checkout */}
        {!isAdminMode && view === "billing" ? (
          <ProfileBillingSection
            currentPlan={planKey}
            planLoaded={Boolean(usageQuery.data?.wallet)}
            balance={balance}
            planExpiresAt={wallet?.plan_expires_at ?? null}
            entitlements={usageQuery.data?.entitlements}
            initialSku={initialSku}
            onClearInitialSku={() => setDismissedSku(activeSkuCandidate)}
            payosReturnAction={payosReturn.action}
            payosReturnOrderCode={payosReturn.orderCode}
            onClearPayosReturn={() => setDismissedPayosCode(parsedOrderCode)}
            onNotify={setNotice}
          />
        ) : (
          /* Main View: Calm 2-Column Account Settings */
          <div className="acct-sections">
            {/* 1. Plan & Credits */}
            {!isAdminMode && (
              <section className="acct-section">
                <div className="acct-section-info">
                  <h2>Gói dịch vụ &amp; Credit</h2>
                  <p>Quản lý gói đăng ký, số dư credit và lịch sử thanh toán của bạn.</p>
                </div>

                <div className="acct-card">
                  <div className="acct-row">
                    <div className="acct-row-copy">
                      <div className="acct-title-line">
                        <strong>{planMeta.label}</strong>
                        <span className="acct-badge">Gói hiện tại</span>
                      </div>
                      <p>
                        Còn <b>{wallet ? balance.toLocaleString("vi-VN") : "—"} credit</b> · {projects.length}&nbsp;dự&nbsp;án
                        {wallet?.plan_expires_at ? ` · Hết hạn ${formatDateOnly(wallet.plan_expires_at)}` : ""}
                      </p>
                    </div>
                    <button
                      type="button"
                      className="acct-btn"
                      onClick={() => goView("billing")}
                    >
                      <span className="acct-plan-action">Xem gói &amp; nạp credit</span>
                      <span className="acct-plan-action-short">Gói &amp; credit</span>
                    </button>
                  </div>

                  <div className="acct-row acct-row-highlight">
                    <div className="acct-row-copy">
                      {planKey === "free" ? (
                        <>
                          <strong>Nâng cấp Pro Studio hoặc Học viện</strong>
                          <p>Ưu tiên hàng đợi nhanh, tách lời không giới hạn và dung lượng lưu trữ lớn hơn.</p>
                        </>
                      ) : (
                        <>
                          <strong>Quyền lợi {planMeta.label} đang hoạt động</strong>
                          <p>Bạn có thể mua thêm credit không hết hạn, xem hóa đơn hoặc yêu cầu hoàn tiền.</p>
                        </>
                      )}
                    </div>
                    <button
                      type="button"
                      className="acct-btn acct-btn-primary"
                      onClick={() => goView("billing", planKey === "free" ? "pro_monthly" : undefined)}
                    >
                      {planKey === "free" ? "Nâng cấp Pro" : "Quản lý đơn hàng"}
                    </button>
                  </div>
                </div>
              </section>
            )}

            {/* 2. Account Information & Security */}
            <section className="acct-section">
              <div className="acct-section-info">
                <h2>Thông tin tài khoản</h2>
                <p>Email đăng nhập, bảo mật mật khẩu và trạng thái phiên hiện tại.</p>
              </div>

              <div className="acct-card">
                <div className="acct-row acct-row-kv">
                  <span className="acct-kv-label">Email</span>
                  <div className="acct-kv-val">
                    <strong>{email}</strong>
                    {verifyStatus === "VERIFIED" && (
                      <span className="acct-verified-pill">Đã xác thực</span>
                    )}
                  </div>
                </div>

                <div className="acct-row acct-row-kv">
                  <span className="acct-kv-label">Thành viên từ</span>
                  <div className="acct-kv-val">
                    <strong>{joinedText || "—"}</strong>
                    {isAdmin && <span className="acct-badge">Quản trị viên</span>}
                  </div>
                </div>

                <div className="acct-row">
                  <div className="acct-row-copy">
                    <strong>Mật khẩu</strong>
                    <p>
                      {isAdmin || isAdminMode
                        ? "Tài khoản quản trị đã khóa đổi mật khẩu trên web để chống chiếm quyền (dùng lệnh CLI manage_admin)."
                        : "Cập nhật mật khẩu định kỳ để giữ tài khoản luôn an toàn."}
                    </p>
                  </div>
                  {isAdmin || isAdminMode ? (
                    <span className="acct-verified-pill">Đã khóa bảo vệ</span>
                  ) : (
                    <button
                      type="button"
                      className="acct-btn"
                      onClick={() => {
                        setPwError("");
                        setPwModalOpen(true);
                      }}
                    >
                      Đổi mật khẩu
                    </button>
                  )}
                </div>

                <div className="acct-row">
                  <div className="acct-row-copy">
                    <strong>Đăng xuất thiết bị này</strong>
                    <p>Kết thúc phiên đăng nhập trên trình duyệt hiện tại và quay về trang chủ.</p>
                  </div>
                  <button
                    type="button"
                    className="acct-btn acct-btn-logout"
                    onClick={handleLogout}
                  >
                    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                      <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" />
                      <polyline points="16 17 21 12 16 7" />
                      <line x1="21" y1="12" x2="9" y2="12" />
                    </svg>
                    <span>Đăng xuất</span>
                  </button>
                </div>
              </div>
            </section>

            {/* 3. Storage, Practice & Public Shares */}
            {!isAdminMode && (
              <section className="acct-section">
                <div className="acct-section-info">
                  <h2>Dữ liệu &amp; Luyện tập</h2>
                  <p>Dung lượng lưu trữ, liên kết chia sẻ công khai và kết quả luyện đàn Piano.</p>
                </div>

                <div className="acct-card">
                  <div className="acct-row">
                    <div className="acct-row-copy">
                      <strong className="acct-storage-title">
                        Lưu trữ đám mây
                        <span>{storage?.total_mb ?? 0} MB / {storage?.quota_mb ?? 500} MB</span>
                      </strong>
                      <div className="acct-progress-track" aria-label="Dung lượng đã dùng">
                        <div className="acct-progress-fill" style={{ width: `${Math.max(storagePct, storage?.total_mb ? 3 : 0)}%` }} />
                      </div>
                      <p>Đang lưu {storage?.total_files ?? 0} tệp. Tệp cũ tự động được dọn khi bạn xóa dự án.</p>
                    </div>
                    <button
                      type="button"
                      className="acct-btn"
                      onClick={handleExportAccountData}
                    >
                      Sao lưu JSON
                    </button>
                  </div>

                  <div className="acct-row-group">
                    <div className="acct-row">
                      <div className="acct-row-copy">
                        <strong>Liên kết chia sẻ công khai ({myShares.length})</strong>
                        <p>Các bản phối bạn đang mở cho người khác nghe mà không cần đăng nhập.</p>
                      </div>
                      {myShares.length > 0 ? (
                        <button
                          type="button"
                          className="acct-btn"
                          onClick={() => setSharesExpanded(v => !v)}
                        >
                          {sharesExpanded ? "Thu gọn" : "Quản lý"}
                        </button>
                      ) : (
                        <span className="acct-muted-tag">Chưa có</span>
                      )}
                    </div>

                    {sharesExpanded && myShares.length > 0 && (
                      <div className="acct-sublist">
                        {myShares.map(share => (
                          <div key={share.token} className="acct-subitem">
                            <div className="acct-subitem-copy">
                              <strong>{share.title}</strong>
                              <span>
                                {share.subtitle || share.take_id} · {share.views} lượt xem
                              </span>
                            </div>
                            <div className="acct-subitem-actions">
                              <button
                                type="button"
                                className="profile-text-btn"
                                onClick={() => void handleCopyShare(share.token)}
                              >
                                Sao chép
                              </button>
                              <button
                                type="button"
                                className="profile-text-btn danger"
                                disabled={revokingToken === share.token}
                                onClick={() => void handleRevokeShare(share.token, share.title)}
                              >
                                {revokingToken === share.token ? "Đang gỡ…" : "Thu hồi"}
                              </button>
                            </div>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>

                  <div className="acct-row-group">
                    <div className="acct-row">
                      <div className="acct-row-copy">
                        <strong>Luyện tập AI Piano Coach</strong>
                        <p>
                          {practiceSummary && practiceSummary.total_sessions > 0
                            ? `${practiceSummary.total_sessions} lượt tập · Cao nhất ${practiceSummary.best_score}/100 · Tổng ${formatDuration(practiceSummary.total_practice_sec)}`
                            : "Chưa có lượt chấm điểm nào — mở Đàn Piano 88 phím để bắt đầu."}
                        </p>
                      </div>
                      {recentSessions.length > 0 ? (
                        <button
                          type="button"
                          className="acct-btn"
                          onClick={() => setPracticeExpanded(v => !v)}
                        >
                          {practiceExpanded ? "Thu gọn" : "Xem gần đây"}
                        </button>
                      ) : (
                        <button
                          type="button"
                          className="acct-btn"
                          onClick={() => navigate("/piano")}
                        >
                          Mở đàn Piano
                        </button>
                      )}
                    </div>

                    {practiceExpanded && recentSessions.length > 0 && (
                      <div className="acct-sublist">
                        {recentSessions.slice(0, 5).map(s => (
                          <div key={s.id} className="acct-subitem">
                            <div className="acct-subitem-copy">
                              <strong>{s.song_title || "Bài luyện Piano"}</strong>
                              <span>
                                {s.mode === "flow" ? "Giữ nhịp" : "Chờ đúng phím"} · {formatHandLabel(s.practice_hand)} ·{" "}
                                {Math.round(s.speed * 100)}% · {formatDateOnly(s.created_at)}
                              </span>
                            </div>
                            <span className="acct-score-pill">{s.score_total}/100</span>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                </div>
              </section>
            )}

            {/* 4. Language & Practice Preferences */}
            <section className="acct-section">
              <div className="acct-section-info">
                <h2>Tùy chỉnh &amp; Thiết bị</h2>
                <p>Ngôn ngữ, cỡ bàn tay mặc định, tốc độ luyện đàn và kết nối đàn MIDI.</p>
              </div>

              <div className="acct-card">
                <div className="acct-row">
                  <div className="acct-row-copy">
                    <strong>Ngôn ngữ giao diện</strong>
                    <p>Toàn bộ ứng dụng sử dụng Tiếng Việt thống nhất.</p>
                  </div>
                  <span className="acct-verified-pill">Tiếng Việt (Chuẩn)</span>
                </div>

                {!isAdminMode && (
                  <>
                    <div className="acct-row">
                      <div className="acct-row-copy">
                        <label htmlFor="pref-lyrics-lang">Ngôn ngữ tách lời (Songscription)</label>
                        <p>Ngôn ngữ nhận diện lời hát mặc định khi tạo bài mới.</p>
                      </div>
                      <select
                        id="pref-lyrics-lang"
                        className="acct-select"
                        value={prefs.defaultLyricsLang}
                        onChange={e =>
                          handlePrefChange(
                            { defaultLyricsLang: e.target.value as LyricsDefaultLang },
                            "Đã lưu ngôn ngữ tách lời mặc định.",
                          )
                        }
                      >
                        {LYRICS_LANG_OPTIONS.map(opt => (
                          <option key={opt.id} value={opt.id}>
                            {opt.label}
                          </option>
                        ))}
                      </select>
                    </div>

                    <div className="acct-row">
                      <div className="acct-row-copy">
                        <strong>Cỡ bàn tay mặc định</strong>
                        <p>Dùng để tự động gợi ý số ngón tay (1–5) phù hợp tầm với.</p>
                      </div>
                      <div className="acct-seg" role="radiogroup" aria-label="Cỡ bàn tay mặc định">
                        {HAND_OPTIONS.map(opt => (
                          <button
                            key={opt.id}
                            type="button"
                            role="radio"
                            aria-checked={prefs.defaultHandSize === opt.id}
                            className={prefs.defaultHandSize === opt.id ? "active" : ""}
                            onClick={() =>
                              handlePrefChange(
                                { defaultHandSize: opt.id },
                                `Cỡ bàn tay mặc định: ${opt.label}`,
                              )
                            }
                          >
                            {opt.label}
                          </button>
                        ))}
                      </div>
                    </div>

                    <div className="acct-row">
                      <div className="acct-row-copy">
                        <strong>Chế độ &amp; tốc độ luyện Piano</strong>
                        <p>Thiết lập khởi tạo khi mở bài tập trên đàn 88 phím.</p>
                      </div>
                      <div className="acct-inline-controls">
                        <div className="acct-seg" role="radiogroup" aria-label="Chế độ luyện mặc định">
                          {COACH_MODE_OPTIONS.map(opt => (
                            <button
                              key={opt.id}
                              type="button"
                              role="radio"
                              aria-checked={prefs.defaultCoachMode === opt.id}
                              className={prefs.defaultCoachMode === opt.id ? "active" : ""}
                              onClick={() =>
                                handlePrefChange(
                                  { defaultCoachMode: opt.id },
                                  `Chế độ luyện: ${opt.label}`,
                                )
                              }
                            >
                              {opt.label}
                            </button>
                          ))}
                        </div>
                        <select
                          aria-label="Tốc độ luyện mặc định"
                          className="acct-select compact"
                          value={prefs.defaultCoachSpeed}
                          onChange={e =>
                            handlePrefChange(
                              { defaultCoachSpeed: Number(e.target.value) as CoachDefaultSpeed },
                              `Tốc độ mặc định: ${Math.round(Number(e.target.value) * 100)}%`,
                            )
                          }
                        >
                          {COACH_SPEED_OPTIONS.map(opt => (
                            <option key={opt.value} value={opt.value}>
                              {opt.label}
                            </option>
                          ))}
                        </select>
                      </div>
                    </div>

                    <div className="acct-row">
                      <div className="acct-row-copy">
                        <strong>Hiển thị số ngón tay (1–5) trên bản nhạc</strong>
                        <p>Tự động gắn gợi ý ngón tay khi xem hoặc in bản nhạc.</p>
                      </div>
                      <ToggleSwitch
                        checked={prefs.defaultShowFingering}
                        label="Hiển thị số ngón tay trên bản nhạc"
                        onToggle={() =>
                          handlePrefChange(
                            { defaultShowFingering: !prefs.defaultShowFingering },
                            "Đã lưu tùy chọn số ngón tay.",
                          )
                        }
                      />
                    </div>

                    <div className="acct-row">
                      <div className="acct-row-copy">
                        <strong>Đàn MIDI thật (USB / Bluetooth)</strong>
                        <p>
                          {midiProbe.devices.length > 0
                            ? `Đang kết nối: ${midiProbe.devices.join(", ")}`
                            : midiProbe.status === "unsupported"
                              ? "Trình duyệt hiện tại không hỗ trợ Web MIDI."
                              : midiProbe.status === "denied"
                                ? "Trình duyệt đang chặn quyền MIDI."
                                : "Cắm đàn điện qua USB rồi bấm Quét MIDI để kiểm tra."}
                        </p>
                      </div>
                      <div className="acct-inline-controls">
                        <button
                          type="button"
                          className="acct-btn"
                          onClick={() => void scanMidiDevices()}
                        >
                          Quét MIDI
                        </button>
                        <button
                          type="button"
                          className="acct-btn acct-btn-ghost"
                          onClick={() => {
                            playTestPianoTone();
                            setNotice("Đã phát thử nốt Đô (C4).");
                          }}
                        >
                          Thử tiếng
                        </button>
                      </div>
                    </div>
                  </>
                )}

                <div className="acct-row">
                  <div className="acct-row-copy">
                    <strong>Hiệu ứng nốt nhạc thanh bên</strong>
                    <p>Hiển thị gợn sóng nhẹ khi bấm chuyển trang trên menu.</p>
                  </div>
                  <div className="acct-inline-controls">
                    {!isAdminMode && (
                      <button
                        type="button"
                        className="profile-text-btn muted"
                        onClick={() => {
                          resetUserPreferences();
                          setNotice("Đã khôi phục cài đặt mặc định.");
                        }}
                      >
                        Mặc định
                      </button>
                    )}
                    <ToggleSwitch
                      checked={prefs.navbarFeedbackEnabled}
                      label="Hiệu ứng nốt nhạc thanh điều hướng"
                      onToggle={() =>
                        handlePrefChange(
                          { navbarFeedbackEnabled: !prefs.navbarFeedbackEnabled },
                          !prefs.navbarFeedbackEnabled ? "Đã bật hiệu ứng." : "Đã tắt hiệu ứng.",
                        )
                      }
                    />
                  </div>
                </div>
              </div>
            </section>
          </div>
        )}
      </div>

      {/* Clean Change Password Modal */}
      {pwModalOpen && !isAdmin && !isAdminMode && (
        <div
          className="acct-modal-backdrop"
          role="dialog"
          aria-modal="true"
          aria-label="Đổi mật khẩu"
          onClick={closePwModal}
        >
          <form className="acct-modal" onClick={e => e.stopPropagation()} onSubmit={e => void handleChangePassword(e)}>
            <div className="acct-modal-head">
              <div>
                <h3>Đổi mật khẩu</h3>
                <p>Sau khi đổi mật khẩu, các thiết bị khác sẽ tự động được đăng xuất.</p>
              </div>
              <button
                type="button"
                className="acct-modal-close"
                disabled={pwBusy}
                onClick={closePwModal}
                aria-label="Đóng"
              >
                ×
              </button>
            </div>

            <div className="acct-modal-body">
              {pwError && <p className="profile-msg error" role="alert">{pwError}</p>}

              <div className="profile-field">
                <label htmlFor="pw-current">Mật khẩu hiện tại</label>
                <div className="profile-pw-wrap">
                  <input
                    id="pw-current"
                    className="profile-input"
                    type={showCurrent ? "text" : "password"}
                    value={currentPassword}
                    onChange={e => setCurrentPassword(e.target.value)}
                    autoComplete="current-password"
                    placeholder="Nhập mật khẩu đang dùng"
                    autoFocus
                  />
                  <button
                    type="button"
                    className="profile-eye-btn"
                    aria-label={showCurrent ? "Ẩn mật khẩu hiện tại" : "Hiện mật khẩu hiện tại"}
                    onClick={() => setShowCurrent(v => !v)}
                  >
                    <EyeIcon visible={showCurrent} />
                  </button>
                </div>
              </div>

              <div className="profile-field">
                <label htmlFor="pw-new">Mật khẩu mới</label>
                <div className="profile-pw-wrap">
                  <input
                    id="pw-new"
                    className="profile-input"
                    type={showNew ? "text" : "password"}
                    value={newPassword}
                    onChange={e => setNewPassword(e.target.value)}
                    autoComplete="new-password"
                    placeholder="Tối thiểu 8 ký tự"
                  />
                  <button
                    type="button"
                    className="profile-eye-btn"
                    aria-label={showNew ? "Ẩn mật khẩu mới" : "Hiện mật khẩu mới"}
                    onClick={() => setShowNew(v => !v)}
                  >
                    <EyeIcon visible={showNew} />
                  </button>
                </div>
                <PasswordStrength password={newPassword} variant="compact" showCriteria />
              </div>

              <div className="profile-field">
                <label htmlFor="pw-confirm">Xác nhận mật khẩu mới</label>
                <div className="profile-pw-wrap">
                  <input
                    id="pw-confirm"
                    className="profile-input"
                    type={showConfirm ? "text" : "password"}
                    value={confirmPassword}
                    onChange={e => setConfirmPassword(e.target.value)}
                    autoComplete="new-password"
                    placeholder="Nhập lại mật khẩu mới"
                  />
                  <button
                    type="button"
                    className="profile-eye-btn"
                    aria-label={showConfirm ? "Ẩn xác nhận mật khẩu" : "Hiện xác nhận mật khẩu"}
                    onClick={() => setShowConfirm(v => !v)}
                  >
                    <EyeIcon visible={showConfirm} />
                  </button>
                </div>
              </div>
            </div>

            <div className="acct-modal-foot">
              <button
                type="button"
                className="profile-text-btn muted"
                onClick={() => {
                  closePwModal();
                  navigate("/auth?mode=login");
                }}
              >
                Quên mật khẩu? Đặt lại qua OTP
              </button>
              <div className="acct-inline-controls">
                <button type="button" className="acct-btn" disabled={pwBusy} onClick={closePwModal}>
                  Hủy
                </button>
                <button type="submit" className="acct-btn acct-btn-primary" disabled={pwBusy}>
                  {pwBusy ? "Đang lưu…" : "Lưu mật khẩu"}
                </button>
              </div>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}

export default ProfilePage;
