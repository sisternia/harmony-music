import { useRouter, type Href } from "expo-router";
import { useCallback, useEffect, useRef, useState } from "react";
import { clearAuthSession, loadAuthSession, subscribeAuthSession, type AuthUserSession } from "../../auth/api";
import { api } from "../../user/studio/api";
import { LandingPianoCoachPreview } from "@/components/piano/LandingPianoCoachPreview";
import { Icon } from "../../../components/ui/StudioIcon";
import "../styles/landing.css";

type PlanCode = "free" | "pro" | "academy";
const LANDING_PLAN_RANK: Record<PlanCode, number> = {
  free: 0,
  pro: 1,
  academy: 2,
};

type ShowcaseTab = "arrange" | "editor" | "piano" | "songscription";
type DemoLevel = "beginner" | "intermediate" | "concert" | "vocal";

type DemoNote = {
  id: string;
  left: number;
  width: number;
  top: number;
  hand: "rh" | "lh";
  label: string;
  finger: number;
};

const LEVEL_DEMOS: Record<
  DemoLevel,
  {
    name: string;
    subtitle: string;
    keyLabel: string;
    difficulty: string;
    comfort: string;
    span: string;
    noteCount: string;
    notes: DemoNote[];
  }
> = {
  beginner: {
    name: "Nhập môn",
    subtitle: "Đưa về giọng ít phím đen (C / Am), giữ giai điệu sáng rõ, tay trái gọn nhẹ.",
    keyLabel: "Ab → Đô trưởng (C)",
    difficulty: "9.1 → 4.8 / 10",
    comfort: "70 / 100",
    span: "≤ 8 bán âm",
    noteCount: "1.254 nốt (−61%)",
    notes: [
      { id: "b1", left: 4, width: 16, top: 22, hand: "rh", label: "G4", finger: 5 },
      { id: "b2", left: 22, width: 14, top: 42, hand: "rh", label: "E4", finger: 3 },
      { id: "b3", left: 38, width: 18, top: 32, hand: "rh", label: "F4", finger: 4 },
      { id: "b4", left: 58, width: 16, top: 52, hand: "rh", label: "D4", finger: 2 },
      { id: "b5", left: 76, width: 19, top: 62, hand: "rh", label: "C4", finger: 1 },
      { id: "b6", left: 4, width: 30, top: 112, hand: "lh", label: "C3", finger: 5 },
      { id: "b7", left: 38, width: 32, top: 126, hand: "lh", label: "G2", finger: 5 },
      { id: "b8", left: 74, width: 21, top: 112, hand: "lh", label: "C3", finger: 1 },
    ],
  },
  intermediate: {
    name: "Trung cấp",
    subtitle: "Giữ giọng gốc, đệm nhịp nhàng vừa sức bàn tay, tối đa 5 nốt bấm cùng lúc.",
    keyLabel: "Giữ nguyên (Ab)",
    difficulty: "9.1 → 6.4 / 10",
    comfort: "82 / 100",
    span: "≤ 12 bán âm",
    noteCount: "2.180 nốt (−33%)",
    notes: [
      { id: "i1", left: 4, width: 14, top: 16, hand: "rh", label: "Ab4", finger: 5 },
      { id: "i2", left: 20, width: 12, top: 36, hand: "rh", label: "F4", finger: 3 },
      { id: "i3", left: 34, width: 14, top: 26, hand: "rh", label: "G4", finger: 4 },
      { id: "i4", left: 50, width: 12, top: 46, hand: "rh", label: "Eb4", finger: 2 },
      { id: "i5", left: 64, width: 14, top: 22, hand: "rh", label: "Ab4", finger: 5 },
      { id: "i6", left: 80, width: 15, top: 54, hand: "rh", label: "C4", finger: 1 },
      { id: "i7", left: 4, width: 22, top: 102, hand: "lh", label: "Ab3", finger: 1 },
      { id: "i8", left: 4, width: 22, top: 128, hand: "lh", label: "Ab2", finger: 5 },
      { id: "i9", left: 34, width: 24, top: 116, hand: "lh", label: "Eb3", finger: 2 },
      { id: "i10", left: 64, width: 31, top: 128, hand: "lh", label: "Ab2", finger: 5 },
    ],
  },
  concert: {
    name: "Biểu diễn",
    subtitle: "Giữ trọn hòa âm dày, câu chạy lót và sắc thái mạnh trong tầm với tự nhiên.",
    keyLabel: "Giữ nguyên (Ab)",
    difficulty: "8.9 / 10",
    comfort: "76 / 100",
    span: "≤ 15 bán âm",
    noteCount: "3.140 nốt (−4%)",
    notes: [
      { id: "c1", left: 4, width: 12, top: 10, hand: "rh", label: "C5", finger: 5 },
      { id: "c2", left: 4, width: 12, top: 32, hand: "rh", label: "Ab4", finger: 2 },
      { id: "c3", left: 18, width: 10, top: 22, hand: "rh", label: "Bb4", finger: 4 },
      { id: "c4", left: 30, width: 12, top: 14, hand: "rh", label: "C5", finger: 5 },
      { id: "c5", left: 44, width: 14, top: 40, hand: "rh", label: "G4", finger: 3 },
      { id: "c6", left: 60, width: 12, top: 18, hand: "rh", label: "C5", finger: 5 },
      { id: "c7", left: 74, width: 21, top: 30, hand: "rh", label: "Ab4", finger: 4 },
      { id: "c8", left: 4, width: 18, top: 96, hand: "lh", label: "Eb3", finger: 1 },
      { id: "c9", left: 4, width: 18, top: 130, hand: "lh", label: "Ab2", finger: 5 },
      { id: "c10", left: 26, width: 22, top: 112, hand: "lh", label: "C3", finger: 2 },
      { id: "c11", left: 52, width: 20, top: 130, hand: "lh", label: "Db2", finger: 5 },
      { id: "c12", left: 74, width: 21, top: 102, hand: "lh", label: "Eb3", finger: 1 },
    ],
  },
  vocal: {
    name: "Đệm hát",
    subtitle: "Lược bớt giai điệu chính để nhường không gian cho giọng hát, làm rõ hợp âm nền.",
    keyLabel: "Đệm giọng hát (Ab)",
    difficulty: "9.1 → 5.6 / 10",
    comfort: "88 / 100",
    span: "≤ 10 bán âm",
    noteCount: "1.690 nốt (−48%)",
    notes: [
      { id: "v1", left: 6, width: 22, top: 56, hand: "rh", label: "Eb4", finger: 3 },
      { id: "v2", left: 6, width: 22, top: 78, hand: "rh", label: "C4", finger: 1 },
      { id: "v3", left: 32, width: 24, top: 48, hand: "rh", label: "F4", finger: 4 },
      { id: "v4", left: 32, width: 24, top: 70, hand: "rh", label: "Db4", finger: 2 },
      { id: "v5", left: 60, width: 32, top: 56, hand: "rh", label: "Eb4", finger: 3 },
      { id: "v6", left: 6, width: 24, top: 120, hand: "lh", label: "Ab2", finger: 5 },
      { id: "v7", left: 32, width: 24, top: 130, hand: "lh", label: "Db2", finger: 5 },
      { id: "v8", left: 60, width: 32, top: 120, hand: "lh", label: "Eb2", finger: 5 },
    ],
  },
};

const SONGSCRIPTION_LINES = [
  { id: 1, time: "0:12.4 – 0:16.8", text: "Ánh chiều nghiêng qua phím đàn ngân vang giữa phố xưa", lang: "VI", conf: "98%" },
  { id: 2, time: "0:17.1 – 0:22.0", text: "夢ならばどれほどよかったでしょう", lang: "JA", conf: "97%" },
  { id: 3, time: "0:22.5 – 0:27.2", text: "Every quiet melody finds its way back home", lang: "EN", conf: "99%" },
];

const AUDIENCE_ITEMS = [
  {
    num: "01",
    icon: "piano" as const,
    title: "Người tự học Piano",
    body: "Không còn nản lòng trước bản nhạc quá khó. Đưa ngay bài hát yêu thích về trình độ Nhập môn ít phím đen, có sẵn số ngón tay 1–5 và chế độ chờ nốt dẫn dắt từng nhịp.",
  },
  {
    num: "02",
    icon: "score" as const,
    title: "Giáo viên & Học viện nhạc",
    body: "Chuẩn bị học liệu nhanh gấp 10 lần: tạo đồng thời 4 phiên bản theo trình độ học viên, xuất bản nhạc hai khuông chuẩn in ấn trong tích tắc và chia sẻ liên kết cho cả lớp.",
  },
  {
    num: "03",
    icon: "music" as const,
    title: "Ca sĩ Cover & Nhà sáng tạo",
    body: "Tạo bản Đệm hát gọn thoáng để nổi bật giọng ca, chỉnh sửa chi tiết từng nốt MIDI ngay trên web và tách lời karaoke đa ngôn ngữ chuẩn từng giây bằng Songscription AI.",
  },
];

const FEATURE_ITEMS = [
  {
    num: "01",
    icon: "layers" as const,
    title: "Chuyển soạn 4 Trình độ & Gợi ý ngón tay",
    body: "Tự động nhận diện giọng bài hát, chuyển về giọng ít phím đen cho người mới, điều chỉnh độ dày hợp âm theo 4 cấp độ và tính sẵn thế bấm ngón 1–5 theo cỡ bàn tay.",
    meta: "Nhập môn → Đệm hát · Cỡ tay Nhỏ / Vừa / Lớn · Chấm độ thoải mái",
  },
  {
    num: "02",
    icon: "edit" as const,
    title: "Chỉnh sửa nốt nhạc trực tiếp trên web",
    body: "Chuyển sang chế độ Chỉnh sửa ngay trong bản phối: kéo đổi cao độ, kéo mép đổi trường độ, nhấp đúp thêm nốt mới và dùng Tự sửa lỗi 1 chạm làm gọn nốt thừa.",
    meta: "Thêm / Xóa / Kéo nốt · Tự sửa lỗi 1 chạm · Khôi phục bản gốc",
  },
  {
    num: "03",
    icon: "piano" as const,
    title: "Đàn Piano 88 phím & Trợ lý luyện đàn",
    body: "Mở bản phối bằng 1 cú nhấp lên sân khấu Piano 88 phím âm thanh đại dương cầm. Hỗ trợ chế độ chờ bấm đúng nốt, tập chậm theo tốc độ mong muốn và kết nối đàn Piano điện.",
    meta: "Kết nối đàn Piano điện · Chế độ chờ nốt · Chấm điểm theo nhịp",
    highlight: true,
  },
  {
    num: "04",
    icon: "sparkle" as const,
    title: "Songscription — Tách lời & Karaoke đa ngôn ngữ",
    body: "Tự động tách sạch giọng hát khỏi nhạc nền, nhận diện lời bài hát đa ngôn ngữ (Việt, Nhật, Anh), đánh dấu câu cần rà soát và chạy chữ đồng bộ từng từ theo nhịp nhạc.",
    meta: "Việt · Anh · Nhật · Đồng bộ từng từ · Xuất LRC / SRT / TXT",
  },
  {
    num: "05",
    icon: "score" as const,
    title: "Bản nhạc 2 khuông & Chia sẻ 1 chạm",
    body: "Dựng bản nhạc hai khuông khóa Sol và khóa Fa kèm đầy đủ số ngón tay ngay tức thì, hiển thị sắc nét để in ấn và tạo liên kết cho học viên mở tập không cần tài khoản.",
    meta: "2 khuông chuẩn in ấn · Số ngón 1–5 · Link công khai",
  },
  {
    num: "06",
    icon: "chip" as const,
    title: "Xử lý đám mây nhanh gọn trên mọi máy",
    body: "Toàn bộ quá trình phân tích âm thanh và chuyển soạn diễn ra trên nền tảng đám mây bảo mật. Làm nhạc mượt mà trên laptop thông thường và đồng bộ thư viện mọi nơi.",
    meta: "Chạy ngay trên trình duyệt · Lưu trữ đám mây · Sẵn sàng lớp học",
  },
];

const WORKFLOW_STEPS = [
  {
    num: "01",
    title: "Nhập bản nhạc của bạn",
    body: "Tải lên tệp âm thanh (MP3, WAV, FLAC), tệp MIDI có sẵn hoặc dán liên kết bài hát. Hệ thống xử lý tự động trên đám mây và cập nhật tiến trình trực tiếp.",
  },
  {
    num: "02",
    title: "Cá nhân hóa theo trình độ",
    body: "Chọn 1 trong 4 trình độ chơi, chọn cỡ bàn tay để tự động gợi ý số ngón 1–5 và tinh chỉnh lại bất kỳ nốt nào theo ý muốn.",
  },
  {
    num: "03",
    title: "Luyện tập, in Sheet & chia sẻ",
    body: "Mở bản phối trên Đàn Piano 88 phím để tập cùng trợ lý chấm điểm, tải bản nhạc về in ấn hoặc gửi liên kết cho học viên và bạn bè.",
  },
];

const FAQ_ITEMS = [
  {
    q: "Người mới học chưa đọc thạo bản nhạc có dùng Harmony Auralis được không?",
    a: "Hoàn toàn được. Bạn chỉ cần chuyển bản nhạc sang trình độ Nhập môn (tự động đưa về giọng Đô trưởng / La thứ ít phím đen, gợi ý sẵn số ngón tay 1–5) rồi mở ngay trên Đàn Piano 88 phím ở chế độ Chờ nốt — đàn sẽ chờ bạn bấm đúng nốt rơi mới chạy tiếp.",
  },
  {
    q: "Harmony Auralis có kết nối được đàn Piano điện thật không?",
    a: "Có. Bạn chỉ cần cắm đàn Piano điện hoặc bàn phím rời qua cổng USB để luyện tập trực tiếp trên trình duyệt, hoặc bấm thử ngay bằng bàn phím máy tính và chuột mọi lúc.",
  },
  {
    q: "Tính năng tách lời có hỗ trợ tiếng Việt, tiếng Anh và tiếng Nhật không?",
    a: "Có. Hệ thống tự động tách sạch giọng hát khỏi nhạc nền, nhận diện chính xác lời bài hát và đồng bộ thời gian chuẩn từng chữ — xử lý mượt cả tiếng Việt, tiếng Nhật, tiếng Anh lẫn các bài hát song ngữ.",
  },
  {
    q: "Hệ thống Credit hoạt động ra sao nếu quá trình xử lý bị lỗi hoặc tôi bấm dừng?",
    a: "Tài khoản mới được tặng sẵn 10 credit để trải nghiệm. Nếu bạn bấm dừng giữa chừng hoặc quá trình xử lý gặp sự cố, hệ thống sẽ tự động hoàn lại toàn bộ credit đã tạm giữ cho lượt đó.",
  },
  {
    q: "Giáo viên và Trung tâm âm nhạc có thể dùng cho giảng dạy không?",
    a: "Có. Với gói Học viện, giáo viên và trung tâm có thể đưa lên các bản nhạc hợp pháp, tự động chuyển soạn thành 4 trình độ phù hợp từng học viên, gắn số ngón tay theo cỡ bàn tay, in bản nhạc 2 khuông sắc nét và gửi liên kết luyện tập trực tiếp cho cả lớp.",
  },
];

export function LandingPage() {
  const router = useRouter();
  const rootRef = useRef<HTMLDivElement>(null);

  const [authUser, setAuthUser] = useState<AuthUserSession | null>(() => loadAuthSession());
  const [scrollProgress, setScrollProgress] = useState(0);
  const [navElevated, setNavElevated] = useState(false);

  const [showcaseTab, setShowcaseTab] = useState<ShowcaseTab>("arrange");
  const [demoLevel, setDemoLevel] = useState<DemoLevel>("beginner");
  const [editorAutoFix, setEditorAutoFix] = useState(true);
  const [activeLyricId, setActiveLyricId] = useState(1);
  const [yearlyBilling, setYearlyBilling] = useState(true);
  const [openFaq, setOpenFaq] = useState<number | null>(0);
  const [mobileNavOpen, setMobileNavOpen] = useState(false);

  const isLoggedIn = Boolean(authUser?.access);
  const isAdmin = (authUser?.role || "").toUpperCase() === "ADMIN";
  const [fetchedPlan, setFetchedPlan] = useState<{ token: string; plan: PlanCode } | null>(null);
  const currentPlan: PlanCode | null = !isLoggedIn
    ? null
    : isAdmin
      ? "academy"
      : fetchedPlan && fetchedPlan.token === authUser?.access
        ? fetchedPlan.plan
        : null;
  const workspaceHref = isAdmin ? "/admin" : "/studio";
  const accountHref = isAdmin ? "/admin/account" : "/profile";
  const userHandle = authUser?.email ? authUser.email.split("@")[0] : "";
  const userInitial = authUser?.email ? authUser.email.trim()[0].toUpperCase() : "H";

  useEffect(() => {
    return subscribeAuthSession(() => setAuthUser(loadAuthSession()));
  }, []);

  useEffect(() => {
    const token = authUser?.access;
    if (!token || isAdmin) return;
    let cancelled = false;
    api
      .myUsage()
      .then((res) => {
        if (cancelled) return;
        const raw = (res.wallet?.plan || "free").toLowerCase();
        const normalized: PlanCode = raw === "pro" || raw === "academy" || raw === "free" ? raw : "free";
        setFetchedPlan({ token, plan: normalized });
      })
      .catch(() => {
        // Ignore offline/maintenance errors so landing page remains unaffected
      });
    return () => {
      cancelled = true;
    };
  }, [authUser?.access, isAdmin]);

  useEffect(() => {
    if (!mobileNavOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setMobileNavOpen(false);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [mobileNavOpen]);

  // Track scroll progress bar + subtle header elevation
  useEffect(() => {
    const el = rootRef.current;
    if (!el) return;
    let raf = 0;
    const onScroll = () => {
      if (raf) return;
      raf = window.requestAnimationFrame(() => {
        raf = 0;
        const max = Math.max(1, el.scrollHeight - el.clientHeight);
        setScrollProgress(Math.min(1, Math.max(0, el.scrollTop / max)));
        setNavElevated(el.scrollTop > 10);
      });
    };
    el.addEventListener("scroll", onScroll, { passive: true });
    return () => {
      el.removeEventListener("scroll", onScroll);
      if (raf) window.cancelAnimationFrame(raf);
    };
  }, []);

  // Scroll-triggered staggered section & row reveals
  useEffect(() => {
    const el = rootRef.current;
    if (!el) return;
    const targets = Array.from(el.querySelectorAll<HTMLElement>("[data-reveal]"));
    if (!targets.length) return;

    if (typeof IntersectionObserver === "undefined") {
      targets.forEach((node) => node.classList.add("is-visible"));
      return;
    }

    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) {
            entry.target.classList.add("is-visible");
            observer.unobserve(entry.target);
          }
        }
      },
      { root: el, rootMargin: "0px 0px -40px 0px", threshold: 0.08 },
    );

    targets.forEach((node) => observer.observe(node));
    return () => observer.disconnect();
  }, []);

  const go = useCallback(
    (to: string) => {
      router.push(to as Href);
    },
    [router],
  );

  const openWorkspace = useCallback(() => {
    if (isAdmin) {
      go("/admin");
    } else {
      go("/studio");
    }
  }, [go, isAdmin]);

  const handleLandingLogout = useCallback(() => {
    clearAuthSession();
    setAuthUser(null);
    setFetchedPlan(null);
    setMobileNavOpen(false);
  }, []);

  const currentPlanRank = currentPlan ? LANDING_PLAN_RANK[currentPlan] : -1;

  const startPlanCheckout = useCallback(
    (sku: string) => {
      const targetPlan: PlanCode | null = sku.startsWith("academy_")
        ? "academy"
        : sku.startsWith("pro_")
          ? "pro"
          : null;
      if (isLoggedIn && targetPlan && currentPlan && LANDING_PLAN_RANK[targetPlan] <= LANDING_PLAN_RANK[currentPlan]) {
        return;
      }
      const session = loadAuthSession();
      if (session?.access) {
        go(`/profile?tab=billing&sku=${encodeURIComponent(sku)}`);
      } else {
        go("/auth?mode=register");
      }
    },
    [go, isLoggedIn, currentPlan],
  );

  const scrollToSection = useCallback((id: string) => {
    setMobileNavOpen(false);
    const host = rootRef.current;
    const target = host?.querySelector<HTMLElement>(`#${id}`);
    if (target) {
      target.scrollIntoView({ behavior: "smooth", block: "start" });
      if (typeof window !== "undefined") {
        window.history.replaceState(null, "", `/#${id}`);
      }
    }
  }, []);

  const levelData = LEVEL_DEMOS[demoLevel];

  return (
    <div className="lp-root" ref={rootRef}>
      <div className="lp-ambient" aria-hidden="true">
        <div className="lp-ambient-glow" />
        <svg className="lp-staff-bg" viewBox="0 0 1440 280" fill="none" stroke="currentColor" strokeWidth="1.05">
          <path d="M0 78 Q 360 28, 720 78 T 1440 78" />
          <path d="M0 100 Q 360 50, 720 100 T 1440 100" />
          <path d="M0 122 Q 360 72, 720 122 T 1440 122" />
          <path d="M0 144 Q 360 94, 720 144 T 1440 144" />
          <path d="M0 166 Q 360 116, 720 166 T 1440 166" />
        </svg>
      </div>

      {/* Sticky Editorial Navigation */}
      <header className={`lp-nav ${navElevated ? "is-elevated" : ""}`}>
        <div className="lp-container lp-nav-inner">
          <button
            type="button"
            className="lp-brand"
            onClick={() => {
              rootRef.current?.scrollTo({ top: 0, behavior: "smooth" });
              if (typeof window !== "undefined" && window.location.hash) {
                window.history.replaceState(null, "", "/");
              }
            }}
            aria-label="Harmony Auralis — Lên đầu trang"
          >
            <img src="/images/harmony-auralis-logo.png" alt="Harmony Auralis" />
          </button>

          <nav className="lp-nav-links" aria-label="Điều hướng trang đích">
            <a
              href="#tinh-nang"
              onClick={(e) => {
                e.preventDefault();
                scrollToSection("tinh-nang");
              }}
            >
              Tính năng
            </a>
            <a
              href="#quy-trinh"
              onClick={(e) => {
                e.preventDefault();
                scrollToSection("quy-trinh");
              }}
            >
              Quy trình
            </a>
            <a
              href="#so-sanh"
              onClick={(e) => {
                e.preventDefault();
                scrollToSection("so-sanh");
              }}
            >
              So sánh
            </a>
            <a
              href="#bang-gia"
              onClick={(e) => {
                e.preventDefault();
                scrollToSection("bang-gia");
              }}
            >
              Bảng giá
            </a>
            <a
              href="#faq"
              onClick={(e) => {
                e.preventDefault();
                scrollToSection("faq");
              }}
            >
              Hỏi đáp
            </a>
          </nav>

          <div className="lp-nav-actions">
            {isLoggedIn ? (
              <>
                <button
                  type="button"
                  className="lp-account-link lp-nav-desktop-only"
                  onClick={() => go(accountHref)}
                  title={`${authUser?.email ?? ""} · Mở hồ sơ tài khoản`}
                >
                  <span className="lp-account-avatar" aria-hidden="true">
                    {userInitial}
                  </span>
                  <span>{userHandle}</span>
                </button>
                <button type="button" className="lp-btn lp-btn-primary lp-nav-cta" onClick={openWorkspace}>
                  {isAdmin ? "Quản trị" : "Mở Studio"}
                </button>
                <button
                  type="button"
                  className="lp-btn lp-btn-danger lp-nav-desktop-only"
                  onClick={handleLandingLogout}
                  title="Đăng xuất khỏi tài khoản hiện tại"
                >
                  <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                    <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" />
                    <polyline points="16 17 21 12 16 7" />
                    <line x1="21" y1="12" x2="9" y2="12" />
                  </svg>
                  <span>Đăng xuất</span>
                </button>
              </>
            ) : (
              <>
                <button type="button" className="lp-btn lp-btn-ghost lp-nav-desktop-only" onClick={() => go("/auth?mode=login")}>
                  Đăng nhập
                </button>
                <button type="button" className="lp-btn lp-btn-primary lp-nav-cta" onClick={() => go("/studio")}>
                  Mở Studio miễn phí
                </button>
              </>
            )}
            <button
              type="button"
              className={`lp-mobile-menu-btn ${mobileNavOpen ? "is-open" : ""}`}
              onClick={() => setMobileNavOpen((v) => !v)}
              aria-label={mobileNavOpen ? "Đóng menu điều hướng" : "Mở menu điều hướng"}
              aria-expanded={mobileNavOpen}
              aria-controls="lp-mobile-dropdown"
            >
              <span className="lp-hamburger" aria-hidden="true">
                <i />
                <i />
                <i />
              </span>
            </button>
          </div>
        </div>

        {/* Pure CSS Animated Hamburger Dropdown */}
        <div
          id="lp-mobile-dropdown"
          className={`lp-mobile-dropdown ${mobileNavOpen ? "is-open" : ""}`}
          aria-hidden={!mobileNavOpen}
        >
          <div className="lp-mobile-dropdown-inner">
            <nav className="lp-mobile-dropdown-links" aria-label="Điều hướng di động">
              <a href="#tinh-nang" tabIndex={mobileNavOpen ? 0 : -1} onClick={(e) => { e.preventDefault(); scrollToSection("tinh-nang"); }}>
                <span>Tính năng</span>
                <span className="lp-dd-arrow" aria-hidden="true">›</span>
              </a>
              <a href="#quy-trinh" tabIndex={mobileNavOpen ? 0 : -1} onClick={(e) => { e.preventDefault(); scrollToSection("quy-trinh"); }}>
                <span>Quy trình</span>
                <span className="lp-dd-arrow" aria-hidden="true">›</span>
              </a>
              <a href="#so-sanh" tabIndex={mobileNavOpen ? 0 : -1} onClick={(e) => { e.preventDefault(); scrollToSection("so-sanh"); }}>
                <span>So sánh</span>
                <span className="lp-dd-arrow" aria-hidden="true">›</span>
              </a>
              <a href="#bang-gia" tabIndex={mobileNavOpen ? 0 : -1} onClick={(e) => { e.preventDefault(); scrollToSection("bang-gia"); }}>
                <span>Bảng giá</span>
                <span className="lp-dd-arrow" aria-hidden="true">›</span>
              </a>
              <a href="#faq" tabIndex={mobileNavOpen ? 0 : -1} onClick={(e) => { e.preventDefault(); scrollToSection("faq"); }}>
                <span>Hỏi đáp</span>
                <span className="lp-dd-arrow" aria-hidden="true">›</span>
              </a>
            </nav>

            <div className="lp-mobile-dropdown-actions">
              {isLoggedIn ? (
                <>
                  <button
                    type="button"
                    className="lp-btn"
                    tabIndex={mobileNavOpen ? 0 : -1}
                    onClick={() => {
                      setMobileNavOpen(false);
                      go(accountHref);
                    }}
                  >
                    <span className="lp-account-avatar" aria-hidden="true">{userInitial}</span>
                    <span>{userHandle || "Hồ sơ"}</span>
                  </button>
                  <button
                    type="button"
                    className="lp-btn lp-btn-primary"
                    tabIndex={mobileNavOpen ? 0 : -1}
                    onClick={() => {
                      setMobileNavOpen(false);
                      openWorkspace();
                    }}
                  >
                    {isAdmin ? "Vào trang Quản trị" : "Mở Studio"}
                  </button>
                  <button
                    type="button"
                    className="lp-btn lp-btn-danger lp-dd-logout-full"
                    tabIndex={mobileNavOpen ? 0 : -1}
                    onClick={handleLandingLogout}
                  >
                    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                      <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" />
                      <polyline points="16 17 21 12 16 7" />
                      <line x1="21" y1="12" x2="9" y2="12" />
                    </svg>
                    <span>Đăng xuất</span>
                  </button>
                </>
              ) : (
                <>
                  <button
                    type="button"
                    className="lp-btn"
                    tabIndex={mobileNavOpen ? 0 : -1}
                    onClick={() => {
                      setMobileNavOpen(false);
                      go("/auth?mode=login");
                    }}
                  >
                    Đăng nhập
                  </button>
                  <button
                    type="button"
                    className="lp-btn lp-btn-primary"
                    tabIndex={mobileNavOpen ? 0 : -1}
                    onClick={() => {
                      setMobileNavOpen(false);
                      go("/studio");
                    }}
                  >
                    Mở Studio miễn phí
                  </button>
                </>
              )}
            </div>
          </div>
        </div>

        <div className="lp-scroll-progress" aria-hidden="true">
          <span style={{ transform: `scaleX(${scrollProgress})` }} />
        </div>
      </header>
      {mobileNavOpen && (
        <div
          className="lp-mobile-backdrop"
          aria-hidden="true"
          onClick={() => setMobileNavOpen(false)}
        />
      )}

      {/* Widescreen Conservatory Margin Rails (>= 1560px) */}
      <aside className="lp-margin-rail lp-margin-rail-left" aria-hidden="true">
        <span className="lp-rail-clef">𝄞</span>
        <span className="lp-rail-line" />
        <span className="lp-rail-label">HARMONY AURALIS · 88 PHÍM · 4 TRÌNH ĐỘ</span>
        <span className="lp-rail-line" />
        <span className="lp-rail-ticks">
          <i />
          <i />
          <i />
          <i />
        </span>
      </aside>

      <nav className="lp-margin-rail lp-margin-rail-right" aria-label="Mục lục nhanh theo cuộn trang">
        <span className="lp-rail-progress-track" aria-hidden="true">
          <span className="lp-rail-progress-fill" style={{ height: `${Math.round(scrollProgress * 100)}%` }} />
        </span>
        <div className="lp-rail-dots">
          <button
            type="button"
            className={scrollProgress < 0.14 ? "is-active" : ""}
            onClick={() => rootRef.current?.scrollTo({ top: 0, behavior: "smooth" })}
            title="Đầu trang"
            aria-label="Lên đầu trang"
          >
            <span>Đầu trang</span>
          </button>
          <button
            type="button"
            className={scrollProgress >= 0.14 && scrollProgress < 0.36 ? "is-active" : ""}
            onClick={() => scrollToSection("tinh-nang")}
            title="Tính năng"
            aria-label="Đi tới Tính năng"
          >
            <span>Tính năng</span>
          </button>
          <button
            type="button"
            className={scrollProgress >= 0.36 && scrollProgress < 0.54 ? "is-active" : ""}
            onClick={() => scrollToSection("quy-trinh")}
            title="Quy trình"
            aria-label="Đi tới Quy trình"
          >
            <span>Quy trình</span>
          </button>
          <button
            type="button"
            className={scrollProgress >= 0.54 && scrollProgress < 0.72 ? "is-active" : ""}
            onClick={() => scrollToSection("so-sanh")}
            title="So sánh"
            aria-label="Đi tới So sánh"
          >
            <span>So sánh</span>
          </button>
          <button
            type="button"
            className={scrollProgress >= 0.72 && scrollProgress < 0.88 ? "is-active" : ""}
            onClick={() => scrollToSection("bang-gia")}
            title="Bảng giá"
            aria-label="Đi tới Bảng giá"
          >
            <span>Bảng giá</span>
          </button>
          <button
            type="button"
            className={scrollProgress >= 0.88 ? "is-active" : ""}
            onClick={() => scrollToSection("faq")}
            title="Hỏi đáp"
            aria-label="Đi tới Hỏi đáp"
          >
            <span>Hỏi đáp</span>
          </button>
        </div>
        <span className="lp-rail-pct" aria-hidden="true">
          {String(Math.round(scrollProgress * 100)).padStart(2, "0")}%
        </span>
      </nav>

      {/* Hero Section */}
      <section className="lp-hero">
        <div className="lp-container">
          <div className="lp-hero-canvas">
            {/* Left Editorial Sheet-Music Motif (Desktop >= 1240px) */}
            <aside className="lp-hero-flank lp-hero-flank-left lp-enter lp-delay-4" aria-hidden="true">
              <div className="lp-flank-meta">
                <span>BẢN NHẠC 2 KHUÔNG</span>
                <b>C Major · 4/4</b>
              </div>
              <svg className="lp-flank-staff" viewBox="0 0 210 96" fill="none">
                <g stroke="currentColor" strokeOpacity="0.28" strokeWidth="1">
                  <line x1="6" y1="22" x2="204" y2="22" />
                  <line x1="6" y1="34" x2="204" y2="34" />
                  <line x1="6" y1="46" x2="204" y2="46" />
                  <line x1="6" y1="58" x2="204" y2="58" />
                  <line x1="6" y1="70" x2="204" y2="70" />
                  <line x1="112" y1="22" x2="112" y2="70" />
                </g>
                <g className="lp-flank-note-a">
                  <ellipse cx="42" cy="58" rx="6" ry="4.4" transform="rotate(-18 42 58)" fill="currentColor" />
                  <line x1="47.5" y1="56" x2="47.5" y2="24" stroke="currentColor" strokeWidth="1.4" />
                  <text x="39" y="16" fontSize="9.5" fontWeight="700" fill="currentColor">1</text>
                </g>
                <g className="lp-flank-note-b">
                  <ellipse cx="78" cy="46" rx="6" ry="4.4" transform="rotate(-18 78 46)" fill="currentColor" />
                  <line x1="83.5" y1="44" x2="83.5" y2="18" stroke="currentColor" strokeWidth="1.4" />
                  <text x="75" y="13" fontSize="9.5" fontWeight="700" fill="currentColor">3</text>
                </g>
                <g className="lp-flank-note-c">
                  <ellipse cx="138" cy="34" rx="6" ry="4.4" transform="rotate(-18 138 34)" fill="currentColor" />
                  <line x1="143.5" y1="32" x2="143.5" y2="14" stroke="currentColor" strokeWidth="1.4" />
                  <text x="135" y="10" fontSize="9.5" fontWeight="700" fill="currentColor">5</text>
                </g>
                <g className="lp-flank-note-d">
                  <ellipse cx="176" cy="40" rx="6" ry="4.4" transform="rotate(-18 176 40)" fill="currentColor" />
                  <line x1="181.5" y1="38" x2="181.5" y2="16" stroke="currentColor" strokeWidth="1.4" />
                  <text x="173" y="12" fontSize="9.5" fontWeight="700" fill="currentColor">4</text>
                </g>
                <path d="M47.5 24 L83.5 18" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" />
                <path d="M143.5 14 L181.5 16" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" />
              </svg>
              <div className="lp-flank-foot">
                <span>Ngón tay 1–5</span>
                <span>♩ = 92</span>
              </div>
            </aside>

            <div className="lp-hero-intro">
            <span className="lp-eyebrow lp-enter lp-delay-1">
              <span className="lp-eyebrow-dot" aria-hidden="true" />
              HARMONY AURALIS · AI PIANO &amp; MUSIC STUDIO
            </span>

            <h1 className="lp-hero-title lp-enter lp-delay-2">
              Biến mọi giai điệu thành <em>bản nhạc Piano</em> của riêng bạn.
            </h1>

            <p className="lp-hero-sub lp-enter lp-delay-3">
              Tự động chuyển soạn 4 trình độ kèm gợi ý ngón tay (1–5), chỉnh sửa trực tiếp từng nốt nhạc, tách lời
              karaoke đa ngôn ngữ và luyện tập ngay trên đàn Piano 88 phím — tất cả trên trình duyệt.
            </p>

            <div className="lp-hero-ctas lp-enter lp-delay-4">
              <button type="button" className="lp-btn lp-btn-primary lp-btn-lg" onClick={openWorkspace}>
                <Icon name="sparkle" size={17} />
                {isLoggedIn ? (isAdmin ? "Vào trang Quản trị" : "Vào Studio của tôi") : "Bắt đầu miễn phí ngay"}
              </button>
              <button type="button" className="lp-btn lp-btn-lg" onClick={() => go("/piano")}>
                <Icon name="piano" size={17} /> Thử Đàn Piano 88 phím
              </button>
            </div>

            <p className="lp-hero-footnote lp-enter lp-delay-4">
              {isLoggedIn
                ? `Đang đăng nhập với ${authUser?.email} · Sẵn sàng tiếp tục không gian làm việc của bạn`
                : "Tặng ngay 10 credit miễn phí khi tạo tài khoản · Không cần cài phần mềm · Hỗ trợ kết nối đàn Piano điện"}
            </p>
          </div>

            {/* Right Editorial Harmony & Acoustic Motif (Desktop >= 1240px) */}
            <aside className="lp-hero-flank lp-hero-flank-right lp-enter lp-delay-4" aria-hidden="true">
              <div className="lp-flank-meta">
                <span>HÒA ÂM &amp; PHỔ ÂM</span>
                <b>Grand Piano</b>
              </div>
              <div className="lp-flank-bars">
                <i style={{ height: "34%" }} />
                <i style={{ height: "62%" }} />
                <i style={{ height: "86%" }} />
                <i style={{ height: "52%" }} />
                <i style={{ height: "94%" }} />
                <i style={{ height: "70%" }} />
                <i style={{ height: "44%" }} />
                <i style={{ height: "78%" }} />
                <i style={{ height: "56%" }} />
                <i style={{ height: "38%" }} />
              </div>
              <div className="lp-flank-chords">
                <span className="is-on">Cmaj7</span>
                <span>Am7</span>
                <span>Fmaj7</span>
                <span>G7</span>
              </div>
              <div className="lp-flank-foot">
                <span>88 phím chuẩn</span>
                <span>Web MIDI</span>
              </div>
            </aside>
          </div>

          {/* Open Editorial Hairline Metrics Ledger (No Box / No Card) */}
          <div className="lp-metrics-ledger lp-enter lp-delay-5" role="list" aria-label="Năng lực cốt lõi">
            <div className="lp-metric-col" role="listitem">
              <strong>4 Trình độ</strong>
              <span>Nhập môn → Biểu diễn &amp; Đệm hát</span>
            </div>
            <div className="lp-metric-col" role="listitem">
              <strong>Ngón tay 1–5</strong>
              <span>Tự động gợi ý theo cỡ bàn tay</span>
            </div>
            <div className="lp-metric-col" role="listitem">
              <strong>Đàn 88 Phím</strong>
              <span>Luyện tập trực tiếp &amp; In bản nhạc</span>
            </div>
            <div className="lp-metric-col" role="listitem">
              <strong>Đa ngôn ngữ</strong>
              <span>Tách lời chuẩn Việt · Anh · Nhật</span>
            </div>
          </div>

          {/* Single Interactive Live Product Showcase Frame */}
          <div className="lp-stage lp-enter lp-delay-6" aria-label="Bản xem trước tương tác Harmony Auralis Studio">
            <div className="lp-stage-chrome">
              <div className="lp-stage-dots" aria-hidden="true">
                <i />
                <i />
                <i />
              </div>

              <div className="lp-stage-tabs" role="tablist" aria-label="Chuyển mô-đun trình diễn">
                <button
                  type="button"
                  role="tab"
                  aria-selected={showcaseTab === "arrange"}
                  className={showcaseTab === "arrange" ? "on" : ""}
                  onClick={() => setShowcaseTab("arrange")}
                >
                  4 Trình độ &amp; Ngón tay
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={showcaseTab === "editor"}
                  className={showcaseTab === "editor" ? "on" : ""}
                  onClick={() => setShowcaseTab("editor")}
                >
                  Chỉnh sửa MIDI
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={showcaseTab === "piano"}
                  className={showcaseTab === "piano" ? "on" : ""}
                  onClick={() => setShowcaseTab("piano")}
                >
                  Đàn Piano &amp; Coach
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={showcaseTab === "songscription"}
                  className={showcaseTab === "songscription" ? "on" : ""}
                  onClick={() => setShowcaseTab("songscription")}
                >
                  Songscription AI
                </button>
              </div>

              <span className="lp-stage-live">Tương tác trực tiếp</span>
            </div>

            <div className="lp-stage-body" key={showcaseTab}>
              {showcaseTab === "arrange" && (
                <div className="lp-stage-panel">
                  <div className="lp-demo-head">
                    <div className="lp-demo-title">
                      <h3>Chuyển soạn thông minh &amp; gợi ý ngón tay ({levelData.name})</h3>
                      <p>{levelData.subtitle}</p>
                    </div>
                    <div className="lp-level-tabs" role="group" aria-label="Chọn trình độ mẫu">
                      {(["beginner", "intermediate", "concert", "vocal"] as DemoLevel[]).map((lvl) => (
                        <button
                          key={lvl}
                          type="button"
                          className={demoLevel === lvl ? "on" : ""}
                          onClick={() => setDemoLevel(lvl)}
                        >
                          {LEVEL_DEMOS[lvl].name}
                        </button>
                      ))}
                    </div>
                  </div>

                  <div className="lp-roll-mock">
                    <div className="lp-roll-grid" aria-label="Minh họa phân tay và số ngón 1 đến 5">
                      <span className="lp-roll-playhead" aria-hidden="true" />
                      {levelData.notes.map((n, idx) => (
                        <div
                          key={n.id}
                          className={`lp-note-bar ${n.hand}`}
                          style={{
                            left: `${n.left}%`,
                            width: `${n.width}%`,
                            top: `${n.top}px`,
                            animationDelay: `${idx * 28}ms`,
                          }}
                        >
                          <span>{n.label}</span>
                          <span className="lp-finger-dot">{n.finger}</span>
                        </div>
                      ))}
                    </div>
                  </div>

                  <div className="lp-demo-stats">
                    <div className="lp-stat-cell accent">
                      <small>Giọng bài hát</small>
                      <strong>{levelData.keyLabel}</strong>
                    </div>
                    <div className="lp-stat-cell">
                      <small>Điểm độ khó</small>
                      <strong>{levelData.difficulty}</strong>
                    </div>
                    <div className="lp-stat-cell ok">
                      <small>Độ thoải mái bàn tay</small>
                      <strong>{levelData.comfort}</strong>
                    </div>
                    <div className="lp-stat-cell">
                      <small>Tầm với · Mật độ</small>
                      <strong>
                        {levelData.span} · {levelData.noteCount}
                      </strong>
                    </div>
                  </div>
                </div>
              )}

              {showcaseTab === "editor" && (
                <div className="lp-stage-panel">
                  <div className="lp-demo-head">
                    <div className="lp-demo-title">
                      <h3>Chỉnh sửa nốt nhạc trực tiếp ngay trong Piano &amp; Bản phối</h3>
                      <p>Kéo đổi cao độ, kéo mép đổi độ dài, nhấp đúp thêm nốt mới và bật Tự sửa lỗi 1 chạm.</p>
                    </div>
                    <div className="lp-level-tabs">
                      <button
                        type="button"
                        className={editorAutoFix ? "on" : ""}
                        onClick={() => setEditorAutoFix((v) => !v)}
                      >
                        ✦ Tự sửa lỗi: {editorAutoFix ? "Đang bật" : "Đang tắt"}
                      </button>
                    </div>
                  </div>

                  <div className="lp-roll-mock">
                    <div className="lp-roll-grid">
                      <span className="lp-roll-playhead" aria-hidden="true" />
                      <div className="lp-note-bar rh" style={{ left: "5%", width: "16%", top: "22px" }}>
                        <span>C5</span>
                      </div>
                      <div
                        className={`lp-note-bar ${editorAutoFix ? "fixed" : "rh"}`}
                        style={{ left: editorAutoFix ? "25%" : "23%", width: "15%", top: "46px" }}
                      >
                        <span>{editorAutoFix ? "A4 · Đã căn nhịp" : "A4 · Lệch nhịp"}</span>
                      </div>
                      <div
                        className={`lp-note-bar ${editorAutoFix ? "ghost" : "rh"}`}
                        style={{ left: "43%", width: "9%", top: "16px" }}
                      >
                        <span>{editorAutoFix ? "Bỏ rác" : "15ms"}</span>
                      </div>
                      <div className="lp-note-bar added" style={{ left: "55%", width: "17%", top: "34px" }}>
                        <span>+ G4 · Nốt mới</span>
                      </div>
                      <div className="lp-note-bar lh" style={{ left: "5%", width: "36%", top: "120px" }}>
                        <span>F3</span>
                      </div>
                      <div className="lp-note-bar lh" style={{ left: "46%", width: "44%", top: "106px" }}>
                        <span>C3 · Đã làm sạch pedal</span>
                      </div>
                    </div>
                  </div>

                  <div className="lp-demo-stats">
                    <div className="lp-stat-cell ok">
                      <small>Chất lượng bản MIDI</small>
                      <strong>{editorAutoFix ? "89 → 100 / 100" : "89 / 100"}</strong>
                    </div>
                    <div className="lp-stat-cell">
                      <small>Thao tác chỉnh tay</small>
                      <strong>Kéo · Đổi độ dài · Thêm nốt</strong>
                    </div>
                    <div className="lp-stat-cell">
                      <small>Chế độ lưu an toàn</small>
                      <strong>Lưu Take mới / Khôi phục gốc</strong>
                    </div>
                    <div className="lp-stat-cell accent">
                      <small>Nghe thử A/B</small>
                      <strong>So sánh Bản gốc ↔ Sau sửa</strong>
                    </div>
                  </div>
                </div>
              )}

              {showcaseTab === "piano" && (
                <div className="lp-stage-panel">
                  <LandingPianoCoachPreview onOpenFullPiano={() => go("/piano")} />
                </div>
              )}

              {showcaseTab === "songscription" && (
                <div className="lp-stage-panel lp-ss-mock">
                  <div className="lp-ss-lines" role="list" aria-label="Mẫu lời bài hát đồng bộ Songscription">
                    {SONGSCRIPTION_LINES.map((line) => (
                      <button
                        key={line.id}
                        type="button"
                        className={`lp-ss-line ${activeLyricId === line.id ? "on" : ""}`}
                        onClick={() => setActiveLyricId(line.id)}
                      >
                        <div>
                          <strong>{line.text}</strong>
                          <small>
                            {line.time} · Độ tin cậy {line.conf}
                          </small>
                        </div>
                        <span className="lp-ss-lang">{line.lang}</span>
                      </button>
                    ))}
                  </div>

                  <div className="lp-ss-aside">
                    <div>
                      <h4>Songscription Đa ngôn ngữ</h4>
                      <p>
                        Tự động tách sạch giọng hát khỏi nhạc nền, nhận diện chính xác từng câu chữ và đồng bộ thời gian
                        theo từng từ để hát karaoke, làm phụ đề hoặc học ngoại ngữ qua bài hát.
                      </p>
                      <p className="lp-ss-inline-meta">
                        Tiếng Việt · Anh · Nhật &nbsp;/&nbsp; Tách giọng hát sạch &nbsp;/&nbsp; Xuất LRC, SRT, TXT
                      </p>
                    </div>
                    <button type="button" className="lp-btn" onClick={() => go("/songscription")}>
                      Mở Songscription →
                    </button>
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>
      </section>

      {/* Audience Section — Open 3-Column Hairline Strip (No Floating Cards) */}
      <section className="lp-section lp-section-alt">
        <div className="lp-container">
          <div className="lp-section-head lp-split-head" data-reveal>
            <div>
              <span className="lp-kicker">DÀNH CHO AI?</span>
              <h2>Thiết kế cho từng hành trình âm nhạc</h2>
            </div>
            <p>
              Dù bạn mới chạm tay vào phím đàn hay đang giảng dạy tại học viện, Harmony Auralis đều thích nghi theo bàn
              tay và tốc độ của bạn.
            </p>
          </div>

          <div className="lp-audience-strip" data-reveal>
            {AUDIENCE_ITEMS.map((item) => (
              <article key={item.num} className="lp-audience-col">
                <div className="lp-audience-meta">
                  <span className="lp-editorial-num">{item.num}</span>
                  <span className="lp-icon-mark" aria-hidden="true">
                    <Icon name={item.icon} size={18} />
                  </span>
                </div>
                <h3>{item.title}</h3>
                <p>{item.body}</p>
              </article>
            ))}
          </div>
        </div>
      </section>

      {/* Core Features — Architectural Flush 2x3 Hairline Matrix (Zero Bento Cards) */}
      <section id="tinh-nang" className="lp-section">
        <div className="lp-container">
          <div className="lp-section-head lp-split-head" data-reveal>
            <div>
              <span className="lp-kicker">6 TÍNH NĂNG NỔI BẬT</span>
              <h2>Một phòng thu AI khép kín — từ bản thu đầu tiên đến lúc làm chủ phím đàn</h2>
            </div>
            <p>
              Không chỉ tách nốt thô, Harmony Auralis giải quyết trọn vẹn bài toán khó nhất của người chơi đàn: làm sao
              để bản nhạc thật sự <em>chơi được bằng đôi tay con người</em>.
            </p>
          </div>

          <div className="lp-feature-matrix" data-reveal>
            {FEATURE_ITEMS.map((feat) => (
              <article key={feat.num} className={`lp-feature-cell ${feat.highlight ? "is-accent" : ""}`}>
                <div className="lp-feature-head">
                  <span className="lp-icon-mark" aria-hidden="true">
                    <Icon name={feat.icon} size={18} />
                  </span>
                  <span className="lp-editorial-num">{feat.num}</span>
                </div>
                <h3>{feat.title}</h3>
                <p>{feat.body}</p>
                <span className="lp-feature-meta">{feat.meta}</span>
              </article>
            ))}
          </div>
        </div>
      </section>

      {/* 3-Step Workflow — Open Horizontal Timeline (No Boxes) */}
      <section id="quy-trinh" className="lp-section lp-section-alt">
        <div className="lp-container">
          <div className="lp-section-head centered" data-reveal>
            <span className="lp-kicker">QUY TRÌNH 3 BƯỚC</span>
            <h2>Từ ý tưởng âm nhạc đến lúc tự tin chơi trọn bài</h2>
            <p>Không cần cài phần mềm làm nhạc phức tạp hay sở hữu máy tính cấu hình cao.</p>
          </div>

          <div className="lp-timeline" data-reveal>
            <div className="lp-timeline-track" aria-hidden="true" />
            {WORKFLOW_STEPS.map((step) => (
              <article key={step.num} className="lp-timeline-step">
                <span className="lp-timeline-marker">{step.num}</span>
                <h3>{step.title}</h3>
                <p>{step.body}</p>
              </article>
            ))}
          </div>
        </div>
      </section>

      {/* Honest Positioning Comparison — Open Editorial Table */}
      <section id="so-sanh" className="lp-section">
        <div className="lp-container">
          <div className="lp-section-head lp-split-head" data-reveal>
            <div>
              <span className="lp-kicker">ĐỊNH VỊ KHÁC BIỆT</span>
              <h2>Vì sao người học và giáo viên chọn Harmony Auralis?</h2>
            </div>
            <p>Kết hợp sự tự do của công cụ chuyển nhạc AI với trải nghiệm luyện tập chuẩn học thuật.</p>
          </div>

          <div className="lp-compare-wrap" data-reveal>
            <table className="lp-compare">
              <thead>
                <tr>
                  <th>Năng lực cốt lõi</th>
                  <th className="is-brand">Harmony Auralis</th>
                  <th>Công cụ tách nhạc AI thông thường</th>
                  <th>App tập Piano thư viện cố định</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td>Tự do nhập bài hát / tệp MIDI của riêng bạn</td>
                  <td className="is-brand">
                    <span className="lp-check-yes">
                      <Icon name="check" size={15} /> Không giới hạn bài
                    </span>
                  </td>
                  <td className="lp-check-mid">Có</td>
                  <td className="lp-check-mid">Chỉ bài có sẵn</td>
                </tr>
                <tr>
                  <td>Chuyển soạn thích ứng 4 trình độ &amp; dịch giọng dễ chơi</td>
                  <td className="is-brand">
                    <span className="lp-check-yes">
                      <Icon name="check" size={15} /> Tự động 4 cấp độ
                    </span>
                  </td>
                  <td className="lp-check-mid">Chỉ xuất 1 bản thô</td>
                  <td className="lp-check-mid">Phải biên soạn tay</td>
                </tr>
                <tr>
                  <td>Gợi ý số ngón tay (1–5) theo cỡ bàn tay + Bản nhạc 2 khuông</td>
                  <td className="is-brand">
                    <span className="lp-check-yes">
                      <Icon name="check" size={15} /> Nhỏ / Vừa / Lớn
                    </span>
                  </td>
                  <td className="lp-check-mid">Không hỗ trợ</td>
                  <td className="lp-check-mid">Cố định 1 cỡ tay</td>
                </tr>
                <tr>
                  <td>Chỉnh sửa, thêm nốt &amp; tự sửa lỗi nốt nhạc ngay trên web</td>
                  <td className="is-brand">
                    <span className="lp-check-yes">
                      <Icon name="check" size={15} /> Chỉnh sửa trực tiếp
                    </span>
                  </td>
                  <td className="lp-check-mid">Cần cài phần mềm ngoài</td>
                  <td className="lp-check-mid">Không cho chỉnh sửa</td>
                </tr>
                <tr>
                  <td>Tích hợp Đàn Piano 88 phím chấm điểm + Tách lời đa ngôn ngữ</td>
                  <td className="is-brand">
                    <span className="lp-check-yes">
                      <Icon name="check" size={15} /> Tất cả trong 1
                    </span>
                  </td>
                  <td className="lp-check-mid">Không có luyện tập</td>
                  <td className="lp-check-mid">Không có tách lời AI</td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>
      </section>

      {/* Transparent Pricing — Unified Architectural 3-Column Ledger */}
      <section id="bang-gia" className="lp-section lp-section-alt">
        <div className="lp-container">
          <div className="lp-pricing-top" data-reveal>
            <div className="lp-section-head">
              <span className="lp-kicker">GÓI DỊCH VỤ &amp; CREDIT</span>
              <h2>Bắt đầu miễn phí, nâng cấp khi nhu cầu lớn hơn</h2>
              <p>Cơ chế Credit minh bạch — tự động hoàn lại credit nếu quá trình xử lý gặp sự cố hoặc bị hủy.</p>
            </div>

            <div className="lp-billing-toggle" role="group" aria-label="Chu kỳ thanh toán">
              <button
                type="button"
                className={!yearlyBilling ? "on" : ""}
                onClick={() => setYearlyBilling(false)}
              >
                Theo tháng
              </button>
              <button
                type="button"
                className={yearlyBilling ? "on" : ""}
                onClick={() => setYearlyBilling(true)}
              >
                Theo năm <span className="lp-save-tag">−20%</span>
              </button>
            </div>
          </div>

          <div className="lp-pricing-ledger" data-reveal>
            {(() => {
              const isFreeCurrent = isLoggedIn && currentPlan === "free";
              const isFreeIncluded = isLoggedIn && currentPlanRank > 0;
              const isProCurrent = isLoggedIn && currentPlan === "pro";
              const isProIncluded = isLoggedIn && currentPlanRank > 1;
              const isAcademyCurrent = isLoggedIn && currentPlan === "academy";
              const showProPopular = !isProCurrent && !isProIncluded;

              return (
                <>
                  <article className={`lp-price-col ${isFreeCurrent ? "is-current" : ""}`}>
                    <div>
                      <div className="lp-price-head">
                        <div className="lp-price-title-row">
                          <h3>Miễn phí</h3>
                          {isFreeCurrent && <span className="lp-current-tag">Gói hiện tại</span>}
                        </div>
                        <p>Dành cho người mới làm quen và tự luyện Piano tại nhà.</p>
                      </div>
                      <div className="lp-price-val">
                        <strong>0đ</strong>
                        <span>/ tháng</span>
                      </div>
                      <span className="lp-credit-tag">Tặng 10 credit dùng thử</span>
                      <ul className="lp-price-list">
                        <li>
                          <Icon name="check" size={15} /> Tập đàn Piano 88 phím, chỉnh nốt &amp; xuất bản nhạc tức thì
                        </li>
                        <li>
                          <Icon name="check" size={15} /> Chuyển soạn từng trình độ (4 cấp) &amp; gợi ý số ngón (1–5)
                        </li>
                        <li>
                          <Icon name="check" size={15} /> Tạo tối đa 2 phiên bản mỗi lượt · Hàng đợi tiêu chuẩn
                        </li>
                        <li>
                          <Icon name="check" size={15} /> 500 MB lưu trữ · 3 link chia sẻ · 2 bài tách lời Songscription
                        </li>
                      </ul>
                    </div>
                    {isFreeCurrent ? (
                      <button type="button" className="lp-btn lp-btn-current" disabled>
                        Gói hiện tại
                      </button>
                    ) : isFreeIncluded ? (
                      <button type="button" className="lp-btn" disabled>
                        Đã bao gồm
                      </button>
                    ) : (
                      <button
                        type="button"
                        className="lp-btn"
                        onClick={() => (isLoggedIn ? openWorkspace() : go("/auth?mode=register"))}
                      >
                        {isLoggedIn ? (isAdmin ? "Vào trang Quản trị" : "Mở Studio ngay") : "Tạo tài khoản miễn phí"}
                      </button>
                    )}
                  </article>

                  <article
                    className={`lp-price-col ${showProPopular ? "is-popular" : ""} ${isProCurrent ? "is-current" : ""}`}
                  >
                    <div>
                      <div className="lp-price-head">
                        <div className="lp-price-title-row">
                          <h3>Pro Studio</h3>
                          {isProCurrent ? (
                            <span className="lp-current-tag">Gói hiện tại</span>
                          ) : showProPopular ? (
                            <span className="lp-popular-tag">Phổ biến</span>
                          ) : null}
                        </div>
                        <p>Dành cho người chơi thường xuyên, ca sĩ cover và người sáng tạo nhạc.</p>
                      </div>
                      <div className="lp-price-val">
                        <strong>{yearlyBilling ? "119.000đ" : "149.000đ"}</strong>
                        <span>/ tháng</span>
                      </div>
                      <span className="lp-credit-tag">200 credit mỗi tháng</span>
                      <ul className="lp-price-list">
                        <li>
                          <Icon name="check" size={15} /> Bao gồm toàn bộ tính năng của gói Miễn phí
                        </li>
                        <li>
                          <Icon name="check" size={15} /> Ưu tiên hàng đợi xử lý cao &amp; tạo cùng lúc 3 phiên bản mỗi lượt
                        </li>
                        <li>
                          <Icon name="check" size={15} /> Tách lời &amp; đồng bộ karaoke đa ngôn ngữ không giới hạn
                        </li>
                        <li>
                          <Icon name="check" size={15} /> 2 GB lưu trữ thư viện &amp; chia sẻ link luyện tập không giới hạn
                        </li>
                      </ul>
                    </div>
                    {isProCurrent ? (
                      <button type="button" className="lp-btn lp-btn-current" disabled>
                        Gói hiện tại
                      </button>
                    ) : isProIncluded ? (
                      <button type="button" className="lp-btn" disabled>
                        Đã bao gồm trong Học viện
                      </button>
                    ) : (
                      <button
                        type="button"
                        className="lp-btn lp-btn-primary"
                        onClick={() => startPlanCheckout(yearlyBilling ? "pro_yearly" : "pro_monthly")}
                      >
                        {isLoggedIn ? "Nâng cấp Pro Studio" : "Bắt đầu với Pro"}
                      </button>
                    )}
                  </article>

                  <article className={`lp-price-col ${isAcademyCurrent ? "is-current" : ""}`}>
                    <div>
                      <div className="lp-price-head">
                        <div className="lp-price-title-row">
                          <h3>Học viện (Academy)</h3>
                          {isAcademyCurrent && <span className="lp-current-tag">Gói hiện tại</span>}
                        </div>
                        <p>Dành cho trung tâm âm nhạc, giảng viên và lớp học Piano.</p>
                      </div>
                      <div className="lp-price-val">
                        <strong>{yearlyBilling ? "550.000đ" : "690.000đ"}</strong>
                        <span>/ tháng</span>
                      </div>
                      <span className="lp-credit-tag">1.200 credit mỗi tháng</span>
                      <ul className="lp-price-list">
                        <li>
                          <Icon name="check" size={15} /> Bao gồm toàn bộ tính năng của gói Pro Studio + ưu tiên cao nhất
                        </li>
                        <li>
                          <Icon name="check" size={15} /> Tạo trọn bộ học liệu 4 trình độ &amp; 4 bản nhạc chỉ với 1 chạm
                        </li>
                        <li>
                          <Icon name="check" size={15} /> 10 GB lưu trữ thư viện giảng dạy &amp; chia sẻ không giới hạn
                        </li>
                        <li>
                          <Icon name="check" size={15} /> Đáp ứng chuẩn giảng dạy thương mại &amp; hỗ trợ kỹ thuật riêng
                        </li>
                      </ul>
                    </div>
                    {isAcademyCurrent ? (
                      <button type="button" className="lp-btn lp-btn-current" disabled>
                        Gói hiện tại
                      </button>
                    ) : (
                      <button
                        type="button"
                        className={`lp-btn ${currentPlan === "pro" ? "lp-btn-primary" : ""}`}
                        onClick={() => startPlanCheckout(yearlyBilling ? "academy_yearly" : "academy_monthly")}
                      >
                        {isLoggedIn ? "Nâng cấp gói Học viện" : "Đăng ký gói Học viện"}
                      </button>
                    )}
                  </article>
                </>
              );
            })()}
          </div>

          <p className="lp-pricing-note">
            Cần thêm lượt xử lý linh hoạt? Bạn cũng có thể nạp lẻ các gói Credit không hết hạn bất cứ lúc nào trong Hồ
            sơ (nạp lẻ chỉ cộng credit, không thay đổi gói hay quyền lợi gói hiện tại).
          </p>
        </div>
      </section>

      {/* FAQ — Clean Editorial Hairline Accordion (Zero Boxed Cards) */}
      <section id="faq" className="lp-section">
        <div className="lp-container lp-faq-layout" data-reveal>
          <div className="lp-section-head">
            <span className="lp-kicker">CÂU HỎI THƯỜNG GẶP</span>
            <h2>Giải đáp nhanh trước khi bạn bắt đầu</h2>
            <p>Những điều người mới học, ca sĩ cover và giáo viên âm nhạc thường quan tâm nhất.</p>
          </div>

          <div className="lp-faq-list">
            {FAQ_ITEMS.map((item, idx) => {
              const isOpen = openFaq === idx;
              return (
                <div key={item.q} className={`lp-faq-row ${isOpen ? "open" : ""}`}>
                  <button
                    type="button"
                    className="lp-faq-q"
                    aria-expanded={isOpen}
                    onClick={() => setOpenFaq(isOpen ? null : idx)}
                  >
                    <span>{item.q}</span>
                    <Icon name="chevron" size={17} />
                  </button>
                  <div className="lp-faq-panel" aria-hidden={!isOpen}>
                    <div className="lp-faq-panel-inner">
                      <p className="lp-faq-a">{item.a}</p>
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      </section>

      {/* Full-Bleed Dark Grand-Stage CTA Band (Not a Floating Rounded Box) */}
      <section className="lp-cta-band" data-reveal>
        <div className="lp-container lp-cta-inner">
          <div>
            <h2>Bản nhạc yêu thích của bạn chỉ cách một cú nhấp chuột.</h2>
            <p>
              {isLoggedIn
                ? "Quay lại không gian phòng thu để tiếp tục chuyển soạn, chỉnh nốt và luyện tập trên đàn Piano 88 phím."
                : "Mở Harmony Auralis ngay hôm nay để chuyển soạn, tinh chỉnh nốt và chạm tay vào phím đàn 88 phím miễn phí."}
            </p>
          </div>
          <div className="lp-cta-actions">
            <button type="button" className="lp-btn lp-btn-light lp-btn-lg" onClick={openWorkspace}>
              {isLoggedIn ? (isAdmin ? "Vào trang Quản trị" : "Mở Studio ngay") : "Mở Studio miễn phí"}
            </button>
            {isLoggedIn ? (
              <button
                type="button"
                className="lp-btn lp-btn-dark-outline lp-btn-lg"
                onClick={() => go(accountHref)}
              >
                Hồ sơ &amp; Gói dịch vụ
              </button>
            ) : (
              <button
                type="button"
                className="lp-btn lp-btn-dark-outline lp-btn-lg"
                onClick={() => go("/auth?mode=register")}
              >
                Đăng ký nhận 10 credit
              </button>
            )}
          </div>
        </div>
      </section>

      {/* Compact Editorial Footer */}
      <footer className="lp-footer">
        <div className="lp-container">
          <div className="lp-footer-grid">
            <div className="lp-footer-brand">
              <img src="/images/harmony-auralis-logo.png" alt="Harmony Auralis" />
              <p>
                Nền tảng AI Piano Studio toàn diện: chuyển soạn 4 trình độ, gợi ý số ngón tay, chỉnh sửa nốt nhạc trực
                tiếp, tách lời đa ngôn ngữ và luyện đàn 88 phím.
              </p>
            </div>

            <div className="lp-footer-col">
              <h4>Sản phẩm</h4>
              <ul>
                <li>
                  <button type="button" onClick={() => go("/studio")}>
                    Tạo bản nhạc mới
                  </button>
                </li>
                <li>
                  <button type="button" onClick={() => go("/piano")}>
                    Đàn Piano 88 phím
                  </button>
                </li>
                <li>
                  <button type="button" onClick={() => go("/songscription")}>
                    Songscription
                  </button>
                </li>
                <li>
                  <button type="button" onClick={() => go("/projects")}>
                    Thư viện dự án
                  </button>
                </li>
              </ul>
            </div>

            <div className="lp-footer-col">
              <h4>Tài khoản</h4>
              <ul>
                {!isLoggedIn && (
                  <>
                    <li>
                      <button type="button" onClick={() => go("/auth?mode=register")}>
                        Đăng ký miễn phí
                      </button>
                    </li>
                    <li>
                      <button type="button" onClick={() => go("/auth?mode=login")}>
                        Đăng nhập
                      </button>
                    </li>
                  </>
                )}
                <li>
                  <button type="button" onClick={() => go(accountHref)}>
                    Hồ sơ &amp; Ví Credit
                  </button>
                </li>
                {isLoggedIn && (
                  <li>
                    <button type="button" onClick={() => go(workspaceHref)}>
                      {isAdmin ? "Trang Quản trị" : "Không gian Studio"}
                    </button>
                  </li>
                )}
              </ul>
            </div>

            <div className="lp-footer-col">
              <h4>Khám phá</h4>
              <ul>
                <li>
                  <a
                    href="#tinh-nang"
                    onClick={(e) => {
                      e.preventDefault();
                      scrollToSection("tinh-nang");
                    }}
                  >
                    Chuyển soạn 4 trình độ
                  </a>
                </li>
                <li>
                  <a
                    href="#bang-gia"
                    onClick={(e) => {
                      e.preventDefault();
                      scrollToSection("bang-gia");
                    }}
                  >
                    Gói dịch vụ &amp; Bảng giá
                  </a>
                </li>
                <li>
                  <a
                    href="#faq"
                    onClick={(e) => {
                      e.preventDefault();
                      scrollToSection("faq");
                    }}
                  >
                    Câu hỏi thường gặp
                  </a>
                </li>
              </ul>
            </div>
          </div>

          <div className="lp-footer-bottom">
            <span>© 2026 Harmony Auralis Studio. Crafted for the way you make music.</span>
            <span>Phòng thu Piano trực tuyến cho người yêu nhạc &amp; giáo dục</span>
          </div>
        </div>
      </footer>
    </div>
  );
}
