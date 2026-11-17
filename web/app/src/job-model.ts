export type JobReference = { job_id: string; server_id?: string; service_port?: number; task_name?: string; status?: string; execution_node_id?: string };
/** A local restore must never send a remote or unidentified job to this Manager. */
export function isLocalJob(job: Record<string, any>, managerID: string): boolean {
  const source = String(job.origin_server_id || job.server_id || "");
  return !!managerID && !!job.job_id && source === managerID;
}
export function jobURL(job: JobReference, suffix = ""): string {
  const params = new URLSearchParams();
  if (job.server_id) params.set("server_id", job.server_id);
  if (job.execution_node_id) params.set("node_execution", "1");
  if (job.service_port) params.set("port", String(job.service_port));
  return `/api/jobs/${encodeURIComponent(job.job_id)}${suffix}${params.size ? `?${params}` : ""}`;
}
export function supplementalJobPageArgs(
  parent: JobReference, child: { job_id: string; port?: number; service_port?: number },
): Record<string, string | number | undefined> {
  const port = child.service_port || child.port;
  return {
    jobId: child.job_id, serverId: parent.server_id,
    ...(port && port > 0 ? { servicePort: port } : {}),
  };
}

export const terminalStatus = (status?: string): boolean => ["succeeded", "failed", "cancelled"].includes(status || "");
export function progressPercent(progress: Record<string, unknown> | null, status?: string): number | undefined {
  if (status === "succeeded") return 100;
  if (!progress) return undefined;
  const raw = Number(progress.percent);
  if (progress.percent !== undefined && progress.percent !== null && Number.isFinite(raw)) return Math.max(0, Math.min(100, raw));
  const total = Number(progress.total), completed = Number(progress.completed);
  return total > 0 && Number.isFinite(completed) ? Math.max(0, Math.min(100, completed / total * 100)) : undefined;
}
/** Current Manager envelope: routing metadata and task_detail.job stay distinct. */
export function jobDetailOf(payload: Record<string, any>): Record<string, any> {
  const task = payload.task_detail || payload;
  return { ...payload, ...task, ...(task.job || {}),
    progress: task.progress ?? task.job?.progress ?? payload.progress,
    run_spec_hash: task.job?.run_spec_hash ?? task.run_spec_hash ?? payload.run_spec_hash,
    result_summary: task.results?.summary ?? task.result_summary ?? payload.result_summary,
    error: task.results?.error ?? task.error ?? payload.error,
  };
}
export function runSpecURL(hash: string, serverID?: string): string {
 const value=hash.replace(/^sha256:/i, "");
 if(!/^[a-f0-9]{64}$/i.test(value))throw new Error("Invalid RunSpec hash");
 const params=new URLSearchParams();if(serverID)params.set("server_id",serverID);
 return `/api/run-specs/${encodeURIComponent(value)}${params.size ? `?${params}` : ""}`;
}

/** Preserve explicit input roles and the Manager's legacy input manifest. */
export function partitionJobArtifacts(artifacts: Record<string, any>[], inputs: Record<string, any>[] = []): { inputs: Record<string, any>[]; outputs: Record<string, any>[] } {
  const names = new Set(inputs.map(item => item.name));
  const result = { inputs: [] as Record<string, any>[], outputs: [] as Record<string, any>[] };
  for (const item of artifacts) {
    if (item.state && item.state !== "active") continue;
    const input = (item.role ?? item.artifact_role) === "input" || names.has(item.name);
    (input ? result.inputs : result.outputs).push(item);
  }
  return result;
}
