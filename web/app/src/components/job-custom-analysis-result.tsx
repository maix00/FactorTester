import React, { useEffect, useState } from "react";
import { Alert, Button, Spin } from "antd";
import { useTranslation } from "react-i18next";
import { readJobArtifact } from "../artifacts.ts";
import type { JobReference } from "../job-model.ts";
import { ResultView } from "./result-view.tsx";

export function JobCustomAnalysisResult({ job, name }: { job: JobReference; name: string }): React.ReactElement {
  const { t } = useTranslation();
  const [value, setValue] = useState<{ result: unknown; logs?: string[] }>();
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  const { job_id, server_id, service_port, execution_node_id } = job;
  useEffect(() => {
    const controller = new AbortController();
    setError("");
    setValue(undefined);
    void readJobArtifact({ job_id, server_id, service_port, execution_node_id }, name, controller.signal, 2 * 1024 * 1024)
      .then(blob => blob.text()).then(raw => {
        if (controller.signal.aborted) return;
        const parsed = JSON.parse(raw);
        if (!parsed || !Object.prototype.hasOwnProperty.call(parsed, "result")) throw new Error(t("customAnalysis.invalidResult"));
        setValue(parsed);
      }).catch(reason => {
        if (!controller.signal.aborted) setError(String(reason.message || reason));
      });
    return () => controller.abort();
  }, [job_id, server_id, service_port, execution_node_id, name, retry, t]);

  if (error) return <Alert type="error" showIcon message={error}
    action={<Button onClick={() => setRetry(retry + 1)}>{t("retry")}</Button>} />;
  if (!value) return <Spin />;
  return <><ResultView value={value.result} />
    {Array.isArray(value.logs) && value.logs.length ? <details>
      <summary>{t("customAnalysis.logs")}</summary><pre>{value.logs.join("\n")}</pre>
    </details> : null}
  </>;
}
