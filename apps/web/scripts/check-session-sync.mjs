// Optional browser regression. Run against the local production build with Playwright on NODE_PATH.
// Account and intent responses are intercepted here. No real credentials or database are needed.
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const { chromium } = createRequire(import.meta.url)("playwright");
const baseURL = process.argv[2] ?? "http://127.0.0.1:3000";
assert.match(baseURL, /^http:\/\/127\.0\.0\.1:\d+$/);
const browser = await chromium.launch({ channel: "chrome", headless: true });
try {
  const context = await browser.newContext({ baseURL, viewport: { width: 360, height: 800 } });
  context.setDefaultTimeout(8000);
  let role = "admin";
  let reads = 0;
  const profile = { id: "12345678-1234-1234-1234-123456789012", email: "qa@example.invalid" };
  await context.route("**/*", (route) => {
    const { origin, pathname } = new URL(route.request().url());
    if (origin !== baseURL) return route.abort();
    if (pathname === "/api/v1/me") {
      reads++;
      return role ? route.fulfill({ json: { ...profile, role } }) : route.fulfill({ status: 401 });
    }
    if (pathname === "/api/v1/admin/access-check")
      return route.fulfill({ status: role ? 403 : 401 });
    if (pathname === "/api/v1/health/ready") return route.fulfill({ json: { ready: true } });
    if (pathname.startsWith("/api/")) return route.abort();
    return route.continue();
  });

  const primary = await context.newPage();
  const peer = await context.newPage();
  const home = await context.newPage();
  const draft = home.locator("textarea");
  const menu = ".account-menu-button";
  await home.goto("/");
  await home.getByText("Sẵn sàng", { exact: true }).waitFor();
  for (const next of ["buyer", null]) {
    role = "admin";
    for (const page of [primary, peer]) {
      await page.goto("/account");
      await page.locator(menu).waitFor();
    }
    await draft.fill("QA draft");
    const before = reads;
    role = next;
    await primary.locator(menu).click();
    for (const page of [primary, peer]) {
      await page.getByText(role ? "Người mua" : "Đăng nhập lại", { exact: true }).waitFor();
      assert.equal(await page.locator(menu).count(), 0);
    }
    assert.equal(reads - before, role ? 2 : 1);
    assert.equal(await draft.inputValue(), "");
  }

  // A hidden tab must not broadcast an old change again when it becomes visible.
  role = "admin";
  for (const page of [primary, peer]) {
    await page.reload();
    await page.locator(menu).waitFor();
  }
  await peer.evaluate(() => {
    Object.defineProperty(document, "hidden", { configurable: true, value: true });
    document.dispatchEvent(new Event("visibilitychange"));
    window.addEventListener("storage", () => document.body.setAttribute("data-signal", "yes"), {
      once: true,
    });
  });
  role = "buyer";
  await primary.locator(menu).click();
  await primary.getByText("Người mua", { exact: true }).waitFor();
  await peer.locator("body[data-signal]").waitFor();
  assert.equal(await peer.locator(".account-profile").count(), 0);
  await draft.fill("QA new draft");
  const signal = () => peer.evaluate(() => localStorage.getItem("intentshop.session-change"));
  const previous = await signal();
  await peer.evaluate(() => {
    Reflect.deleteProperty(document, "hidden");
    document.dispatchEvent(new Event("visibilitychange"));
  });
  await peer.getByText("Người mua", { exact: true }).waitFor();
  assert.equal(await draft.inputValue(), "QA new draft");
  assert.equal(await signal(), previous);

  await draft.fill("QA history");
  await home.evaluate(() =>
    window.dispatchEvent(new PageTransitionEvent("pagehide", { persisted: true })),
  );
  assert.equal(await draft.inputValue(), "");

  await draft.fill("QA navigation");
  await home.goto("/login");
  await home.goBack();
  await home.getByText("Sẵn sàng", { exact: true }).waitFor();
  assert.equal(await draft.inputValue(), "");

  // Release a delayed response after the tab receives a session change.
  let release;
  const gate = new Promise((resolve) => {
    release = resolve;
  });
  await home.route("**/api/v1/ai/intent", async (route) => {
    await gate;
    await route.fulfill({ status: 503, json: {} }).catch(() => {});
  });
  await draft.fill("QA pending");
  const started = home.waitForRequest("**/api/v1/ai/intent");
  const cancelled = home.waitForEvent("requestfailed", (request) =>
    request.url().endsWith("/ai/intent"),
  );
  await home.locator(".intent-submit").click();
  await started;
  await primary.evaluate(() => localStorage.setItem("intentshop.session-change", "test"));
  await cancelled;
  release();
  await home.unrouteAll({ behavior: "wait" });
  assert.equal(await draft.inputValue(), "");
  await home.getByText(/Chưa có yêu cầu nào/).waitFor();
  console.log(
    "PASS: two tabs, role change, revoked session, draft, page history and cancelled request",
  );
} finally {
  await browser.close();
}
