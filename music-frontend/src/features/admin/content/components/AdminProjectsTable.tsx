import { formatDateTime } from "@/components/common";
import type { ProjectSummary } from "../api";

interface AdminProjectsTableProps {
  projects: ProjectSummary[];
  onRequestDelete: (project: ProjectSummary) => void;
}

export function AdminProjectsTable({ projects, onRequestDelete }: AdminProjectsTableProps) {
  if (!projects.length) {
    return <div className="admin-empty">Chưa có dự án nào trong hệ thống.</div>;
  }

  return (
    <div className="admin-table-wrap">
      <table className="admin-table">
        <thead>
          <tr>
            <th>Tên dự án</th>
            <th>Chủ sở hữu</th>
            <th>Bản phối</th>
            <th>Trạng thái</th>
            <th>Ngày tạo</th>
            <th>Thao tác</th>
          </tr>
        </thead>
        <tbody>
          {projects.map(project => {
            const status = project.busy
              ? { text: "Đang xử lý", tone: "accent" as const }
              : project.transcribe?.state === "error"
                ? { text: "Lỗi tách nốt", tone: "danger" as const }
                : project.takes > 0
                  ? { text: "Đã có bản phối", tone: "ok" as const }
                  : { text: "Bản nháp", tone: "warn" as const };
            return (
              <tr key={project.id}>
                <td>
                  <div className="admin-cell-main">
                    <span className="admin-cell-title">{project.title}</span>
                    <span className="admin-cell-sub">{project.id}</span>
                  </div>
                </td>
                <td>
                  {project.owner_email || (project.owner_id != null ? `ID ${project.owner_id}` : "Khách")}
                </td>
                <td className="admin-num">
                  {project.takes} bản phối
                  {project.favorites > 0 ? ` · ${project.favorites} yêu thích` : ""}
                </td>
                <td>
                  <span className={`admin-badge ${status.tone}`}>{status.text}</span>
                </td>
                <td className="admin-num">{formatDateTime(project.created)}</td>
                <td>
                  <button
                    type="button"
                    className="admin-btn admin-btn-sm admin-btn-danger"
                    disabled={project.busy}
                    title={project.busy ? "Đang xử lý, hãy dừng tác vụ trước khi xóa" : "Xóa dự án"}
                    onClick={() => onRequestDelete(project)}
                  >
                    Xóa
                  </button>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

