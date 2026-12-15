import { useQuery } from "@tanstack/react-query";
import { useMemo, useState, type FormEvent } from "react";
import { ToggleSwitch } from "@/components/ui/ToggleSwitch";
import { api, type HandSize, type ProjectSummary } from "../../studio/api";
import {
  ACADEMY_LEVEL_LABELS,
  academyApi,
  type AcademyAssignment,
  type AcademyPracticeHand,
} from "../api";

type Props = {
  classroomId: number;
  projects: ProjectSummary[];
  onClose: () => void;
  onCreated: (assignment: AcademyAssignment) => void;
};

export function CreateAssignmentModal({ classroomId, projects, onClose, onCreated }: Props) {
  const readyProjects = useMemo(() => projects.filter(p => p.takes > 0), [projects]);
  const [projectId, setProjectId] = useState<string>(() => readyProjects[0]?.id ?? "");
  const [selectedTakeId, setSelectedTakeId] = useState<string>("");
  const [title, setTitle] = useState("");
  const [instructions, setInstructions] = useState("");
  const [handSize, setHandSize] = useState<HandSize>("medium");
  const [includeFingering, setIncludeFingering] = useState(true);
  const [practiceHand, setPracticeHand] = useState<AcademyPracticeHand>("both");
  const [targetScore, setTargetScore] = useState(80);
  const [targetTempoPct, setTargetTempoPct] = useState(90);
  const [dueAt, setDueAt] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  const projectDetailQuery = useQuery({
    queryKey: ["project", projectId],
    queryFn: () => api.project(projectId),
    enabled: Boolean(projectId),
  });

  const doneTakes = useMemo(
    () => (projectDetailQuery.data?.takes ?? []).filter(t => t.state === "done"),
    [projectDetailQuery.data],
  );

  const effectiveTakeId = doneTakes.some(t => t.id === selectedTakeId)
    ? selectedTakeId
    : (doneTakes[0]?.id ?? "");

  const effectiveTake = doneTakes.find(t => t.id === effectiveTakeId) ?? null;

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (saving) return;
    if (!projectId || !effectiveTakeId) {
      setError("Vui lòng chọn một dự án và bản phối (Take) đã hoàn tất.");
      return;
    }
    setSaving(true);
    setError("");
    try {
      const res = await academyApi.createAssignment(classroomId, {
        project_id: projectId,
        take_id: effectiveTakeId,
        title: title.trim() || undefined,
        instructions: instructions.trim(),
        hand_size: handSize,
        include_fingering: includeFingering,
        practice_hand: practiceHand,
        target_score: targetScore,
        target_tempo_pct: targetTempoPct,
        due_at: dueAt.trim() || null,
      });
      onCreated(res.assignment);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không thể giao bài tập mới.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div
      className="ac-modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="Giao bản phối bài tập cho lớp"
      onClick={() => { if (!saving) onClose(); }}
    >
      <form className="ac-modal" onClick={e => e.stopPropagation()} onSubmit={handleSubmit}>
        <div className="ac-modal-head">
          <div>
            <span className="ac-eyebrow">GIAO BÀI TẬP · PHỔ NHẠC &amp; AI PIANO COACH</span>
            <h3>Giao bản phối cho lớp</h3>
          </div>
          <button type="button" className="ac-modal-close" disabled={saving} onClick={onClose} aria-label="Đóng">
            ×
          </button>
        </div>

        <div className="ac-modal-body">
          {readyProjects.length === 0 ? (
            <div className="ac-empty">
              <h3>Chưa có dự án nào có bản phối hoàn tất</h3>
              <p>
                Hãy tạo ít nhất một bản phối Piano (Take) trong Studio trước, sau đó quay lại đây để giao bài tập kèm
                đánh số ngón cho lớp học.
              </p>
            </div>
          ) : (
            <>
              <div className="ac-field">
                <label htmlFor="ac-asn-proj">1. Chọn dự án âm nhạc *</label>
                <select
                  id="ac-asn-proj"
                  className="ac-select"
                  value={projectId}
                  onChange={e => {
                    setProjectId(e.target.value);
                    setSelectedTakeId("");
                  }}
                >
                  {readyProjects.map(p => (
                    <option key={p.id} value={p.id}>
                      {p.title} ({p.takes} bản phối)
                    </option>
                  ))}
                </select>
              </div>

              <div className="ac-field">
                <label htmlFor="ac-asn-take">2. Chọn bản phối (Take) để giao *</label>
                {projectDetailQuery.isLoading ? (
                  <small>Đang tải danh sách bản phối…</small>
                ) : doneTakes.length === 0 ? (
                  <small>Dự án này chưa có bản phối hoàn tất.</small>
                ) : (
                  <select
                    id="ac-asn-take"
                    className="ac-select"
                    value={effectiveTakeId}
                    onChange={e => {
                      const nextId = e.target.value;
                      setSelectedTakeId(nextId);
                      const picked = doneTakes.find(t => t.id === nextId);
                      if (picked?.hand_size) setHandSize(picked.hand_size);
                    }}
                  >
                    {doneTakes.map(t => {
                      const lvl = t.difficulty_level ? ` · ${ACADEMY_LEVEL_LABELS[t.difficulty_level] ?? t.difficulty_level}` : "";
                      const score = t.difficulty_score != null ? ` · Độ khó ${Math.round(t.difficulty_score)}` : "";
                      return (
                        <option key={t.id} value={t.id}>
                          {t.name || `Take ${t.number}`}
                          {lvl}
                          {score}
                        </option>
                      );
                    })}
                  </select>
                )}
                {effectiveTake?.ergonomic_score != null && (
                  <small>
                    Chỉ số thuận tay (Viterbi): <b>{Math.round(effectiveTake.ergonomic_score)}/100</b>
                  </small>
                )}
              </div>

              <div className="ac-field">
                <label htmlFor="ac-asn-title">Tiêu đề bài tập</label>
                <input
                  id="ac-asn-title"
                  className="ac-input"
                  value={title}
                  onChange={e => setTitle(e.target.value)}
                  placeholder="Để trống sẽ tự động lấy tên Dự án · Bản phối"
                  maxLength={160}
                />
              </div>

              <div className="ac-field-grid">
                <div className="ac-field">
                  <label htmlFor="ac-asn-handsize">Cỡ bàn tay đánh số ngón (1–5)</label>
                  <select
                    id="ac-asn-handsize"
                    className="ac-select"
                    value={handSize}
                    onChange={e => setHandSize(e.target.value as HandSize)}
                  >
                    <option value="small">Tay nhỏ (thiếu nhi / bàn tay nhỏ)</option>
                    <option value="medium">Tay vừa (tiêu chuẩn)</option>
                    <option value="large">Tay lớn (quãng rộng)</option>
                  </select>
                </div>

                <div className="ac-field">
                  <label htmlFor="ac-asn-hand">Tay yêu cầu luyện tập</label>
                  <select
                    id="ac-asn-hand"
                    className="ac-select"
                    value={practiceHand}
                    onChange={e => setPracticeHand(e.target.value as AcademyPracticeHand)}
                  >
                    <option value="both">Hai tay (Tay trái + Tay phải)</option>
                    <option value="R">Chỉ tay phải (Giai điệu)</option>
                    <option value="L">Chỉ tay trái (Đệm hòa âm)</option>
                  </select>
                </div>
              </div>

              <div className="ac-switch-row">
                <div>
                  <strong>Tự động gắn số ngón tay (1–5) lên bản nhạc</strong>
                  <span>Học viên mở bài sẽ thấy ngay phổ nhạc 2 khuông có số ngón phù hợp cỡ tay đã chọn.</span>
                </div>
                <ToggleSwitch
                  checked={includeFingering}
                  label="Tự động gắn số ngón tay"
                  onToggle={() => setIncludeFingering(v => !v)}
                />
              </div>

              <div className="ac-field-grid">
                <div className="ac-field">
                  <label htmlFor="ac-asn-score">Điểm mục tiêu đạt (0–100)</label>
                  <input
                    id="ac-asn-score"
                    type="number"
                    min={40}
                    max={100}
                    step={5}
                    className="ac-input"
                    value={targetScore}
                    onChange={e => setTargetScore(Math.max(0, Math.min(100, Number(e.target.value) || 0)))}
                  />
                </div>

                <div className="ac-field">
                  <label htmlFor="ac-asn-tempo">Tốc độ tối thiểu (%)</label>
                  <select
                    id="ac-asn-tempo"
                    className="ac-select"
                    value={targetTempoPct}
                    onChange={e => setTargetTempoPct(Number(e.target.value))}
                  >
                    <option value={50}>50% (Tập chậm nhập môn)</option>
                    <option value={75}>75% (Tập ổn định nhịp)</option>
                    <option value={90}>90% (Gần tốc độ chuẩn)</option>
                    <option value={100}>100% (Đúng nhịp bản gốc)</option>
                  </select>
                </div>
              </div>

              <div className="ac-field-grid">
                <div className="ac-field">
                  <label htmlFor="ac-asn-due">Hạn nộp bài (tùy chọn)</label>
                  <input
                    id="ac-asn-due"
                    type="date"
                    className="ac-input"
                    value={dueAt}
                    onChange={e => setDueAt(e.target.value)}
                  />
                </div>
                <div className="ac-field">
                  <label htmlFor="ac-asn-note">Ghi chú nhanh</label>
                  <input
                    id="ac-asn-note"
                    className="ac-input"
                    value={instructions}
                    onChange={e => setInstructions(e.target.value)}
                    placeholder="VD: Chú ý vắt ngón cái ở ô nhịp 8–12..."
                    maxLength={1000}
                  />
                </div>
              </div>
            </>
          )}

          {error && <div className="ac-error-text" role="alert">{error}</div>}
        </div>

        <div className="ac-modal-foot">
          <button type="button" className="ac-btn" disabled={saving} onClick={onClose}>
            Hủy
          </button>
          {readyProjects.length > 0 && (
            <button type="submit" className="ac-btn ac-btn-primary" disabled={saving || !effectiveTakeId}>
              {saving ? "Đang giao bài…" : "Giao bài tập cho lớp"}
            </button>
          )}
        </div>
      </form>
    </div>
  );
}

