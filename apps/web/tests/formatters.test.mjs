import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import ts from "typescript";

const source = await readFile(new URL("../lib/formatters.ts", import.meta.url), "utf8");
const { outputText } = ts.transpileModule(source, {
  compilerOptions: {
    module: ts.ModuleKind.ESNext,
    target: ts.ScriptTarget.ES2022,
  },
});
const moduleUrl = `data:text/javascript;base64,${Buffer.from(outputText).toString("base64")}`;
const { formatGigabytes, formatGrams, formatStorageGigabytes, formatVnd } = await import(moduleUrl);

test("formats VND values while preserving zero", () => {
  assert.equal(formatVnd(0), "0 đ");
  assert.equal(formatVnd(19_490_000), "19.490.000 đ");
  assert.equal(formatVnd(10_000_000_000), "10.000.000.000 đ");
  assert.equal(formatVnd(Number.MAX_SAFE_INTEGER), "9.007.199.254.740.991 đ");
});

test("negative zero has no minus sign, including values received as JSON", () => {
  for (const format of [formatVnd, formatGigabytes, formatStorageGigabytes, formatGrams]) {
    assert.equal(format(JSON.parse("-0")), format(0));
  }
});

test("shows absent money and specifications as unknown", () => {
  assert.equal(formatVnd(null), "Chưa rõ");
  assert.equal(formatVnd(undefined), "Chưa rõ");
  assert.equal(formatGigabytes(null), "Chưa rõ");
  assert.equal(formatStorageGigabytes(undefined), "Chưa rõ");
  assert.equal(formatGrams(undefined), "Chưa rõ");
});

test("formats specification units and grouped weight", () => {
  assert.equal(formatGigabytes(16), "16 GB");
  assert.equal(formatGigabytes(512), "512 GB");
  assert.equal(formatStorageGigabytes(512), "512 GB");
  assert.equal(formatStorageGigabytes(1_024), "1 TB");
  assert.equal(formatGigabytes(1_024), "1.024 GB");
  assert.equal(formatStorageGigabytes(1_536), "1.536 GB");
  assert.equal(formatStorageGigabytes(2_048), "2 TB");
  assert.equal(formatStorageGigabytes(0), "0 GB");
  assert.equal(formatGrams(2_150), "2.150 g");
  assert.equal(formatGrams(0), "0 g");
});

test("rejects invalid negative, fractional, or unsafe values", () => {
  for (const invalid of [-1, 1.5, Number.NaN, Infinity, Number.MAX_SAFE_INTEGER + 1, "0", false]) {
    assert.throws(() => formatVnd(invalid), RangeError);
    assert.throws(() => formatGigabytes(invalid), RangeError);
    assert.throws(() => formatStorageGigabytes(invalid), RangeError);
    assert.throws(() => formatGrams(invalid), RangeError);
  }
});
