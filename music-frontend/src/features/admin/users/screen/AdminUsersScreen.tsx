import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";

import { AdminShell, useAdminSession, useAdminToast } from "@/components/admin/AdminShell";
import { formatDateTime, labelPlan } from "@/components/common";
import { ConfirmModal } from "@/components/ui/ConfirmModal";
import {
  mergeAccountsAndWallets,
  usersApi,
  type MergedAdminUser,
  type RoleCode,
  type WalletPlan,
} from "../api";
import { AdminWalletModal } from "../components/AdminWalletModal";
import "../styles/users.css";

type LockConfirmState = { user: MergedAdminUser; locked: boolean } | null;

export function AdminUsersScreen({
  navigate,
  onAuth,
}: {
  navigate: (to: string) => void;
  onAuth: () => void;
}) {
  const qc = useQueryClient();
  const { authUser, isAdmin } = useAdminSession();
  const { toast, showToast } = useAdminToast();

  const [userSearch, setUserSearch] = useState("");
  const [roleFilter, setRoleFilter] = useState<"all" | RoleCode>("all");
  const [planFilter, setPlanFilter] = useState<"all" | WalletPlan>("all");
  const [statusFilter, setStatusFilter] = useState<"all" | "active" | "locked" | "unverified">("all");

  const [roleBusyId, setRoleBusyId] = useState<number | null>(null);
  const [walletTarget, setWalletTarget] = useState<MergedAdminUser | null>(null);
  const [walletSaving, setWalletSaving] = useState(false);

  const [lockConfirm, setLockConfirm] = useState<LockConfirmState>(null);
  const [lockReason, setLockReason] = useState("");
  const [lockBusy, setLockBusy] = useState(false);

  const accountsQuery = useQuery({
    queryKey: ["admin-accounts", authUser?.user_id],
    queryFn: usersApi.listAccounts,
    enabled: isAdmin,
    staleTime: 15_000,
    retry: false,
  });

  const analyticsQuery = useQuery({
    queryKey: ["admin-usage", authUser?.user_id],
    queryFn: usersApi.getAnalytics,
    enabled: isAdmin,
    staleTime: 10_000,
    retry: false,
  });

  const mergedUsers = useMemo(
    () => mergeAccountsAndWallets(accountsQuery.data ?? [], analyticsQuery.data?.wallets ?? []),
    [accountsQuery.data, analyticsQuery.data?.wallets],
  );

  const filteredUsers = useMemo(() => {
    const q = userSearch.trim().toLowerCase();
    return mergedUsers.filter(u => {
      if (roleFilter !== "all" && u.role_code !== roleFilter) return false;
      if (planFilter !== "all" && u.plan !== planFilter) return false;
      if (statusFilter === "locked" && !u.is_locked) return false;
      if (statusFilter === "active" && (u.is_locked || u.verify_status !== "VERIFIED")) return false;
      if (statusFilter === "unverified" && (u.is_locked || u.verify_status !== "UNVERIFIED")) return false;
      if (!q) return true;
      return u.email.toLowerCase().includes(q) || String(u.user_id).includes(q);
    });
  }, [mergedUsers, userSearch, roleFilter, planFilter, statusFilter]);

  const handleRoleChange = async (user: MergedAdminUser, nextRole: RoleCode) => {
    if (user.role_code === nextRole) return;
    if (authUser && user.user_id === authUser.user_id && nextRole !== "ADMIN") {
      showToast("Không thể tự hạ quyền tài khoản quản trị đang đăng nhập.", "error");
      return;
    }
    setRoleBusyId(user.user_id);
    try {
      await usersApi.updateAccountRole(user.user_id, nextRole);
      await qc.invalidateQueries({ queryKey: ["admin-accounts"] });
      showToast(`Đã cập nhật vai trò ${user.email} thành ${nextRole === "ADMIN" ? "Quản trị" : "Người dùng"}.`);
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Không cập nhật được vai trò.", "error");
    } finally {
      setRoleBusyId(null);
    }
  };

  const handleWalletSave = async ({
    user,
    plan,
    deltaText,
  }: {
    user: MergedAdminUser;
    plan: WalletPlan;
    deltaText: string;
  }) => {
    if (walletSaving) return;
    const delta = Number.parseInt(deltaText.trim() || "0", 10);
    if (Number.isNaN(delta) || delta < -10000 || delta > 100000) {
      showToast("Số credit điều chỉnh không hợp lệ (trong khoảng -10.000 đến 100.000).", "error");
      return;
    }
    setWalletSaving(true);
    try {
      await usersApi.topupWallet(user.user_id, {
        add_credits: delta,
        plan,
        email: user.email,
      });
      await Promise.all([
        qc.invalidateQueries({ queryKey: ["admin-usage"] }),
        qc.invalidateQueries({ queryKey: ["usage-me"] }),
      ]);
      showToast(`Đã cập nhật gói ${labelPlan(plan)} và ví credit cho ${user.email}.`);
      setWalletTarget(null);
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Không cập nhật được ví credit.", "error");
    } finally {
      setWalletSaving(false);
    }
  };

  const handleConfirmLock = async () => {
    if (!lockConfirm || lockBusy) return;
    setLockBusy(true);
    try {
      await usersApi.updateAccountLock(
        lockConfirm.user.user_id,
        lockConfirm.locked,
        lockConfirm.locked ? lockReason.trim() : "",
      );
      await qc.invalidateQueries({ queryKey: ["admin-accounts"] });
      showToast(
        lockConfirm.locked
          ? `Đã khóa tài khoản ${lockConfirm.user.email}.`
          : `Đã mở khóa tài khoản ${lockConfirm.user.email}.`,
      );
      setLockReason("");
      setLockConfirm(null);
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Thao tác khóa/mở khóa thất bại.", "error");
    } finally {
      setLockBusy(false);
    }
  };

  return (
    <AdminShell
      title="Người dùng & Phân quyền"
      subtitle="Quản lý tài khoản đăng ký, vai trò truy cập, gói dịch vụ và ví credit AI."
      navigate={navigate}
      onAuth={onAuth}
      authUser={authUser}
      isAdmin={isAdmin}
      toast={toast}
      onToast={showToast}
      onRefresh={async () => {
        await Promise.all([accountsQuery.refetch(), analyticsQuery.refetch()]);
      }}
      errorBanner={
        analyticsQuery.isError
          ? {
              message: `Không thể tải dữ liệu ví từ Cover Studio (:8100): ${
                analyticsQuery.error instanceof Error ? analyticsQuery.error.message : "Lỗi kết nối."
              }`,
              onRetry: () => void analyticsQuery.refetch(),
            }
          : null
      }
    >
      <section className="admin-card">
        {accountsQuery.isError && (
          <div className="admin-notice" role="status">
            <span>
              Không kết nối được dịch vụ tài khoản Django (:8000). Hiện chỉ hiển thị các ví credit đã phát sinh giao dịch.
            </span>
            <button type="button" className="admin-btn admin-btn-sm" onClick={() => void accountsQuery.refetch()}>
              Kết nối lại
            </button>
          </div>
        )}

        <div className="admin-toolbar">
          <div className="admin-toolbar-group">
            <input
              className="admin-input"
              value={userSearch}
              onChange={e => setUserSearch(e.target.value)}
              placeholder="Tìm theo email hoặc ID người dùng..."
              aria-label="Tìm kiếm tài khoản"
            />
            <select
              className="admin-select"
              value={roleFilter}
              onChange={e => setRoleFilter(e.target.value as "all" | RoleCode)}
              aria-label="Lọc theo vai trò"
            >
              <option value="all">Tất cả vai trò</option>
              <option value="ADMIN">Quản trị viên</option>
              <option value="USER">Người dùng</option>
            </select>
            <select
              className="admin-select"
              value={planFilter}
              onChange={e => setPlanFilter(e.target.value as "all" | WalletPlan)}
              aria-label="Lọc theo gói dịch vụ"
            >
              <option value="all">Tất cả gói</option>
              <option value="free">Miễn phí</option>
              <option value="pro">Pro</option>
              <option value="academy">Học viện</option>
            </select>
            <select
              className="admin-select"
              value={statusFilter}
              onChange={e => setStatusFilter(e.target.value as "all" | "active" | "locked" | "unverified")}
              aria-label="Lọc theo trạng thái tài khoản"
            >
              <option value="all">Tất cả trạng thái</option>
              <option value="active">Đang hoạt động</option>
              <option value="locked">Đang bị khóa</option>
              <option value="unverified">Chưa xác thực</option>
            </select>
          </div>
          <span className="admin-cell-sub">
            Hiển thị {filteredUsers.length} / {mergedUsers.length} tài khoản
          </span>
        </div>

        {filteredUsers.length ? (
          <div className="admin-table-wrap">
            <table className="admin-table">
              <thead>
                <tr>
                  <th>Tài khoản</th>
                  <th>Trạng thái</th>
                  <th>Vai trò</th>
                  <th>Gói dịch vụ</th>
                  <th>Số dư Credit</th>
                  <th>Đã sử dụng</th>
                  <th>Thao tác</th>
                </tr>
              </thead>
              <tbody>
                {filteredUsers.map(u => {
                  const isSelf = authUser?.user_id === u.user_id;
                  return (
                    <tr key={u.user_id}>
                      <td>
                        <div className="admin-cell-main">
                          <span className="admin-cell-title">
                            {u.email} {isSelf ? "(Bạn)" : ""}
                          </span>
                          <span className="admin-cell-sub">
                            ID {u.user_id}
                            {u.create_time ? ` · Tạo ${formatDateTime(u.create_time)}` : ""}
                          </span>
                        </div>
                      </td>
                      <td>
                        {u.is_locked || u.verify_status === "LOCKED" ? (
                          <span className="admin-badge danger">Đang bị khóa</span>
                        ) : u.verify_status === "VERIFIED" ? (
                          <span className="admin-badge ok">Đã xác thực</span>
                        ) : u.verify_status === "UNVERIFIED" ? (
                          <span className="admin-badge warn">Chưa xác thực</span>
                        ) : (
                          <span className="admin-badge">Chưa đồng bộ</span>
                        )}
                      </td>
                      <td>
                        {u.has_django_account ? (
                          <select
                            className="admin-select admin-select-sm"
                            value={u.role_code}
                            disabled={roleBusyId === u.user_id || isSelf}
                            aria-label={`Vai trò của ${u.email}`}
                            title={isSelf ? "Không thể tự thay đổi quyền của chính mình" : "Đổi vai trò tài khoản"}
                            onChange={e => void handleRoleChange(u, e.target.value as RoleCode)}
                          >
                            <option value="USER">Người dùng</option>
                            <option value="ADMIN">Quản trị</option>
                          </select>
                        ) : (
                          <span className={`admin-badge ${u.role_code === "ADMIN" ? "accent" : ""}`}>
                            {u.role_code === "ADMIN" ? "Quản trị" : "Người dùng"}
                          </span>
                        )}
                      </td>
                      <td>
                        <span
                          className={`admin-badge ${
                            u.plan === "academy" ? "accent" : u.plan === "pro" ? "lavender" : ""
                          }`}
                        >
                          {labelPlan(u.plan)}
                        </span>
                      </td>
                      <td className="admin-num">
                        <strong>{u.credits_balance.toLocaleString("vi-VN")}</strong>
                      </td>
                      <td className="admin-num">{u.credits_used.toLocaleString("vi-VN")}</td>
                      <td>
                        <div className="admin-row-actions">
                          <button
                            type="button"
                            className="admin-btn admin-btn-sm"
                            onClick={() => setWalletTarget(u)}
                          >
                            Điều chỉnh ví
                          </button>
                          {u.has_django_account && !isSelf && u.role_code !== "ADMIN" && (
                            <button
                              type="button"
                              className={`admin-btn admin-btn-sm ${u.is_locked ? "admin-btn-ok" : "admin-btn-danger"}`}
                              onClick={() => {
                                setLockReason("");
                                setLockConfirm({ user: u, locked: !u.is_locked });
                              }}
                            >
                              {u.is_locked ? "Mở khóa" : "Khóa"}
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="admin-empty">Không tìm thấy tài khoản nào khớp với bộ lọc hiện tại.</div>
        )}
      </section>

      <AdminWalletModal
        key={walletTarget ? `${walletTarget.user_id}:${walletTarget.plan}` : "closed"}
        user={walletTarget}
        saving={walletSaving}
        onClose={() => setWalletTarget(null)}
        onSave={handleWalletSave}
      />

      <ConfirmModal
        open={Boolean(lockConfirm)}
        title={lockConfirm?.locked ? "Khóa tài khoản người dùng?" : "Mở khóa tài khoản người dùng?"}
        subtitle={
          lockConfirm?.locked
            ? "Tài khoản bị khóa sẽ không thể đăng nhập hoặc sử dụng Studio cho đến khi được mở lại."
            : "Người dùng sẽ có thể đăng nhập và tiếp tục sử dụng hệ thống ngay lập tức."
        }
        tone={lockConfirm?.locked ? "danger" : "ok"}
        confirmLabel={lockConfirm?.locked ? "Xác nhận khóa" : "Xác nhận mở khóa"}
        busy={lockBusy}
        busyLabel="Đang xử lý..."
        showCloseButton
        onClose={() => setLockConfirm(null)}
        onConfirm={handleConfirmLock}
        message={
          lockConfirm ? (
            <>
              {lockConfirm.locked ? "Bạn sắp khóa tài khoản " : "Bạn sắp mở khóa tài khoản "}
              <strong>{lockConfirm.user.email}</strong> (ID {lockConfirm.user.user_id}).
            </>
          ) : null
        }
      >
        {lockConfirm?.locked && (
          <div className="admin-field">
            <label htmlFor="admin-lock-reason">Lý do khóa (tùy chọn)</label>
            <input
              id="admin-lock-reason"
              className="admin-input"
              type="text"
              maxLength={240}
              value={lockReason}
              onChange={e => setLockReason(e.target.value)}
              placeholder="Ví dụ: Vi phạm điều khoản hoặc tạm ngừng theo yêu cầu"
            />
          </div>
        )}
      </ConfirmModal>
    </AdminShell>
  );
}

export default AdminUsersScreen;

