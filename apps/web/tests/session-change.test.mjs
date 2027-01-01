import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import ts from "typescript";

const source = await readFile(new URL("../lib/session-change.ts", import.meta.url), "utf8");
const compiled = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ES2022, target: ts.ScriptTarget.ES2022 },
}).outputText;
const moduleUrl = `data:text/javascript;base64,${Buffer.from(compiled).toString("base64")}`;
const sessionChange = await import(moduleUrl);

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

test("session listeners handle storage clear, ignore unrelated updates and unsubscribe", () => {
  const originalWindow = globalThis.window;
  const events = new EventTarget();
  globalThis.window = events;
  let calls = 0;
  const notify = (key) => events.dispatchEvent(Object.assign(new Event("storage"), { key }));
  const unsubscribe = sessionChange.onSessionChange(() => calls++);
  try {
    notify("other-key");
    assert.equal(calls, 0);
    notify(sessionChange.SESSION_CHANGE_STORAGE_KEY);
    notify(null);
    assert.equal(calls, 2);
  } finally {
    unsubscribe();
    if (originalWindow === undefined) delete globalThis.window;
    else globalThis.window = originalWindow;
  }
  notify(sessionChange.SESSION_CHANGE_STORAGE_KEY);
  assert.equal(calls, 2);
});

test("storage fallback notifies other tabs without invalidating the sender", async () => {
  const otherTab = await import(`${moduleUrl}#other-tab`);
  const originalWindow = globalThis.window;
  globalThis.window = Object.assign(new EventTarget(), {
    localStorage: {
      setItem() {
        throw new Error("quota reached");
      },
    },
  });
  let unsubscribe;
  let timer;
  let ownEvents = 0;
  const stopSender = sessionChange.onSessionChange(() => ownEvents++);
  try {
    await new Promise((resolve, reject) => {
      timer = setTimeout(() => reject(new Error("Missing session change")), 2000);
      unsubscribe = otherTab.onSessionChange(resolve);
      sessionChange.announceSessionChange();
    });
    await new Promise((resolve) => setImmediate(resolve));
    assert.equal(ownEvents, 0);
  } finally {
    clearTimeout(timer);
    stopSender();
    unsubscribe?.();
    if (originalWindow === undefined) delete globalThis.window;
    else globalThis.window = originalWindow;
  }
});
