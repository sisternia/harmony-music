import { useState } from "react";
import { createPortal } from "react-dom";
import type { MergedAdminUser, WalletPlan } from "../api";

const CREDIT_PRESETS = [-50, 50, 200, 500];

interface AdminWalletModalProps {
  user: MergedAdminUser | null;
  saving: boolean;
  onClose: () => void;
  onSave: (payload: { user: MergedAdminUser; plan: WalletPlan; deltaText: string }) => Promise<void>;
}

export function AdminWalletModal({
  user,
  saving,
  onClose,
  onSave,
}: AdminWalletModalProps) {
  const [plan, setPlan] = useState<WalletPlan>(user?.plan ?? "free");
  const [delta, setDelta] = useState<string>("50");

  if (!user || typeof document === "undefined") return null;

  const parsedDelta = Number.parseInt(delta.trim() || "0", 10);
  const previewBalance = Math.max(
    0,
    user.credits_balance + (Number.isNaN(parsedDelta) ? 0 : parsedDelta),
  );

  return createPortal(
    <div
      className="admin-modal-backdrop"
      onMouseDown={e => {
        if (e.target === e.currentTarget && !saving) onClose();
      }}
    >
      <section className="admin-modal" role="dialog" aria-modal="true" aria-label="Điều chỉnh ví credit và gói dịch vụ">
        <header className="admin-modal-head">
          <div>
            <h3>Điều chỉnh ví &amp; gói dịch vụ</h3>
            <p>
              {user.email} · ID {user.user_id}
            </p>
          </div>
          <button
            type="button"
            className="admin-modal-close"
            disabled={saving}
            onClick={onClose}
            aria-label="Đóng"
          >
            ×
          </button>
        </header>

        <div className="admin-modal-body">
          <div className="admin-field">
            <label htmlFor="admin-plan-select">Gói dịch vụ</label>
            <select
              id="admin-plan-select"
              className="admin-select"
              value={plan}
              onChange={e => setPlan(e.target.value as WalletPlan)}
            >
              <option value="free">Miễn phí (10 credit khởi tạo)</option>
              <option value="pro">Pro (200 credit/tháng)</option>
              <option value="academy">Học viện (1.200 credit/tháng)</option>
            </select>
          </div>

          <div className="admin-field">
            <label htmlFor="admin-credit-input">Cộng hoặc trừ Credit AI (nhập 0 nếu chỉ đổi gói)</label>
            <div className="admin-preset-row">
              {CREDIT_PRESETS.map(amount => {
                const str = String(amount);
                return (
                  <button
                    key={amount}
                    type="button"
                    className={`admin-preset-chip ${delta === str ? "active" : ""}`}
                    onClick={() => setDelta(str)}
                  >
                    {amount > 0 ? `+${amount}` : amount}
                  </button>
                );
              })}
              <button
                type="button"
                className={`admin-preset-chip ${delta === "0" ? "active" : ""}`}
                onClick={() => setDelta("0")}
              >
                Chỉ đổi gói
              </button>
            </div>
            <input
              id="admin-credit-input"
              className="admin-input"
              type="number"
              value={delta}
              onChange={e => setDelta(e.target.value)}
              min={-10000}
              max={100000}
            />
          </div>

          <div className="admin-balance-preview">
            <span>Số dư sau cập nhật</span>
            <strong>
              {user.credits_balance.toLocaleString("vi-VN")} → {previewBalance.toLocaleString("vi-VN")} credit
            </strong>
          </div>
        </div>

        <footer className="admin-modal-foot">
          <button
            type="button"
            className="admin-btn admin-btn-ghost"
            disabled={saving}
            onClick={onClose}
          >
            Hủy
          </button>
          <button
            type="button"
            className="admin-btn admin-btn-primary"
            disabled={saving}
            onClick={() => void onSave({ user, plan, deltaText: delta })}
          >
            {saving ? "Đang lưu..." : "Lưu thay đổi"}
          </button>
        </footer>
      </section>
    </div>,
    document.body,
  );
}

