// Bộ từ điển giao diện chuẩn Tiếng Việt cho Harmony Auralis (P1-04)
import { useSyncExternalStore } from "react";
import type { NumberKey } from "../features/user/studio/utils/params";

export type Lang = "vi";

type ParamText = { label: string; short: string; help: string };

const vi = {
  lang: "vi-VN",
  loading: "Đang tải…",
  sec: "giây",
  delete: "Xóa",
  remove: "Gỡ bỏ",
  cancel: "Hủy",
  stop: "Dừng",
  close: "Đóng",
  switchSong: "Đổi bài hát",
  searchSongs: "Tìm bài hát",
  allSongs: "Xem tất cả bài hát",
  noMatch: "Không tìm thấy kết quả",
  noServer: "Không kết nối được máy chủ Cover Studio (:8100). Hãy khởi động bằng lệnh python -m cover_studio",
  staleServer: "Giao diện đã được cập nhật. Hãy khởi động lại máy chủ (python -m cover_studio)",
  songs: "Danh sách bài hát",
  noModelLoaded: "Chưa nạp mô hình",
  freeVram: "Giải phóng bộ nhớ GPU",
  freeVramHelp: "Giải phóng mô hình phối piano khỏi bộ nhớ (sẽ tự nạp lại ở lần tạo kế tiếp)",
  device: "Thiết bị",
  language: "Tiếng Việt",
  languageHelp: "Ngôn ngữ giao diện chuẩn của Harmony Auralis",
  newSong: "Bài hát mới",
  dropHelp: "Kéo thả tệp âm thanh (mp3 / wav / flac …). Có thể kèm sẵn tệp MIDI để bỏ qua bước tách nốt",
  noTsumugi: " (chưa cài bộ tách nốt nên cần tệp MIDI đi kèm)",
  unsupportedFile: (name: string) => `Định dạng tệp không được hỗ trợ: ${name}`,
  songTitle: "Tên bài hát",
  uploading: "Đang tải lên…",
  create: "Tạo dự án",
  createAndTranscribe: "Tạo và tách nốt",
  confirmDeleteSong: (title: string, takes: number) => `Xóa "${title}" cùng ${takes} bản phối?`,
  noSongs: "Chưa có bài hát nào",
  statusQueued: "Đang chờ phân tích",
  statusRunning: "Đang tách nốt…",
  statusFailed: "Phân tích thất bại",
  statusNoSource: "Chưa có MIDI gốc",
  takesCount: (n: number) => `${n} bản phối`,
  generatingNow: "Đang phối piano…",
  createTitle: "Tạo bản phối",
  resetAll: "Đặt lại mặc định",
  resetTo: (v: string) => `Khôi phục mặc định (${v})`,
  continueUntil: (take: string, time: string) => `Giữ nguyên ${take} đến ${time}`,
  continueRest: " và tạo lại phần còn lại",
  model: "Mô hình AI",
  modelKinds: { export: "Trọng số đã xuất", checkpoint: "Bản lưu huấn luyện", hub: "Kho trực tuyến" } as Record<
    string,
    string
  >,
  loaded: " ● đã nạp",
  length: "Độ dài",
  lengthHelp: "Tạo đoạn ngắn sẽ nhanh hơn để nghe thử. Khi ưng ý hãy tạo cả bài",
  fullSong: "Cả bài",
  arrangementSwitch: "Tắt để không ràng buộc phong cách hòa âm",
  performer: "Nghệ sĩ mẫu",
  performerNumber: "Mã số",
  addPerformer: (n: number) => `Lưu #${n}`,
  addPerformerHelp: "Lưu mã nghệ sĩ này vào danh sách thường dùng",
  removePerformer: (n: number) => `Gỡ #${n}`,
  performerHelp: (max?: number) => `0 = không chỉ định${max ? ` (1–${max})` : ""}`,
  styleTitle: "Phong cách riêng",
  styleNote: "Học một phong cách từ các bản phối bạn đánh dấu yêu thích để dùng lại cho các bài sau",
  learnStyle: (n: number, songs: number) => `Học từ ${n} bản yêu thích (${songs} bài)`,
  learnStyleHelp: "Dùng các bản yêu thích từ những dự án có âm thanh gốc. Từ 10 bản trở lên sẽ cho kết quả ổn định nhất",
  noStyleFavorites: "Chưa có bản phối yêu thích nào (ở dự án có âm thanh gốc)",
  styleQueued: "Đang chờ học phong cách",
  styleTraining: "Đang học phong cách",
  styleFailed: "Học phong cách thất bại",
  styleCancelled: "Đã dừng",
  styleUnusable: "Phong cách này không tương thích với cấu hình hiện tại",
  styleName: "Tên phong cách",
  styleInfo: (used: number, before: number, after: number) =>
    `Học từ ${used} bản phối · sai số ${before.toFixed(3)} → ${after.toFixed(3)} (nhấp đúp để đổi tên)`,
  deleteStyle: (name: string) => `Xóa ${name}`,
  confirmDeleteStyle: (name: string) => `Xóa phong cách "${name}"?`,
  stylePrepare: (i: number, n: number) => `Đang chuẩn bị bài ${i} / ${n}`,
  styleSteps: (done: number, total: number, loss: string) => `Bước ${done} / ${total} (sai số ${loss})`,
  countHelp: "Số phiên bản tạo cùng lúc với bộ thông số này",
  seedHelp: "Cố định mã tạo giúp tái tạo lại đúng cùng một kết quả",
  random: "ngẫu nhiên",
  generate: "Tạo bản phối",
  regenerateRest: "Tạo tiếp phần sau",
  waitForSource: "Vui lòng chờ phân tích xong MIDI gốc",
  noModels: "Không có mô hình khả dụng",
  groups: {
    source: { title: "Bám bản gốc", note: "" },
    expression: {
      title: "Biểu cảm",
      note: "Hệ số khuếch đại sắc thái biểu cảm dự đoán từ bản gốc (0 = không chỉ định)",
    },
    arrangement: {
      title: "Hòa âm & Phối khí",
      note: "Độ chênh so với mức phối khí mặc định (0 = mặc định)",
    },
    sampling: { title: "Độ đa dạng lấy mẫu", note: "" },
  } as Record<"source" | "expression" | "arrangement" | "sampling", { title: string; note: string }>,
  params: {
    source_cfg: {
      label: "Độ bám giai điệu gốc",
      short: "bám gốc",
      help: "Lớn hơn 1 sẽ bám sát giai điệu & hợp âm gốc hơn. Quá cao có thể hơi cứng",
    },
    onset_bias: {
      label: "Khớp nhịp bản gốc",
      short: "khớp nhịp",
      help: "Kéo thời điểm đánh nốt về sát phách/nốt gốc. 0 = tắt, khoảng 4 là cân bằng",
    },
    dynamics: {
      label: "Độ tương phản sắc thái",
      short: "sắc thái",
      help: "Tăng độ chênh giữa đoạn êm dịu và cao trào điệp khúc",
    },
    density: {
      label: "Biến thiên mật độ nốt",
      short: "mật độ",
      help: "Tăng sự tương phản giữa đoạn thưa nốt và đoạn dày nốt",
    },
    fill: {
      label: "Câu lót & chạy nốt",
      short: "câu lót",
      help: "Mức độ thêm nốt lấp khoảng trống giai điệu. Khoảng +0.5 cho cảm giác giàu cảm xúc",
    },
    above: {
      label: "Nốt cao trên giai điệu",
      short: "nốt cao",
      help: "Tần suất xếp thêm bè cao phía trên nốt giai điệu chính",
    },
    span: {
      label: "Độ rộng âm vực",
      short: "âm vực",
      help: "Khoảng cách giữa quãng trầm và quãng cao trên phím đàn",
    },
    temperature: {
      label: "Độ sáng tạo",
      short: "sáng tạo",
      help: "Cao hơn sẽ sáng tạo/táo bạo hơn, thấp hơn sẽ an toàn và sát bản gốc hơn",
    },
    top_p: {
      label: "Độ ổn định (Top-p)",
      short: "ổn định",
      help: "Giới hạn tập nốt xác suất cao nhất. Nhỏ hơn sẽ ổn định hơn",
    },
    channel_cfg: {
      label: "Cường độ phong cách",
      short: "phong cách",
      help: "Lớn hơn 1 nhấn mạnh rõ hơn phong cách của nghệ sĩ / gu đã chọn",
    },
    onset_bias_width: {
      label: "Biên độ khớp nhịp",
      short: "biên độ",
      help: "Cửa sổ thời gian kéo nốt về nhịp gốc (giây)",
    },
  } as Record<NumberKey, ParamText>,
  chipPerformer: (n: number) => `Nghệ sĩ #${n}`,
  chipStyle: (name: string) => `Phong cách "${name}"`,
  deletedStyle: "đã xóa",
  chipNoArrangement: "tự do hòa âm",
  chipSeconds: (n: number) => `${n} giây`,
  noAudio: "không có âm thanh gốc",
  sourceMidi: "MIDI gốc",
  sourceByTsumugi: "AI phân tích từ âm thanh",
  sourceUploaded: "tải lên thủ công",
  sourceNotYet: "chưa có",
  replaceMidi: "Thay tệp MIDI gốc",
  replaceMidiHelp: "Dùng tệp MIDI có sẵn của bạn làm nguồn gốc",
  sourceMidiTitle: "MIDI gốc",
  overlaySource: "Hiện chồng MIDI gốc",
  legend: ["Giai điệu", "Bass", "Phím đàn", "Guitar", "Khác"],
  rollHint:
    "Nhấp để tua · Kéo để chọn vòng lặp · Cuộn để di chuyển (Ctrl để phóng to) · ↑↓ đổi bản phối giữ nguyên vị trí",
  clearLoop: (a: string, b: string) => `Tắt lặp ${a}–${b}`,
  view: "Hiển thị",
  viewSeconds: "Số giây hiển thị",
  rollCollapse: "Thu gọn",
  rollExpand: "Mở rộng",
  viewSwitch: "Chuyển khung nhìn",
  tabCreate: "Tạo phối",
  tabPlay: "Nghe & Chọn",
  tabDetail: "Chi tiết",
  takes: "Các bản phối",
  all: "Tất cả",
  noFavorites: "Chưa có bản phối yêu thích",
  emptyTakes: "Mở bảng Tạo phối mới để tạo bản Piano đầu tiên. Bạn có thể thử nhiều sắc thái khác nhau.",
  waitTranscribe: "Bạn có thể tạo bản phối Piano ngay khi quá trình phân tích hoàn tất",
  confirmDeleteTake: (name: string) => `Xóa bản phối "${name}"?`,
  selectTakeHint: "Chọn một bản phối để xem chi tiết, xuất bản nhạc hoặc mở lên đàn Piano",
  loadingAudio: "Đang tải âm thanh gốc…",
  original: "Nhạc gốc",
  chooseTake: "Chọn bản phối",
  transcribeQueued: "Đang xếp hàng phân tích",
  transcribeRunning: "Harmony Auralis đang tách nốt & hợp âm",
  transcribeFailed: "Phân tích bản nhạc thất bại",
  transcribeCancelled: "Đã dừng phân tích",
  transcribeNone: "Chưa có MIDI gốc",
  transcribeSteps:
    "Tách nhạc cụ → Chép nốt MIDI → Nhận diện nhạc cụ → Lực nhấn → Nhịp & hợp âm (chỉ cần chạy 1 lần cho mỗi bài)",
  transcribeHint: "Phân tích trực tiếp từ tệp âm thanh hoặc tải lên tệp MIDI có sẵn",
  transcribe: "Phân tích ngay",
  transcribeStages: {
    separate: "Tách nhạc cụ",
    transcribe: "Chép nốt MIDI",
    refine: "Phân loại nhạc cụ",
    velocity: "Lực nhấn",
    beat: "Nhịp & Hợp âm",
  } as Record<string, string>,
  stems: {
    vocals: "Giọng hát",
    bass: "Bass",
    piano: "Piano",
    guitar: "Guitar",
    other: "Nhạc cụ khác",
    drums: "Trống",
  } as Record<string, string>,
  showLog: "Nhật ký xử lý",
  liveNote: "Hiển thị trực tiếp các nốt vừa tách được (trước bước tinh chỉnh nhạc cụ & lực nhấn)",
  take: (n: number) => `Bản phối ${n}`,
  batchHelp: "Tạo cùng một đợt với chung thông số",
  play: "Phát",
  defaultSettings: "thông số mặc định",
  queued: "Đang chờ",
  generating: "Đang tạo",
  stopping: "Đang dừng",
  preparingModel: "Đang chuẩn bị hệ thống xử lý",
  startingTsumugi: "Đang khởi động bộ tách nốt",
  analyzingBeats: "Đang phân tích nhịp phách & giai điệu gốc",
  stopped: "Đã dừng",
  notes: (n?: number | null) => `${n ?? 0} nốt`,
  favorite: "Yêu thích (F)",
  reuseHelp: "Nạp lại bộ thông số này vào khung Tạo phối",
  continueChip: (take: string, time: string) => `tiếp từ ${take} tại ${time}`,
  reuse: "Dùng lại thông số",
  continueHere: "Viết tiếp từ vị trí này",
  continueHereHelp: "Giữ nguyên phần trước con trỏ phát (hoặc đầu vòng lặp) và tạo mới phần sau",
  wav: "WAV",
  wavRendering: "Đang xuất…",
  wavHelp: "Xuất âm thanh Piano chất lượng cao định dạng WAV",
  seed: "Mã tạo (Seed)",
  fullLength: "Cả bài",
  notSpecified: "không chỉ định",
  defaultValue: (v: string) => `(mặc định ${v})`,
  memo: "Ghi chú",
  memoPlaceholder: "Ghi chú cá nhân (vd: đoạn điệp khúc chạy nốt rất mượt)",
  pianoLoading: (p: number) => `Đang tải tiếng đàn Piano ${p}%`,
  pianoFallback: "Không tải được mẫu đàn chuẩn, đang phát bằng âm tổng hợp",
  back5: "Lùi 5 giây (←)",
  forward5: "Tua 5 giây (→)",
  playPause: "Phát / Tạm dừng (Space)",
  loopHelp: "Vòng lặp (L). Kéo trên thanh nốt để chọn đoạn lặp",
  cover: "Bản phối Piano",
  mixHelp: "Cân bằng âm lượng giữa nhạc gốc và bản phối Piano (nhấp đúp để chia đều)",
  mixLabel: "Cân bằng âm lượng giữa nhạc gốc và bản phối Piano",
  score: "Bản nhạc",
  scoreModel: "Bộ xuất bản nhạc",
  makeScore: "Xuất bản nhạc",
  remakeScore: "Tạo lại bản nhạc",
  openScore: "Mở bản nhạc",
  scoreHelp: "Chuyển bản phối này thành bản nhạc 2 khuông Piano có vạch nhịp và hợp âm",
  scoreQueued: "Đang chờ xuất bản nhạc",
  scoring: "Đang dựng bản nhạc",
  scoreBars: (done: number, total: number) => `${done} / ${total} ô nhịp`,
  scoreDone: (n?: number | null) => `${n ?? "?"} ô nhịp`,
  scoreNeedsAudio: "Xuất bản nhạc cần tệp âm thanh gốc để căn nhịp phách",
  noScoreModels: "Chưa có bộ xuất bản nhạc",
  print: "In / Lưu PDF",
  printHelp: "In ra giấy hoặc xuất PDF khổ A4 qua trình duyệt",
  zoomIn: "Phóng to",
  zoomOut: "Thu nhỏ",
  scoreLoading: "Đang vẽ khuông nhạc…",
  scoreRenderFailed: "Không thể hiển thị bản nhạc",
};

export type Dict = typeof vi;

const LOCKED_LANG: Lang = "vi";
const listeners = new Set<() => void>();

// Clear any legacy EN/JA preference saved in localStorage so the UI stays 100% Vietnamese
try {
  if (typeof localStorage !== "undefined") {
    const saved = localStorage.getItem("cover-studio:lang");
    if (saved && saved !== LOCKED_LANG) {
      localStorage.setItem("cover-studio:lang", LOCKED_LANG);
    }
  }
} catch {
  // Ignore storage restrictions in private mode
}

if (typeof document !== "undefined") {
  document.documentElement.lang = LOCKED_LANG;
}

export function setLang(_lang: Lang = LOCKED_LANG) {
  if (typeof document !== "undefined") {
    document.documentElement.lang = LOCKED_LANG;
  }
  try {
    if (typeof localStorage !== "undefined") {
      localStorage.setItem("cover-studio:lang", LOCKED_LANG);
    }
  } catch {
    // Ignore storage restrictions
  }
  for (const l of listeners) l();
}

export function getLang(): Lang {
  return LOCKED_LANG;
}

const subscribe = (l: () => void) => {
  listeners.add(l);
  return () => listeners.delete(l);
};

/** Bộ nhãn giao diện chuẩn Tiếng Việt */
export function useT(): Dict {
  useSyncExternalStore(subscribe, getLang, getLang);
  return vi;
}

export function useLang(): [Lang, (lang: Lang) => void] {
  return [useSyncExternalStore(subscribe, getLang, getLang), setLang];
}

/** Chuyển thông điệp tiến trình từ máy chủ ("loading", "starting", "stopping", "12/60", ...) sang Tiếng Việt */
export function progressText(t: Dict, message: string | undefined): string | null {
  if (!message) return null;
  if (message === "loading") return t.preparingModel;
  if (message === "stopping") return t.stopping;
  if (message === "starting") return t.startingTsumugi;
  if (message === "beats") return t.analyzingBeats;
  const prepare = message.match(/^prepare:(\d+)\/(\d+)$/);
  if (prepare) return t.stylePrepare(Number(prepare[1]), Number(prepare[2]));
  const steps = message.match(/^style:(\d+)\/(\d+):(.+)$/);
  if (steps) return t.styleSteps(Number(steps[1]), Number(steps[2]), steps[3]);
  const bars = message.match(/^bars:(\d+)\/(\d+)$/);
  if (bars) return t.scoreBars(Number(bars[1]), Number(bars[2]));
  const m = message.match(/^(\d+)\/(\d+)$/);
  if (m) return `${m[1]} / ${m[2]} ${t.sec}`;
  return message;
}
