import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import ts from "typescript";

const source = await readFile(new URL("../lib/session-change.ts", import.meta.url), "utf8");
const compiled = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ES2022, target: ts.ScriptTarget.ES2022 },
}).outputText;
const sessionChange = await import(
  `data:text/javascript;base64,${Buffer.from(compiled).toString("base64")}`
);

test("session change signal stores only an opaque nonce", () => {
  const originalWindow = globalThis.window;
  let entry;
  globalThis.window = {
    localStorage: {
      setItem(key, value) {
        entry = [key, value];
      },
    },
  };

  try {
    sessionChange.announceSessionChange();
    assert.equal(entry[0], "intentshop.session-change");
    assert.equal(typeof entry[1], "string");
    assert.ok(entry[1].length > 10);
    assert.doesNotMatch(entry[1], /buyer|admin|cookie|@/i);
  } finally {
    if (originalWindow === undefined) delete globalThis.window;
    else globalThis.window = originalWindow;
  }
});

test("session change signal does not block when browser storage is unavailable", () => {
  const originalWindow = globalThis.window;
  globalThis.window = {
    localStorage: {
      setItem() {
        throw new Error("storage disabled");
      },
    },
  };

  try {
    assert.doesNotThrow(() => sessionChange.announceSessionChange());
  } finally {
    if (originalWindow === undefined) delete globalThis.window;
    else globalThis.window = originalWindow;
  }
});
