const LOOPBACK_HOSTS = new Set(["127.0.0.1", "localhost", "::1", "[::1]"]);

export type AuthBridgeOptions = {
  baseUrl?: string;
  fetcher?: typeof fetch;
};

type AuthOperation = "login" | "register";

function loginCookie(headers: Headers) {
  const cookies = headers.getSetCookie();
  if (cookies.length !== 1) return null;
  const [pair, ...attributes] = cookies[0].split(";").map((part) => part.trim());
  const flags = attributes.map((part) => part.toLowerCase());
  const required = ["httponly", "path=/", "samesite=lax"];
  if (
    !/^intentshop_session=[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(pair) ||
    !required.every((flag) => flags.includes(flag)) ||
    new Set(flags.map((flag) => flag.split("=", 1)[0])).size !== flags.length ||
    flags.some(
      (flag) => !required.includes(flag) && flag !== "secure" && !/^max-age=[1-9]\d*$/.test(flag),
    )
  ) {
    return null;
  }
  return cookies[0];
}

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
    if (operation === "login" && response.status === 200) {
      const cookie = loginCookie(response.headers);
      if (!cookie || !contentType?.startsWith("application/json")) return unavailable(operation);
      const payload = await response.json();
      if (payload?.authenticated !== true) return unavailable(operation);
      headers.set("set-cookie", cookie);
      return Response.json({ authenticated: true }, { headers });
    }
    const retryAfter = response.headers.get("retry-after");
    if (response.status === 429 && retryAfter && /^[1-9]\d*$/.test(retryAfter)) {
      headers.set("retry-after", retryAfter);
    }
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
