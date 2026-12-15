import { useQuery } from "@tanstack/react-query";
import { useMemo, useState, type FormEvent } from "react";
import { ToggleSwitch } from "@/components/ui/ToggleSwitch";
import { api, type ProjectSummary } from "../../studio/api";
import {
  EXPLORE_GENRES,
  EXPLORE_LEVEL_LABELS,
  exploreApi,
  type ExploreGenre,
  type ExploreItem,
} from "../api";

type Props = {
  projects: ProjectSummary[];
  onClose: () => void;
  onPublished: (item: ExploreItem) => void;
};

const PUBLISH_GENRES = EXPLORE_GENRES.filter((g): g is { id: ExploreGenre; label: string } => g.id !== "all");

export function PublishArrangementModal({ projects, onClose, onPublished }: Props) {
  const readyProjects = useMemo(() => projects.filter(p => p.takes > 0), [projects]);
  const [projectId, setProjectId] = useState<string>(() => readyProjects[0]?.id ?? "");
  const [selectedTakeId, setSelectedTakeId] = useState<string>("");
  const [title, setTitle] = useState("");
  const [composer, setComposer] = useState("");
  const [genre, setGenre] = useState<ExploreGenre>("ballad");
  const [description, setDescription] = useState("");
  const [allowClone, setAllowClone] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  const detailQuery = useQuery({
    queryKey: ["project", projectId],
    queryFn: () => api.project(projectId),
    enabled: Boolean(projectId),
  });

  const doneTakes = useMemo(
    () => (detailQuery.data?.takes ?? []).filter(t => t.state === "done"),
    [detailQuery.data],
  );

  const effectiveTakeId = doneTakes.some(t => t.id === selectedTakeId)
    ? selectedTakeId
    : (doneTakes[0]?.id ?? "");

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (saving) return;
    if (!projectId || !effectiveTakeId) {
      setError("Vui lòng chọn dự án và bản phối (Take) đã hoàn tất.");
      return;
    }
    setSaving(true);
    setError("");
    try {
      const res = await exploreApi.publish({
        project_id: projectId,
        take_id: effectiveTakeId,
        title: title.trim() || undefined,
        composer: composer.trim(),
        description: description.trim(),
        genre,
        allow_clone: allowClone,
      });
      onPublished(res.item);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không thể đăng bản phối lên Thư viện Khám phá.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div
      className="ex-modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="Đăng bản phối lên Thư viện Khám phá"
      onClick={() => { if (!saving) onClose(); }}
    >
      <form className="ex-modal" onClick={e => e.stopPropagation()} onSubmit={handleSubmit}>
        <div className="ex-modal-head">
          <div>
            <span className="ex-eyebrow">CỘNG ĐỒNG · CHIA SẺ BẢN PHỐI</span>
            <h3>Đăng bản phối lên Thư viện Khám phá</h3>
          </div>
          <button type="button" className="ex-modal-close" disabled={saving} onClick={onClose} aria-label="Đóng">
            ×
          </button>
        </div>

        <div className="ex-modal-body">
          {readyProjects.length === 0 ? (
            <div className="ex-empty">
              <h3>Bạn chưa có bản phối nào sẵn sàng</h3>
              <p>
                Hãy tạo ít nhất một bản phối Piano (Take) trong Studio (hoặc lưu một bài mẫu về Studio rồi chuyển soạn),
                sau đó quay lại đây để chia sẻ với cộng đồng!
              </p>
            </div>
          ) : (
            <>
              <div className="ex-field">
                <label htmlFor="ex-pub-proj">1. Chọn dự án *</label>
                <select
                  id="ex-pub-proj"
                  className="ex-select"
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

              <div className="ex-field">
                <label htmlFor="ex-pub-take">2. Chọn bản phối (Take) *</label>
                {detailQuery.isLoading ? (
                  <small>Đang tải danh sách bản phối…</small>
                ) : doneTakes.length === 0 ? (
                  <small>Dự án này chưa có bản phối hoàn tất.</small>
                ) : (
                  <select
                    id="ex-pub-take"
                    className="ex-select"
                    value={effectiveTakeId}
                    onChange={e => setSelectedTakeId(e.target.value)}
                  >
                    {doneTakes.map(t => {
                      const lvl = t.difficulty_level ? ` · ${EXPLORE_LEVEL_LABELS[t.difficulty_level] ?? t.difficulty_level}` : "";
                      return (
                        <option key={t.id} value={t.id}>
                          {t.name || `Take ${t.number}`}
                          {lvl}
                        </option>
                      );
                    })}
                  </select>
                )}
              </div>

              <div className="ex-field-grid">
                <div className="ex-field">
                  <label htmlFor="ex-pub-title">Tên hiển thị</label>
                  <input
                    id="ex-pub-title"
                    className="ex-input"
                    value={title}
                    onChange={e => setTitle(e.target.value)}
                    placeholder="Để trống sẽ lấy tên dự án"
                    maxLength={140}
                  />
                </div>
                <div className="ex-field">
                  <label htmlFor="ex-pub-genre">Thể loại</label>
                  <select
                    id="ex-pub-genre"
                    className="ex-select"
                    value={genre}
                    onChange={e => setGenre(e.target.value as ExploreGenre)}
                  >
                    {PUBLISH_GENRES.map(g => (
                      <option key={g.id} value={g.id}>
                        {g.label}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              <div className="ex-field">
                <label htmlFor="ex-pub-composer">Tác giả / Nguồn bài (tùy chọn)</label>
                <input
                  id="ex-pub-composer"
                  className="ex-input"
                  value={composer}
                  onChange={e => setComposer(e.target.value)}
                  placeholder="VD: Joe Hisaishi, Yiruma, Sáng tác cá nhân..."
                  maxLength={100}
                />
              </div>

              <div className="ex-field">
                <label htmlFor="ex-pub-desc">Ghi chú cho người tập (tùy chọn)</label>
                <textarea
                  id="ex-pub-desc"
                  className="ex-textarea"
                  value={description}
                  onChange={e => setDescription(e.target.value)}
                  placeholder="Chia sẻ mẹo giữ nhịp, đoạn hay nhất hoặc tốc độ gợi ý khi tập bản phối này..."
                  maxLength={500}
                />
              </div>

              <div className="ex-switch-row">
                <div>
                  <strong>Cho phép mọi người lưu về Studio để chuyển soạn 4 trình độ</strong>
                  <span>Người khác có thể nhân bản MIDI bản phối này vào thư viện của họ để tự chỉnh độ khó.</span>
                </div>
                <ToggleSwitch
                  checked={allowClone}
                  label="Cho phép lưu về Studio"
                  onToggle={() => setAllowClone(v => !v)}
                />
              </div>
            </>
          )}

          {error && <div className="ex-error-text" role="alert">{error}</div>}
        </div>

        <div className="ex-modal-foot">
          <div className="ex-modal-foot-right">
            <button type="button" className="ex-btn ex-btn-sm" disabled={saving} onClick={onClose}>
              Hủy
            </button>
            {readyProjects.length > 0 && (
              <button type="submit" className="ex-btn ex-btn-primary ex-btn-sm" disabled={saving || !effectiveTakeId}>
                {saving ? "Đang đăng…" : "Đăng lên Khám phá"}
              </button>
            )}
          </div>
        </div>
      </form>
    </div>
  );
}

