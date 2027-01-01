const LOOPBACK_HOSTS = new Set(["127.0.0.1", "localhost", "::1", "[::1]"]);

export type AuthBridgeOptions = {
  baseUrl?: string;
  fetcher?: typeof fetch;
};

type AuthOperation = "login" | "register";

function unavailable(operation: AuthOperation) {
  const label = operation === "login" ? "Login" : "Registration";
  return Response.json(
    {
      error: {
        code: "SERVICE_UNAVAILABLE",
        message: `${label} is temporarily unavailable.`,
        retryable: true,
      },
    },
    { status: 503, headers: { "cache-control": "no-store" } },
  );
}

export async function forwardAuthPost(
  request: Request,
  operation: AuthOperation,
  options: AuthBridgeOptions = {},
): Promise<Response> {
  const host = request.headers.get("host");
  if (
    !host ||
    !/^(127\.0\.0\.1|localhost|\[::1\])(?::\d+)?$/.test(host) ||
    request.headers.get("origin") !== `http://${host}`
  ) {
    return new Response(null, { status: 403, headers: { "cache-control": "no-store" } });
  }

  if (request.headers.get("content-type")?.split(";")[0].trim() !== "application/json") {
    return new Response(null, { status: 415, headers: { "cache-control": "no-store" } });
  }

  let endpoint: URL;
  try {
    const configured = options.baseUrl ?? process.env.INTENTSHOP_API_BASE_URL;
    if (!configured) return unavailable(operation);
    const base = new URL(configured);
    if (
      base.protocol !== "http:" ||
      !LOOPBACK_HOSTS.has(base.hostname) ||
      base.username ||
      base.password
    ) {
      return unavailable(operation);
    }
    endpoint = new URL(`/api/v1/auth/${operation}`, base);
  } catch {
    return unavailable(operation);
  }

  let body: string;
  try {
    body = await request.text();
  } catch {
    return new Response(null, { status: 400, headers: { "cache-control": "no-store" } });
  }
  if (new TextEncoder().encode(body).byteLength > 16_384) {
    return new Response(null, { status: 413, headers: { "cache-control": "no-store" } });
  }

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 10_000);
  try {
    const response = await (options.fetcher ?? fetch)(endpoint, {
      method: "POST",
      headers: {
        accept: "application/json",
        "content-type": "application/json",
        origin: endpoint.origin,
      },
      body,
      signal: controller.signal,
      redirect: "error",
      cache: "no-store",
    });
    const headers = new Headers({ "cache-control": "no-store" });
    const contentType = response.headers.get("content-type");
    const requestId = response.headers.get("x-request-id");
    if (contentType?.startsWith("application/json")) headers.set("content-type", contentType);
    if (requestId && /^[0-9a-f]{32}$/i.test(requestId)) headers.set("x-request-id", requestId);
    const sessionCookie = response.headers.get("set-cookie");
    if (operation === "login" && sessionCookie) headers.set("set-cookie", sessionCookie);
    return new Response(response.body, { status: response.status, headers });
  } catch {
    return unavailable(operation);
  } finally {
    clearTimeout(timer);
  }
}

export function forwardRegistration(request: Request, options: AuthBridgeOptions = {}) {
  return forwardAuthPost(request, "register", options);
}

export function forwardLogin(request: Request, options: AuthBridgeOptions = {}) {
  return forwardAuthPost(request, "login", options);
}
