import type { paths } from "./api.generated";

type IntentRequest =
  paths["/api/v1/ai/intent"]["post"]["requestBody"]["content"]["application/json"];
type IntentResponse =
  paths["/api/v1/ai/intent"]["post"]["responses"]["200"]["content"]["application/json"];
type RecommendationsRequest =
  paths["/api/v1/ai/recommendations"]["post"]["requestBody"]["content"]["application/json"];
type RecommendationsResponse =
  paths["/api/v1/ai/recommendations"]["post"]["responses"]["200"]["content"]["application/json"];

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isTextOrNull(value: unknown) {
  return value === null || typeof value === "string";
}

function isTextList(value: unknown) {
  return Array.isArray(value) && value.every((item) => typeof item === "string");
}

function isPositiveInteger(value: unknown) {
  return typeof value === "number" && Number.isSafeInteger(value) && value > 0;
}

// The generated types describe the contract, but JSON from fetch is untrusted.
function isIntentResponse(value: unknown): value is IntentResponse {
  if (!isObject(value) || !isObject(value.intent)) return false;
  const intent = value.intent;
  return (
    (value.mode === "local" || value.mode === "gemini") &&
    value.requires_confirmation === true &&
    isTextOrNull(value.question) &&
    isTextOrNull(value.warning) &&
    isTextOrNull(intent.clarification) &&
    [intent.amount_vnd, intent.ram_gb, intent.vram_gb, intent.weight_g].every(
      (field) => field === null || isPositiveInteger(field),
    ) &&
    [intent.discrete, intent.exclude_discrete, intent.mouse].every(
      (field) => typeof field === "boolean",
    ) &&
    (intent.budget_op === "lt" ||
      intent.budget_op === "lte" ||
      intent.budget_op === "approx" ||
      intent.budget_op === "none") &&
    (intent.budget_scope === "laptop" ||
      intent.budget_scope === "basket" ||
      intent.budget_scope === "unknown") &&
    isTextList(intent.purposes) &&
    isTextList(intent.evidence)
  );
}

function isProduct(value: unknown) {
  return (
    isObject(value) &&
    typeof value.sku === "string" &&
    typeof value.name === "string" &&
    isPositiveInteger(value.price_vnd)
  );
}

function isRecommendationsResponse(value: unknown): value is RecommendationsResponse {
  return (
    isObject(value) &&
    isTextOrNull(value.warning) &&
    typeof value.message === "string" &&
    (value.mode === "filters" || value.mode === "keyword" || value.mode === "hybrid") &&
    Array.isArray(value.items) &&
    value.items.length <= 3 &&
    value.items.every(
      (item: unknown) =>
        isObject(item) &&
        isProduct(item) &&
        (item.mouse === null || isProduct(item.mouse)) &&
        isPositiveInteger(item.total_vnd) &&
        (item.budget_left_vnd === null ||
          item.budget_left_vnd === 0 ||
          isPositiveInteger(item.budget_left_vnd)) &&
        isTextList(item.facts),
    )
  );
}

export class ApiResponseError extends Error {
  constructor(
    readonly status: number,
    readonly payload: unknown,
  ) {
    super(`API request failed with status ${status}.`);
    this.name = "ApiResponseError";
  }

  get retryable() {
    if (this.status !== 429 && this.status !== 503) return false;
    const detail = isObject(this.payload) ? this.payload.error : null;
    return !isObject(detail) || detail.retryable !== false;
  }
}

export class InvalidApiResponse extends Error {
  constructor() {
    super("Unexpected API response format.");
    this.name = "InvalidApiResponse";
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

  async function postJson<TResponse>(
    path: keyof paths,
    body: IntentRequest | RecommendationsRequest,
    signal: AbortSignal,
    validate: (value: unknown) => value is TResponse,
  ): Promise<TResponse> {
    signal.throwIfAborted();
    let response: Response | undefined;
    let payload: unknown;
    try {
      response = await fetcher(`${baseUrl}${path}`, {
        method: "POST",
        headers: { "content-type": "application/json", accept: "application/json" },
        body: JSON.stringify(body),
        signal,
      });
      signal.throwIfAborted();
      payload = await response.json();
    } catch (error) {
      signal.throwIfAborted();
      if (!response) throw error;
      // A proxy can send an empty or HTML error page. Preserve the HTTP status.
      if (!response.ok) throw new ApiResponseError(response.status, null);
      throw new InvalidApiResponse();
    }
    signal.throwIfAborted();
    if (!response.ok) throw new ApiResponseError(response.status, payload);
    if (!validate(payload)) throw new InvalidApiResponse();
    return payload;
  }

  return {
    parseIntent(question: IntentRequest, signal: AbortSignal): Promise<IntentResponse> {
      return postJson("/api/v1/ai/intent", question, signal, isIntentResponse);
    },

    getRecommendations(
      request: RecommendationsRequest,
      signal: AbortSignal,
    ): Promise<RecommendationsResponse> {
      return postJson("/api/v1/ai/recommendations", request, signal, isRecommendationsResponse);
    },
  };
}
