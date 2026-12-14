import {
  api,
  type AdminPublicShareRecord,
  type AdminUsageAnalytics,
  type ProjectSummary,
} from "@/features/user/studio/api";

export type { AdminPublicShareRecord, AdminUsageAnalytics, ProjectSummary };

export const contentApi = {
  listProjects: () => api.projects(),
  deleteProject: (projectId: string) => api.deleteProject(projectId),
  getAnalytics: () => api.adminUsage(),
  revokeShare: (token: string) => api.revokeShare(token),
};

