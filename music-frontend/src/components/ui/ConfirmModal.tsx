import { useEffect, useId, type ReactNode } from "react";
import { createPortal } from "react-dom";
import "./confirm-modal.css";

export type ConfirmModalTone = "default" | "danger" | "ok";

export interface ConfirmModalProps {
  open: boolean;
  title: string;
  subtitle?: string;
  message?: ReactNode;
  children?: ReactNode;
  tone?: ConfirmModalTone;
  icon?: ReactNode;
  confirmLabel: string;
  cancelLabel?: string;
  busy?: boolean;
  busyLabel?: string;
  showCloseButton?: boolean;
  onClose: () => void;
  onConfirm: () => void | Promise<void>;
}

export function ConfirmModal({
  open,
  title,
  subtitle,
  message,
  children,
  tone = "default",
  icon,
  confirmLabel,
  cancelLabel = "Hủy",
  busy = false,
  busyLabel = "Đang xử lý…",
  showCloseButton = false,
  onClose,
  onConfirm,
}: ConfirmModalProps) {
  const titleId = useId();
  const descId = useId();

  useEffect(() => {
    if (!open || typeof document === "undefined") return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !busy) {
        onClose();
      }
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [open, busy, onClose]);

  if (!open || typeof document === "undefined") return null;

  const confirmBtnClass =
    tone === "danger"
      ? "ui-confirm-btn ui-confirm-btn-danger"
      : tone === "ok"
        ? "ui-confirm-btn ui-confirm-btn-ok"
        : "ui-confirm-btn ui-confirm-btn-primary";

  return createPortal(
    <div
      className="ui-confirm-backdrop"
      role="presentation"
      onMouseDown={e => {
        if (e.target === e.currentTarget && !busy) onClose();
      }}
    >
      <section
        className="ui-confirm-dialog"
        role="alertdialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={message ? descId : undefined}
      >
        <header className="ui-confirm-head">
          <div className="ui-confirm-head-main">
            {icon && (
              <span className={`ui-confirm-badge tone-${tone}`} aria-hidden="true">
                {icon}
              </span>
            )}
            <div className="ui-confirm-title-wrap">
              <h3 id={titleId} className="ui-confirm-title">
                {title}
              </h3>
              {subtitle && <p className="ui-confirm-subtitle">{subtitle}</p>}
            </div>
          </div>
          {showCloseButton && (
            <button
              type="button"
              className="ui-confirm-close"
              disabled={busy}
              onClick={onClose}
              aria-label="Đóng"
            >
              ×
            </button>
          )}
        </header>

        {(message || children) && (
          <div className="ui-confirm-body">
            {message && (
              <div id={descId} className="ui-confirm-message">
                {message}
              </div>
            )}
            {children}
          </div>
        )}

        <footer className="ui-confirm-actions">
          <button
            type="button"
            className="ui-confirm-btn"
            disabled={busy}
            onClick={onClose}
          >
            {cancelLabel}
          </button>
          <button
            type="button"
            className={confirmBtnClass}
            disabled={busy}
            onClick={() => void onConfirm()}
          >
            {busy ? busyLabel : confirmLabel}
          </button>
        </footer>
      </section>
    </div>,
    document.body,
  );
}

export default ConfirmModal;

