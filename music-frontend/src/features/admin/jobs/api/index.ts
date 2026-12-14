import {
  api,
  type AdminMonitoringSnapshot,
  type AdminUsageAnalytics,
  type StudioJob,
  type SystemAlertRecord,
  type UsageJobLog,
} from "@/features/user/studio/api";

export type {
  AdminMonitoringSnapshot,
  AdminUsageAnalytics,
  StudioJob,
  SystemAlertRecord,
  UsageJobLog,
};

export const jobsApi = {
  listJobs: () => api.jobs(),
  cancelJob: (jobId: string) => api.cancelJob(jobId),
  getAnalytics: () => api.adminUsage(),
  getMonitoring: (limit = 40) => api.adminMonitoring(limit),
  ackAlert: (alertId: number) => api.adminAckAlert(alertId),
  ackAllAlerts: () => api.adminAckAllAlerts(),
  sendTestAlert: () => api.adminSendTestAlert(),
};

