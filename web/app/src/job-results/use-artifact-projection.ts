import { useEffect, useState } from "react";
import { request } from "../configuration/api.ts";
import { jobURL, type JobReference } from "../job-model.ts";

export function useArtifactProjection<T>(job: JobReference, artifact: string, query: object) {
  const [retry, setRetry] = useState(0);
  const [response, setResponse] = useState<{ key: string; url: string; data?: T; error?: string }>();
  const url = jobURL(job, `/artifacts/${encodeURIComponent(artifact)}/query`);
  const body = JSON.stringify(query);
  const key = JSON.stringify([url, body, retry]);

  useEffect(() => {
    const controller = new AbortController();
    void request(url, { method: "POST", body, signal: controller.signal }).then(value => {
      if (!controller.signal.aborted) setResponse({ key, url, data: value.data });
    }).catch(reason => {
      if (!controller.signal.aborted) setResponse({ key, url, error: String(reason.message || reason) });
    });
    return () => controller.abort();
  }, [url, body, key]);

  return {
    current: response?.key === key ? response : undefined,
    previous: response?.url === url ? response.data : undefined,
    retry: () => setRetry(value => value + 1),
  };
}
