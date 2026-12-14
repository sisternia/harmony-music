import { useState } from "react";
import { createPortal } from "react-dom";
import { formatVnd } from "@/features/user/studio/utils/credits";
import type { PaymentOrder, RefundRequestRecord } from "../api";

export type RefundModalState =
  | { mode: "approve"; refund: RefundRequestRecord }
  | { mode: "reject"; refund: RefundRequestRecord }
  | { mode: "direct"; order: PaymentOrder; currentBalance: number }
  | null;

interface AdminRefundModalProps {
  modal: RefundModalState;
  busy: boolean;
  onClose: () => void;
  onCopyText: (text: string, label: string) => void;
  onSubmit: (payload: {
    modal: NonNullable<RefundModalState>;
    txRef: string;
    adminNote: string;
    force: boolean;
  }) => Promise<void>;
}

export function AdminRefundModal({
  modal,
  busy,
  onClose,
  onCopyText,
  onSubmit,
}: AdminRefundModalProps) {
  const [txRef, setTxRef] = useState("");
  const [adminNote, setAdminNote] = useState("");
  const [force, setForce] = useState(false);

  if (!modal || typeof document === "undefined") return null;

  const isReject = modal.mode === "reject";
  const isDirect = modal.mode === "direct";
  const code = isDirect ? modal.order.order_code : modal.refund.order_code;
  const userEmail = isDirect ? modal.order.user_email : modal.refund.user_email;
  const title = isDirect ? modal.order.title : modal.refund.order_title;
  const amountVnd = isDirect ? modal.order.amount_vnd : modal.refund.amount_vnd;
  const creditsGrant = isDirect ? modal.order.credits_grant : modal.refund.credits_grant;
  const curBal = isDirect ? modal.currentBalance : modal.refund.current_credits_balance;
  const bankInfo = isDirect ? null : modal.refund;

  return createPortal(
    <div
      className="admin-modal-backdrop"
      onMouseDown={e => {
        if (e.target === e.currentTarget && !busy) onClose();
      }}
    >
      <section className="admin-modal" role="dialog" aria-modal="true" aria-label="Xử lý hoàn tiền đơn hàng">
        <header className="admin-modal-head">
          <div>
            <h3>
              {isReject
                ? "Từ chối yêu cầu hoàn tiền"
                : isDirect
                  ? "Hoàn tiền trực tiếp đơn hàng"
                  : "Duyệt & Thực hiện hoàn tiền"}
            </h3>
            <p>
              {title} · <code className="admin-mono">{code}</code> · {userEmail}
            </p>
          </div>
          <button
            type="button"
            className="admin-modal-close"
            disabled={busy}
            onClick={onClose}
            aria-label="Đóng"
          >
            ×
          </button>
        </header>

        <div className="admin-modal-body">
          <div className="admin-balance-preview">
            <span>Giá trị hoàn · Thu hồi credit</span>
            <strong>
              {formatVnd(amountVnd)} · −
              {Math.min(curBal, creditsGrant).toLocaleString("vi-VN")} /{" "}
              {creditsGrant.toLocaleString("vi-VN")} cr (ví còn {curBal.toLocaleString("vi-VN")})
            </strong>
          </div>

          {bankInfo && bankInfo.bank_account_no && (
            <div className="admin-field">
              <label>Thông tin tài khoản nhận tiền hoàn của khách</label>
              <div className="admin-balance-preview">
                <span>
                  {bankInfo.bank_name} ·{" "}
                  <strong className="admin-mono">{bankInfo.bank_account_no}</strong> ·{" "}
                  {bankInfo.bank_account_name}
                </span>
                <button
                  type="button"
                  className="admin-btn admin-btn-sm"
                  onClick={() => onCopyText(bankInfo.bank_account_no, "số tài khoản")}
                >
                  Chép STK
                </button>
              </div>
              <p className="admin-cell-sub">Lý do khách gửi: {bankInfo.reason}</p>
            </div>
          )}

          {!isReject && (
            <>
              {curBal < creditsGrant && (
                <div className="admin-notice error" role="alert">
                  <label className="admin-refund-force-check">
                    <input
                      type="checkbox"
                      checked={force}
                      onChange={e => setForce(e.target.checked)}
                    />
                    <span>
                      Khách chỉ còn <strong>{curBal.toLocaleString("vi-VN")} credit</strong> (thiếu{" "}
                      {(creditsGrant - curBal).toLocaleString("vi-VN")} credit so với đơn hàng). Xác nhận vẫn hoàn tiền và trừ số dư về 0.
                    </span>
                  </label>
                </div>
              )}

              <div className="admin-field">
                <label htmlFor="admin-refund-txref">Mã giao dịch hoàn tiền ngân hàng (tùy chọn)</label>
                <input
                  id="admin-refund-txref"
                  className="admin-input"
                  type="text"
                  value={txRef}
                  onChange={e => setTxRef(e.target.value)}
                  placeholder="VD: FT261213REFUND01 (sẽ hiển thị trên biên lai email)"
                />
              </div>

              <div className="admin-field">
                <label htmlFor="admin-refund-note">Ghi chú gửi khách hàng qua Email</label>
                <input
                  id="admin-refund-note"
                  className="admin-input"
                  type="text"
                  value={adminNote}
                  onChange={e => setAdminNote(e.target.value)}
                  placeholder="VD: Đã chuyển hoàn qua BIDV lúc 14:30"
                />
              </div>
            </>
          )}

          {isReject && (
            <div className="admin-field">
              <label htmlFor="admin-refund-reject-note">Lý do từ chối (bắt buộc — gửi qua Email)</label>
              <input
                id="admin-refund-reject-note"
                className="admin-input"
                type="text"
                value={adminNote}
                onChange={e => setAdminNote(e.target.value)}
                placeholder="VD: Tài khoản đã sử dụng gần hết credit của đơn hàng này"
              />
            </div>
          )}
        </div>

        <footer className="admin-modal-foot">
          <button
            type="button"
            className="admin-btn admin-btn-ghost"
            disabled={busy}
            onClick={onClose}
          >
            Hủy
          </button>
          <button
            type="button"
            className={`admin-btn ${isReject ? "admin-btn-danger" : "admin-btn-primary"}`}
            disabled={busy || (!isReject && curBal < creditsGrant && !force)}
            onClick={() => void onSubmit({ modal, txRef, adminNote, force })}
          >
            {busy
              ? "Đang xử lý..."
              : isReject
                ? "Xác nhận từ chối & Gửi mail"
                : "Xác nhận đã hoàn tiền & Gửi mail"}
          </button>
        </footer>
      </section>
    </div>,
    document.body,
  );
}

