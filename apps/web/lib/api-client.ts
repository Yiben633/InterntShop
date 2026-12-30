import type { paths } from "./api.generated";

type IntentRequest = paths["/api/v1/ai/intent"]["post"]["requestBody"]["content"]["application/json"];
type IntentResponse = paths["/api/v1/ai/intent"]["post"]["responses"]["200"]["content"]["application/json"];
type RecommendationsRequest = paths["/api/v1/ai/recommendations"]["post"]["requestBody"]["content"]["application/json"];
type RecommendationsResponse = paths["/api/v1/ai/recommendations"]["post"]["responses"]["200"]["content"]["application/json"];

export class ApiResponseError extends Error {
  constructor(
    readonly status: number,
    readonly payload: unknown,
  ) {
    super(`API request failed with status ${status}.`);
    this.name = "ApiResponseError";
  }
}

export interface ApiClientOptions {
  /** API server origin, for example http://127.0.0.1:8000. */
  baseUrl?: string;
  fetcher?: typeof fetch;
}

export function createApiClient(options: ApiClientOptions = {}) {
  const baseUrl = options.baseUrl?.replace(/\/+$/, "") ?? "";
  const fetcher = options.fetcher ?? fetch;

  async function postJson<TRequest, TResponse>(
    path: string,
    body: TRequest,
    signal: AbortSignal,
  ): Promise<TResponse> {
    signal.throwIfAborted();
    const response = await fetcher(`${baseUrl}${path}`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(body),
      signal,
    });
    signal.throwIfAborted();

    const payload: unknown = await response.json();
    signal.throwIfAborted();

    if (!response.ok) {
      throw new ApiResponseError(response.status, payload);
    }

    return payload as TResponse;
  }

  return {
    parseIntent(question: IntentRequest, signal: AbortSignal): Promise<IntentResponse> {
      return postJson<IntentRequest, IntentResponse>("/api/v1/ai/intent", question, signal);
    },

    getRecommendations(
      request: RecommendationsRequest,
      signal: AbortSignal,
    ): Promise<RecommendationsResponse> {
      return postJson<RecommendationsRequest, RecommendationsResponse>(
        "/api/v1/ai/recommendations",
        request,
        signal,
      );
    },
  };
}
