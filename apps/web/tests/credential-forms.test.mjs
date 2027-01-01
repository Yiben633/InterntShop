import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import ts from "typescript";

// Render the real components without mounting effects, just like the first HTML response.
const imports = new Map();
async function compile(path) {
  const source = await readFile(new URL(`../${path}`, import.meta.url), "utf8");
  const { outputText } = ts.transpileModule(source, {
    fileName: path,
    compilerOptions: {
      module: ts.ModuleKind.ESNext,
      target: ts.ScriptTarget.ES2022,
      jsx: ts.JsxEmit.ReactJSX,
    },
  });
  const resolved = outputText.replace(/from "([^"]+)"/g, (_, specifier) => {
    const url = imports.get(specifier) ?? import.meta.resolve(specifier);
    return `from "${url}"`;
  });
  return `data:text/javascript;base64,${Buffer.from(resolved).toString("base64")}`;
}

imports.set("@/lib/session-change", await compile("lib/session-change.ts"));
imports.set("@/components/use-credentials", await compile("components/use-credentials.ts"));
const { LoginForm } = await import(await compile("components/login-form.tsx"));
const { RegistrationForm } = await import(await compile("components/registration-form.tsx"));
const { isAuthUnavailable } = await import(imports.get("@/components/use-credentials"));

test("both credential forms distinguish dependency outages from rejected input", () => {
  for (const code of ["DEPENDENCY_UNAVAILABLE", "DATABASE_UNAVAILABLE", "SERVICE_UNAVAILABLE"]) {
    assert.equal(isAuthUnavailable(code), true);
  }
  for (const code of ["INVALID_CREDENTIALS", "VALIDATION_ERROR", null, undefined]) {
    assert.equal(isAuthUnavailable(code), false);
  }
});

for (const Form of [LoginForm, RegistrationForm]) {
  test(`${Form.name} cannot send credentials in the URL before hydration`, () => {
    const html = renderToStaticMarkup(createElement(Form, { redirectTo: "/account" }));
    assert.match(html, /<form[^>]*method="post"/i);
    const fields = html.match(/<(?:input|button)\b[^>]*>/g);
    assert.equal(fields.length, 3);
    for (const field of fields) assert.match(field, /\bdisabled\b/);
    assert.match(html, /<noscript>[^<]+<\/noscript>/);
  });
}
