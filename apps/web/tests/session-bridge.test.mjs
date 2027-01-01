import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import ts from "typescript";

const source = await readFile(new URL("../lib/session-bridge.ts", import.meta.url), "utf8");
const { outputText } = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 },
});
const moduleUrl = `data:text/javascript;base64,${Buffer.from(outputText).toString("base64")}`;
const { forwardLogout, forwardPrivateRead } = await import(moduleUrl);
const sessionId = "123e4567-e89b-12d3-a456-426614174000";

function request({
  method = "GET",
  origin = "http://127.0.0.1:3000",
  cookie = `other=not-forwarded; intentshop_session=${sessionId}`,
} = {}) {
  return new Request("http://127.0.0.1:3000/api/v1/me", {
    method,
    headers: { host: "127.0.0.1:3000", origin, cookie },
  });
}

test("private read forwards only the validated session cookie and disables caching", async () => {
  let observed;
  const result = await forwardPrivateRead(request(), "me", {
    baseUrl: "http://127.0.0.1:8000",
    fetcher: async (url, init) => {
      observed = { url: String(url), init };
      return Response.json({ id: sessionId, email: "buyer@example.test", role: "buyer" });
    },
  });

  assert.equal(observed.url, "http://127.0.0.1:8000/api/v1/me");
  assert.equal(observed.init.headers.get("cookie"), `intentshop_session=${sessionId}`);
  assert.equal(observed.init.cache, "no-store");
  assert.equal(result.headers.get("cache-control"), "no-store");
  assert.deepEqual(await result.json(), {
    id: sessionId,
    email: "buyer@example.test",
    role: "buyer",
  });
});

test("malformed and duplicate session cookies are not forwarded", async () => {
  for (const cookie of [
    "intentshop_session=bad",
    `intentshop_session=${sessionId}; intentshop_session=${sessionId}`,
    `intentshop_session =bad; intentshop_session=${sessionId}`,
    `intentshop_session="${sessionId}"`,
  ]) {
    let forwarded;
    await forwardPrivateRead(request({ cookie }), "me", {
      baseUrl: "http://127.0.0.1:8000",
      fetcher: async (_url, init) => {
        forwarded = init.headers.get("cookie");
        return Response.json({ error: { code: "UNAUTHENTICATED" } }, { status: 401 });
      },
    });
    assert.equal(forwarded, null);
  }
});

test("logout only forwards a single cookie that clears the current session", async () => {
  const clear = 'intentshop_session=""; Max-Age=0; Path=/; HttpOnly; SameSite=Lax';
  for (const cookies of [
    [],
    [`intentshop_session=${sessionId}; Path=/; HttpOnly; SameSite=Lax`],
    [clear, "extra=unexpected"],
    [clear.replace("Max-Age=0", "Max-Age=60")],
    [clear.replace("Path=/", "Path=/account")],
    [`${clear}; Domain=localhost`],
  ]) {
    const headers = new Headers();
    for (const cookie of cookies) headers.append("set-cookie", cookie);
    const result = await forwardLogout(request({ method: "POST" }), {
      baseUrl: "http://127.0.0.1:8000",
      fetcher: async () => new Response(null, { status: 204, headers }),
    });
    assert.equal(result.status, 503);
    assert.equal(result.headers.get("set-cookie"), null);
    assert.equal(result.headers.get("cache-control"), "no-store");
  }
});

test("logout normalizes the quoted deletion cookie and preserves Secure", async () => {
  const result = await forwardLogout(request({ method: "POST" }), {
    baseUrl: "http://127.0.0.1:8000",
    fetcher: async () =>
      new Response(null, {
        status: 204,
        headers: {
          "set-cookie":
            'intentshop_session=""; expires=Thu, 01 Jan 1970 00:00:00 GMT; HttpOnly; Max-Age=0; Path=/; SameSite=lax; Secure',
        },
      }),
  });
  assert.equal(result.status, 204);
  assert.deepEqual(result.headers.getSetCookie(), [
    "intentshop_session=; Max-Age=0; Path=/; HttpOnly; SameSite=Lax; Secure",
  ]);
});

test("logout validates browser Origin and forwards only its session cookie", async () => {
  let observed;
  const result = await forwardLogout(request({ method: "POST" }), {
    baseUrl: "http://127.0.0.1:8000",
    fetcher: async (url, init) => {
      observed = { url: String(url), init };
      return new Response(null, {
        status: 204,
        headers: { "set-cookie": "intentshop_session=; Max-Age=0; Path=/; HttpOnly; SameSite=Lax" },
      });
    },
  });

  assert.equal(observed.url, "http://127.0.0.1:8000/api/v1/auth/logout");
  assert.equal(observed.init.method, "POST");
  assert.equal(observed.init.headers.get("origin"), "http://127.0.0.1:8000");
  assert.equal(observed.init.headers.get("cookie"), `intentshop_session=${sessionId}`);
  assert.equal(result.status, 204);
  assert.match(result.headers.get("set-cookie"), /^intentshop_session=;/);
  assert.equal(result.headers.get("cache-control"), "no-store");
});

test("logout rejects a cross-origin browser request before contacting the API", async () => {
  let calls = 0;
  const result = await forwardLogout(
    request({ method: "POST", origin: "https://attacker.example" }),
    {
      baseUrl: "http://127.0.0.1:8000",
      fetcher: async () => {
        calls += 1;
        return new Response(null, { status: 204 });
      },
    },
  );

  assert.equal(result.status, 403);
  assert.equal(calls, 0);
});
