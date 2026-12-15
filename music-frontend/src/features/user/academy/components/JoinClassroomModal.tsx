import { useState, type FormEvent } from "react";
import { academyApi, type AcademyClassroom } from "../api";

type Props = {
  initialCode?: string;
  onClose: () => void;
  onJoined: (classroom: AcademyClassroom, alreadyMember: boolean) => void;
};

export function JoinClassroomModal({ initialCode = "", onClose, onJoined }: Props) {
  const [inviteCode, setInviteCode] = useState(initialCode.trim().toUpperCase());
  const [displayName, setDisplayName] = useState("");
  const [joining, setJoining] = useState(false);
  const [error, setError] = useState("");

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (joining) return;
    if (!inviteCode.trim()) {
      setError("Vui lòng nhập mã mời lớp học do giáo viên cung cấp (VD: HA-A1B2C3).");
      return;
    }
    setJoining(true);
    setError("");
    try {
      const res = await academyApi.joinClassroom({
        invite_code: inviteCode.trim().toUpperCase(),
        display_name: displayName.trim(),
      });
      onJoined(res.classroom, res.already_member);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không thể tham gia lớp học.");
    } finally {
      setJoining(false);
    }
  };

  return (
    <div
      className="ac-modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="Tham gia lớp học bằng mã mời"
      onClick={() => { if (!joining) onClose(); }}
    >
      <form className="ac-modal" onClick={e => e.stopPropagation()} onSubmit={handleSubmit}>
        <div className="ac-modal-head">
          <div>
            <span className="ac-eyebrow">HỌC VIÊN · THAM GIA MIỄN PHÍ</span>
            <h3>Tham gia lớp học Piano</h3>
          </div>
          <button type="button" className="ac-modal-close" disabled={joining} onClick={onClose} aria-label="Đóng">
            ×
          </button>
        </div>

        <div className="ac-modal-body">
          <div className="ac-field">
            <label htmlFor="ac-join-code">Mã mời lớp học *</label>
            <input
              id="ac-join-code"
              className="ac-input"
              value={inviteCode}
              onChange={e => setInviteCode(e.target.value.toUpperCase())}
              placeholder="VD: HA-9K4M2P"
              maxLength={24}
              autoFocus
            />
            <small>Học viên được tham gia lớp và luyện bài tập AI Piano Coach hoàn toàn miễn phí.</small>
          </div>

          <div className="ac-field">
            <label htmlFor="ac-join-name">Họ tên hiển thị trong bảng điểm</label>
            <input
              id="ac-join-name"
              className="ac-input"
              value={displayName}
              onChange={e => setDisplayName(e.target.value)}
              placeholder="VD: Nguyễn Minh Anh (để trống sẽ lấy tên tài khoản)"
              maxLength={80}
            />
          </div>

          {error && <div className="ac-error-text" role="alert">{error}</div>}
        </div>

        <div className="ac-modal-foot">
          <button type="button" className="ac-btn" disabled={joining} onClick={onClose}>
            Hủy
          </button>
          <button type="submit" className="ac-btn ac-btn-primary" disabled={joining}>
            {joining ? "Đang tham gia…" : "Vào lớp học"}
          </button>
        </div>
      </form>
    </div>
  );
}

