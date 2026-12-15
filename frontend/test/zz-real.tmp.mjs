import { chromium } from "playwright";
import { readFileSync } from "fs";
const tok = JSON.parse(readFileSync("/tmp/hareal/token.json", "utf8"));
const B = "http://127.0.0.1:8124";
const browser = await chromium.launch({ args: ["--no-sandbox"], executablePath: process.env.CHROME_PATH || undefined });
const shoot = async (theme, vp, name, tabIdx) => {
  const ctx = await browser.newContext({ viewport: vp, locale: "de", colorScheme: theme });
  const page = await ctx.newPage();
  const errs = [];
  page.on("pageerror", (e) => errs.push(String(e)));
  page.on("console", (m) => m.type() === "error" && errs.push(m.text().slice(0, 200)));
  await page.goto(B + "/");
  await page.evaluate(([t, b]) => localStorage.setItem("hassTokens", JSON.stringify({ ...t, hassUrl: b, clientId: b + "/", expires: Date.now() + t.expires_in * 1000 })), [tok, B]);
  await page.goto(B + "/" + process.argv[2]);
  await page.waitForTimeout(8000);
  if (tabIdx) {
    await page.locator("storage-manager-panel").locator("nav.tabs button").nth(tabIdx).click();
    await page.waitForTimeout(4000);
  }
  await page.screenshot({ path: `/tmp/real-${name}.png`, fullPage: false });
  console.log(name, JSON.stringify(errs.slice(0, 5)));
  await ctx.close();
};
await shoot("light", { width: 1400, height: 950 }, "ov", 0);
await shoot("dark", { width: 1400, height: 950 }, "db", 2);
await shoot("light", { width: 1400, height: 950 }, "cl", 1);
await shoot("light", { width: 390, height: 844 }, "phone", 0);
await browser.close();
