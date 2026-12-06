import { apiRequest } from "./client";
import type { RetrievalStrategy, SearchResponse } from "../types/search";

export function searchDocuments(query: string, organizationId: string, topK = 8, retrievalStrategy: RetrievalStrategy = "vector") {
  return apiRequest<SearchResponse>("/search", {
    method: "POST",
    body: JSON.stringify({ query, organization_id: organizationId, top_k: topK, retrieval_strategy: retrievalStrategy }),
  });
}
