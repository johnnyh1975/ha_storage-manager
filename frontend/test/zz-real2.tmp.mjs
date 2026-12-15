import { chromium } from "playwright";
const B = "http://127.0.0.1:8124";
const browser = await chromium.launch({ args: ["--no-sandbox"], executablePath: process.env.CHROME_PATH || undefined });
const ctx = await browser.newContext({ locale: "de", viewport: { width: 1400, height: 950 } });
const page = await ctx.newPage();
const errs = [];
page.on("pageerror", (e) => errs.push(String(e).slice(0, 300)));
await page.goto(B + "/storage-manager", { waitUntil: "commit" }).catch((e) => console.log("goto", e.message.slice(0, 80)));
await page.waitForTimeout(6000);
console.log("url", page.url());
const user = page.locator("input[name=username], input[autocomplete=username]").first();
if (await user.count()) {
  await user.fill("test");
  await page.locator("input[type=password]").first().fill("test-password-123");
  await page.keyboard.press("Enter");
  await page.waitForTimeout(8000);
}
console.log("url2", page.url());
await page.screenshot({ path: "/tmp/real-login.png" });
await ctx.storageState({ path: "/tmp/hareal/state.json" });
console.log(JSON.stringify(errs));
await browser.close();
