import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { useAuth } from "../auth.tsx";
import { isLocalJob } from "../job-model.ts";
import { notify } from "../notifications/core.ts";
import { usePageInstance } from "../page-instance.ts";
import { request } from "./api.ts";

const restoreErrors = new Set([
  "job_owner_unmigrated", "job_spec_unverified", "job_spec_changed",
  "runspec_unverified", "runspec_changed", "configuration_missing",
  "configuration_incompatible", "configuration_lossy", "execution_selection_invalid",
]);

export type RestoreSource = {
  job_id: string;
  owner?: string;
  owner_username?: string;
  origin_server_id?: string;
  server_id?: string;
  job_role?: string;
  local_run?: boolean;
};

export function useJobConfigurationRestore() {
  const { t } = useTranslation();
  const { session } = useAuth();
  const { open } = usePageInstance();
  const [managerID, setManagerID] = useState("");
  const [restoring, setRestoring] = useState("");
  const inFlight = useRef(false);
  const username = session?.visitor_login ? "" : session?.username || "";

  useEffect(() => {
    if (!username) return;
    const controller = new AbortController();
    void request("/api/server/network-info", { signal: controller.signal }).then(value => {
      if (!controller.signal.aborted) setManagerID(String(value.server_id || ""));
    }).catch(() => {
      if (!controller.signal.aborted) setManagerID("");
    });
    return () => controller.abort();
  }, [username]);

  const canRestore = (source: RestoreSource): boolean => {
    const owner = source.owner_username || source.owner;
    return !!username && (!owner || owner === username) && source.job_role !== "supplemental" &&
      !source.local_run && isLocalJob(source, managerID);
  };

  const restore = async (source: RestoreSource): Promise<void> => {
    if (inFlight.current || !canRestore(source)) return;
    inFlight.current = true;
    setRestoring(source.job_id);
    try {
      const result = await request(`/api/test-authoring/jobs/${encodeURIComponent(source.job_id)}/restore`, {
        method: "POST", body: "{}",
      });
      const workspaceID = result.workspace?.workspace_id;
      if (typeof workspaceID !== "string" || !workspaceID.trim()) throw new Error(t("jobs.restoreInvalid"));
      open("test-bench", { workspaceId: workspaceID, testTab: "configuration" });
      notify(result.execution_selection_restored === false
        ? { code: "jobs.restore.needs-selection", type: "warning", message: t("jobs.restoreComplete"), description: t("jobs.restoreNeedsSelection") }
        : { code: "jobs.restore.complete", type: "success", message: t("jobs.restoreComplete") });
    } catch (reason) {
      const code = String((reason as { code?: string })?.code || "");
      notify({
        code: `jobs.restore.failed.${code || "unknown"}`, type: "error", message: t("jobs.restoreFailed"),
        description: restoreErrors.has(code) ? t(`jobs.restoreErrors.${code}`) : reason instanceof Error ? reason.message : String(reason),
      });
    } finally {
      inFlight.current = false;
      setRestoring("");
    }
  };

  return { canRestore, restore, restoring };
}
