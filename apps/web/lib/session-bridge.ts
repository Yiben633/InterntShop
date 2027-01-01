const LOOPBACK_HOSTS = new Set(["127.0.0.1", "localhost", "::1", "[::1]"]);
const SESSION_COOKIE_NAME = "intentshop_session";

export type SessionBridgeOptions = {
  baseUrl?: string;
  fetcher?: typeof fetch;
};

type PrivateRead = "me" | "admin/access-check";

function browserOriginAllowed(request: Request, requireOrigin: boolean) {
  const host = request.headers.get("host");
  const origin = request.headers.get("origin");
  if (!host || !/^(127\.0\.0\.1|localhost|\[::1\])(?::\d+)?$/.test(host)) return false;
  if (requireOrigin) return origin === `http://${host}`;
  return !origin || origin === `http://${host}`;
}

function backendBase(configured: string | undefined) {
  if (!configured) return null;
  try {
    const base = new URL(configured);
    if (
      base.protocol !== "http:" ||
      !LOOPBACK_HOSTS.has(base.hostname) ||
      base.username ||
      base.password
    ) {
      return null;
    }
    return base;
  } catch {
    return null;
  }
}

function sessionId(request: Request) {
  const pairs = (request.headers.get("cookie") ?? "")
    .split(";")
    .map((part) => part.trim())
    .filter((part) => part.split("=", 1)[0].trim() === SESSION_COOKIE_NAME);
  const prefix = `${SESSION_COOKIE_NAME}=`;
  if (pairs.length !== 1 || !pairs[0].startsWith(prefix)) return undefined;
  const value = pairs[0].slice(prefix.length);
  return /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(value) ? value : undefined;
}

function unavailable() {
  return Response.json(
    {
      error: {
        code: "SERVICE_UNAVAILABLE",
        message: "Account service is temporarily unavailable.",
        retryable: true,
      },
    },
    { status: 503, headers: { "cache-control": "no-store" } },
  );
}

function logoutCookie(headers: Headers) {
  const cookies = headers.getSetCookie();
  if (cookies.length !== 1) return null;
  const [pair, ...attributes] = cookies[0].split(";").map((part) => part.trim());
  if (pair !== `${SESSION_COOKIE_NAME}=` && pair !== `${SESSION_COOKIE_NAME}=""`) return null;
  const flags = attributes.map((part) => part.toLowerCase());
  const required = ["path=/", "max-age=0", "httponly", "samesite=lax"];
  if (!required.every((flag) => flags.includes(flag))) return null;
  if (
    flags.some(
      (flag) => !required.includes(flag) && flag !== "secure" && !flag.startsWith("expires="),
    )
  ) {
    return null;
  }
  // Max-Age=0 suffices. Do not echo any other upstream cookie data.
  const secure = flags.includes("secure") ? "; Secure" : "";
  return `${SESSION_COOKIE_NAME}=; Max-Age=0; Path=/; HttpOnly; SameSite=Lax${secure}`;
}

function safeResponse(response: Response, clearSession: boolean) {
  const headers = new Headers({ "cache-control": "no-store" });
  const contentType = response.headers.get("content-type");
  const requestId = response.headers.get("x-request-id");
  if (contentType?.startsWith("application/json")) headers.set("content-type", contentType);
  if (requestId && /^[0-9a-f]{32}$/i.test(requestId)) headers.set("x-request-id", requestId);
  if (clearSession) {
    const cookie = logoutCookie(response.headers);
    if (!cookie) return unavailable();
    headers.set("set-cookie", cookie);
  }
  return new Response(response.body, { status: response.status, headers });
}

async function forward(
  request: Request,
  path: string,
  options: SessionBridgeOptions,
  mode: "get" | "logout",
) {
  if (!browserOriginAllowed(request, mode === "logout")) {
    return new Response(null, { status: 403, headers: { "cache-control": "no-store" } });
  }
  const base = backendBase(options.baseUrl ?? process.env.INTENTSHOP_API_BASE_URL);
  if (!base) return unavailable();
  const endpoint = new URL(path, base);
  const session = sessionId(request);
  const headers = new Headers({ accept: "application/json" });
  if (session) headers.set("cookie", `${SESSION_COOKIE_NAME}=${session}`);
  if (mode === "logout") headers.set("origin", endpoint.origin);

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 7_000);
  try {
    const response = await (options.fetcher ?? fetch)(endpoint, {
      method: mode === "logout" ? "POST" : "GET",
      headers,
      signal: controller.signal,
      redirect: "error",
      cache: "no-store",
    });
    return safeResponse(response, mode === "logout" && response.status === 204);
  } catch {
    return unavailable();
  } finally {
    clearTimeout(timer);
  }
}

export function forwardPrivateRead(
  request: Request,
  endpoint: PrivateRead,
  options: SessionBridgeOptions = {},
) {
  return forward(request, `/api/v1/${endpoint}`, options, "get");
}

export function forwardLogout(request: Request, options: SessionBridgeOptions = {}) {
  return forward(request, "/api/v1/auth/logout", options, "logout");
}
