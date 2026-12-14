import { formatDateTime } from "@/components/common";
import type { AdminPublicShareRecord } from "../api";

interface AdminSharesTableProps {
  shares: AdminPublicShareRecord[];
  onCopyLink: (token: string) => void;
  onRequestRevoke: (share: AdminPublicShareRecord) => void;
}

export function AdminSharesTable({
  shares,
  onCopyLink,
  onRequestRevoke,
}: AdminSharesTableProps) {
  if (!shares.length) {
    return <div className="admin-empty">Chưa có liên kết chia sẻ công khai nào đang hoạt động.</div>;
  }

  return (
    <div className="admin-table-wrap">
      <table className="admin-table">
        <thead>
          <tr>
            <th>Bản nhạc chia sẻ</th>
            <th>Người tạo</th>
            <th>Độ khó / Công thái học</th>
            <th>Lượt xem</th>
            <th>Ngày tạo</th>
            <th>Thao tác</th>
          </tr>
        </thead>
        <tbody>
          {shares.map(share => (
            <tr key={share.token}>
              <td>
                <div className="admin-cell-main">
                  <span className="admin-cell-title">{share.title}</span>
                  <span className="admin-cell-sub">
                    {share.subtitle || share.take_id} · Mã {share.token}
                  </span>
                </div>
              </td>
              <td>{share.owner_email || "Khách"}</td>
              <td className="admin-num">
                {share.difficulty_score != null ? `${share.difficulty_score.toFixed(1)}/10` : "—"}
                {share.ergonomic_score != null ? ` · ${share.ergonomic_score}/100` : ""}
              </td>
              <td className="admin-num">
                <strong>{share.views}</strong>
              </td>
              <td className="admin-num">{formatDateTime(share.created_at)}</td>
              <td>
                <div className="admin-row-actions">
                  <button
                    type="button"
                    className="admin-btn admin-btn-sm"
                    onClick={() => onCopyLink(share.token)}
                  >
                    Sao chép link
                  </button>
                  <button
                    type="button"
                    className="admin-btn admin-btn-sm admin-btn-danger"
                    onClick={() => onRequestRevoke(share)}
                  >
                    Thu hồi
                  </button>
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

