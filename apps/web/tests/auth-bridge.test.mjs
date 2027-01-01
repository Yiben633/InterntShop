import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import ts from "typescript";

const source = await readFile(new URL("../lib/registration-bridge.ts", import.meta.url), "utf8");
const { outputText } = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 },
});
const moduleUrl = `data:text/javascript;base64,${Buffer.from(outputText).toString("base64")}`;
const { forwardAuthPost } = await import(moduleUrl);

function request({ origin = "http://127.0.0.1:3000", contentType = "application/json" } = {}) {
  return new Request("http://127.0.0.1:3000/api/v1/auth/login", {
    method: "POST",
    headers: {
      host: "127.0.0.1:3000",
      origin,
      "content-type": contentType,
      cookie: "untrusted-browser-cookie=ignored",
    },
    body: JSON.stringify({ email: "buyer@example.test", password: "private-password" }),
  });
}

test("login bridge sets API Origin and returns the HttpOnly session cookie", async () => {
  let observed;
  const result = await forwardAuthPost(request(), "login", {
    baseUrl: "http://127.0.0.1:8000",
    fetcher: async (url, init) => {
      observed = { url: String(url), init };
      return Response.json(
        { authenticated: true },
        {
          status: 200,
          headers: {
            "set-cookie":
              "intentshop_session=123e4567-e89b-12d3-a456-426614174000; Path=/; HttpOnly; SameSite=Lax",
            "x-request-id": "b".repeat(32),
          },
        },
      );
    },
  });

  assert.equal(observed.url, "http://127.0.0.1:8000/api/v1/auth/login");
  assert.equal(observed.init.headers.origin, "http://127.0.0.1:8000");
  assert.equal(observed.init.headers.cookie, undefined);
  assert.equal(result.status, 200);
  assert.match(result.headers.get("set-cookie"), /^intentshop_session=/);
  assert.equal(result.headers.get("cache-control"), "no-store");
  assert.equal(result.headers.get("x-request-id"), "b".repeat(32));
  assert.deepEqual(await result.json(), { authenticated: true });
});

test("login bridge rejects cross-origin requests before contacting the API", async () => {
  let calls = 0;
  const result = await forwardAuthPost(request({ origin: "https://attacker.example" }), "login", {
    baseUrl: "http://127.0.0.1:8000",
    fetcher: async () => {
      calls += 1;
      return Response.json({ authenticated: true }, { status: 200 });
    },
  });

  assert.equal(result.status, 403);
  assert.equal(calls, 0);
});

test("register bridge never forwards a session cookie from an upstream response", async () => {
  const result = await forwardAuthPost(request(), "register", {
    baseUrl: "http://127.0.0.1:8000",
    fetcher: async () =>
      Response.json(
        { id: "test" },
        { status: 201, headers: { "set-cookie": "unexpected=secret; HttpOnly" } },
      ),
  });

  assert.equal(result.status, 201);
  assert.equal(result.headers.get("set-cookie"), null);
});

test("login rejects success without a session and never sets cookies on failure", async () => {
  for (const [status, cookie] of [
    [200, null],
    [200, "other=irrelevant; HttpOnly"],
    [200, "intentshop_session=123e4567-e89b-12d3-a456-426614174000; Path=/; SameSite=Lax"],
    [401, "intentshop_session=unexpected; HttpOnly"],
  ]) {
    const result = await forwardAuthPost(request(), "login", {
      baseUrl: "http://127.0.0.1:8000",
      fetcher: async () =>
        Response.json(
          { authenticated: true },
          { status, headers: cookie ? { "set-cookie": cookie } : {} },
        ),
    });
    assert.equal(result.status, status === 200 ? 503 : 401);
    assert.equal(result.headers.get("set-cookie"), null);
  }
});

test("login preserves the rate limit delay", async () => {
  const result = await forwardAuthPost(request(), "login", {
    baseUrl: "http://127.0.0.1:8000",
    fetcher: async () => Response.json({}, { status: 429, headers: { "retry-after": "90" } }),
  });
  assert.equal(result.headers.get("retry-after"), "90");
});

test("login cannot claim success with an expired or conflicting session cookie", async () => {
  const cookie =
    "intentshop_session=123e4567-e89b-12d3-a456-426614174000; Path=/; HttpOnly; SameSite=Lax";
  for (const extra of ["Max-Age=0", "Path=/other", "SameSite=None", "Domain =localhost"]) {
    const result = await forwardAuthPost(request(), "login", {
      baseUrl: "http://127.0.0.1:8000",
      fetcher: async () =>
        Response.json(
          { authenticated: true },
          { headers: { "set-cookie": `${cookie}; ${extra}` } },
        ),
    });
    assert.equal(result.status, 503);
    assert.equal(result.headers.get("set-cookie"), null);
  }
});

test("invalid login JSON cannot change the browser session", async () => {
  const cookie =
    "intentshop_session=123e4567-e89b-12d3-a456-426614174000; HttpOnly; Path=/; SameSite=Lax";
  for (const body of ["{", "null", '{"authenticated":false}']) {
    const result = await forwardAuthPost(request(), "login", {
      baseUrl: "http://127.0.0.1:8000",
      fetcher: async () =>
        new Response(body, {
          headers: { "content-type": "application/json", "set-cookie": cookie },
        }),
    });
    assert.equal(result.status, 503);
    assert.equal(result.headers.get("set-cookie"), null);
  }
});
