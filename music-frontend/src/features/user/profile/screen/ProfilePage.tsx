import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useGlobalSearchParams } from "expo-router";
import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";

import {
  clearAuthSession,
  loadAuthSession,
  refreshAuthSession,
  saveAuthSession,
  subscribeAuthSession,
  type AuthUserSession,
} from "@/features/auth/api";
import { api, type DifficultyLevel, type HandSize, type ProjectSummary } from "@/features/studio/api";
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

type ProfileTab = "overview" | "billing" | "security" | "settings";
type FeedFilter = "all" | "done" | "issue";
type MidiProbeState = {
  supported: boolean;
  status: "idle" | "ready" | "denied" | "unsupported";
  devices: string[];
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
  "modal-l4": "Xử lý đám mây",
  "local-cuda": "Xử lý trực tiếp",
  "local-cpu": "Xử lý tiêu chuẩn",
};

const PLAN_CONFIG: Record<string, { label: string; monthly: number }> = {
  free: { label: "Gói Miễn phí", monthly: 100 },
  pro: { label: "Gói Pro", monthly: 500 },
  academy: { label: "Gói Học viện", monthly: 3000 },
};

const HAND_OPTIONS: { id: HandSize; label: string }[] = [
  { id: "small", label: "Nhỏ (7–8)" },
  { id: "medium", label: "Vừa (8–9)" },
  { id: "large", label: "Lớn (9–10)" },
];

const LEVEL_OPTIONS: { id: DifficultyLevel; label: string }[] = [
  { id: "beginner", label: "Nhập môn — Giai điệu gọn, dễ bấm" },
  { id: "intermediate", label: "Trung cấp — Cân bằng hai tay" },
  { id: "concert", label: "Biểu diễn — Hợp âm đầy, giàu sắc thái" },
  { id: "vocal_accompaniment", label: "Đệm hát — Đệm nền hỗ trợ giọng" },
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

function labelJobKind(kind: string): string {
  return JOB_KIND_LABELS[kind] ?? kind;
}

function labelBackend(backend: string | null | undefined): string {
  if (!backend) return "Hệ thống";
  return BACKEND_LABELS[backend] ?? backend;
}

function statusTone(status: string): "ok" | "warn" | "danger" | "accent" {
  if (status === "done") return "ok";
  if (status === "error") return "danger";
  if (status === "cancelled") return "warn";
  return "accent";
}

function statusText(status: string): string {
  switch (status) {
    case "done":
      return "Hoàn tất";
    case "running":
      return "Đang chạy";
    case "queued":
      return "Đang chờ";
    case "error":
      return "Lỗi";
    case "cancelled":
      return "Đã hủy";
    default:
      return status;
  }
}

function formatDuration(sec: number): string {
  if (!Number.isFinite(sec) || sec <= 0) return "0 giây";
  if (sec < 60) return `${sec.toFixed(1)} giây`;
  const mins = Math.floor(sec / 60);
  const rem = Math.round(sec % 60);
  return rem > 0 ? `${mins}p ${rem}s` : `${mins} phút`;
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

function formatShortDate(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleDateString("vi-VN", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
  });
}

function formatHandLabel(hand: string): string {
  if (hand === "R") return "Tay phải";
  if (hand === "L") return "Tay trái";
  return "Hai tay";
}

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

function EyeIcon({ visible }: { visible: boolean }) {
  return visible ? (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94" />
      <path d="M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19" />
      <path d="M1 1l22 22" />
    </svg>
  ) : (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z" />
      <circle cx="12" cy="12" r="3" />
    </svg>
  );
}

function ToggleSwitch({
  checked,
  label,
  onToggle,
}: {
  checked: boolean;
  label: string;
  onToggle: () => void;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      className={`profile-switch ${checked ? "on" : ""}`}
      onClick={onToggle}
    >
      <span className="profile-switch-knob" />
    </button>
  );
}

function readInitialProfileParams(): {
  tab: ProfileTab | null;
  sku: string | null;
  payosAction: string | null;
  payosOrderCode: number | null;
} {
  if (typeof window === "undefined") {
    return { tab: null, sku: null, payosAction: null, payosOrderCode: null };
  }
  try {
    const qs = new URLSearchParams(window.location.search);
    const rawTab = qs.get("tab");
    const validTab: ProfileTab | null =
      rawTab === "overview" || rawTab === "billing" || rawTab === "security" || rawTab === "settings"
        ? rawTab
        : null;
    const sku = qs.get("sku")?.trim() || null;
    const payosAction = qs.get("payos")?.trim() || null;
    const rawCode = qs.get("orderCode")?.trim() || "";
    const parsedCode = rawCode && /^\d+$/.test(rawCode) ? Number(rawCode) : null;
    return { tab: validTab, sku, payosAction, payosOrderCode: parsedCode };
  } catch {
    return { tab: null, sku: null, payosAction: null, payosOrderCode: null };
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

  const tab: ProfileTab = isAdminMode
    ? rawParamTab === "settings"
      ? "settings"
      : "security"
    : rawParamTab === "overview" || rawParamTab === "billing" || rawParamTab === "security" || rawParamTab === "settings"
      ? rawParamTab
      : "overview";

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

  const selectTab = useCallback(
    (next: ProfileTab) => {
      const target = isAdminMode
        ? next === "settings"
          ? "/admin/account?tab=settings"
          : "/admin/account"
        : next === "overview"
          ? "/profile"
          : `/profile?tab=${next}`;
      navigate(target);
    },
    [isAdminMode, navigate],
  );
  const [feedFilter, setFeedFilter] = useState<FeedFilter>("all");

  // Change password state
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [showCurrent, setShowCurrent] = useState(false);
  const [showNew, setShowNew] = useState(false);
  const [showConfirm, setShowConfirm] = useState(false);
  const [pwBusy, setPwBusy] = useState(false);
  const [pwError, setPwError] = useState("");
  const [pwSuccess, setPwSuccess] = useState("");

  // Subtle transient status notice (never shifts layout)
  const [notice, setNotice] = useState("");
  const [refreshingSession, setRefreshingSession] = useState(false);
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
          : "Chưa thấy đàn MIDI nào — hãy cắm dây USB rồi quét lại.",
      );
    } catch {
      setMidiProbe({ supported: true, status: "denied", devices: [] });
      setNotice("Trình duyệt đang chặn quyền Web MIDI.");
    }
  }, []);

  const pwChecks = useMemo(
    () => ({
      length: newPassword.length >= 8,
      upper: /[A-Z]/.test(newPassword),
      lower: /[a-z]/.test(newPassword),
      digit: /[0-9]/.test(newPassword),
      special: /[!@#$%^&*()_+=[\]{};:'"<,.>/?|\\]/.test(newPassword),
    }),
    [newPassword],
  );

  const pwScore = useMemo(
    () => Object.values(pwChecks).filter(Boolean).length,
    [pwChecks],
  );

  const projectStats = useMemo(() => {
    let totalTakes = 0;
    let totalFavs = 0;
    for (const p of projects) {
      totalTakes += p.takes;
      totalFavs += p.favorites;
    }
    return { count: projects.length, totalTakes, totalFavs };
  }, [projects]);

  const recentJobs = useMemo(() => usageQuery.data?.recent_jobs ?? [], [usageQuery.data?.recent_jobs]);

  const kindBreakdown = useMemo(() => {
    const map = new Map<string, { kind: string; count: number; sec: number; credits: number }>();
    for (const job of recentJobs) {
      const cur = map.get(job.job_kind) ?? { kind: job.job_kind, count: 0, sec: 0, credits: 0 };
      cur.count += 1;
      cur.sec += job.duration_sec;
      cur.credits += Math.max(0, job.credits_charged - job.credits_refunded);
      map.set(job.job_kind, cur);
    }
    return [...map.values()].sort((a, b) => b.sec - a.sec || b.count - a.count);
  }, [recentJobs]);

  const filteredFeed = useMemo(() => {
    if (feedFilter === "done") return recentJobs.filter(j => j.status === "done");
    if (feedFilter === "issue") return recentJobs.filter(j => j.status === "error" || j.status === "cancelled");
    return recentJobs;
  }, [recentJobs, feedFilter]);

  const handleLogout = () => {
    clearAuthSession();
    navigate("/");
  };

  const handleRefreshJwt = async () => {
    setRefreshingSession(true);
    try {
      const next = await refreshAuthSession();
      setNotice(
        next
          ? "Đã đồng bộ lại phiên đăng nhập."
          : "Không thể kết nối máy chủ tài khoản để làm mới phiên lúc này.",
      );
    } finally {
      setRefreshingSession(false);
    }
  };

  const handleChangePassword = async (e: FormEvent) => {
    e.preventDefault();
    if (pwBusy) return;
    setPwError("");
    setPwSuccess("");

    if (!currentPassword || !newPassword || !confirmPassword) {
      setPwError("Vui lòng nhập đầy đủ các ô mật khẩu.");
      return;
    }
    if (pwScore < 5) {
      setPwError("Mật khẩu mới chưa đáp ứng đủ yêu cầu bảo mật.");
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
      setPwSuccess("Đã cập nhật mật khẩu mới và thu hồi phiên trên các thiết bị khác.");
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
            <h2>Hồ sơ &amp; Cài đặt</h2>
            <p>
              Đăng nhập để xem số dư Credit, lịch sử xử lý nhạc, lưu trữ đám mây,
              đổi mật khẩu và tùy chỉnh studio theo cách chơi của bạn.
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
  const displayName = email.split("@")[0] || email;
  const avatarChar = displayName[0]?.toUpperCase() || "U";
  const roleCode = (meQuery.data?.role_code || authUser.role || "USER").toUpperCase();
  const isAdmin = roleCode === "ADMIN";
  const verifyStatus = meQuery.data?.verify_status;

  const wallet = usageQuery.data?.wallet;
  const stats = usageQuery.data?.stats;
  const planKey = (wallet?.plan || "free").toLowerCase();
  const planMeta = PLAN_CONFIG[planKey] ?? { label: planKey.toUpperCase(), monthly: 100 };
  const balance = wallet?.credits_balance ?? 0;
  const used = wallet?.credits_used ?? 0;
  const quotaBase = Math.max(planMeta.monthly, balance + used, 1);
  const creditRatio = Math.max(0, Math.min(1, balance / quotaBase));
  const ringR = 20;
  const ringC = 2 * Math.PI * ringR;
  const ringOffset = ringC * (1 - creditRatio);

  const practiceSummary = practiceQuery.data?.summary;
  const recentSessions = practiceQuery.data?.sessions ?? [];
  const bestScore = practiceSummary?.best_score ?? 0;
  const scoreR = 30;
  const scoreC = 2 * Math.PI * scoreR;
  const scoreOffset = scoreC * (1 - Math.max(0, Math.min(1, bestScore / 100)));

  const totalBreakdownSec = Math.max(
    0.1,
    kindBreakdown.reduce((acc, item) => acc + item.sec, 0),
  );

  const storage = storageQuery.data;
  const hasStorageData = Boolean(storage && storage.total_mb > 0);
  const storageSegments = storage
    ? [
        { key: "audio", label: "Âm thanh (MP3/WAV)", mb: storage.breakdown.audio_mb, tone: "tone-0" },
        { key: "score", label: "Bản nhạc (MusicXML)", mb: storage.breakdown.score_mb, tone: "tone-1" },
        { key: "midi", label: "Tệp MIDI", mb: storage.breakdown.midi_mb, tone: "tone-2" },
        { key: "other", label: "Dữ liệu dự án & lời", mb: storage.breakdown.other_mb, tone: "tone-3" },
      ]
    : [
        { key: "audio", label: "Âm thanh (MP3/WAV)", mb: 0, tone: "tone-0" },
        { key: "score", label: "Bản nhạc (MusicXML)", mb: 0, tone: "tone-1" },
        { key: "midi", label: "Tệp MIDI", mb: 0, tone: "tone-2" },
        { key: "other", label: "Dữ liệu dự án & lời", mb: 0, tone: "tone-3" },
      ];
  const storagePct = storage ? Math.min(100, Math.round((storage.total_mb / Math.max(1, storage.quota_mb)) * 100)) : 0;
  const myShares = sharesQuery.data?.shares ?? [];
  const joinedText = formatShortDate(meQuery.data?.create_time);

  return (
    <div className="profile-page">
      <div className="profile-shell">
        {/* CALM EDITORIAL HEADER (No boxes, no button pile) */}
        <header className="profile-header">
          <div className="profile-identity">
            <div className="profile-avatar">
              <span>{avatarChar}</span>
              {verifyStatus === "VERIFIED" && (
                <i className="profile-verified-dot" title="Email đã xác thực" />
              )}
            </div>
            <div className="profile-identity-text">
              <h1>{displayName}</h1>
              <p className="profile-subline">
                {email}
                <span> · {isAdmin ? "Quản trị viên" : "Thành viên"}</span>
                {verifyStatus === "VERIFIED" && <span> · Đã xác thực</span>}
                {joinedText && <span> · Tham gia {joinedText}</span>}
              </p>
            </div>
          </div>

          {!isAdminMode && (
            <div className="profile-credit-inline">
              <svg className="profile-mini-ring" viewBox="0 0 48 48" aria-hidden="true">
                <circle className="profile-mini-track" cx="24" cy="24" r={ringR} />
                <circle
                  className="profile-mini-fill"
                  cx="24"
                  cy="24"
                  r={ringR}
                  strokeDasharray={ringC}
                  strokeDashoffset={ringOffset}
                />
              </svg>
              <div className="profile-credit-copy">
                <div className="profile-credit-top">
                  <strong>{wallet ? balance.toLocaleString("vi-VN") : "—"}</strong>
                  <span>credit còn lại</span>
                </div>
                <small>
                  {planMeta.label}
                  {wallet?.plan_expires_at ? ` · đến ${formatShortDate(wallet.plan_expires_at)}` : ""} ·{" "}
                  {projectStats.count} dự án ·{" "}
                  <button
                    type="button"
                    className="profile-text-btn"
                    onClick={() => selectTab("billing")}
                  >
                    + Nạp credit
                  </button>
                </small>
              </div>
            </div>
          )}
        </header>

        {/* FLAT UNDERLINE TABS + SUBTLE INLINE STATUS */}
        <div className="profile-tabs-bar">
          <nav className="profile-tabs" role="tablist" aria-label="Danh mục hồ sơ">
            {!isAdminMode && (
              <button
                type="button"
                role="tab"
                aria-selected={tab === "overview"}
                className={`profile-tab ${tab === "overview" ? "active" : ""}`}
                onClick={() => selectTab("overview")}
              >
                Tổng quan
              </button>
            )}
            {!isAdminMode && (
              <button
                type="button"
                role="tab"
                aria-selected={tab === "billing"}
                className={`profile-tab ${tab === "billing" ? "active" : ""}`}
                onClick={() => selectTab("billing")}
              >
                Gói &amp; Nạp Credit
              </button>
            )}
            <button
              type="button"
              role="tab"
              aria-selected={tab === "security"}
              className={`profile-tab ${tab === "security" ? "active" : ""}`}
              onClick={() => selectTab("security")}
            >
              Bảo mật &amp; Lưu trữ
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={tab === "settings"}
              className={`profile-tab ${tab === "settings" ? "active" : ""}`}
              onClick={() => selectTab("settings")}
            >
              Cài đặt
            </button>
          </nav>

          {notice && (
            <span className="profile-toast-inline" role="status">
              {notice}
            </span>
          )}
        </div>

        {/* =====================================================
            TAB 1: OVERVIEW (Calm 2-Row Editorial Composition)
           ===================================================== */}
        {!isAdminMode && tab === "overview" && (
          <div className="profile-stack">
            <section className="profile-grid-primary">
              {/* AI & GPU Usage — Open Typographic Stats, No Inner Boxes */}
              <article className="profile-surface">
                <div className="profile-surface-head">
                  <div>
                    <h2>Hoạt động xử lý nhạc</h2>
                    <p>Thống kê thời gian và credit theo từng công cụ bạn đã dùng</p>
                  </div>
                </div>

                <div className="profile-kpi-strip">
                  <div className="profile-kpi">
                    <strong>{stats?.total_jobs ?? recentJobs.length}</strong>
                    <span>lượt xử lý</span>
                  </div>
                  <div className="profile-kpi">
                    <strong>{formatDuration(stats?.total_gpu_sec ?? 0)}</strong>
                    <span>tổng thời gian</span>
                  </div>
                  <div className="profile-kpi">
                    <strong>{used.toLocaleString("vi-VN")}</strong>
                    <span>credit đã dùng</span>
                  </div>
                </div>

                {kindBreakdown.length > 0 ? (
                  <>
                    <div className="profile-bar" aria-label="Tỉ lệ thời gian GPU theo công cụ">
                      {kindBreakdown.map((item, idx) => (
                        <div
                          key={item.kind}
                          className={`profile-bar-seg tone-${idx % 5}`}
                          style={{ width: `${Math.max(4, Math.round((item.sec / totalBreakdownSec) * 100))}%` }}
                          title={`${labelJobKind(item.kind)}: ${formatDuration(item.sec)}`}
                        />
                      ))}
                    </div>

                    <div className="profile-hairline-list">
                      {kindBreakdown.map((item, idx) => (
                        <div key={item.kind} className="profile-hairline-row compact">
                          <span className="profile-row-label">
                            <i className={`profile-dot tone-${idx % 5}`} />
                            {labelJobKind(item.kind)}
                          </span>
                          <span className="profile-row-val">
                            {item.count} lượt · {formatDuration(item.sec)} · <b>-{item.credits}</b>
                          </span>
                        </div>
                      ))}
                    </div>
                  </>
                ) : (
                  <p className="profile-muted-note">
                    Khi bạn tách nốt, phối piano hoặc tách lời bài hát, thống kê sử dụng sẽ xuất hiện tại đây.
                  </p>
                )}

                <p className="profile-footnote">
                  Tự động hoàn lại credit nếu tác vụ gặp sự cố hoặc bị hủy giữa chừng.
                </p>
              </article>

              {/* Signature Dark Ebony Piano Card — Simplified, Breathable */}
              <article className="profile-piano-surface">
                <div className="profile-piano-head">
                  <div>
                    <h2>Phong độ luyện đàn</h2>
                    <p>Độ chính xác phím &amp; nhịp từ phòng tập 88 phím</p>
                  </div>
                  <span className="profile-piano-count">
                    {practiceSummary?.total_sessions ?? 0} phiên
                  </span>
                </div>

                <div className="profile-piano-body">
                  <div className="profile-score-ring">
                    <svg viewBox="0 0 74 74" aria-hidden="true">
                      <circle className="profile-score-track" cx="37" cy="37" r={scoreR} />
                      <circle
                        className="profile-score-fill"
                        cx="37"
                        cy="37"
                        r={scoreR}
                        strokeDasharray={scoreC}
                        strokeDashoffset={scoreOffset}
                      />
                    </svg>
                    <div className="profile-score-text">
                      <strong>{bestScore > 0 ? bestScore : "—"}</strong>
                      <span>cao nhất</span>
                    </div>
                  </div>

                  <div className="profile-piano-figures">
                    <div>
                      <span>Trung bình</span>
                      <strong>
                        {practiceSummary && practiceSummary.total_sessions > 0
                          ? `${practiceSummary.avg_score}/100`
                          : "—"}
                      </strong>
                    </div>
                    <div>
                      <span>Thời gian tập</span>
                      <strong>{formatDuration(practiceSummary?.total_practice_sec ?? 0)}</strong>
                    </div>
                    <div>
                      <span>Yêu thích</span>
                      <strong>{projectStats.totalFavs} bản</strong>
                    </div>
                    <div>
                      <span>Cỡ bàn tay</span>
                      <strong>
                        {prefs.defaultHandSize === "small"
                          ? "Nhỏ (7–8)"
                          : prefs.defaultHandSize === "large"
                            ? "Lớn (9–10)"
                            : "Vừa (8–9)"}
                      </strong>
                    </div>
                  </div>
                </div>

                {recentSessions.length > 0 ? (
                  <div className="profile-sparkline" title="Điểm các phiên tập gần nhất">
                    {recentSessions.slice(0, 10).reverse().map(s => (
                      <div
                        key={s.id}
                        className="profile-spark-col"
                        title={`${s.song_title || "Bài luyện"} · ${s.score_total}/100 (${formatHandLabel(s.practice_hand)})`}
                      >
                        <span style={{ height: `${Math.max(16, s.score_total)}%` }} />
                      </div>
                    ))}
                  </div>
                ) : (
                  <div className="profile-piano-foot">
                    <span>Chưa có phiên chấm điểm nào</span>
                    <button
                      type="button"
                      className="profile-piano-link"
                      onClick={() => navigate("/piano")}
                    >
                      Mở đàn Piano →
                    </button>
                  </div>
                )}

                <div className="profile-piano-keys" aria-hidden="true">
                  <i /><i className="black" /><i /><i className="black" /><i />
                  <i /><i className="black" /><i /><i className="black" /><i /><i className="black" /><i />
                  <i /><i className="black" /><i /><i className="black" /><i />
                </div>
              </article>
            </section>

            {/* Bottom Row: Hairline Activity Feed + Hairline Recent Projects */}
            <section className="profile-grid-primary">
              <article className="profile-surface">
                <div className="profile-surface-head">
                  <div>
                    <h2>Lịch sử tác vụ gần đây</h2>
                  </div>
                  <div className="profile-inline-filter" role="group" aria-label="Lọc tác vụ">
                    <button
                      type="button"
                      className={feedFilter === "all" ? "active" : ""}
                      onClick={() => setFeedFilter("all")}
                    >
                      Tất cả ({recentJobs.length})
                    </button>
                    <button
                      type="button"
                      className={feedFilter === "done" ? "active" : ""}
                      onClick={() => setFeedFilter("done")}
                    >
                      Hoàn tất
                    </button>
                    <button
                      type="button"
                      className={feedFilter === "issue" ? "active" : ""}
                      onClick={() => setFeedFilter("issue")}
                    >
                      Lỗi / Hủy
                    </button>
                  </div>
                </div>

                {filteredFeed.length > 0 ? (
                  <div className="profile-hairline-list">
                    {filteredFeed.slice(0, 8).map(log => {
                      const tone = statusTone(log.status);
                      return (
                        <div key={log.job_id} className="profile-hairline-row">
                          <div className="profile-feed-main">
                            <i className={`profile-status-dot ${tone}`} />
                            <div className="profile-feed-copy">
                              <strong>{labelJobKind(log.job_kind)}</strong>
                              <span>
                                {labelBackend(log.compute_backend)} · {formatDateTime(log.created_at)}
                              </span>
                            </div>
                          </div>
                          <div className="profile-feed-meta">
                            <span>{formatDuration(log.duration_sec)}</span>
                            <em className={`profile-delta ${log.credits_refunded > 0 ? "ok" : tone}`}>
                              {log.credits_refunded > 0
                                ? `+${log.credits_refunded} hoàn`
                                : log.credits_charged > 0
                                  ? `-${log.credits_charged} cr`
                                  : statusText(log.status)}
                            </em>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                ) : (
                  <p className="profile-muted-note">Không có tác vụ nào trong mục này.</p>
                )}
              </article>

              <article className="profile-surface">
                <div className="profile-surface-head">
                  <div>
                    <h2>Dự án âm nhạc</h2>
                    <p>{projectStats.count} dự án · {projectStats.totalTakes} bản phối</p>
                  </div>
                  <button
                    type="button"
                    className="profile-text-btn"
                    onClick={() => navigate("/projects")}
                  >
                    Xem tất cả →
                  </button>
                </div>

                {projects.length > 0 ? (
                  <div className="profile-hairline-list">
                    {projects.slice(0, 5).map((proj, idx) => (
                      <button
                        key={proj.id}
                        type="button"
                        className="profile-project-row"
                        onClick={() => navigate(`/p/${encodeURIComponent(proj.id)}`)}
                      >
                        <span className={`profile-song-thumb v${idx % 3}`}>♫</span>
                        <div className="profile-feed-copy">
                          <strong>{proj.title}</strong>
                          <span>
                            {proj.takes} bản phối
                            {proj.favorites > 0 ? ` · ${proj.favorites} yêu thích` : ""}
                            {proj.created ? ` · ${formatShortDate(proj.created)}` : ""}
                          </span>
                        </div>
                        <span className="profile-chevron" aria-hidden="true">›</span>
                      </button>
                    ))}
                  </div>
                ) : (
                  <p className="profile-muted-note">
                    Chưa có dự án nào. Tải tệp nhạc hoặc dán liên kết YouTube để bắt đầu.
                  </p>
                )}

                <div className="profile-surface-foot">
                  <button
                    type="button"
                    className="profile-text-btn"
                    onClick={() => navigate("/studio")}
                  >
                    + Chuyển bản nhạc mới
                  </button>
                </div>
              </article>
            </section>
          </div>
        )}

        {/* =====================================================
            TAB 1.5: BILLING & SELF-SERVE CREDIT TOP-UP (P1-01/P1-02)
           ===================================================== */}
        {!isAdminMode && tab === "billing" && (
          <ProfileBillingSection
            currentPlan={planKey}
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
        )}

        {/* =====================================================
            TAB 2: SECURITY, SESSION, CLOUD R2 & SHARES (Balanced 2x2)
           ===================================================== */}
        {tab === "security" && (
          <div className="profile-stack">
            <section className="profile-grid-even">
              {/* Change Password (CLI-locked for ADMIN to prevent web takeover) */}
              <article className="profile-surface">
                <div className="profile-surface-head">
                  <div>
                    <h2>{isAdmin || isAdminMode ? "Bảo vệ mật khẩu Quản trị" : "Đổi mật khẩu"}</h2>
                    <p>
                      {isAdmin || isAdminMode
                        ? "Khóa đổi và khôi phục mật khẩu qua web để chống chiếm quyền hệ thống"
                        : "Cập nhật mật khẩu định kỳ để bảo vệ tài khoản"}
                    </p>
                  </div>
                </div>

                {isAdmin || isAdminMode ? (
                  <div className="profile-hairline-list">
                    <div className="profile-hairline-row">
                      <span className="profile-row-label">Đổi mật khẩu trên web</span>
                      <span className="profile-inline-status">
                        <i className="profile-status-dot ok" />
                        Đã khóa bảo vệ
                      </span>
                    </div>
                    <div className="profile-hairline-row">
                      <span className="profile-row-label">Quên mật khẩu công khai</span>
                      <span className="profile-inline-status">
                        <i className="profile-status-dot ok" />
                        Đã chặn hoàn toàn
                      </span>
                    </div>
                    <div className="profile-hairline-row">
                      <span className="profile-row-label">Chống dò mật khẩu</span>
                      <strong className="profile-row-strong">Tự khóa 15 phút sau 5 lần sai</strong>
                    </div>
                    <p className="profile-muted-note">
                      Để đổi mật khẩu, đổi email Quản trị hoặc thu hồi toàn bộ phiên đang đăng nhập ngay lập tức, hãy
                      chạy lệnh <code>python manage.py manage_admin</code> trực tiếp trên máy chủ.
                    </p>
                  </div>
                ) : (
                  <form className="profile-form" onSubmit={e => void handleChangePassword(e)}>
                    {pwError && <p className="profile-msg error" role="alert">{pwError}</p>}
                    {pwSuccess && <p className="profile-msg ok" role="status">{pwSuccess}</p>}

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
                      <div className="profile-pw-meter" aria-label="Độ mạnh mật khẩu">
                        <div className="profile-pw-track">
                          {[1, 2, 3, 4, 5].map(step => {
                            const active = pwScore >= step;
                            const level = !active ? "" : pwScore <= 2 ? "weak" : pwScore <= 4 ? "medium" : "strong";
                            return <span key={step} className={level} />;
                          })}
                        </div>
                        <p className="profile-pw-criteria">
                          <span className={pwChecks.length ? "ok" : ""}>8+ ký tự</span> ·{" "}
                          <span className={pwChecks.upper ? "ok" : ""}>chữ hoa</span> ·{" "}
                          <span className={pwChecks.lower ? "ok" : ""}>chữ thường</span> ·{" "}
                          <span className={pwChecks.digit ? "ok" : ""}>số</span> ·{" "}
                          <span className={pwChecks.special ? "ok" : ""}>ký tự đặc biệt</span>
                        </p>
                      </div>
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

                    <div className="profile-surface-foot spread">
                      <button
                        type="button"
                        className="profile-text-btn muted"
                        onClick={() => navigate("/auth?mode=login")}
                      >
                        Quên mật khẩu? Đặt lại qua OTP
                      </button>
                      <button
                        type="submit"
                        className="profile-btn profile-btn-primary"
                        disabled={pwBusy}
                      >
                        {pwBusy ? "Đang lưu..." : "Lưu mật khẩu"}
                      </button>
                    </div>
                  </form>
                )}
              </article>

              {/* Account Identity & Session — Clean Hairlines, No Nested Boxes */}
              <article className="profile-surface">
                <div className="profile-surface-head">
                  <div>
                    <h2>Thông tin phiên đăng nhập</h2>
                    <p>Xác thực thống nhất JWT giữa Accounts và Cover Studio</p>
                  </div>
                </div>

                <div className="profile-hairline-list">
                  <div className="profile-hairline-row">
                    <span className="profile-row-label">Email đăng nhập</span>
                    <strong className="profile-row-strong">{email}</strong>
                  </div>
                  <div className="profile-hairline-row">
                    <span className="profile-row-label">Trạng thái</span>
                    <span className="profile-inline-status">
                      <i className={`profile-status-dot ${verifyStatus === "VERIFIED" ? "ok" : "warn"}`} />
                      {verifyStatus === "VERIFIED" ? "Đã xác thực" : "Chưa xác thực"}
                    </span>
                  </div>
                  <div className="profile-hairline-row">
                    <span className="profile-row-label">Định danh</span>
                    <strong className="profile-row-strong">
                      ID {authUser.user_id} · {isAdmin ? "Quản trị" : "Thành viên"}
                    </strong>
                  </div>
                  <div className="profile-hairline-row">
                    <span className="profile-row-label">Ngày tạo tài khoản</span>
                    <strong className="profile-row-strong">{formatDateTime(meQuery.data?.create_time)}</strong>
                  </div>
                  <div className="profile-hairline-row">
                    <span className="profile-row-label">Cập nhật gần nhất</span>
                    <strong className="profile-row-strong">{formatDateTime(meQuery.data?.update_time)}</strong>
                  </div>
                  <div className="profile-hairline-row">
                    <span className="profile-row-label">Chế độ phiên</span>
                    <strong className="profile-row-strong">Tự động duy trì đăng nhập</strong>
                  </div>
                </div>

                <div className="profile-surface-foot spread">
                  <button
                    type="button"
                    className="profile-text-btn"
                    disabled={refreshingSession}
                    onClick={() => void handleRefreshJwt()}
                  >
                    {refreshingSession ? "Đang đồng bộ..." : "Làm mới phiên"}
                  </button>
                  <button
                    type="button"
                    className="profile-text-btn danger"
                    onClick={handleLogout}
                  >
                    Đăng xuất thiết bị này
                  </button>
                </div>
              </article>
            </section>

            {/* Bottom Symmetric Row: Cloud Storage + Public Shares */}
            {!isAdminMode && (
              <section className="profile-grid-even">
                <article className="profile-surface">
                  <div className="profile-surface-head">
                    <div>
                      <h2>Lưu trữ đám mây</h2>
                      <p>
                        Thư mục riêng <code>{storage?.folder || `${authUser.user_id} - ${displayName}`}/</code>
                      </p>
                    </div>
                    <span className="profile-meta-caption">
                      {storage?.backend === "s3" ? "Đám mây trực tuyến" : "Bộ nhớ cục bộ"}
                    </span>
                  </div>

                  <div className="profile-storage-summary">
                    <div>
                      <strong>{storage ? `${storage.total_mb} MB` : "0 MB"}</strong>
                      <span> / {storage?.quota_mb ?? 500} MB ({storagePct}%)</span>
                    </div>
                    <span className="profile-meta-caption">{storage?.total_files ?? 0} tệp</span>
                  </div>

                  <div className="profile-bar" aria-label="Phân bổ dung lượng lưu trữ">
                    {hasStorageData &&
                      storageSegments
                        .filter(s => s.mb > 0)
                        .map(seg => (
                          <div
                            key={seg.key}
                            className={`profile-bar-seg ${seg.tone}`}
                            style={{
                              width: `${Math.max(4, Math.round((seg.mb / Math.max(0.01, storage!.total_mb)) * 100))}%`,
                            }}
                            title={`${seg.label}: ${seg.mb} MB`}
                          />
                        ))}
                  </div>

                  <div className="profile-storage-grid">
                    {storageSegments.map(seg => (
                      <div key={seg.key} className="profile-storage-item">
                        <span className="profile-row-label">
                          <i className={`profile-dot ${seg.tone}`} />
                          {seg.label}
                        </span>
                        <b>{seg.mb} MB</b>
                      </div>
                    ))}
                  </div>

                  <div className="profile-surface-foot spread">
                    <span className="profile-footnote-inline">Tự động dọn trên R2 khi xóa dự án</span>
                    <button
                      type="button"
                      className="profile-text-btn"
                      onClick={handleExportAccountData}
                    >
                      Tải bản sao lưu (JSON)
                    </button>
                  </div>
                </article>

                <article className="profile-surface">
                  <div className="profile-surface-head">
                    <div>
                      <h2>Liên kết chia sẻ công khai</h2>
                      <p>Các bản nhạc bạn đang mở cho người khác nghe không cần đăng nhập</p>
                    </div>
                    <span className="profile-meta-caption">{myShares.length} liên kết</span>
                  </div>

                  {myShares.length > 0 ? (
                    <div className="profile-hairline-list">
                      {myShares.map(share => (
                        <div key={share.token} className="profile-hairline-row">
                          <div className="profile-feed-copy">
                            <strong>{share.title}</strong>
                            <span>
                              {share.subtitle || share.take_id} · {share.views} lượt xem
                            </span>
                          </div>
                          <div className="profile-inline-actions">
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
                              {revokingToken === share.token ? "Đang gỡ..." : "Thu hồi"}
                            </button>
                          </div>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <p className="profile-muted-note">
                      Chưa có liên kết chia sẻ công khai nào. Khi bạn tạo liên kết chia sẻ trong Studio hoặc Piano,
                      liên kết sẽ xuất hiện tại đây để bạn theo dõi lượt xem và thu hồi bất cứ lúc nào.
                    </p>
                  )}

                  <div className="profile-surface-foot">
                    <button
                      type="button"
                      className="profile-text-btn"
                      onClick={() => navigate("/projects")}
                    >
                      Mở thư viện dự án →
                    </button>
                  </div>
                </article>
              </section>
            )}
          </div>
        )}

        {/* =====================================================
            TAB 3: SETTINGS (Calm Split-Section List — Linear / Apple Style)
           ===================================================== */}
        {tab === "settings" && (
          <div className="profile-settings-flow">
            {/* Section 1: Interface & Language */}
            <section className="profile-setting-section">
              <div className="profile-setting-intro">
                <h2>Giao diện &amp; Trải nghiệm</h2>
                <p>Thiết lập hiển thị thống nhất trên thanh điều hướng và không gian làm việc.</p>
              </div>

              <div className="profile-setting-sheet">
                <div className="profile-setting-row">
                  <div className="profile-setting-label">
                    <strong>Ngôn ngữ giao diện</strong>
                    <span>
                      Toàn bộ giao diện Harmony Auralis sử dụng chuẩn Tiếng Việt (tách lời Songscription vẫn hỗ trợ đa
                      ngôn ngữ Việt, Anh, Nhật, Hàn).
                    </span>
                  </div>
                  <span className="profile-inline-status">
                    <i className="profile-status-dot ok" />
                    Tiếng Việt (Chuẩn)
                  </span>
                </div>

                <div className="profile-setting-row">
                  <div className="profile-setting-label">
                    <strong>Hiệu ứng nốt nhạc thanh điều hướng</strong>
                    <span>Hiển thị gợn sóng nhẹ khi bấm các mục ở thanh bên trái</span>
                  </div>
                  <ToggleSwitch
                    checked={prefs.navbarFeedbackEnabled}
                    label="Bật hiệu ứng nốt nhạc thanh điều hướng"
                    onToggle={() =>
                      handlePrefChange(
                        { navbarFeedbackEnabled: !prefs.navbarFeedbackEnabled },
                        !prefs.navbarFeedbackEnabled ? "Đã bật hiệu ứng nốt nhạc." : "Đã tắt hiệu ứng nốt nhạc.",
                      )
                    }
                  />
                </div>
              </div>
            </section>

            {/* Section 2: Piano Hardware & Practice */}
            {!isAdminMode && (
              <section className="profile-setting-section">
                <div className="profile-setting-intro">
                  <h2>Đàn Piano &amp; Luyện tập</h2>
                  <p>Kiểm tra kết nối đàn MIDI thật và thiết lập nhịp độ khi bắt đầu tập đàn.</p>
                </div>

                <div className="profile-setting-sheet">
                  <div className="profile-setting-row">
                    <div className="profile-setting-label">
                      <strong>Thiết bị đàn MIDI (USB / Bluetooth)</strong>
                      <span>
                        {midiProbe.devices.length > 0
                          ? `Đang kết nối: ${midiProbe.devices.join(", ")}`
                          : midiProbe.status === "unsupported"
                            ? "Trình duyệt hiện tại không hỗ trợ Web MIDI"
                            : midiProbe.status === "denied"
                              ? "Trình duyệt đang chặn quyền truy cập MIDI"
                              : "Cắm dây đàn MIDI vào máy rồi bấm Quét thiết bị"}
                      </span>
                    </div>
                    <div className="profile-inline-actions">
                      <button
                        type="button"
                        className="profile-text-btn"
                        onClick={() => void scanMidiDevices()}
                      >
                        Quét thiết bị
                      </button>
                      <span className="profile-sep" aria-hidden="true">·</span>
                      <button
                        type="button"
                        className="profile-text-btn muted"
                        onClick={() => {
                          playTestPianoTone();
                          setNotice("Đã phát thử nốt Đô (C4).");
                        }}
                      >
                        Thử tiếng đàn
                      </button>
                    </div>
                  </div>

                  <div className="profile-setting-row">
                    <div className="profile-setting-label">
                      <strong>Chế độ luyện mặc định</strong>
                      <span>Chờ đúng phím giúp tập chính xác; Giữ nhịp rèn đều tempo</span>
                    </div>
                    <div className="profile-segmented" role="radiogroup" aria-label="Chế độ luyện mặc định">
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
                              `Chế độ luyện mặc định: ${opt.label}`,
                            )
                          }
                        >
                          {opt.label}
                        </button>
                      ))}
                    </div>
                  </div>

                  <div className="profile-setting-row">
                    <div className="profile-setting-label">
                      <strong>Tốc độ phát luyện tập</strong>
                      <span>Tempo khởi tạo khi mở bài mới trên đàn 88 phím</span>
                    </div>
                    <div className="profile-segmented" role="radiogroup" aria-label="Tốc độ phát luyện tập">
                      {COACH_SPEED_OPTIONS.map(opt => (
                        <button
                          key={opt.value}
                          type="button"
                          role="radio"
                          aria-checked={prefs.defaultCoachSpeed === opt.value}
                          className={prefs.defaultCoachSpeed === opt.value ? "active" : ""}
                          onClick={() =>
                            handlePrefChange(
                              { defaultCoachSpeed: opt.value },
                              `Tốc độ luyện mặc định: ${opt.label}`,
                            )
                          }
                        >
                          {opt.label}
                        </button>
                      ))}
                    </div>
                  </div>
                </div>
              </section>
            )}

            {/* Section 3: AI Arrangement & Songscription */}
            {!isAdminMode && (
              <section className="profile-setting-section">
                <div className="profile-setting-intro">
                  <h2>Phòng thu AI &amp; Tách lời</h2>
                  <p>Giá trị khởi tạo sẵn mỗi khi bạn mở công cụ Chuyển soạn AI hoặc Songscription.</p>
                </div>

                <div className="profile-setting-sheet">
                  <div className="profile-setting-row">
                    <div className="profile-setting-label">
                      <strong>Cỡ bàn tay mặc định</strong>
                      <span>Tối ưu tầm với hợp âm và gợi ý xếp ngón 1–5</span>
                    </div>
                    <div className="profile-segmented" role="radiogroup" aria-label="Cỡ bàn tay mặc định">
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

                  <div className="profile-setting-row">
                    <div className="profile-setting-label">
                      <label htmlFor="pref-difficulty">Trình độ chuyển soạn</label>
                      <span>Mức độ mặc định khi tạo bản phối thích ứng</span>
                    </div>
                    <select
                      id="pref-difficulty"
                      className="profile-select"
                      value={prefs.defaultDifficultyLevel}
                      onChange={e =>
                        handlePrefChange(
                          { defaultDifficultyLevel: e.target.value as DifficultyLevel },
                          "Đã cập nhật trình độ chuyển soạn mặc định.",
                        )
                      }
                    >
                      {LEVEL_OPTIONS.map(opt => (
                        <option key={opt.id} value={opt.id}>
                          {opt.label}
                        </option>
                      ))}
                    </select>
                  </div>

                  <div className="profile-setting-row">
                    <div className="profile-setting-label">
                      <strong>Tự dịch về giọng ít phím đen (C / Am)</strong>
                      <span>Ưu tiên giọng dễ chơi hơn khi chọn trình độ Nhập môn</span>
                    </div>
                    <ToggleSwitch
                      checked={prefs.defaultAutoTransposeEasyKey}
                      label="Tự dịch về giọng ít phím đen"
                      onToggle={() =>
                        handlePrefChange(
                          { defaultAutoTransposeEasyKey: !prefs.defaultAutoTransposeEasyKey },
                          "Đã lưu tùy chọn dịch giọng dễ.",
                        )
                      }
                    />
                  </div>

                  <div className="profile-setting-row">
                    <div className="profile-setting-label">
                      <strong>Hiển thị số ngón tay (1–5) trên bản nhạc</strong>
                      <span>Tự động gắn gợi ý ngón tay Viterbi khi xem hoặc xuất Sheet</span>
                    </div>
                    <ToggleSwitch
                      checked={prefs.defaultShowFingering}
                      label="Hiển thị số ngón tay trên bản nhạc"
                      onToggle={() =>
                        handlePrefChange(
                          { defaultShowFingering: !prefs.defaultShowFingering },
                          "Đã lưu tùy chọn hiển thị số ngón tay.",
                        )
                      }
                    />
                  </div>

                  <div className="profile-setting-row">
                    <div className="profile-setting-label">
                      <label htmlFor="pref-lyrics-lang">Ngôn ngữ tách lời (Songscription)</label>
                      <span>Ngôn ngữ nhận diện lời hát khởi tạo sẵn</span>
                    </div>
                    <select
                      id="pref-lyrics-lang"
                      className="profile-select"
                      value={prefs.defaultLyricsLang}
                      onChange={e =>
                        handlePrefChange(
                          { defaultLyricsLang: e.target.value as LyricsDefaultLang },
                          "Đã cập nhật ngôn ngữ tách lời mặc định.",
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

                  <div className="profile-setting-row">
                    <div className="profile-setting-label">
                      <strong>Tự động tách giọng hát thông minh</strong>
                      <span>Lọc bỏ nhạc nền trước khi nhận diện lời để tăng độ chính xác</span>
                    </div>
                    <ToggleSwitch
                      checked={prefs.defaultIsolateVocals}
                      label="Tự động tách giọng hát thông minh"
                      onToggle={() =>
                        handlePrefChange(
                          { defaultIsolateVocals: !prefs.defaultIsolateVocals },
                          "Đã lưu tùy chọn tách giọng hát.",
                        )
                      }
                    />
                  </div>
                </div>
              </section>
            )}

            {!isAdminMode && (
              <footer className="profile-settings-footer">
                <span>Mọi thay đổi được tự động lưu trên thiết bị này.</span>
                <button
                  type="button"
                  className="profile-text-btn muted"
                  onClick={() => {
                    resetUserPreferences();
                    setNotice("Đã khôi phục cài đặt mặc định.");
                  }}
                >
                  Khôi phục mặc định
                </button>
              </footer>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

export default ProfilePage;
