const LOOPBACK_HOSTS = new Set(["127.0.0.1", "localhost", "::1", "[::1]"]);

type ReadinessOptions = {
  baseUrl?: string;
  fetcher?: typeof fetch;
};

function unavailable(requestId?: string) {
  const payload = requestId ? { ready: false, request_id: requestId } : { ready: false };
  return Response.json(payload, { status: 503, headers: { "cache-control": "no-store" } });
}

function requestIdFrom(response: Response, payload: unknown): string | undefined {
  let bodyId: unknown;
  if (typeof payload === "object" && payload !== null && "error" in payload) {
    const error = payload.error;
    if (typeof error === "object" && error !== null && "request_id" in error) {
      bodyId = error.request_id;
    }
  }
  const headerId = response.headers.get("x-request-id");
  for (const candidate of [headerId, bodyId]) {
    if (typeof candidate === "string" && /^[0-9a-f]{32}$/i.test(candidate)) {
      return candidate.toLowerCase();
    }
  }
  return undefined;
}

export async function forwardReadiness(
  request: Request,
  options: ReadinessOptions = {},
): Promise<Response> {
  const host = request.headers.get("host");
  const origin = request.headers.get("origin");
  if (
    !host ||
    !/^(127\.0\.0\.1|localhost|\[::1\])(?::\d+)?$/.test(host) ||
    (origin && origin !== `http://${host}`)
  ) {
    return new Response(null, { status: 403 });
  }

  let endpoint: URL;
  try {
    const configured = options.baseUrl ?? process.env.INTENTSHOP_API_BASE_URL;
    if (!configured) return unavailable();
    const base = new URL(configured);
    if (
      base.protocol !== "http:" ||
      !LOOPBACK_HOSTS.has(base.hostname) ||
      base.username ||
      base.password
    ) {
      return unavailable();
    }
    endpoint = new URL("/api/v1/health/ready", base);
  } catch {
    return unavailable();
  }

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 6_000);
  try {
    const response = await (options.fetcher ?? fetch)(endpoint, {
      headers: { accept: "application/json" },
      signal: controller.signal,
      redirect: "error",
      cache: "no-store",
    });
    if (response.status !== 200) {
      let payload: unknown;
      try {
        payload = await response.json();
      } catch {
        payload = undefined;
      }
      return unavailable(requestIdFrom(response, payload));
    }
    const payload: unknown = await response.json();
    if (
      typeof payload !== "object" ||
      payload === null ||
      !("status" in payload) ||
      payload.status !== "ok"
    ) {
      return unavailable();
    }
    return Response.json({ ready: true }, { headers: { "cache-control": "no-store" } });
  } catch {
    return unavailable();
  } finally {
    clearTimeout(timer);
  }
}
