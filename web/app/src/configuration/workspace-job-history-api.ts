import type { JobReference } from "../job-model.ts";
import { request } from "./api.ts";

export type HistoryScope = { workspace: string; server: string };
type HistoryPreview = { job_count: number; token: string; active_supplemental: boolean };
type HistoryPage = { jobs: JobReference[]; hasMore: boolean };

async function historyRequest(scope: HistoryScope, query: Record<string, string>, options?: RequestInit): Promise<any> {
  if (!scope.workspace || !scope.server) throw new Error("Missing workspace or storage server");
  const params = new URLSearchParams({ workspace_id: scope.workspace, server_id: scope.server, ...query });
  const result = await request(`/api/jobs/history?${params}`, options);
  if (result.success !== true || result.workspace_id !== scope.workspace || result.storage_server_id !== scope.server) {
    throw new Error("Workspace history scope mismatch");
  }
  return result;
}

export async function readWorkspaceHistory(scope: HistoryScope, page: number, signal: AbortSignal): Promise<HistoryPage> {
  const result = await historyRequest(scope, { page: String(page) }, { signal });
  if (result.page !== page || !Array.isArray(result.jobs) || typeof result.has_more !== "boolean") {
    throw new Error("Invalid workspace history page");
  }
  return {
    jobs: result.jobs.map((job: JobReference & { execution_server_id?: string }) => ({
      job_id: job.job_id, task_name: job.task_name, status: job.status,
      service_port: job.service_port, execution_node_id: job.execution_node_id,
      server_id: job.execution_server_id || scope.server,
    })),
    hasMore: result.has_more,
  };
}

export async function previewWorkspaceHistory(scope: HistoryScope, signal: AbortSignal): Promise<HistoryPreview> {
  const { cleanup } = await historyRequest(scope, { view: "cleanup" }, { signal });
  if (!cleanup || !Number.isSafeInteger(cleanup.job_count) || cleanup.job_count < 0 ||
      !/^[a-f0-9]{64}$/.test(cleanup.token) || typeof cleanup.active_supplemental !== "boolean") {
    throw new Error("Invalid workspace history confirmation");
  }
  return cleanup;
}

export async function deleteWorkspaceHistory(scope: HistoryScope, preview: HistoryPreview): Promise<{ deleted_jobs: number; failed_files: number }> {
  const result = await historyRequest(scope, {
    expected_count: String(preview.job_count), expected_token: preview.token,
  }, { method: "DELETE" });
  if (result.deleted_jobs !== preview.job_count || !Number.isSafeInteger(result.failed_files)) throw new Error("Invalid workspace history receipt");
  return result;
}
