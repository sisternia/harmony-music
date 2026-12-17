import { useEffect, useState } from "react";
import { composeApi, type CompositionItem } from "../api";

type Props = {
  item: CompositionItem | null;
  cancelling: boolean;
  bridgingStudio: boolean;
  bridgingSongscription: boolean;
  onCancelJob: (jobId: string) => void;
  onOpenPiano: (item: CompositionItem) => void;
  onSendToStudio: (item: CompositionItem) => void;
  onSendToSongscription: (item: CompositionItem) => void;
};

function formatSeconds(sec: number | null | undefined): string {
  const s = Math.max(0, Math.round(Number(sec || 0)));
  const m = Math.floor(s / 60);
  const rem = s % 60;
  return `${m}:${String(rem).padStart(2, "0")}`;
}

function statusMeta(state: CompositionItem["state"]): { label: string; tone: string } {
  if (state === "writing_lyrics") return { label: "Qwen 3 đang viết lời…", tone: "running" };
  if (state === "queued") return { label: "Đang xếp hàng GPU", tone: "running" };
  if (state === "running") return { label: "AI đang sáng tác…", tone: "running" };
  if (state === "done") return { label: "Sẵn sàng nghe & tập đàn", tone: "done" };
  if (state === "error") return { label: "Có lỗi", tone: "error" };
  if (state === "cancelled") return { label: "Đã hủy", tone: "draft" };
  return { label: "Bản nháp lời", tone: "draft" };
}

export function CompositionPlayerCard({
  item,
  cancelling,
  bridgingStudio,
  bridgingSongscription,
  onCancelJob,
  onOpenPiano,
  onSendToStudio,
  onSendToSongscription,
}: Props) {
  const [resolvedAudio, setResolvedAudio] = useState<{ key: string; url: string }>({ key: "", url: "" });
  const [downloading, setDownloading] = useState(false);

  const audioKey = item && item.has_audio ? `${item.id}:${item.updated_at}` : "";
  const resolvedAudioSrc = audioKey && resolvedAudio.key === audioKey ? resolvedAudio.url : "";

  useEffect(() => {
    if (!item || !item.has_audio || !audioKey) return;
    const ctrl = new AbortController();
    void composeApi
      .resolveAudioUrl(item.id, ctrl.signal)
      .then(url => {
        if (!ctrl.signal.aborted) setResolvedAudio({ key: audioKey, url });
      })
      .catch(() => {
        if (!ctrl.signal.aborted) {
          setResolvedAudio({ key: audioKey, url: composeApi.audioEndpointUrl(item.id) });
        }
      });
    return () => ctrl.abort();
  }, [audioKey, item]);

  if (!item) {
    return (
      <section className="cmp-player-card" aria-label="Trình phát tác phẩm">
        <div className="cmp-empty-player">
          <strong>Chưa chọn tác phẩm nào</strong>
          <p>
            Nhập chủ đề ở Bước 1 để <b>Qwen 3</b> viết lời theo đúng số câu bạn muốn, sau đó bấm{" "}
            <b>Sinh bản nhạc &amp; Giai điệu</b> với <b>ACE-Step 1.5</b>. Bản nhạc hoàn tất có thể
            mở thẳng sang <b>Đàn Piano 88 phím</b> và <b>Phòng thu Studio</b>.
          </p>
        </div>
      </section>
    );
  }

  const badge = statusMeta(item.state);
  const isBusy = item.state === "queued" || item.state === "running" || item.state === "writing_lyrics";
  const pct =
    item.job?.progress != null ? Math.max(5, Math.min(100, Math.round(item.job.progress * 100))) : isBusy ? 18 : 0;
  const linkedProj = item.linked_project;

  const handleDownload = async () => {
    if (!item.has_audio || downloading) return;
    setDownloading(true);
    try {
      const url = await composeApi.resolveAudioUrl(item.id);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${item.title || "harmony-song"}.mp3`;
      a.target = "_blank";
      a.rel = "noopener";
      document.body.appendChild(a);
      a.click();
      a.remove();
    } finally {
      setDownloading(false);
    }
  };

  return (
    <section className="cmp-player-card" aria-label="Trình phát và kết nối Studio & Piano">
      <div className="cmp-player-header">
        <div>
          <h3 className="cmp-player-title">{item.title}</h3>
          <p className="cmp-player-sub">
            {item.instrumental
              ? "Nhạc không lời"
              : `${item.line_count} câu lời · Ngôn ngữ: ${item.language.toUpperCase()}`}
            {item.music_model ? ` · ${item.music_model}` : ""}
          </p>
        </div>
        <span className={`cmp-status-badge tone-${badge.tone}`}>{badge.label}</span>
      </div>

      <div className="cmp-meta-strip">
        <span className="cmp-meta-chip">
          Thời lượng: {formatSeconds(item.actual_duration_sec ?? item.duration_sec)}
        </span>
        <span className="cmp-meta-chip">{item.bpm} BPM</span>
        <span className="cmp-meta-chip">{item.key_label}</span>
        {item.chords.length > 0 && (
          <span className="cmp-meta-chip">Hợp âm: {item.chords.slice(0, 6).join(" – ")}</span>
        )}
      </div>

      {isBusy && (
        <div className="cmp-progress-box" role="status">
          <div className="cmp-progress-top">
            <span>{item.job?.message || "Đang xử lý trên Modal GPU L4…"}</span>
            <span>{pct}%</span>
          </div>
          <div className="cmp-progress-track">
            <div className="cmp-progress-fill" style={{ width: `${pct}%` }} />
          </div>
          {item.job?.id && (
            <div className="cmp-actions-row">
              <span className="cmp-label-hint">
                Nếu hủy hoặc lỗi, hệ thống sẽ tự động hoàn lại credit cho bạn.
              </span>
              <button
                type="button"
                className="cmp-btn-danger"
                disabled={cancelling}
                onClick={() => onCancelJob(item.job!.id)}
              >
                {cancelling ? "Đang hủy…" : "Hủy tác vụ"}
              </button>
            </div>
          )}
        </div>
      )}

      {item.state === "error" && item.error && (
        <div className="cmp-alert is-error" role="alert">
          <span>{item.error}</span>
        </div>
      )}

      {item.has_audio && resolvedAudioSrc && (
        <div className="cmp-audio-shell">
          <audio key={resolvedAudioSrc} className="cmp-audio-el" controls src={resolvedAudioSrc} preload="metadata" />
        </div>
      )}

      <div className="cmp-bridge-section">
        <h4 className="cmp-bridge-title">Tương tác trực tiếp với Piano, Studio &amp; Songscription</h4>
        <div className="cmp-bridge-grid">
          <button
            type="button"
            className="cmp-bridge-btn is-featured"
            disabled={isBusy}
            onClick={() => onOpenPiano(item)}
          >
            <strong>Tập trên đàn Piano 88 phím</strong>
            <small>
              {linkedProj?.done_takes_count
                ? "Mở bản phối Piano Studio kèm số ngón 1–5 & AI Coach"
                : linkedProj?.has_source
                  ? "Mở MIDI đã tách từ Studio kèm AI Coach & phổ nhạc"
                  : "Mở ngay bản đệm Piano chuẩn BPM/hợp âm kèm số ngón 1–5"}
            </small>
          </button>

          <button
            type="button"
            className="cmp-bridge-btn"
            disabled={isBusy || !item.has_audio || bridgingStudio}
            onClick={() => onSendToStudio(item)}
          >
            <strong>
              {bridgingStudio
                ? "Đang gửi sang Studio…"
                : linkedProj
                  ? "Mở dự án trong Studio"
                  : "Chuyển sang Phòng thu Studio"}
            </strong>
            <small>
              {linkedProj
                ? linkedProj.busy
                  ? "Đang tách MIDI trong Studio — bấm để xem"
                  : `${linkedProj.takes_count} bản phối · Chỉnh từng nốt & 4 trình độ`
                : "Tách MIDI đầy đủ, sửa nốt trực tiếp & chuyển soạn 4 trình độ"}
            </small>
          </button>

          <button
            type="button"
            className="cmp-bridge-btn"
            disabled={isBusy || !item.has_audio || bridgingSongscription}
            onClick={() => onSendToSongscription(item)}
          >
            <strong>
              {bridgingSongscription
                ? "Đang tạo Songscription…"
                : item.linked_songscription_id
                  ? "Mở bản Karaoke Songscription"
                  : "Đồng bộ lời Songscription"}
            </strong>
            <small>Căn mốc thời gian từng chữ khớp với bài hát vừa sinh</small>
          </button>

          <button
            type="button"
            className="cmp-bridge-btn"
            disabled={!item.has_audio || downloading}
            onClick={() => void handleDownload()}
          >
            <strong>{downloading ? "Đang tải tệp…" : "Tải tệp âm thanh MP3"}</strong>
            <small>Âm thanh stereo 48 kHz (MIT / tự do sử dụng)</small>
          </button>
        </div>
      </div>

      {!item.instrumental && item.lyrics_text.trim() && (
        <div className="cmp-lyrics-preview" aria-label="Xem trước lời bài hát">
          {item.lyrics_text}
        </div>
      )}
    </section>
  );
}
