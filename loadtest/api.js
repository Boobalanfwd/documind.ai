import http from "k6/http";
import { check } from "k6";

const base = (__ENV.API_BASE_URL || "http://127.0.0.1:8000").replace(/\/$/, "");
const token = __ENV.ACCESS_TOKEN;
const workspace = __ENV.WORKSPACE_ID;
const documentIds = (__ENV.DOCUMENT_IDS || "").split(",").filter(Boolean);

export const options = {
  stages: [
    { duration: "30s", target: 1 },
    { duration: "60s", target: 5 },
    { duration: "30s", target: 10 },
    { duration: "15s", target: 0 },
  ],
  thresholds: {},
};

export default function () {
  const health = http.get(`${base}/api/v1/health/live`, { tags: { flow: "health" } });
  check(health, { "liveness succeeds": (response) => response.status === 200 });
  if (!token || !workspace) return;

  const headers = {
    Authorization: `Bearer ${token}`,
    "X-Workspace-ID": workspace,
  };
  const documents = http.get(`${base}/api/v1/documents?limit=10`, {
    headers,
    tags: { flow: "document-list" },
  });
  check(documents, { "authorized document list succeeds": (response) => response.status === 200 });

  if (documentIds.length) {
    const response = http.post(
      `${base}/api/v1/rag/answer`,
      JSON.stringify({
        question: "Summarize the main point supported by this document.",
        document_ids: documentIds,
      }),
      { headers: { ...headers, "Content-Type": "application/json" }, tags: { flow: "rag-answer" } },
    );
    check(response, { "RAG request returns a handled response": (value) => value.status < 500 });
  }
}
