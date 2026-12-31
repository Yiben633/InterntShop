import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import ts from "typescript";

const source = await readFile(new URL("../lib/readiness-bridge.ts", import.meta.url), "utf8");
const { outputText } = ts.transpileModule(source, {
  compilerOptions: {
    module: ts.ModuleKind.CommonJS,
    target: ts.ScriptTarget.ES2022,
  },
});
const route = {};
Function("exports", outputText)(route);

function request(headers = {}) {
  return new Request("http://127.0.0.1:3000/api/v1/health/ready", {
    headers: { host: "127.0.0.1:3000", cookie: "private=session", ...headers },
  });
}

test("readiness forwards only to a configured loopback API", async () => {
  const observed = [];
  const response = await route.forwardReadiness(request(), {
    baseUrl: "http://127.0.0.1:8000",
    fetcher: async (url, init) => {
      observed.push({ url: String(url), init });
      return Response.json({ status: "ok" });
    },
  });
  assert.equal(response.status, 200);
  assert.deepEqual(await response.json(), { ready: true });
  assert.equal(response.headers.get("cache-control"), "no-store");
  assert.equal(observed[0].url, "http://127.0.0.1:8000/api/v1/health/ready");
  assert.deepEqual(observed[0].init.headers, { accept: "application/json" });
  assert.equal(observed[0].init.redirect, "error");
  assert.equal(observed[0].init.cache, "no-store");
});

test("database or API failures become a safe, uncached unavailable state", async () => {
  for (const fetcher of [
    async () => new Response("database details", { status: 503 }),
    async () => Response.json({ status: "unknown" }),
    async () => Response.json({ status: "ok" }, { status: 202 }),
    async () => {
      throw new TypeError("private connection detail");
    },
  ]) {
    const response = await route.forwardReadiness(request(), {
      baseUrl: "http://localhost:8000",
      fetcher,
    });
    assert.equal(response.status, 503);
    assert.deepEqual(await response.json(), { ready: false });
    assert.equal(response.headers.get("cache-control"), "no-store");
  }
});

test("forwards only a validated database trace id with the unavailable state", async () => {
  const requestId = "0123456789abcdef0123456789abcdef";
  const response = await route.forwardReadiness(request(), {
    baseUrl: "http://127.0.0.1:8000",
    fetcher: async () =>
      Response.json(
        {
          error: {
            code: "DATABASE_UNAVAILABLE",
            message: "private database details",
            request_id: "f".repeat(32),
          },
        },
        { status: 503, headers: { "x-request-id": requestId } },
      ),
  });
  assert.equal(response.status, 503);
  assert.deepEqual(await response.json(), { ready: false, request_id: requestId });
  assert.equal(response.headers.get("cache-control"), "no-store");
});

test("uses a valid trace header when an error body is unreadable and rejects malformed ids", async () => {
  const requestId = "abcdef0123456789abcdef0123456789";
  const headerResponse = await route.forwardReadiness(request(), {
    baseUrl: "http://127.0.0.1:8000",
    fetcher: async () =>
      new Response("unavailable", { status: 503, headers: { "x-request-id": requestId } }),
  });
  assert.deepEqual(await headerResponse.json(), { ready: false, request_id: requestId });

  const bodyResponse = await route.forwardReadiness(request(), {
    baseUrl: "http://127.0.0.1:8000",
    fetcher: async () => Response.json({ error: { request_id: requestId } }, { status: 503 }),
  });
  assert.deepEqual(await bodyResponse.json(), { ready: false, request_id: requestId });

  const malformedResponse = await route.forwardReadiness(request(), {
    baseUrl: "http://127.0.0.1:8000",
    fetcher: async () =>
      Response.json({ error: { request_id: "private database details" } }, { status: 503 }),
  });
  assert.deepEqual(await malformedResponse.json(), { ready: false });
});

test("missing and non-loopback API addresses fail closed", async () => {
  let calls = 0;
  for (const baseUrl of [
    "",
    "not a URL",
    "https://127.0.0.1:8000",
    "http://example.com",
    "http://user:password@127.0.0.1:8000",
  ]) {
    const response = await route.forwardReadiness(request(), {
      baseUrl,
      fetcher: async () => {
        calls++;
        return new Response(null, { status: 503 });
      },
    });
    assert.equal(response.status, 503);
  }
  assert.equal(calls, 0);
});

test("refuses non-local and cross-origin browser requests", async () => {
  let calls = 0;
  const fetcher = async () => {
    calls++;
    return new Response(null, { status: 403 });
  };
  const remote = request({ host: "example.com" });
  const crossOrigin = request({ origin: "https://example.com" });
  for (const candidate of [remote, crossOrigin]) {
    const response = await route.forwardReadiness(candidate, {
      baseUrl: "http://127.0.0.1:8000",
      fetcher,
    });
    assert.equal(response.status, 403);
  }
  assert.equal(calls, 0);
});
