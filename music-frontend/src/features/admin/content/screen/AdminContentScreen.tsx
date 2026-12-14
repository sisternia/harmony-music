import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useGlobalSearchParams } from "expo-router";
import { useCallback, useMemo, useState } from "react";

import { AdminShell, useAdminSession, useAdminToast } from "@/components/admin/AdminShell";
import { ConfirmModal } from "@/components/ui/ConfirmModal";
import { contentApi, type AdminPublicShareRecord, type ProjectSummary } from "../api";
import { AdminProjectsTable } from "../components/AdminProjectsTable";
import { AdminSharesTable } from "../components/AdminSharesTable";
import "../styles/content.css";

type ContentSection = "projects" | "shares";
type ContentConfirmAction =
  | { kind: "delete-project"; project: ProjectSummary }
  | { kind: "revoke-share"; share: AdminPublicShareRecord }
  | null;

export function AdminContentScreen({
  navigate,
  onAuth,
}: {
  navigate: (to: string) => void;
  onAuth: () => void;
}) {
  const qc = useQueryClient();
  const searchParams = useGlobalSearchParams<{ tab?: string | string[] }>();
  const { authUser, isAdmin } = useAdminSession();
  const { toast, showToast } = useAdminToast();

  const rawTab = Array.isArray(searchParams.tab) ? searchParams.tab[0] : searchParams.tab;
  const contentSection: ContentSection = rawTab === "shares" ? "shares" : "projects";

  const [contentSearch, setContentSearch] = useState("");
  const [confirmAction, setConfirmAction] = useState<ContentConfirmAction>(null);
  const [confirmBusy, setConfirmBusy] = useState(false);

  const selectContentSection = useCallback(
    (next: ContentSection) => {
      navigate(next === "shares" ? "/admin/content?tab=shares" : "/admin/content");
    },
    [navigate],
  );

  const projectsQuery = useQuery({
    queryKey: ["admin-projects", authUser?.user_id],
    queryFn: contentApi.listProjects,
    enabled: isAdmin,
    staleTime: 10_000,
    retry: false,
  });

  const analyticsQuery = useQuery({
    queryKey: ["admin-usage", authUser?.user_id],
    queryFn: contentApi.getAnalytics,
    enabled: isAdmin,
    staleTime: 10_000,
    retry: false,
  });

  const filteredProjects = useMemo(() => {
    const list = projectsQuery.data ?? [];
    const q = contentSearch.trim().toLowerCase();
    if (!q) return list;
    return list.filter(
      p =>
        p.title.toLowerCase().includes(q) ||
        (p.owner_email || "").toLowerCase().includes(q) ||
        p.id.toLowerCase().includes(q),
    );
  }, [projectsQuery.data, contentSearch]);

  const filteredShares = useMemo(() => {
    const list = analyticsQuery.data?.public_shares ?? [];
    const q = contentSearch.trim().toLowerCase();
    if (!q) return list;
    return list.filter(
      s =>
        s.title.toLowerCase().includes(q) ||
        s.subtitle.toLowerCase().includes(q) ||
        (s.owner_email || "").toLowerCase().includes(q) ||
        s.token.toLowerCase().includes(q),
    );
  }, [analyticsQuery.data?.public_shares, contentSearch]);

  const handleCopyShareLink = async (token: string) => {
    const shareUrl =
      typeof window !== "undefined"
        ? `${window.location.origin}/piano?share=${encodeURIComponent(token)}`
        : `/piano?share=${encodeURIComponent(token)}`;
    try {
      await navigator.clipboard.writeText(shareUrl);
      showToast("Đã sao chép liên kết chia sẻ vào bộ nhớ tạm.");
    } catch {
      showToast(`Liên kết chia sẻ: ${shareUrl}`);
    }
  };

  const handleConfirm = async () => {
    if (!confirmAction || confirmBusy) return;
    setConfirmBusy(true);
    try {
      if (confirmAction.kind === "delete-project") {
        await contentApi.deleteProject(confirmAction.project.id);
        await qc.invalidateQueries({ queryKey: ["admin-projects"] });
        showToast(`Đã xóa dự án "${confirmAction.project.title}".`);
      } else {
        await contentApi.revokeShare(confirmAction.share.token);
        await qc.invalidateQueries({ queryKey: ["admin-usage"] });
        showToast(`Đã thu hồi liên kết chia sẻ "${confirmAction.share.title}".`);
      }
      setConfirmAction(null);
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Thao tác thất bại.", "error");
    } finally {
      setConfirmBusy(false);
    }
  };

  const sharesSummary = analyticsQuery.data?.shares_summary;

  return (
    <AdminShell
      title="Nội dung & Liên kết chia sẻ"
      subtitle="Kiểm duyệt dự án của người dùng và thu hồi các liên kết chia sẻ công khai."
      navigate={navigate}
      onAuth={onAuth}
      authUser={authUser}
      isAdmin={isAdmin}
      toast={toast}
      onToast={showToast}
      onRefresh={async () => {
        await Promise.all([projectsQuery.refetch(), analyticsQuery.refetch()]);
      }}
      errorBanner={
        projectsQuery.isError
          ? {
              message: `Không thể tải danh sách dự án từ Cover Studio (:8100): ${
                projectsQuery.error instanceof Error ? projectsQuery.error.message : "Lỗi kết nối."
              }`,
              onRetry: () => void projectsQuery.refetch(),
            }
          : null
      }
    >
      <section className="admin-card">
        <div className="admin-toolbar">
          <div className="admin-segmented" role="tablist" aria-label="Phân mục nội dung">
            <button
              type="button"
              role="tab"
              aria-selected={contentSection === "projects"}
              className={contentSection === "projects" ? "active" : ""}
              onClick={() => selectContentSection("projects")}
            >
              Dự án ({projectsQuery.data?.length ?? 0})
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={contentSection === "shares"}
              className={contentSection === "shares" ? "active" : ""}
              onClick={() => selectContentSection("shares")}
            >
              Liên kết chia sẻ ({sharesSummary?.total_shares ?? 0})
            </button>
          </div>
          <input
            className="admin-input"
            value={contentSearch}
            onChange={e => setContentSearch(e.target.value)}
            placeholder={
              contentSection === "projects"
                ? "Tìm dự án theo tên hoặc chủ sở hữu..."
                : "Tìm liên kết theo tên bài hoặc tác giả..."
            }
            aria-label="Tìm kiếm nội dung"
          />
        </div>

        {contentSection === "projects" ? (
          <AdminProjectsTable
            projects={filteredProjects}
            onRequestDelete={project => setConfirmAction({ kind: "delete-project", project })}
          />
        ) : (
          <AdminSharesTable
            shares={filteredShares}
            onCopyLink={token => void handleCopyShareLink(token)}
            onRequestRevoke={share => setConfirmAction({ kind: "revoke-share", share })}
          />
        )}
      </section>

      <ConfirmModal
        open={Boolean(confirmAction)}
        title={confirmAction?.kind === "delete-project" ? "Xóa dự án này?" : "Thu hồi liên kết chia sẻ?"}
        subtitle="Thao tác này không thể hoàn tác."
        tone="danger"
        confirmLabel={confirmAction?.kind === "delete-project" ? "Xác nhận xóa" : "Xác nhận thu hồi"}
        busy={confirmBusy}
        busyLabel="Đang xử lý..."
        showCloseButton
        onClose={() => setConfirmAction(null)}
        onConfirm={handleConfirm}
        message={
          confirmAction?.kind === "delete-project" ? (
            <>
              Toàn bộ tệp âm thanh, MIDI, bản phối và bản nhạc của dự án{" "}
              <strong>{confirmAction.project.title}</strong> sẽ bị xóa khỏi hệ thống.
            </>
          ) : confirmAction?.kind === "revoke-share" ? (
            <>
              Liên kết công khai của bản nhạc <strong>{confirmAction.share.title}</strong> (mã{" "}
              <code>{confirmAction.share.token}</code>) sẽ ngừng hoạt động ngay lập tức.
            </>
          ) : null
        }
      />
    </AdminShell>
  );
}

export default AdminContentScreen;

