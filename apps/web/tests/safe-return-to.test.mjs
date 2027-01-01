import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import ts from "typescript";

const source = await readFile(new URL("../lib/safe-return-to.ts", import.meta.url), "utf8");
const { outputText } = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 },
});
const moduleUrl = `data:text/javascript;base64,${Buffer.from(outputText).toString("base64")}`;
const { safeReturnTo } = await import(moduleUrl);

test("accepts a same-origin path with its query and fragment", () => {
  assert.equal(safeReturnTo("/account?tab=orders#history"), "/account?tab=orders#history");
});

test("rejects external, protocol-relative, malformed and login-loop destinations", () => {
  for (const value of [
    "https://attacker.example/steal",
    "//attacker.example/steal",
    "/\\attacker.example/steal",
    "/login?next=/account",
    "javascript:alert(1)",
    "///attacker.example",
    "/account\r\nLocation: https://attacker.example",
  ]) {
    assert.equal(safeReturnTo(value), "/", value);
  }
});

test("rejects missing or duplicated query values", () => {
  assert.equal(safeReturnTo(undefined), "/");
  assert.equal(safeReturnTo(["/account", "https://attacker.example"]), "/");
});

test("the normalized destination stays local when the browser resolves it again", () => {
  for (const value of ["/section/..//example.invalid", "/%2e//example.invalid", "/login/"]) {
    assert.equal(safeReturnTo(value), "/");
  }
  assert.equal(safeReturnTo("/shop/../account?tab=me#profile"), "/account?tab=me#profile");
});
