import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import ts from "typescript";

const source = await readFile(new URL("../lib/registration-bridge.ts", import.meta.url), "utf8");
const { outputText } = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 },
});
const moduleUrl = `data:text/javascript;base64,${Buffer.from(outputText).toString("base64")}`;
const { forwardRegistration } = await import(moduleUrl);

function request({
  origin = "http://127.0.0.1:3000",
  contentType = "application/json",
  body = "{}",
} = {}) {
  return new Request("http://127.0.0.1:3000/api/v1/auth/register", {
    method: "POST",
    headers: { host: "127.0.0.1:3000", origin, "content-type": contentType },
    body,
  });
}

test("forwards registration with the backend origin and preserves safe API errors", async () => {
  let observed;
  const result = await forwardRegistration(request(), {
    baseUrl: "http://127.0.0.1:8000/prefix",
    fetcher: async (url, init) => {
      observed = { url: String(url), init };
      return Response.json(
        {
          error: { code: "VALIDATION_ERROR", fields: [{ path: "/email", code: "INVALID_FIELD" }] },
        },
        { status: 422, headers: { "x-request-id": "a".repeat(32) } },
      );
    },
  });

  assert.equal(observed.url, "http://127.0.0.1:8000/api/v1/auth/register");
  assert.equal(observed.init.headers.origin, "http://127.0.0.1:8000");
  assert.equal(observed.init.body, "{}");
  assert.equal(result.status, 422);
  assert.equal(result.headers.get("x-request-id"), "a".repeat(32));
  assert.equal(result.headers.get("cache-control"), "no-store");
  assert.deepEqual(await result.json(), {
    error: { code: "VALIDATION_ERROR", fields: [{ path: "/email", code: "INVALID_FIELD" }] },
  });
});

test("rejects cross-origin or non-JSON requests before calling the API", async () => {
  let calls = 0;
  const fetcher = async () => {
    calls += 1;
    return Response.json({ id: "created" }, { status: 201 });
  };

  assert.equal(
    (
      await forwardRegistration(request({ origin: "https://attacker.example" }), {
        baseUrl: "http://127.0.0.1:8000",
        fetcher,
      })
    ).status,
    403,
  );
  assert.equal(
    (
      await forwardRegistration(request({ contentType: "text/plain" }), {
        baseUrl: "http://127.0.0.1:8000",
        fetcher,
      })
    ).status,
    415,
  );
  assert.equal(calls, 0);
});

test("limits request size and refuses unsafe or unavailable API targets", async () => {
  const large = await forwardRegistration(request({ body: "x".repeat(16_385) }), {
    baseUrl: "http://127.0.0.1:8000",
    fetcher: async () => Response.json({}, { status: 201 }),
  });
  const unsafe = await forwardRegistration(request(), {
    baseUrl: "http://attacker.example",
    fetcher: async () => Response.json({}, { status: 201 }),
  });
  const unavailable = await forwardRegistration(request(), {
    baseUrl: "http://127.0.0.1:8000",
    fetcher: async () => {
      throw new Error("offline");
    },
  });

  assert.equal(large.status, 413);
  assert.equal(unsafe.status, 503);
  assert.equal(unavailable.status, 503);
  assert.equal((await unavailable.json()).error.retryable, true);
});
