import { createPortal } from "react-dom";
import { formatClock } from "@/components/common";
import { ConfirmModal } from "@/components/ui/ConfirmModal";
import Icon from "../../../../../components/ui/Icon";
import { colors } from "../../../../../theme/colors";
import type { SongscriptionItem } from "../../api";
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
    <ConfirmModal
      open={Boolean(dialog)}
      title={dialog.title}
      message={dialog.message}
      tone={dialog.tone === "danger" ? "danger" : "default"}
      icon={
        <Icon
          name={dialog.tone === "danger" ? "trash" : "songscription"}
          color={dialog.tone === "danger" ? colors.danger : colors.primary}
          size={18}
        />
      }
      confirmLabel={dialog.confirmLabel}
      busy={busy}
      onClose={onClose}
      onConfirm={onConfirm}
    />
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

