import { useState, type FormEvent } from "react";
import { academyApi, type AcademyClassroom, type AcademyLevelTag } from "../api";

type Props = {
  onClose: () => void;
  onCreated: (classroom: AcademyClassroom) => void;
};

const LEVEL_OPTIONS: { value: AcademyLevelTag; label: string }[] = [
  { value: "mixed", label: "Đa trình độ (Nhập môn – Biểu diễn)" },
  { value: "beginner", label: "Nhập môn (Cơ bản / Thiếu nhi)" },
  { value: "intermediate", label: "Trung cấp (Kỹ thuật 2 tay)" },
  { value: "concert", label: "Biểu diễn (Nâng cao / Luyện thi)" },
];

export function CreateClassroomModal({ onClose, onCreated }: Props) {
  const [name, setName] = useState("");
  const [levelTag, setLevelTag] = useState<AcademyLevelTag>("mixed");
  const [teacherName, setTeacherName] = useState("");
  const [description, setDescription] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (saving) return;
    if (!name.trim()) {
      setError("Vui lòng nhập tên lớp học Piano.");
      return;
    }
    setSaving(true);
    setError("");
    try {
      const res = await academyApi.createClassroom({
        name: name.trim(),
        level_tag: levelTag,
        teacher_name: teacherName.trim(),
        description: description.trim(),
      });
      onCreated(res.classroom);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không thể tạo lớp học mới.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div
      className="ac-modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="Tạo lớp học Piano mới"
      onClick={() => { if (!saving) onClose(); }}
    >
      <form className="ac-modal" onClick={e => e.stopPropagation()} onSubmit={handleSubmit}>
        <div className="ac-modal-head">
          <div>
            <span className="ac-eyebrow">HỌC VIỆN · TẠO LỚP MỚI</span>
            <h3>Tạo lớp học Piano</h3>
          </div>
          <button type="button" className="ac-modal-close" disabled={saving} onClick={onClose} aria-label="Đóng">
            ×
          </button>
        </div>

        <div className="ac-modal-body">
          <div className="ac-field">
            <label htmlFor="ac-cls-name">Tên lớp học *</label>
            <input
              id="ac-cls-name"
              className="ac-input"
              value={name}
              onChange={e => setName(e.target.value)}
              placeholder="VD: Piano Cổ điển K12 · Tối Thứ 3-5"
              maxLength={120}
              autoFocus
            />
          </div>

          <div className="ac-field-grid">
            <div className="ac-field">
              <label htmlFor="ac-cls-level">Trình độ mục tiêu</label>
              <select
                id="ac-cls-level"
                className="ac-select"
                value={levelTag}
                onChange={e => setLevelTag(e.target.value as AcademyLevelTag)}
              >
                {LEVEL_OPTIONS.map(opt => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>

            <div className="ac-field">
              <label htmlFor="ac-cls-teacher">Tên giáo viên hiển thị</label>
              <input
                id="ac-cls-teacher"
                className="ac-input"
                value={teacherName}
                onChange={e => setTeacherName(e.target.value)}
                placeholder="Để trống sẽ dùng tên tài khoản"
                maxLength={80}
              />
            </div>
          </div>

          <div className="ac-field">
            <label htmlFor="ac-cls-desc">Mô tả lịch học &amp; mục tiêu</label>
            <textarea
              id="ac-cls-desc"
              className="ac-textarea"
              value={description}
              onChange={e => setDescription(e.target.value)}
              placeholder="Ghi chú lịch tập hàng tuần, yêu cầu về tốc độ luyện và bài kiểm tra cuối khóa..."
              maxLength={500}
            />
          </div>

          {error && <div className="ac-error-text" role="alert">{error}</div>}
        </div>

        <div className="ac-modal-foot">
          <button type="button" className="ac-btn" disabled={saving} onClick={onClose}>
            Hủy
          </button>
          <button type="submit" className="ac-btn ac-btn-primary" disabled={saving}>
            {saving ? "Đang tạo lớp…" : "Tạo lớp & sinh mã mời"}
          </button>
        </div>
      </form>
    </div>
  );
}

