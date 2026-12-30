import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { renderApiTypes } from "../scripts/generate-api-types.mjs";

const appDirectory = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const workspaceDirectory = resolve(appDirectory, "..", "..");

test("generated API types match the checked-in OpenAPI contract", () => {
  const result = spawnSync(
    process.execPath,
    [resolve(appDirectory, "scripts/generate-api-types.mjs"), "--check"],
    { cwd: appDirectory, encoding: "utf8" },
  );

  assert.equal(result.status, 0, result.stdout + result.stderr);
});

test("making Question.text optional breaks the required-field compatibility probe", async () => {
  const contractPath = resolve(workspaceDirectory, "IntentShop-Gemini", "openapi.json");
  const contract = JSON.parse(await readFile(contractPath, "utf8"));
  contract.components.schemas.Question.required = [];
  const mutatedTypes = await renderApiTypes(contract);
  const temporaryDirectory = await mkdtemp(join(tmpdir(), "intentshop-contract-"));
  const generatedPath = join(temporaryDirectory, "api.generated.ts");
  const probePath = join(temporaryDirectory, "required-field.probe.ts");

  try {
    await writeFile(generatedPath, mutatedTypes, "utf8");
    await writeFile(
      probePath,
      [
        'import type { components } from "./api.generated";',
        "// @ts-expect-error Question.text is required by the stable client contract.",
        'const question: components["schemas"]["Question"] = {};',
        "void question;",
        "",
      ].join("\n"),
      "utf8",
    );

    const compilerPath = resolve(appDirectory, "node_modules/typescript/bin/tsc");
    const result = spawnSync(
      process.execPath,
      [
        compilerPath,
        "--noEmit",
        "--strict",
        "--skipLibCheck",
        "--target",
        "ES2022",
        "--module",
        "ESNext",
        "--moduleResolution",
        "Bundler",
        probePath,
      ],
      { cwd: appDirectory, encoding: "utf8" },
    );

    assert.notEqual(
      result.status,
      0,
      "A removed required field must make the contract probe fail.",
    );
    assert.match(result.stdout + result.stderr, /TS2578/);
  } finally {
    await rm(temporaryDirectory, { recursive: true, force: true });
  }
});
