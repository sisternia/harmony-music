// テイクの一覧 (新しい順) と、選んだテイクの詳細
import { useEffect, useRef, useState } from "react";
import type { Config, Params, Take } from "../../features/user/studio/api";
import { progressText, useT } from "../../i18n";
import { ALL_SLIDERS, diffChips, formatTime, formatValue, performerText } from "../../features/user/studio/utils/params";
import { estimateJobCreditsLocal } from "../../features/user/studio/utils/credits";
import { takeLabel } from "./CreatePanel";
import { Icon } from "../ui/StudioIcon";
import { useStyleName } from "./StyleSection";
import { coverBackgrounds } from "../../theme/colors";

type CardProps = {
  take: Take;
  defaults: Params;
  selected: boolean;
  playing: boolean;
  continueLabel: string | null;
  onSelect: () => void;
  onPlay: () => void;
  onFavorite: () => void;
  onReuse: () => void;
  onCancel: () => void;
  onDelete: () => void;
};

/** seed から決まる色の組 (テイクの見分け用) */
export function artStyle(take: Take): React.CSSProperties {
  const index = Math.abs(take.seed + take.number) % coverBackgrounds.length;
  return { background: coverBackgrounds[index] };
}

export function TakeCard(props: CardProps) {
  const { take } = props;
  const t = useT();
  const active = take.state === "queued" || take.state === "running";
  const styleName = useStyleName();
  const chips = diffChips(take.params, props.defaults, t, styleName);
  return (
    <div
      className={`take ${props.selected ? "selected" : ""} ${take.state}`}
      onClick={props.onSelect}
      role="button"
      tabIndex={0}
      onKeyDown={(e) => e.key === "Enter" && props.onSelect()}
    >
      <button
        className="take-art"
        style={artStyle(take)}
        disabled={take.state !== "done"}
        onClick={(e) => {
          e.stopPropagation();
          props.onPlay();
        }}
        title={take.state === "done" ? t.play : undefined}
      >
        {take.state === "done" ? (
          <Icon name={props.playing ? "pause" : "play"} size={20} />
        ) : active ? (
          <span className="spinner" />
        ) : (
          <Icon name="close" size={18} />
        )}
      </button>
      <div className="take-body">
        <div className="take-head">
          <span className="take-name">{takeLabel(take, t)}</span>
          {take.name && <span className="muted small">#{take.number}</span>}
          {take.count > 1 && (
            <span className="muted small" title={t.batchHelp}>
              {take.batch_index + 1}/{take.count}
            </span>
          )}
        </div>
        <div className="chips">
          {props.continueLabel && <span className="chip continue">✂ {props.continueLabel}</span>}
          {take.repaired_from && (
            <span className="chip repaired">
              ✦ Đã chỉnh sửa{take.repair_score != null ? ` · ${take.repair_score}/100` : ""}
            </span>
          )}
          {take.difficulty_level && (
            <span className="chip repaired">
              {
                {
                  beginner: "Nhập môn",
                  intermediate: "Trung cấp",
                  concert: "Biểu diễn",
                  vocal_accompaniment: "Đệm hát",
                }[take.difficulty_level]
              }
              {take.difficulty_score != null ? ` · ${take.difficulty_score}/10` : ""}
              {take.ergonomic_score != null ? ` · Thoải mái ${take.ergonomic_score}` : ""}
            </span>
          )}
          {chips.length ? (
            chips.map((c) => (
              <span className="chip" key={c}>
                {c}
              </span>
            ))
          ) : (
            <span className="chip plain">{t.defaultSettings}</span>
          )}
        </div>
        {active ? (
          <div className="take-progress">
            <div className="bar">
              <div style={{ width: `${Math.round((take.progress ?? 0) * 100)}%` }} />
            </div>
            <span className="muted small">
              {take.state === "queued" ? t.queued : (progressText(t, take.message) ?? t.generating)}
            </span>
          </div>
        ) : take.state === "done" ? (
          <div className="take-meta muted small">
            {formatTime(take.duration ?? 0)} · {t.notes(take.notes)}
          </div>
        ) : (
          <div className="take-meta error small">{take.state === "cancelled" ? t.stopped : take.error}</div>
        )}
      </div>
      <div className="take-actions" onClick={(e) => e.stopPropagation()}>
        {active ? (
          <button className="icon-btn" onClick={props.onCancel} title={t.stop}>
            <Icon name="stop" size={16} />
          </button>
        ) : (
          <>
            <button
              className={`icon-btn star ${take.favorite ? "on" : ""}`}
              onClick={props.onFavorite}
              title={t.favorite}
            >
              <Icon name="star" size={17} filled={take.favorite} />
            </button>
            <button className="icon-btn" onClick={props.onReuse} title={t.reuseHelp}>
              <Icon name="reuse" size={17} />
            </button>
            <button className="icon-btn danger" onClick={props.onDelete} title={t.delete}>
              <Icon name="trash" size={17} />
            </button>
          </>
        )}
      </div>
    </div>
  );
}

export function shortModel(label: string): string {
  const cleaned = label.replace(/\/best\.pt/, "").replace(/ \(Hugging Face\)$/, "");
  const match = cleaned.match(/^(V\d+)\s*\([^)]+\)$/i);
  if (match) return match[1].toUpperCase();
  return cleaned;
}

type DetailProps = {
  take: Take;
  config: Config;
  position: () => number;
  midiUrl: string;
  onRename: (name: string) => void;
  onMemo: (memo: string) => void;
  onFavorite: () => void;
  onReuse: () => void;
  onContinue: (seconds: number) => void;
  onWav: () => Promise<void>;
  onDelete: () => void;
  // 楽譜化 (原曲の音源のないプロジェクトでは scoreBlocked に理由を入れる)
  scoreModel: string | null;
  scoreBlocked: string | null;
  scoreUrl: string;
  onScoreModel: (id: string) => void;
  onScore: () => void;
  onInstantScore?: () => Promise<void>;
  onCancelScore: () => void;
  onOpenScore: () => void;
  onEditRoll?: () => void;
  onArrange?: () => void;
  onPracticePiano?: () => void;
  onShare?: () => Promise<string | void>;
};

function ScoreSection(props: DetailProps) {
  const { take, config } = props;
  const t = useT();
  const [buildingInstant, setBuildingInstant] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!menuOpen) return;
    const onDown = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) setMenuOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, [menuOpen]);

  const score = take.score;
  const active = score?.state === "queued" || score?.state === "running";
  const done = score?.state === "done";
  const models = config.score_models ?? [];
  const blocked = props.scoreBlocked ?? (models.length ? null : t.noScoreModels);
  const aiScoreEstimate = estimateJobCreditsLocal("score", {
    durationSec: take.duration,
    pricing: config.credit_pricing,
  });

  const runInstant = async () => {
    if (!props.onInstantScore || take.state !== "done" || buildingInstant) return;
    setMenuOpen(false);
    setBuildingInstant(true);
    try {
      await props.onInstantScore();
    } finally {
      setBuildingInstant(false);
    }
  };

  const hasSecondaryActions = Boolean(done || (props.onInstantScore && done) || !blocked);

  return (
    <div className="td-score-card">
      <div className="td-score-head">
        <div className="td-score-title">
          <Icon name="score" size={16} />
          <b>Bản nhạc</b>
          {done && score?.measures != null && (
            <span className="td-meta-pill">{score.measures} ô nhịp</span>
          )}
        </div>

        {!active && hasSecondaryActions && (
          <div className="studio-menu-wrap" ref={menuRef}>
            <button
              type="button"
              className="td-icon-trigger"
              aria-label="Tùy chọn bản nhạc"
              aria-expanded={menuOpen}
              onClick={() => setMenuOpen((v) => !v)}
            >
              ⋯
            </button>
            {menuOpen && (
              <div className="studio-menu-dropdown" role="menu">
                {done && (
                  <a role="menuitem" href={props.scoreUrl} download onClick={() => setMenuOpen(false)}>
                    <Icon name="download" size={15} /> Tải tệp MusicXML
                  </a>
                )}
                {props.onInstantScore && done && (
                  <button
                    type="button"
                    role="menuitem"
                    disabled={take.state !== "done" || buildingInstant}
                    onClick={() => void runInstant()}
                  >
                    <Icon name="reuse" size={15} /> Cập nhật Sheet &amp; ngón tay
                  </button>
                )}
                {!blocked && (
                  <button
                    type="button"
                    role="menuitem"
                    disabled={take.state !== "done"}
                    onClick={() => {
                      setMenuOpen(false);
                      props.onScore();
                    }}
                  >
                    <Icon name="sparkle" size={15} />{" "}
                    {done
                      ? `Tạo lại bằng AI nâng cao (${aiScoreEstimate.credits} cr)`
                      : `Tạo bản nhạc AI nâng cao (${aiScoreEstimate.credits} cr)`}
                  </button>
                )}
              </div>
            )}
          </div>
        )}
      </div>

      {models.length > 1 && (
        <div className="field td-score-model">
          <label>Mô hình bản nhạc</label>
          <select
            value={props.scoreModel ?? models[0].id}
            onChange={(e) => props.onScoreModel(e.target.value)}
            disabled={active}
          >
            {models.map((m) => (
              <option key={m.id} value={m.id}>
                {shortModel(m.label)}
              </option>
            ))}
          </select>
        </div>
      )}

      {active ? (
        <div className="take-progress">
          <div className="bar">
            <div style={{ width: `${Math.round((score.progress ?? 0) * 100)}%` }} />
          </div>
          <span className="muted small">
            {score.state === "queued" ? t.scoreQueued : (progressText(t, score.message) ?? t.scoring)}
          </span>
          {score.job && (
            <button className="icon-btn" onClick={props.onCancelScore} title={t.stop}>
              <Icon name="stop" size={14} />
            </button>
          )}
        </div>
      ) : done ? (
        <button type="button" className="btn td-score-cta" onClick={props.onOpenScore}>
          <Icon name="score" size={16} /> Mở bản nhạc (có ngón tay)
        </button>
      ) : props.onInstantScore ? (
        <button
          type="button"
          className="btn td-score-cta"
          disabled={take.state !== "done" || buildingInstant}
          onClick={() => void runInstant()}
          title="Tạo ngay bản nhạc hai khuông kèm số ngón tay gợi ý (1–5)"
        >
          <Icon name="score" size={16} />
          {buildingInstant ? "Đang tạo bản nhạc…" : "Tạo bản nhạc & ngón tay"}
        </button>
      ) : !blocked ? (
        <button
          type="button"
          className="btn td-score-cta"
          disabled={take.state !== "done"}
          onClick={props.onScore}
        >
          <Icon name="score" size={16} /> Tạo bản nhạc AI ({aiScoreEstimate.credits} credit)
        </button>
      ) : (
        <div className="muted small">{blocked}</div>
      )}

      {(score?.state === "error" || score?.state === "cancelled") && (
        <div className="error small td-score-error">{score.state === "cancelled" ? t.stopped : score.error}</div>
      )}
    </div>
  );
}

export function TakeDetail(props: DetailProps) {
  const { take, config } = props;
  const t = useT();
  const takeKey = `${take.id}:${take.name}:${take.memo}`;
  const [draft, setDraft] = useState<{ key: string; name: string; memo: string } | null>(null);
  const name = draft?.key === takeKey ? draft.name : take.name;
  const memo = draft?.key === takeKey ? draft.memo : take.memo;
  const setName = (next: string) => setDraft({ key: takeKey, name: next, memo });
  const setMemo = (next: string) => setDraft({ key: takeKey, name, memo: next });
  const [rendering, setRendering] = useState(false);
  const [shareState, setShareState] = useState<"idle" | "busy" | "copied">("idle");
  const [exportOpen, setExportOpen] = useState(false);
  const [moreOpen, setMoreOpen] = useState(false);
  const exportRef = useRef<HTMLDivElement>(null);
  const moreRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!exportOpen && !moreOpen) return;
    const onDown = (e: MouseEvent) => {
      const target = e.target as Node;
      if (exportOpen && exportRef.current && !exportRef.current.contains(target)) setExportOpen(false);
      if (moreOpen && moreRef.current && !moreRef.current.contains(target)) setMoreOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, [exportOpen, moreOpen]);

  const defaults = config.defaults;
  const styleName = useStyleName();
  const done = take.state === "done";
  const scoreDone = take.score?.state === "done";

  const metaParts: string[] = [];
  if (take.duration != null) metaParts.push(formatTime(take.duration));
  if (take.notes != null) metaParts.push(`${take.notes.toLocaleString("vi-VN")} nốt`);
  metaParts.push(shortModel(take.model.label));

  return (
    <div className="detail td-clean">
      <div className="td-head">
        <div className="td-art" style={artStyle(take)} />
        <div className="detail-title">
          <input
            className="name-input td-name-input"
            value={name}
            placeholder={t.take(take.number)}
            onChange={(e) => setName(e.target.value)}
            onBlur={() => name !== take.name && props.onRename(name)}
            onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
          />
          <div className="td-meta muted small">
            {metaParts.join(" · ")}
          </div>
        </div>
        <div className="td-head-actions">
          <button
            type="button"
            className={`icon-btn star ${take.favorite ? "on" : ""}`}
            onClick={props.onFavorite}
            title={t.favorite}
          >
            <Icon name="star" size={18} filled={take.favorite} />
          </button>

          <div className="studio-menu-wrap" ref={moreRef}>
            <button
              type="button"
              className="td-icon-trigger"
              aria-label="Tác vụ khác cho bản phối"
              aria-expanded={moreOpen}
              onClick={() => setMoreOpen((v) => !v)}
            >
              ⋯
            </button>
            {moreOpen && (
              <div className="studio-menu-dropdown" role="menu">
                {props.onEditRoll && (
                  <button
                    type="button"
                    role="menuitem"
                    disabled={!done}
                    onClick={() => {
                      setMoreOpen(false);
                      props.onEditRoll!();
                    }}
                  >
                    <Icon name="edit" size={15} /> Chỉnh sửa nốt MIDI
                  </button>
                )}
                {props.onArrange && (
                  <button
                    type="button"
                    role="menuitem"
                    disabled={!done}
                    onClick={() => {
                      setMoreOpen(false);
                      props.onArrange!();
                    }}
                  >
                    <Icon name="layers" size={15} /> 4 Trình độ &amp; Ngón tay
                  </button>
                )}
                <button
                  type="button"
                  role="menuitem"
                  disabled={!done}
                  onClick={() => {
                    setMoreOpen(false);
                    props.onContinue(props.position());
                  }}
                >
                  <Icon name="scissors" size={15} /> Viết tiếp từ vị trí này
                </button>
                <div className="td-menu-sep" role="separator" />
                <button
                  type="button"
                  role="menuitem"
                  className="td-menu-danger"
                  onClick={() => {
                    setMoreOpen(false);
                    props.onDelete();
                  }}
                >
                  <Icon name="trash" size={15} /> Xóa bản phối này
                </button>
              </div>
            )}
          </div>
        </div>
      </div>

      <div className="td-primary-stack">
        {props.onPracticePiano && (
          <button
            type="button"
            className="btn primary td-hero-btn"
            disabled={!done}
            onClick={props.onPracticePiano}
            title="Mở bản phối này trên Đàn Piano 88 phím để xem nốt rơi và tập theo"
          >
            <Icon name="piano" size={17} /> Tập trên Piano
          </button>
        )}

        <div className="td-quick-row">
          {props.onShare && (
            <button
              type="button"
              className={`btn td-quick-btn ${shareState === "copied" ? "is-copied" : ""}`}
              disabled={!done || shareState === "busy"}
              onClick={async () => {
                setShareState("busy");
                try {
                  await props.onShare!();
                  setShareState("copied");
                  window.setTimeout(() => setShareState("idle"), 2600);
                } catch {
                  setShareState("idle");
                }
              }}
              title="Tạo liên kết công khai để mở và tập bản phối không cần đăng nhập"
            >
              <Icon name={shareState === "copied" ? "check" : "share"} size={15} />
              {shareState === "copied" ? "Đã chép link" : shareState === "busy" ? "Đang tạo…" : "Chia sẻ"}
            </button>
          )}

          <div className="studio-menu-wrap td-export-wrap" ref={exportRef}>
            <button
              type="button"
              className="btn td-quick-btn"
              disabled={!done || rendering}
              aria-expanded={exportOpen}
              onClick={() => setExportOpen((v) => !v)}
            >
              <Icon name="download" size={15} />
              {rendering ? "Đang xuất…" : "Tải xuống"}
              <Icon name="chevron" size={13} />
            </button>
            {exportOpen && (
              <div className="studio-menu-dropdown" role="menu">
                <a
                  role="menuitem"
                  href={done ? props.midiUrl : undefined}
                  download
                  onClick={() => setExportOpen(false)}
                >
                  <Icon name="download" size={15} /> Tải tệp MIDI (.mid)
                </a>
                <button
                  type="button"
                  role="menuitem"
                  disabled={!done || rendering}
                  onClick={async () => {
                    setExportOpen(false);
                    setRendering(true);
                    try {
                      await props.onWav();
                    } finally {
                      setRendering(false);
                    }
                  }}
                >
                  <Icon name="music" size={15} /> Xuất âm thanh WAV (.wav)
                </button>
                {scoreDone && (
                  <a
                    role="menuitem"
                    href={props.scoreUrl}
                    download
                    onClick={() => setExportOpen(false)}
                  >
                    <Icon name="score" size={15} /> Tải bản nhạc MusicXML
                  </a>
                )}
              </div>
            )}
          </div>
        </div>
      </div>

      <ScoreSection {...props} />

      <details className="detail-more-info">
        <summary>Thông số &amp; ghi chú</summary>
        <table className="params">
          <tbody>
            <tr>
              <th>Ngày tạo</th>
              <td>{new Date(take.created).toLocaleString("vi-VN")}</td>
            </tr>
            <tr>
              <th>{t.seed}</th>
              <td className="mono">{take.seed}</td>
            </tr>
            <tr>
              <th>{t.length}</th>
              <td>{take.params.seconds == null ? t.fullLength : t.chipSeconds(take.params.seconds)}</td>
            </tr>
            <tr className={take.params.channel || take.params.style ? "changed" : ""}>
              <th>{t.performer}</th>
              <td>{performerText(take.params, t, styleName)}</td>
            </tr>
            {ALL_SLIDERS.map((def) => {
              const value = take.params[def.key];
              const changed = Math.abs(value - defaults[def.key]) > 1e-9;
              const off =
                (def.key === "channel_cfg" && !take.params.channel && !take.params.style) ||
                (!take.params.arrangement && ["fill", "above", "span"].includes(def.key));
              return (
                <tr key={def.key} className={`${changed ? "changed" : ""} ${off ? "off" : ""}`}>
                  <th>{t.params[def.key].label}</th>
                  <td className="mono">
                    {formatValue(value, def.step)}
                    {changed && <span className="muted"> {t.defaultValue(formatValue(defaults[def.key], def.step))}</span>}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>

        <label className="memo">
          <span className="muted small">Ghi chú</span>
          <textarea
            value={memo}
            placeholder="Thêm ghi chú cho bản phối này…"
            onChange={(e) => setMemo(e.target.value)}
            onBlur={() => memo !== take.memo && props.onMemo(memo)}
            rows={2}
          />
        </label>
      </details>
    </div>
  );
}
