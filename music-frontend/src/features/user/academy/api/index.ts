import {
  ApiError,
  studioApiUrl,
  studioFetchAuth,
  studioJson,
  studioRequest,
  type CoverView,
  type HandSize,
  type PlanEntitlements,
  type PracticeWeakSpot,
} from "../../studio/api";

export type AcademyLevelTag = "beginner" | "intermediate" | "concert" | "mixed";
export type AcademyPracticeHand = "both" | "R" | "L";

export type AcademyClassroom = {
  id: number;
  teacher_id: number;
  teacher_email: string;
  teacher_name: string;
  name: string;
  description: string;
  level_tag: AcademyLevelTag | string;
  invite_code: string;
  archived: boolean;
  created_at: string;
  updated_at: string;
  // Optional overview aggregates (teaching)
  student_count?: number;
  assignment_count?: number;
  submission_count?: number;
  avg_score?: number | null;
  // Optional overview aggregates (enrolled)
  joined_at?: string;
  passed_count?: number;
  my_attempts?: number;
  my_avg_score?: number | null;
  last_practiced_at?: string | null;
};

export type AcademyStudent = {
  id: number;
  student_id: number;
  student_email: string;
  student_name: string;
  role: string;
  joined_at: string;
};

export type AcademyAssignmentStats = {
  total_students: number;
  attempted_students: number;
  passed_students: number;
  total_attempts: number;
  avg_score: number | null;
};

export type AcademyStudentAssignmentProgress = {
  attempts: number;
  passed: boolean;
  best_score: number | null;
  latest_score: number | null;
  best_pitch_accuracy: number | null;
  best_timing_accuracy: number | null;
  best_speed: number | null;
  last_submitted_at: string | null;
  teacher_feedback: string;
  teacher_feedback_at: string | null;
};

export type AcademyAssignment = {
  id: number;
  classroom_id: number;
  teacher_id: number;
  title: string;
  instructions: string;
  project_id: string;
  take_id: string;
  share_token: string;
  difficulty_level: string | null;
  hand_size: HandSize | string;
  include_fingering: boolean;
  target_score: number;
  target_tempo_pct: number;
  practice_hand: AcademyPracticeHand;
  due_at: string | null;
  created_at: string;
  updated_at: string;
  stats?: AcademyAssignmentStats;
  my_progress?: AcademyStudentAssignmentProgress;
};

export type AcademySubmission = {
  id: number;
  assignment_id: number;
  classroom_id: number;
  student_id: number;
  student_email: string;
  student_name: string;
  practice_session_id: number | null;
  mode: "wait" | "flow";
  practice_hand: AcademyPracticeHand;
  speed: number;
  score_total: number;
  pitch_accuracy: number;
  timing_accuracy: number;
  avg_timing_ms: number;
  hits: number;
  misses: number;
  max_streak: number;
  duration_sec: number;
  weak_spots: PracticeWeakSpot[];
  passed: boolean;
  teacher_feedback: string;
  teacher_feedback_at: string | null;
  submitted_at: string;
  target_score?: number;
  target_tempo_pct?: number;
  assignment_title?: string;
};

export type AcademyGradebookCell = {
  assignment_id: number;
  status: "passed" | "in_progress" | "not_started";
  attempts: number;
  best_score: number | null;
  latest_score: number | null;
  best_pitch_accuracy: number | null;
  best_timing_accuracy: number | null;
  avg_timing_ms: number | null;
  best_speed: number | null;
  max_streak: number | null;
  weak_spots: PracticeWeakSpot[];
  latest_submission_id: number | null;
  best_submission_id: number | null;
  teacher_feedback: string;
  teacher_feedback_at: string | null;
  last_submitted_at: string | null;
};

export type AcademyGradebookStudentRow = {
  student_id: number;
  student_email: string;
  student_name: string;
  joined_at: string;
  passed_count: number;
  total_assignments: number;
  completion_rate: number;
  avg_best_score: number | null;
  total_attempts: number;
  practice_minutes: number;
  last_practiced_at: string | null;
  cells: AcademyGradebookCell[];
};

export type AcademyGradebook = {
  classroom: AcademyClassroom;
  summary: {
    total_students: number;
    total_assignments: number;
    total_submissions: number;
    passed_cells: number;
    total_cells: number;
    completion_rate: number;
    avg_score: number | null;
    total_practice_minutes: number;
  };
  assignments: AcademyAssignment[];
  students: AcademyGradebookStudentRow[];
};

export type AcademyOverview = {
  can_create_classroom: boolean;
  entitlements: PlanEntitlements;
  teaching: AcademyClassroom[];
  enrolled: AcademyClassroom[];
};

export type AcademyClassroomDetail = {
  classroom: AcademyClassroom;
  role: "teacher" | "student";
  students: AcademyStudent[];
  assignments: AcademyAssignment[];
};

export type AcademyAssignmentPlayBundle = {
  assignment: AcademyAssignment & {
    classroom_name: string;
    teacher_name: string;
  };
  cover: CoverView;
  source?: {
    beats: number[];
    downbeats: number[];
    chords: [number, string][];
  };
  musicxml?: string | null;
  fingering_summary?: Record<string, unknown> | null;
};

export const ACADEMY_LEVEL_LABELS: Record<string, string> = {
  beginner: "Nhập môn",
  intermediate: "Trung cấp",
  concert: "Biểu diễn",
  mixed: "Đa trình độ",
  vocal_accompaniment: "Đệm hát",
};

export const ACADEMY_HAND_SIZE_LABELS: Record<string, string> = {
  small: "Tay nhỏ (thiếu nhi)",
  medium: "Tay vừa",
  large: "Tay lớn",
};

export const ACADEMY_PRACTICE_HAND_LABELS: Record<AcademyPracticeHand, string> = {
  both: "Hai tay",
  R: "Tay phải",
  L: "Tay trái",
};

export const academyApi = {
  overview: () => studioRequest<AcademyOverview>("/api/academy/overview"),

  createClassroom: (body: {
    name: string;
    description?: string;
    level_tag?: AcademyLevelTag;
    teacher_name?: string;
  }) => studioRequest<{ classroom: AcademyClassroom }>("/api/academy/classrooms", studioJson("POST", body)),

  joinClassroom: (body: { invite_code: string; display_name?: string }) =>
    studioRequest<{ classroom: AcademyClassroom; already_member: boolean; role: "teacher" | "student" }>(
      "/api/academy/classrooms/join",
      studioJson("POST", body),
    ),

  classroomDetail: (classroomId: number) =>
    studioRequest<AcademyClassroomDetail>(`/api/academy/classrooms/${classroomId}`),

  patchClassroom: (
    classroomId: number,
    body: {
      name?: string;
      description?: string;
      level_tag?: AcademyLevelTag;
      archived?: boolean;
      regenerate_invite?: boolean;
    },
  ) => studioRequest<{ classroom: AcademyClassroom }>(`/api/academy/classrooms/${classroomId}`, studioJson("PATCH", body)),

  deleteClassroom: (classroomId: number) =>
    studioRequest<void>(`/api/academy/classrooms/${classroomId}`, { method: "DELETE" }),

  removeStudent: (classroomId: number, studentId: number) =>
    studioRequest<void>(`/api/academy/classrooms/${classroomId}/students/${studentId}`, { method: "DELETE" }),

  createAssignment: (
    classroomId: number,
    body: {
      project_id: string;
      take_id: string;
      title?: string;
      instructions?: string;
      hand_size?: HandSize;
      include_fingering?: boolean;
      target_score?: number;
      target_tempo_pct?: number;
      practice_hand?: AcademyPracticeHand;
      due_at?: string | null;
    },
  ) =>
    studioRequest<{ assignment: AcademyAssignment }>(
      `/api/academy/classrooms/${classroomId}/assignments`,
      studioJson("POST", body),
    ),

  deleteAssignment: (assignmentId: number) =>
    studioRequest<void>(`/api/academy/assignments/${assignmentId}`, { method: "DELETE" }),

  playAssignment: (assignmentId: number) =>
    studioRequest<AcademyAssignmentPlayBundle>(`/api/academy/assignments/${assignmentId}/play`),

  gradebook: (classroomId: number) =>
    studioRequest<AcademyGradebook>(`/api/academy/classrooms/${classroomId}/gradebook`),

  downloadGradebookCsv: async (classroomId: number, fileLabel?: string) => {
    const res = await studioFetchAuth(studioApiUrl(`/api/academy/classrooms/${classroomId}/gradebook.csv`));
    if (!res.ok) {
      let msg = `${res.status} ${res.statusText}`;
      try {
        const body = await res.json();
        if (typeof body.detail === "string") msg = body.detail;
      } catch {
        // non-JSON
      }
      throw new ApiError(res.status, msg);
    }
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    const safe = (fileLabel || `lop-${classroomId}`).replace(/[^\p{L}\p{N}_-]+/gu, "_").slice(0, 48);
    a.href = url;
    a.download = `harmony-bang-diem-${safe}.csv`;
    a.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 4000);
  },

  saveFeedback: (submissionId: number, feedback: string) =>
    studioRequest<{ submission: AcademySubmission }>(
      `/api/academy/submissions/${submissionId}/feedback`,
      studioJson("POST", { feedback }),
    ),
};

