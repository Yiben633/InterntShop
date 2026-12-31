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

function isTextList(value: unknown): value is string[] {
  return Array.isArray(value) && value.every((item) => typeof item === "string");
}

function isPositiveInteger(value: unknown): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value > 0;
}

function withinLimit(value: unknown, max: number) {
  return value === null || (isPositiveInteger(value) && value <= max);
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
    withinLimit(intent.amount_vnd, 10_000_000_000) &&
    withinLimit(intent.ram_gb, 4096) &&
    withinLimit(intent.vram_gb, 1024) &&
    withinLimit(intent.weight_g, 30_000) &&
    (intent.amount_vnd === null) === (intent.budget_op === "none") &&
    !(intent.discrete && intent.exclude_discrete) &&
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
    intent.purposes.length <= 8 &&
    intent.purposes.every((purpose) => purpose.length > 0 && Array.from(purpose).length <= 80) &&
    isTextList(intent.evidence)
  );
}

type Product = NonNullable<RecommendationsResponse["items"][number]["mouse"]>;

function isProduct(value: unknown): value is Record<string, unknown> & Product {
  return (
    isObject(value) &&
    typeof value.sku === "string" &&
    typeof value.name === "string" &&
    isPositiveInteger(value.price_vnd)
  );
}

function matchesBudget(item: unknown, request: RecommendationsRequest) {
  if (!isProduct(item) || (item.mouse !== null && !isProduct(item.mouse))) {
    return false;
  }
  const total = item.price_vnd + (item.mouse?.price_vnd ?? 0);
  if (
    (item.mouse !== null) !== (request.mouse ?? false) ||
    !Number.isSafeInteger(total) ||
    item.total_vnd !== total ||
    !isTextList(item.facts)
  )
    return false;

  if (request.amount_vnd == null) return item.budget_left_vnd === null;
  const cost = request.budget_scope === "laptop" ? item.price_vnd : total;
  const balance = request.amount_vnd - cost;
  return (
    balance >= 0 && (request.budget_op !== "lt" || balance > 0) && item.budget_left_vnd === balance
  );
}

function isRecommendationsResponse(
  value: unknown,
  request: RecommendationsRequest,
): value is RecommendationsResponse {
  return (
    isObject(value) &&
    isTextOrNull(value.warning) &&
    typeof value.message === "string" &&
    (value.mode === "filters" || value.mode === "keyword" || value.mode === "hybrid") &&
    Array.isArray(value.items) &&
    value.items.length <= 3 &&
    value.items.every((item: unknown) => matchesBudget(item, request))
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

export type DatabaseReadiness =
  | { status: "checking" | "ready" }
  | { status: "unavailable"; requestId?: string };

export function watchDatabaseReadiness(
  publish: (state: DatabaseReadiness) => void,
  fetcher: typeof fetch = fetch,
) {
  let active: AbortController | undefined;
  let stopped = false;
  let requestId: string | undefined;

  async function check() {
    if (active || stopped) return;
    const controller = new AbortController();
    active = controller;
    const timer = setTimeout(() => {
      if (active !== controller) return;
      active = undefined;
      controller.abort();
      publish({ status: "unavailable", requestId });
    }, 7_000);
    controller.signal.addEventListener("abort", () => clearTimeout(timer), { once: true });
    try {
      const response = await fetcher("/api/v1/health/ready", {
        cache: "no-store",
        signal: controller.signal,
      });
      const payload: unknown = await response.json();
      if (active !== controller) return;
      if (response.status === 200 && isObject(payload) && payload.ready === true) {
        requestId = undefined;
        publish({ status: "ready" });
        return;
      }
      // Keep the first trace available for copying until this outage ends.
      if (
        response.status === 503 &&
        isObject(payload) &&
        payload.ready === false &&
        typeof payload.request_id === "string" &&
        /^[0-9a-f]{32}$/i.test(payload.request_id)
      ) {
        requestId ??= payload.request_id.toLowerCase();
      }
      publish({ status: "unavailable", requestId });
    } catch {
      if (active === controller) publish({ status: "unavailable", requestId });
    } finally {
      clearTimeout(timer);
      if (active === controller) active = undefined;
    }
  }

  void check();
  const interval = setInterval(check, 5_000);
  return () => {
    stopped = true;
    clearInterval(interval);
    active?.abort();
    active = undefined;
  };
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
      return postJson("/api/v1/ai/recommendations", request, signal, (value) =>
        isRecommendationsResponse(value, request),
      );
    },
  };
}
