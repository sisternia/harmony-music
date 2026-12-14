// Clean, minimalist Piano Cover generator panel (simple presets up front, advanced ML knobs tucked away)
import { useState } from "react";
import type { Config, ContinueFrom, Params, PlanEntitlements, Take } from "../../features/user/studio/api";
import { useT } from "../../i18n";
import { estimateJobCreditsLocal } from "../../features/user/studio/utils/credits";
import { CHANNEL_CFG, GROUPS, LENGTHS, formatTime, formatValue, type SliderDef } from "../../features/user/studio/utils/params";
import { Icon } from "../ui/StudioIcon";
import { StyleSection } from "./StyleSection";

export const DEFAULT_COVER_MODEL_ID = "hub:anime-song/tsumugi-piano-cover-v2";

export function resolveDefaultCoverModel(models: Config["models"]) {
  return (
    models.find((m) => m.id === DEFAULT_COVER_MODEL_ID) ??
    models.find((m) => m.label.includes("anime-song/tsumugi-piano-cover-v2")) ??
    models[0] ??
    null
  );
}

export type Draft = {
  params: Params;
  model: string | null;
  count: number;
  seedLocked: boolean;
  seed: number | null;
};

type StylePreset = {
  id: "faithful" | "balanced" | "expressive";
  label: string;
  desc: string;
  patch: Partial<Params>;
};

const COVER_PRESETS: StylePreset[] = [
  {
    id: "faithful",
    label: "Sát bản gốc",
    desc: "Bám chặt giai điệu & nhịp gốc",
    patch: { source_cfg: 2.5, onset_bias: 5.0, dynamics: 1.0, density: 1.0, fill: 0.0, span: 0.0 },
  },
  {
    id: "balanced",
    label: "Cân bằng",
    desc: "Tự nhiên, mượt mà, dễ nghe",
    patch: { source_cfg: 2.0, onset_bias: 4.0, dynamics: 1.0, density: 1.0, fill: 0.0, span: 0.0 },
  },
  {
    id: "expressive",
    label: "Biểu cảm",
    desc: "Phối dày, sắc thái mạnh & giàu âm",
    patch: { source_cfg: 1.65, onset_bias: 3.0, dynamics: 1.4, density: 1.35, fill: 0.8, span: 0.5 },
  },
];

type Props = {
  config: Config;
  draft: Draft;
  onChange: (draft: Draft) => void;
  continueFrom: ContinueFrom | null;
  continueTake: Take | null;
  onClearContinue: () => void;
  onGenerate: () => void;
  onClose?: () => void;
  onOpenBilling?: () => void;
  entitlements?: PlanEntitlements;
  sourceDuration?: number | null;
  generating: boolean;
  disabled: string | null;
};

export function CreatePanel(props: Props) {
  const { config, draft, onChange, disabled, entitlements } = props;
  const t = useT();
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const [proHintOpen, setProHintOpen] = useState(false);

  const maxTakes = entitlements?.max_takes_per_batch ?? 3;
  const effectiveCount = Math.min(draft.count, maxTakes);

  const defaults = config.defaults;
  const params = draft.params;
  const set = (patch: Partial<Params>) => onChange({ ...draft, params: { ...params, ...patch } });
  const model = resolveDefaultCoverModel(config.models) ?? undefined;
  const maxChannel = model?.num_channels ? model.num_channels - 1 : undefined;

  const rawEffDuration =
    params.seconds != null && props.sourceDuration != null
      ? Math.min(params.seconds, props.sourceDuration)
      : (params.seconds ?? props.sourceDuration ?? null);
  const effectiveDuration =
    rawEffDuration != null && props.continueFrom
      ? Math.max(1, rawEffDuration - props.continueFrom.seconds)
      : rawEffDuration;
  const creditEstimate = estimateJobCreditsLocal("generate", {
    count: effectiveCount,
    durationSec: effectiveDuration,
    pricing: config.credit_pricing,
  });

  const activePreset =
    COVER_PRESETS.find((pr) =>
      Object.entries(pr.patch).every(([k, v]) => Math.abs(Number(params[k as keyof Params]) - Number(v)) < 0.05),
    )?.id ?? null;

  const slider = (def: SliderDef, disabledSlider = false) => {
    const value = params[def.key];
    const isDefault = Math.abs(value - defaults[def.key]) < 1e-9;
    const text = t.params[def.key];
    return (
      <div className={`slider ${disabledSlider ? "disabled" : ""}`} key={def.key}>
        <div className="slider-head">
          <label htmlFor={`p-${def.key}`}>{text.label}</label>
          <span className={`slider-value mono ${isDefault ? "" : "changed"}`}>{formatValue(value, def.step)}</span>
        </div>
        <input
          id={`p-${def.key}`}
          type="range"
          min={def.min}
          max={def.max}
          step={def.step}
          value={value}
          disabled={disabledSlider}
          onChange={(e) => set({ [def.key]: Number(e.target.value) } as Partial<Params>)}
          onDoubleClick={() => set({ [def.key]: defaults[def.key] } as Partial<Params>)}
          style={{ "--fill": `${((value - def.min) / (def.max - def.min)) * 100}%` } as React.CSSProperties}
        />
      </div>
    );
  };

  return (
    <aside className="create create-clean">
      <div className="create-scroll">
        <div className="panel-title">
          <span>
            <Icon name="sparkle" size={16} /> Tạo bản phối Piano
          </span>
          {props.onClose && (
            <button type="button" className="icon-btn" onClick={props.onClose} aria-label="Đóng bảng tạo phối" title="Đóng">
              <Icon name="close" size={16} />
            </button>
          )}
        </div>

        {config.commercial_safe_mode && config.models.length === 0 && (
          <div className="commercial-safe-note" role="status">
            <strong>Chế độ Commercial-Safe</strong>
            <p>
              Trọng số tạo phối nghiên cứu (CC BY-NC 4.0) đang được tắt để đảm bảo tuân thủ thương mại. Hãy dùng chế độ{" "}
              <b>Chỉnh sửa</b> ngay trên Piano Roll và tab <b>4 Trình độ &amp; Ngón tay</b>, hoặc nạp checkpoint thương mại riêng.
            </p>
          </div>
        )}

        {props.continueFrom && (
          <div className="continue-card">
            <Icon name="scissors" />
            <div>
              <b>
                Viết tiếp từ {props.continueTake ? takeLabel(props.continueTake, t) : props.continueFrom.take} ({formatTime(props.continueFrom.seconds)})
              </b>
            </div>
            <button className="icon-btn" onClick={props.onClearContinue} title="Hủy">
              <Icon name="close" size={15} />
            </button>
          </div>
        )}

        <div className="field">
          <label>Phong cách phối</label>
          <div className="create-preset-list">
            {COVER_PRESETS.map((pr) => (
              <button
                key={pr.id}
                type="button"
                className={`create-preset-btn ${activePreset === pr.id ? "on" : ""}`}
                onClick={() => set(pr.patch)}
              >
                <strong>{pr.label}</strong>
                <small>{pr.desc}</small>
              </button>
            ))}
          </div>
        </div>

        <div className="field">
          <label>Độ dài bản tạo</label>
          <div className="segmented">
            {LENGTHS.filter((v) => v !== 90).map((value) => (
              <button
                key={String(value)}
                type="button"
                className={params.seconds === value ? "on" : ""}
                onClick={() => set({ seconds: value })}
              >
                {value == null ? "Cả bài" : `${value}s`}
              </button>
            ))}
          </div>
        </div>

        <div className="field">
          <label>Số phiên bản tạo cùng lúc</label>
          <div className="segmented small">
            {[1, 2, 3].map((n) => {
              const locked = n > maxTakes;
              return (
                <button
                  key={n}
                  type="button"
                  className={effectiveCount === n ? "on" : ""}
                  title={locked ? "Quyền lợi gói Pro Studio / Học viện" : undefined}
                  onClick={() => {
                    if (locked) {
                      setProHintOpen(true);
                      return;
                    }
                    setProHintOpen(false);
                    onChange({ ...draft, count: n });
                  }}
                >
                  {locked ? `${n} bản · Pro` : `${n} bản`}
                </button>
              );
            })}
          </div>
          {proHintOpen && maxTakes < 3 && (
            <p className="muted small" style={{ margin: "6px 0 0", lineHeight: 1.45 }}>
              Gói {entitlements?.label ?? "Miễn phí"} tạo tối đa {maxTakes} bản mỗi lượt. Nâng cấp{" "}
              {props.onOpenBilling ? (
                <button type="button" className="link" onClick={props.onOpenBilling}>
                  Pro Studio
                </button>
              ) : (
                <b>Pro Studio</b>
              )}{" "}
              để tạo 3 bản cùng lúc và ưu tiên hàng đợi (nạp lẻ credit không đổi gói).
            </p>
          )}
        </div>

        <div className="create-advanced-box">
          <button
            type="button"
            className="create-advanced-toggle"
            aria-expanded={advancedOpen}
            onClick={() => setAdvancedOpen((v) => !v)}
          >
            <span>Tùy chỉnh nâng cao (AI)</span>
            <span>{advancedOpen ? "▴" : "▾"}</span>
          </button>

          {advancedOpen && (
            <div className="create-advanced-body">
              {GROUPS.map((group) => (
                <section className="group" key={group.id}>
                  <div className="group-title">
                    {t.groups[group.id].title}
                    {group.id === "arrangement" && (
                      <label className="switch">
                        <input
                          type="checkbox"
                          checked={params.arrangement}
                          onChange={(e) => set({ arrangement: e.target.checked })}
                        />
                        <span />
                      </label>
                    )}
                  </div>
                  {group.sliders.map((def) => slider(def, group.id === "arrangement" && !params.arrangement))}
                </section>
              ))}

              <section className="group">
                <div className="field inline">
                  <label htmlFor="channel">Nghệ sĩ mẫu #</label>
                  <input
                    id="channel"
                    type="number"
                    min={0}
                    max={maxChannel}
                    value={params.channel}
                    disabled={!!params.style}
                    onChange={(e) => set({ channel: Math.max(0, Math.floor(Number(e.target.value) || 0)) })}
                  />
                </div>
                <StyleSection model={model} selected={params.style} onSelect={(style) => set({ style })} />
                {slider(CHANNEL_CFG, !params.channel && !params.style)}

                <label className="seed">
                  <input
                    type="checkbox"
                    checked={draft.seedLocked}
                    onChange={(e) =>
                      onChange({
                        ...draft,
                        seedLocked: e.target.checked,
                        seed: draft.seed ?? Math.floor(Math.random() * 2 ** 31),
                      })
                    }
                  />
                  Khóa mã tạo (Seed)
                  <input
                    className="mono"
                    type="number"
                    value={draft.seed ?? ""}
                    placeholder="Ngẫu nhiên"
                    disabled={!draft.seedLocked}
                    onChange={(e) => onChange({ ...draft, seed: e.target.value === "" ? null : Number(e.target.value) })}
                  />
                </label>
              </section>

              <button
                type="button"
                className="link"
                onClick={() => onChange({ ...draft, params: { ...defaults } })}
              >
                Khôi phục thông số mặc định
              </button>
            </div>
          )}
        </div>
      </div>

      <div className="create-footer">
        <div className="footer-note" role="status">
          <span>
            Dự kiến: <strong>{creditEstimate.summaryText}</strong>
            {entitlements?.priority_queue ? ` · ⚡ ${entitlements.queue_label}` : ""}
          </span>
          {props.onOpenBilling && (
            <>
              {" · "}
              <button type="button" className="link" onClick={props.onOpenBilling}>
                Nạp credit
              </button>
            </>
          )}
        </div>
        <button className="generate" disabled={!!disabled || props.generating} onClick={props.onGenerate}>
          <Icon name="sparkle" size={17} />
          {props.continueFrom ? "Viết tiếp từ vị trí này" : "Tạo bản phối Piano"}
        </button>
        {disabled && <div className="footer-note">{disabled}</div>}
      </div>
    </aside>
  );
}

export function takeLabel(take: Take, t: ReturnType<typeof useT>): string {
  return take.name || t.take(take.number);
}
