import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { createServer } from "node:http";
import test from "node:test";
import ts from "typescript";

const source = await readFile(
  new URL("../app/api/v1/ai/[operation]/route.ts", import.meta.url),
  "utf8",
);
const { outputText } = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 },
});
const { POST } = await import(
  `data:text/javascript;base64,${Buffer.from(outputText).toString("base64")}`
);

function call(operation, headers = {}) {
  const request = new Request(`http://127.0.0.1:3000/api/v1/ai/${operation}`, {
    method: "POST",
    headers: {
      host: "127.0.0.1:3000",
      origin: "http://127.0.0.1:3000",
      "content-type": "application/json",
      cookie: "test=value",
      authorization: "test",
      ...headers,
    },
    body: JSON.stringify(operation === "intent" ? { text: "Laptop" } : { confirmed: true }),
  });
  return POST(request, { params: Promise.resolve({ operation }) });
}

test("the demo is opt-in, local only and limited to two JSON operations", async () => {
  delete process.env.INTENTSHOP_DEMO_PORT;
  assert.equal((await call("intent")).status, 503);
  process.env.INTENTSHOP_DEMO_PORT = "65536";
  assert.equal((await call("intent")).status, 503);
  process.env.INTENTSHOP_DEMO_PORT = "8000";
  assert.equal((await call("unknown")).status, 404);
  assert.equal((await call("intent", { origin: "http://localhost:3001" })).status, 403);
  assert.equal((await call("intent", { "content-type": "text/plain" })).status, 415);
});

test("the local bridge preserves HTTP status, isolates headers and refuses redirects", async (t) => {
  const received = [];
  const server = createServer(async (request, response) => {
    let body = "";
    for await (const chunk of request) body += chunk;
    received.push({ path: request.url, headers: request.headers, body: JSON.parse(body) });
    if (received.length === 3) {
      response.writeHead(307, { location: "/other" }).end();
      return;
    }
    response.writeHead(received.length === 1 ? 200 : 422, { "set-cookie": "ignored=1" });
    response.end('{"ok":true}');
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  t.after(() => server.close());
  process.env.INTENTSHOP_DEMO_PORT = String(server.address().port);
  for (const [operation, status] of [
    ["intent", 200],
    ["recommendations", 422],
  ]) {
    const response = await call(operation);
    assert.equal(response.status, status);
    assert.deepEqual(await response.json(), { ok: true });
    assert.equal(response.headers.has("set-cookie"), false);
    assert.equal(received.at(-1).path, `/api/v1/ai/${operation}`);
    assert.equal(received.at(-1).headers.cookie, undefined);
    assert.equal(received.at(-1).headers.authorization, undefined);
  }
  assert.deepEqual(
    received.map((r) => r.body),
    [{ text: "Laptop" }, { confirmed: true }],
  );
  assert.equal((await call("intent")).status, 503);
  assert.equal(received.length, 3);
});
