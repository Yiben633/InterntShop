import { readFile, writeFile } from "node:fs/promises";
import { dirname, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import openapiTS, { astToString } from "openapi-typescript";

const scriptDirectory = dirname(fileURLToPath(import.meta.url));
const appDirectory = resolve(scriptDirectory, "..");
const workspaceDirectory = resolve(appDirectory, "..", "..");
const contractPath = resolve(workspaceDirectory, "IntentShop-Gemini", "openapi.json");
const generatedPath = resolve(appDirectory, "lib", "api.generated.ts");

export async function renderApiTypes(contract = pathToFileURL(contractPath)) {
  // A backend default does not make the input field mandatory for the client.
  const ast = await openapiTS(contract, { defaultNonNullable: false });
  return astToString(ast);
}

async function main() {
  const generated = await renderApiTypes();
  if (process.argv.includes("--check")) {
    let current;
    try {
      current = await readFile(generatedPath, "utf8");
    } catch (error) {
      if (error.code !== "ENOENT") throw error;
      current = "";
    }
    if (current.replaceAll("\r\n", "\n") !== generated.replaceAll("\r\n", "\n")) {
      console.error("Kiểu API đã sinh bị cũ. Chạy npm run generate:api-types rồi kiểm tra lại.");
      process.exitCode = 1;
      return;
    }
    console.log("Kiểu TypeScript khớp với IntentShop-Gemini/openapi.json.");
    return;
  }

  await writeFile(generatedPath, generated, "utf8");
  console.log("Đã sinh apps/web/lib/api.generated.ts từ IntentShop-Gemini/openapi.json.");
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  await main();
}
