import { useRouter, type Href } from "expo-router";
import { useCallback, useRef, useState } from "react";
import { loadAuthSession } from "../../auth/api";
import { Icon } from "../../../components/ui/StudioIcon";
import "../styles/landing.css";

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
      { id: "b1", left: 4, width: 16, top: 24, hand: "rh", label: "G4", finger: 5 },
      { id: "b2", left: 22, width: 14, top: 44, hand: "rh", label: "E4", finger: 3 },
      { id: "b3", left: 38, width: 18, top: 34, hand: "rh", label: "F4", finger: 4 },
      { id: "b4", left: 58, width: 16, top: 54, hand: "rh", label: "D4", finger: 2 },
      { id: "b5", left: 76, width: 19, top: 64, hand: "rh", label: "C4", finger: 1 },
      { id: "b6", left: 4, width: 30, top: 118, hand: "lh", label: "C3", finger: 5 },
      { id: "b7", left: 38, width: 32, top: 132, hand: "lh", label: "G2", finger: 5 },
      { id: "b8", left: 74, width: 21, top: 118, hand: "lh", label: "C3", finger: 1 },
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
      { id: "i1", left: 4, width: 14, top: 18, hand: "rh", label: "Ab4", finger: 5 },
      { id: "i2", left: 20, width: 12, top: 38, hand: "rh", label: "F4", finger: 3 },
      { id: "i3", left: 34, width: 14, top: 28, hand: "rh", label: "G4", finger: 4 },
      { id: "i4", left: 50, width: 12, top: 48, hand: "rh", label: "Eb4", finger: 2 },
      { id: "i5", left: 64, width: 14, top: 24, hand: "rh", label: "Ab4", finger: 5 },
      { id: "i6", left: 80, width: 15, top: 56, hand: "rh", label: "C4", finger: 1 },
      { id: "i7", left: 4, width: 22, top: 108, hand: "lh", label: "Ab3", finger: 1 },
      { id: "i8", left: 4, width: 22, top: 134, hand: "lh", label: "Ab2", finger: 5 },
      { id: "i9", left: 34, width: 24, top: 122, hand: "lh", label: "Eb3", finger: 2 },
      { id: "i10", left: 64, width: 31, top: 134, hand: "lh", label: "Ab2", finger: 5 },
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
      { id: "c1", left: 4, width: 12, top: 12, hand: "rh", label: "C5", finger: 5 },
      { id: "c2", left: 4, width: 12, top: 34, hand: "rh", label: "Ab4", finger: 2 },
      { id: "c3", left: 18, width: 10, top: 24, hand: "rh", label: "Bb4", finger: 4 },
      { id: "c4", left: 30, width: 12, top: 16, hand: "rh", label: "C5", finger: 5 },
      { id: "c5", left: 44, width: 14, top: 42, hand: "rh", label: "G4", finger: 3 },
      { id: "c6", left: 60, width: 12, top: 20, hand: "rh", label: "C5", finger: 5 },
      { id: "c7", left: 74, width: 21, top: 32, hand: "rh", label: "Ab4", finger: 4 },
      { id: "c8", left: 4, width: 18, top: 102, hand: "lh", label: "Eb3", finger: 1 },
      { id: "c9", left: 4, width: 18, top: 136, hand: "lh", label: "Ab2", finger: 5 },
      { id: "c10", left: 26, width: 22, top: 118, hand: "lh", label: "C3", finger: 2 },
      { id: "c11", left: 52, width: 20, top: 136, hand: "lh", label: "Db2", finger: 5 },
      { id: "c12", left: 74, width: 21, top: 108, hand: "lh", label: "Eb3", finger: 1 },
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
      { id: "v1", left: 6, width: 22, top: 60, hand: "rh", label: "Eb4", finger: 3 },
      { id: "v2", left: 6, width: 22, top: 82, hand: "rh", label: "C4", finger: 1 },
      { id: "v3", left: 32, width: 24, top: 52, hand: "rh", label: "F4", finger: 4 },
      { id: "v4", left: 32, width: 24, top: 74, hand: "rh", label: "Db4", finger: 2 },
      { id: "v5", left: 60, width: 32, top: 60, hand: "rh", label: "Eb4", finger: 3 },
      { id: "v6", left: 6, width: 24, top: 126, hand: "lh", label: "Ab2", finger: 5 },
      { id: "v7", left: 32, width: 24, top: 136, hand: "lh", label: "Db2", finger: 5 },
      { id: "v8", left: 60, width: 32, top: 126, hand: "lh", label: "Eb2", finger: 5 },
    ],
  },
};

const WHITE_KEYS = [
  { label: "C4", midi: 60 },
  { label: "D4", midi: 62 },
  { label: "E4", midi: 64 },
  { label: "F4", midi: 65 },
  { label: "G4", midi: 67 },
  { label: "A4", midi: 69 },
  { label: "B4", midi: 71 },
  { label: "C5", midi: 72 },
  { label: "D5", midi: 74 },
  { label: "E5", midi: 76 },
  { label: "F5", midi: 77 },
  { label: "G5", midi: 79 },
  { label: "A5", midi: 81 },
  { label: "B5", midi: 83 },
];

const BLACK_KEYS = [
  { label: "C♯4", midi: 61, leftPct: 4.8 },
  { label: "D♯4", midi: 63, leftPct: 12.1 },
  { label: "F♯4", midi: 66, leftPct: 26.3 },
  { label: "G♯4", midi: 68, leftPct: 33.5 },
  { label: "A♯4", midi: 70, leftPct: 40.7 },
  { label: "C♯5", midi: 73, leftPct: 54.9 },
  { label: "D♯5", midi: 75, leftPct: 62.1 },
  { label: "F♯5", midi: 78, leftPct: 76.3 },
  { label: "G♯5", midi: 80, leftPct: 83.5 },
  { label: "A♯5", midi: 82, leftPct: 90.7 },
];

const SONGSCRIPTION_LINES = [
  { id: 1, time: "0:12.4 – 0:16.8", text: "Ánh chiều nghiêng qua phím đàn ngân vang giữa phố xưa", lang: "VI", conf: "98%" },
  { id: 2, time: "0:17.1 – 0:22.0", text: "夢ならばどれほどよかったでしょう", lang: "JA", conf: "97%" },
  { id: 3, time: "0:22.5 – 0:27.2", text: "Every quiet melody finds its way back home", lang: "EN", conf: "99%" },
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
    a: "Tài khoản mới được tặng sẵn 100 credit để trải nghiệm. Nếu bạn bấm dừng giữa chừng hoặc quá trình xử lý gặp sự cố, hệ thống sẽ tự động hoàn lại toàn bộ credit đã tạm giữ cho lượt đó.",
  },
  {
    q: "Giáo viên và Trung tâm âm nhạc có thể dùng cho giảng dạy không?",
    a: "Có. Với gói Học viện, giáo viên và trung tâm có thể đưa lên các bản nhạc hợp pháp, tự động chuyển soạn thành 4 trình độ phù hợp từng học viên, gắn số ngón tay theo cỡ bàn tay, in bản nhạc 2 khuông sắc nét và gửi liên kết luyện tập trực tiếp cho cả lớp.",
  },
];

export function LandingPage() {
  const router = useRouter();
  const rootRef = useRef<HTMLDivElement>(null);
  const audioCtxRef = useRef<AudioContext | null>(null);

  const [showcaseTab, setShowcaseTab] = useState<ShowcaseTab>("arrange");
  const [demoLevel, setDemoLevel] = useState<DemoLevel>("beginner");
  const [editorAutoFix, setEditorAutoFix] = useState(true);
  const [activeMidi, setActiveMidi] = useState<number | null>(null);
  const [lastPlayedLabel, setLastPlayedLabel] = useState("Nhấn phím đàn bên trên để nghe thử âm Piano");
  const [activeLyricId, setActiveLyricId] = useState(1);
  const [yearlyBilling, setYearlyBilling] = useState(true);
  const [openFaq, setOpenFaq] = useState<number | null>(0);

  const go = useCallback(
    (to: string) => {
      router.push(to as Href);
    },
    [router],
  );

  const startPlanCheckout = useCallback(
    (sku: string) => {
      const session = loadAuthSession();
      if (session?.access) {
        go(`/profile?tab=billing&sku=${encodeURIComponent(sku)}`);
      } else {
        go("/auth?mode=register");
      }
    },
    [go],
  );

  const scrollToSection = useCallback((id: string) => {
    const host = rootRef.current;
    const target = host?.querySelector<HTMLElement>(`#${id}`);
    if (target) {
      target.scrollIntoView({ behavior: "smooth", block: "start" });
      if (typeof window !== "undefined") {
        window.history.replaceState(null, "", `/#${id}`);
      }
    }
  }, []);

  const playDemoKey = useCallback((midi: number, label: string) => {
    setActiveMidi(midi);
    setLastPlayedLabel(`Đang phát: ${label} · MIDI ${midi}`);
    window.setTimeout(() => {
      setActiveMidi((cur) => (cur === midi ? null : cur));
    }, 260);

    try {
      const AudioCtor =
        window.AudioContext || (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
      if (!AudioCtor) return;
      if (!audioCtxRef.current) audioCtxRef.current = new AudioCtor();
      const ctx = audioCtxRef.current;
      if (ctx.state === "suspended") void ctx.resume();

      const now = ctx.currentTime;
      const freq = 440 * Math.pow(2, (midi - 69) / 12);

      const gain = ctx.createGain();
      gain.gain.setValueAtTime(0.001, now);
      gain.gain.exponentialRampToValueAtTime(0.18, now + 0.014);
      gain.gain.exponentialRampToValueAtTime(0.0008, now + 1.05);
      gain.connect(ctx.destination);

      const osc1 = ctx.createOscillator();
      osc1.type = "triangle";
      osc1.frequency.setValueAtTime(freq, now);
      osc1.connect(gain);

      const osc2 = ctx.createOscillator();
      const harmonicGain = ctx.createGain();
      harmonicGain.gain.setValueAtTime(0.06, now);
      harmonicGain.gain.exponentialRampToValueAtTime(0.0005, now + 0.5);
      osc2.type = "sine";
      osc2.frequency.setValueAtTime(freq * 2, now);
      osc2.connect(harmonicGain);
      harmonicGain.connect(ctx.destination);

      osc1.start(now);
      osc2.start(now);
      osc1.stop(now + 1.1);
      osc2.stop(now + 0.55);
    } catch {
      // Audio playback is optional enhancement
    }
  }, []);

  const levelData = LEVEL_DEMOS[demoLevel];

  return (
    <div className="lp-root" ref={rootRef}>
      <div className="lp-ambient" aria-hidden="true">
        <svg className="lp-staff-bg" viewBox="0 0 1440 320" fill="none" stroke="currentColor" strokeWidth="1.1">
          <path d="M0 95 Q 360 45, 720 95 T 1440 95" />
          <path d="M0 118 Q 360 68, 720 118 T 1440 118" />
          <path d="M0 141 Q 360 91, 720 141 T 1440 141" />
          <path d="M0 164 Q 360 114, 720 164 T 1440 164" />
          <path d="M0 187 Q 360 137, 720 187 T 1440 187" />
        </svg>
      </div>

      {/* Sticky Editorial Header */}
      <header className="lp-nav">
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
            <button type="button" className="lp-btn lp-btn-ghost" onClick={() => go("/auth?mode=login")}>
              Đăng nhập
            </button>
            <button type="button" className="lp-btn lp-btn-primary" onClick={() => go("/studio")}>
              Mở Studio miễn phí
            </button>
          </div>
        </div>
      </header>

      {/* Hero Section */}
      <section className="lp-hero">
        <div className="lp-container">
          <span className="lp-eyebrow">
            <span className="lp-eyebrow-dot" aria-hidden="true" />
            HARMONY AURALIS · AI PIANO &amp; MUSIC STUDIO
          </span>

          <h1 className="lp-hero-title">
            Biến mọi giai điệu thành <em>bản nhạc Piano</em> của riêng bạn.
          </h1>

          <p className="lp-hero-sub">
            Tự động chuyển soạn 4 trình độ kèm gợi ý ngón tay (1–5), chỉnh sửa trực tiếp từng nốt nhạc, tách lời karaoke
            đa ngôn ngữ và luyện tập ngay trên đàn Piano 88 phím — tất cả trên trình duyệt.
          </p>

          <div className="lp-hero-ctas">
            <button type="button" className="lp-btn lp-btn-primary lp-btn-lg" onClick={() => go("/studio")}>
              <Icon name="sparkle" size={18} /> Bắt đầu miễn phí ngay
            </button>
            <button type="button" className="lp-btn lp-btn-lg" onClick={() => go("/piano")}>
              <Icon name="piano" size={18} /> Thử Đàn Piano 88 phím
            </button>
          </div>

          <p className="lp-hero-footnote">
            Tặng ngay 100 credit miễn phí khi tạo tài khoản · Không cần cài phần mềm · Hỗ trợ kết nối đàn Piano điện
          </p>

          <div className="lp-metrics-strip" role="list" aria-label="Năng lực cốt lõi">
            <div className="lp-metric-item" role="listitem">
              <strong>4 Trình độ</strong>
              <span>Nhập môn → Biểu diễn &amp; Đệm hát</span>
            </div>
            <div className="lp-metric-item" role="listitem">
              <strong>Ngón tay 1–5</strong>
              <span>Tự động gợi ý theo cỡ bàn tay</span>
            </div>
            <div className="lp-metric-item" role="listitem">
              <strong>Đàn 88 Phím</strong>
              <span>Luyện tập trực tiếp &amp; In bản nhạc</span>
            </div>
            <div className="lp-metric-item" role="listitem">
              <strong>Đa ngôn ngữ</strong>
              <span>Tách lời chuẩn Việt · Anh · Nhật</span>
            </div>
          </div>

          {/* Interactive Live Product Showcase Stage */}
          <div className="lp-stage" aria-label="Bản xem trước tương tác Harmony Auralis Studio">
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

              <span className="lp-stage-live-pill">Tương tác trực tiếp</span>
            </div>

            <div className="lp-stage-body">
              {showcaseTab === "arrange" && (
                <div>
                  <div className="lp-demo-head">
                    <div className="lp-demo-title">
                      <h3>Chuyển soạn thông minh &amp; gợi ý ngón tay ({levelData.name})</h3>
                      <p>{levelData.subtitle}</p>
                    </div>
                    <div className="lp-level-pills" role="group" aria-label="Chọn trình độ mẫu">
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
                      {levelData.notes.map((n) => (
                        <div
                          key={n.id}
                          className={`lp-note-bar ${n.hand}`}
                          style={{ left: `${n.left}%`, width: `${n.width}%`, top: `${n.top}px` }}
                        >
                          <span>{n.label}</span>
                          <span className="lp-finger-dot">{n.finger}</span>
                        </div>
                      ))}
                    </div>
                  </div>

                  <div className="lp-demo-stats">
                    <div className="lp-stat-box accent">
                      <small>Giọng bài hát</small>
                      <strong>{levelData.keyLabel}</strong>
                    </div>
                    <div className="lp-stat-box">
                      <small>Điểm độ khó</small>
                      <strong>{levelData.difficulty}</strong>
                    </div>
                    <div className="lp-stat-box ok">
                      <small>Độ thoải mái bàn tay</small>
                      <strong>{levelData.comfort}</strong>
                    </div>
                    <div className="lp-stat-box">
                      <small>Tầm với · Mật độ</small>
                      <strong>
                        {levelData.span} · {levelData.noteCount}
                      </strong>
                    </div>
                  </div>
                </div>
              )}

              {showcaseTab === "editor" && (
                <div>
                  <div className="lp-demo-head">
                    <div className="lp-demo-title">
                      <h3>Chỉnh sửa nốt nhạc trực tiếp ngay trong Piano &amp; Bản phối</h3>
                      <p>Kéo đổi cao độ, kéo mép đổi độ dài, nhấp đúp thêm nốt mới và bật Tự sửa lỗi 1 chạm.</p>
                    </div>
                    <div className="lp-level-pills">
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
                      <div className="lp-note-bar rh" style={{ left: "5%", width: "16%", top: "24px" }}>
                        <span>C5</span>
                      </div>
                      <div
                        className={`lp-note-bar ${editorAutoFix ? "fixed" : "rh"}`}
                        style={{ left: editorAutoFix ? "25%" : "23%", width: "15%", top: "48px" }}
                      >
                        <span>{editorAutoFix ? "A4 · Đã căn nhịp" : "A4 · Lệch nhịp"}</span>
                      </div>
                      <div
                        className={`lp-note-bar ${editorAutoFix ? "ghost" : "rh"}`}
                        style={{ left: "43%", width: "9%", top: "18px" }}
                      >
                        <span>{editorAutoFix ? "Bỏ rác" : "15ms"}</span>
                      </div>
                      <div className="lp-note-bar added" style={{ left: "55%", width: "17%", top: "36px" }}>
                        <span>+ G4 · Nốt mới</span>
                      </div>
                      <div className="lp-note-bar lh" style={{ left: "5%", width: "36%", top: "126px" }}>
                        <span>F3</span>
                      </div>
                      <div className="lp-note-bar lh" style={{ left: "46%", width: "44%", top: "112px" }}>
                        <span>C3 · Đã làm sạch pedal</span>
                      </div>
                    </div>
                  </div>

                  <div className="lp-demo-stats">
                    <div className="lp-stat-box ok">
                      <small>Chất lượng bản MIDI</small>
                      <strong>{editorAutoFix ? "89 → 100 / 100" : "89 / 100"}</strong>
                    </div>
                    <div className="lp-stat-box">
                      <small>Thao tác chỉnh tay</small>
                      <strong>Kéo · Đổi độ dài · Thêm nốt</strong>
                    </div>
                    <div className="lp-stat-box">
                      <small>Chế độ lưu an toàn</small>
                      <strong>Lưu Take mới / Khôi phục gốc</strong>
                    </div>
                    <div className="lp-stat-box accent">
                      <small>Nghe thử A/B</small>
                      <strong>So sánh Bản gốc ↔ Sau sửa</strong>
                    </div>
                  </div>
                </div>
              )}

              {showcaseTab === "piano" && (
                <div className="lp-piano-stage">
                  <div className="lp-piano-stage-top">
                    <div>
                      <h4>Đàn Piano 88 phím &amp; AI Piano Coach</h4>
                      <span>Hỗ trợ chế độ chờ nốt (Wait Mode), luyện tay trái/phải và chấm điểm thời gian thực</span>
                    </div>
                    <div className="lp-coach-pills">
                      <span className="lp-coach-pill hi">96% Chính xác</span>
                      <span className="lp-coach-pill">Chuỗi 24 nốt</span>
                      <span className="lp-coach-pill">Tốc độ 0.85x</span>
                    </div>
                  </div>

                  <div className="lp-waterfall-preview" aria-hidden="true">
                    <div className="lp-fall-bar lh" style={{ left: "7.5%", top: "14px", height: "42px" }} />
                    <div className="lp-fall-bar lh" style={{ left: "21.8%", top: "34px", height: "38px" }} />
                    <div className="lp-fall-bar" style={{ left: "50.3%", top: "8px", height: "36px" }} />
                    <div className="lp-fall-bar" style={{ left: "64.6%", top: "42px", height: "34px" }} />
                    <div className="lp-fall-bar" style={{ left: "78.8%", top: "20px", height: "44px" }} />
                  </div>

                  <div className="lp-mini-keyboard" role="group" aria-label="Bàn phím Piano tương tác thử âm">
                    {WHITE_KEYS.map((k) => (
                      <button
                        key={k.midi}
                        type="button"
                        className={`lp-white-key ${activeMidi === k.midi ? "active" : ""}`}
                        onMouseDown={() => playDemoKey(k.midi, k.label)}
                        onClick={() => playDemoKey(k.midi, k.label)}
                      >
                        {k.label}
                      </button>
                    ))}
                    {BLACK_KEYS.map((k) => (
                      <button
                        key={k.midi}
                        type="button"
                        className={`lp-black-key ${activeMidi === k.midi ? "active" : ""}`}
                        style={{ left: `${k.leftPct}%` }}
                        aria-label={`Phím ${k.label}`}
                        onMouseDown={(e) => {
                          e.stopPropagation();
                          playDemoKey(k.midi, k.label);
                        }}
                      />
                    ))}
                  </div>

                  <div className="lp-piano-hint">
                    <span>{lastPlayedLabel}</span>
                    <button
                      type="button"
                      className="lp-btn lp-btn-dark-outline"
                      onClick={() => go("/piano")}
                    >
                      Mở toàn bộ 88 phím →
                    </button>
                  </div>
                </div>
              )}

              {showcaseTab === "songscription" && (
                <div className="lp-ss-mock">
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

                  <div className="lp-ss-meta-card">
                    <div>
                      <h4>Songscription Đa ngôn ngữ</h4>
                      <p>
                        Tự động tách sạch giọng hát khỏi nhạc nền, nhận diện chính xác từng câu chữ và đồng bộ thời gian
                        theo từng từ để hát karaoke, làm phụ đề hoặc học ngoại ngữ qua bài hát.
                      </p>
                    </div>
                    <div className="lp-ss-badges">
                      <span>Tiếng Việt · Anh · Nhật</span>
                      <span>Tách giọng hát sạch</span>
                      <span>Xuất lời karaoke &amp; phụ đề</span>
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

      {/* Audience Section */}
      <section className="lp-section lp-section-alt">
        <div className="lp-container">
          <div className="lp-section-head centered">
            <span className="lp-kicker">DÀNH CHO AI?</span>
            <h2>Thiết kế cho từng hành trình âm nhạc</h2>
            <p>Dù bạn mới chạm tay vào phím đàn hay đang giảng dạy tại học viện, Harmony Auralis đều thích nghi theo bạn.</p>
          </div>

          <div className="lp-audience-grid">
            <article className="lp-audience-card">
              <div className="lp-icon-badge">
                <Icon name="piano" size={22} />
              </div>
              <h3>Người tự học Piano</h3>
              <p>
                Không còn nản lòng trước bản nhạc quá khó. Đưa ngay bài hát yêu thích về trình độ Nhập môn ít phím đen,
                có sẵn số ngón tay 1–5 và chế độ chờ nốt (Wait Mode) dẫn dắt từng nhịp.
              </p>
            </article>

            <article className="lp-audience-card">
              <div className="lp-icon-badge">
                <Icon name="score" size={22} />
              </div>
              <h3>Giáo viên &amp; Học viện nhạc</h3>
              <p>
                Chuẩn bị học liệu nhanh gấp 10 lần: tạo đồng thời 4 phiên bản theo trình độ học viên, xuất bản nhạc hai
                khuông chuẩn in ấn trong tích tắc và chia sẻ liên kết luyện tập cho cả lớp.
              </p>
            </article>

            <article className="lp-audience-card">
              <div className="lp-icon-badge">
                <Icon name="music" size={22} />
              </div>
              <h3>Ca sĩ Cover &amp; Nhà sáng tạo</h3>
              <p>
                Tạo bản Đệm hát gọn thoáng để nổi bật giọng ca, chỉnh sửa chi tiết từng nốt MIDI ngay trên web và tách
                lời karaoke đa ngôn ngữ chuẩn từng giây bằng Songscription AI.
              </p>
            </article>
          </div>
        </div>
      </section>

      {/* Core Features Bento Grid */}
      <section id="tinh-nang" className="lp-section">
        <div className="lp-container">
          <div className="lp-section-head">
            <span className="lp-kicker">6 TÍNH NĂNG NỔI BẬT</span>
            <h2>Một phòng thu AI khép kín — từ bản thu đầu tiên đến lúc làm chủ phím đàn</h2>
            <p>
              Không chỉ tách nốt thô, Harmony Auralis giải quyết trọn vẹn bài toán khó nhất của người chơi đàn: làm sao
              để bản nhạc thật sự <em>chơi được bằng đôi tay con người</em>.
            </p>
          </div>

          <div className="lp-bento">
            <article className="lp-bento-card is-tinted lp-span-7">
              <div className="lp-bento-top">
                <div className="lp-icon-badge">
                  <Icon name="layers" size={22} />
                </div>
                <h3>Chuyển soạn 4 Trình độ &amp; Gợi ý ngón tay thông minh</h3>
                <p>
                  Tự động nhận diện giọng bài hát, chuyển về giọng ít phím đen cho người mới, điều chỉnh độ dày hợp âm
                  theo 4 cấp độ (Nhập môn, Trung cấp, Biểu diễn, Đệm hát) và tính sẵn thế bấm ngón tay 1–5 tự nhiên theo
                  cỡ bàn tay nhỏ, vừa hoặc lớn.
                </p>
              </div>
              <div className="lp-bento-tags">
                <span>Nhập môn · Trung cấp · Biểu diễn · Đệm hát</span>
                <span>Cỡ tay Nhỏ / Vừa / Lớn</span>
                <span>Chấm điểm độ thoải mái</span>
              </div>
            </article>

            <article className="lp-bento-card lp-span-5">
              <div className="lp-bento-top">
                <div className="lp-icon-badge">
                  <Icon name="edit" size={22} />
                </div>
                <h3>Chỉnh sửa nốt nhạc trực tiếp trên trình duyệt</h3>
                <p>
                  Chuyển sang chế độ Chỉnh sửa ngay trong bản phối: kéo đổi cao độ, kéo mép đổi trường độ, nhấp đúp thêm
                  nốt mới và dùng Tự sửa lỗi 1 chạm để làm gọn các nốt thừa hoặc lệch nhịp.
                </p>
              </div>
              <div className="lp-bento-tags">
                <span>Thêm / Xóa / Kéo nốt</span>
                <span>Tự sửa lỗi 1 chạm</span>
                <span>Khôi phục bản gốc dễ dàng</span>
              </div>
            </article>

            <article className="lp-bento-card is-dark lp-span-5">
              <div className="lp-bento-top">
                <div className="lp-icon-badge">
                  <Icon name="piano" size={22} />
                </div>
                <h3>Đàn Piano 88 phím &amp; Trợ lý luyện đàn</h3>
                <p>
                  Mở bản phối bằng 1 cú nhấp lên sân khấu Piano 88 phím âm thanh đại dương cầm sống động. Hỗ trợ chế độ
                  chờ bấm đúng nốt, tập chậm theo tốc độ mong muốn, kết nối đàn Piano điện thật và chấm điểm từng đoạn.
                </p>
              </div>
              <div className="lp-bento-tags">
                <span>Kết nối đàn Piano điện</span>
                <span>Chế độ chờ nốt &amp; tập chậm</span>
                <span>Chấm điểm chính xác</span>
              </div>
            </article>

            <article className="lp-bento-card lp-span-7">
              <div className="lp-bento-top">
                <div className="lp-icon-badge">
                  <Icon name="sparkle" size={22} />
                </div>
                <h3>Songscription — Tách lời &amp; Đồng bộ Karaoke đa ngôn ngữ</h3>
                <p>
                  Tự động tách sạch giọng hát khỏi nhạc nền, ghi lại lời bài hát đa ngôn ngữ (Việt, Nhật, Anh), đánh dấu
                  những câu cần kiểm tra lại và chạy chữ đồng bộ từng từ theo đúng nhịp nhạc.
                </p>
              </div>
              <div className="lp-bento-tags">
                <span>Hỗ trợ Việt · Anh · Nhật</span>
                <span>Đồng bộ chữ theo nhạc</span>
                <span>Xuất LRC · SRT · TXT</span>
              </div>
            </article>

            <article className="lp-bento-card lp-span-6">
              <div className="lp-bento-top">
                <div className="lp-icon-badge">
                  <Icon name="score" size={22} />
                </div>
                <h3>Xem bản nhạc 2 khuông &amp; Chia sẻ chỉ với 1 chạm</h3>
                <p>
                  Dựng bản nhạc hai khuông khóa Sol và khóa Fa kèm đầy đủ số ngón tay ngay tức thì, hiển thị sắc nét để
                  xem hoặc in ấn, đồng thời tạo liên kết công khai giúp bạn bè và học viên mở tập ngay không cần tài
                  khoản.
                </p>
              </div>
              <div className="lp-bento-tags">
                <span>Bản nhạc 2 khuông chuẩn</span>
                <span>Xem &amp; in ấn sắc nét</span>
                <span>Chia sẻ link không cần đăng nhập</span>
              </div>
            </article>

            <article className="lp-bento-card lp-span-6">
              <div className="lp-bento-top">
                <div className="lp-icon-badge">
                  <Icon name="chip" size={22} />
                </div>
                <h3>Xử lý đám mây nhanh gọn &amp; Không cần máy cấu hình cao</h3>
                <p>
                  Toàn bộ quá trình phân tích âm thanh và chuyển soạn diễn ra trên nền tảng đám mây bảo mật. Bạn có thể
                  làm nhạc mượt mà ngay trên laptop thông thường và đồng bộ thư viện mọi lúc mọi nơi.
                </p>
              </div>
              <div className="lp-bento-tags">
                <span>Chạy ngay trên trình duyệt</span>
                <span>Lưu trữ đám mây an toàn</span>
                <span>Sẵn sàng cho lớp học &amp; trung tâm</span>
              </div>
            </article>
          </div>
        </div>
      </section>

      {/* 3-Step Workflow */}
      <section id="quy-trinh" className="lp-section lp-section-alt">
        <div className="lp-container">
          <div className="lp-section-head centered">
            <span className="lp-kicker">QUY TRÌNH 3 BƯỚC</span>
            <h2>Từ ý tưởng âm nhạc đến lúc tự tin chơi trọn bài</h2>
            <p>Không cần cài phần mềm làm nhạc phức tạp hay sở hữu máy tính cấu hình cao.</p>
          </div>

          <div className="lp-steps">
            <article className="lp-step-card">
              <span className="lp-step-num">01</span>
              <h3>Nhập bản nhạc của bạn</h3>
              <p>
                Tải lên tệp âm thanh (MP3, WAV, FLAC), tệp MIDI có sẵn hoặc dán liên kết bài hát. Hệ thống xử lý tự động
                trên đám mây và cập nhật tiến trình trực tiếp.
              </p>
            </article>

            <article className="lp-step-card">
              <span className="lp-step-num">02</span>
              <h3>Cá nhân hóa theo trình độ</h3>
              <p>
                Chọn 1 trong 4 trình độ chơi, chọn cỡ bàn tay để tự động gợi ý số ngón 1–5 và tinh chỉnh lại bất kỳ nốt
                nào theo ý muốn.
              </p>
            </article>

            <article className="lp-step-card">
              <span className="lp-step-num">03</span>
              <h3>Luyện tập, in Sheet &amp; chia sẻ</h3>
              <p>
                Mở bản phối trên Đàn Piano 88 phím để tập cùng trợ lý chấm điểm, tải âm thanh hoặc bản nhạc về in ấn,
                hay sao chép liên kết gửi cho học viên và bạn bè.
              </p>
            </article>
          </div>
        </div>
      </section>

      {/* Honest Positioning Comparison */}
      <section id="so-sanh" className="lp-section">
        <div className="lp-container">
          <div className="lp-section-head centered">
            <span className="lp-kicker">ĐỊNH VỊ KHÁC BIỆT</span>
            <h2>Vì sao người học và giáo viên chọn Harmony Auralis?</h2>
            <p>Kết hợp sự tự do của công cụ chuyển nhạc AI với trải nghiệm luyện tập chuẩn học thuật.</p>
          </div>

          <div className="lp-compare-wrap">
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
                      <Icon name="check" size={16} /> Không giới hạn bài
                    </span>
                  </td>
                  <td className="lp-check-mid">Có</td>
                  <td className="lp-check-mid">Chỉ bài có sẵn</td>
                </tr>
                <tr>
                  <td>Chuyển soạn thích ứng 4 trình độ &amp; dịch giọng dễ chơi</td>
                  <td className="is-brand">
                    <span className="lp-check-yes">
                      <Icon name="check" size={16} /> Tự động 4 cấp độ
                    </span>
                  </td>
                  <td className="lp-check-mid">Chỉ xuất 1 bản thô</td>
                  <td className="lp-check-mid">Phải biên soạn tay</td>
                </tr>
                <tr>
                  <td>Gợi ý số ngón tay (1–5) theo cỡ bàn tay + Bản nhạc 2 khuông</td>
                  <td className="is-brand">
                    <span className="lp-check-yes">
                      <Icon name="check" size={16} /> Nhỏ / Vừa / Lớn
                    </span>
                  </td>
                  <td className="lp-check-mid">Không hỗ trợ</td>
                  <td className="lp-check-mid">Cố định 1 cỡ tay</td>
                </tr>
                <tr>
                  <td>Chỉnh sửa, thêm nốt &amp; tự sửa lỗi nốt nhạc ngay trên web</td>
                  <td className="is-brand">
                    <span className="lp-check-yes">
                      <Icon name="check" size={16} /> Chỉnh sửa trực tiếp
                    </span>
                  </td>
                  <td className="lp-check-mid">Cần cài phần mềm ngoài</td>
                  <td className="lp-check-mid">Không cho chỉnh sửa</td>
                </tr>
                <tr>
                  <td>Tích hợp Đàn Piano 88 phím chấm điểm + Tách lời đa ngôn ngữ</td>
                  <td className="is-brand">
                    <span className="lp-check-yes">
                      <Icon name="check" size={16} /> Tất cả trong 1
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

      {/* Transparent Pricing */}
      <section id="bang-gia" className="lp-section lp-section-alt">
        <div className="lp-container">
          <div className="lp-section-head centered">
            <span className="lp-kicker">GÓI DỊCH VỤ &amp; CREDIT</span>
            <h2>Bắt đầu miễn phí, nâng cấp khi nhu cầu lớn hơn</h2>
            <p>Cơ chế Credit minh bạch — tự động hoàn lại credit nếu quá trình xử lý gặp sự cố hoặc bị hủy.</p>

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
                Theo năm <span className="lp-save-pill">−20%</span>
              </button>
            </div>
          </div>

          <div className="lp-pricing-grid">
            <article className="lp-price-card">
              <div>
                <div className="lp-price-head">
                  <h3>Miễn phí</h3>
                  <p>Dành cho người mới làm quen và tự luyện Piano tại nhà.</p>
                </div>
                <div className="lp-price-val">
                  <strong>0đ</strong>
                  <span>/ tháng</span>
                </div>
                <span className="lp-credit-pill">Tặng 100 credit dùng thử</span>
                <ul className="lp-price-list">
                  <li>
                    <Icon name="check" size={16} /> Tập đàn Piano 88 phím, chỉnh nốt &amp; xuất bản nhạc tức thì
                  </li>
                  <li>
                    <Icon name="check" size={16} /> Chuyển soạn từng trình độ (4 cấp) &amp; gợi ý số ngón (1–5)
                  </li>
                  <li>
                    <Icon name="check" size={16} /> Tạo tối đa 2 phiên bản mỗi lượt · Hàng đợi tiêu chuẩn
                  </li>
                  <li>
                    <Icon name="check" size={16} /> 500 MB lưu trữ · 3 link chia sẻ · 2 bài tách lời Songscription
                  </li>
                </ul>
              </div>
              <button type="button" className="lp-btn" onClick={() => go("/auth?mode=register")}>
                Tạo tài khoản miễn phí
              </button>
            </article>

            <article className="lp-price-card is-popular">
              <span className="lp-popular-badge">Phổ biến nhất</span>
              <div>
                <div className="lp-price-head">
                  <h3>Pro Studio</h3>
                  <p>Dành cho người chơi thường xuyên, ca sĩ cover và người sáng tạo nhạc.</p>
                </div>
                <div className="lp-price-val">
                  <strong>{yearlyBilling ? "119.000đ" : "149.000đ"}</strong>
                  <span>/ tháng</span>
                </div>
                <span className="lp-credit-pill">500 credit mỗi tháng</span>
                <ul className="lp-price-list">
                  <li>
                    <Icon name="check" size={16} /> Bao gồm toàn bộ tính năng của gói Miễn phí
                  </li>
                  <li>
                    <Icon name="check" size={16} /> Ưu tiên hàng đợi xử lý cao &amp; tạo cùng lúc 3 phiên bản mỗi lượt
                  </li>
                  <li>
                    <Icon name="check" size={16} /> Tách lời &amp; đồng bộ karaoke đa ngôn ngữ không giới hạn
                  </li>
                  <li>
                    <Icon name="check" size={16} /> 2 GB lưu trữ thư viện &amp; chia sẻ link luyện tập không giới hạn
                  </li>
                </ul>
              </div>
              <button
                type="button"
                className="lp-btn lp-btn-primary"
                onClick={() => startPlanCheckout(yearlyBilling ? "pro_yearly" : "pro_monthly")}
              >
                Bắt đầu với Pro
              </button>
            </article>

            <article className="lp-price-card">
              <div>
                <div className="lp-price-head">
                  <h3>Học viện (Academy)</h3>
                  <p>Dành cho trung tâm âm nhạc, giảng viên và lớp học Piano.</p>
                </div>
                <div className="lp-price-val">
                  <strong>{yearlyBilling ? "550.000đ" : "690.000đ"}</strong>
                  <span>/ tháng</span>
                </div>
                <span className="lp-credit-pill">3.000 credit mỗi tháng</span>
                <ul className="lp-price-list">
                  <li>
                    <Icon name="check" size={16} /> Bao gồm toàn bộ tính năng của gói Pro Studio + ưu tiên cao nhất
                  </li>
                  <li>
                    <Icon name="check" size={16} /> Tạo trọn bộ học liệu 4 trình độ &amp; 4 bản nhạc chỉ với 1 chạm
                  </li>
                  <li>
                    <Icon name="check" size={16} /> 10 GB lưu trữ thư viện giảng dạy &amp; chia sẻ không giới hạn
                  </li>
                  <li>
                    <Icon name="check" size={16} /> Đáp ứng chuẩn giảng dạy thương mại &amp; hỗ trợ kỹ thuật riêng
                  </li>
                </ul>
              </div>
              <button
                type="button"
                className="lp-btn"
                onClick={() => startPlanCheckout(yearlyBilling ? "academy_yearly" : "academy_monthly")}
              >
                Đăng ký gói Học viện
              </button>
            </article>
          </div>
          <p className="lp-pricing-note" style={{ textAlign: "center", marginTop: 18, fontSize: 13, opacity: 0.78 }}>
            Cần thêm lượt xử lý linh hoạt? Bạn cũng có thể nạp lẻ các gói Credit không hết hạn bất cứ lúc nào trong Hồ
            sơ (nạp lẻ chỉ cộng credit, không thay đổi gói hay quyền lợi gói hiện tại).
          </p>
        </div>
      </section>

      {/* FAQ */}
      <section id="faq" className="lp-section">
        <div className="lp-container">
          <div className="lp-section-head centered">
            <span className="lp-kicker">CÂU HỎI THƯỜNG GẶP</span>
            <h2>Giải đáp nhanh trước khi bạn bắt đầu</h2>
          </div>

          <div className="lp-faq-list">
            {FAQ_ITEMS.map((item, idx) => {
              const isOpen = openFaq === idx;
              return (
                <div key={item.q} className={`lp-faq-item ${isOpen ? "open" : ""}`}>
                  <button
                    type="button"
                    className="lp-faq-q"
                    aria-expanded={isOpen}
                    onClick={() => setOpenFaq(isOpen ? null : idx)}
                  >
                    <span>{item.q}</span>
                    <Icon name="chevron" size={18} />
                  </button>
                  {isOpen && <p className="lp-faq-a">{item.a}</p>}
                </div>
              );
            })}
          </div>
        </div>
      </section>

      {/* Final Dark Grand-Stage CTA Banner */}
      <section className="lp-section">
        <div className="lp-container">
          <div className="lp-cta-banner">
            <h2>Bản nhạc yêu thích của bạn chỉ cách một cú nhấp chuột.</h2>
            <p>
              Mở Harmony Auralis ngay hôm nay để chuyển soạn, tinh chỉnh nốt và chạm tay vào phím đàn 88 phím miễn phí.
            </p>
            <div className="lp-cta-actions">
              <button type="button" className="lp-btn lp-btn-light lp-btn-lg" onClick={() => go("/studio")}>
                Mở Studio miễn phí
              </button>
              <button
                type="button"
                className="lp-btn lp-btn-dark-outline lp-btn-lg"
                onClick={() => go("/auth?mode=register")}
              >
                Đăng ký nhận 100 credit
              </button>
            </div>
          </div>
        </div>
      </section>

      {/* Footer */}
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
                <li>
                  <button type="button" onClick={() => go("/profile")}>
                    Hồ sơ &amp; Ví Credit
                  </button>
                </li>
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

