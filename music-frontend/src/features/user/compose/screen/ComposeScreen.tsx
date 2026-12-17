import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import { loadAuthSession, subscribeAuthSession, type AuthUserSession } from "@/features/auth/api";
import { api } from "@/features/user/studio/api";
import { requestPianoPractice } from "@/features/user/piano/utils/projectMidiSong";
import { ConfirmModal } from "@/components/ui/ConfirmModal";
import Icon from "@/components/ui/Icon";
import { colors } from "@/theme/colors";
import { formatDateTime } from "@/components/common";
import {
  composeApi,
  FALLBACK_GENRES,
  FALLBACK_KEYS,
  FALLBACK_LANGUAGES,
  FALLBACK_MOODS,
  FALLBACK_VOCALS,
  type ComposeTopicIdea,
  type CompositionItem,
} from "../api";
import { CompositionPlayerCard } from "../components/CompositionPlayerCard";
import "../styles/compose.css";

const LINE_PRESETS = [8, 12, 16, 24] as const;
const DURATION_PRESETS = [30, 60, 90, 120, 180, 240] as const;
const SECTION_TAGS = ["[Verse 1]", "[Pre-Chorus]", "[Chorus]", "[Verse 2]", "[Bridge]", "[Outro]"] as const;

function countLyricsLines(text: string): number {
  let count = 0;
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim();
    if (!line) continue;
    if (/^\[[^\]]{1,48}\]$/.test(line)) continue;
    count += 1;
  }
  return count;
}

function estimateSongCredits(durationSec: number, baseCost = 4): number {
  const tier = Math.min(10, Math.max(1, Math.ceil(Math.max(1, durationSec) / 240)));
  return baseCost * tier;
}

function formatDurationBadge(sec: number): string {
  const m = Math.floor(sec / 60);
  const s = sec % 60;
  if (m === 0) return `${s}s`;
  if (s === 0) return `${m}p`;
  return `${m}p${String(s).padStart(2, "0")}s`;
}

export function ComposeScreen({
  navigate,
  onAuth,
}: {
  navigate: (to: string) => void;
  onAuth: () => void;
}) {
  const qc = useQueryClient();
  const [authUser, setAuthUser] = useState<AuthUserSession | null>(() => loadAuthSession());
  useEffect(() => subscribeAuthSession(() => setAuthUser(loadAuthSession())), []);

  const presetsQuery = useQuery({
    queryKey: ["compose-presets"],
    queryFn: composeApi.presets,
    staleTime: 60_000,
    retry: false,
  });

  const usageQuery = useQuery({
    queryKey: ["usage-me", authUser?.user_id ?? "guest"],
    queryFn: api.myUsage,
    staleTime: 15_000,
    retry: false,
  });

  const listQuery = useQuery({
    queryKey: ["compositions", authUser?.user_id ?? "guest"],
    queryFn: composeApi.list,
    refetchInterval: q =>
      q.state.data?.some(c => c.state === "queued" || c.state === "running" || c.state === "writing_lyrics")
        ? 2500
        : false,
  });

  const presets = presetsQuery.data;
  const languages = presets?.languages?.length ? presets.languages : FALLBACK_LANGUAGES;
  const genres = presets?.genres?.length ? presets.genres : FALLBACK_GENRES;
  const moods = presets?.moods?.length ? presets.moods : FALLBACK_MOODS;
  const vocalStyles = presets?.vocal_styles?.length ? presets.vocal_styles : FALLBACK_VOCALS;
  const keysList = presets?.keys?.length ? presets.keys : FALLBACK_KEYS;
  const topicIdeas = presets?.topic_ideas ?? [];

  // Form state — Step 1 (Lyrics / Concept) & Step 2 (Audio / Melody)
  const [activeId, setActiveId] = useState<string | null>(null);
  const [topic, setTopic] = useState("");
  const [language, setLanguage] = useState("vi");
  const [lineCount, setLineCount] = useState(12);
  const [genre, setGenre] = useState("ballad");
  const [mood, setMood] = useState("emotional");
  const [vocalStyle, setVocalStyle] = useState("female_warm");
  const [instrumental, setInstrumental] = useState(false);

  const [title, setTitle] = useState("");
  const [lyricsText, setLyricsText] = useState("");
  const [durationSec, setDurationSec] = useState(90);
  const [bpm, setBpm] = useState(76);
  const [keyLabel, setKeyLabel] = useState("C major");
  const [chordsInput, setChordsInput] = useState("C, G, Am, F");
  const [styleTags, setStyleTags] = useState(
    "emotional piano ballad, warm grand piano, soft strings, clear warm female vocal",
  );

  // Action states
  const [writingLyrics, setWritingLyrics] = useState(false);
  const [lyricsStatusMsg, setLyricsStatusMsg] = useState("");
  const [lyricsJobId, setLyricsJobId] = useState<string | null>(null);
  const mountedRef = useRef(true);
  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);
  const [startingSong, setStartingSong] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [bridgingStudio, setBridgingStudio] = useState(false);
  const [bridgingSongscription, setBridgingSongscription] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<CompositionItem | null>(null);
  const [deleteBusy, setDeleteBusy] = useState(false);
  const [errorMsg, setErrorMsg] = useState("");
  const [okMsg, setOkMsg] = useState("");
  const lyricsTextareaRef = useRef<HTMLTextAreaElement>(null);

  const compositions = useMemo(() => listQuery.data ?? [], [listQuery.data]);
  const selectedItem = useMemo(
    () => compositions.find(c => c.id === activeId) ?? compositions[0] ?? null,
    [compositions, activeId],
  );

  const actualLineCount = useMemo(() => countLyricsLines(lyricsText), [lyricsText]);
  const baseSongCredit = presets?.credit_pricing?.costs?.compose_song ?? 4;
  const baseLyricsCredit = presets?.credit_pricing?.costs?.compose_lyrics ?? 1;
  const estSongCredits = estimateSongCredits(durationSec, baseSongCredit);
  const creditsBalance = usageQuery.data?.wallet?.credits_balance;

  const hydrateFromItem = (item: CompositionItem) => {
    setActiveId(item.id);
    setTitle(item.title);
    setTopic(item.topic || "");
    setLanguage(item.language || "vi");
    if (item.line_count > 0) setLineCount(Math.max(4, Math.min(48, item.line_count)));
    setGenre(item.genre || "ballad");
    setMood(item.mood || "emotional");
    setVocalStyle(item.vocal_style || "female_warm");
    setInstrumental(Boolean(item.instrumental));
    setDurationSec(Math.max(15, Math.min(300, item.duration_sec || 90)));
    setBpm(Math.max(50, Math.min(200, item.bpm || 90)));
    setKeyLabel(item.key_label || "C major");
    setChordsInput((item.chords || []).join(", "));
    setStyleTags(item.style_tags || "");
    setLyricsText(item.lyrics_text || "");
    setErrorMsg("");
  };

  const resetNewDraft = () => {
    setActiveId(null);
    setTitle("");
    setTopic("");
    setLyricsText("");
    setErrorMsg("");
    setOkMsg("");
  };

  const handleGenreChange = (nextGenre: string) => {
    setGenre(nextGenre);
    const info = genres.find(g => g.id === nextGenre);
    if (info) {
      if (info.bpm) setBpm(info.bpm);
      if (info.key) setKeyLabel(info.key);
      if (info.chords?.length) setChordsInput(info.chords.join(", "));
      const moodInfo = moods.find(m => m.id === mood);
      const vocalInfo = vocalStyles.find(v => v.id === (instrumental ? "instrumental" : vocalStyle));
      const tagParts = [info.tags, moodInfo?.tags, vocalInfo?.tags].filter(Boolean);
      if (tagParts.length) setStyleTags(tagParts.join(", "));
    }
  };

  const applyIdea = (idea: ComposeTopicIdea) => {
    setActiveId(null);
    setTitle(idea.title);
    setTopic(idea.topic);
    setLanguage(idea.language);
    setLineCount(idea.line_count);
    setDurationSec(idea.duration_sec);
    setMood(idea.mood);
    handleGenreChange(idea.genre);
    setErrorMsg("");
    setOkMsg("");
  };

  const insertSectionTag = (tag: string) => {
    const el = lyricsTextareaRef.current;
    if (!el) {
      setLyricsText(prev => (prev.trim() ? `${prev.trim()}\n\n${tag}\n` : `${tag}\n`));
      return;
    }
    const start = el.selectionStart ?? lyricsText.length;
    const end = el.selectionEnd ?? lyricsText.length;
    const prefix = start > 0 && !lyricsText.slice(0, start).endsWith("\n") ? "\n\n" : "";
    const insertion = `${prefix}${tag}\n`;
    const next = lyricsText.slice(0, start) + insertion + lyricsText.slice(end);
    setLyricsText(next);
    window.requestAnimationFrame(() => {
      el.focus();
      const pos = start + insertion.length;
      el.setSelectionRange(pos, pos);
    });
  };

  const parseChords = (): string[] =>
    chordsInput
      .split(/[,\-–\s]+/)
      .map(s => s.trim())
      .filter(Boolean)
      .slice(0, 12);

  const handleGenerateLyrics = async () => {
    if (!topic.trim()) {
      setErrorMsg("Vui lòng nhập chủ đề hoặc câu chuyện bài hát trước khi gọi AI viết lời.");
      return;
    }
    setWritingLyrics(true);
    setLyricsStatusMsg("Đang gửi yêu cầu viết lời lên GPU Qwen 3…");
    setLyricsJobId(null);
    setErrorMsg("");
    setOkMsg("");
    try {
      const res = await composeApi.generateLyrics({
        topic: topic.trim(),
        language,
        line_count: lineCount,
        genre,
        mood,
        vocal_style: instrumental ? "instrumental" : vocalStyle,
        instrumental,
        duration_sec: durationSec,
        composition_id: activeId,
      });
      setActiveId(res.composition.id);
      if (res.job) setLyricsJobId(res.job);
      void qc.invalidateQueries({ queryKey: ["compositions"] });
      void qc.invalidateQueries({ queryKey: ["usage-me"] });

      let finalComp = res.composition;
      if (res.pending || finalComp.state === "writing_lyrics") {
        const deadline = Date.now() + 8 * 60 * 1000;
        while (mountedRef.current && Date.now() < deadline) {
          await new Promise(resolve => window.setTimeout(resolve, 2000));
          if (!mountedRef.current) return;
          try {
            const latest = await composeApi.get(finalComp.id);
            finalComp = latest;
            if (latest.job?.id) setLyricsJobId(latest.job.id);
            if (latest.job?.message) setLyricsStatusMsg(latest.job.message);
            if (latest.state !== "writing_lyrics") break;
          } catch {
            // Transient poll error — keep retrying until deadline
          }
        }
      }

      if (!mountedRef.current) return;
      if (finalComp.state === "error") {
        setErrorMsg(finalComp.error || "Không thể viết lời bài hát bằng Qwen 3 (đã hoàn lại 1 credit).");
      } else if (finalComp.state === "cancelled") {
        setOkMsg("Đã hủy tác vụ viết lời và hoàn lại 1 credit.");
      } else if (finalComp.state === "writing_lyrics") {
        setOkMsg("Qwen 3 vẫn đang xử lý ở nền — kết quả sẽ tự hiển thị trong danh sách tác phẩm khi hoàn tất.");
      } else {
        hydrateFromItem(finalComp);
        setOkMsg(
          instrumental
            ? "Đã tạo ý tưởng hòa âm & bộ thẻ phong cách bằng Qwen 3."
            : `Đã tạo lời bài hát gồm đúng ${finalComp.line_count} câu bằng Qwen 3! Bạn có thể chỉnh sửa tự do trước khi sinh nhạc.`,
        );
      }
      await Promise.all([
        qc.invalidateQueries({ queryKey: ["compositions"] }),
        qc.invalidateQueries({ queryKey: ["usage-me"] }),
      ]);
    } catch (reason) {
      if (mountedRef.current) {
        setErrorMsg(reason instanceof Error ? reason.message : "Không thể viết lời bài hát lúc này.");
      }
    } finally {
      if (mountedRef.current) {
        setWritingLyrics(false);
        setLyricsStatusMsg("");
        setLyricsJobId(null);
      }
    }
  };

  const handleGenerateSong = async () => {
    if (!instrumental && !lyricsText.trim()) {
      setErrorMsg("Hãy bấm 'Viết lời bằng AI' hoặc tự nhập lời bài hát trước khi sinh nhạc.");
      return;
    }
    setStartingSong(true);
    setErrorMsg("");
    setOkMsg("");
    try {
      const chords = parseChords();
      let cid = activeId;
      if (!cid) {
        const draft = await composeApi.create({
          title: title.trim() || topic.trim().slice(0, 48) || "Sáng tác mới",
          topic: topic.trim(),
          language,
          line_count: instrumental ? 0 : actualLineCount || lineCount,
          genre,
          mood,
          vocal_style: instrumental ? "instrumental" : vocalStyle,
          instrumental,
          duration_sec: durationSec,
          bpm,
          key_label: keyLabel,
          chords,
          style_tags: styleTags.trim(),
          lyrics_text: instrumental ? "[Instrumental]" : lyricsText.trim(),
        });
        cid = draft.id;
        setActiveId(draft.id);
      }

      const res = await composeApi.generate(cid, {
        title: title.trim() || topic.trim().slice(0, 48) || "Sáng tác mới",
        lyrics_text: instrumental ? "[Instrumental]" : lyricsText.trim(),
        style_tags: styleTags.trim(),
        language,
        genre,
        mood,
        vocal_style: instrumental ? "instrumental" : vocalStyle,
        instrumental,
        duration_sec: durationSec,
        bpm,
        key_label: keyLabel,
        chords,
        seed: -1,
        inference_steps: 8,
      });
      setActiveId(res.composition.id);
      setOkMsg(
        `Đã gửi yêu cầu sinh bản nhạc ${formatDurationBadge(durationSec)} lên GPU ACE-Step 1.5. Tiến trình hiển thị trực tiếp bên phải!`,
      );
      await Promise.all([
        qc.invalidateQueries({ queryKey: ["compositions"] }),
        qc.invalidateQueries({ queryKey: ["usage-me"] }),
      ]);
    } catch (reason) {
      setErrorMsg(reason instanceof Error ? reason.message : "Không thể bắt đầu sinh bản nhạc.");
    } finally {
      setStartingSong(false);
    }
  };

  const handleCancelJob = async (jobId: string) => {
    setCancelling(true);
    setErrorMsg("");
    try {
      await api.cancelJob(jobId);
      await Promise.all([
        qc.invalidateQueries({ queryKey: ["compositions"] }),
        qc.invalidateQueries({ queryKey: ["usage-me"] }),
      ]);
      setOkMsg("Đã gửi lệnh hủy tác vụ và hoàn lại credit.");
    } catch (reason) {
      setErrorMsg(reason instanceof Error ? reason.message : "Không thể hủy tác vụ.");
    } finally {
      setCancelling(false);
    }
  };

  const handleOpenPiano = (item: CompositionItem) => {
    requestPianoPractice({ compositionId: item.id });
    navigate(`/piano?composition=${encodeURIComponent(item.id)}`);
  };

  const handleSendToStudio = async (item: CompositionItem) => {
    setBridgingStudio(true);
    setErrorMsg("");
    try {
      const res = await composeApi.sendToStudio(item.id, { auto_transcribe: true });
      await Promise.all([
        qc.invalidateQueries({ queryKey: ["projects"] }),
        qc.invalidateQueries({ queryKey: ["compositions"] }),
        qc.invalidateQueries({ queryKey: ["usage-me"] }),
      ]);
      navigate(`/p/${encodeURIComponent(res.project.id)}`);
    } catch (reason) {
      setErrorMsg(reason instanceof Error ? reason.message : "Không thể gửi sang Studio.");
    } finally {
      setBridgingStudio(false);
    }
  };

  const handleSendToSongscription = async (item: CompositionItem) => {
    setBridgingSongscription(true);
    setErrorMsg("");
    try {
      const res = await composeApi.sendToSongscription(item.id);
      await Promise.all([
        qc.invalidateQueries({ queryKey: ["songscriptions"] }),
        qc.invalidateQueries({ queryKey: ["compositions"] }),
        qc.invalidateQueries({ queryKey: ["usage-me"] }),
      ]);
      navigate(`/songscription/${encodeURIComponent(res.songscription.id)}`);
    } catch (reason) {
      setErrorMsg(reason instanceof Error ? reason.message : "Không thể chuyển sang Songscription.");
    } finally {
      setBridgingSongscription(false);
    }
  };

  const handleConfirmDelete = async () => {
    if (!deleteTarget) return;
    setDeleteBusy(true);
    try {
      await composeApi.remove(deleteTarget.id);
      if (activeId === deleteTarget.id) resetNewDraft();
      setDeleteTarget(null);
      await qc.invalidateQueries({ queryKey: ["compositions"] });
    } catch (reason) {
      setErrorMsg(reason instanceof Error ? reason.message : "Không thể xóa tác phẩm.");
    } finally {
      setDeleteBusy(false);
    }
  };

  return (
    <div className="cmp-page">
      <header className="cmp-header">
        <div className="cmp-header-copy">
          <span className="cmp-eyebrow">HARMONY AURALIS · SÁNG TÁC AI</span>
          <h1>
            Sáng tác AI — <em>Lời bài hát &amp; Giai điệu</em>
          </h1>
          <p>
            Viết lời đúng số câu, đúng ngôn ngữ bằng <strong>Qwen 3</strong> (Apache 2.0) và tự sinh bản nhạc,
            giai điệu, giọng hát đúng thời lượng bằng <strong>ACE-Step 1.5</strong> (MIT) — liên kết trực tiếp với{" "}
            <strong>Đàn Piano 88 phím</strong> &amp; <strong>Phòng thu Studio</strong>.
          </p>
        </div>
        <div className="cmp-header-meta">
          <span className="cmp-model-pill">
            <span className="cmp-model-dot" aria-hidden="true" />
            Qwen 3 + ACE-Step 1.5 · Modal L4
          </span>
          {creditsBalance != null && (
            <span className="cmp-credit-pill">{creditsBalance} credit khả dụng</span>
          )}
          {activeId && (
            <button type="button" className="cmp-btn-secondary" onClick={resetNewDraft}>
              ＋ Bài mới
            </button>
          )}
        </div>
      </header>

      {!authUser && (
        <div className="cmp-auth-banner" role="region" aria-label="Đăng nhập để sáng tác AI">
          <div>
            <strong>Đăng nhập để sử dụng GPU sáng tác bài hát</strong>
            <span>Tài khoản mới nhận sẵn 50 credit miễn phí để viết lời bằng Qwen 3 và sinh nhạc bằng ACE-Step 1.5.</span>
          </div>
          <button type="button" className="cmp-btn-primary" onClick={onAuth}>
            Đăng nhập ngay
          </button>
        </div>
      )}

      {errorMsg && (
        <div className="cmp-alert is-error" role="alert">
          <span>{errorMsg}</span>
          <button type="button" className="cmp-alert-close" aria-label="Đóng thông báo" onClick={() => setErrorMsg("")}>
            ✕
          </button>
        </div>
      )}

      {okMsg && (
        <div className="cmp-alert is-ok" role="status">
          <span>{okMsg}</span>
          <button type="button" className="cmp-alert-close" aria-label="Đóng thông báo" onClick={() => setOkMsg("")}>
            ✕
          </button>
        </div>
      )}

      <div className="cmp-workspace">
        {/* LEFT COLUMN: 2-Step AI Song Creation Controls */}
        <div className="cmp-col">
          {/* STEP 1: Lyrics Writer */}
          <section className="cmp-card" aria-label="Bước 1: Chủ đề và viết lời AI">
            <div className="cmp-card-head">
              <div>
                <span className="cmp-step-tag">Bước 1 · Qwen 3</span>
                <h2>Ý tưởng &amp; Viết lời bài hát theo yêu cầu</h2>
                <p>Nhập chủ đề, ngôn ngữ và số câu chính xác — AI sẽ chia bố cục Verse / Chorus tự nhiên.</p>
              </div>
            </div>

            <div className="cmp-field">
              <div className="cmp-label-row">
                <label htmlFor="cmp-topic">Chủ đề / Câu chuyện bài hát</label>
                <span className="cmp-label-hint">Gợi ý nhanh bên dưới</span>
              </div>
              <textarea
                id="cmp-topic"
                className="cmp-textarea"
                placeholder="VD: Một chiều mưa nhẹ ở Đà Lạt, hai người ngồi nghe tiếng đàn piano bên quán cà phê nhỏ và nhớ về kỷ niệm đầu tiên…"
                value={topic}
                onChange={e => setTopic(e.target.value)}
              />
              {topicIdeas.length > 0 && (
                <div className="cmp-chips">
                  {topicIdeas.map(idea => (
                    <button
                      key={idea.title}
                      type="button"
                      className="cmp-chip"
                      onClick={() => applyIdea(idea)}
                    >
                      ✦ {idea.title}
                    </button>
                  ))}
                </div>
              )}
            </div>

            <div className="cmp-grid-3">
              <div className="cmp-field">
                <label className="cmp-label-row" htmlFor="cmp-lang">Ngôn ngữ lời</label>
                <select
                  id="cmp-lang"
                  className="cmp-select"
                  value={language}
                  onChange={e => setLanguage(e.target.value)}
                >
                  {languages.map(item => (
                    <option key={item.id} value={item.id}>
                      {item.label}
                    </option>
                  ))}
                </select>
              </div>

              <div className="cmp-field">
                <label className="cmp-label-row" htmlFor="cmp-genre">Thể loại nhạc</label>
                <select
                  id="cmp-genre"
                  className="cmp-select"
                  value={genre}
                  onChange={e => handleGenreChange(e.target.value)}
                >
                  {genres.map(item => (
                    <option key={item.id} value={item.id}>
                      {item.label}
                    </option>
                  ))}
                </select>
              </div>

              <div className="cmp-field">
                <label className="cmp-label-row" htmlFor="cmp-mood">Cảm xúc chủ đạo</label>
                <select
                  id="cmp-mood"
                  className="cmp-select"
                  value={mood}
                  onChange={e => setMood(e.target.value)}
                >
                  {moods.map(item => (
                    <option key={item.id} value={item.id}>
                      {item.label}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div className="cmp-toggle-row">
              <div className="cmp-toggle-copy">
                <strong>Chế độ nhạc không lời (Instrumental)</strong>
                <span>Bật nếu bạn chỉ muốn sinh giai điệu &amp; hòa âm nhạc cụ, không có giọng hát.</span>
              </div>
              <label className="cmp-switch">
                <input
                  type="checkbox"
                  checked={instrumental}
                  onChange={e => setInstrumental(e.target.checked)}
                />
                <span>{instrumental ? "Không lời" : "Có giọng hát"}</span>
              </label>
            </div>

            {!instrumental && (
              <div className="cmp-grid-2">
                <div className="cmp-field">
                  <div className="cmp-label-row">
                    <label htmlFor="cmp-lines">Số câu lời mong muốn</label>
                    <span className="cmp-label-hint">4 – 48 câu</span>
                  </div>
                  <div className="cmp-slider-row">
                    <input
                      id="cmp-lines"
                      className="cmp-range"
                      type="range"
                      min={4}
                      max={48}
                      step={1}
                      value={lineCount}
                      onChange={e => setLineCount(Number(e.target.value))}
                    />
                    <span className="cmp-range-value">{lineCount} câu</span>
                  </div>
                  <div className="cmp-chips">
                    {LINE_PRESETS.map(n => (
                      <button
                        key={n}
                        type="button"
                        className={`cmp-chip ${lineCount === n ? "is-active" : ""}`}
                        onClick={() => setLineCount(n)}
                      >
                        {n} câu
                      </button>
                    ))}
                  </div>
                </div>

                <div className="cmp-field">
                  <label className="cmp-label-row" htmlFor="cmp-vocal">Chất giọng thể hiện</label>
                  <select
                    id="cmp-vocal"
                    className="cmp-select"
                    value={vocalStyle}
                    onChange={e => setVocalStyle(e.target.value)}
                  >
                    {vocalStyles
                      .filter(v => v.id !== "instrumental")
                      .map(item => (
                        <option key={item.id} value={item.id}>
                          {item.label}
                        </option>
                      ))}
                  </select>
                </div>
              </div>
            )}

            <div className="cmp-actions-row">
              <span className="cmp-label-hint">
                {writingLyrics && lyricsStatusMsg ? (
                  <strong>{lyricsStatusMsg}</strong>
                ) : (
                  <>
                    Chi phí viết lời: <strong>{baseLyricsCredit} credit</strong> (Qwen 3 · tự động hoàn nếu lỗi)
                  </>
                )}
              </span>
              <div className="cmp-header-meta">
                {writingLyrics && lyricsJobId && (
                  <button
                    type="button"
                    className="cmp-btn-danger"
                    disabled={cancelling}
                    onClick={() => void handleCancelJob(lyricsJobId)}
                  >
                    {cancelling ? "Đang hủy…" : "Hủy"}
                  </button>
                )}
                <button
                  type="button"
                  className="cmp-btn-primary"
                  disabled={writingLyrics || !topic.trim()}
                  onClick={() => void handleGenerateLyrics()}
                >
                  {writingLyrics
                    ? "Qwen 3 đang sáng tác lời…"
                    : instrumental
                      ? "Tạo ý tưởng hòa âm bằng AI"
                      : `Viết ${lineCount} câu lời bằng AI (${baseLyricsCredit} credit)`}
                </button>
              </div>
            </div>
          </section>

          {/* STEP 2: Lyrics Editor + Duration / Melody Controls -> ACE-Step 1.5 */}
          <section className="cmp-card" aria-label="Bước 2: Chỉnh lời và sinh bản nhạc">
            <div className="cmp-card-head">
              <div>
                <span className="cmp-step-tag">Bước 2 · ACE-Step 1.5</span>
                <h2>Tinh chỉnh Lời, Thời lượng &amp; Sinh Bản nhạc</h2>
                <p>Chỉnh sửa từng câu chữ, chọn thời lượng chính xác (15s – 5 phút), BPM &amp; giọng rồi bấm sinh nhạc.</p>
              </div>
            </div>

            <div className="cmp-field">
              <label className="cmp-label-row" htmlFor="cmp-title">Tiêu đề bài hát</label>
              <input
                id="cmp-title"
                className="cmp-input"
                type="text"
                placeholder="VD: Mưa chiều Đà Lạt"
                value={title}
                onChange={e => setTitle(e.target.value)}
              />
            </div>

            {!instrumental && (
              <div className="cmp-field">
                <div className="cmp-lyrics-toolbar">
                  <label className="cmp-label-row" htmlFor="cmp-lyrics">
                    Lời bài hát (có thể tự gõ hoặc sửa lại)
                  </label>
                  <span
                    className={`cmp-line-counter ${actualLineCount === lineCount && actualLineCount > 0 ? "is-match" : ""}`}
                  >
                    Hiện có: {actualLineCount} câu{actualLineCount === lineCount ? " ✓" : ` / mục tiêu ${lineCount}`}
                  </span>
                </div>
                <div className="cmp-chips">
                  {SECTION_TAGS.map(tag => (
                    <button
                      key={tag}
                      type="button"
                      className="cmp-chip"
                      onClick={() => insertSectionTag(tag)}
                    >
                      + {tag}
                    </button>
                  ))}
                </div>
                <textarea
                  ref={lyricsTextareaRef}
                  id="cmp-lyrics"
                  className="cmp-textarea cmp-lyrics-editor"
                  placeholder={`[Verse 1]\nNhập lời bài hát của bạn tại đây hoặc bấm "Viết lời bằng AI" ở Bước 1…\n\n[Chorus]\n…`}
                  value={lyricsText}
                  onChange={e => setLyricsText(e.target.value)}
                />
              </div>
            )}

            <div className="cmp-field">
              <div className="cmp-label-row">
                <label htmlFor="cmp-duration">Thời lượng bản nhạc mong muốn</label>
                <span className="cmp-label-hint">15 giây – 5 phút (300s)</span>
              </div>
              <div className="cmp-slider-row">
                <input
                  id="cmp-duration"
                  className="cmp-range"
                  type="range"
                  min={15}
                  max={300}
                  step={5}
                  value={durationSec}
                  onChange={e => setDurationSec(Number(e.target.value))}
                />
                <span className="cmp-range-value">{formatDurationBadge(durationSec)}</span>
              </div>
              <div className="cmp-chips">
                {DURATION_PRESETS.map(sec => (
                  <button
                    key={sec}
                    type="button"
                    className={`cmp-chip ${durationSec === sec ? "is-active" : ""}`}
                    onClick={() => setDurationSec(sec)}
                  >
                    {formatDurationBadge(sec)}
                  </button>
                ))}
              </div>
            </div>

            <div className="cmp-grid-3">
              <div className="cmp-field">
                <div className="cmp-label-row">
                  <label htmlFor="cmp-bpm">Nhịp độ (BPM)</label>
                  <span className="cmp-label-hint">{bpm}</span>
                </div>
                <input
                  id="cmp-bpm"
                  className="cmp-range"
                  type="range"
                  min={55}
                  max={190}
                  step={1}
                  value={bpm}
                  onChange={e => setBpm(Number(e.target.value))}
                />
              </div>

              <div className="cmp-field">
                <label className="cmp-label-row" htmlFor="cmp-key">Giọng (Key)</label>
                <select
                  id="cmp-key"
                  className="cmp-select"
                  value={keyLabel}
                  onChange={e => setKeyLabel(e.target.value)}
                >
                  {keysList.map(k => (
                    <option key={k} value={k}>
                      {k}
                    </option>
                  ))}
                </select>
              </div>

              <div className="cmp-field">
                <label className="cmp-label-row" htmlFor="cmp-chords">Vòng hợp âm</label>
                <input
                  id="cmp-chords"
                  className="cmp-input"
                  type="text"
                  placeholder="C, G, Am, F"
                  value={chordsInput}
                  onChange={e => setChordsInput(e.target.value)}
                />
              </div>
            </div>

            <div className="cmp-field">
              <div className="cmp-label-row">
                <label htmlFor="cmp-style-tags">Mô tả nhạc cụ &amp; phong cách (cho ACE-Step 1.5)</label>
                <span className="cmp-label-hint">Tiếng Anh cho độ chính xác cao nhất</span>
              </div>
              <input
                id="cmp-style-tags"
                className="cmp-input"
                type="text"
                placeholder="emotional piano ballad, warm grand piano, soft strings, studio master"
                value={styleTags}
                onChange={e => setStyleTags(e.target.value)}
              />
            </div>

            <div className="cmp-actions-row">
              <span className="cmp-label-hint">
                Chi phí sinh nhạc: <strong>{estSongCredits} credit</strong> ({formatDurationBadge(durationSec)})
              </span>
              <button
                type="button"
                className="cmp-btn-primary"
                disabled={startingSong || (!instrumental && !lyricsText.trim())}
                onClick={() => void handleGenerateSong()}
              >
                {startingSong
                  ? "Đang gửi lên GPU…"
                  : `Sinh bản nhạc & Giai điệu (${estSongCredits} credit)`}
              </button>
            </div>
          </section>
        </div>

        {/* RIGHT COLUMN: Live Player + Studio/Piano Bridge + History */}
        <div className="cmp-col">
          <CompositionPlayerCard
            item={selectedItem}
            cancelling={cancelling}
            bridgingStudio={bridgingStudio}
            bridgingSongscription={bridgingSongscription}
            onCancelJob={id => void handleCancelJob(id)}
            onOpenPiano={handleOpenPiano}
            onSendToStudio={item => void handleSendToStudio(item)}
            onSendToSongscription={item => void handleSendToSongscription(item)}
          />

          <section className="cmp-card" aria-label="Tác phẩm đã sáng tác">
            <div className="cmp-card-head">
              <div>
                <h2>Tác phẩm của tôi ({compositions.length})</h2>
                <p>Chọn tác phẩm để nghe lại, chỉnh sửa lời, tập trên Piano hoặc mở trong Studio.</p>
              </div>
            </div>

            {listQuery.isLoading ? (
              <p className="cmp-label-hint">Đang tải danh sách tác phẩm…</p>
            ) : compositions.length === 0 ? (
              <p className="cmp-label-hint">
                Chưa có tác phẩm nào. Hãy thử một gợi ý chủ đề ở Bước 1 để sáng tác bài hát đầu tiên!
              </p>
            ) : (
              <div className="cmp-list">
                {compositions.map(item => {
                  const isSel = selectedItem?.id === item.id;
                  const isBusy =
                    item.state === "queued" || item.state === "running" || item.state === "writing_lyrics";
                  return (
                    <div
                      key={item.id}
                      role="button"
                      tabIndex={0}
                      className={`cmp-item ${isSel ? "is-selected" : ""}`}
                      onClick={() => hydrateFromItem(item)}
                      onKeyDown={e => {
                        if (e.key === "Enter" || e.key === " ") {
                          e.preventDefault();
                          hydrateFromItem(item);
                        }
                      }}
                    >
                      <div className="cmp-item-main">
                        <div className="cmp-item-top">
                          <span className="cmp-item-title">{item.title}</span>
                          <span
                            className={`cmp-status-badge tone-${
                              isBusy
                                ? "running"
                                : item.state === "done"
                                  ? "done"
                                  : item.state === "error"
                                    ? "error"
                                    : "draft"
                            }`}
                          >
                            {item.state === "writing_lyrics"
                              ? "Đang viết lời…"
                              : isBusy
                                ? "Đang sinh…"
                                : item.state === "done"
                                  ? "Hoàn tất"
                                  : item.state === "error"
                                    ? "Lỗi"
                                    : "Bản nháp"}
                          </span>
                        </div>
                        <div className="cmp-item-meta">
                          <span>{formatDurationBadge(Math.round(item.actual_duration_sec ?? item.duration_sec))}</span>
                          <span>·</span>
                          <span>{item.bpm} BPM</span>
                          <span>·</span>
                          <span>{item.key_label}</span>
                          {item.linked_project_id && (
                            <>
                              <span>·</span>
                              <span>Đã liên kết Studio</span>
                            </>
                          )}
                          <span>·</span>
                          <span>{formatDateTime(item.created_at)}</span>
                        </div>
                      </div>

                      <div className="cmp-item-actions" onClick={e => e.stopPropagation()}>
                        <button
                          type="button"
                          className="cmp-icon-btn"
                          disabled={isBusy}
                          title="Tập tác phẩm này trên đàn Piano 88 phím"
                          onClick={() => handleOpenPiano(item)}
                        >
                          Piano
                        </button>
                        {item.has_audio && (
                          <button
                            type="button"
                            className="cmp-icon-btn"
                            disabled={isBusy || bridgingStudio}
                            title="Mở tác phẩm này trong Phòng thu Studio"
                            onClick={() => void handleSendToStudio(item)}
                          >
                            Studio
                          </button>
                        )}
                        <button
                          type="button"
                          className="cmp-icon-btn is-danger"
                          disabled={isBusy}
                          title="Xóa tác phẩm"
                          aria-label={`Xóa ${item.title}`}
                          onClick={() => setDeleteTarget(item)}
                        >
                          <Icon name="trash" color={colors.danger} size={14} />
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </section>
        </div>
      </div>

      <ConfirmModal
        open={Boolean(deleteTarget)}
        title="Xóa tác phẩm sáng tác"
        tone="danger"
        icon={<Icon name="trash" color={colors.danger} size={18} />}
        message={
          deleteTarget
            ? `Bạn có chắc chắn muốn xóa vĩnh viễn "${deleteTarget.title}" và tệp âm thanh đi kèm không? (Dự án Studio đã tách riêng sẽ không bị xóa).`
            : null
        }
        confirmLabel="Xóa tác phẩm"
        busyLabel="Đang xóa…"
        busy={deleteBusy}
        onClose={() => setDeleteTarget(null)}
        onConfirm={() => void handleConfirmDelete()}
      />
    </div>
  );
}

