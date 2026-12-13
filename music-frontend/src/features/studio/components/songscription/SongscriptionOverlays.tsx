import { createPortal } from "react-dom";
import Icon from "../../../../components/ui/Icon";
import { colors } from "../../../../theme/colors";
import type { SongscriptionItem } from "../../api";
import { formatClock } from "../../utils/lyricsUtils";
import type { ConfirmDialogState } from "./types";

interface SongscriptionConfirmModalProps {
  dialog: ConfirmDialogState | null;
  busy: boolean;
  onClose: () => void;
  onConfirm: () => Promise<void>;
}

export function SongscriptionConfirmModal({
  dialog,
  busy,
  onClose,
  onConfirm,
}: SongscriptionConfirmModalProps) {
  if (!dialog) return null;

  return (
    <div
      className="ss-confirm-backdrop"
      role="presentation"
      onMouseDown={e => {
        if (e.target === e.currentTarget && !busy) onClose();
      }}
    >
      <div
        className="ss-confirm-dialog"
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="ss-confirm-title"
        aria-describedby="ss-confirm-desc"
      >
        <div className="ss-confirm-head">
          <span className={`ss-confirm-badge ${dialog.tone === "danger" ? "is-danger" : ""}`} aria-hidden="true">
            <Icon
              name={dialog.tone === "danger" ? "trash" : "songscription"}
              color={dialog.tone === "danger" ? colors.danger : colors.primary}
              size={18}
            />
          </span>
          <h3 id="ss-confirm-title">{dialog.title}</h3>
        </div>
        <p id="ss-confirm-desc" className="ss-confirm-message">
          {dialog.message}
        </p>
        <div className="ss-confirm-actions">
          <button
            type="button"
            className="ss-secondary-btn"
            disabled={busy}
            onClick={onClose}
          >
            Hủy
          </button>
          <button
            type="button"
            className={dialog.tone === "danger" ? "ss-danger-btn" : "ss-primary-btn"}
            disabled={busy}
            onClick={() => void onConfirm()}
          >
            {busy ? "Đang xử lý…" : dialog.confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
}

interface SongscriptionBackgroundMiniPlayerProps {
  visible: boolean;
  activeItem: SongscriptionItem | null;
  channelLabel: string;
  position: number;
  onOpen: (sessionId: string) => void;
  onPause: () => void;
}

export function SongscriptionBackgroundMiniPlayer({
  visible,
  activeItem,
  channelLabel,
  position,
  onOpen,
  onPause,
}: SongscriptionBackgroundMiniPlayerProps) {
  if (!visible || !activeItem || typeof document === "undefined") return null;

  return createPortal(
    <div className="ss-bg-mini-player" role="region" aria-label="Đang phát nhạc nền Songscription">
      <button
        type="button"
        className="ss-bg-mini-open"
        onClick={() => onOpen(activeItem.id)}
        title="Quay lại màn hình bài hát đang phát"
      >
        <span className="ss-bg-mini-dot" aria-hidden="true">♪</span>
        <span className="ss-bg-mini-info">
          <strong>{activeItem.title}</strong>
          <small>
            {channelLabel} · {formatClock(position)}
          </small>
        </span>
      </button>
      <button
        type="button"
        className="ss-bg-mini-pause"
        onClick={onPause}
        aria-label="Tạm dừng phát nhạc"
        title="Tạm dừng"
      >
        <Icon name="pause" color={colors.text} size={15} />
      </button>
    </div>,
    document.body,
  );
}

