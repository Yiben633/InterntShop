import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import ts from "typescript";

const source = await readFile(new URL("../lib/api-client.ts", import.meta.url), "utf8");
const { outputText } = ts.transpileModule(source, {
  compilerOptions: {
    module: ts.ModuleKind.ESNext,
    target: ts.ScriptTarget.ES2022,
  },
});
const moduleUrl = `data:text/javascript;base64,${Buffer.from(outputText).toString("base64")}`;
const { ApiResponseError, createApiClient } = await import(moduleUrl);

function jsonResponse(payload, { ok = true, status = 200 } = {}) {
  return {
    ok,
    status,
    json: async () => payload,
  };
}

test("posts the typed intent request and forwards its abort signal", async () => {
  const controller = new AbortController();
  let observed;
  const client = createApiClient({
    baseUrl: "http://127.0.0.1:8000/",
    fetcher: async (url, init) => {
      observed = { url, init };
      return jsonResponse({
        mode: "local",
        warning: null,
        intent: {},
        question: null,
        requires_confirmation: true,
      });
    },
  });

  const result = await client.parseIntent({ text: "Laptop cho học lập trình" }, controller.signal);

  assert.equal(observed.url, "http://127.0.0.1:8000/api/v1/ai/intent");
  assert.equal(observed.init.method, "POST");
  assert.equal(observed.init.headers["content-type"], "application/json");
  assert.equal(observed.init.body, JSON.stringify({ text: "Laptop cho học lập trình" }));
  assert.equal(observed.init.signal, controller.signal);
  assert.equal(result.mode, "local");
});

test("posts recommendation filters to the generated API route", async () => {
  let observed;
  const client = createApiClient({
    fetcher: async (url, init) => {
      observed = { url, init };
      return jsonResponse({ mode: "keyword", warning: null, items: [], message: "Không tìm thấy." });
    },
  });
  const controller = new AbortController();
  const request = { confirmed: true };

  const result = await client.getRecommendations(request, controller.signal);

  assert.equal(observed.url, "/api/v1/ai/recommendations");
  assert.equal(observed.init.body, JSON.stringify(request));
  assert.equal(result.items.length, 0);
});

test("cancelled navigation cannot apply a late response to the old screen", async () => {
  const controller = new AbortController();
  let releaseResponse;
  const client = createApiClient({
    fetcher: () => new Promise((resolve) => {
      releaseResponse = resolve;
    }),
  });
  let screenState = "loading";
  const request = client
    .parseIntent({ text: "Laptop" }, controller.signal)
    .then((result) => {
      screenState = result.mode;
    });

  controller.abort();
  releaseResponse(jsonResponse({ mode: "local" }));

  await assert.rejects(request, { name: "AbortError" });
  assert.equal(screenState, "loading");
});

test("does not start a request with an already aborted signal", async () => {
  const controller = new AbortController();
  controller.abort();
  let fetchCalled = false;
  const client = createApiClient({
    fetcher: async () => {
      fetchCalled = true;
      return jsonResponse({});
    },
  });

  await assert.rejects(client.parseIntent({ text: "Laptop" }, controller.signal), { name: "AbortError" });
  assert.equal(fetchCalled, false);
});

test("surfaces non-success status with its structured response body", async () => {
  const errorBody = { error: { code: "CHECK_INPUT", message: "Thiếu điều kiện.", fields: [], request_id: "req-test", retryable: false } };
  const client = createApiClient({
    fetcher: async () => jsonResponse(errorBody, { ok: false, status: 422 }),
  });

  await assert.rejects(
    client.parseIntent({ text: "Laptop" }, new AbortController().signal),
    (error) => error instanceof ApiResponseError && error.status === 422 && error.payload === errorBody,
  );
});

test("cancellation while reading a response body also rejects the request", async () => {
  const controller = new AbortController();
  const client = createApiClient({
    fetcher: async () => ({
      ok: true,
      status: 200,
      json: async () => {
        controller.abort();
        return { mode: "local" };
      },
    }),
  });

  await assert.rejects(client.parseIntent({ text: "Laptop" }, controller.signal), { name: "AbortError" });
});
