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
import { isConnectionError, SubmissionUnknownError, submitWithRecovery } from "../utils/jobRecovery";
import "../styles/compose.css";

const LINE_PRESETS = [8, 12, 16, 24] as const;
const DURATION_PRESETS = [30, 60, 90, 120, 180, 240] as const;
const SECTION_TAGS = ["[Verse 1]", "[Pre-Chorus]", "[Chorus]", "[Verse 2]", "[Bridge]", "[Outro]"] as const;

function parseLyricsInput(text: string) {
  const sectionTags: string[] = [];
  let lineCount = 0;
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim();
    if (!line) continue;
    if (/^\[[^\[\]]{1,48}\]$/.test(line)) sectionTags.push(line);
    else lineCount++;
  }
  return { lineCount, sectionTags };
}

const countLyricsLines = (text: string) => parseLyricsInput(text).lineCount;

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
  const pendingLyricsIdRef = useRef<string | null>(null);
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
      pendingLyricsIdRef.current || q.state.data?.some(c => c.state === "queued" || c.state === "running" || c.state === "writing_lyrics")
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

  // Shared settings for the whole song.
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
  const [durationInput, setDurationInput] = useState("90");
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
  const submittingRef = useRef(false);
  const cancelRequestedRef = useRef(false);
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
    () => compositions.find(c => c.id === activeId) ?? null,
    [compositions, activeId],
  );

  // Background polling can recover lyrics even if the original POST response was lost.
  useEffect(() => qc.getQueryCache().subscribe(event => {
    if (event.type !== "updated" || event.query.queryKey[0] !== "compositions") return;
    const items = event.query.state.data as CompositionItem[] | undefined;
    const recovered = items?.find(item => item.id === pendingLyricsIdRef.current);
    if (!recovered) return;
    if (recovered.state === "error" || recovered.state === "cancelled") {
      pendingLyricsIdRef.current = null;
      return;
    }
    if (recovered.state === "writing_lyrics" || countLyricsLines(recovered.lyrics_text) === 0) return;
    setLyricsText(recovered.lyrics_text);
    setTitle(previous => previous.trim() ? previous : recovered.title);
    pendingLyricsIdRef.current = null;
  }), [qc]);

  const { lineCount: actualLineCount, sectionTags } = useMemo(() => parseLyricsInput(lyricsText), [lyricsText]);
  const baseSongCredit = presets?.credit_pricing?.costs?.compose_song ?? 4;
  const baseLyricsCredit = presets?.credit_pricing?.costs?.compose_lyrics ?? 1;
  const estSongCredits = estimateSongCredits(durationSec, baseSongCredit);
  const creditsBalance = usageQuery.data?.wallet?.credits_balance;
  const needsLyrics = !instrumental && actualLineCount === 0;
  const outline = needsLyrics ? sectionTags : [];
  const tooManyTags = outline.length > 48;
  const minLines = Math.min(48, Math.max(4, outline.length));
  const targetLines = Math.max(minLines, lineCount);
  const hasInput = Boolean(topic.trim() || (!instrumental && lyricsText.trim()));
  const totalCredits = estSongCredits + (needsLyrics ? baseLyricsCredit : 0);
  const hasActiveJob = selectedItem != null && ["writing_lyrics", "queued", "running"].includes(selectedItem.state);
  const composing = writingLyrics || startingSong;
  const formBusy = composing || hasActiveJob;

  const refreshCompositions = () => Promise.all([
    qc.invalidateQueries({ queryKey: ["compositions"] }),
    qc.invalidateQueries({ queryKey: ["usage-me"] }),
  ]);

  const hydrateFromItem = (item: CompositionItem) => {
    if (pendingLyricsIdRef.current !== item.id) pendingLyricsIdRef.current = null;
    setActiveId(item.id);
    setTitle(item.title);
    setTopic(item.topic || "");
    setLanguage(item.language || "vi");
    if (item.line_count > 0) setLineCount(Math.max(4, Math.min(48, item.line_count)));
    setGenre(item.genre || "ballad");
    setMood(item.mood || "emotional");
    setVocalStyle(item.vocal_style || "female_warm");
    setInstrumental(Boolean(item.instrumental));
    const duration = Math.max(15, Math.min(300, item.duration_sec || 90));
    setDurationSec(duration);
    setDurationInput(String(duration));
    setBpm(Math.max(50, Math.min(200, item.bpm || 90)));
    setKeyLabel(item.key_label || "C major");
    setChordsInput((item.chords || []).join(", "));
    setStyleTags(item.style_tags || "");
    setLyricsText(item.lyrics_text || "");
    setErrorMsg("");
  };

  const resetNewDraft = () => {
    pendingLyricsIdRef.current = null;
    setActiveId(null);
    setTitle("");
    setTopic("");
    setLyricsText("");
    setErrorMsg("");
    setOkMsg("");
  };

  const updateStyleTags = (nextGenre: string, nextMood: string, nextVocal: string, nextInstrumental: boolean) => {
    const tags = [
      genres.find(item => item.id === nextGenre)?.tags,
      moods.find(item => item.id === nextMood)?.tags,
      vocalStyles.find(item => item.id === (nextInstrumental ? "instrumental" : nextVocal))?.tags,
    ].filter(Boolean);
    if (tags.length) setStyleTags(tags.join(", "));
  };

  const handleGenreChange = (nextGenre: string, nextMood = mood) => {
    setGenre(nextGenre);
    const info = genres.find(g => g.id === nextGenre);
    if (info) {
      if (info.bpm) setBpm(info.bpm);
      if (info.key) setKeyLabel(info.key);
      if (info.chords?.length) setChordsInput(info.chords.join(", "));
      updateStyleTags(nextGenre, nextMood, vocalStyle, instrumental);
    }
  };

  const applyIdea = (idea: ComposeTopicIdea) => {
    pendingLyricsIdRef.current = null;
    setActiveId(null);
    setTitle(idea.title);
    if (actualLineCount > 0) setLyricsText("");
    setTopic(idea.topic);
    setLanguage(idea.language);
    setLineCount(idea.line_count);
    setDurationSec(idea.duration_sec);
    setDurationInput(String(idea.duration_sec));
    setMood(idea.mood);
    handleGenreChange(idea.genre, idea.mood);
    setErrorMsg("");
    setOkMsg("");
  };

  const insertSectionTag = (tag: string) => {
    pendingLyricsIdRef.current = null;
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

  // The API runs lyrics and audio as separate jobs; the form offers one action.
  const writeLyrics = async (draft: CompositionItem): Promise<CompositionItem | null> => {
    setWritingLyrics(true);
    setLyricsStatusMsg("Đang viết lời cho bài hát…");
    pendingLyricsIdRef.current = draft.id;
    const response = await submitWithRecovery({
      submit: () => draft.state === "writing_lyrics"
        ? Promise.resolve({ composition: draft, job: draft.job?.id })
        : composeApi.generateLyrics({
          topic: topic.trim() || title.trim(), language, line_count: targetLines, genre, mood,
          section_tags: outline,
          vocal_style: vocalStyle, instrumental: false, duration_sec: durationSec,
          composition_id: draft.id,
        }),
      read: async () => ({ composition: await composeApi.get(draft.id), job: undefined as string | undefined }),
      accepted: result => Boolean(result.composition.job?.id && result.composition.job.id !== draft.job?.id)
        || (countLyricsLines(result.composition.lyrics_text) > 0 && result.composition.lyrics_text !== draft.lyrics_text),
    });
    let item = response.composition;
    setActiveId(item.id);
    setLyricsJobId(response.job ?? null);
    void refreshCompositions();

    const deadline = Date.now() + 8 * 60 * 1000;
    while (item.state === "writing_lyrics" && Date.now() < deadline) {
      await new Promise(resolve => window.setTimeout(resolve, 2000));
      if (!mountedRef.current || cancelRequestedRef.current) return null;
      try {
        item = await composeApi.get(item.id);
        if (item.job?.id) setLyricsJobId(item.job.id);
      } catch (error) {
        if (!isConnectionError(error)) throw error;
        // A temporary network failure must not submit another paid job.
        continue;
      }
    }
    if (!mountedRef.current || cancelRequestedRef.current) return null;
    if (item.state === "error") throw new Error("Chưa tạo được lời bài hát. Bạn có thể thử lại.");
    if (item.state === "cancelled") return null;
    if (item.state === "writing_lyrics") {
      setOkMsg("Lời vẫn đang được xử lý. Khi hoàn tất, chọn bản nháp trong danh sách và bấm Tạo bài hát để tiếp tục.");
      return null;
    }
    if (countLyricsLines(item.lyrics_text) === 0) throw new Error("Chưa nhận được lời bài hát. Bạn có thể thử lại.");
    setLyricsText(item.lyrics_text);
    pendingLyricsIdRef.current = null;
    setLyricsJobId(null);
    setWritingLyrics(false);
    return item;
  };

  const handleCreateSong = async () => {
    if (submittingRef.current || hasActiveJob) return;
    if (!authUser) {
      onAuth();
      return;
    }
    if (tooManyTags) return;
    if (!hasInput) {
      setErrorMsg("Hãy nhập ý tưởng hoặc lời bài hát của bạn.");
      return;
    }
    if (creditsBalance != null && creditsBalance < totalCredits) {
      setErrorMsg(`Bạn cần ${totalCredits} credit để tạo bài hát này.`);
      return;
    }
    submittingRef.current = true;
    cancelRequestedRef.current = false;
    setStartingSong(true);
    setErrorMsg("");
    setOkMsg("");
    try {
      // Keep completed audio and previously written lyrics intact when starting over.
      const rewritingLyrics = needsLyrics && selectedItem && pendingLyricsIdRef.current !== selectedItem.id
        && countLyricsLines(selectedItem.lyrics_text) > 0;
      let cid = selectedItem?.has_audio || rewritingLyrics ? null : activeId;
      let songLyrics = instrumental ? "[Instrumental]" : lyricsText.trim();
      let songTitle = title.trim();
      const settings = {
        title: songTitle || topic.trim().slice(0, 48) || "Sáng tác mới",
        topic: topic.trim(), language, genre, mood,
        line_count: instrumental ? 0 : needsLyrics ? targetLines : actualLineCount,
        vocal_style: instrumental ? "instrumental" : vocalStyle,
        instrumental, duration_sec: durationSec, bpm, key_label: keyLabel,
        chords: parseChords(),
        style_tags: (topic.trim() && !styleTags.includes(topic.trim())
          ? `${topic.trim().slice(0, 300)}, ${styleTags.trim()}`
          : styleTags.trim()).slice(0, 600),
        lyrics_text: songLyrics,
      };
      if (!cid) {
        const draft = await composeApi.create(settings);
        cid = draft.id;
        setActiveId(cid);
      }
      // Obtain a known draft ID before any paid job, so a lost response can be recovered.
      let draft = await composeApi.get(cid);
      if (draft.job?.kind === "compose_song" && ["queued", "running", "done"].includes(draft.state)) {
        if (!instrumental && countLyricsLines(draft.lyrics_text) > 0) setLyricsText(draft.lyrics_text);
        setOkMsg(draft.has_audio ? "Bài hát đã hoàn tất. Bạn có thể nghe kết quả tại đây." : "Bài hát đang được xử lý, vui lòng chờ kết quả.");
        return;
      }
      if (needsLyrics) {
        const written = pendingLyricsIdRef.current === draft.id && countLyricsLines(draft.lyrics_text) > 0
          ? draft : await writeLyrics(draft);
        if (!written) return;
        draft = written;
        songLyrics = written.lyrics_text;
        setLyricsText(songLyrics);
        songTitle ||= written.title;
        setTitle(songTitle);
      }
      if (!mountedRef.current || cancelRequestedRef.current) return;
      const compositionId = cid;
      const result = await submitWithRecovery({
        submit: () => composeApi.generate(compositionId, {
          ...settings,
          title: songTitle || settings.title,
          line_count: countLyricsLines(songLyrics),
          lyrics_text: songLyrics,
          seed: -1,
          inference_steps: 8,
        }),
        read: async () => ({ composition: await composeApi.get(compositionId), job: "" }),
        accepted: response => response.composition.job?.kind === "compose_song"
          && response.composition.job.id !== draft.job?.id,
      });
      setActiveId(result.composition.id);
      setOkMsg("Đang tạo bài hát. Bạn có thể theo dõi và nghe kết quả tại đây.");
    } catch (reason) {
      if (!(reason instanceof SubmissionUnknownError) && !isConnectionError(reason)) pendingLyricsIdRef.current = null;
      if (mountedRef.current) setErrorMsg(isConnectionError(reason)
        ? "Không thể kết nối máy chủ sáng tác. Vui lòng kiểm tra kết nối hoặc thử lại khi dịch vụ hoạt động."
        : reason instanceof Error ? reason.message : "Chưa tạo được bài hát. Hãy thử lại.");
    } finally {
      submittingRef.current = false;
      if (mountedRef.current) {
        setStartingSong(false);
        setWritingLyrics(false);
        setLyricsJobId(null);
        setLyricsStatusMsg("");
        await refreshCompositions();
      }
    }
  };

  const handleCancelJob = async (jobId: string) => {
    setCancelling(true);
    cancelRequestedRef.current = true;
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
          <span className="cmp-eyebrow">HARMONY AURALIS · VIẾT NHẠC</span>
          <h1>
            Lời bài hát <em>&amp; giai điệu</em>
          </h1>
          <p>Biến ý tưởng của bạn thành bài hát cùng AI.</p>
        </div>
        <div className="cmp-header-meta">
          {creditsBalance != null && (
            <span className="cmp-credit-pill">{creditsBalance} credit khả dụng</span>
          )}
          {activeId && (
            <button type="button" className="cmp-btn-secondary" disabled={composing} onClick={resetNewDraft}>
              ＋ Bài mới
            </button>
          )}
        </div>
      </header>

      {!authUser && (
        <div className="cmp-auth-banner" role="region" aria-label="Đăng nhập để viết nhạc">
          <div>
            <strong>Đăng nhập để viết nhạc</strong>
            <span>Tài khoản mới nhận 10 credit miễn phí.</span>
          </div>
          <button type="button" className="cmp-btn-primary" onClick={onAuth}>
            Đăng nhập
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
        <div className="cmp-col">
          <section className="cmp-card" aria-label="Sáng tác bài hát">
            <form onSubmit={event => { event.preventDefault(); void handleCreateSong(); }}>
              <fieldset className="cmp-form-fields" disabled={formBusy}>
                <div className="cmp-field">
                  <label className="cmp-label-row" htmlFor="cmp-title">Tên bài hát <span className="cmp-label-hint">Không bắt buộc</span></label>
                  <input
                    id="cmp-title"
                    className="cmp-input"
                    type="text"
                    placeholder="VD: Mưa chiều Đà Lạt"
                    value={title}
                    onChange={e => setTitle(e.target.value)}
                  />
                </div>

                <div className="cmp-field">
                  <label className="cmp-label-row" htmlFor="cmp-topic">Ý tưởng bài hát</label>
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
                      onChange={e => {
                        setMood(e.target.value);
                        updateStyleTags(genre, e.target.value, vocalStyle, instrumental);
                      }}
                    >
                      {moods.map(item => (
                        <option key={item.id} value={item.id}>
                          {item.label}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                <div className="cmp-field">
                  <label className="cmp-label-row" htmlFor="cmp-duration">
                    Thời lượng bản nhạc <span className="cmp-label-hint">15–300 giây</span>
                  </label>
                  <div className="cmp-duration-control">
                    <input
                      id="cmp-duration"
                      className="cmp-input cmp-duration-input"
                      type="number"
                      min={15}
                      max={300}
                      step={1}
                      value={durationInput}
                      onChange={e => {
                        const raw = e.target.value;
                        setDurationInput(raw);
                        const value = Number(raw);
                        if (raw && Number.isFinite(value) && value >= 15 && value <= 300) setDurationSec(Math.round(value));
                      }}
                      onBlur={() => {
                        const value = Number(durationInput);
                        const normalized = Math.max(15, Math.min(300, Number.isFinite(value) ? Math.round(value) : durationSec));
                        setDurationSec(normalized);
                        setDurationInput(String(normalized));
                      }}
                      aria-describedby="cmp-duration-help"
                    />
                    <span>giây</span>
                    <span className="cmp-label-hint" id="cmp-duration-help">{formatDurationBadge(durationSec)}</span>
                  </div>
                  <div className="cmp-chips">
                    {DURATION_PRESETS.map(sec => (
                      <button
                        key={sec}
                        type="button"
                        className={`cmp-chip ${durationSec === sec ? "is-active" : ""}`}
                        onClick={() => {
                          setDurationSec(sec);
                          setDurationInput(String(sec));
                        }}
                      >
                        {formatDurationBadge(sec)}
                      </button>
                    ))}
                  </div>
                </div>

                <div className="cmp-toggle-row">
                  <div className="cmp-toggle-copy">
                    <strong>Nhạc không lời</strong>
                    <span>Chỉ tạo giai điệu và hòa âm, không có giọng hát.</span>
                  </div>
                  <label className="cmp-switch">
                    <input
                      type="checkbox"
                      aria-label="Bật nhạc không lời"
                      checked={instrumental}
                      onChange={e => {
                        setInstrumental(e.target.checked);
                        updateStyleTags(genre, mood, vocalStyle, e.target.checked);
                      }}
                    />
                    <span>Bật</span>
                  </label>
                </div>

                {!instrumental && (
                  <div className="cmp-field">
                    <div className="cmp-lyrics-toolbar">
                      <label className="cmp-label-row" htmlFor="cmp-lyrics">
                        Lời bài hát (không bắt buộc)
                      </label>
                      {actualLineCount > 0 && <span className="cmp-label-hint">{actualLineCount} câu</span>}
                    </div>
                    <details className="cmp-advanced cmp-section-tools">
                      <summary>Chèn nhãn phân đoạn (Verse, Chorus…)</summary>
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
                    </details>
                    <textarea
                      ref={lyricsTextareaRef}
                      id="cmp-lyrics"
                      className="cmp-textarea cmp-lyrics-editor"
                      placeholder="Dán lời có sẵn, chèn nhãn để AI viết theo từng đoạn hoặc để trống để AI tự chia đoạn."
                      value={lyricsText}
                      onChange={e => {
                        pendingLyricsIdRef.current = null;
                        setLyricsText(e.target.value);
                      }}
                    />
                    {outline.length > 0 && (
                      <span className="cmp-label-hint" role="status">
                        {tooManyTags
                          ? "Bạn có thể dùng tối đa 48 nhãn. Hãy bớt nhãn để tạo bài hát."
                          : `AI sẽ viết ${targetLines} câu theo đúng thứ tự ${outline.length} đoạn ở trên.`}
                      </span>
                    )}
                  </div>
                )}

                <details className="cmp-advanced">
                  <summary>Phong cách, giọng hát và tùy chỉnh khác</summary>
                  {!instrumental && (
                    <div className="cmp-grid-2">
                      <div className="cmp-field">
                        <div className="cmp-label-row">
                          <label htmlFor="cmp-lines">Số câu khi AI viết lời</label>
                          <span className="cmp-label-hint">{minLines} – 48 câu</span>
                        </div>
                        <div className="cmp-slider-row">
                          <input
                            id="cmp-lines"
                            className="cmp-range"
                            type="range"
                            min={minLines}
                            max={48}
                            step={1}
                            value={targetLines}
                            onChange={e => setLineCount(Number(e.target.value))}
                          />
                          <span className="cmp-range-value">{targetLines} câu</span>
                        </div>
                        <div className="cmp-chips">
                          {LINE_PRESETS.filter(n => n >= minLines).map(n => (
                            <button
                              key={n}
                              type="button"
                              className={`cmp-chip ${targetLines === n ? "is-active" : ""}`}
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
                        onChange={e => {
                          setVocalStyle(e.target.value);
                          updateStyleTags(genre, mood, e.target.value, instrumental);
                        }}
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
                      <label htmlFor="cmp-style-tags">Mô tả nhạc cụ &amp; phong cách</label>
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
                </details>
              </fieldset>
              <div className="cmp-submit-row">
                <div className="cmp-submit-copy" aria-live="polite">
                  <strong>{composing ? (writingLyrics ? lyricsStatusMsg : "Đang chuẩn bị bài hát…") : `Tổng: ${totalCredits} credit`}</strong>
                  <span className="cmp-label-hint">{needsLyrics ? `Viết lời ${baseLyricsCredit} + tạo nhạc ${estSongCredits} credit` : instrumental ? "Tạo nhạc không lời" : "Tạo nhạc từ lời bạn đã nhập"}</span>
                </div>
                <div className="cmp-submit-actions">
                  {writingLyrics && lyricsJobId && (
                    <button type="button" className="cmp-btn-danger" disabled={cancelling} onClick={() => void handleCancelJob(lyricsJobId)}>
                      {cancelling ? "Đang hủy…" : "Hủy"}
                    </button>
                  )}
                  <button type="submit" className="cmp-btn-primary" disabled={formBusy || !hasInput || tooManyTags}>
                    {formBusy ? "Đang sáng tác…" : "Tạo bài hát"}
                  </button>
                </div>
              </div>
            </form>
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
                <p>Chọn tác phẩm để nghe lại, chỉnh sửa lời hoặc mở trong Studio.</p>
              </div>
            </div>

            {listQuery.isLoading ? (
              <p className="cmp-label-hint">Đang tải danh sách tác phẩm…</p>
            ) : compositions.length === 0 ? (
              <p className="cmp-label-hint">
                Chưa có tác phẩm nào. Hãy nhập một ý tưởng để sáng tác bài hát đầu tiên!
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
                      onClick={() => { if (!composing) hydrateFromItem(item); }}
                      onKeyDown={e => {
                        if (composing) return;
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
                            className={`cmp-status-badge tone-${isBusy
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

