import { chromium } from "playwright";
import { startServer } from "./harness.mjs";
const server = await startServer();
const browser = await chromium.launch({ args: ["--no-sandbox"], executablePath: process.env.CHROME_PATH });
async function shot(vp, file, fn, q = "") {
  const ctx = await browser.newContext({ viewport: vp, locale: "de" });
  const page = await ctx.newPage();
  await page.goto(`${server.url}?lang=de${q}`);
  await page.waitForFunction(() => window.__ready === true);
  const panel = page.locator("storage-manager-panel");
  await panel.locator("nav.tabs button").nth(2).click();
  await page.waitForTimeout(600);
  await fn(page, panel);
  await page.waitForTimeout(400);
  await page.screenshot({ path: file });
  await ctx.close();
}
await shot({ width: 1280, height: 900 }, "/tmp/f-heat.png", async (p, panel) => { await panel.locator("#sec-heat").scrollIntoViewIfNeeded(); await p.evaluate(() => window.scrollBy(0, 200)); });
await shot({ width: 390, height: 844 }, "/tmp/f-heat-phone.png", async (p, panel) => { await panel.locator("#sec-heat").evaluate((e) => e.scrollIntoView()); });
await shot({ width: 1280, height: 900 }, "/tmp/f-stat.png", async (p, panel) => { await panel.locator(".check", { hasText: "sensor.old_energy_meter" }).evaluate((e) => e.scrollIntoView()); });
await shot({ width: 1280, height: 900 }, "/tmp/f-move.png", async (p, panel) => {
  const row = panel.locator(".check", { hasText: "sensor.old_energy_meter" });
  await row.locator("button", { hasText: "Nachfolger wählen" }).click();
  await p.waitForTimeout(300);
  await panel.locator("sm-dialog label", { hasText: "Energy meter (new)" }).click();
});
await shot({ width: 1280, height: 900 }, "/tmp/f-heat-dark.png", async (p, panel) => { await panel.locator("#sec-heat").evaluate((e) => e.scrollIntoView()); }, "&theme=dark");
await browser.close(); await server.close();
