// Smoke test of the built panel: every tab and view, both languages,
// desktop and phone. Catches what backend tests cannot see, such as the
// entity list that went missing in 1.1.0.
//
import { after, before, describe, test } from "node:test";
import assert from "node:assert/strict";
import { chromium } from "playwright";
import { startServer } from "./harness.mjs";
import { readFile } from "node:fs/promises";
import { createRequire } from "node:module";
import { es } from "../src/lang/es.js";
import { fr } from "../src/lang/fr.js";
import { it } from "../src/lang/it.js";
import { nl } from "../src/lang/nl.js";
import { pl } from "../src/lang/pl.js";
import { pt } from "../src/lang/pt.js";

const AXE = await readFile(createRequire(import.meta.url).resolve("axe-core/axe.min.js"), "utf8");

const VIEWPORTS = {
  desktop: { width: 1100, height: 1000 },
  phone: { width: 390, height: 844 },
};
const TABS = ["overview", "cleanup", "database", "rules", "backups"];

let server;
let browser;

before(async () => {
  server = await startServer();
  browser = await chromium.launch({
    executablePath: process.env.CHROME_PATH || undefined,
    args: ["--no-sandbox"],
  });
});

after(async () => {
  await browser?.close();
  await server?.close();
});

async function open(lang, viewport, query = "", { block } = {}) {
  // the phone is a touch screen: the panel's coarse-pointer sizes apply
  const context = await browser.newContext({ viewport: VIEWPORTS[viewport], locale: lang, hasTouch: viewport === "phone" });
  const page = await context.newPage();
  // a request that should fail, as a chunk the network did not deliver
  if (block) await page.route(block, (route) => route.abort());
  const errors = [];
  page.on("pageerror", (err) => errors.push(String(err)));
  page.on("console", (msg) => msg.type() === "error" && errors.push(msg.text()));
  await page.goto(`${server.url}?lang=${lang}${query}`);
  await page.waitForFunction(() => window.__ready === true);
  const panel = page.locator("storage-manager-panel");
  await panel.locator("nav.tabs button").first().waitFor();
  return { page, panel, errors, close: () => context.close() };
}

const axe = async (page, selector) => {
  await page.addScriptTag({ content: AXE });
  return page.evaluate(async (what) => {
    const box = document.querySelector("storage-manager-panel").shadowRoot.querySelector(what);
    const result = await window.axe.run(box, { resultTypes: ["violations"], rules: { "target-size": { enabled: true } } });
    return result.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.html.slice(0, 120)).join(" | ")}`);
  }, selector);
};

// caches large enough to show in the free space of a big disk
const bigFiles = (page) => page.evaluate(async () => {
  const host = document.querySelector("storage-manager-panel");
  const o = host._overview;
  host._state.setOverview({ ...o, recommendations: o.recommendations.map((r) => (r.id === "files" ? { ...r, bytes: 3 * 1024 ** 3 } : r)) });
  await host.updateComplete;
});

async function noOverflow(page, where) {
  // nothing may make the page wider than the screen (the tab row scrolls by itself)
  const wide = await page.evaluate(() => {
    const root = document.querySelector("storage-manager-panel").shadowRoot;
    const limit = window.innerWidth + 1;
    const out = [];
    for (const el of root.querySelectorAll("*")) {
      if (el.closest("nav.tabs")) continue;
      const box = el.getBoundingClientRect();
      if (box.width > 0 && box.right > limit) out.push(`${el.tagName.toLowerCase()}.${el.className}`);
    }
    return out.slice(0, 5);
  });
  assert.deepEqual(wide, [], `${where}: wider than the screen`);
}

/** Go to a folded line, as a jump from elsewhere does: it opens. */
const unfold = (page, key) => page.evaluate((k) => document.querySelector("storage-manager-panel")._goTo(k), key);

/** All entities with their filters: a view of the list, on a phone first behind its button. */
async function allEntities(panel) {
  const more = panel.locator(".big-all");
  if (await more.count()) await more.click();
  await panel.locator("#sec-entities .segmented button").nth(2).click();
}

async function tab(page, panel, name) {
  await panel.locator("nav.tabs button").nth(TABS.indexOf(name)).click();
  // the page is drawn: no fixed wait
  await page.waitForFunction(async (want) => {
    const p = document.querySelector("storage-manager-panel");
    if (p._tab !== want) return false;
    await p.updateComplete;
    return !p.shadowRoot.querySelector("main .center .spinner");
  }, name);
}

// a condition that becomes true, looked at until it does (no fixed wait)
/** The words of what has the focus. */
const focused = (page) => page.evaluate(() => document.querySelector("storage-manager-panel").renderRoot.activeElement?.textContent.trim());

async function until(read, want, what) {
  let last;
  for (let i = 0; i < 100; i++) {
    last = await read();
    if (JSON.stringify(last) === JSON.stringify(want)) return;
    await new Promise((r) => setTimeout(r, 50));
  }
  assert.deepEqual(last, want, what);
}

// the languages that are chunks of their own: loaded when the panel opens,
// every tab drawn in them, nothing wider than a phone with their longer words
const LAZY_LANGS = { es, fr, it, nl, pl, pt };
describe("values nobody knows yet", () => {
  for (const [lang, na, notYet] of [["en", "n/a", "Not known yet"], ["de", "k. A.", "Noch nicht bekannt"]]) {
    test(`${lang}: shown as ${na}, the unmeasured parts named, never 0 or blank`, async () => {
      const { page, panel, errors, close } = await open(lang, "desktop", "&unknown=1");
      try {
        const overview = await panel.evaluate((el) => el.shadowRoot.textContent);
        assert.ok(overview.includes(notYet), "the overview names what is not measured");
        await tab(page, panel, "database");
        const size = await panel.locator(".kpi .v").first().textContent();
        assert.equal(size.replace("›", "").trim(), na, "the database size");
        for (const name of TABS) {
          await tab(page, panel, name);
          const text = await panel.evaluate((el) => el.shadowRoot.textContent);
          assert.doesNotMatch(text, /NaN|undefined|Infinity|\bnull\b/, name);
        }
        assert.deepEqual(errors, []);
      } finally {
        await close();
      }
    });
  }
});

describe("dead entities named by switched-off items", () => {
  test("the list and the confirmation name them", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await tab(page, panel, "cleanup");
      const section = panel.locator("#sec-dead");
      await section.locator(".fold-toggle").click();
      await page.waitForTimeout(300);
      assert.ok(await section.locator(".dead-list", { hasText: "holiday_lights" }).count(), "named in the list");
      await section.locator(".dead-list input[type=checkbox]").first().check();
      await section.locator(".dead-actions .btn").first().click();
      await page.waitForTimeout(200);
      assert.ok(await panel.locator(".dialog", { hasText: "switched on again" }).count(), "named in the confirmation");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("live updates", () => {
  test("after a reconnect the panel subscribes again, also while Storage Manager is still starting", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    const active = () => page.evaluate(() => window.__subs.filter((s) => s.active).map((s) => s.options));
    const count = (type) => page.evaluate((x) => window.__calls.filter((c) => c.type === `storage_manager/${x}`).length, type);
    try {
      await page.waitForFunction(() => window.__subs.some((s) => s.active));
      assert.deepEqual(await active(), [{ resubscribe: false }], "one subscription, not left to the socket library");

      // Home Assistant restarts: the first two tries meet unknown commands
      const before = await count("overview");
      await page.evaluate(() => window.__reconnect(2));
      await page.waitForFunction(() => window.__subs.some((s) => s.active), null, { timeout: 15000 });
      assert.deepEqual(await active(), [{ resubscribe: false }], "subscribed again, once");
      // what changed meanwhile is loaded, once Storage Manager answers
      await page.waitForFunction((n) => window.__calls.filter((c) => c.type === "storage_manager/overview").length > n, before, { timeout: 5000 });
      // and a message on it reloads the panel
      const loaded = await count("overview");
      await page.evaluate(() => window.__subs.find((s) => s.active).callback({ updated: true }));
      await page.waitForTimeout(600);
      assert.ok((await count("overview")) > loaded, "a pushed update reloads");

      // Home Assistant shows another panel and comes back to this one
      await page.evaluate(() => {
        const p = document.querySelector("storage-manager-panel");
        p.remove();
        document.body.appendChild(p);
      });
      await page.waitForTimeout(300);
      assert.deepEqual(await active(), [{ resubscribe: false }], "subscribed again after coming back");
      assert.equal(await page.evaluate(() => window.__listeners.ready.length), 1, "one reconnect listener");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("an update while the page stays open", () => {
  test("the new panel loads without an error, and the old one asks for a reload", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    const banner = panel.locator(".banner.updated");
    const from = (v) => page.evaluate((url) => {
      document.querySelector("storage-manager-panel").panel = { config: { _panel_custom: { module_url: url } } };
    }, `/panel.js?v=${v}`);
    try {
      await from(1);
      await page.waitForTimeout(100);
      assert.equal(await banner.count(), 0, "the version that runs: nothing to say");

      // Home Assistant restarts with the update: it loads the new file into
      // the open page, as its loadModule does
      await page.evaluate(() => new Promise((done, failed) => {
        const script = document.createElement("script");
        Object.assign(script, { type: "module", src: "/panel.js?v=2", onload: done, onerror: failed });
        document.body.appendChild(script);
      }));
      await from(2);
      await banner.waitFor();
      assert.deepEqual(errors, [], "no element is registered twice");

      await page.evaluate(() => { window.__before = true; });
      await banner.locator("button").click();
      await page.waitForFunction(() => !window.__before && window.__ready === true);
      assert.equal(await banner.count(), 0, "gone after the reload");
    } finally {
      await close();
    }
  });
});

describe("the draft bar on a phone", () => {
  test("covers nothing at the end of the page", async () => {
    const { page, panel, errors, close } = await open("de", "phone");
    try {
      await tab(page, panel, "database");
      await allEntities(panel);
      await page.evaluate(() => { const p = document.querySelector("storage-manager-panel"); p._setValue([p._entities.rows[0]], "drop"); });
      const bar = panel.locator(".draftbar");
      await bar.waitFor();
      await page.waitForTimeout(100);
      await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
      await page.waitForTimeout(200);
      // the last control of the page ends above the bar
      const last = await panel.evaluate((el) => {
        const all = [...el.shadowRoot.querySelectorAll("main button, main select")].filter((b) => b.offsetParent && !b.closest(".draftbar"));
        return all.at(-1).getBoundingClientRect().bottom;
      });
      const top = (await bar.boundingBox()).y;
      assert.ok(last <= top, `last control ends at ${last}, the bar starts at ${top}`);
      // the bar and a long message stay inside the screen
      await page.evaluate(() => document.querySelector("storage-manager-panel")._showToast("x".repeat(400)));
      await panel.locator(".toast").waitFor();
      const width = page.viewportSize().width;
      for (const sel of [".draftbar", ".toast"]) {
        const box = await panel.locator(sel).boundingBox();
        assert.ok(box.x >= 0 && box.x + box.width <= width, `${sel} from ${box.x} to ${box.x + box.width} of ${width}`);
      }
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("when the rows cannot be saved first", () => {
  test("going on without Undo is offered, and asked for once more", async () => {
    const { page, panel, errors, close } = await open("en", "desktop", "&blockedundo=1");
    try {
      await page.evaluate(() => document.querySelector("storage-manager-panel")._clean(["orphans"], { entity_ids: ["sensor.x"] }));
      const dialog = panel.locator(".dialog");
      await dialog.waitFor();
      assert.equal(await dialog.locator(".actions button").count(), 2, "cancel or go on without");
      await page.evaluate(() => { window.__answers.clean.blocked = null; });
      await dialog.locator(".actions .btn.primary").click();
      await page.waitForTimeout(200);
      const call = await page.evaluate(() => window.__calls.filter((c) => c.type.endsWith("/clean")).pop());
      assert.equal(call.skip_backup, true);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("2.0: outdated rows with no copy chosen", () => {
  for (const theme of ["light", "dark"]) {
    test(`the preview says the run stops, readable in ${theme}`, async () => {
      const { page, panel, errors, close } = await open("en", "desktop", `&nocopy=1&theme=${theme}`);
      try {
        await page.evaluate(() => document.querySelector("storage-manager-panel")._previewAndClean(["purge"]));
        const dialog = panel.locator(".dialog");
        await dialog.waitFor();
        const bad = dialog.locator("ul.safety li.bad");
        assert.equal(await bad.count(), 1, "the stop is marked");
        assert.match(await bad.textContent(), /stops before deleting/);
        const text = await dialog.textContent();
        assert.match(text, /Outdated rows: 40,000 · 11\.4 MB/);
        assert.doesNotMatch(text, /Clean up now:/, "named by what goes, not by the button");
        await page.addScriptTag({ content: AXE });
        const found = await page.evaluate(async () => {
          const box = document.querySelector("storage-manager-panel").shadowRoot.querySelector(".dialog");
          const result = await window.axe.run(box, { resultTypes: ["violations"], rules: { "target-size": { enabled: true } } });
          return result.violations.filter((v) => v.impact === "serious" || v.impact === "critical").map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ") + " " + (n.any[0]?.message || "")).join(" | ")}`);
        });
        assert.deepEqual(found, [], "axe on the preview with a red line");
        assert.deepEqual(errors, []);
      } finally {
        await close();
      }
    });
  }

  test("the stop that follows reads as the designed stop, and the card marks it", async () => {
    const { page, panel, errors, close } = await open("en", "desktop", "&blockedundo=purge");
    try {
      await page.evaluate(() => document.querySelector("storage-manager-panel")._clean(["purge"]));
      const dialog = panel.locator(".dialog");
      await dialog.waitFor();
      const text = await dialog.textContent();
      assert.match(text, /nothing has been deleted from the database yet/);
      assert.doesNotMatch(text, /could not be saved first/);
      assert.equal(await dialog.locator("details").count(), 0, "no technical detail for a designed stop");
      assert.doesNotMatch(text, /You can continue without a backup/, "said once, in the stop's own words");
      await dialog.locator(".actions .btn:not(.primary)").click();
      // stopped before the panel saw a step: the checks step shows where
      const marks = await panel.locator(".card.run ol.run-steps li").evaluateAll((els) => els.map((e) => e.className));
      assert.ok(marks.includes("stopped"), `a step is marked as stopped: ${marks}`);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("2.0: a cleanup whose answer is lost", () => {
  test("the card claims no step as not run and says the cleanup ran", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await page.evaluate(async () => {
        window.__loseAnswer = "clean";
        await document.querySelector("storage-manager-panel")._clean(["files", "orphans"], { entity_ids: ["sensor.x"] });
      });
      const card = panel.locator(".card.run");
      await card.waitFor();
      assert.match(await card.locator("h2").textContent(), /Cleanup ran/);
      const marks = await card.locator("ol.run-steps li").evaluateAll((els) => els.map((e) => e.className));
      assert.ok(!marks.includes("not") && !marks.includes("stopped"), `nothing claimed as not run: ${marks}`);
      assert.ok(marks.includes("unknown"), `${marks}`);
      assert.match(await card.locator("ol.run-steps").textContent(), /\S \(see the activity\)/, "the state in brackets after the step");
      await card.locator("button", { hasText: "Close" }).click();
      // answered, but the activity shows a safety step stopped it: not "ran"
      await page.evaluate(async () => {
        window.__loseAnswer = "clean";
        window.__lostDetails = { blocked: "no_space" };
        await document.querySelector("storage-manager-panel")._clean(["orphans"], { entity_ids: ["sensor.x"] });
      });
      await card.waitFor();
      assert.match(await card.locator("h2").textContent(), /Stopped before deleting/);
      // the toast says the same: it ran, but not all of it
      const said = await page.evaluate(() => document.querySelector("storage-manager-panel")._toast || "");
      assert.match(said, /it ran, but not all of it/, said);
      await card.locator("button", { hasText: "Close" }).click();
      // refused before it began: nothing ran, said in the panel's own words
      const toast = await page.evaluate(async () => {
        window.__refuse = { clean: "busy" };
        const p = document.querySelector("storage-manager-panel");
        await p._clean(["orphans"], { entity_ids: ["sensor.x"] });
        return p._toast || "";
      });
      await card.waitFor();
      const refused = await card.locator("ol.run-steps li").evaluateAll((els) => els.map((e) => e.className));
      assert.ok(refused.every((c) => c === "not"), `${refused}`);
      assert.match(await card.textContent(), /Another change is running/);
      assert.match(await card.locator("h2").textContent(), /Cleanup did not start/);
      assert.equal(await card.locator("button", { hasText: "See it in the activity" }).count(), 0, "nothing was logged there");
      assert.doesNotMatch(await card.textContent() + toast, /Another cleanup is running/);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("2.0: the new lines in the Apply and Undo dialogs", () => {
  for (const theme of ["light", "dark"]) {
    test(`have no serious accessibility findings (${theme} theme)`, async () => {
      const { page, panel, errors, close } = await open("en", "desktop", `&theme=${theme}`);
      try {
        await page.addScriptTag({ content: AXE });
        const axe = () =>
          page.evaluate(async () => {
            const box = document.querySelector("storage-manager-panel").shadowRoot.querySelector(".dialog");
            const result = await window.axe.run(box, { resultTypes: ["violations"], rules: { "target-size": { enabled: true } } });
            return result.violations
              .filter((v) => v.impact === "serious" || v.impact === "critical")
              .map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(" | ")}`);
          });
        // Undo: event types going again, entities going again, settings kept
        await page.evaluate(async () => {
          Object.assign(window.__fixtures.undo_preview, {
            rows: { states: 40, events: 40, statistics: 0 },
            go_again: 3,
            kept_shorter: 1,
            events_go_again: ["noisy_event"],
          });
          await document.querySelector("storage-manager-panel")._previewUndo("u1");
        });
        const undo = panel.locator(".dialog");
        await undo.waitFor();
        assert.match(await undo.textContent(), /Event types whose restored events can go again: 1 \(noisy_event\)/);
        assert.deepEqual(await axe(), [], "axe on the Undo dialog");
        await undo.locator(".actions .btn:not(.primary)").click();
        // Apply: own settings that set a rule aside
        await page.evaluate(async () => {
          window.__fixtures.apply_preview = { ...window.__fixtures.apply_preview, overrides: ["a", "b"] };
          const p = document.querySelector("storage-manager-panel");
          await p._loadEntities?.();
          const row = p._entities?.rows?.[0];
          p._draft = new Map([[row.entity_id, { value: "3", row }]]);
          await p._applyDraft();
        });
        const apply = panel.locator(".dialog");
        await apply.waitFor();
        assert.match(await apply.textContent(), /Of these, 2 set aside a rule for several entities/);
        assert.deepEqual(await axe(), [], "axe on the Apply dialog");
        assert.deepEqual(errors, []);
      } finally {
        await close();
      }
    });
  }
});

describe("2.0: Undo and the recorder's own nightly cleanup", () => {
  test("says that rows older than the retention go again tonight, only for history and events", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      const text = async (rows) => {
        await page.evaluate((r) => { window.__fixtures.undo_preview.rows = r; }, rows);
        await page.evaluate(() => document.querySelector("storage-manager-panel")._previewUndo("u1"));
        const dialog = panel.locator(".dialog");
        await dialog.waitFor();
        const found = await dialog.textContent();
        await dialog.locator(".actions .btn:not(.primary)").click();
        return found;
      };
      assert.match(await text({ states: 40, events: 0, statistics: 0 }), /older than the recorder's retention \(10 days\) go again/);
      assert.doesNotMatch(await text({ states: 0, events: 0, statistics: 12 }), /retention \(10 days\)/, "statistics are not purged by it");
      // a setting that would hand entities to a shorter rule set since stays, and the dialog says so
      await page.evaluate(() => { window.__fixtures.undo_preview.kept_shorter = 2; });
      const kept = await text({ states: 40, events: 0, statistics: 0 });
      assert.match(kept, /Settings that stay as they are because a shorter rule was set since: 2\./);
      assert.doesNotMatch(kept, /Entities whose restored history can go again/);
      await page.evaluate(() => { window.__fixtures.undo_preview.go_again = 3; });
      const again = await text({ states: 40, events: 0, statistics: 0 });
      assert.match(again, /Entities whose restored history can go again: 3\./);
      assert.match(again, /set them to “Standard \(10 days\), even against rules”/, "names the option as the list shows it");
      assert.doesNotMatch(again, /Event types whose restored events/);
      await page.evaluate(() => { window.__fixtures.undo_preview.events_go_again = ["noisy_event", "zwave_event"]; });
      const events = await text({ states: 0, events: 40, statistics: 0 });
      assert.match(events, /Event types whose restored events can go again: 2 \(noisy_event, zwave_event\)\./);
      await page.evaluate(() => { window.__fixtures.undo_preview.events_go_again = []; });
      // undone, its file still there: Undo again stays offered
      const id = await page.evaluate(() => {
        const h = window.__fixtures.overview.history.find((e) => e.details?.undo && e.details.undo.id);
        h.details.undone = new Date().toISOString();
        document.querySelector("storage-manager-panel")._setTab("activity");
        return h.details.undo.id;
      });
      const row = panel.locator(".history-row", { hasText: "undone" }).first();
      await row.waitFor();
      assert.equal(await row.locator("button", { hasText: /^\s*Undo\s*$/ }).count(), 0, "it says that it is back");
      await row.locator(".undone").click();
      assert.equal(await row.locator("button", { hasText: "Bring back again" }).count(), 1, `Undo again for ${id}`);
      assert.match(await row.locator(".again").textContent(), /Undone on /);
      // on a phone the text keeps its width
      await page.setViewportSize({ width: 360, height: 740 });
      await page.waitForTimeout(100);
      const width = await row.locator(".txt").evaluate((el) => el.getBoundingClientRect().width);
      assert.ok(width > 120, `the text is ${width}px wide at 360px`);
      // its file gone (every undone entry after 14 days): it still says when it came back
      await page.evaluate((undoId) => {
        const p = document.querySelector("storage-manager-panel");
        p._history = { ...p._history, undo_available: (p._history?.undo_available || []).filter((x) => x !== undoId) };
      }, id);
      await page.waitForTimeout(100);
      const expired = panel.locator(".history-row", { hasText: "undone" }).first();
      assert.equal(await expired.locator("button", { hasText: /^\s*Undo\s*$/ }).count(), 0);
      assert.match(await expired.locator(".again").textContent(), /Undone on /);
      // hours that a rescue wrote are taken out: nothing of it can come back once more
      await page.evaluate((undoId) => {
        const p = document.querySelector("storage-manager-panel");
        const one = { time: new Date().toISOString(), action: "statistics_rescued", details: { undone: new Date().toISOString(), undo: { id: "9-r" } } };
        p._history = { ...p._history, history: [one], undo_available: [undoId, "9-r"] };
      }, id);
      const taken = panel.locator(".history-row", { hasText: "Old statistics brought back" });
      await taken.locator(".undone").click();
      assert.match(await taken.locator(".again").textContent(), /^\s*Undone on [^.]*\.\s*$/);
      assert.equal(await taken.locator(".again button").count(), 0);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("probe: no note while Home Assistant's nightly cleanup is off, none for a moved statistic", async () => {
    const { page, panel, errors, close } = await open("en", "desktop", "&keep365=1");
    try {
      const text = async (patch) => {
        await page.evaluate((p) => { Object.assign(window.__fixtures.undo_preview, p); }, patch);
        await page.evaluate(() => document.querySelector("storage-manager-panel")._previewUndo("u1"));
        const dialog = panel.locator(".dialog");
        await dialog.waitFor();
        const found = await dialog.textContent();
        await dialog.locator(".actions .btn:not(.primary)").click();
        return found;
      };
      assert.doesNotMatch(await text({ rows: { states: 40, events: 0, statistics: 0 } }), /older than the recorder's retention/, "auto purge off");
      await page.evaluate(() => { window.__fixtures.overview.data.recorder.effective_settings.auto_purge = true; });
      await page.evaluate(() => document.querySelector("storage-manager-panel")._loadOverview?.());
      assert.match(await text({ rows: { states: 40, events: 0, statistics: 0 } }), /older than the recorder's retention \(365 days\)/);
      assert.doesNotMatch(await text({ rows: { states: 40, events: 0, statistics: 0 }, moved: { statistic_id: "sensor.a", target: "sensor.b", mode: "add" } }), /older than the recorder's retention/, "moved");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("the timeline's lane names fit beside the chart in every language, and its times beside each other", async () => {
    for (const lang of ["de", "en", "es", "fr", "it", "nl", "pl", "pt"]) {
      const { page, panel, errors, close } = await open(lang, "phone", "&manybackups=1");
      try {
        await tab(page, panel, "backups");
        await panel.locator(".bk-timeline svg").waitFor();
        const over = await page.evaluate(() => {
          const svg = document.querySelector("storage-manager-panel").shadowRoot.querySelector(".bk-timeline svg");
          const start = Number(svg.querySelector("line.axis").getAttribute("x1"));
          return [...svg.querySelectorAll("text.lane")].map((el) => [el.textContent, el.getBBox().width, start]).filter(([, w, x]) => w > x - 4);
        });
        assert.deepEqual(over, [], `${lang}: lane names run into the chart`);
        const across = await panel.locator(".bk-timeline svg text.ax").evaluateAll((els) => {
          const boxes = els.map((el) => ({ text: el.textContent, x: el.getBBox().x, right: el.getBBox().x + el.getBBox().width })).sort((a, b) => a.x - b.x);
          return boxes.slice(1).filter((b, i) => b.x < boxes[i].right + 2).map((b) => b.text);
        });
        assert.deepEqual(across, [], `${lang}: the times below the chart run into each other`);
        assert.deepEqual(errors, []);
      } finally {
        await close();
      }
    }
  });
});

describe("a confirmation that asks for a number", () => {
  test("says next to the waiting button what it waits for", async () => {
    const { page, panel, errors, close } = await open("en", "phone", "&emergency=1");
    try {
      await page.evaluate(() => {
        const p = document.querySelector("storage-manager-panel");
        p._state.ask({ title: "Delete", body: "", typed: 120, confirm: "Delete", danger: true, action: () => {} });
      });
      const dialog = panel.locator(".dialog");
      await dialog.waitFor();
      const hint = dialog.locator(".actions .typed-wait");
      assert.equal(await hint.count(), 1, "the hint is there");
      assert.match(await hint.textContent(), /Type the number 120/);
      assert.ok(await hint.isVisible(), "beside the buttons, not below the fold");
      assert.equal(await dialog.locator(".actions .btn.primary").getAttribute("aria-describedby"), "typed-wait");
      await dialog.locator("label.typed input").fill("120");
      assert.equal(await hint.count(), 0, "gone once the number is right");
      assert.equal(await dialog.locator(".actions .btn.primary").isEnabled(), true);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("buttons and fields that repeat", () => {
  test("are named by what they act on", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await tab(page, panel, "cleanup");
      const names = await panel.locator(".cl-item button, .ov-row").evaluateAll((els) => els.map((el) => el.getAttribute("aria-label") || el.textContent.trim()));
      assert.ok(names.length > 1);
      assert.equal(new Set(names).size, names.length, `every next step has its own button names: ${names}`);
      await tab(page, panel, "database");
      const selects = await panel.locator("table select").evaluateAll((els) => els.slice(0, 5).map((el) => el.getAttribute("aria-label")));
      assert.ok(selects.length > 1);
      assert.equal(new Set(selects).size, selects.length, `each row's retention has its own name: ${selects}`);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("making the database file smaller", () => {
  test("says nothing is deleted and asks in plain words", async () => {
    const { page, panel, errors, close } = await open("en", "desktop", "&repack=1");
    try {
      await page.evaluate(() => document.querySelector("storage-manager-panel")._previewAndClean(["repack"]));
      const dialog = panel.locator(".dialog");
      await dialog.waitFor();
      const text = await dialog.textContent();
      assert.match(text, /Nothing is deleted/);
      assert.doesNotMatch(text, /will be removed/);
      const confirm = dialog.locator(".actions .btn.primary");
      assert.doesNotMatch(await confirm.getAttribute("class"), /danger/);
      assert.match(await confirm.textContent(), /smaller/i);
      await dialog.locator("input[type=checkbox]").uncheck();
      await confirm.click();
      await page.waitForTimeout(200);
      const call = await page.evaluate(() => window.__calls.filter((c) => c.type.endsWith("/clean")).pop());
      assert.equal(call.convert, false, "the choice is sent");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("what a cleanup could not do", () => {
  test("is said in the panel's words", async () => {
    const { page, panel, errors, close } = await open("de", "desktop", "&cleanerrors=1");
    try {
      await page.evaluate(() => document.querySelector("storage-manager-panel")._clean(["files"], { hog_keys: ["tts_cache"] }));
      const toast = await panel.locator(".toast").textContent();
      // a step stopped: the message says so first, not "done"
      assert.match(toast.trim(), /^Vorzeitig angehalten/);
      assert.doesNotMatch(toast, /Erledigt/);
      assert.match(toast, /Angehalten: zu wenig freier Platz/);
      assert.match(toast, /hassio\.nas/);
      assert.match(toast, /Nicht alles ging: something odd/);
      assert.match(toast, /Home Assistant löscht noch: 7 Einträge übrig/);
      assert.doesNotMatch(toast, /backup rotation skipped/);
      // the card that stays after the toast: stopped early, the reasons in the panel's words,
      // and no backup claimed that was never made
      await tab(page, panel, "cleanup");
      await page.evaluate(() => document.querySelector("storage-manager-panel")._clean(["files", "orphans"]));
      const card = panel.locator("section.card.run");
      await card.waitFor();
      assert.match(await card.locator("h2").textContent(), /Vorzeitig angehalten/);
      assert.ok(await card.evaluate((el) => el.classList.contains("blocked")), "not shown as done");
      const text = await card.textContent();
      assert.match(text, /Angehalten: zu wenig freier Platz/);
      assert.doesNotMatch(text, /stopped: too little/);
      assert.match(text, /Prüfungen, ohne Backup/);
      // the steps stay a list for a screen reader (the live region wraps it)
      await page.addScriptTag({ content: AXE });
      const found = await page.evaluate(async () => {
        const card = document.querySelector("storage-manager-panel").shadowRoot.querySelector("section.card.run");
        const result = await window.axe.run(card, { resultTypes: ["violations"], rules: { "color-contrast": { enabled: false } } });
        return result.violations.filter((v) => v.impact === "serious" || v.impact === "critical").map((v) => v.id);
      });
      assert.deepEqual(found, [], "axe on the progress card");
      assert.match(await card.locator("li.stopped").textContent(), /Löschen in der Datenbank|Datenbank/);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("a cleanup stopped before the database", () => {
  test("shows the files and backups it already deleted as done", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await tab(page, panel, "cleanup");
      await page.evaluate(() => {
        const p = document.querySelector("storage-manager-panel");
        p._run = { targets: ["files", "orphans"], reached: -1, state: "blocked", result: { blocked: { reason: "no_space" }, results: { files: 5000000 } } };
      });
      const card = panel.locator("section.card.run");
      await card.waitFor();
      const steps = await card.locator("ol.run-steps > li").evaluateAll((els) => els.map((el) => el.className));
      assert.equal(steps[0], "done", `files went for good before the stop: ${steps}`);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("a confirmation on a phone", () => {
  test("opens at its top, with the list of what goes in view", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      await tab(page, panel, "cleanup");
      await page.evaluate(() => document.querySelector("storage-manager-panel")._previewAndClean(["files", "orphans", "statistics"]));
      await panel.locator(".dialog label.typed input").waitFor();
      await page.waitForTimeout(200);
      const top = await page.evaluate(() => document.querySelector("storage-manager-panel").shadowRoot.querySelector(".dialog").scrollTop);
      assert.equal(top, 0, "not scrolled down to the number field");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("backups that may be the only copy", () => {
  test("are not called copies that exist elsewhere when that option is off", async () => {
    const { page, panel, errors, close } = await open("en", "desktop", "&manybackups=1&rotation=1");
    try {
      await page.evaluate(() => {
        const p = document.querySelector("storage-manager-panel");
        p._state.setOverview({ ...p._overview, options: { ...p._overview.options, require_offsite: false } });
      });
      await tab(page, panel, "cleanup");
      const item = panel.locator("li.cl-item", { hasText: "Older local backups" });
      const text = await item.textContent();
      assert.match(text, /may be the only copy/);
      assert.doesNotMatch(text, /also exist elsewhere/);
      // the emergency path says it too
      await page.evaluate(() => {
        const p = document.querySelector("storage-manager-panel");
        p._emergency = { active: true, files: 1000, backups: 5e9, rotation: true, docker: false, orphans: [], events: [], orphan_bytes: 0, event_bytes: 0, repack: null, repack_possible: false, server: false };
      });
      await tab(page, panel, "overview");
      const step = await panel.locator("section.emergency ol.emergency-steps > li").first().textContent();
      assert.match(step, /no copy elsewhere/);
      assert.doesNotMatch(step, /also exist elsewhere/);
      // with the rotation off (the default) step 1 deletes no backups and does not claim to
      await page.evaluate(() => {
        const p = document.querySelector("storage-manager-panel");
        p._emergency = { ...p._emergency, rotation: false, backups: 0, backups_if_on: 5e9 };
      });
      await page.waitForTimeout(100);
      const off = await panel.locator("section.emergency ol.emergency-steps > li").first().textContent();
      assert.doesNotMatch(off, /local backup copies (that|outside)/);
      assert.match(off, /Local backup copies stay: thinning is off/);
      // and the backup page: copies with no other location may go, they do not "stay"
      await tab(page, panel, "backups");
      const space = await panel.locator("section, .card", { hasText: "Only local, without an off-device copy" }).first().textContent();
      assert.match(space, /the thinning may delete them/);
      assert.doesNotMatch(space, /They stay while/);
      // with the rotation off nothing deletes them: the page says so, as the option card does
      await page.evaluate(() => {
        const p = document.querySelector("storage-manager-panel");
        p._state.setOverview({ ...p._overview, options: { ...p._overview.options, backup_rotation: false } });
      });
      await page.waitForTimeout(100);
      const off2 = await panel.locator("section, .card", { hasText: "Only local, without an off-device copy" }).first().textContent();
      assert.match(off2, /Storage Manager does not delete them; thinning is off/);
      assert.doesNotMatch(off2, /may delete them/);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("the number to type", () => {
  test("counts the items the list names, not steps that were not chosen", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await tab(page, panel, "cleanup");
      await panel.locator("button", { hasText: "Preview and free up" }).first().click();
      await panel.locator(".dialog").waitFor();
      const text = await panel.locator(".dialog").textContent();
      const named = Number(/History of deleted entities: (\d+)/.exec(text)[1]);
      const typed = await page.evaluate(() => document.querySelector("storage-manager-panel")._dialog.typed);
      assert.equal(typed, named, "the preview also has statistics, but that step was not chosen");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("a long dialog on a phone", () => {
  test("keeps its buttons in view", async () => {
    const { page, panel, errors, close } = await open("de", "phone");
    try {
      await tab(page, panel, "cleanup");
      await panel.locator("button.primary", { hasText: /Vorschau/ }).first().click();
      const dialog = panel.locator(".dialog");
      await dialog.waitFor();
      const box = await dialog.boundingBox();
      const actions = await dialog.locator(".actions").boundingBox();
      assert.ok(actions.y + actions.height <= box.y + box.height + 1, "the buttons are inside the visible dialog");
      assert.ok(actions.y >= box.y, "and not above it");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("an overview that cannot load", () => {
  test("says so with a way to try again, instead of loading forever", async () => {
    const { panel, errors, close } = await open("en", "phone", "&failoverview=2");
    try {
      const card = panel.locator(".load-failed");
      await card.waitFor();
      assert.equal(await card.getAttribute("role"), "alert");
      assert.match(await card.textContent(), /could not load its data/);
      assert.match(await card.textContent(), /cannot be reached right now/);
      assert.equal(await panel.locator(".spinner").count(), 0);
      await card.locator("button", { hasText: "Try again" }).click(); // fails once more
      await card.waitFor();
      await card.locator("button", { hasText: "Try again" }).click();
      await panel.locator(".load-failed").waitFor({ state: "detached" });
      await panel.locator(".card").first().waitFor();
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("languages loaded on demand", () => {
  for (const [lang, dict] of Object.entries(LAZY_LANGS)) {
    test(`${lang}: the panel switches to it, every tab fits on a phone`, async () => {
      const { page, panel, errors, close } = await open(lang, "phone");
      try {
        const first = panel.locator("nav.tabs button").first();
        await page.waitForFunction(
          (want) => document.querySelector("storage-manager-panel").shadowRoot.querySelector("nav.tabs button")?.textContent.includes(want),
          dict.tab_overview,
        );
        assert.match(await first.textContent(), new RegExp(dict.tab_overview));
        for (const name of TABS) {
          await tab(page, panel, name);
          await noOverflow(page, `${lang} ${name}`);
        }
        assert.match(await panel.locator("nav.tabs").textContent(), new RegExp(dict.tab_rules));
        assert.deepEqual(errors, []);
      } finally {
        await close();
      }
    });
  }

  test("a language chunk that does not arrive leaves the panel in English", async () => {
    const { page, panel, errors, close } = await open("fr", "desktop", "", { block: /\/fr-[\w]+\.js$/ });
    try {
      await page.waitForTimeout(500);
      assert.match(await panel.locator("nav.tabs button").first().textContent(), /Overview/);
      // the failed fetch is the browser's own console error; nothing else
      assert.deepEqual(errors.filter((e) => !/fr-\w+\.js|Failed to fetch|net::ERR_FAILED/.test(e)), []);
    } finally {
      await close();
    }
  });

  test("the bundle carries English and German only", async () => {
    const bundle = await readFile(new URL("../../custom_components/storage_manager/frontend/storage-manager-panel.js", import.meta.url), "utf8");
    for (const [lang, dict] of Object.entries(LAZY_LANGS)) {
      assert.ok(!bundle.includes(dict.explorer_hint), `${lang} is in the bundle`);
    }
  });
});

for (const lang of ["en", "de"]) {
  for (const viewport of Object.keys(VIEWPORTS)) {
    describe(`panel ${lang} ${viewport}`, () => {
      test("every tab renders without errors", async () => {
        const { page, panel, errors, close } = await open(lang, viewport);
        try {
          for (const name of TABS) {
            await tab(page, panel, name);
            await noOverflow(page, name);
          }
          await tab(page, panel, "overview");
          assert.ok(await panel.locator(".hero").count(), "overview: disk card");
          assert.ok(await panel.locator(".explorer-roots button").count(), "overview: folder explorer");
          await tab(page, panel, "rules");
          assert.ok(await panel.locator("button.primary").count(), "settings: save button");
          assert.deepEqual(errors, []);
        } finally {
          await close();
        }
      });

      test("database views, detail sheet and inspector", async () => {
        const { page, panel, errors, close } = await open(lang, viewport);
        try {
          await tab(page, panel, "database");
          const views = panel.locator("#sec-entities .segmented button");
          if (viewport === "phone") {
            assert.equal(await panel.locator("#sec-entities .big-row").count(), 5, "the biggest few");
            await panel.locator(".big-row").first().click();
            await panel.locator(".sheet .kpis").first().waitFor();
            await page.keyboard.press("Escape");
            await panel.locator(".sheet").waitFor({ state: "detached" });
            await panel.locator(".big-all").click();
          } else {
            await views.nth(0).click();
            assert.ok(await panel.locator("table").count(), "top causes: table");
          }
          assert.equal(await views.count(), 3, "database: three views of the entity list");
          assert.ok(await panel.locator("#sec-fill svg.treemap").count(), "the map of what fills the database");
          await views.nth(1).click();
          await page.waitForTimeout(150);
          await noOverflow(page, "groups");
          await panel.locator("#sec-entities .group-head button.linklike.small").first().click();
          await page.waitForTimeout(150);
          assert.ok(await panel.locator(".filters.facets").count(), "drill-down: filters open");
          assert.ok(await panel.locator("table tbody tr").count(), "drill-down: rows");
          await noOverflow(page, "all");

          await panel.locator("table button.linklike").first().click();
          await panel.locator(".sheet").waitFor();
          const hours = panel.locator(".sheet .spark.hours");
          assert.equal(await hours.isVisible(), false, "the time of day opens with a click");
          await panel.locator(".sheet .ds-more", { has: page.locator(".spark.hours") }).locator("summary").click();
          assert.equal(await hours.isVisible(), true);
          assert.equal(await hours.locator("div").count(), 24, "rows by time of day: 24 bars");
          assert.equal(await hours.locator("div.today").count(), 1, "the busiest hour stands out");
          // 24 or 12 hours, as the language (or the profile) writes times
          assert.match(await hours.getAttribute("aria-label"), /07:00|7:00\sAM/, "the busiest hour is named");
          await noOverflow(page, "detail");
          await panel.locator("details.inspector > summary").click();
          await panel.locator(".raw-row").first().waitFor();
          await page.keyboard.press("Escape");
          await page.waitForTimeout(100);
          assert.equal(await panel.locator(".sheet").count(), 0, "Escape closes the detail sheet");

          await panel.locator("#sec-effect .chart-more").click();
          await panel.locator(".window-bar button.chip").first().click();
          await panel.locator(".card.window-result").waitFor();
          await noOverflow(page, "time window");
          assert.deepEqual(errors, []);
        } finally {
          await close();
        }
      });

      test("apply asks first and the dialog takes the focus", async () => {
        const { page, panel, errors, close } = await open(lang, viewport);
        try {
          await tab(page, panel, "database");
          await allEntities(panel);
          await panel.locator("table select, .table select").first().selectOption("drop");
          // less than before: the preview comes at once, nothing is planned
          await panel.locator(".dialog").waitFor();
          assert.equal(await panel.locator(".draftbar").count(), 0);
          const said = await panel.locator(".dialog").textContent();
          assert.match(said, lang === "de" ? /Verlauf von 1 Entität kürzen\?/ : /Shorten the history of 1 entity\?/);
          assert.match(await panel.locator(".dialog .copy-tile.undo").textContent(), /18[.,]5 MB/, "what goes, as a large number");
          assert.equal(await panel.locator(".dialog .copy-part").count(), 2, "what goes, and what changes");
          assert.ok((await panel.locator(".dialog .copy-names").first().count()) > 0, "and names what loses rows at once");
          assert.equal(await panel.locator(".dialog .copy-yes").count(), 0, "it comes back: no tick");
          const focused = await page.evaluate(
            () => document.querySelector("storage-manager-panel").shadowRoot.activeElement?.className
          );
          assert.equal(focused, "btn", "the focus is on Cancel, not on the red button");
          const active = () =>
            page.evaluate(() => {
              const root = document.querySelector("storage-manager-panel").shadowRoot;
              return root.querySelector(".dialog")?.contains(root.activeElement) ?? false;
            });
          for (let i = 0; i < 6; i++) await page.keyboard.press("Tab");
          assert.ok(await active(), "Tab stays inside the dialog");
          for (let i = 0; i < 6; i++) await page.keyboard.press("Shift+Tab");
          assert.ok(await active(), "Shift+Tab stays inside the dialog");
          const label = await panel.locator(".dialog").getAttribute("aria-labelledby");
          assert.equal(await panel.locator(`#${label}`).count(), 1, "the dialog is named by its title");
          await page.keyboard.press("Escape");
          await page.waitForTimeout(100);
          assert.equal(await panel.locator(".dialog").count(), 0, "Escape closes the dialog");
          assert.equal(await panel.locator("table select, .table select").first().inputValue(), "default", "the choice shows what is in force");
          assert.equal(await panel.locator('.live[role="status"]').count(), 1, "the live region is always there");
          const sent = await page.evaluate(() => window.__calls.map((c) => c.type));
          assert.ok(!sent.includes("storage_manager/apply"), "nothing applied without confirmation");
          // confirmed: only what the dialog named may be purged at once
          await panel.locator("table select, .table select").first().selectOption("drop");
          await panel.locator(".dialog").waitFor();
          await panel.locator(".dialog .actions .btn.danger, .dialog .actions .btn.primary").last().click();
          await page.waitForTimeout(300);
          const apply = await page.evaluate(() => window.__calls.filter((c) => c.type === "storage_manager/apply").pop());
          assert.deepEqual(apply?.expect, ["sensor.weather_forecast_blob"], "the apply carries the named entities");
          assert.deepEqual(errors, []);
        } finally {
          await close();
        }
      });

      test("a shorter global retention asks first", async () => {
        const { page, panel, errors, close } = await open(lang, viewport, "&unlocked=1");
        try {
          await tab(page, panel, "rules");
          if (!(await panel.locator("#sec-settings-body").count())) await panel.locator("#sec-settings .fold-toggle").click();
          const field = panel.locator('input[name="purge_keep_days"]');
          await field.fill("2");
          await field.dispatchEvent("change");
          await panel.locator("button.settings-save").click();
          await panel.locator(".dialog").waitFor();
          const sent = await page.evaluate(() => window.__calls.map((c) => c.type));
          assert.ok(!sent.includes("storage_manager/settings"), "not saved before the confirmation");
          const dialog = panel.locator(".dialog");
          assert.match(await dialog.textContent(), lang === "de" ? /Nacht nach dem Neustart/ : /night after the restart/);
          assert.ok(await dialog.locator("button.danger").isDisabled(), "a tick first");
          await dialog.locator(".copy-yes input").check();
          assert.ok(await dialog.locator("button.danger").isEnabled());
          await page.keyboard.press("Escape");
          assert.deepEqual(errors, []);
        } finally {
          await close();
        }
      });

      test("emptying the retention or switching the purge on asks first", async () => {
        const { page, panel, errors, close } = await open(lang, viewport, "&unlocked=1&keep365=1");
        try {
          await tab(page, panel, "rules");
          if (!(await panel.locator("#sec-settings-body").count())) await panel.locator("#sec-settings .fold-toggle").click();
          const field = panel.locator('input[name="purge_keep_days"]');
          await field.fill("400");
          await field.dispatchEvent("change");
          await field.fill("");
          await field.dispatchEvent("change");
          await panel.locator("button.settings-save").click();
          const dialog = panel.locator(".dialog");
          await dialog.waitFor();
          assert.match(await dialog.textContent(), /365.*10/s, "the default the recorder falls back to");
          await page.keyboard.press("Escape");
          await field.fill("365");
          await field.dispatchEvent("change");
          const purge = panel.locator('input[name="auto_purge"]');
          await purge.check();
          await panel.locator("button.settings-save").click();
          await dialog.waitFor();
          assert.match(await dialog.textContent(), /365/);
          const sent = await page.evaluate(() => window.__calls.map((c) => c.type));
          assert.ok(!sent.includes("storage_manager/settings"), "not saved before the confirmation");
          await page.keyboard.press("Escape");
          assert.deepEqual(errors, []);
        } finally {
          await close();
        }
      });

      test("event types that are still recorded are marked", async () => {
        const { page, panel, errors, close } = await open(lang, viewport);
        try {
          await tab(page, panel, "database");
          assert.equal(await panel.locator("#sec-events .list-row").count(), 0, "events start folded");
          await page.evaluate(() => { document.querySelector("storage-manager-panel")._goTo("events"); });
          await panel.locator("#sec-events .list-row").first().waitFor();
          assert.ok(await panel.locator("#sec-events .list-row .tag.warn").count(), "still recorded");
          assert.equal(
            await page.evaluate(() => document.querySelector("storage-manager-panel").shadowRoot.activeElement?.id),
            "sec-events",
            "the jump moves the focus to the section"
          );
          assert.deepEqual(errors, []);
        } finally {
          await close();
        }
      });

      if (viewport === "phone") {
        test("buttons are big enough for a finger", async () => {
          const { page, panel, errors, close } = await open(lang, viewport);
          try {
            for (const name of TABS) {
              await tab(page, panel, name);
              const small = await page.evaluate(() => {
                const root = document.querySelector("storage-manager-panel").shadowRoot;
                return [...root.querySelectorAll("main .btn, main .chip, main .fold-toggle, main .segmented button")]
                  .filter((el) => el.offsetParent !== null && el.getBoundingClientRect().height < 44)
                  .map((el) => `${el.className}: ${el.textContent.trim().slice(0, 30)}`)
                  .slice(0, 5);
              });
              assert.deepEqual(small, [], `${name}: targets under 44 px`);
            }
            assert.deepEqual(errors, []);
          } finally {
            await close();
          }
        });
      }

      test("a new health problem opens the folded health card again", async () => {
        const { page, panel, errors, close } = await open(lang, viewport);
        try {
          await tab(page, panel, "database");
          const toggle = panel.locator("#sec-health .fold-toggle");
          assert.equal(await toggle.getAttribute("aria-expanded"), "false", "a line that says what needs a look");
          assert.match(await panel.locator(".db-look").textContent(), /44/);
          await toggle.click();
          await toggle.click();
          assert.equal(await toggle.getAttribute("aria-expanded"), "false");
          await page.evaluate(() => {
            const el = document.querySelector("storage-manager-panel");
            const health = structuredClone(el._health);
            health.database.checks.find((c) => c.key === "integrity").status = "error";
            health.database.status = "error";
            el._state.setHealth(health);
          });
          await page.waitForTimeout(100);
          assert.equal(await toggle.getAttribute("aria-expanded"), "true", "opens again for the new problem");
          assert.deepEqual(errors, []);
        } finally {
          await close();
        }
      });

      test("the emergency path leads step by step and asks before deleting without backup", async () => {
        const { page, panel, errors, close } = await open(lang, viewport, "&emergency=1");
        try {
          const card = panel.locator("section.emergency");
          await card.waitFor();
          assert.equal(await card.locator("ol.emergency-steps > li").count(), 3, "three steps");
          assert.equal(await panel.locator(".banner ha-icon[icon='mdi:harddisk-remove']").count(), 0, "no second low-space banner beside it");
          await noOverflow(page, "emergency");
          await page.addScriptTag({ content: AXE });
          const found = await page.evaluate(async () => {
            const card = document.querySelector("storage-manager-panel").shadowRoot.querySelector("section.emergency");
            const result = await window.axe.run(card, { resultTypes: ["violations"], rules: { "color-contrast": { enabled: false } } });
            return result.violations.filter((v) => v.impact === "serious" || v.impact === "critical").map((v) => v.id);
          });
          assert.deepEqual(found, [], "axe on the emergency card");
          const names = await card.locator("button").evaluateAll((els) => els.map((el) => el.getAttribute("aria-label") || el.textContent.trim()));
          assert.equal(new Set(names).size, names.length, `every button has its own name: ${names}`);
          // what the step lists plus "and N more" covers every item (12 deleted entities + 1 event type)
          const listed = await card.locator("ul.group-members > li:not(.muted)").count();
          const more = await card.locator("ul.group-members > li.muted").textContent();
          assert.equal(listed + Number(more.replace(/\D/g, "")), 13, more);
          await card.locator("button.danger").click();
          await panel.locator(".dialog").waitFor();
          assert.equal(await panel.locator(".dialog ul.scroll-list > li").count(), 13, "the dialog names every item");
          const typed = await page.evaluate(() => document.querySelector("storage-manager-panel")._dialog.typed);
          assert.equal(typed, 13, "the number of items is typed in");
          const confirm = panel.locator(".dialog .actions button.primary");
          assert.ok(await confirm.isDisabled(), "nothing without typing the number");
          await panel.locator(".dialog input").fill(String(typed));
          await confirm.click();
          await page.waitForTimeout(200);
          const call = await page.evaluate(() => window.__calls.filter((c) => c.type.endsWith("/clean")).pop());
          assert.equal(call.emergency, true);
          assert.deepEqual(call.targets, ["orphans", "events"]);
          assert.equal(call.entity_ids.length, 12);
          assert.deepEqual(errors, []);
        } finally {
          await close();
        }
      });

      test("each add-on shows its size, and the overview leads there", async () => {
        const { page, panel, errors, close } = await open(lang, viewport, "&supervisor=1");
        try {
          await panel.locator(".card.disk ul.disk-legend button.linklike", { hasText: lang === "de" ? "Daten der Apps" : "App data" }).click();
          const card = panel.locator("#addons");
          await card.waitFor();
          await page.waitForTimeout(100);
          const [top, height] = await card.evaluate((el) => [el.getBoundingClientRect().top, window.innerHeight]);
          assert.ok(top >= 0 && top < height - 100, `card in view (${top} of ${height})`);
          assert.equal(await card.locator(".addon-row").count(), 3, "the two with data and one leftover folder");
          assert.equal(await card.locator(".addon-split").count(), 0);
          await card.locator("button.linklike", { hasText: lang === "de" ? "Alle Apps (3)" : "All apps (3)" }).click();
          assert.equal(await card.locator(".addon-row").count(), 4, "three add-ons and one leftover folder");
          assert.equal(await card.locator(".addon-split").count(), 4, "data and configuration of each");
          assert.ok(await card.locator(".tag", { hasText: lang === "de" ? "gestoppt" : "stopped" }).count(), "stopped add-on tagged");
          assert.ok(await card.locator("code", { hasText: "old_addon_example" }).count(), "leftover folder named");
          await noOverflow(page, "add-ons");
          assert.deepEqual(errors, []);
        } finally {
          await close();
        }
      });

      test("the include assistant shows what an include list would mean", async () => {
        const { page, panel, errors, close } = await open(lang, viewport);
        try {
          await tab(page, panel, "rules");
          await panel.locator("#sec-include .fold-toggle").click();
          const card = panel.locator("#include");
          await card.locator("button.btn").first().click();
          await card.locator("details.include-yaml").waitFor();
          const call = await page.evaluate(() => window.__calls.filter((c) => c.type.endsWith("/include_plan")).pop());
          assert.equal(call.keep_statistics, true, "statistics kept by default");
          assert.ok((await card.locator(".include-row").count()) > 0, "biggest that would stop are listed");
          await card.locator("details.include-yaml > summary").click();
          assert.ok((await card.locator("pre").textContent()).startsWith("recorder:"), "YAML to copy");
          await card.locator('input[type="checkbox"]').click(); // the canned answer keeps it on
          await page.waitForTimeout(100);
          const again = await page.evaluate(() => window.__calls.filter((c) => c.type.endsWith("/include_plan")).pop());
          assert.equal(again.keep_statistics, false);
          await noOverflow(page, "include");
          await page.addScriptTag({ content: AXE });
          const found = await page.evaluate(async () => {
            const card = document.querySelector("storage-manager-panel").shadowRoot.querySelector("#include");
            const result = await window.axe.run(card, { resultTypes: ["violations"], rules: { "target-size": { enabled: true } } });
            return result.violations.filter((v) => v.impact === "serious" || v.impact === "critical").map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ") + " " + (n.any[0]?.message || "")).join(" | ")}`);
          });
          assert.deepEqual(found, [], "axe on the include card");
          assert.deepEqual(errors, []);
        } finally {
          await close();
        }
      });

      test("a lean copy is set up directly after a confirmation, and can be removed", async () => {
        const { page, panel, errors, close } = await open(lang, viewport);
        try {
          await tab(page, panel, "database");
          await page.evaluate(() => document.querySelector("storage-manager-panel")._openDetail("sensor.weather_forecast_blob"));
          await panel.locator(".sheet").waitFor();
          await panel.locator(".sheet .ds-more.lean > summary").click();
          await panel.locator(".sheet button.btn", { hasText: lang === "de" ? "Template erzeugen" : "Create template" }).click();
          const direct = panel.locator(".sheet .tpl-direct button.primary");
          await direct.waitFor();
          await noOverflow(page, "template");
          await direct.click();
          await panel.locator(".dialog").waitFor();
          assert.ok(await panel.locator(".dialog li", { hasText: "sensor.weather_forecast_blob_history" }).count(), "the dialog names the new entity");
          await panel.locator(".dialog .actions button.primary").click();
          await page.waitForTimeout(150);
          const call = await page.evaluate(() => window.__calls.filter((c) => c.type.endsWith("/lean_template_setup")).pop());
          assert.equal(call.entity_id, "sensor.weather_forecast_blob");
          assert.deepEqual(errors, []);
        } finally {
          await close();
        }
        const second = await open(lang, viewport, "&lean=1");
        try {
          await tab(second.page, second.panel, "database");
          await second.page.evaluate(() => document.querySelector("storage-manager-panel")._openDetail("sensor.weather_forecast_blob"));
          const remove = second.panel.locator(".sheet .tpl-out button.btn");
          await remove.waitFor();
          await remove.click();
          await second.panel.locator(".dialog .actions button.primary").click();
          await second.page.waitForTimeout(150);
          const call = await second.page.evaluate(() => window.__calls.filter((c) => c.type.endsWith("/lean_template_remove")).pop());
          assert.equal(call.entity_id, "sensor.weather_forecast_blob");
          assert.deepEqual(second.errors, []);
        } finally {
          await second.close();
        }
      });

      test("a running folder scan shows its progress and can be cancelled", async () => {
        const { page, panel, errors, close } = await open(lang, viewport, "&scanning=1");
        try {
          await tab(page, panel, "overview");
          const status = panel.locator(".scan-progress [role=status]");
          await status.waitFor();
          assert.ok((await panel.locator(".scan-progress").textContent()).includes(lang === "de" ? "48.000" : "48,000"), "entries so far");
          await page.waitForTimeout(1200);
          const polls = await page.evaluate(() => window.__calls.filter((c) => c.type.endsWith("/folder_roots")).length);
          assert.ok(polls >= 2, "a scan running elsewhere is followed");
          await panel.locator(".scan-progress button").click();
          await page.waitForTimeout(100);
          assert.ok(await page.evaluate(() => window.__calls.some((c) => c.type.endsWith("/folder_scan_cancel"))), "cancel sent");
          await noOverflow(page, "scan progress");
          assert.deepEqual(errors, []);
        } finally {
          await close();
        }
      });

      test("the components keep what the panel kept before it was split", async () => {
        const { page, panel, errors, close } = await open(lang, viewport);
        const count = (suffix) => page.evaluate((x) => window.__calls.filter((c) => c.type.endsWith(x)).length, suffix);
        const openSheet = () => page.evaluate(() => document.querySelector("storage-manager-panel")._openDetail("sensor.weather_forecast_blob"));
        try {
          await tab(page, panel, "database");
          // an empty component draws no box: it adds no gap to the grid
          const boxes = await page.evaluate(() => [...document.querySelector("storage-manager-panel").shadowRoot
            .querySelectorAll("sm-dialog, sm-detail-sheet, sm-facets, sm-folder-explorer")].map((el) => el.getClientRects().length));
          assert.ok(boxes.length >= 2 && boxes.every((n) => n === 0), `no box of their own: ${boxes}`);

          // the template and the raw rows stay when the Database tab is left
          await openSheet();
          await panel.locator(".sheet .kpis").waitFor();
          await panel.locator(".sheet .ds-more.lean > summary").click();
          await panel.locator(".sheet button.btn", { hasText: lang === "de" ? "Template erzeugen" : "Create template" }).click();
          await panel.locator(".sheet .tpl-out pre").waitFor();
          await panel.locator(".sheet details.inspector > summary").click();
          await panel.locator(".sheet .raw-row").first().waitFor();
          const raw = await count("/raw_rows");
          await page.keyboard.press("Escape");
          await tab(page, panel, "cleanup");
          await tab(page, panel, "database");
          await openSheet();
          await panel.locator(".sheet .kpis").waitFor();
          assert.equal(await panel.locator(".sheet .tpl-out pre").count(), 1, "the template is still there");
          await panel.locator(".sheet details.inspector > summary").click();
          await page.waitForTimeout(150);
          assert.ok(await panel.locator(".sheet .raw-row").count(), "the raw rows are still there");
          assert.equal(await count("/raw_rows"), raw, "the raw rows are not asked for again");
          await page.keyboard.press("Escape");

          // the overview chosen again asks for the folders again; the roots show at once on the way back
          await tab(page, panel, "overview");
          const roots = await count("/folder_roots");
          await tab(page, panel, "overview");
          assert.equal(await count("/folder_roots"), roots + 1, "choosing the overview again reloads the folders");
          await tab(page, panel, "cleanup");
          await panel.locator("nav.tabs button").nth(0).click();
          await page.waitForTimeout(0);
          assert.ok(await panel.locator(".explorer-roots button").count(), "the roots show before the answer");

          // a dialog body drawn from a function follows the panel's state, here the language
          await tab(page, panel, "database");
          await page.evaluate(() => document.querySelector("storage-manager-panel")._previewAndClean(["orphans"]));
          await panel.locator(".dialog").waitFor();
          const other = lang === "de" ? "en" : "de";
          await page.evaluate((l) => { const p = document.querySelector("storage-manager-panel"); p.hass = { ...p.hass, language: l, locale: { language: l } }; }, other);
          await page.waitForTimeout(150);
          const text = await panel.locator(".dialog").textContent();
          assert.ok(text.includes(other === "de" ? "Prüfe die Liste" : "Check the list"), "the dialog follows the language");
          assert.deepEqual(errors, []);
        } finally {
          await close();
        }
      });

      test("buttons that repeat say what they act on", async () => {
        const { page, panel, errors, close } = await open(lang, viewport, "");
        try {
          for (const name of TABS) {
            await tab(page, panel, name);
            const twice = await page.evaluate(() => {
              const root = document.querySelector("storage-manager-panel").shadowRoot;
              const seen = {};
              for (const el of root.querySelectorAll("button, input[type=checkbox]")) {
                // a name link may show twice for one entity (suggestion and list): it opens the same thing
                // the phone's fixed bar repeats the summary's button: the same action, in its own named region
                if (el.closest("nav.tabs, .cl-bar-fixed") || el.offsetParent === null || el.classList.contains("linklike")) continue;
                const label = el.getAttribute("aria-label") || el.labels?.[0]?.textContent.trim() || el.textContent.trim().replace(/\s+/g, " ");
                seen[label] = (seen[label] || 0) + 1;
              }
              return Object.entries(seen).filter(([, n]) => n > 1).map(([label]) => label);
            });
            assert.deepEqual(twice, [], `${name}: one name for several buttons`);
          }
          assert.deepEqual(errors, []);
        } finally {
          await close();
        }
      });

      test("the cleanup confirmation separates what goes for good from what comes back", async () => {
        const { page, panel, errors, close } = await open(lang, viewport, "");
        try {
          await tab(page, panel, "cleanup");
          await page.evaluate(() => document.querySelector("storage-manager-panel")._previewAndClean(["files", "orphans", "statistics"]));
          await panel.locator(".dialog").waitFor();
          const dialog = panel.locator(".dialog");
          const parts = await dialog.locator(".copy-part").evaluateAll((els) => els.map((el) => [el.className.replace("copy-part ", ""), el.querySelector("h3").textContent]));
          assert.deepEqual(parts.map(([kind]) => kind), ["gone", "undo"], "what goes for good stands first");
          assert.ok(parts[1][1].includes("14"), parts[1][1]);
          const tiles = await dialog.locator(".copy-tile").allTextContents();
          assert.ok(/4(\.|,)77 MB/.test(tiles[0]) && /26(\.|,)6 MB/.test(tiles[1]), `the files on the disk, the rows in the database: ${tiles}`);
          // the tick and the number: both, in any order, and the tick keeps what is typed
          const go = dialog.locator(".actions button.primary");
          const typed = await page.evaluate(() => document.querySelector("storage-manager-panel")._dialog.typed);
          await dialog.locator("label.typed input").fill(String(typed));
          assert.ok(await go.isDisabled(), "not without the tick");
          await dialog.locator(".copy-yes input").check();
          assert.equal(await dialog.locator("label.typed input").inputValue(), String(typed));
          assert.ok(await go.isEnabled());
          await dialog.locator(".copy-yes input").uncheck();
          assert.ok(await go.isDisabled(), "the tick taken back");
          assert.deepEqual(await axe(page, ".dialog"), [], "axe on the dialog");
          await noOverflow(page, "confirmation");
          assert.deepEqual(errors, []);
        } finally {
          await close();
        }
      });

      test("disabled entities that are still used are flagged; switched-off use is named", async () => {
        const { page, panel, errors, close } = await open(lang, viewport, "&disabled=1");
        try {
          await tab(page, panel, "database");
          await allEntities(panel);
          const banner = panel.locator(".banner", { hasText: "⚠" });
          await banner.waitFor();
          assert.ok((await banner.textContent()).includes(lang === "de" ? "Eine deaktivierte Entität" : "One disabled entity"));
          await banner.locator("button").click();
          await page.waitForTimeout(150);
          const rows = await panel.locator("table tbody tr").allTextContents();
          assert.equal(rows.length, 1, "the filter leaves only the disabled entity that is used");
          assert.ok(rows[0].includes("Old lux") && rows[0].includes(lang === "de" ? "deaktiviert" : "disabled"));
          assert.equal(await panel.locator(".banner", { hasText: "⚠" }).count(), 0, "no warning while the filter shows them");
          assert.equal(await panel.locator(".filters.facets select").nth(2).inputValue(), "disabled");

          await page.evaluate(() => document.querySelector("storage-manager-panel")._openDetail("sensor.weather_forecast_blob"));
          await panel.locator(".sheet .kpis").waitFor();
          const usage = await panel.locator(".sheet ul.usage").textContent();
          assert.ok(usage.includes(lang === "de" ? "zählt nicht als Verwendung" : "not counted as use"), usage);
          assert.ok(usage.includes("Mean lux") && usage.includes(lang === "de" ? "(aus)" : "(off)"));
          assert.deepEqual(errors, []);
        } finally {
          await close();
        }
      });

      test("a dropped connection: reads are sent again, a lost answer is looked up", async () => {
        const { page, panel, errors, close } = await open(lang, viewport);
        const count = (type) => page.evaluate((x) => window.__calls.filter((c) => c.type === `storage_manager/${x}`).length, type);
        try {
          await tab(page, panel, "overview");
          // a read: sent again until it works, no error shown
          const before = await count("overview");
          await page.evaluate(async () => {
            window.__drop = 2;
            await document.querySelector("storage-manager-panel")._loadOverview();
          });
          assert.equal(await count("overview"), before + 3, "two lost, the third arrives");
          assert.equal(await page.evaluate(() => document.querySelector("storage-manager-panel")._error), undefined);

          // an action whose answer is lost: not sent again; the history says it ran
          const result = await page.evaluate(async () => {
            const p = document.querySelector("storage-manager-panel");
            window.__loseAnswer = "apply";
            try {
              await p._ws("apply", {});
              return null;
            } catch (err) {
              return { message: err.message, text: p._errorText(err), toast: p._toast };
            }
          });
          assert.equal(result.message, "lost_ran");
          assert.ok(result.toast.includes(lang === "de" ? "wartet" : "waits"), result.toast);
          assert.ok(result.text.includes(lang === "de" ? "gelaufen" : "it ran"), result.text);
          assert.ok(result.text.includes(lang === "de" ? "Recorder-Einstellungen" : "Recorder settings"), result.text);
          assert.ok(!result.text.includes("action_"), result.text);
          assert.equal(await count("apply"), 1, "the action is sent once");

          // nothing new in the history: the panel says it does not know
          const unknown = await page.evaluate(async () => {
            const p = document.querySelector("storage-manager-panel");
            window.__drop = 1;
            try {
              await p._ws("dismiss", { entity_ids: [] });
              return null;
            } catch (err) {
              return err.message;
            }
          });
          assert.equal(unknown, "lost_unknown");
          assert.equal(await count("dismiss"), 1);

          // an entry of the hourly retention arrives meanwhile: not taken
          // for the action's
          const foreign = await page.evaluate(async () => {
            const p = document.querySelector("storage-manager-panel");
            window.__foreignEntry = "apply";
            try {
              await p._ws("apply", {});
              return null;
            } catch (err) {
              return err.message;
            }
          });
          assert.equal(foreign, "lost_unknown");

          // a restart cut it short
          const cut = await page.evaluate(async () => {
            const p = document.querySelector("storage-manager-panel");
            window.__interruptAnswer = "clean";
            try {
              await p._ws("clean", { targets: ["files"] });
              return null;
            } catch (err) {
              return { message: err.message, text: p._errorText(err) };
            }
          });
          assert.equal(cut.message, "lost_interrupted");
          assert.ok(cut.text.includes(lang === "de" ? "abgebrochen" : "cut short"), cut.text);
          assert.ok(!cut.text.includes("action_") && !cut.text.includes("{action}"), cut.text);

          // Undo: the toast gives the verdict, not the code
          const undo = await page.evaluate(async () => {
            const p = document.querySelector("storage-manager-panel");
            window.__loseAnswer = "undo";
            await p._runUndo("u1");
            return p._toast;
          });
          assert.ok(undo.includes(lang === "de" ? "gelaufen" : "it ran"), undo);
          // an Undo that left recreated statistics is named as in the activity
          const partly = await page.evaluate(async () => {
            const p = document.querySelector("storage-manager-panel");
            window.__loseAnswer = "undo";
            window.__lostDetails = { recreated: ["sensor.x"] };
            await p._runUndo("u1");
            return p._toast;
          });
          assert.ok(partly.includes(lang === "de" ? "ohne die inzwischen neu angelegten" : "except statistics"), partly);

          // reads while Storage Manager is still starting: sent again
          const reads = await count("overview");
          await page.evaluate(async () => {
            window.__notReady = 2;
            await document.querySelector("storage-manager-panel")._loadOverview();
          });
          assert.equal(await count("overview"), reads + 3);
          assert.equal(await page.evaluate(() => document.querySelector("storage-manager-panel")._error), undefined);
          // every action carried an id, no read did
          const sent = await page.evaluate(() => window.__calls.map((c) => [c.type.replace("storage_manager/", ""), !!c.request_id]));
          assert.ok(sent.filter(([t]) => ["apply", "clean", "dismiss", "undo"].includes(t)).every(([, id]) => id));
          assert.ok(sent.filter(([t]) => t === "overview").every(([, id]) => !id));
          assert.deepEqual(errors, []);
        } finally {
          await close();
        }
      });

      test("an unknown recorder schema is shown", async () => {
        const { page, panel, errors, close } = await open(lang, viewport, "&schema=1");
        try {
          await tab(page, panel, "database");
          assert.ok(await panel.locator(".banner", { hasText: "99" }).count(), "schema banner");
          assert.deepEqual(errors, []);
        } finally {
          await close();
        }
      });

      test("sections fold, and keep their state", async () => {
        const { page, panel, errors, close } = await open(lang, viewport);
        try {
          await tab(page, panel, "cleanup");
          const toggle = panel.locator("#sec-dead .fold-toggle");
          assert.equal(await toggle.getAttribute("aria-expanded"), "false");
          await toggle.click();
          assert.equal(await toggle.getAttribute("aria-expanded"), "true");
          assert.ok(await panel.locator("#sec-dead-body").count(), "the body is there when open");
          await tab(page, panel, "overview");
          await tab(page, panel, "cleanup");
          assert.equal(await panel.locator("#sec-dead .fold-toggle").getAttribute("aria-expanded"), "true", "remembered");
          assert.deepEqual(errors, []);
        } finally {
          await close();
        }
      });

      test("numbers lead to their list", async () => {
        const { page, panel, errors, close } = await open(lang, viewport);
        try {
          // Cleanup: the step with deleted entities opens their list
          await tab(page, panel, "cleanup");
          const list = panel.locator(`.cl-group.back button.open[aria-label^="${lang === "de" ? "Liste" : "List"}"]`);
          assert.ok(await list.count(), "a recommendation offers its list");
          await list.first().click();
          await panel.locator("#sec-entities table").waitFor();
          const orphans = panel.locator(".chip", { hasText: lang === "de" ? "Nur gelöschte Entitäten" : "Deleted entities only" });
          assert.equal(await orphans.getAttribute("aria-pressed"), "true", "filtered to orphans");

          // the size opens all entities, without the filter of the drill-down before
          await panel.locator("button.kpi.link").first().click();
          await page.waitForTimeout(300);
          const views = panel.locator("#sec-entities .segmented button");
          assert.equal(await views.nth(2).getAttribute("aria-selected"), "true", "database size opens all entities");
          assert.equal(await orphans.getAttribute("aria-pressed"), "false", "earlier filters are cleared");

          // what fills it comes first, then by entity, then over time
          const order = await page.evaluate(() =>
            [...document.querySelector("storage-manager-panel").shadowRoot.querySelectorAll("section.card")].map((x) => x.id).filter(Boolean)
          );
          assert.deepEqual(order.slice(0, 4), ["sec-fill", "sec-entities", "sec-effect", "sec-heat"]);
          assert.deepEqual(errors, []);
        } finally {
          await close();
        }
      });

      test("treemap and time window work with the keyboard", async () => {
        const { page, panel, errors, close } = await open(lang, viewport);
        try {
          await tab(page, panel, "database");
          const crumbs = panel.locator("#sec-fill .crumbs");
          const before = await crumbs.textContent();
          await panel.locator("#sec-fill g.tm").first().focus();
          await page.keyboard.press("Enter");
          await page.waitForTimeout(300);
          assert.notEqual(await crumbs.textContent(), before, "Enter on an integration opens its devices");
          await panel.locator("#sec-fill g.tm").nth(1).focus();
          await page.keyboard.press(" ");
          await page.waitForTimeout(200);
          assert.equal(await panel.locator("#sec-fill g.tm").nth(1).getAttribute("aria-pressed"), "true", "Space picks a device");

          await panel.locator("#sec-effect .chart-more").click();
          await panel.locator(".window-bar button.chip").last().click();
          const form = panel.locator("form.window-form");
          await form.waitFor();
          await form.locator('input[name="from"]').fill("2026-11-20T08:00");
          await form.locator('input[name="to"]').fill("2026-11-21T08:00");
          await form.locator('button[type="submit"]').click();
          await panel.locator(".card.window-result").waitFor();
          const call = await page.evaluate(() => window.__calls.filter((c) => c.type.endsWith("/writers")).pop());
          assert.equal(call.end - call.start, 86400, "the range typed in is the range asked for");
          assert.deepEqual(errors, []);
        } finally {
          await close();
        }
      });

      for (const theme of ["light", "dark"]) {
        test(`no serious accessibility findings (${theme} theme)`, async () => {
          const { page, panel, errors, close } = await open(lang, viewport, `&theme=${theme}&supervisor=1`);
          try {
            await page.addScriptTag({ content: AXE });
            for (const name of TABS) {
              await tab(page, panel, name);
              const found = await page.evaluate(async () => {
                const root = document.querySelector("storage-manager-panel");
                const result = await window.axe.run(root, { resultTypes: ["violations"], rules: { "target-size": { enabled: true } } });
                return result.violations
                  .filter((v) => v.impact === "serious" || v.impact === "critical")
                  .map((v) => `${v.id} (${v.nodes.length}): ${v.nodes[0]?.target?.join(" ")}`);
              });
              assert.deepEqual(found, [], `${name}: axe`);
            }
            assert.deepEqual(errors, []);
          } finally {
            await close();
          }
        });
      }

      test("undo shows what comes back", async () => {
        const { page, panel, errors, close } = await open(lang, viewport);
        try {
          await panel.locator(".statusline .status.muted").click();
          const undo = panel.locator(".history-row button.btn").filter({
            hasText: lang === "de" ? "Rückgängig" : "Undo",
          });
          await undo.first().click();
          await panel.locator(".dialog").waitFor();
          assert.ok(await panel.locator(".dialog li").count(), "rows that come back are listed");
          await page.keyboard.press("Escape");
          assert.deepEqual(errors, []);
        } finally {
          await close();
        }
      });

      test("an Undo that could not bring back everything says what and why", async () => {
        const { page, panel, errors, close } = await open(lang, viewport, "&partialundo=1");
        try {
          await panel.locator(".statusline .status.muted").click();
          const undo = panel.locator(".history-row button.btn").filter({
            hasText: lang === "de" ? "Rückgängig" : "Undo",
          });
          await undo.first().click();
          await panel.locator(".dialog").waitFor();
          await panel.locator(".dialog .actions .btn.primary").click();
          const dialog = panel.locator(".dialog");
          await dialog.waitFor();
          assert.match(await dialog.textContent(), /sensor\.energy_meter/);
          assert.equal(await dialog.locator(".actions button").count(), 1, "only OK: nothing to choose");
          await dialog.locator(".actions button").click();
          assert.equal(await panel.locator(".dialog").count(), 0);
          assert.deepEqual(errors, []);
        } finally {
          await close();
        }
      });
    });
  }
}

describe("statistics lead to actions (1.9)", () => {
  const sent = (page, type) => page.evaluate((x) => window.__calls.filter((c) => c.type === x), type);
  const text = (panel) => panel.evaluate((el) => el.shadowRoot.textContent);

  test("growth opens the writers of the last seven days", async () => {
    // the database stands still: its writers do not explain the disk growth, no link
    const still = await open("en", "desktop");
    try {
      await still.panel.locator(".card.forecast").waitFor();
      await still.page.waitForTimeout(100);
      assert.equal(await still.panel.locator(".card.forecast button.linklike", { hasText: "Who writes so much?" }).count(), 0);
    } finally {
      await still.close();
    }
    const { page, panel, errors, close } = await open("en", "desktop", "&checks=1");
    try {
      await panel.locator(".card.forecast button.linklike", { hasText: "Who writes so much?" }).click();
      await panel.locator("#sec-window").waitFor();
      const [call] = await sent(page, "storage_manager/writers");
      assert.ok(Math.abs(call.end - call.start - 7 * 86400) < 5, "seven days");
      assert.equal(await panel.locator('nav.tabs [aria-current="page"]').textContent(), "Database");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("checks that need a look carry their action", async () => {
    const { page, panel, errors, close } = await open("en", "desktop", "&checks=1");
    try {
      await tab(page, panel, "database");
      await unfold(page, "health");
      const health = panel.locator("#sec-health");
      await health.locator(".check.warning", { hasText: "Who writes so much?" }).waitFor();
      // the heavy writer is adjusted where its retention is set
      await health.locator(".writers .btn", { hasText: "Adjust" }).click();
      await panel.locator(".sheet").waitFor();
      await page.keyboard.press("Escape");
      await health.locator(".check.warning .btn", { hasText: "Who writes so much?" }).click();
      await panel.locator("#sec-window").waitFor();

      await tab(page, panel, "backups");
      const card = panel.locator(".card").first();
      const statuses = await card.locator(".check").evaluateAll((els) => els.map((e) => e.className.replace("check ", "")));
      assert.deepEqual(statuses, ["error", "warning", "warning", "info", "info", "info"], "problems first, then what is left to do, the rest folded");
      await card.locator(".checks-more").click();
      assert.ok((await card.locator(".check").count()) > 3, "the folded checks open");
      await card.locator(".check.warning .btn", { hasText: "Set up a schedule" }).click();
      assert.match(page.url(), /\/config\/backup\/settings$/);
      await card.locator(".bk-head .btn.primary", { hasText: "Back up now" }).click();
      await panel.locator(".dialog .actions button.primary").click();
      await page.waitForTimeout(100);
      assert.equal((await sent(page, "service/backup.create_automatic")).length, 1);
      // no location for automatic backups yet: a sentence and the place to choose one
      await page.evaluate(() => (window.__noBackupAgents = true));
      await card.locator(".bk-head .btn.primary", { hasText: "Back up now" }).click();
      await panel.locator(".dialog .actions button.primary").click();
      await panel.locator(".toast", { hasText: "Automatic backups have no location yet" }).waitFor();
      assert.match(page.url(), /\/config\/backup\/settings$/);
      await page.evaluate(() => (window.__noBackupAgents = false));
      // thinning is off: it is switched on right here, after a preview
      await panel.locator(".plan-thin .btn", { hasText: "Switch on" }).click();
      assert.equal(await panel.locator(".dialog .btn", { hasText: "Thin out now" }).count(), 0);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("a stuck nightly purge names its reason and what helps", async () => {
    const reasons = {
      unknown: [/Usually an error of the recorder/, ["Open the log", "Clean up now"]],
      offline: [/off at night.*must run at 04:12/s, ["Clean up now"]],
      space: [/disk is almost full.*under “Cleanup”/s, []],
      damaged: [/database is damaged.*see “Error check \(SQLite\)”/s, []],
    };
    for (const [reason, [words, buttons]] of Object.entries(reasons)) {
      const { page, panel, errors, close } = await open("en", "desktop", `&purge=${reason}`);
      try {
        await tab(page, panel, "database");
        await unfold(page, "health");
        const health = panel.locator("#sec-health");
        const own = health.locator(".hs-part.warning", { hasText: "Old history is left behind" });
        await own.waitFor();
        const text = await own.textContent();
        assert.match(text, words, reason);
        assert.match(text, /Set\s*10 days\s*Actual\s*41 days/, "both ages as bars with their numbers");
        // the growth is told here, not as a finding of its own that blames a heavy writer
        assert.match(text, /128 MB a day, before 12 MB/);
        assert.doesNotMatch(await health.textContent(), /Who writes so much|records a lot more/);
        assert.deepEqual((await own.locator(".btn").allTextContents()).map((x) => x.trim()), buttons, reason);
        assert.match(await panel.locator(".obsolete").textContent(), /does not finish/);
        if (reason === "offline")
          for (const theme of ["", "&theme=dark"]) {
            const look = await open("de", "phone", `&purge=offline${theme}`);
            await tab(look.page, look.panel, "database");
            await unfold(look.page, "health");
            await look.panel.locator("#sec-health .checks-more").click();
            assert.deepEqual(await axe(look.page, "#sec-health"), [], `axe on the health card ${theme}`);
            await look.close();
          }
        if (reason === "unknown") {
          await own.locator(".btn", { hasText: "Clean up now" }).click();
          await page.waitForTimeout(100);
          assert.deepEqual((await sent(page, "storage_manager/preview")).pop().targets, ["purge"]);
          await page.keyboard.press("Escape");
          await own.locator(".btn", { hasText: "Open the log" }).click();
          assert.match(page.url(), /\/config\/logs$/);
        }
        assert.deepEqual(errors, []);
      } finally {
        await close();
      }
    }
  });

  test("database health: how many to look at, the rest folded, nothing to do when all is well", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      await tab(page, panel, "database");
      await unfold(page, "health");
      const health = panel.locator("#sec-health");
      const tiles = async () => (await health.locator(".hs-tiles .copy-tile").allTextContents()).map((x) => x.replace(/\s+/g, " ").trim());
      // the gap in the statistics has a card of its own, so it counts as one
      assert.deepEqual(await tiles(), ["1 to look at", "1 for information", "5 all right"]);
      assert.match(await health.locator(".hs-intro").textContent(), /only something to do where it says “to look at”/);
      assert.equal(await health.locator(".check.ok").count(), 0, "what is fine stays folded");
      await health.locator(".checks-more").click();
      assert.equal(await health.locator(".check.ok").count(), 5);
      const set = (values) => page.evaluate((values) => {
        const el = document.querySelector("storage-manager-panel");
        const next = structuredClone(el._health);
        for (const c of next.database.checks) Object.assign(c, { status: "ok", values: {} }, values[c.key] || {});
        next.database.status = Object.values(values).some((v) => v.status === "warning") ? "warning" : "ok";
        el._state.setHealth(next);
      }, values);
      await set({});
      await until(() => panel.locator(".all-settings #sec-health").count(), 1, "all is well: one line among the others");
      assert.deepEqual(await tiles(), ["6 checks, all is well"]);
      assert.match(await health.locator(".hs-intro").textContent(), /Nothing to do right now/);
      assert.match(await health.locator(".checks-more").textContent(), /See all 6 checks/);
      // information and checks without a result are no finding, and no green tick either
      const now = Math.floor(Date.now() / 3600000) * 3600;
      const spans = [{ start: now - 90000, end: now - 86400, hours: 1 }];
      await set({
        purge: { status: "info", values: { state: "shrinks", days: 20, keep_days: 10 } },
        statistics: { status: "info", values: { count: 0, items: [], gaps: { hours: 9, days: 30, spans } } },
        growth: { status: "unknown" },
      });
      assert.deepEqual(await tiles(), ["2 for information", "1 without a result", "3 all right"]);
      assert.match(await health.locator(".hs-part.info", { hasText: "Nightly cleanup" }).textContent(), /less every day/);
      assert.equal(await health.locator(".hs-days").count(), 0, "no strip when not every gap is known");
      // more than three statistics: the rest opens here, those with a way out come first
      const items = ["a", "b", "c", "d"].map((x) => ({ statistic_id: `sensor.${x}`, type: "state_class_removed", data: {}, orphan: false }));
      items.push({ statistic_id: "sensor.gone", type: "no_state", data: {}, orphan: true });
      await set({ statistics: { status: "warning", values: { count: 5, items, more: 0, duplicates: 7 } } });
      const part = health.locator(".hs-part.warning");
      assert.match(await part.locator("ul > li").first().textContent(), /sensor\.gone.*Choose successor/s);
      assert.match(await part.textContent(), /Hours present twice: 7/);
      await part.locator("summary", { hasText: "2 more here" }).click();
      await part.getByText("sensor.d", { exact: true }).waitFor();
      await set({ statistics: { status: "warning", values: { count: 0, items: [], more: 0, duplicates: 7 } } });
      assert.match(await part.textContent(), /Statistics: hours present twice/);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("orphaned entities: their history is deleted, not given a retention", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await tab(page, panel, "database");
      const line = panel.locator(".orphan-line");
      await line.waitFor();
      assert.match(await line.textContent(), /Deleted entities: 42/);
      await line.locator(".btn.danger").click();
      await page.waitForTimeout(100);
      const [whole] = await sent(page, "storage_manager/preview");
      assert.deepEqual(whole.targets, ["orphans"]);
      assert.equal(whole.entity_ids, undefined, "all of them");
      await page.keyboard.press("Escape");
      await line.locator(".btn", { hasText: "List" }).click();
      await page.waitForTimeout(200);
      const row = panel.locator("table tbody tr").first();
      assert.equal(await row.locator("select").count(), 0, "no retention for an orphan");
      await row.locator(".btn.danger", { hasText: "Delete history" }).click();
      await page.waitForTimeout(100);
      const one = (await sent(page, "storage_manager/preview")).pop();
      assert.equal(one.entity_ids.length, 1);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("the history says what happened, without zeros", async () => {
    const { panel, errors, close } = await open("en", "desktop");
    try {
      const card = panel.locator(".card.latest");
      const txt = await card.textContent();
      const lines = await card.locator(".ov-row .txt").allTextContents();
      assert.match(lines[0], /^Lean copy removed\s+Weather Forecast Blob · /, "what happened, then to what");
      assert.match(lines[1], /^Lean copy set up\s+Weather Forecast Blob · /);
      assert.match(lines[2], /^Rules follow the rename\s+sensor\.washer_power → sensor\.washing_machine_power · /);
      assert.doesNotMatch(txt, /\b0 B\b/);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("little space, nothing right away: nothing promises space on the disk", async () => {
    const { panel, errors, close } = await open("en", "desktop", "&lowspace=1");
    try {
      const card = panel.locator("#reclaim");
      const txt = await card.textContent();
      assert.match(txt, /The disk is getting full/);
      assert.match(txt, /You can free 120 MB/);
      assert.doesNotMatch(txt, /Free at once/);
      assert.match(txt, /The disk gains it only when the database file is made smaller/);
      assert.doesNotMatch(txt, /\b0 B\b/);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  for (const viewport of Object.keys(VIEWPORTS)) {
    test(`a neighbour failed after disabling: hint, history tag, both answers (${viewport})`, async () => {
      const { page, panel, errors, close } = await open("en", viewport, "&followup=1");
      try {
        const banner = panel.locator(".banner.post-disable");
        assert.match(await banner.textContent(), /Garden hub temperature/);
        await noOverflow(page, "post-disable");
        await banner.locator(".btn", { hasText: "Enable again" }).click();
        await page.waitForTimeout(100);
        assert.deepEqual((await sent(page, "storage_manager/watch_enable")).map((c) => c.watch_id), ["1765000000_example"]);
        await tab(page, panel, "cleanup");
        await panel.locator(".banner.post-disable .btn", { hasText: "It's fine" }).click();
        await page.waitForTimeout(100);
        assert.equal((await sent(page, "storage_manager/watch_dismiss")).length, 1);
        // the history entry carries the tag; the full history is the activity page
        await panel.locator(".statusline .status.muted").click();
        assert.match(await text(panel), /failed afterwards: 1/);
        assert.deepEqual(errors, []);
      } finally {
        await close();
      }
    });
  }

  test("switched-off left-overs open where Home Assistant deletes them", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      await tab(page, panel, "cleanup");
      const section = panel.locator("#sec-switched_off");
      await section.locator(".fold-toggle").click();
      await section.locator(".list-row").first().waitFor();
      assert.match(await section.textContent(), /holiday_lights|Holiday lights/i, "switched-off things that name it");
      await noOverflow(page, "switched off");
      await section.locator(".btn", { hasText: "Open in Home Assistant" }).first().click();
      assert.match(page.url(), /\/config\/automation\/edit\/1700000000001$/);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("a kind of sensor links to its recommendations; a what-if chip fills the field", async () => {
    const { page, panel, errors, close } = await open("en", "desktop", "&unlocked=1");
    try {
      await tab(page, panel, "rules");
      await panel.locator("#sec-kinds .fold-toggle").click();
      const link = panel.locator('.kind-rule button.linklike[aria-label*="See recommendations"]').first();
      const n = Number((await link.getAttribute("aria-label")).match(/\((\d+)\)/)[1]);
      await link.click();
      await page.waitForTimeout(300);
      assert.equal(await panel.locator('.chip[aria-pressed="true"]', { hasText: "With recommendation" }).count(), 1, "only recommendations");
      assert.equal(await panel.locator("table tbody tr").count(), n);
      assert.ok(await panel.locator('.facets select[aria-label="Kind of sensor"]').count(), "the kind filter shows and can be cleared");

      await tab(page, panel, "rules");
      if (!(await panel.locator("#sec-settings-body").count())) await panel.locator("#sec-settings .fold-toggle").click();
      const chip = panel.locator(".whatif button.wi-row").first();
      await chip.waitFor();
      const days = Number((await chip.textContent()).match(/(\d+)/)[1]);
      const before = (await sent(page, "storage_manager/settings")).length;
      await chip.click();
      assert.equal(await panel.locator('input[name="purge_keep_days"]').inputValue(), String(days));
      assert.equal((await sent(page, "storage_manager/settings")).length, before, "saving stays a step of its own");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("the disk breakdown and the add-ons lead where they are looked after", async () => {
    const { page, panel, errors, close } = await open("en", "desktop", "&supervisor=1");
    try {
      await panel.locator(".card.disk ul.disk-legend button.linklike", { hasText: "Home Assistant" }).click();
      assert.equal(await panel.locator('nav.tabs [aria-current="page"]').textContent(), "Database");
      await tab(page, panel, "overview");
      await panel.locator(".card.disk ul.disk-legend button.linklike", { hasText: "App data" }).click();
      await panel.locator("#addons").waitFor();
      await panel.locator("#addons button.linklike", { hasText: "MariaDB" }).click();
      assert.match(page.url(), /\/config\/app\/core_mariadb\/info$/);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("the last gaps and the smaller points (1.10)", () => {
  const sent = (page, type) => page.evaluate((x) => window.__calls.filter((c) => c.type === x), type);

  async function allEntities(page, panel) {
    await tab(page, panel, "database");
    await panel.locator('.segmented [role="tab"]', { hasText: "All" }).click();
    await panel.locator("table tbody tr").first().waitFor();
  }

  test("a sensor the Energy dashboard no longer makes is listed with where it goes", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await tab(page, panel, "cleanup");
      await panel.locator("#sec-switched_off .fold-toggle").click();
      const row = panel.locator("#sec-switched_off .list-row", { hasText: "Old meter cost" });
      await row.waitFor();
      assert.match(await row.textContent(), /Energy dashboard/);
      assert.match(await row.textContent(), /no longer made by the Energy dashboard, noticed on/);
      await row.locator(".btn", { hasText: "Open in Home Assistant" }).click();
      assert.match(page.url(), /\/config\/entities\?domain=energy$/);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("the entity list filters by retention and status, and starts short", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await allEntities(page, panel);
      const rows = panel.locator("table tbody tr");
      assert.equal(await rows.count(), 15, "the biggest 15 first");
      // the header box picks the 15 shown; all matches are a click away
      assert.equal(await panel.locator('thead input[aria-label="Select all shown"]').count(), 1);
      const total = (await page.evaluate(() => window.__fixtures.entities.rows.length));
      await panel.locator(".facet-bar button", { hasText: `Select all ${total}` }).click();
      assert.match(await panel.locator(".banner.info").textContent(), new RegExp(`${total} selected`));
      await panel.locator(".banner.info .btn", { hasText: "Clear" }).click();
      await panel.locator(".row .btn", { hasText: "more" }).click();
      assert.ok((await rows.count()) > 15, "more on request");

      await panel.locator(".facet-bar button", { hasText: "More filters" }).click();
      await panel.locator('.facets select[aria-label="Status"]').selectOption("unavailable");
      assert.equal(await rows.count(), 3, "the three reported unavailable");
      await panel.locator('.facets select[aria-label="Status"]').selectOption("orphan");
      assert.equal(await rows.count(), 15);
      assert.equal(await panel.locator("table tbody tr .tag.bad").count(), 15, "only orphaned ones");
      await panel.locator('.facets select[aria-label="Status"]').selectOption("active");
      assert.equal(await panel.locator("table tbody tr .tag.bad").count(), 0, "active: none orphaned");
      // active: none of the other statuses, the unavailable ones included
      const active = await page.evaluate(() => window.__fixtures.entities.rows.filter(
        (r) => !r.orphan && !r.disabled && !r.unavailable && !r.excluded_by_yaml && !(r.excluded && !r.recorded)).length);
      assert.match(await panel.locator(".facet-bar .muted").first().textContent(), new RegExp(`^${active} `));

      await panel.locator('.facets select[aria-label="Status"]').selectOption("");
      // excluded in YAML counts as "don't record", whatever its tier says
      await page.evaluate(() => {
        const host = document.querySelector("storage-manager-panel");
        const row = host._entities.rows.find((r) => !r.orphan && !r.excluded && r.tier === "default");
        host._state.setEntities({ ...host._entities, rows: host._entities.rows.map((r) => (r === row ? { ...r, excluded_by_yaml: true } : r)) });
      });
      await panel.locator('.facets select[aria-label="Retention"]').selectOption("excluded");
      assert.equal(await rows.count(), 2, "the one excluded here and the one in YAML");
      await panel.locator('.facets select[aria-label="Retention"]').selectOption("drop");
      assert.equal(await rows.count(), 1, "the one kept for the last hour");
      // a changed retention in the draft does not make the row disappear
      await rows.first().locator('select[aria-label^="Retention for"]').selectOption("3");
      await page.waitForTimeout(100);
      assert.equal(await rows.count(), 1);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("the free space leads to what can be freed", async () => {
    const { panel, errors, close } = await open("en", "phone");
    try {
      await panel.locator(".hero button.big").click();
      await panel.page().waitForTimeout(600);
      const focused = await panel.evaluate((el) => el.shadowRoot.activeElement?.id);
      assert.equal(focused, "reclaim");
      // its heading lands below the sticky header, not under it
      const heading = await panel.locator("#reclaim h2").evaluate((el) => el.getBoundingClientRect().top);
      const header = await panel.locator("header").first().evaluate((el) => el.getBoundingClientRect().bottom);
      assert.ok(heading >= header && heading < header + 80, `heading ${heading}, header ${header}`);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("a large write-ahead log offers the restart that shrinks it", async () => {
    const { page, panel, errors, close } = await open("en", "desktop", "&checks=1");
    try {
      await tab(page, panel, "database");
      await unfold(page, "health");
      const health = panel.locator("#sec-health");
      await health.locator(".check.warning .btn", { hasText: "Restart" }).click();
      await panel.locator(".dialog .actions button.primary").click();
      await page.waitForTimeout(100);
      assert.equal((await sent(page, "service/homeassistant.restart")).length, 1);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("files say how many and how old; the names wait behind a click", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await tab(page, panel, "cleanup");
      await panel.locator("#sec-files .fold-toggle").click();
      const row = panel.locator(".list-row", { hasText: "Corrupt database copies" });
      await row.waitFor();
      assert.match(await row.textContent(), /12 files · oldest 9 days ago|12 files · oldest last week/);
      const names = row.locator("details.hog-names");
      assert.equal(await names.evaluate((el) => el.open), false);
      assert.equal(await row.locator("details.hog-names div").isVisible(), false, "no file names before the click");
      await names.locator("summary").click();
      assert.match(await names.textContent(), /\.db\.corrupt\./);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("settings explain in one sentence, the rest under More about it", async () => {
    const { page, panel, errors, close } = await open("de", "desktop");
    try {
      await tab(page, panel, "rules");
      await panel.locator("#sec-kinds .fold-toggle").click();
      const card = panel.locator("#sec-kinds");
      await card.locator("details.more-hint").first().waitFor();
      assert.equal(await card.locator("p.muted.small", { hasText: "Bestimmt, was dir je Sensorart empfohlen wird." }).count(), 1);
      assert.equal(await card.getByText("Automatisch gilt nur").isVisible(), false);
      await card.locator("details.more-hint summary", { hasText: "Mehr dazu" }).click();
      assert.equal(await card.getByText("Automatisch gilt nur", { exact: false }).isVisible(), true);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("on a phone the effect chart shows the days, large enough to read", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      await tab(page, panel, "database");
      const chart = panel.locator("svg.chart.window");
      await chart.waitFor();
      assert.equal(await chart.locator("text.long").first().isVisible(), false);
      const height = await chart.locator("text.short").first().evaluate((el) => el.getBoundingClientRect().height);
      assert.ok(height >= 12, `axis text ${height}px`);
      assert.ok(await panel.locator(".chart-legend span").count() >= 2, "the legend is text below the chart");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("2.0: five areas, the status line and the activity", () => {
  test("old addresses open their new area; the gear opens the integration's options", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await page.evaluate(() => { window.location.hash = "files"; });
      await page.waitForTimeout(250);
      assert.equal(await panel.locator('nav.tabs [aria-current="page"]').textContent(), "Cleanup");
      await page.evaluate(() => { window.location.hash = "settings"; });
      await page.waitForTimeout(250);
      assert.equal(await panel.locator('nav.tabs [aria-current="page"]').textContent(), "Rules");
      await panel.locator("header .icon-btn[aria-label='Integration options (Home Assistant dialog)']").click();
      assert.match(page.url(), /\/config\/integrations\/integration\/storage_manager$/);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  for (const viewport of Object.keys(VIEWPORTS)) {
    test(`the status line leads to the overview, the backups and the activity (${viewport})`, async () => {
      const { page, panel, errors, close } = await open("en", viewport);
      try {
        const line = panel.locator(".statusline");
        await line.locator(".status.muted").waitFor();
        assert.match(await line.textContent(), /free/);
        assert.match(await line.textContent(), /Last: /);
        await noOverflow(page, "status line");
        await tab(page, panel, "database");
        await line.locator(".status", { hasText: "Backups" }).click();
        assert.equal(await panel.locator('nav.tabs [aria-current="page"]').textContent(), "Backups");
        await line.locator(".status.muted").click();
        assert.equal(await panel.locator('nav.tabs [aria-current="page"]').count(), 0, "the activity is no tab");
        assert.match(await panel.locator("h1.page-title").textContent(), /Activity/);
        const overviewRows = await page.evaluate(() => window.__fixtures?.overview?.history?.length ?? null);
        const rows = await panel.locator("main .history-row").count();
        const folded = await page.evaluate(() => {
          const h = window.__fixtures.overview.history;
          const undone = h.filter((e) => e.details?.undone).map((e) => e.details.undo.id);
          return h.filter((e) => e.action === "undo" && undone.includes(e.details.undo_id)).length;
        });
        assert.ok(folded > 0);
        // besides them, one line of an Undo that enabled its entity again
        if (overviewRows !== null) assert.equal(rows, overviewRows - folded - 1, "every history entry; an Undo stands in the entry it undid");
        assert.ok(rows > 3, "more than the overview shows");
        await line.locator(".status", { hasText: "free" }).click();
        assert.equal(await panel.locator('nav.tabs [aria-current="page"]').textContent(), "Overview");
        assert.deepEqual(errors, []);
      } finally {
        await close();
      }
    });
  }

  test("the overview says once what can go and shows three latest actions; the rest is one click away", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      const free = panel.locator("#reclaim");
      assert.equal(await panel.locator(".cl-item").count(), 0, "the steps are in Cleanup only");
      await free.locator("button.linklike", { hasText: "More suggestions in Cleanup" }).click();
      assert.equal(await panel.locator('nav.tabs [aria-current="page"]').textContent(), "Cleanup");
      assert.ok((await panel.locator(".cl-item, .cl-decide .ov-row").count()) > 3, "Cleanup lists every step");
      await tab(page, panel, "overview");
      await panel.locator("#reclaim .free-parts button", { hasText: "Rules" }).click();
      assert.equal(await panel.locator('nav.tabs [aria-current="page"]').textContent(), "Rules");
      await tab(page, panel, "overview");
      const latest = panel.locator(".card.latest");
      assert.ok((await latest.locator(".ov-row").count()) === 3, "three latest actions");
      await latest.locator("button.linklike", { hasText: "All activity" }).click();
      assert.match(await panel.locator("h1.page-title").textContent(), /Activity/);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("2.0: the database map, from integration to device", () => {
  test("the map leads the page; a click goes to the devices, a device shows its entities", async () => {
    const { page, panel, errors, close } = await open("de", "desktop");
    try {
      await tab(page, panel, "database");
      const fill = panel.locator("#sec-fill");
      await fill.waitFor();
      // the map comes before the effect chart and the entity list
      const order = await panel.evaluate((root) => {
        const ids = [...root.shadowRoot.querySelectorAll("#sec-fill, #sec-entities")].map((el) => el.id);
        return ids;
      });
      assert.equal(order[0], "sec-fill");
      assert.match(await fill.locator(".crumbs").textContent(), /Alle Integrationen/);
      assert.match(await fill.locator(".fill-sheet h3").textContent(), /Größte Integrationen/);
      await fill.locator("g.tm").first().click();
      assert.match(await fill.locator(".crumbs").textContent(), /Template/);
      // the biggest device of that integration is shown at once
      await fill.locator(".fill-sheet .sheet-title").waitFor();
      await fill.locator("g.tm").nth(1).click();
      assert.equal(await fill.locator("g.tm").nth(1).getAttribute("aria-pressed"), "true");
      const title = (await fill.locator(".fill-sheet .sheet-title").textContent()).trim();
      assert.ok(title.length > 0);
      // back to all integrations
      await fill.locator(".crumbs button").click();
      assert.doesNotMatch(await fill.locator(".crumbs").textContent(), /›/);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("the sums of a draft are the backend's figures, only added up", async () => {
    for (const lang of ["de", "en"]) {
      const { page, panel, errors, close } = await open(lang, "phone");
      try {
        await tab(page, panel, "database");
        await page.evaluate(async () => {
          const p = document.querySelector("storage-manager-panel");
          // quiet for a day: a share taken from today's rows would say that everything goes
          const row = (mb) => ({ ...p._entities.rows[0], rows: 1000, rows_24h: 0, est_state_bytes: 100 * 1048576, frees: { 7: mb * 1048576 } });
          p._draft = new Map([["sensor.a", { value: "7", row: row(30) }], ["sensor.b", { value: "7", row: row(12) }], ["sensor.c", { value: "365", row: row(5) }]]);
          p.requestUpdate();
          await p.updateComplete;
        });
        const bar = await panel.locator(".draftbar").textContent();
        assert.match(bar, lang === "de" ? /ca\. 42(,0)? MB weniger/ : /about 42(\.0)? MB less/);
        await page.evaluate(() => {
          window.__fixtures.apply_preview = { ...window.__fixtures.apply_preview, grows: 77 * 1048576 };
          return document.querySelector("storage-manager-panel")._applyDraft();
        });
        await panel.locator(".dialog").waitFor();
        const said = await panel.locator(".dialog").textContent();
        assert.match(said, lang === "de" ? /nach und nach etwa 77(,0)? MB dazu/ : /Over time this adds about 77(\.0)? MB/);
        assert.deepEqual(errors, []);
      } finally {
        await close();
      }
    }
  });

  test("a shorter retention chosen in the device sheet asks first", async () => {
    const { page, panel, errors, close } = await open("de", "desktop");
    try {
      await tab(page, panel, "database");
      const fill = panel.locator("#sec-fill");
      await fill.locator("g.tm").first().click();
      const select = fill.locator(".fill-ents select").first();
      await select.selectOption("1");
      await panel.locator(".dialog", { hasText: "Verlauf von 1 Entität kürzen?" }).waitFor();
      assert.equal(await panel.locator(".draftbar").count(), 0);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("measure by rows per day changes the map; usage protection locks shorter tiers", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await tab(page, panel, "database");
      const fill = panel.locator("#sec-fill");
      const before = await fill.locator(".crumbs").textContent();
      await fill.locator(".segmented button", { hasText: "Rows per day" }).click();
      assert.equal(await fill.locator(".segmented button", { hasText: "Rows per day" }).getAttribute("aria-pressed"), "true");
      assert.notEqual(await fill.locator(".crumbs").textContent(), before);
      await fill.locator(".segmented button", { hasText: "Size" }).click();
      // a dashboard reads 7 days: shorter tiers are locked, unless the entity already keeps less
      await page.evaluate(() => {
        const host = document.querySelector("storage-manager-panel");
        const rows = host._entities.rows.map((r) =>
          r.entity_id === "sensor.plug_uptime" ? { ...r, tier: "default", advice: { ...(r.advice || {}), used: { min_days: 7 } } } : r);
        host._state.setEntities({ ...host._entities, rows });
      });
      await fill.locator("g.tm").first().click();
      await fill.locator("g.tm[aria-label^='Plug Uptime']").click();
      const locked = () => fill.locator(".fill-ents select").first().evaluate((el) =>
        [...el.options].filter((o) => o.disabled).map((o) => o.value));
      assert.deepEqual(await locked(), ["3", "1", "drop", "excluded"]);
      assert.match(await fill.locator(".fill-ents option[value='3']").textContent(), /locked/);
      await page.evaluate(() => {
        const host = document.querySelector("storage-manager-panel");
        const rows = host._entities.rows.map((r) => (r.entity_id === "sensor.plug_uptime" ? { ...r, tier: "drop" } : r));
        host._state.setEntities({ ...host._entities, rows });
      });
      assert.deepEqual(await locked(), [], "from one hour, longer tiers stay open");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  for (const theme of ["light", "dark"]) {
    test(`the device sheet has no serious accessibility findings (${theme})`, async () => {
      const { page, panel, errors, close } = await open("de", "desktop", `&theme=${theme}`);
      try {
        await tab(page, panel, "database");
        await panel.locator("#sec-fill g.tm").first().click();
        await page.addScriptTag({ content: AXE });
        const found = await page.evaluate(async () => {
          const root = document.querySelector("storage-manager-panel").shadowRoot.querySelector("#sec-fill");
          const result = await window.axe.run(root, { resultTypes: ["violations"], rules: { "target-size": { enabled: true } } });
          return result.violations
            .filter((v) => v.impact === "serious" || v.impact === "critical")
            .map((v) => `${v.id} (${v.nodes.length}): ${v.nodes[0]?.target?.join(" ")}`);
        });
        assert.deepEqual(found, []);
        assert.deepEqual(errors, []);
      } finally {
        await close();
      }
    });
  }
});

describe("2.0: the overview", () => {
  test("without the Supervisor the disk is split into what Storage Manager measures", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      const legend = await panel.locator(".card.disk ul.disk-legend").textContent();
      for (const part of ["Database", "Local backups", "Other configuration", "Outside Home Assistant", "Free"]) {
        assert.match(legend, new RegExp(part));
      }
      assert.match(await panel.locator(".card.disk").textContent(), /Without the Supervisor/);
      await panel.locator(".card.disk ul.disk-legend button.linklike", { hasText: "Database" }).click();
      assert.equal(await panel.locator('nav.tabs [aria-current="page"]').textContent(), "Database");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("the forecast draws its range and says it in words", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      const card = panel.locator(".card.forecast");
      assert.match(await card.locator(".fc-legend").textContent(), /As today: full \d{4} to \d{4}/);
      assert.equal(await card.locator("svg.fc-chart polygon.band").count(), 1, "the range is a band");
      assert.match(await card.locator("svg.fc-chart").getAttribute("aria-label"), /As today: full \d{4} to/);
      assert.match(await card.textContent(), /from 7 days of samples/);
      // a gain under one percent of the free space draws no second line
      assert.equal(await card.locator("svg.fc-chart line.after").count(), 0);
      // a larger one does, with its own range
      await page.evaluate(() => {
        const host = document.querySelector("storage-manager-panel");
        const o = host._overview;
        host._state.setOverview({ ...o, data: { ...o.data, free_now: { ...o.data.free_now, files: 8 * 1024 ** 3, total: 8 * 1024 ** 3 + o.data.free_now.orphans }, forecast: { ...o.data.forecast, after: { freed: 8 * 1024 ** 3 + o.data.free_now.orphans, days_full_min: 2079.6, days_full_max: 4274.8 } } } });
      });
      assert.equal(await card.locator("svg.fc-chart line.after").count(), 1);
      assert.match(await card.locator(".fc-legend").textContent(), /After the cleanup: full \d{4} to/);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("without a forecast yet, the card says what it waits for", async () => {
    const { panel, errors, close } = await open("en", "desktop", "&unknown=1");
    try {
      const card = panel.locator(".card.forecast");
      assert.equal(await card.locator("svg").count(), 0);
      assert.match(await card.textContent(), /about 12 hours/);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("what can be freed is split by whether it comes back, and leads to Cleanup", async () => {
    const { page, panel, errors, close } = await open("en", "desktop", "&lowspace=1");
    try {
      const card = panel.locator("#reclaim");
      const parts = card.locator(".free-parts li");
      assert.match(await parts.nth(0).textContent(), /Can be brought back for 14 days\s*40 MB/);
      // the repack frees space in the database file, nothing is deleted
      assert.match(await parts.nth(1).textContent(), /Nothing is lost\s*80 MB\s*Empty space in the database file/);
      // without the targeted backup, deleted history does not come back
      const set = (patch) => page.evaluate((x) => {
        const host = document.querySelector("storage-manager-panel");
        const o = host._overview;
        host._state.setOverview({ ...o, recommendations: x.recommendations || o.recommendations, options: { ...o.options, ...x.options }, data: { ...o.data, ...x.data } });
      }, patch);
      await set({ options: { targeted_backup: false } });
      assert.match(await parts.nth(0).textContent(), /In the database, for good/);
      await card.locator("button.primary").click();
      assert.equal(await panel.locator('nav.tabs [aria-current="page"]').textContent(), "Cleanup");
      await tab(page, panel, "overview");
      // little space and nothing to clean: the way leads to the rules
      const none = { files: 0, backups: 0, orphans: 0, repack: 0, unused_attributes: 0, total: 0, unknown: [] };
      await set({ data: { reclaimable: none, free_now: none, retention_potential: null }, recommendations: [] });
      assert.match(await card.textContent(), /Nothing to free right now.*Rules show where shorter retention pays off/s);
      await card.locator("button.primary", { hasText: "See the rules" }).waitFor();
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("all good is said only when nothing needs a look", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      const card = panel.locator("#reclaim");
      await page.evaluate(() => {
        const host = document.querySelector("storage-manager-panel");
        const o = host._overview;
        const none = { files: 0, backups: 0, orphans: 0, repack: 0, unused_attributes: 0, total: 0, unknown: [] };
        host._state.setOverview({ ...o, recommendations: [], data: { ...o.data, disk: { ...o.data.disk, percent_used: 40 }, reclaimable: none, free_now: none, retention_potential: null } });
        host._state.setHealth({ backups: { status: "warning", checks: [] }, database: { status: "ok", checks: [] } });
      });
      assert.match(await card.textContent(), /Nothing to free right now/);
      await page.evaluate(() => {
        const host = document.querySelector("storage-manager-panel");
        host._state.setHealth({ ...host._health, backups: { status: "ok", checks: [] } });
      });
      assert.match(await card.textContent(), /All good, nothing to do right now/);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("the database card names its biggest consumer and leads to the notes", async () => {
    const { page, panel, errors, close } = await open("en", "desktop", "&checks=1");
    try {
      const card = panel.locator(".card.dbcard");
      await card.locator("button", { hasText: "biggest consumer" }).waitFor();
      assert.match(await card.textContent(), /Template\s+biggest consumer/);
      await card.locator("button.warn").click();
      assert.equal(await panel.locator('nav.tabs [aria-current="page"]').textContent(), "Database");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("2.0: Cleanup", () => {
  const patch = (page, fn) => page.evaluate(fn);

  test("steps are grouped by whether they come back; the sum follows the ticks; one preview for all", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await tab(page, panel, "cleanup");
      assert.match(await panel.locator(".cl-group.back h2").textContent(), /Can be brought back for 14 days/);
      assert.match(await panel.locator(".cl-group.good h2").textContent(), /Free at once, for good/);
      await bigFiles(page);
      const boxes = panel.locator(".cl-group input[type=checkbox]");
      assert.equal(await boxes.count(), 3);
      // everything that can go is ticked, except the statistics of deleted entities: moving may keep them
      const ticked = await boxes.evaluateAll((els) => els.map((e) => e.checked));
      assert.deepEqual(ticked, [true, true, false], "what goes for good stands first");
      const stats = panel.locator(".cl-group li", { hasText: "Statistics of deleted entities" });
      assert.equal(await stats.locator("button", { hasText: "Move a statistic" }).count(), 1, "they lead to the statistics check");
      await stats.locator("label").click();
      const total = panel.locator(".cl-summary .cl-big .to b");
      const group = panel.locator(".cl-group.good .cl-head .num");
      const all = await total.textContent();
      assert.equal(await group.count(), 1, "the group says what its ticks free");
      assert.match(await panel.locator(".cl-summary").textContent(), /free today.*free afterwards.*Plus .* in the database, once its file is made smaller/s);
      await panel.locator("label", { hasText: "Caches and old logs" }).click();
      assert.notEqual(await total.textContent(), all, "the sum follows");
      assert.equal(await group.count(), 0);
      // nothing from the disk: the sum is in the database, and it says when the disk gains
      assert.match(await panel.locator(".cl-summary").textContent(), /free in the database\s*The disk/);
      await panel.locator(".cl-summary button.primary").click();
      await panel.locator("sm-dialog").first().waitFor();
      const call = await page.evaluate(() => window.__calls.filter((c) => c.type.endsWith("/preview")).pop());
      assert.deepEqual([...call.targets].sort(), ["orphans", "statistics"]);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("attributes no entry uses are a group of their own: no history, no backup, no Undo", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await patch(page, () => {
        const host = document.querySelector("storage-manager-panel");
        const o = host._overview;
        const r = { id: "unused_attributes", bytes: 1006 * 1024 ** 2, count: 812345, action: "clean", targets: ["unused_attributes"] };
        host._state.setOverview({ ...o, recommendations: [r, ...o.recommendations] });
        const ws = host._ws.bind(host);
        host._ws = async (type, msg) => {
          const res = await ws(type, msg);
          if (type !== "preview" || !msg.targets.includes("unused_attributes")) return res;
          const only = msg.targets.length === 1;
          return {
            ...res,
            unused_attributes: { bytes: r.bytes, rows: r.count },
            safety: only ? { ...res.safety, backup: { action: "not_needed" } } : res.safety,
          };
        };
      });
      // the overview promises no way back when only leftovers are in the database
      await patch(page, () => {
        const host = document.querySelector("storage-manager-panel");
        const o = host._overview;
        const free_now = { backups: 0, files: 5e6, orphans: 0, repack: 0, unused_attributes: 1006 * 1024 ** 2, total: 5e6 + 1006 * 1024 ** 2 };
        host._state.setOverview({ ...o, data: { ...o.data, free_now } });
      });
      const band = await panel.locator("#reclaim").textContent();
      assert.match(band, /Nothing is lost\s*1,006 MB\s*Leftover attributes/);
      assert.doesNotMatch(band, /brought back/);
      await tab(page, panel, "cleanup");
      const group = panel.locator(".cl-group.left");
      assert.match(await group.locator("h2").textContent(), /Leftovers in the database/);
      assert.match(await group.textContent(), /812,345 attribute rows .*does not delete them by itself/s);
      assert.equal(await group.locator("input[type=checkbox]").isChecked(), true, "nothing is lost: ticked");
      const summary = panel.locator(".cl-summary");
      assert.match(await group.textContent(), /1,006 MB[\s\S]*No history affected/);
      assert.match(await summary.textContent(), /Plus 1.0\d GB in the database, once its file is made smaller/);

      // with history: that comes back, the leftovers are listed apart
      await summary.locator("button.primary").click();
      await panel.locator(".dialog").waitFor();
      let dialog = await panel.locator(".dialog").textContent();
      assert.match(dialog, /Deleted for good[\s\S]*Leftover attributes, no history affected: 812,345[\s\S]*Undo for 14 days/);
      assert.doesNotMatch(dialog, /No backup needed/);
      await page.keyboard.press("Escape");
      await panel.locator(".dialog").waitFor({ state: "detached" });

      // alone: no backup, and the reason is theirs, not the nightly purge's
      for (const label of ["History of deleted entities", "Caches and old logs"]) {
        await panel.locator(".cl-group label", { hasText: label }).click();
      }
      await summary.locator("button.primary").click();
      await panel.locator(".dialog").waitFor();
      dialog = await panel.locator(".dialog").textContent();
      assert.match(dialog, /no history hangs on the leftover attributes/);
      assert.doesNotMatch(dialog, /every night anyway/);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("a damaged database locks its steps and the backups; files can still go", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await tab(page, panel, "cleanup");
      await patch(page, () => {
        const host = document.querySelector("storage-manager-panel");
        const o = host._overview;
        host._state.setOverview({ ...o, data: { ...o.data, database: { ...o.data.database, integrity: { ...o.data.database.integrity, result: "corrupt" } } } });
      });
      assert.match(await panel.locator(".banner.error").textContent(), /The database has errors/);
      assert.equal(await panel.locator(".cl-group.back input[type=checkbox]:disabled").count(), 2);
      assert.equal(await panel.locator(".cl-group.good input[type=checkbox]:checked").count(), 1);
      assert.match(await panel.locator(".cl-group.back").textContent(), /Locked until the database is repaired/);
      assert.equal(await panel.locator(".cl-summary button.primary").count(), 0, "the repair is the main action");
      assert.equal((await panel.locator(".banner.error button.primary").textContent()).trim(), "To the repair");
      await panel.locator(".cl-summary button.btn").click();
      const call = await page.evaluate(() => window.__calls.filter((c) => c.type.endsWith("/preview")).pop());
      assert.deepEqual(call.targets, ["files"]);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("without the targeted backup, nothing promises that history comes back", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await patch(page, () => {
        const host = document.querySelector("storage-manager-panel");
        const o = host._overview;
        host._state.setOverview({ ...o, options: { ...o.options, targeted_backup: false } });
      });
      assert.doesNotMatch(await panel.locator("#reclaim").textContent(), /brought back/);
      await tab(page, panel, "cleanup");
      assert.equal((await panel.locator(".cl-group.back h2").textContent()).trim(), "In the database, for good");
      assert.match(await panel.locator(".cl-safety").textContent(), /full backup/);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("on a phone the sum and the button stay in reach", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      await tab(page, panel, "cleanup");
      const bar = panel.locator(".cl-bar-fixed");
      assert.match(await bar.textContent(), /Selected: /);
      await noOverflow(page, "cleanup");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("2.0: Rules", () => {
  test("everything set is listed, also from the recorder configuration", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await tab(page, panel, "rules");
      const card = panel.locator("#sec-keep");
      await card.locator(".keep-kinds .chip", { hasText: "Set 6" }).click();
      const rows = (await card.locator("ul.keep-list > li").allTextContents()).map((x) => x.replace(/\s+/g, " ").trim());
      assert.equal(rows.length, 6);
      const has = (re) => assert.ok(rows.some((x) => re.test(x)), `${re} in ${rows.join(" | ")}`);
      has(/^Noisy Power ?Entity ?Last hour only/);
      has(/^Wifi RSSI Kitchen/);
      has(/^media_player ?Domain · Recorder settings ?matches nothing any more/);
      has(/^sensor\.\*_rssi\* ?Pattern · Recorder settings/);
      has(/^call_service ?Event · Recorder settings/);
      // what the recorder settings exclude leads there
      await card.locator("button.keep-row", { hasText: "call_service" }).click();
      await panel.locator("#sec-settings-body").waitFor();
      // the ladder leads back to the list
      await card.locator(".keep-kinds .chip", { hasText: "Rooms" }).click();
      await panel.locator(".ladder button.name", { hasText: "Entities: 1" }).first().click();
      await until(() => card.locator('.chip[aria-pressed="true"]').textContent().then((x) => x.trim()), "Set 6", "the list of what is set");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("recorder settings: save only shows with a change, a list opens to add; every setting passes axe", async () => {
    for (const query of ["&unlocked=1", "&unlocked=1&theme=dark", "&theme=dark"]) {
      const { page, panel, errors, close } = await open("en", "phone", query);
      try {
        await tab(page, panel, "rules");
        const toggles = panel.locator(".all-settings > section.setting .fold-toggle");
        for (let i = 0; i < (await toggles.count()); i++) await toggles.nth(i).click();
        await noOverflow(page, "every setting open");
        assert.deepEqual(await axe(page, ".all-settings"), [], `axe on the settings ${query}`);
        assert.deepEqual(await axe(page, "#sec-inbox"), [], `axe on the recommendations ${query}`);
        assert.deepEqual(await axe(page, ".card.ladder"), [], `axe on the ladder ${query}`);
        const body = panel.locator("#sec-settings-body");
        const save = body.locator("button.settings-save");
        assert.equal(await save.count(), 0, "nothing changed, nothing to save");
        const list = body.locator('.set-list[data-list="domains"]');
        await list.locator("button", { hasText: "New" }).click();
        const input = list.locator("input");
        await until(() => input.evaluate((e) => e.getRootNode().activeElement === e), true, "the field is ready to type");
        await input.fill("sun");
        await input.press("Enter");
        assert.match(await list.locator(".chips").textContent(), /media_player.*sun/s);
        await save.waitFor();
        await list.locator(".tagx").last().click();
        await until(() => save.count(), 0, "back as it was");
        if (query.includes("unlocked")) {
          // typed and not left yet: the button is there already
          await body.locator('input[name="purge_keep_days"]').pressSequentially("12");
          await save.waitFor();
        } else {
          assert.match(await body.textContent(), /Retention\s*set in your configuration\.yaml\s*10 days/);
          assert.equal(await body.locator('input[name="purge_keep_days"]').count(), 0);
        }
        assert.deepEqual(errors, []);
      } finally {
        await close();
      }
    }
  });

  test("why an entity keeps what it keeps", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await tab(page, panel, "rules");
      const card = panel.locator("#sec-keep");
      await card.locator("input[type=search]").fill("sensor.noisy_power");
      // found in another group: its number says so
      assert.match(await card.textContent(), /Nothing found here\. The numbers above show where there are matches/);
      await card.locator(".chip", { hasText: "Entities 1" }).click();
      await card.locator("button.keep-row", { hasText: "Noisy Power" }).click();
      const field = card.locator(".keep-edit");
      const txt = await field.textContent();
      assert.match(txt, /This entity's own time/);
      assert.match(txt, /first set automatically, to suit its kind of sensor/);
      assert.match(txt, /Overridden: rule of the integration \(3 days\)/);
      assert.match(txt, /Lower limit: 7 days, because the history is read \(dashboards: 1\)/);
      // what the repair issue asks for: the standard, also against the rule that reaches it
      await field.locator(".chip", { hasText: "Standard: 10 days" }).click();
      await field.locator(".keep-go:not([disabled])").click();
      const kept = () => page.evaluate(() => window.__calls.filter((c) => c.type.endsWith("/apply_preview")).map((c) => c.retention));
      assert.deepEqual((await kept())[0], { "sensor.noisy_power": "standard" });
      await panel.locator(".dialog .actions .btn").first().click();
      await field.locator(".linklike", { hasText: "All about this entity" }).click();
      await panel.locator("sm-detail-sheet .keep-edit").waitFor();
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("the preview of an own time names what the rule kept so far", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await tab(page, panel, "rules");
      await page.evaluate(() => {
        const el = document.querySelector("storage-manager-panel");
        const rows = el._entities.rows.map((r) => (r.entity_id === "sensor.hallway_lux"
          ? { ...r, group: { tier: "400", rule: "area:hallway", protected: false, unknown: false }, rule: "area:hallway" } : r));
        el._state.setEntities({ ...el._entities, rows, group_rules: { "area:hallway": "400" } });
      });
      const card = panel.locator("#sec-keep");
      await card.locator(".chip", { hasText: "Entities" }).click();
      await card.locator("input[type=search]").fill("hallway");
      const row = card.locator("button.keep-row", { hasText: "Hallway Lux" });
      assert.match(await row.textContent(), /400 days/);
      await row.click();
      const field = card.locator(".keep-edit");
      assert.equal(await field.locator("input[type=number]").inputValue(), "400");
      assert.match(await field.textContent(), /From the room Hallway/);
      // 90 is longer than the standard, but less than now: the preview comes first
      await field.locator("input[type=number]").fill("90");
      await field.locator(".keep-go", { hasText: "Continue to the preview" }).click();
      const dialog = panel.locator(".dialog");
      await dialog.waitFor();
      assert.match(await dialog.textContent(), /As the room: 400 days → 90 days/);
      assert.equal(await page.evaluate(() => window.__calls.filter((c) => c.type.endsWith("/apply")).length), 0);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("the settings are one folded list that says how each is set", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await tab(page, panel, "rules");
      assert.equal(await panel.locator("#sec-kinds-body").count(), 0, "kinds folded");
      assert.equal(await panel.locator("#sec-include-body").count(), 0, "include folded");
      const list = panel.locator(".all-settings");
      assert.equal(await list.locator("section.setting > div").count(), 0, "nothing open at first");
      const lines = (await list.locator(".fold-toggle .txt").allTextContents()).map((x) => x.replace(/\s+/g, " ").trim());
      assert.equal(lines.length, 6);
      assert.equal(lines[0], "Recorder settings 2 exclusions match nothing any more");
      assert.match(lines[1], /Types: 15, all by the standard/);
      await list.locator(".fold-toggle", { hasText: "Recommendations by kind" }).click();
      const kinds = panel.locator("#sec-kinds-body");
      await kinds.waitFor();
      // a kind nobody has waits folded; those with something to save come first
      assert.equal(await kinds.locator(".kind-rule:visible").count(), 5);
      assert.match(await kinds.locator(".kind-rule").first().textContent(), /saves/);
      await kinds.locator("summary", { hasText: "4 kinds you do not have" }).click();
      assert.equal(await kinds.locator(".kind-rule:visible").count(), 9);
      // the recommendations: three, then all; what each keeps now stands before what it would keep
      const tips = panel.locator("#sec-inbox .rec.tip");
      assert.equal(await tips.count(), 3);
      assert.match((await tips.nth(1).locator(".tip-change").textContent()).trim(), /^10 days → 1 day$/);
      await panel.locator("#sec-inbox .inbox-more").click();
      assert.equal(await tips.count(), 6);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("2.0: Backups", () => {
  test("the page says whether the backups protect, and lists every backup with its plan", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await tab(page, panel, "backups");
      const head = panel.locator(".bk-protect");
      assert.match(await head.getAttribute("class"), /\bwarning\b/);
      assert.match(await head.locator("h2").textContent(), /Please have a look/);
      assert.match(await head.textContent(), /2 notes; the most important/);
      assert.match(await panel.locator(".plan-thin").textContent(), /Off: Storage Manager deletes no local copies/);
      // one question after the other: protected? the plan? which ones? how much room?
      const cards = await panel.locator("section.card").evaluateAll((els) => els.map((e) => e.className.match(/bk-\w+/)?.[0]));
      assert.deepEqual(cards, ["bk-protect", "bk-plan", "bk-timeline", "bk-list", "bk-space"]);
      assert.equal(await panel.locator(".bk-list li").count(), 2);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("with nothing wrong the green checks fold away, so the plan is in sight", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await tab(page, panel, "backups");
      const set = (statuses) => page.evaluate((statuses) => {
        const host = document.querySelector("storage-manager-panel");
        const checks = Object.entries(statuses).map(([key, status]) => ({ key, status, values: {} }));
        host._state.setHealth({ ...host._health, backups: { status: "ok", checks } });
      }, statuses);
      const rows = panel.locator(".bk-protect .check");
      await set({ schedule: "ok", agents: "ok", restore_test: "info" });
      assert.equal(await rows.count(), 1);
      assert.match(await rows.textContent(), /Restore test/);
      await set({ schedule: "ok", agents: "ok" });
      assert.equal(await rows.count(), 0);
      await panel.locator(".bk-protect .checks-more").click();
      assert.equal(await rows.count(), 2);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("a tool that makes the backups is named, and a warning can be hidden and shown again", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await tab(page, panel, "backups");
      await page.evaluate(() => {
        const host = document.querySelector("storage-manager-panel");
        const date = new Date().toISOString();
        const checks = [
          { key: "schedule", status: "ok", values: { recurrence: "never", tool: "google_drive_backup", date } },
          { key: "newest", status: "ok", values: { date, hours: 1 } },
          { key: "last_attempt", status: "warning", values: { tool: "google_drive_backup", date } },
          { key: "offsite", status: "warning", values: {} },
          { key: "encryption", status: "warning", values: { agents: ["hassio.nas"] } },
        ];
        const hidden = new Set();
        const health = () => {
          const list = checks.map((c) => (hidden.has(c.key) ? { ...c, hidden: true } : { ...c }));
          return { ...host._health, backups: { status: list.some((c) => c.status === "warning" && !c.hidden) ? "warning" : "ok", checks: list } };
        };
        window.__fix = () => {
          checks[2].status = "ok";
          host._state.setHealth(health());
        };
        host._state.setHealth(health());
        const ws = host._ws.bind(host);
        host._ws = async (type, msg) => {
          if (type === "health") return health();
          if (type !== "hide_check") return ws(type, msg);
          hidden[msg.hidden ? "add" : "delete"](msg.key);
          return health();
        };
      });
      const card = panel.locator(".bk-protect");
      assert.match(await card.textContent(), /3 notes/);
      const row = (name) => card.locator(".check", { hasText: name });
      assert.match(await row("Last automatic attempt").textContent(), /Google Drive Backup reports a problem/);
      assert.equal(await row("Last automatic attempt").locator(".hide-check").count(), 0, "a failure stays");
      await card.locator(".checks-more").first().click();
      assert.match(await row("Automatic backups").textContent(), /Made by Google Drive Backup, last on /);

      for (const name of ["Copy off this device", "Encryption of off-device copies"]) {
        await row(name).locator(".hide-check").click();
        await row(name).waitFor({ state: "detached" });
      }
      assert.match(await card.textContent(), /1 note,/);
      assert.match(await card.locator(".checks-hidden").textContent(), /2 hidden notes/);
      await page.evaluate(() => window.__fix());
      await page.waitForTimeout(50);
      // hidden warnings are no protection: neither here nor in the line on every page
      assert.match(await card.getAttribute("class"), /\bquiet\b/);
      assert.match(await card.locator(".bk-head").textContent(), /No open notes\s+Hidden by you: 2\. Whether the backups protect you depends on them/);
      assert.doesNotMatch(await card.textContent(), /protected/);
      assert.match(await panel.locator(".statusline").textContent(), /Backups: 2 notes hidden/);
      assert.equal(await panel.locator(".statusline .dot.hidden").count(), 1);

      await card.locator(".checks-hidden").click();
      const back = row("Copy off this device").locator("button", { hasText: "Show again" });
      assert.equal(await back.getAttribute("aria-label"), "Show again: Copy off this device");
      await back.click();
      await card.locator(".check.warning", { hasText: "Copy off this device" }).waitFor();
      assert.match(await card.locator(".checks-hidden").textContent(), /1 hidden note$/);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  // Home Assistant's backup page as the panel sees it, with its encryption key
  const backupPage = (page, { warn, configured = true, recurrence = "never", used = ["hassio.local"], database = true, away = [], fail = null }) =>
    page.evaluate(({ warn, configured, recurrence, used, database, away, fail }) => {
      window.__backup = {
        fail,
        agents: [{ agent_id: "hassio.local", name: "local" }, ...away],
        config: {
          automatic_backups_configured: configured,
          schedule: { recurrence, days: [], time: null },
          create_backup: { agent_ids: used, include_database: database, password: "SECRET-KEY" },
        },
      };
      const host = document.querySelector("storage-manager-panel");
      const ws = host._ws.bind(host);
      host._ws = async (type, msg) => {
        if (type !== "health") return ws(type, msg);
        const c = window.__backup.config;
        const bad = { schedule: c.schedule.recurrence === "never", offsite: true, database_included: !c.create_backup.include_database };
        const checks = Object.entries(bad).map(([key, on]) => ({ key, status: on && warn.includes(key) ? "warning" : "ok", values: { date: new Date().toISOString() } }));
        return { ...host._health, backups: { status: "warning", checks } };
      };
      return host._loadHealth(true);
    }, { warn, configured, recurrence, used, database, away, fail });
  const updates = (page) => page.evaluate(() => window.__calls.filter((c) => c.type === "backup/config/update"));

  test("Auto Backup: the reason of a failure, and a note when both delete backups", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      await tab(page, panel, "backups");
      await page.evaluate(() => {
        const host = document.querySelector("storage-manager-panel");
        const date = new Date().toISOString();
        const checks = [
          { key: "schedule", status: "ok", values: { recurrence: "never", regular: true, tool: "auto_backup", date } },
          { key: "last_attempt", status: "warning", values: { tool: "auto_backup", failed: true, date, error: "No space left" } },
          { key: "cleaners", status: "warning", values: { tool: "auto_backup", count: 7 } },
        ];
        const health = () => ({ ...host._health, backups: { status: "warning", checks } });
        const ws = host._ws.bind(host);
        host._ws = async (type, msg) => (type === "health" ? health() : ws(type, msg));
        return host._loadHealth(true);
      });
      const card = panel.locator(".bk-protect");
      const row = (name) => card.locator(".check", { hasText: name });
      assert.match(await row("Last automatic attempt").textContent(), /Auto Backup failed on .+: No space left/);
      assert.match(await row("Two tools delete backups").textContent(), /Auto Backup deletes backups on their expiry date \(number: 7\)/);
      assert.equal(await row("Two tools delete backups").locator(".hide-check").count(), 1);
      await card.locator(".checks-more").first().click();
      assert.match(await row("Automatic backups").textContent(), /Made by Auto Backup, last on /);
      await row("Two tools delete backups").locator("button.btn", { hasText: "Look at the thinning" }).click();
      assert.match(await panel.locator(".dialog").textContent(), /Thin out local copies/);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("small backups in between: switched on with a first one, changed, failed, switched off", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    const sent = () => page.evaluate(() => window.__calls.filter((c) => c.type.includes("small_backups_")).map(({ request_id, ...c }) => c));
    try {
      await tab(page, panel, "backups");
      const card = panel.locator(".plan-small");
      const dialog = panel.locator(".dialog");
      await card.locator("button", { hasText: "Switch on" }).click();
      assert.match(await dialog.textContent(), /back about 2 days[\s\S]*shows after the first[\s\S]*deleted for good, without asking/);
      await dialog.locator("select").first().selectOption("2");
      assert.match(await dialog.textContent(), /back about 24 hours/);
      if (process.env.SHOT) await page.screenshot({ path: `${process.env.SHOT}-1.png` });
      // no place: nothing to confirm
      const here = dialog.locator("fieldset input").first();
      await here.uncheck();
      assert.equal(await dialog.locator("button.primary").isDisabled(), true);
      await here.check();
      await dialog.locator("button.primary").click();
      await panel.locator(".toast", { hasText: /Small backup done: 23\.8 MB/ }).waitFor();
      assert.deepEqual(await sent(), [
        { type: "storage_manager/small_backups_set", on: true, every: 2, keep: 12, database: false, agents: ["hassio.local"], addons: [] },
        { type: "storage_manager/small_backups_run" },
      ]);
      assert.match(await card.textContent(), /A small one every 2 hours[\s\S]*without history[\s\S]*the last 12[\s\S]*Last on/);

      assert.match(await panel.locator(".bk-plan .reach").textContent(), /Configuration: 24 hours, one every 2 hours/);
      await page.evaluate(() => (window.__smallFail = "failed"));
      await card.locator("button", { hasText: "Change" }).click();
      await dialog.locator("button", { hasText: "Make one now" }).click();
      await card.locator(".warn-text", { hasText: "Failed: disk on fire" }).waitFor();
      if (process.env.SHOT) await card.screenshot({ path: `${process.env.SHOT}-2.png` });

      // fewer than there are: how many go
      await page.evaluate(() => {
        const host = document.querySelector("storage-manager-panel");
        const { data } = host._overview;
        host._state.setOverview({ ...host._overview, data: { ...data, backups: { ...data.backups, small: { "hassio.local": 12 } } } });
      });
      await card.locator("button", { hasText: "Change" }).click();
      await dialog.locator("select").nth(1).selectOption("4");
      assert.match(await dialog.textContent(), /existing small backups at this location are deleted for good: 9 \(Local\)[\s\S]*deleted for good, without asking/);
      await page.keyboard.press("Escape");
      // one location only: nothing to choose
      await page.evaluate(() => (window.__small.places = window.__small.places.slice(0, 1)));
      await card.locator("button", { hasText: "Change" }).click();
      await dialog.waitFor();
      assert.equal(await dialog.locator("fieldset").count(), 0);
      await page.keyboard.press("Escape");

      // the size of one is known now
      await card.locator("button", { hasText: "Change" }).click();
      assert.match(await dialog.textContent(), /Together about 286 MB/);
      await dialog.locator(".setup-daily input").check();
      assert.match(await dialog.textContent(), /shows after the first/, "one with the database is larger");
      await dialog.locator("button", { hasText: "Switch off" }).click();
      assert.match(await dialog.textContent(), /The existing ones stay/);
      await dialog.locator("button.primary").click();
      await card.locator("button", { hasText: "Switch on" }).waitFor();
      assert.deepEqual((await sent()).at(-1), { type: "storage_manager/small_backups_set", on: false });

      // its check names the reason and offers another try
      await page.evaluate(() => {
        const host = document.querySelector("storage-manager-panel");
        const checks = [{ key: "small", status: "warning", values: { reason: "location", detail: "hassio.nas", date: null } }];
        host._state.setHealth({ ...host._health, backups: { status: "warning", checks } });
      });
      const row = panel.locator(".bk-protect .check", { hasText: "Small backups in between" });
      assert.match(await row.textContent(), /not stored everywhere[\s\S]*Nothing was deleted there/);
      assert.equal(await row.locator("button", { hasText: "Make one now" }).count(), 1);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("small backups with apps, and a database that is an app or stored elsewhere", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      const setup = (small, daily) => page.evaluate(({ small, daily }) => {
        const host = document.querySelector("storage-manager-panel");
        const items = [["core_mariadb", "MariaDB"], ["core_mosquitto", "Mosquitto broker"], ["x_grafana", "Grafana"]].map(([slug, name]) => ({ slug, name, total: 1 }));
        window.__fixtures.overview.data.addons = { ...host._overview.data.addons, items, leftovers: [] };
        host._state.setOverview({ ...host._overview, data: { ...host._overview.data, addons: window.__fixtures.overview.data.addons } });
        window.__small = { ...host._small, ...small };
        host.hass = { ...host.hass, config: { ...host.hass.config, components: ["hassio"] } };
        window.__backup = {
          agents: [{ agent_id: "hassio.local", name: "local" }],
          config: { automatic_backups_configured: true, schedule: { recurrence: "daily" }, retention: { copies: 7, days: null }, agents: {},
            create_backup: { agent_ids: ["hassio.local"], include_database: true, include_all_addons: false, include_addons: null, ...daily } },
        };
        return Promise.all([host._loadSmall(), host._loadRetention()]);
      }, { small, daily });
      await tab(page, panel, "backups");
      await setup({ database_addon: "core_mariadb" }, {});
      const plan = panel.locator(".bk-plan");
      const row = panel.locator(".plan-small");
      const dialog = panel.locator(".dialog");
      // the history is in an app that the daily backup leaves out
      assert.match(await plan.textContent(), /Configuration: 7 days[\s\S]*without the database[\s\S]*Not in it: the media folder, the “share” folder\.[\s\S]*Not in it: apps \(2\)/);
      await setup({}, { include_addons: ["core_mariadb"] });
      assert.match(await plan.textContent(), /Configuration and history: 7 days[\s\S]*Not in it: apps \(2\)/);
      await setup({}, { include_all_addons: true, include_folders: ["media", "share"] });
      assert.match(await plan.textContent(), /Configuration, history and all apps: 7 days/);
      assert.doesNotMatch(await plan.textContent(), /Not in it/);

      await row.locator("button").click();
      await dialog.locator("summary").click();
      const names = await dialog.locator(".small-apps label").allInnerTexts();
      assert.deepEqual(names.map((n) => n.trim()), ["Grafana", "Mosquitto broker"], "the database has a choice of its own");
      await dialog.locator("label", { hasText: "Mosquitto" }).click();
      assert.match(await dialog.locator("summary").textContent(), /1 chosen/);
      if (process.env.SHOT) await page.screenshot({ path: `${process.env.SHOT}-1.png` });
      await dialog.locator("button.primary").click();
      await row.locator("text=Configuration. Apps: Mosquitto broker.").waitFor();
      assert.deepEqual(await page.evaluate(() => window.__calls.find((c) => c.type.endsWith("small_backups_set")).addons), ["core_mosquitto"]);

      await setup({ error: "apps", detail: "core_mosquitto" }, {});
      assert.match(await row.locator(".warn-text").textContent(), /without: Mosquitto broker\. So no older backups were deleted/);

      await setup({ error: null, database_possible: false, database_addon: null }, { include_all_addons: true });
      assert.match(await plan.textContent(), /Configuration and all apps[\s\S]*stored outside Home Assistant/);
      await row.locator("button").click();
      assert.match(await dialog.textContent(), /No backup here holds it/);
      assert.equal(await dialog.locator(".setup-daily").count(), 0, "nothing is offered that does not work");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("the daily backup in the plan: how far back, and its own number per location", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      await tab(page, panel, "backups");
      const plan = panel.locator(".bk-plan");
      const daily = plan.locator(".plan-daily");
      const dialog = panel.locator(".dialog");
      const load = (used, change = {}) => page.evaluate(({ used, change }) => {
        window.__backup = {
          agents: [{ agent_id: "hassio.local", name: "local" }, { agent_id: "webdav.01ABC", name: "cloud.example" }],
          config: {
            automatic_backups_configured: true, schedule: { recurrence: "daily" },
            create_backup: { agent_ids: used, include_database: true, password: "SECRET-KEY" },
            retention: { copies: 7, days: null }, agents: { "webdav.01ABC": { protected: true, retention: null } }, ...change,
          },
          list: Array.from({ length: 12 }, (_, i) => ({ date: new Date(Date.now() - i * 864e5).toISOString(), with_automatic_settings: i !== 5, agents: i === 6 ? { "hassio.local": {} } : { "webdav.01ABC": {}, "hassio.local": {} } })),
        };
        return document.querySelector("storage-manager-panel")._loadRetention();
      }, { used, change });
      const updates = () => page.evaluate(() => window.__calls.filter((c) => c.type === "backup/config/update").map(({ type, request_id, ...c }) => c));
      // not readable, not set up, off
      assert.match(await daily.textContent(), /could not be read/);
      await load(["hassio.local"], { automatic_backups_configured: false });
      assert.match(await plan.textContent(), /No backup is made by itself yet/);
      await load(["hassio.local"], { schedule: { recurrence: "never" } });
      await daily.locator("button", { hasText: "Switch on" }).click();
      assert.match(await dialog.textContent(), /every night/);
      await page.keyboard.press("Escape");

      // one location: the common rule is its rule
      await load(["hassio.local"], { retention: { copies: null, days: null } });
      assert.match(await plan.locator(".reach").textContent(), /Configuration and history: one every day, none is deleted/);
      const change = async (place) => {
        await daily.locator("button").click();
        await dialog.locator(".places li", { hasText: place }).locator("button").click();
      };
      await change("Local");
      assert.doesNotMatch(await dialog.textContent(), /Like the others/);
      await dialog.locator("label", { hasText: "A number of its own" }).click();
      await dialog.locator("input[type=number]").fill("5");
      await dialog.locator("button.primary").click();
      await daily.locator("text=the last 5").waitFor();
      assert.deepEqual((await updates()).at(-1), { retention: { copies: 5, days: null } });

      await load(["hassio.local", "webdav.01ABC"]);
      assert.match(await daily.textContent(), /Local: the last 7 · Webdav \(cloud\.example\): the last 7/);
      await change("cloud.example");
      assert.match(await dialog.textContent(), /Like the others: the last 7[\s\S]*deletes automatic backups beyond that for good, without asking/);
      await dialog.locator("label", { hasText: "A number of its own" }).click();
      const number = dialog.locator("input[type=number]");
      // typed digit by digit: the focus stays in the field
      await number.fill("");
      await number.focus();
      await page.keyboard.type("12", { delay: 60 });
      assert.equal(await number.inputValue(), "12");
      // how many go: only automatic ones at this location count
      await number.fill("3");
      await dialog.locator("text=After the next backup, 8 go at this location").waitFor();
      await number.fill("10");
      await dialog.locator("text=After the next backup, 1 goes at this location").waitFor();
      for (const [value, off] of [["0", true], ["", true], ["2.5", true], ["14", false]]) {
        await number.fill(value);
        assert.equal(await dialog.locator("button.primary").isDisabled(), off, `"${value}"`);
      }
      await dialog.locator("button.primary").click();
      await daily.locator("text=the last 14").waitFor();
      // the location that keeps the most decides
      assert.match(await plan.locator(".reach").textContent(), /Configuration and history: 14 days, one every day/);
      await change("cloud.example");
      await dialog.locator("label", { hasText: "Keep all" }).click();
      assert.doesNotMatch(await dialog.textContent(), /without asking/);
      await dialog.locator("button.primary").click();
      await daily.locator("text=(cloud.example): all").waitFor();
      await change("cloud.example");
      await dialog.locator("label", { hasText: "Like the others" }).click();
      await dialog.locator("button.primary").click();
      await daily.locator("text=(cloud.example): the last 7").waitFor();
      const id = "webdav.01ABC";
      assert.deepEqual((await updates()).slice(-3), [
        { agents: { [id]: { retention: { copies: 14, days: null } } } },
        { agents: { [id]: { retention: { copies: null, days: null } } } },
        { agents: { [id]: { retention: null } } },
      ]);

      // somebody else makes them: named, and nothing to switch on
      await load(["hassio.local"], { schedule: { recurrence: "never" } });
      await page.evaluate(() => {
        const host = document.querySelector("storage-manager-panel");
        const checks = [{ key: "schedule", status: "ok", values: { tool: "auto_backup", date: new Date().toISOString() } }];
        host._state.setHealth({ ...host._health, backups: { status: "ok", checks } });
      });
      assert.match(await daily.textContent(), /By another tool[\s\S]*Auto Backup/);
      assert.equal(await daily.locator("button").count(), 0);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("thinning is switched on after a preview of what goes, and off again", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    const sent = () => page.evaluate(() => window.__calls.filter((c) => c.type === "storage_manager/thinning_set").map(({ request_id, type, ...c }) => c));
    try {
      await tab(page, panel, "backups");
      const row = panel.locator(".plan-thin");
      const dialog = panel.locator(".dialog");
      const yes = dialog.locator("button.primary");
      // no yes before the preview is there
      await page.evaluate(() => { window.__thinHold = new Promise((done) => (window.__thinGo = done)); });
      await row.locator("button").click();
      assert.equal(await yes.isDisabled(), true);
      await page.evaluate(() => { window.__thinGo(); window.__thinHold = null; });
      await dialog.locator("text=Local backups: 2").waitFor();
      assert.equal(await yes.isDisabled(), true, "it goes for good: a tick first");
      await dialog.locator(".copy-yes input").check();
      assert.equal(await yes.isDisabled(), false);
      const days = dialog.locator("input[type=number]").first();
      await days.fill("");
      assert.equal(await yes.isDisabled(), true);
      assert.match(await dialog.textContent(), /whole numbers/);
      await days.fill("2");
      await dialog.locator("text=Local backups: 7").waitFor();
      assert.equal(await yes.isDisabled(), true, "other numbers need their own tick");
      assert.match(await dialog.textContent(), /Backup 5[\s\S]*Backup 7/);
      assert.doesNotMatch(await dialog.textContent(), /nowhere else/);
      assert.match(await dialog.textContent(), /for good tonight[\s\S]*Then every night, without asking again/);
      const offsite = dialog.locator(".setup-daily:not(.copy-yes) input");
      await offsite.uncheck();
      await dialog.locator("text=2 of them are stored nowhere else").waitFor();
      if (process.env.SHOT) await page.screenshot({ path: `${process.env.SHOT}-1.png` });
      await offsite.check();
      await dialog.locator("text=nowhere else").waitFor({ state: "detached" });
      await dialog.locator(".copy-yes input").check();
      assert.deepEqual(await axe(page, ".dialog"), [], "axe on the dialog");
      await yes.click();
      await row.locator("text=Keeps local copies: 2 daily, 4 weekly, 6 monthly").waitFor();
      await row.locator("button", { hasText: "Change" }).click();
      await dialog.getByRole("switch").uncheck();
      assert.equal(await dialog.locator(".copy-yes").count(), 0, "switching off deletes nothing");
      await yes.click();
      await row.locator("text=Off: Storage Manager deletes no local copies").waitFor();
      assert.deepEqual(await sent(), [{ on: true, keep_daily: 2, keep_weekly: 4, keep_monthly: 6, require_offsite: true }, { on: false }]);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("what went on its own is in the activity", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      const label = (entry) => page.evaluate((e) => document.querySelector("storage-manager-panel")._historyLabel(e), entry);
      assert.equal(await label({ action: "small_backups", details: { count: 3 } }), "Old small backups deleted: 3");
      assert.equal(await label({ action: "backup_series", details: { count: 1, series: "daily" } }), "Old backups of the series “daily” deleted: 1");
      assert.equal(await label({ action: "retention_hourly", details: { count: 5, entities: 2 } }), "Hourly run: last hour only");
      assert.equal(await label({ action: "standard_run", details: { entities: 40 } }), "Daily run: retention by the standard");
      assert.equal(await label({ action: "statistics_age_run", details: { rows: 24 } }), "Nightly run: long-term statistics by age");
      assert.equal(await label({ action: "statistics_off_run", details: { statistics: ["sensor.a"] } }), "Daily run: leftovers of switched-off statistics");
      // the runs by the clock are in the activity, but not the latest: they would hide
      // what a person did, the hourly one all day
      await page.evaluate(() => {
        const o = window.__fixtures.overview;
        o.history = [
          { time: new Date().toISOString(), action: "retention_hourly", freed_bytes: 0, details: { count: 5, entities: 2 } },
          { time: new Date(Date.now() - 60000).toISOString(), action: "standard_run", freed_bytes: 0, details: { entities: 40 } },
          { time: new Date(Date.now() - 120000).toISOString(), action: "statistics_on", freed_bytes: 0, details: { entities: 1 } },
        ];
        document.querySelector("storage-manager-panel")._state.setOverview({ ...o });
      });
      await panel.locator(".statusline .activity-link", { hasText: "Statistics" }).waitFor();
      const latest = panel.locator(".card.latest");
      const show = (history) => page.evaluate((h) => {
        const p = document.querySelector("storage-manager-panel");
        p._state.setOverview({ ...p._overview, history: h });
        return p.updateComplete.then(() => p._overview.history);
      }, history);
      const all = await page.evaluate(() => window.__fixtures.overview.history);
      assert.equal(await latest.locator(".ov-row").count(), 1);
      assert.doesNotMatch(await latest.textContent(), /Hourly run|Daily run/);
      // one that broke off is news
      await show([all[0], { ...all[1], details: { entities: 40, failed: "disk full" } }, all[2]]);
      assert.equal(await latest.locator(".ov-row").count(), 2);
      assert.match(await latest.textContent(), /Daily run/);
      // with nothing else they are shown: the card is never empty while something ran
      await show([all[0]]);
      assert.match(await latest.textContent(), /Hourly run/);
      await panel.locator(".statusline .activity-link", { hasText: "Hourly run" }).waitFor();
      await show(all);
      await page.evaluate(() => {
        const p = document.querySelector("storage-manager-panel");
        p._setTab("activity");
        p._history = { history: p._overview.history, undo_available: [] };
      });
      await panel.locator(".history-row", { hasText: "Hourly run" }).waitFor();
      assert.ok(await panel.isVisible());
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("one backup is kept for good, and let go only after a question when that deletes it", async () => {
    for (const viewport of ["desktop", "phone"]) {
      const { page, panel, errors, close } = await open("en", viewport, "&manybackups=kept&rotation=1");
      const sent = () => page.evaluate(() => window.__calls.filter((c) => c.type.endsWith("/keep_backup")).map(({ backup_id, keep }) => [backup_id, keep]));
      try {
        await tab(page, panel, "backups");
        const list = panel.locator(".bk-list");
        const row = (name) => list.locator("li", { hasText: name });
        const dialog = panel.locator(".dialog");
        // three months old, and in sight without "show all"
        const old = row("Before the new wiring");
        assert.match(await old.textContent(), /Kept by you[\s\S]*Keep/);
        const box = (item) => item.locator("input[type=checkbox]");
        assert.equal(await box(old).isChecked(), true);
        assert.match(await panel.locator(".bk-legend").textContent(), /kept by you/);
        // Home Assistant deletes the automatic ones by its own number: no promise there, but the reason
        assert.equal(await box(row("Automatic backup")).count(), 0);
        assert.match(await list.locator(".bk-keep-hint").textContent(), /never deletes what you keep\.[\s\S]*Home Assistant deletes automatic backups and those before an app update by its own number/);
        assert.equal(await box(row("File editor 5.8.0")).count(), 0);

        // keep: one click, no question
        const friday = row("Friday evening");
        const button = box(friday);
        assert.equal(await button.isChecked(), false);
        assert.equal(await button.getAttribute("aria-label"), "Keep: Friday evening");
        if (viewport === "phone") assert.ok((await friday.locator("label").boundingBox()).height >= 44);
        await button.click();
        await panel.locator(".toast", { hasText: "Friday evening: Storage Manager no longer deletes it." }).waitFor();
        assert.match(await friday.textContent(), /Kept by you/);
        assert.equal(await button.isChecked(), true);
        await until(() => button.evaluate((el) => el === el.getRootNode().activeElement), true, "the focus stays on the box");
        // the plan keeps it anyway: let go without a question
        await button.click();
        await until(() => friday.textContent().then((x) => /Kept by you/.test(x)), false, "let go");
        assert.equal(await button.isChecked(), false);
        assert.equal(await dialog.count(), 0);
        assert.deepEqual(await sent(), [["b2", true], ["b2", false]]);

        // this one would go tonight: said first, and nothing sent before the yes
        await box(old).click();
        assert.match(await dialog.textContent(), /Stop keeping this backup\?[\s\S]*next thinning deletes it from this device, for good[\s\S]*stays there[\s\S]*Before the new wiring/);
        if (process.env.SHOT) await page.screenshot({ path: `${process.env.SHOT}-ask-${viewport}.png` });
        await page.keyboard.press("Escape");
        assert.equal((await sent()).length, 2);
        assert.equal(await box(old).isChecked(), true, "not let go: the tick is still there");
        await box(old).click();
        assert.ok(await dialog.locator("button.danger").isDisabled(), "a tick first");
        await dialog.locator(".copy-yes input").check();
        await dialog.locator("button.danger").click();
        await old.locator(".tag", { hasText: "Goes from this device" }).waitFor();
        assert.deepEqual((await sent()).at(-1), ["hand", false]);
        await until(() => box(old).evaluate((el) => el === el.getRootNode().activeElement), true, "the focus is on its box again");
        await noOverflow(page, `kept backups, ${viewport}`);

        // gone meanwhile: said, nothing breaks
        await page.evaluate(() => { const h = document.querySelector("storage-manager-panel"); h._backups = { ...h._backups, plan: h._backups.plan.map((b) => (b.backup_id === "b2" ? { ...b, backup_id: "nope" } : b)) }; });
        await button.click();
        await panel.locator(".toast", { hasText: "This backup no longer exists." }).waitFor();
        await until(() => button.isChecked(), false, "not kept: no tick");

        // Home Assistant keeps all automatic ones: these can be kept as well
        await page.evaluate(() => { const h = document.querySelector("storage-manager-panel"); h._retention = { ...h._retention, own: {}, retention: { copies: null, days: null } }; });
        assert.ok((await box(row("Automatic backup")).count()) > 0);
        assert.equal(await box(row("File editor 5.8.0")).count(), 0, "one before an app update still goes");
        assert.match(await list.locator(".bk-keep-hint").textContent(), /Home Assistant deletes backups made before an app update by its own number/);
        // kept, and Home Assistant deletes them again: said on the row
        const mark = (values) => page.evaluate((v) => { const h = document.querySelector("storage-manager-panel"); h._retention = v; h._backups = { ...h._backups, plan: h._backups.plan.map((b) => (b.backup_id === "b1" ? { ...b, reason: "kept" } : b)) }; }, values);
        await mark({ own: {}, retention: { copies: 7, days: null } });
        await list.locator("#bk-b1 .tag.warn", { hasText: "Kept, but Home Assistant may delete it" }).waitFor();
        assert.equal(await box(list.locator("#bk-b1")).isChecked(), true);
        assert.deepEqual(errors, []);
      } finally {
        await close();
      }
    }
  });

  test("small backups fold away in the list and have their own colour on the time axis", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await tab(page, panel, "backups");
      await page.evaluate(() => {
        const host = document.querySelector("storage-manager-panel");
        const small = Array.from({ length: 12 }, (_, i) => ({ ...host._backups.plan[0], backup_id: `s${i}`, name: `small ${i}`, date: new Date(Date.now() - i * 144e5).toISOString(), action: "keep", reason: "small" }));
        host._backups = { ...host._backups, plan: [...small, ...host._backups.plan] };
      });
      const list = panel.locator(".bk-list li");
      assert.equal(await list.count(), 2, "the full ones stay in sight");
      assert.match(await panel.locator(".bk-legend").textContent(), /small, own number/);
      await panel.locator(".bk-list button", { hasText: "Show small backups (12)" }).click();
      assert.ok((await list.count()) > 2);
      await panel.locator(".bk-list button", { hasText: "Hide small backups" }).click();
      assert.equal(await list.count(), 2);
      // one that was let go just now stays in sight
      await page.evaluate(() => { const h = document.querySelector("storage-manager-panel"); h._bkChanged = "s5"; h.requestUpdate(); });
      await panel.locator("#bk-s5").waitFor();
      assert.equal(await list.count(), 3);
      // a dot on the axis leads to its row, also a small one
      await panel.locator(".bk-timeline .dot").nth(3).focus();
      await page.evaluate(() => document.querySelector("storage-manager-panel")._showBackupRow("s11"));
      await panel.locator("#bk-s11").waitFor();
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("a place off this device is set up in Home Assistant, then used with one click", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await tab(page, panel, "backups");
      await backupPage(page, { warn: ["schedule", "offsite"] });
      const row = (name) => panel.locator(".bk-protect .check", { hasText: name });
      // nothing but this device yet: which place?
      await row("Copy off this device").locator("button.btn", { hasText: "Set up a place" }).click();
      const dialog = panel.locator(".dialog");
      await dialog.waitFor();
      const places = await dialog.locator(".setup-places button").allInnerTexts();
      assert.ok(places.some((p) => /Nextcloud/.test(p)) && places.some((p) => /Google Drive/.test(p)));
      assert.ok(!places.some((p) => /NAS or network share/.test(p)), "network storage needs the Supervisor");
      await dialog.locator("button", { hasText: "Nextcloud" }).click();
      assert.match(await dialog.textContent(), /app password[\s\S]*remote\.php\/webdav[\s\S]*Come back here afterwards/);
      assert.equal(await dialog.locator("input").count(), 0, "no address or password is asked for here");
      await dialog.locator("button.primary").click();
      assert.match(page.url(), /\/config\/integrations\/dashboard\/add\?domain=webdav$/);
      assert.equal((await updates(page)).length, 0);

      // back, and Home Assistant knows the place
      await backupPage(page, { warn: ["schedule", "offsite"], away: [{ agent_id: "webdav.01ABC", name: "cloud.example" }] });
      await row("Copy off this device").locator("button.btn", { hasText: "Use an available place" }).click();
      assert.match(await dialog.textContent(), /Webdav \(cloud\.example\)/);
      assert.equal(await dialog.locator(".setup-daily input").isChecked(), true, "nothing else makes backups");
      // meanwhile somebody chose another place in Home Assistant: it stays
      await page.evaluate(() => window.__backup.config.create_backup.agent_ids.push("hassio.nas"));
      await dialog.locator("button.primary").click();
      await dialog.locator("h2", { hasText: "Back up now" }).waitFor();
      assert.deepEqual(await updates(page), [
        { type: "backup/config/update", create_backup: { agent_ids: ["hassio.local", "hassio.nas", "webdav.01ABC"] }, schedule: { recurrence: "daily" } },
      ]);
      await page.keyboard.press("Escape");
      // in use now: what is missing is a backup there
      await row("Copy off this device").locator("button.btn", { hasText: "Open locations" }).waitFor();
      // the encryption key Home Assistant sends along is not kept
      const kept = await page.evaluate(() => JSON.stringify(document.querySelector("storage-manager-panel")._backupSetup));
      assert.doesNotMatch(kept, /SECRET/);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("daily backups and the database are switched on after a dialog, and an error changes nothing", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await tab(page, panel, "backups");
      const row = (name) => panel.locator(".bk-protect .check", { hasText: name });
      const dialog = panel.locator(".dialog");
      await backupPage(page, { warn: ["schedule"], database: false, fail: "Not now" });
      await row("Automatic backups").locator("button.btn", { hasText: "Switch on daily backups" }).click();
      assert.match(await dialog.textContent(), /every night[\s\S]*Places: .+\.[\s\S]*database with the history is not in the backups so far/);
      await dialog.locator("button.primary").click();
      await panel.locator(".toast", { hasText: "Not now" }).waitFor();
      await row("Automatic backups").locator("button.btn", { hasText: "Switch on daily backups" }).waitFor();
      await page.evaluate(() => (window.__backup.fail = null));
      await row("Automatic backups").locator("button.btn").click();
      await dialog.locator("button.primary").click();
      await panel.locator(".toast", { hasText: "Daily backups are switched on" }).waitFor();
      assert.deepEqual((await updates(page)).at(-1), { type: "backup/config/update", schedule: { recurrence: "daily" }, create_backup: { include_database: true } });

      await backupPage(page, { warn: ["database_included"], recurrence: "daily", database: false });
      await row("Database in the automatic backup").locator("button.btn", { hasText: "Include the database" }).click();
      await dialog.locator("button.primary").click();
      await panel.locator(".toast", { hasText: "from the next automatic backup" }).waitFor();
      assert.deepEqual((await updates(page)).at(-1), { type: "backup/config/update", create_backup: { include_database: true } });

      // no location chosen: there is nothing to switch on
      await backupPage(page, { warn: ["schedule"], used: [] });
      await row("Automatic backups").locator("button.btn", { hasText: "Switch on daily backups" }).click();
      assert.equal(await dialog.locator("button.primary").isDisabled(), true);
      await page.keyboard.press("Escape");

      // Home Assistant's own first setup is still open (key, emergency kit), or
      // it does not answer: its page, as before
      for (const setup of [{ warn: ["schedule"], configured: false }, null]) {
        if (setup) await backupPage(page, setup);
        else await page.evaluate(() => { window.__backup = null; return document.querySelector("storage-manager-panel")._readBackupSetup().then((s) => (document.querySelector("storage-manager-panel")._backupSetup = s)); });
        await row("Automatic backups").locator("button.btn", { hasText: "Set up a schedule" }).waitFor();
      }
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("with the rotation on, the nightly thinning shows its rule and its last run", async () => {
    const { page, panel, errors, close } = await open("en", "desktop", "&rotation=1");
    try {
      // the activity names the automatic run
      assert.match(await panel.locator(".card.latest").textContent(), /Backups thinned out automatically/);
      await tab(page, panel, "backups");
      const card = panel.locator(".plan-thin");
      assert.match(await card.textContent(), /Keeps local copies: 7 daily, 4 weekly, 6 monthly/);
      assert.match(await card.textContent(), /Last automatic run: .+ · [\d.,]+ GB/);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("cleanup with almost no space left", () => {
  test("waits only with the database steps: files and caches can go", async () => {
    const { page, panel, errors, close } = await open("en", "desktop", "&emergency=1");
    try {
      await tab(page, panel, "cleanup");
      await panel.locator(".banner.error").waitFor();
      const state = await page.evaluate(() => {
        const p = document.querySelector("storage-manager-panel");
        return (p._overview.recommendations || [])
          .filter((r) => r.action === "clean" && r.targets?.length)
          .map((r) => ({ targets: r.targets, lock: p._cleanLock(r) }));
      });
      const files = state.find((r) => r.targets.every((x) => x === "files"));
      const orphans = state.find((r) => r.targets.includes("orphans"));
      assert.ok(files && orphans, JSON.stringify(state));
      assert.equal(files.lock, null, "files need no backup first");
      assert.equal(orphans.lock, "emergency");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("the nightly thinning after an update from 1.x", () => {
  test("shows one state: waiting for the yes, not on", async () => {
    const { page, panel, errors, close } = await open("en", "desktop", "&rotation=1&paused=1");
    try {
      await tab(page, panel, "backups");
      const card = panel.locator(".plan-thin");
      assert.match(await card.locator(".warn-text").textContent(), /waits for your yes/);
      await card.locator("button").click();
      const yes = panel.locator(".dialog button.primary");
      assert.equal((await yes.textContent()).trim(), "Switch on");
      await panel.locator(".dialog .copy-yes input").check();
      await yes.click();
      await card.locator(".warn-text").waitFor({ state: "detached" });
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("2.0: a cleanup run, step by step", () => {
  // the backend reports its step; the subscription tells the panel to reload
  const step = (page, busy) => page.evaluate((b) => {
    window.__fixtures.overview.data.busy = b;
    for (const sub of window.__subs) if (sub.active) sub.callback({});
  }, busy);

  test("on a phone the tab row scrolls the open page into view", async () => {
    const { page, panel, errors, close } = await open("de", "phone");
    try {
      const seen = async () => panel.evaluate((el) => {
        const nav = el.shadowRoot.querySelector("nav.tabs");
        const cur = nav.querySelector('[aria-current="page"]').getBoundingClientRect();
        const box = nav.getBoundingClientRect();
        return { wide: nav.scrollWidth > nav.clientWidth, inView: cur.left >= box.left - 1 && cur.right <= box.right + 1 };
      });
      await page.evaluate(() => document.querySelector("storage-manager-panel")._setTab("backups"));
      await page.waitForTimeout(300);
      const last = await seen();
      assert.ok(last.wide, "the row is wider than the phone in German");
      assert.ok(last.inView, "the last page's tab is scrolled into view");
      await page.evaluate(() => document.querySelector("storage-manager-panel")._setTab("overview"));
      await page.waitForTimeout(300);
      assert.ok((await seen()).inView, "and the first one again");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("the step states agree with feminine steps in French", async () => {
    const { page, panel, errors, close } = await open("fr", "desktop");
    try {
      await page.evaluate(() => document.querySelector("storage-manager-panel")._clean(["orphans"], { entity_ids: ["sensor.x"] }));
      const card = panel.locator(".card.run");
      await card.waitFor();
      const text = (await card.locator("ol.run-steps").textContent()).replace(/\s+/g, " ");
      assert.match(text, /Suppression dans la base de données \(étape terminée\)/, text);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("a confirmed cleanup takes the focus to its steps, and Close gives it back", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await tab(page, panel, "cleanup");
      const start = panel.locator(".cl-summary button.primary");
      await start.focus();
      await page.keyboard.press("Enter");
      await panel.locator(".dialog").waitFor();
      const typed = await page.evaluate(() => document.querySelector("storage-manager-panel")._dialog.typed);
      if (typed) await panel.locator(".dialog label.typed input").fill(String(typed));
      await panel.locator(".dialog .copy-yes input").check();
      await panel.locator(".dialog .actions button.primary").focus();
      await page.keyboard.press("Enter");
      await panel.locator(".card.run").waitFor();
      const active = () => panel.evaluate((el) => {
        const a = el.shadowRoot.activeElement;
        return a ? (a.id || a.className || a.tagName) : "";
      });
      assert.equal(await active(), "run-title", "the keyboard lands on the steps, not at the top of the page");
      await panel.locator(".card.run button", { hasText: "Close" }).focus();
      await page.keyboard.press("Enter");
      await panel.locator(".card.run").waitFor({ state: "detached" });
      const back = await active();
      assert.ok(back && back !== "BODY", `the focus stays in the panel: ${back}`);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("the steps follow the backend and end with what was freed", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await tab(page, panel, "cleanup");
      await page.evaluate(() => { window.__holdClean = true; window.__answers.clean.freed = 31 * 1024 ** 2; });
      await panel.locator(".cl-summary button.primary").click();
      await panel.locator(".dialog").waitFor();
      const typed = await page.evaluate(() => document.querySelector("storage-manager-panel")._dialog.typed);
      if (typed) await panel.locator(".dialog label.typed input").fill(String(typed));
      await panel.locator(".dialog .copy-yes input").check();
      await panel.locator(".dialog .actions button.primary").click();
      const run = panel.locator(".card.run");
      await run.waitFor();
      const states = () => run.locator("ol.run-steps li").evaluateAll((els) => els.map((e) => e.className));
      assert.deepEqual(await states(), ["wait", "wait", "wait"], "files, checks and backup, deleting");
      await step(page, "files");
      await until(states, ["now", "wait", "wait"]);
      await step(page, "safety_space");
      await until(states, ["done", "now", "wait"]);
      await step(page, "orphans:40");
      await until(states, ["done", "done", "now"]);
      assert.match(await run.textContent(), /Removing history of deleted entities 40 %/);
      await step(page, null);
      await page.evaluate(() => window.__releaseClean());
      await run.locator("h2", { hasText: "freed" }).waitFor();
      assert.deepEqual(await states(), ["done", "done", "done"]);
      // a screen reader hears each step with its state, without a stray colon
      const names = await page.evaluate(async () => {
        const root = document.querySelector("storage-manager-panel").shadowRoot;
        return [...root.querySelectorAll(".card.run ol.run-steps li")].map((li) => li.textContent.replace(/\s+/g, " ").trim());
      });
      assert.ok(names.every((n) => /^\S .+ \(done\)$/.test(n)), names.join(" | "));
      const snap = await run.locator("ol.run-steps").ariaSnapshot();
      assert.doesNotMatch(snap, / :/, snap);
      await run.locator("button", { hasText: "Close" }).click();
      assert.equal(await panel.locator(".card.run").count(), 0);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("2.0: rules per device and integration", () => {
  test("a rule for a whole integration: what it reaches, a confirmation, and where it shows", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await tab(page, panel, "database");
      const fill = panel.locator("#sec-fill");
      await fill.locator("g.tm[aria-label^='Storage Manager']").click();
      const control = fill.locator("label.group-rule select");
      await control.first().selectOption("3");
      const dialog = panel.locator(".dialog");
      await dialog.waitFor();
      assert.match(await dialog.textContent(), /Entities affected: \d+\. Their history is cut to “3 days”/);
      // it deletes right away: the amount and the safety steps are shown first
      assert.match(await dialog.locator(".copy-tile.undo").textContent(), /2\.38 MB/);
      // what these entities hold for good, before and after: two bars with a label
      const fc = dialog.locator(".rule-fc-bars");
      assert.match(await fc.getAttribute("aria-label"), /In the long run: so far 5\.72 MB, after 1\.72 MB/);
      assert.equal(await fc.locator(".bar").count(), 2);
      assert.ok((await dialog.locator("li").count()) >= 2, "safety steps listed");
      const preview = await page.evaluate(() => window.__calls.filter((c) => c.type.endsWith("/group_rule")).pop());
      assert.equal(preview.dry_run, true);
      await dialog.locator(".actions button.primary").click();
      await page.waitForTimeout(300);
      const set = await page.evaluate(() => window.__calls.filter((c) => c.type.endsWith("/group_rule")).pop());
      assert.deepEqual([set.key, set.tier, !!set.dry_run], ["integration:storage_manager", "3", false]);
      // an entity of it follows the rule; its own select says so
      const option = await fill.locator(".fill-ents select").first().locator("option[value=default]").textContent();
      assert.match(option, /As the integration: 3 days/);
      // the rules page lists it, and removing it asks too
      await tab(page, panel, "rules");
      await panel.locator("#sec-keep .chip", { hasText: "Set" }).click();
      const row = panel.locator("#sec-keep li", { hasText: /Integration · \d+ entities/ });
      await row.locator("button.keep-row").click();
      await row.locator(".chip", { hasText: "Standard: 10 days" }).click();
      const go = row.locator(".keep-go:not([disabled])");
      // more than before: at once, and the message has the way back
      assert.match(await go.textContent(), /Remove the rule/);
      await go.click();
      const toast = panel.locator(".toast", { hasText: "Rule removed" });
      await toast.waitFor();
      await until(() => page.evaluate(() => window.__fixtures.entities.group_rules), {}, "the rule is gone");
      await toast.locator("button", { hasText: "Undo" }).click();
      await panel.locator(".dialog").waitFor();
      assert.match(await panel.locator(".dialog").textContent(), /cut to “3 days”/, "back to less: with the preview");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("a rule the safety chain stops is not saved, and the dialog says why", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await page.evaluate(() => { window.__blockRules = true; });
      await tab(page, panel, "database");
      const fill = panel.locator("#sec-fill");
      await fill.locator("g.tm[aria-label^='Storage Manager']").click();
      await fill.locator("label.group-rule select").first().selectOption("1");
      const dialog = panel.locator(".dialog");
      await dialog.waitFor();
      await dialog.locator(".actions button.primary").click();
      await page.waitForTimeout(300);
      assert.match(await panel.locator(".dialog").textContent(), /deletes nothing from it/);
      // no retry without a backup is offered for a rule
      assert.doesNotMatch(await panel.locator(".dialog").textContent(), /without a backup/i);
      assert.deepEqual(await page.evaluate(() => window.__fixtures.entities.group_rules), {});
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("an entity a rule reaches can be kept at the standard on purpose", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await tab(page, panel, "database");
      const fill = panel.locator("#sec-fill");
      await fill.locator("g.tm[aria-label^='Storage Manager']").click();
      await fill.locator("label.group-rule select").first().selectOption("7");
      await panel.locator(".dialog .actions button.primary").click();
      await page.waitForTimeout(300);
      const select = fill.locator(".fill-ents select").first();
      const labels = await select.locator("option").allTextContents();
      assert.equal(labels.some((l) => /even against rules/.test(l)), true, labels.join(" | "));
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("a room is kept 400 days: what it does, at once, and the way back", async () => {
    for (const [lang, viewport, theme] of [["de", "phone", "dark"], ["en", "desktop", "light"]]) {
      const { page, panel, errors, close } = await open(lang, viewport, `&theme=${theme}`);
      try {
        await tab(page, panel, "rules");
        const card = panel.locator("#sec-keep");
        const row = card.locator("li", { hasText: "Kitchen" });
        await row.locator("button.keep-row").click();
        const field = row.locator("input[type=number]");
        await until(() => field.evaluate((e) => e.getRootNode().activeElement === e), true, "ready to type");
        // nothing chosen yet: a room can only stay longer, so no preview of a deletion is offered
        assert.equal((await row.locator(".keep-go").textContent()).trim(), lang === "de" ? "Speichern" : "Save");
        // no longer than the standard: said, and not to be saved
        await field.fill("5");
        await row.locator(".keep-problem").waitFor();
        assert.match(await row.locator(".keep-problem").textContent(), lang === "de" ? /nur länger behalten als den Standard/ : /only be kept longer than the standard/);
        assert.equal(await row.locator(".keep-go").isDisabled(), true);
        assert.equal(await row.locator(".keep-short").count(), 0, "shorter is not offered for a room");
        await field.fill("0");
        assert.match(await row.locator(".keep-problem").textContent(), /1 (bis|to) 3[.,]650/);
        await field.fill("400");
        const go = row.locator(".keep-go:not([disabled])");
        await go.waitFor();
        const text = (await row.locator(".keep-edit").textContent()).replace(/\s+/g, " ");
        assert.match(text, lang === "de" ? /2 Entitäten bleiben 400 Tage/ : /2 entities stay 400 days/);
        assert.match(text, lang === "de" ? /2 Entitäten haben schon eine eigene Zeit.*Noisy Power: Nur letzte Stunde/ : /2 entities already have a time of their own.*Noisy Power: Last hour only/);
        assert.match(text, lang === "de" ? /Datenbank heute 700 MB.*auf Dauer etwa 986 MB/ : /Database today 700 MB.*in the long run about 986 MB/);
        assert.match(text, lang === "de" ? /Gelöscht wird dabei nichts/ : /Nothing is deleted by this/);
        await noOverflow(page, `room ${lang}`);
        assert.deepEqual(await axe(page, "#sec-keep"), [], `axe on the list ${theme}`);
        await go.click();
        const toast = panel.locator(".toast", { hasText: "Kitchen, 400" });
        await toast.waitFor();
        assert.equal(await panel.locator(".dialog").count(), 0, "nothing to confirm");
        const sent = () => page.evaluate(() => window.__calls.filter((c) => c.type.endsWith("/group_rule") && !c.dry_run).map((c) => [c.key, c.tier ?? null, c.expect]));
        assert.deepEqual(await sent(), [["area:kitchen", "400", []]]);
        assert.match(await row.textContent(), lang === "de" ? /ab Neustart.*400 Tage/s : /after the restart.*400 days/s);
        // Undo: the harness says that something would go, so it asks
        await page.evaluate(() => { window.__rulePreview = { deletes: 0, by_tier: {}, safety: null }; });
        await toast.locator("button").click();
        await until(async () => (await sent()).length, 2, "taken back");
        assert.deepEqual((await sent())[1], ["area:kitchen", null, []]);
        assert.deepEqual(errors, []);
      } finally {
        await close();
      }
    }
  });

  test("several entities back to no time of their own: the message names no single number", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      await tab(page, panel, "rules");
      await page.evaluate(() => {
        const host = document.querySelector("storage-manager-panel");
        const rows = host._entities.rows.filter((r) => !r.excluded && !r.excluded_by_yaml).slice(0, 2);
        for (const r of rows) r.tier = "1";
        window.__fixtures.apply_preview = { ...window.__fixtures.apply_preview, entities: 0 }; // it only gets longer
        return host._setOwn(rows, "default");
      });
      const toast = panel.locator(".toast");
      await toast.waitFor();
      assert.match(await toast.textContent(), /^Saved: 2 entities\. The rule or the standard applies again\./);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("a device can be kept shorter: with the preview; removing a longer rule asks too", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      await tab(page, panel, "rules");
      const card = panel.locator("#sec-keep");
      await card.locator(".chip", { hasText: "Devices" }).click();
      const row = card.locator("li", { hasText: "Storage Manager" });
      await row.locator("button.keep-row").click();
      await row.locator(".keep-short summary").click();
      await row.locator(".chip", { hasText: "1 day" }).click();
      await row.locator(".keep-go", { hasText: "Continue to the preview" }).click();
      const dialog = panel.locator(".dialog");
      await dialog.waitFor();
      const call = await page.evaluate(() => window.__calls.filter((c) => c.type.endsWith("/group_rule")).pop());
      assert.deepEqual([call.key, call.tier, call.dry_run], ["device:dev_storage_manager", "1", true]);
      assert.deepEqual(await axe(page, ".dialog"), []);
      await dialog.locator(".actions .btn").first().click();
      assert.equal(await row.locator("input[type=number]").inputValue(), "1", "cancelled: the field is still there");
      // a rule that keeps longer goes
      await page.evaluate(() => { window.__fixtures.entities.group_rules = { "device:dev_storage_manager": "400" }; return document.querySelector("storage-manager-panel")._loadEntities(); });
      await row.locator(".btn", { hasText: "Cancel" }).click();
      await row.locator("button.keep-row").click();
      await row.locator(".chip", { hasText: "Standard: 10 days" }).click();
      await row.locator(".keep-go", { hasText: "Continue to the preview" }).click();
      await dialog.waitFor();
      assert.match(await dialog.locator(".copy-tile.undo").textContent(), /2\.38 MB/);
      assert.equal(await dialog.locator(".actions .danger", { hasText: "Remove the rule" }).count(), 1);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("kinds of sensor and on/off ones have names; a restart that is needed is said once", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      await page.evaluate(() => {
        const f = window.__fixtures.entities;
        f.rows.find((r) => r.entity_id === "sensor.plug_uptime").sensor_class = "binary_sensor.power";
        f.group_rules = { "class:sensor.power": "365" };
        f.keep_longer = { ...f.keep_longer, by_hand: false, line: null, longest: 365 };
        return document.querySelector("storage-manager-panel")._loadEntities();
      });
      await tab(page, panel, "rules");
      const card = panel.locator("#sec-keep");
      await card.locator(".chip", { hasText: "Kinds of sensor" }).click();
      const rows = (await card.locator("ul.keep-list > li").allTextContents()).map((x) => x.replace(/\s+/g, " ").trim());
      assert.ok(rows.some((x) => /^Power ?on\/off · 1 entity/.test(x)), rows.join(" | "));
      assert.ok(rows.some((x) => /^Power ?2 entities · after the restart ?1 year/.test(x)), rows.join(" | "));
      assert.match(await card.locator(".restart").textContent(), /One restart to go/);
      // the step in the user's own file stands at the top of the page instead
      await page.evaluate(() => { const k = window.__fixtures.entities.keep_longer; k.by_hand = true; k.step = { do: "add", now: null, set: 365, standard: 10 }; return document.querySelector("storage-manager-panel")._loadEntities(); });
      await panel.locator("main .banner .hand-step").waitFor();
      assert.equal(await card.locator(".restart").count(), 0);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("a device that left its room: its history is kept or let go by a tap", async () => {
    for (const keep of [true, false]) {
      const { page, panel, errors, close } = await open("en", "phone", keep ? "&theme=dark" : "");
      try {
        await page.evaluate(() => {
          const lapsed = [{ name: "Coffee machine", rule: "area:kitchen", days: 400, now: 10, until: 1.8e9, entity_ids: ["sensor.coffee"], bytes: 12582912, let: false }];
          window.__fixtures.entities.keep_longer.lapsed = lapsed;
          return document.querySelector("storage-manager-panel")._loadEntities();
        });
        await tab(page, panel, "rules");
        const note = panel.locator("#sec-keep .lapsed");
        assert.match((await note.textContent()).replace(/\s+/g, " "), /Coffee machine is no longer in “Kitchen”.*stayed 400 days, now it is 10 days.*entities: 1, 12 MB/);
        assert.deepEqual(await axe(page, "#sec-keep"), []);
        await noOverflow(page, "a device that moved");
        await note.locator("button", { hasText: keep ? "Keep 400 days" : "Let it be deleted" }).click();
        await note.waitFor({ state: "detached" });
        const calls = await page.evaluate(() => window.__calls.filter((c) => c.type.endsWith("/keep_lapsed")).map((c) => [c.entity_ids, c.keep]));
        assert.deepEqual(calls, [[["sensor.coffee"], keep]]);
        assert.deepEqual(errors, []);
      } finally {
        await close();
      }
    }
  });

  test("a device's sheet offers the rule for the whole device", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await tab(page, panel, "database");
      const fill = panel.locator("#sec-fill");
      await fill.locator("g.tm[aria-label^='Storage Manager']").click();
      await fill.locator(".fill-sheet .sheet-title").waitFor();
      assert.equal(await fill.locator(".fill-sheet label.group-rule").count(), 1);
      assert.match(await fill.locator(".fill-sheet label.group-rule").textContent(), /Rule for the whole device/);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("a device's rule can stop recording; the sheet says what is recorded", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await tab(page, panel, "database");
      const fill = panel.locator("#sec-fill");
      await fill.locator("g.tm[aria-label^='Storage Manager']").click();
      const sheet = fill.locator(".fill-sheet");
      await sheet.locator(".sheet-title").waitFor();
      assert.equal(await sheet.locator(".rec-state").count(), 0, "all recorded: nothing to say");
      await page.evaluate(() => {
        // one entity of the device is not recorded, one stops after the restart
        const el = document.querySelector("storage-manager-panel");
        const rows = el._entities.rows.filter((r) => r.integration === "storage_manager" && !r.orphan);
        rows[0].recorded = false;
        rows[1].rule_excluded = true;
        el.requestUpdate();
      });
      const chips = await sheet.locator(".rec-state").textContent();
      assert.match(chips, /Not recorded: 1 of \d+/);
      assert.match(chips, /Recording ends after the restart: 1/);
      const select = sheet.locator("label.group-rule select");
      assert.equal(await select.locator("option[value=excluded]").count(), 1);
      await select.selectOption("excluded");
      const dialog = panel.locator(".dialog");
      await dialog.waitFor();
      assert.match(await dialog.textContent(), /no longer recorded, and no new long-term statistics are made for them; their history so far is deleted/);
      assert.match(await dialog.textContent(), /Automations need no history/);
      // without a packages folder the choice is not offered
      await dialog.locator(".actions button:not(.primary)").first().click();
      await page.evaluate(() => {
        const el = document.querySelector("storage-manager-panel");
        el._state.setEntities({ ...el._entities, packages_available: false });
      });
      await page.waitForTimeout(100);
      assert.equal(await sheet.locator("label.group-rule option[value=excluded]").count(), 0);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("2.0: the whole activity", () => {
  test("the activity page lists more than the overview, with Undo for an older entry", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await page.evaluate(() => {
        window.__olderHistory = [{
          time: "2026-01-02T03:04:05+00:00", action: "cleanup", freed_bytes: 1024,
          details: { targets: ["orphans"], undo: { id: window.__fixtures.overview.undo_available[0] } },
        }];
      });
      await panel.locator(".statusline button.status.muted").click();
      await page.waitForTimeout(300);
      const call = await page.evaluate(() => window.__calls.filter((c) => c.type.endsWith("/history")).pop());
      assert.ok(call, "the page asks for the whole history");
      const rows = panel.locator(".history-row");
      const shown = await rows.count();
      assert.ok(shown > 3, "more than the overview");
      assert.match(await panel.locator("h2.act-day").last().textContent(), /January/, "a day of its own");
      assert.equal(await rows.last().locator("button", { hasText: "Undo" }).count(), 1);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("the activity, day by day", () => {
  test("entries name what was deleted; a stopped run and an Undo that left something out stay in sight", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      await page.evaluate(() => {
        const at = (minutes) => new Date(Date.now() - minutes * 1000).toISOString();
        const o = window.__fixtures.overview;
        o.history = [
          { time: at(1), action: "undo", freed_bytes: 0, details: { undo_id: "b", recreated: ["sensor.x"] } },
          { time: at(2), action: "undo", freed_bytes: 0, details: { undo_id: "a" } },
          { time: at(3), action: "cleanup", freed_bytes: 2048, details: { targets: ["events"], undone: at(2), undo: { id: "a" } } },
          { time: at(4), action: "cleanup", freed_bytes: 0, details: { targets: ["orphans"], failed: true } },
          { time: at(5), action: "cleanup", freed_bytes: 5000, details: { targets: ["files", "events", "repack"], undone: at(1), undo: { id: "b" } } },
          { time: "2024-03-02T12:00:00+00:00", action: "cleanup", freed_bytes: 1000, details: { targets: ["repack"], undo: { id: "gone" } } },
        ];
        o.undo_available = ["a", "b"];
        const p = document.querySelector("storage-manager-panel");
        p._state.setOverview({ ...o });
        p._setTab("activity");
        p._history = { history: o.history, undo_available: o.undo_available };
      });
      await panel.locator(".history-row").first().waitFor();
      await page.waitForTimeout(200);
      const lines = (await panel.locator(".history-row").allTextContents()).map((x) => x.replace(/\s+/g, " ").trim());
      assert.equal(lines.length, 5, lines.join("|"));
      assert.match(lines[0], /^Undone, except statistics/, "it left something out");
      assert.match(lines[1], /^Events deleted .*2 KB.*undone ▾$/);
      assert.match(lines[2], /^Cleanup .*history of deleted entities · stopped by an error$/);
      assert.match(lines[3], /^Deleted .*files and events · Database file made smaller/);
      assert.match(lines[4], /^Database file made smaller .*backup expired$/);
      assert.match(await panel.locator("h2.act-day").last().textContent(), /2 March 2024|March 2, 2024/);
      await noOverflow(page, "activity");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("Cleanup: what leads where", () => {
  test("the arrows open the page or the list of a step; nothing ticked says so", async () => {
    const { page, panel, errors, close } = await open("en", "desktop", "&manybackups=1&rotation=1");
    try {
      await tab(page, panel, "cleanup");
      while (await panel.locator(".cl-item input:checked").count()) await panel.locator(".cl-item input:checked").first().click();
      assert.match(await panel.locator(".cl-summary").textContent(), /Nothing is ticked yet/);
      assert.equal(await panel.locator(".cl-summary button.primary").isDisabled(), true);
      await panel.locator('button.open[aria-label="List: Caches and old logs"]').click();
      await panel.locator("#sec-files-body").waitFor();
      await panel.locator('button.open[aria-label="List: Older local backups"]').click();
      assert.equal(await panel.locator('nav.tabs [aria-current="page"]').textContent(), "Backups");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("2.0: retention per event type", () => {
  test("an event type is kept shorter after a confirmation, and back to the standard at once", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await tab(page, panel, "rules");
      const card = panel.locator("#sec-evret");
      await card.locator(".fold-toggle").click();
      const row = card.locator("li").first();
      const type = (await row.locator("code").textContent()).trim();
      await row.locator("select").selectOption("3");
      const dialog = panel.locator(".dialog");
      await dialog.waitFor();
      assert.match(await dialog.textContent(), new RegExp(`Keep ${type} shorter`));
      assert.match(await dialog.textContent(), /Older events are deleted right away: 1,200, about 469 KB/);
      let dry = await page.evaluate(() => window.__calls.filter((c) => c.type.endsWith("/event_retention")).pop());
      assert.equal(dry.dry_run, true);
      await dialog.locator(".actions button.primary").click();
      await page.waitForTimeout(300);
      let call = await page.evaluate(() => window.__calls.filter((c) => c.type.endsWith("/event_retention")).pop());
      assert.deepEqual([call.event_type, call.days], [type, 3]);
      assert.match(await card.locator(".fold-toggle").textContent(), /with a rule of their own: 1/);
      // removing needs no confirmation
      await card.locator("li", { hasText: type }).locator("select").selectOption("");
      await page.waitForTimeout(300);
      call = await page.evaluate(() => window.__calls.filter((c) => c.type.endsWith("/event_retention")).pop());
      assert.equal(call.days, null);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("2.0: sizes before the first analysis", () => {
  test("with Home Assistant's own report the map shows at once, marked as preliminary", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await page.evaluate(() => {
        const e = window.__fixtures.entities;
        e.analysis_at = null;
        e.size_source = "recorder";
      });
      await tab(page, panel, "rules");
      await tab(page, panel, "database");
      await page.evaluate(() => document.querySelector("storage-manager-panel")._loadEntities());
      const fill = panel.locator("#sec-fill");
      await fill.waitFor();
      assert.match(await fill.textContent(), /Preliminary: sizes from Home Assistant's own measurement/);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("2.0: backups on a timeline", () => {
  test("the plan is drawn by what stays and what goes; a dot leads to its backup", async () => {
    const { page, panel, errors, close } = await open("en", "desktop", "&manybackups=1");
    try {
      await tab(page, panel, "backups");
      const svgEl = panel.locator(".bk-timeline svg");
      await svgEl.waitFor();
      // the rotation is off in these options: the plan shows what it would do
      assert.match(await svgEl.getAttribute("aria-label"), /Backups: 19\. Thinning is off: all stay\. With it, going locally: 3\./);
      assert.match(await svgEl.locator("text.lane").nth(1).textContent(), /^would go$/);
      assert.match(await panel.locator("ul.bk-legend").textContent(), /would go locally/);
      assert.equal(await svgEl.locator("circle.dot").count(), 19);
      // a box as wide as the screen: the labels keep their size on a desktop
      assert.match(await svgEl.getAttribute("viewBox"), /^0 0 960 /);
      const keys = await panel.locator("ul.bk-legend .key").evaluateAll((els) => els.map((e) => getComputedStyle(e).backgroundColor + getComputedStyle(e).borderTopColor));
      assert.ok(keys.every((k) => k !== "rgba(0, 0, 0, 0)rgb(0, 0, 0)"), "every legend key is drawn");
      // hollow = only here
      const hollow = await svgEl.locator("circle.dot").evaluateAll((els) => els.filter((e) => e.getAttribute("fill").startsWith("var(--card")).length);
      assert.equal(hollow, 2);
      await svgEl.locator("circle.dot").last().click();
      await page.waitForTimeout(400);
      assert.equal(await panel.locator(".bk-list li.picked").count(), 1, "the dot's backup is marked in the list");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("2.0: the folder map", () => {
  test("a scanned folder shows as a map; a click on a tile opens that folder", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await panel.locator("#explorer .explorer-roots button").first().click();
      const map = panel.locator("#explorer svg.folder-map");
      await map.waitFor();
      const tiles = map.locator("g.tm[role=button]");
      assert.ok((await tiles.count()) >= 2, "subfolders are tiles");
      assert.match(await tiles.first().getAttribute("aria-label"), /^backups: /);
      await tiles.first().click();
      await page.waitForTimeout(200);
      const call = await page.evaluate(() => window.__calls.filter((c) => c.type.endsWith("/folder_browse")).pop());
      assert.equal(call.path, "/config/backups");
      await tiles.nth(1).focus();
      await page.keyboard.press("Enter");
      await page.waitForTimeout(200);
      const again = await page.evaluate(() => window.__calls.filter((c) => c.type.endsWith("/folder_browse")).pop());
      assert.equal(again.path, "/config/esphome");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("2.0: how long what stays", () => {
  test("the ladder leads the rules page; a row opens the place where it is changed", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await tab(page, panel, "rules");
      const ladder = panel.locator(".card.ladder");
      await ladder.waitFor();
      const first = await panel.evaluate((root) => root.shadowRoot.querySelector("main .card, main section.card").className);
      assert.match(first, /ladder/, "the ladder comes first");
      const names = await ladder.locator(".ladder-row .name").allTextContents();
      assert.equal(names[0], "History (standard)");
      assert.ok(names.some((n) => /^Entities: \d+$/.test(n)), names.join(" | "));
      // folded, also while something needs a look: its line says so
      assert.match(await panel.locator("#sec-settings .fold-toggle .warn-text").textContent(), /2 exclusions match nothing any more/);
      assert.equal(await panel.locator("#sec-settings-body").count(), 0);
      await ladder.locator(".ladder-row .name").first().click();
      await panel.locator("#sec-settings-body").waitFor();
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("cleanup shows the disk with the part that comes free", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await tab(page, panel, "cleanup");
      const disk = panel.locator(".cl-summary");
      assert.match(await disk.textContent(), /\+4\.77 MB\s*free on the disk/, "a gain the free space would not show");
      assert.equal(await disk.locator(".cl-diskbar").count(), 0);
      await bigFiles(page);
      assert.equal(await disk.locator(".cl-diskbar .gain").count(), 1);
      assert.match(await disk.locator(".cl-diskbar").getAttribute("aria-label"), /Free space before .+, after .+/);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("2.0: for a first visit", () => {
  test("before the first analysis the overview says what is there and what follows", async () => {
    const { page, panel, errors, close } = await open("en", "desktop", "&unknown=1");
    try {
      const card = panel.locator(".card.first-run");
      assert.match(await card.locator("h2").textContent(), /The database has not been analyzed yet/);
      assert.match(await card.textContent(), /only reads and deletes nothing/);
      // framed like the other cards, also where the theme sets no primary colour
      assert.equal(await card.evaluate((e) => getComputedStyle(e).borderTopStyle), "solid");
      await card.locator("button.primary").click();
      await page.waitForTimeout(200);
      assert.equal(await page.evaluate(() => window.__calls.filter((c) => c.type === "storage_manager/analyze").length), 1);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("with an analysis the first-visit card is gone; the effect chart keeps its labels small", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      assert.equal(await panel.locator(".card.first-run").count(), 0);
      await tab(page, panel, "database");
      const label = panel.locator("svg.chart.window text.ax").first();
      await label.waitFor();
      const height = await label.evaluate((el) => el.getBoundingClientRect().height);
      assert.ok(height < 18, `axis label ${height}px high`);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("2.0: rules only where Home Assistant knows the integration", () => {
  test("entities without a registry entry get no integration rule (found on a real instance)", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await page.evaluate(() => {
        for (const r of window.__fixtures.entities.rows) if (r.integration === "statistics") r.integration = null;
      });
      await tab(page, panel, "rules");
      await tab(page, panel, "database");
      await page.evaluate(() => document.querySelector("storage-manager-panel")._loadEntities());
      const fill = panel.locator("#sec-fill");
      // the rows of no integration are grouped by their domain: no rule for that
      await fill.locator("g.tm[aria-label^='Sensor']").click();
      assert.equal(await fill.locator(".crumbs + label.group-rule, .crumbs ~ label.group-rule").count(), 0);
      await tab(page, panel, "rules");
      await panel.locator("#sec-keep .chip", { hasText: "Integrations" }).click();
      const options = (await panel.locator("#sec-keep .keep-row .name").allTextContents()).map((x) => x.trim());
      assert.ok(options.length > 1);
      assert.ok(!options.includes("Sensor"), options.join(", "));
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("2.0: Home Assistant's own measurement after the analysis", () => {
  test("the database page says the sizes are as Home Assistant measures them", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await page.evaluate(() => { window.__fixtures.entities.sizes_from_recorder = true; });
      await tab(page, panel, "database");
      await page.evaluate(() => document.querySelector("storage-manager-panel")._loadEntities());
      await page.waitForTimeout(200);
      assert.match(await panel.locator(".db-head").textContent(), /Sizes as Home Assistant measures them itself/);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("2.3: the Database tab in order, and the page for long-term data", () => {
  const connect = (page) => page.evaluate(async () => {
    const host = document.querySelector("storage-manager-panel");
    await host._ws("influx_connect", { url: "http://192.0.2.10:8086", database: "ha", copy: false });
    await host._loadInflux(true);
  });
  const place = (page) => page.evaluate(() => {
    const host = document.querySelector("storage-manager-panel");
    return [host._tab, host._page, location.hash, host.renderRoot.activeElement?.id];
  });

  for (const viewport of ["phone", "desktop"])
    test(`what needs a look on top, the lines to the rest at the end (${viewport})`, async () => {
      const { page, panel, errors, close } = await open("en", viewport);
      try {
        await tab(page, panel, "database");
        await panel.locator("#sec-heat").waitFor();
        const ids = () => page.evaluate(() => [...document.querySelector("storage-manager-panel").renderRoot.querySelectorAll("main section[id], main #to-longterm, main .obsolete, main .db-head")].map((x) => x.id || x.classList[0] + x.classList[1]));
        const all = await ids();
        const at = (id) => all.findIndex((x) => x.includes(id));
        for (const [a, b] of [["sec-health", "db-head"], ["sec-fill", "sec-entities"], ["sec-entities", "sec-effect"], ["sec-effect", "sec-heat"], ["sec-health", "sec-rescue"], ["sec-rescue", "sec-fill"], ["sec-heat", "to-longterm"]])
          assert.ok(at(a) >= 0 && at(a) < at(b), `${a} before ${b}: ${all}`);
        // nothing to look at: the same checks are one line at the end, a gap in the statistics is still named
        await page.evaluate(() => {
          const host = document.querySelector("storage-manager-panel");
          const next = structuredClone(host._health);
          for (const c of next.database.checks) Object.assign(c, c.key === "statistics" ? { status: "info", values: { count: 0, items: [], gaps: c.values.gaps } } : { status: "ok", values: {} });
          next.database.status = "ok";
          host._state.setHealth(next);
        });
        await until(() => panel.locator(".db-look #sec-health").count(), 0, "no finding on top");
        assert.match(await panel.locator(".all-settings #sec-health").textContent(), /Gap in the statistics: 5 hours/);
        assert.deepEqual(errors, []);
      } finally {
        await close();
      }
    });

  test("outdated rows: what happens to them, and no deleting in a damaged database", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      await page.evaluate(() => Object.assign(window.__fixtures.overview.data.database, { obsolete: { states: 5000, events: 20, bytes: 9e6, keep_days: 10 } }));
      await page.evaluate(() => document.querySelector("storage-manager-panel")._loadOverview());
      await tab(page, panel, "database");
      const line = panel.locator(".obsolete");
      assert.match(await line.textContent(), /5,020.*older than 10 days.*next nightly cleanup/s);
      assert.equal(await line.locator(".warn-text").count(), 0);
      assert.ok(await line.locator("button").isEnabled());
      await page.evaluate(async () => {
        const data = window.__fixtures.overview.data;
        data.recorder.effective_settings = { ...data.recorder.effective_settings, auto_purge: false };
        await document.querySelector("storage-manager-panel")._loadOverview();
      });
      assert.match(await line.locator(".warn-text").textContent(), /nightly cleanup is off/);
      await page.evaluate(async () => {
        window.__fixtures.overview.data.database.integrity = { ...window.__fixtures.overview.data.database.integrity, result: "corrupt" };
        await document.querySelector("storage-manager-panel")._loadOverview();
      });
      assert.ok(await line.locator("button").isDisabled(), "no cleanup in a damaged database");
      assert.ok(await panel.locator(".orphan-line .btn.danger").isDisabled(), "nor of the deleted entities");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("on a phone the map leads to the rule of an integration and to a device's entities", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      await tab(page, panel, "database");
      const fill = panel.locator("#sec-fill");
      assert.ok((await fill.locator("svg.treemap").boundingBox()).height < 260, "flat enough to see the list with it");
      // the list names the colours of the map
      const same = await page.evaluate(() => {
        const root = document.querySelector("storage-manager-panel").renderRoot;
        const paint = (el, what) => getComputedStyle(el)[what];
        return [paint(root.querySelector("#sec-fill .fill-dot"), "backgroundColor"), paint(root.querySelector("#sec-fill g.tm rect"), "fill")];
      });
      assert.equal(same[0], same[1]);
      const few = await fill.locator(".fill-top li").count();
      await fill.locator(".chart-more").click();
      assert.ok((await fill.locator(".fill-top li").count()) > few, "the small ones too");
      await fill.locator(".fill-top button").first().click();
      await fill.locator(".fill-ents li").first().waitFor();
      assert.ok(await fill.locator(".group-rule, .rule-line, select").count(), "the rule for the integration");
      assert.ok(await fill.locator(".fill-ents select").count(), "how long each entity stays");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("jumps and links open the page, Back and its own way out leave it", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      await tab(page, panel, "database");
      await connect(page);
      await panel.locator("#to-longterm").click();
      await panel.locator("#sec-influx").waitFor();
      assert.deepEqual(await place(page), ["database", "longterm", "#longterm", "longterm-title"]);
      assert.equal(await panel.locator('nav.tabs [aria-current="page"]').textContent(), "Database");
      assert.equal(await panel.locator("#sec-fill").count(), 0);
      await page.goBack();
      await panel.locator("#sec-fill").waitFor();
      assert.deepEqual((await place(page)).slice(0, 3), ["database", "", "#database"]);
      await page.goForward();
      await panel.locator("#sec-influx").waitFor();
      await panel.locator(".page-back").click();
      assert.deepEqual(await place(page), ["database", "", "#database", "to-longterm"], "back at the line it came from");

      // from any other area, each to its own line, which opens
      await page.evaluate(() => { window.__grafana = { ...window.__grafana, influx: true }; });
      await page.evaluate(() => document.querySelector("storage-manager-panel")._loadGrafana());
      for (const key of ["influx", "influx-archive", "grafana", "influx-copy", "influx-setup", "influx-list"]) {
        await tab(page, panel, "rules");
        await page.evaluate((k) => document.querySelector("storage-manager-panel")._goTo(k), key);
        assert.deepEqual(await place(page), ["database", "longterm", "#longterm", `sec-${key}`]);
        if (key !== "influx") assert.equal(await panel.locator(`#sec-${key} .fold-toggle`).first().getAttribute("aria-expanded"), "true", key);
      }
      // and those of the Database tab lead back from the page
      await page.evaluate(() => document.querySelector("storage-manager-panel")._goTo("health"));
      assert.deepEqual(await place(page), ["database", "", "#database", "sec-health"]);
      assert.ok(await panel.locator("#sec-health .hs-part").count(), "opened");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("trouble with the long-term data shows in its line", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      await tab(page, panel, "database");
      const line = panel.locator("#to-longterm");
      assert.match(await line.textContent(), /Keep values for years/);
      await connect(page);
      assert.match(await line.textContent(), /InfluxDB/);
      assert.equal(await line.locator(".warn-text").count(), 0);
      await page.evaluate(async () => {
        window.__influx.server.error = "unreachable";
        await document.querySelector("storage-manager-panel")._loadInflux();
      });
      assert.match(await line.locator(".warn-text").textContent(), /InfluxDB: Problem/);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("search and filter all: the list starts on the screen, wherever its button was", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      await tab(page, panel, "database");
      const button = panel.locator(".big-all");
      await panel.locator("#sec-heat").waitFor();
      await button.evaluate((el) => el.scrollIntoView({ block: "center" }));
      await button.click();
      const top = () => panel.locator("#sec-entities").evaluate((el) => el.getBoundingClientRect().top);
      await until(async () => { const y = await top(); return y > -20 && y < 250; }, true, "the start of the list is to be seen");
      await page.waitForTimeout(1200);
      assert.ok((await top()) > -20 && (await top()) < 250, "and stays");
      assert.equal((await place(page))[3], "sec-entities");
      assert.ok(await panel.locator("#sec-entities input[type=search]").count(), "with its search");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("every line with a warning stands on top, and goes back to the end", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      const set = (auto) => page.evaluate(async (auto_purge) => {
        const data = window.__fixtures.overview.data;
        data.database.obsolete = { states: 5000, events: 20, bytes: 9e6, keep_days: 10 };
        data.recorder.effective_settings = { ...data.recorder.effective_settings, auto_purge };
        await document.querySelector("storage-manager-panel")._loadOverview();
      }, auto);
      await set(true);
      await tab(page, panel, "database");
      await panel.locator("#sec-heat").waitFor();
      assert.equal(await panel.locator(".all-settings .obsolete").count(), 1, "deleted tonight: nothing to look at");
      assert.equal(await panel.locator(".db-look #sec-rescue").count(), 1, "a damaged copy was found");
      await set(false);
      await until(() => panel.locator(".db-look .obsolete").count(), 1, "nothing deletes them");
      await connect(page);
      assert.equal(await panel.locator(".all-settings #to-longterm").count(), 1);
      await page.evaluate(async () => {
        window.__influx.server.error = "unreachable";
        await document.querySelector("storage-manager-panel")._loadInflux();
      });
      await until(() => panel.locator(".db-look #to-longterm").count(), 1, "InfluxDB in trouble");
      // each of them once
      for (const id of ["#sec-health", ".obsolete", "#sec-rescue", "#to-longterm"]) assert.equal(await panel.locator(id).count(), 1, id);
      assert.deepEqual(await axe(page, "main"), []);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("a damaged database is red and named a problem, also folded", async () => {
    const { page, panel, errors, close } = await open("en", "desktop", "&theme=dark");
    try {
      await tab(page, panel, "database");
      await panel.locator(".db-look").waitFor();
      assert.equal(await panel.locator(".db-look.bad").count(), 0, "a warning only");
      await page.evaluate(() => {
        const host = document.querySelector("storage-manager-panel");
        const next = structuredClone(host._health);
        Object.assign(next.database.checks.find((c) => c.key === "integrity"), { status: "error" });
        next.database.status = "error";
        host._state.setHealth(next);
      });
      const toggle = panel.locator(".db-look.bad #sec-health .fold-toggle");
      await toggle.waitFor();
      await toggle.click();
      assert.equal(await toggle.getAttribute("aria-expanded"), "false");
      assert.match(await toggle.locator(".warn-text.bad").textContent(), /^Problem: /);
      assert.deepEqual(await axe(page, "main"), []);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("the line names what the page behind it warns of", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      await tab(page, panel, "database");
      await connect(page);
      const line = panel.locator("#to-longterm");
      const warns = (change) => page.evaluate(async (change) => {
        const host = document.querySelector("storage-manager-panel");
        const was = [host._influx, host._influxList, host._influxListFailed];
        const yaml = { readable: true, filter: { include: { domains: [], entity_globs: [], entities: [] }, exclude: { domains: [], entity_globs: [], entities: [] } }, gone: [], connection: "same" };
        host._influx = { ...host._influx, yaml: { ...yaml, ...change.yaml }, server: { ...host._influx.server, ...change.server }, copy: { ...host._influx.copy, ...change.copy }, choice: { ...host._influx.choice, ...change.choice } };
        if (change.list) host._influxList = { ...host._influxList, state: change.list };
        if (change.failed) [host._influxList, host._influxListFailed] = [undefined, true];
        await host.updateComplete;
        const text = host.renderRoot.querySelector("#to-longterm .warn-text")?.textContent || "";
        [host._influx, host._influxList, host._influxListFailed] = was;
        await host.updateComplete;
        return text;
      }, change);
      assert.equal(await warns({}), "");
      assert.equal(await warns({ yaml: { connection: "taken_over" } }), "", "only informs");
      for (const change of [
        { yaml: { readable: false } }, { yaml: { gone: ["sensor.away"] } }, { yaml: { connection: "other" } },
        { list: "unreadable" }, { list: "refused" }, { failed: true }, { server: { keeps: 30 * 86400 }, copy: { on: true } },
        { choice: { state: "by_hand" } }, { choice: { state: "packages" } },
      ]) assert.match(await warns(change), /InfluxDB: Problem/, JSON.stringify(change));
      // and its line on the page carries the mark too
      for (const state of ["by_hand", "packages"]) {
        await page.evaluate(async (state) => {
          const host = document.querySelector("storage-manager-panel");
          host._influx = { ...host._influx, choice: { ...host._influx.choice, state } };
          await host._openLongterm();
        }, state);
        assert.equal(await panel.locator("#sec-influx-setup .fold-toggle .warn-text").count(), 1, state);
        await panel.locator(".page-back").click();
      }
      // without the copy a time set on the server is a choice: said, not warned of
      await page.evaluate(async () => { window.__influx.server.keeps = 30 * 86400; await document.querySelector("storage-manager-panel")._loadInflux(); });
      assert.match(await line.textContent(), /InfluxDB \(Kept: 30 days\)/);
      assert.equal(await line.locator(".warn-text").count(), 0);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("no bars without the copy, and looking again comes first while InfluxDB is away", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      await tab(page, panel, "database");
      await connect(page);
      await panel.locator("#to-longterm").click();
      await panel.locator(".long-state").waitFor();
      const set = (copy, away_since) => page.evaluate(async ([copy, away_since]) => {
        const host = document.querySelector("storage-manager-panel");
        host._influx = { ...host._influx, away_since, copy: { ...host._influx.copy, ...copy } };
        host._grafana = { influx: true, ready: { entity: "sensor.a", url: "http://192.0.2.11:3000" } };
        await host.updateComplete;
      }, [copy, away_since]);
      const first = 1735689600;
      await set({ on: true, first, since: first, checked_at: first }, null);
      assert.equal(await panel.locator(".long-state .influx-spans").count(), 1);
      assert.match(await panel.locator(".long-open").getAttribute("class"), /primary/);
      await set({ on: false, first, since: null, checked_at: null }, first);
      assert.equal(await panel.locator(".influx-spans").count(), 0, "what was copied is still there: no empty bar");
      assert.match(await panel.locator(".influx-again").getAttribute("class"), /primary/);
      assert.doesNotMatch(await panel.locator(".long-open").getAttribute("class"), /primary/);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("the two charts name their buttons apart, and a phone says why it lists no entities", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      await tab(page, panel, "database");
      await panel.locator("#sec-heat").waitFor();
      const names = await panel.locator(".db-charts .chart-more").evaluateAll((all) => all.map((b) => b.getAttribute("aria-label")));
      assert.equal(new Set(names).size, 2);
      for (const name of names) assert.match(name, /^Who wrote\?/);
      await page.evaluate(() => {
        const host = document.querySelector("storage-manager-panel");
        host._state.setEntities({ ...host._entities, rows: host._entities.rows.map((r) => ({ ...r, top: false })) });
      });
      await until(async () => /No entity stands out/.test(await panel.locator("#sec-entities").textContent()), true, "says so");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  for (const viewport of ["phone", "desktop"])
    test(`the page reads well, light and dark (${viewport})`, async () => {
      for (const theme of ["light", "dark"]) {
        const { page, panel, errors, close } = await open("de", viewport, `&theme=${theme}`);
        try {
          await tab(page, panel, "database");
          await page.addScriptTag({ content: AXE });
          assert.deepEqual(await axe(page, "main"), [], `the tab ${theme}`);
          await connect(page);
          await page.evaluate(() => document.querySelector("storage-manager-panel")._openLongterm());
          assert.deepEqual(await axe(page, "main"), [], `folded ${theme}`);
          await page.evaluate(() => window.__longterm());
          assert.deepEqual(await axe(page, "main"), [], `open ${theme}`);
          await noOverflow(page, `long-term ${theme}`);
          assert.deepEqual(errors, []);
        } finally {
          await close();
        }
      }
    });
});

describe("2.0: when is data written", () => {
  test("a week by 24 hours, the busiest hour marked; a field shows who wrote then", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await tab(page, panel, "database");
      const heat = panel.locator("#sec-heat");
      await heat.waitFor();
      assert.equal(await heat.locator("rect").count(), 7 * 24);
      assert.equal(await heat.locator("rect.heat-none").count(), 13);
      assert.equal(await heat.locator("rect.peak").count(), 1);
      const peak = await page.evaluate(() => window.__fixtures.write_heatmap.peak.start);
      // named in Home Assistant's time zone (UTC here), like the grid, whatever the browser's
      const clock = await page.evaluate((ts) => new Intl.DateTimeFormat("en", { hour: "numeric", minute: "2-digit", timeZone: "UTC" }).format(new Date(ts * 1000)), peak);
      assert.ok((await heat.locator("svg").getAttribute("aria-label")).includes(`Most at Sat, Dec 12, ${clock}`), clock);
      await heat.locator(".chart-more").click();
      await heat.locator("button", { hasText: "Who wrote in the busiest hour?" }).click();
      await page.waitForTimeout(200);
      let asked = await page.evaluate(() => window.__calls.filter((c) => c.type === "storage_manager/writers").pop());
      assert.deepEqual([asked.start, asked.end], [peak, peak + 3600]);
      // any other hour by its field
      await heat.locator("rect.heat-cell").first().click();
      await page.waitForTimeout(200);
      asked = await page.evaluate(() => window.__calls.filter((c) => c.type === "storage_manager/writers").pop());
      const first = await page.evaluate(() => window.__fixtures.write_heatmap.days[0].starts[0]);
      assert.equal(asked.start, first);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("2.0: the statistics check and a statistic to its successor", () => {
  test("problems per statistic, hours Home Assistant did not run, and the move with a preview", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await tab(page, panel, "database");
      await unfold(page, "health");
      const row = panel.locator("#sec-health .hs-part.warning", { hasText: "sensor.old_energy_meter" });
      await row.waitFor();
      const text = await row.textContent();
      assert.match(text, /Unit changed: W → kW/);
      assert.match(text, /Statistics: 44 problems/);
      assert.match(text, /Sensor deleted\. A new one can take over/);
      // where Home Assistant asks for a choice, the button leads there
      assert.equal(await row.locator("li", { hasText: "sensor.boiler_power" }).locator("button").textContent(), "Settle the unit");
      // a statistic whose sensor is only disabled or not loaded is not offered for moving
      const disabled = panel.locator(".stat-issues li", { hasText: "sensor.disabled_plug_energy" });
      assert.equal(await disabled.locator("button").count(), 0);
      assert.match(await disabled.textContent(), /disabled or not loaded\. On purpose\?/);
      assert.match(text, /41 more/);
      const gap = panel.locator("#sec-health .hs-part.gap");
      assert.match(await gap.textContent(), /Gap in the statistics: 5 hours/);
      assert.equal(await gap.locator(".hs-days i").count(), 30);
      const marked = await page.evaluate((lang) => { const s = window.__fixtures.health.database.checks.find((c) => c.key === "statistics").values.gaps.spans[0]; const day = (ts) => new Date(ts * 1000).toLocaleDateString(lang); return day(s.start) === day(s.end - 1) ? 1 : 2; }, "en");
      assert.equal(await gap.locator(".hs-days i.gap").count(), marked, "the day of the gap is marked");
      await row.locator("button", { hasText: "Choose successor" }).click();
      const dialog = panel.locator("sm-dialog .dialog");
      await dialog.waitFor();
      const confirm = dialog.locator("button.primary");
      assert.equal(await confirm.isDisabled(), true, "nothing chosen yet");
      // a successor whose hours overlap: said why, cannot be confirmed
      await dialog.locator("label", { hasText: "Heat pump energy" }).click();
      await page.waitForTimeout(200);
      assert.match(await dialog.textContent(), /Both have values for the same hours/);
      assert.equal(await confirm.isDisabled(), true);
      await dialog.locator("label", { hasText: "Energy meter (new)" }).click();
      await page.waitForTimeout(200);
      const preview = await dialog.textContent();
      assert.match(preview, /go in front of those of sensor.energy_meter_new/);
      assert.match(preview, /runs on from 15,234(\.5)? kWh/);
      assert.match(preview, /The Energy dashboard still uses sensor.old_energy_meter/);
      assert.equal(await confirm.isDisabled(), false);
      await confirm.click();
      await page.waitForTimeout(300);
      const moves = await page.evaluate(() => window.__calls.filter((c) => c.type === "storage_manager/move_statistic" && !c.dry_run));
      assert.equal(moves.length, 1);
      assert.equal(moves[0].target, "sensor.energy_meter_new");
      // what the preview showed goes along: the backend refuses if the move changed meanwhile
      assert.deepEqual(moves[0].expect, { mode: "merge", adjustment: 15234.5 });
      assert.match(await panel.locator(".toast").textContent(), /Statistic moved to sensor.energy_meter_new/);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("2.0: the cleanup summary's disk bar", () => {
  test("used, freed and free are drawn, also where the theme sets no secondary colour", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await tab(page, panel, "cleanup");
      await bigFiles(page);
      const used = panel.locator(".cl-diskbar .used");
      await used.waitFor();
      assert.notEqual(await used.evaluate((e) => getComputedStyle(e).backgroundColor), "rgba(0, 0, 0, 0)");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("2.0: a slow preview does not overwrite the one picked last", () => {
  test("the answer for an earlier pick is dropped", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      const shown = await page.evaluate(async () => {
        const el = document.querySelector("storage-manager-panel");
        const ws = el._ws.bind(el);
        el._ws = async (type, msg) => {
          // the first pick answers late
          if (type === "move_statistic" && msg.target === "sensor.heat_pump_energy") await new Promise((r) => setTimeout(r, 300));
          return ws(type, msg);
        };
        const slow = el._pickMove("sensor.old_energy_meter", "sensor.heat_pump_energy");
        await el._pickMove("sensor.old_energy_meter", "sensor.energy_meter_new");
        await slow;
        return el._movePreview.target;
      });
      assert.equal(shown, "sensor.energy_meter_new");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});


describe("2.0: refusals, lost answers and the emergency server text", () => {
  test("a reload refusal marks nothing as run and says so in the panel's words", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await page.evaluate(async () => {
        window.__refuse = { clean: "not_loaded" };
        await document.querySelector("storage-manager-panel")._clean(["orphans"], { entity_ids: ["sensor.x"] });
      });
      const card = panel.locator(".card.run");
      await card.waitFor();
      const marks = await card.locator("ol.run-steps li").evaluateAll((els) => els.map((e) => e.className));
      assert.ok(marks.every((c) => c === "not"), `${marks}`);
      assert.match(await card.textContent(), /Storage Manager is reloading/);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("a lost answer whose activity shows a failure is not called ran", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await page.evaluate(async () => {
        window.__loseAnswer = "clean";
        window.__lostDetails = { failed: "disk gone" };
        await document.querySelector("storage-manager-panel")._clean(["orphans"], { entity_ids: ["sensor.x"] });
      });
      const card = panel.locator(".card.run");
      await card.waitFor();
      const title = await card.locator("h2").textContent();
      assert.doesNotMatch(title, /Cleanup ran/);
      assert.match(title, /Cleanup failed/);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("the emergency path on another machine or disk", async () => {
    const { page, panel, errors, close } = await open("en", "desktop", "&emergency=1");
    try {
      await page.evaluate(async () => {
        window.__fixtures.emergency_plan.server = true;
        const p = document.querySelector("storage-manager-panel");
        p._emergency = await p._ws("emergency_plan");
      });
      const card = panel.locator("section.emergency");
      await card.waitFor();
      assert.match(await card.textContent(), /on another machine or disk: deleting there frees no space here/);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("2.0: GUI Recorder's exclusions are checked before the import", () => {
  test("the preview groups them, ticks the safe ones and imports only what is ticked", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await page.evaluate(async () => {
        const f = window.__fixtures;
        f.overview.gui_recorder = true;
        f.overview.gui_recorder_imported = false;
        f.gui_recorder_preview = { items: [
          { entity_id: "sensor.energy_total", group: "record", reasons: ["energy"] },
          { entity_id: "sensor.noise", group: "take", reasons: [] },
          { entity_id: "sensor.unread", group: "unknown", reasons: [] },
          { entity_id: "sensor.gone", group: "gone", reasons: [] },
        ] };
        f.import_gui_recorder = { imported: 2, restart_required: false };
        return document.querySelector("storage-manager-panel")._loadOverview();
      });
      await tab(page, panel, "database");
      await panel.locator(".banner button", { hasText: "Import" }).click();
      const dialog = panel.locator(".dialog");
      await dialog.waitFor();
      assert.match(await dialog.textContent(), /Nothing is deleted/);
      assert.match(await dialog.textContent(), /Better recorded again: 1/);
      assert.match(await dialog.textContent(), /the Energy dashboard needs it/);
      assert.match(await dialog.textContent(), /Entities that no longer exist \(not imported\): 1/);
      const box = (id) => dialog.locator("label.check-line", { hasText: id }).locator("input");
      assert.equal(await box("sensor.energy_total").isChecked(), false, "not ticked: it is needed");
      const named = await dialog.locator('div[role="group"]').evaluateAll((uls) => uls.map((u) => u.getRootNode().getElementById(u.getAttribute("aria-labelledby"))?.textContent));
      assert.deepEqual(named, ["Better recorded again: 1", "Nothing speaks against it: 1", "Use cannot be read right now: 1"]);
      assert.equal(await box("sensor.noise").isChecked(), true);
      assert.equal(await box("sensor.unread").isChecked(), true, "as GUI Recorder had it");
      const confirm = dialog.locator(".actions .btn.primary");
      assert.equal((await confirm.textContent()).trim(), "Import (2)");
      // axe on the open dialog
      await page.addScriptTag({ content: AXE });
      const found = await page.evaluate(async () => {
        const box = document.querySelector("storage-manager-panel").shadowRoot.querySelector(".dialog");
        const result = await window.axe.run(box, { resultTypes: ["violations"], rules: { "color-contrast": { enabled: false } } });
        return result.violations.map((v) => `${v.id}: ${v.nodes.length}`);
      });
      assert.deepEqual(found, [], "axe on the import preview");
      // a step without a text of its own never shows its internal name in the busy line
      const busy = await page.evaluate(() => {
        const p = document.querySelector("storage-manager-panel");
        return [p._busyText("gui_preview"), p._busyText("kinds")];
      });
      assert.deepEqual(busy, ["Checking GUI Recorder's exclusions", "a change"]);
      // ticking changes the count in place, the focus stays on the box
      await box("sensor.unread").focus();
      await page.keyboard.press("Space");
      assert.equal((await confirm.textContent()).trim(), "Import (1)");
      assert.equal(await panel.evaluate((el) => el.shadowRoot.activeElement?.closest("label")?.textContent.includes("sensor.unread")), true);
      await box("sensor.noise").uncheck();
      assert.equal(await confirm.isDisabled(), true, "nothing ticked: nothing to import");
      await box("sensor.noise").check();
      await confirm.click();
      await panel.locator(".dialog", { hasText: "GUI Recorder imported" }).waitFor();
      const sent = await page.evaluate(() => window.__calls.filter((c) => c.type === "storage_manager/import_gui_recorder"));
      assert.deepEqual(sent.map((c) => c.entity_ids), [["sensor.noise"]]);
      // each group is a named group for a screen reader
      await panel.locator(".dialog .actions .btn.primary").click();
      await page.evaluate(() => {
        window.__fixtures.gui_recorder_preview = { items: [
          { entity_id: "sensor.gone", group: "gone", reasons: [] },
          { entity_id: "sensor.mine", group: "already", reasons: [] },
        ] };
        return document.querySelector("storage-manager-panel")._importGuiRecorder();
      });
      await panel.locator(".dialog", { hasText: "Check GUI Recorder" }).waitFor();
      // nothing left to choose: one button hides the notice (imports nothing)
      const hide = panel.locator(".dialog .actions .btn.primary");
      assert.equal((await hide.textContent()).trim(), "Hide this notice");
      assert.equal(await hide.isDisabled(), false);
      await hide.click();
      const again = await page.evaluate(() => window.__calls.filter((c) => c.type === "storage_manager/import_gui_recorder").map((c) => c.entity_ids));
      assert.deepEqual(again, [["sensor.noise"], []]);
      // only hidden: no "0 imported" message
      assert.equal(await panel.locator(".dialog").count(), 0);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("2.0: switching over from DB Storage Manager and RS DB Hygiene Manager", () => {
  test("DB Storage Manager's rules are judged; the ticked ones go through the usual apply preview", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await page.evaluate(async () => {
        const f = window.__fixtures;
        f.overview.db_storage_manager = true;
        f.overview.db_storage_imported = false;
        f.db_storage_preview = {
          keep_days: 10,
          statistics: { stats_months: 12, energy_months: null, own: false },
          items: [
            { entity_id: "sensor.chart", days: 3, tier: "3", group: "keep", reasons: ["history"] },
            { entity_id: "sensor.weather_forecast_blob", days: 2, tier: "3", group: "take", reasons: [] },
            { entity_id: "sensor.month", days: 30, tier: null, group: "longer", reasons: [] },
          ],
        };
        f.import_db_storage = { retention: { "sensor.weather_forecast_blob": "3" }, imported: 1, statistics: false };
        f.migration_seen = { ok: true };
        f.apply_preview = { ...f.apply_preview, overrides: ["sensor.weather_forecast_blob"] };
        return document.querySelector("storage-manager-panel")._loadOverview();
      });
      await tab(page, panel, "database");
      await panel.locator(".banner", { hasText: "DB Storage Manager is installed" }).locator("button").click();
      const dialog = panel.locator(".dialog");
      await dialog.waitFor();
      const text = await dialog.textContent();
      assert.match(text, /rounds each rule up to its next tier/);
      assert.match(text, /days: 2 → 3 days/);
      assert.match(text, /a card shows more days/);
      assert.match(text, /all statistics \(months: 12\), energy statistics \(no limit\)/);
      assert.match(text, /Longer than 7 days or no shorter than the standard \(not imported\): 1/);
      const box = (what) => dialog.locator("label.check-line", { hasText: what }).locator("input");
      assert.equal(await box("sensor.chart").isChecked(), false, "it reads longer: not ticked");
      assert.equal(await box("sensor.weather_forecast_blob").isChecked(), true);
      const confirm = dialog.locator(".actions .btn.primary");
      assert.equal((await confirm.textContent()).trim(), "Import (2)", "one rule and the statistics limits");
      await page.addScriptTag({ content: AXE });
      const found = await page.evaluate(async () => {
        const el = document.querySelector("storage-manager-panel").shadowRoot.querySelector(".dialog");
        const result = await window.axe.run(el, { resultTypes: ["violations"], rules: { "color-contrast": { enabled: false } } });
        return result.violations.map((v) => `${v.id}: ${v.nodes.length}`);
      });
      assert.deepEqual(found, [], "axe on the preview");
      await box("Import the limits").uncheck();
      assert.equal((await confirm.textContent()).trim(), "Import (1)");
      await confirm.click();
      // the tier is not set by the import: the usual preview of what goes, with backup and Undo
      const apply = panel.locator(".dialog", { hasText: "Shorten the history of 1 entity?" });
      await apply.waitFor();
      assert.match(await apply.textContent(), /Of these, 1 sets aside a rule for several entities/);
      const calls = (what) => page.evaluate((w) => window.__calls.filter((c) => c.type === `storage_manager/${w}`), what);
      const sent = await calls("import_db_storage");
      assert.deepEqual(sent.map((c) => [c.entity_ids, c.statistics]), [[["sensor.weather_forecast_blob"], false]]);
      assert.deepEqual((await calls("apply_preview")).map((c) => c.retention), [{ "sensor.weather_forecast_blob": "3" }]);
      assert.deepEqual(await calls("migration_seen"), [], "the notice stays until the tiers are applied");
      await apply.locator(".actions .btn.primary").click();
      await panel.locator(".dialog", { hasText: "DB Storage Manager imported" }).waitFor();
      const applied = await calls("apply");
      assert.equal(applied.length, 1);
      assert.equal(applied[0].purge_now, true);
      assert.deepEqual(applied[0].retention, { "sensor.weather_forecast_blob": "3" });
      assert.deepEqual((await calls("migration_seen")).map((c) => c.source), ["db_storage_manager"]);
      const busy = await page.evaluate(() => document.querySelector("storage-manager-panel")._busyText("db_storage_preview"));
      assert.equal(busy, "Checking DB Storage Manager's rules");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("DB Storage Manager: a stopped apply keeps the draft, and another apply does not finish the switch-over", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await page.evaluate(async () => {
        const f = window.__fixtures;
        f.overview.db_storage_manager = true;
        f.overview.db_storage_imported = false;
        f.db_storage_preview = {
          keep_days: 10,
          statistics: { stats_months: null, energy_months: null, own: false },
          items: [
            { entity_id: "sensor.weather_forecast_blob", days: 2, tier: "3", group: "take", reasons: [] },
            // not in the entity list (disabled, no state): it still gets its tier
            { entity_id: "sensor.not_listed", days: 1, tier: "1", group: "take", reasons: [] },
          ],
        };
        f.import_db_storage = { retention: { "sensor.weather_forecast_blob": "3", "sensor.not_listed": "1" }, imported: 2, statistics: false };
        f.migration_seen = { ok: true };
        window.__answers.apply = { ...window.__answers.apply, blocked: { reason: "corrupt", detail: "" } };
        return document.querySelector("storage-manager-panel")._loadOverview();
      });
      await tab(page, panel, "database");
      await panel.locator(".banner", { hasText: "DB Storage Manager is installed" }).locator("button").click();
      await panel.locator(".dialog .actions .btn.primary").click();
      const preview = panel.locator(".dialog", { has: page.locator(".change") });
      await preview.waitFor();
      assert.equal(await preview.locator(".change").count(), 2);
      await preview.locator(".actions .btn").last().click();
      await page.waitForFunction(() => window.__calls.some((c) => c.type === "storage_manager/apply"));
      await page.waitForFunction(() => document.querySelector("storage-manager-panel")._working == null);
      const calls = (what) => page.evaluate((w) => window.__calls.filter((c) => c.type === `storage_manager/${w}`), what);
      assert.deepEqual((await calls("apply"))[0].retention, { "sensor.weather_forecast_blob": "3", "sensor.not_listed": "1" });
      const state = () => page.evaluate(() => {
        const p = document.querySelector("storage-manager-panel");
        return { draft: [...p._draft.keys()].sort(), pending: !!p._afterApply };
      });
      assert.deepEqual(await state(), { draft: ["sensor.not_listed", "sensor.weather_forecast_blob"], pending: true }, "nothing changed: the draft stays");
      const toast = await page.evaluate(() => document.querySelector("storage-manager-panel")._toast);
      assert.match(String(toast), /Nothing was changed/);
      // an apply without the imported tiers does not finish the switch-over
      await page.evaluate(async () => {
        window.__answers.apply = { ...window.__answers.apply, blocked: null };
        const p = document.querySelector("storage-manager-panel");
        p._state.close();
        await p._sendApply({ retention: { "sensor.plug_uptime": "7" }, excluded: {}, purge_now: true, expect: [] });
      });
      assert.deepEqual(await calls("migration_seen"), []);
      assert.deepEqual(await state(), { draft: ["sensor.not_listed", "sensor.weather_forecast_blob"], pending: true }, "what else is planned goes on waiting");
      assert.equal(await panel.locator(".dialog", { hasText: "DB Storage Manager imported" }).count(), 0);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("RS DB Hygiene Manager: a warning before removing it, until it was read", async () => {
    const { page, panel, errors, close } = await open("de", "desktop");
    try {
      await page.evaluate(async () => {
        const f = window.__fixtures;
        f.overview.rs_db_hygiene = true;
        f.overview.rs_db_hygiene_seen = false;
        f.overview.data.recorder.effective_settings = { ...f.overview.data.recorder.effective_settings, purge_keep_days: 3650, auto_purge: false };
        f.migration_seen = { ok: true };
        return document.querySelector("storage-manager-panel")._loadOverview();
      });
      await tab(page, panel, "database");
      const banner = panel.locator(".banner", { hasText: "RS DB Hygiene Manager ist installiert" });
      await banner.waitFor();
      const text = await banner.textContent();
      assert.match(text, /löscht in der Nacht danach allen älteren Verlauf, ohne Backup \(Langzeitstatistiken bleiben\)/);
      assert.match(text, /Am sichersten lässt du beide Zeilen stehen/);
      assert.match(text, /Aufbewahrung, Tage: 3\.650; nächtliches Aufräumen aus/);
      await page.addScriptTag({ content: AXE });
      const found = await page.evaluate(async () => {
        const el = document.querySelector("storage-manager-panel").shadowRoot.querySelector(".rs-banner");
        const result = await window.axe.run(el, { resultTypes: ["violations"], rules: { "target-size": { enabled: true } } });
        return result.violations.map((v) => `${v.id}: ${v.nodes.length}`);
      });
      assert.deepEqual(found, [], "axe on the warning, contrast included");
      // the button leads to the recorder settings on the Rules page, opened
      await banner.locator("button", { hasText: "Zu den Recorder-Einstellungen" }).click();
      await panel.locator("#sec-settings").waitFor();
      assert.equal(await page.evaluate(() => document.querySelector("storage-manager-panel")._tab), "rules");
      assert.equal(await panel.locator("#sec-settings-body").count(), 1, "the section is open");
      await tab(page, panel, "database");
      await banner.locator("button", { hasText: "Verstanden" }).click();
      const sent = await page.evaluate(() => window.__calls.filter((c) => c.type === "storage_manager/migration_seen"));
      assert.deepEqual(sent.map((c) => c.source), ["rs_db_hygiene"]);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("2.0: use that cannot be read", () => {
  test("Cleanup says why it offers less, and only then", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await tab(page, panel, "cleanup");
      assert.equal(await panel.locator(".banner", { hasText: "cannot be read completely" }).count(), 0);
      await page.evaluate(async () => {
        const p = document.querySelector("storage-manager-panel");
        p._state.setOverview({ ...p._overview, data: { ...p._overview.data, usage_unknown: true } });
        await p.updateComplete;
      });
      assert.equal(await panel.locator(".banner", { hasText: "cannot be read completely" }).count(), 1);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("2.1: programs outside Home Assistant", () => {
  test("Cleanup and the recommendations name apps nobody can look into, and only then", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    const banner = panel.locator(".banner", { hasText: "cannot see which entities these apps use: Node-RED" });
    try {
      await tab(page, panel, "cleanup");
      assert.equal(await banner.count(), 0);
      await page.evaluate(async () => {
        const p = document.querySelector("storage-manager-panel");
        window.__fixtures.overview.data.usage_unseen = ["Node-RED"];
        await p._loadOverview();
        await p.updateComplete;
      });
      assert.equal(await banner.count(), 1);
      await tab(page, panel, "rules");
      assert.equal(await banner.count(), 1);
      // it does not stick to the text below, and hiding it asks for exactly these apps
      const gap = await banner.evaluate((el) => el.nextElementSibling.getBoundingClientRect().top - el.getBoundingClientRect().bottom);
      assert.ok(gap >= 8, `gap ${gap}`);
      await banner.getByRole("button", { name: /Hide/ }).click();
      await banner.waitFor({ state: "detached" });
      const sent = await page.evaluate(() => window.__calls.filter((c) => c.type === "storage_manager/hide_unseen"));
      assert.deepEqual(sent.map((c) => c.names), [["Node-RED"]]);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
  test("the detail sheet starts with what to do: the recommendation, the plan, or nothing", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      const show = (id) => page.evaluate((x) => document.querySelector("storage-manager-panel")._openDetail(x), id);
      await show("sensor.weather_forecast_blob");
      const top = panel.locator("sm-detail-sheet .ds-top");
      await top.waitFor();
      assert.match(await top.textContent(), /Recommended: 1 day instead of 10 days/);
      assert.match(await top.locator(".ds-sizes").getAttribute("aria-label"), /^Space: 18\.5 MB today, then about 2\.\d+ MB$/);
      assert.match(await top.textContent(), /Nothing is deleted until you tap “Apply” afterwards/);
      await top.locator("button.primary").click();
      assert.match(await top.textContent(), /Planned: 1 day instead of 10 days/);
      assert.equal(await page.evaluate(() => window.__calls.filter((c) => /apply/.test(c.type)).length), 0, "planning sends nothing");
      // another planned change goes with it: said before the click
      assert.doesNotMatch(await top.textContent(), /Planned changes in all/);
      await page.evaluate(() => { const p = document.querySelector("storage-manager-panel"); p._detail = undefined; p._setValue([p._rowById("sensor.noisy_power")], "7"); });
      await show("sensor.weather_forecast_blob");
      await top.waitFor();
      assert.match(await top.textContent(), /Planned changes in all: 2/);
      await top.locator("button", { hasText: "Take back" }).click();
      assert.match(await top.textContent(), /Recommended: 1 day/);
      // nothing recommended, and the reason why nothing shorter is offered
      await page.evaluate(() => {
        const p = document.querySelector("storage-manager-panel");
        const row = p._rowById("sensor.weather_forecast_blob");
        row.advice = { ...row.advice, action: null, used: { ...row.advice.used, history: true } };
        p._detail = { ...p._detail, advice: row.advice };
      });
      assert.match(await top.textContent(), /Nothing to do here\s*A helper or a program outside Home Assistant reads/);
      await page.evaluate(() => { const p = document.querySelector("storage-manager-panel"); p._detail = { ...p._detail, analysis_at: null }; });
      assert.equal(await top.count(), 0, "without an analysis nothing is claimed");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("the detail sheet says which program reads the history", async () => {
    const { page, panel, errors, close } = await open("en", "desktop", "&outside=1");
    try {
      await page.evaluate(() => document.querySelector("storage-manager-panel")._openDetail("sensor.weather_forecast_blob"));
      const sheet = panel.locator("ul.usage");
      await sheet.waitFor();
      const text = await sheet.innerText();
      assert.match(text, /AppDaemon \(appdaemon\/apps\/h\.py\) reads its history/);
      assert.match(text, /Solar names it in its settings/);
      assert.match(text, /Cannot be looked into: Node-RED/);
      assert.doesNotMatch(text, /No usage found/);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("2.1: the new parts on a phone", () => {
  // what a finger has to hit and is too small: boxes under 24 px, fields and their lines under 44 px
  const tooSmall = (page) => page.evaluate(() => {
    const root = document.querySelector("storage-manager-panel").shadowRoot;
    const height = (el) => Math.round(el.getBoundingClientRect().height);
    const seen = (query) => [...root.querySelectorAll(query)].filter((el) => el.getClientRects().length);
    return [
      ...seen('input[type="checkbox"], input[type="radio"]').filter((el) => height(el) < 24),
      ...seen('input[type="number"], input[type="text"], details.more-hint > summary, .small-apps summary, .setup-daily, fieldset.move-pick label, .field.toggle').filter((el) => height(el) < 44),
    ].map((el) => `${el.tagName} ${el.type || el.className}: ${height(el)}`);
  });

  test("boxes, fields and lines are big enough for a finger", async () => {
    const { page, panel, errors, close } = await open("en", "phone", "&supervisor=1");
    try {
      for (const name of TABS) {
        await tab(page, panel, name);
        // handles, not locators: a locator counts anew after each fold that opened, and waits 30 s for the last ones
        for (const fold of await panel.locator('.fold-toggle[aria-expanded="false"]').elementHandles()) await fold.click({ timeout: 3000 });
        assert.deepEqual(await tooSmall(page), [], name);
      }
      const dialog = panel.locator(".dialog");
      const show = (call) => page.evaluate(call);
      await tab(page, panel, "backups");
      await show(() => document.querySelector("storage-manager-panel")._editSmall());
      await dialog.locator(".small-apps summary").waitFor();
      assert.deepEqual(await tooSmall(page), [], "small backups");
      await page.keyboard.press("Escape");
      await show(() => {
        const host = document.querySelector("storage-manager-panel");
        host._retention = { recurrence: "never", used: [], own: {}, agents: [] };
        host._askUsePlace([{ id: "a.nas", name: "NAS" }, { id: "b.cloud", name: "Cloud" }]);
      });
      await dialog.locator('input[type="radio"]').first().waitFor();
      assert.deepEqual(await tooSmall(page), [], "pick a place");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("a file category keeps its width, the buttons go below", async () => {
    const { page, panel, close } = await open("de", "phone");
    try {
      await tab(page, panel, "cleanup");
      await panel.locator("#sec-files .fold-toggle").click();
      const row = panel.locator("#sec-files .hog-line").first();
      await row.waitFor();
      const [text, actions, width] = await row.evaluate((el) => [el.children[0].getBoundingClientRect(), el.children[2].getBoundingClientRect(), el.getBoundingClientRect().width].map((r) => r.toJSON?.() ?? r));
      assert.ok(actions.top >= text.bottom, "buttons under the text");
      assert.ok(text.width > width * 0.6, `text ${text.width} of ${width}`);
    } finally {
      await close();
    }
  });

  test("Cancel in the list of places does not look like the main action", async () => {
    const { page, panel, close } = await open("en", "phone");
    try {
      await page.evaluate(() => document.querySelector("storage-manager-panel")._showPlaces());
      const cancel = panel.locator(".dialog .actions button");
      assert.equal(await cancel.textContent(), "Cancel");
      assert.equal(await cancel.getAttribute("class"), "btn");
    } finally {
      await close();
    }
  });
});

describe("2.0: a cut Undo in the activity", () => {
  test("names how many settings the start put back", async () => {
    const { page, panel, errors, close } = await open("de", "desktop");
    try {
      await page.evaluate(() => {
        window.__fixtures.overview.history.unshift({
          time: new Date().toISOString(), action: "interrupted", freed_bytes: 0,
          details: { interrupted_action: "undo", started: "x", settings_back: 2 },
        });
        document.querySelector("storage-manager-panel")._setTab("activity");
      });
      const row = panel.locator(".history-row").first();
      await row.waitFor();
      assert.match(await row.textContent(), /Einstellungen wiederhergestellt: 2/);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("2.0: activity rows on a phone", () => {
  test("long words and entity ids break inside their column, under no button", async () => {
    for (const lang of ["nl", "en"]) {
      const { page, panel, errors, close } = await open(lang, "phone");
      try {
        await page.evaluate(() => {
          const id = "sensor.shellyplus1pm_a8032ab12c34_switch_0_power_x";
          window.__fixtures.overview.history.unshift({
            time: new Date().toISOString(), action: "rename_followed", freed_bytes: 0,
            details: { from: id, to: id.replace("_x", "_y") },
          });
          document.querySelector("storage-manager-panel")._setTab("activity");
        });
        await panel.locator(".history-row").first().waitFor();
        const spill = await panel.locator(".history-row").evaluateAll((rows) =>
          rows.map((row) => {
            const label = row.firstElementChild;
            return label.scrollWidth - label.clientWidth;
          }).filter((d) => d > 1));
        assert.deepEqual(spill, [], `${lang}: label text runs out of its column`);
        await noOverflow(page, `activity ${lang}`);
        assert.deepEqual(errors, []);
      } finally {
        await close();
      }
    }
  });
});

describe("2.1: keep what matters longer", () => {
  const ID = "sensor.weather_forecast_blob";

  test("one choice in the usual place; the dialog says what happens to the rest", async () => {
    for (const [lang, viewport] of [["de", "phone"], ["en", "desktop"]]) {
      const { page, panel, errors, close } = await open(lang, viewport);
      try {
        await tab(page, panel, "rules");
        await panel.locator("#sec-keep").waitFor();
        await page.evaluate((id) => {
          window.__fixtures.apply_preview = { ...window.__fixtures.apply_preview, entities: 0, entity_ids: [], bytes: 0, grows: 250 * 1048576, safety: null, overrides: [] };
          return document.querySelector("storage-manager-panel")._openDetail(id);
        }, ID);
        const sheet = panel.locator("sm-detail-sheet");
        const field = sheet.locator(".keep-edit");
        await field.waitFor();
        const chips = (await field.locator(".chip").allTextContents()).map((x) => x.trim());
        assert.deepEqual(chips, lang === "de"
          ? ["30 Tage", "90 Tage", "1 Jahr", "2 Jahre", "Standard: 10 Tage", "7 Tage", "3 Tage", "1 Tag", "Nur letzte Stunde", "Nicht aufzeichnen"]
          : ["30 days", "90 days", "1 year", "2 years", "Standard: 10 days", "7 days", "3 days", "1 day", "Last hour only", "Don't record"]);
        assert.equal(await field.locator(".keep-go").count(), 0, "nothing changed yet: no button");
        await field.locator(".chip", { hasText: lang === "de" ? "1 Jahr" : "1 year" }).click();
        const go = field.locator(".keep-go:not([disabled])");
        await go.waitFor();
        assert.equal(await field.locator("input").inputValue(), "365");
        assert.match(await field.textContent(), lang === "de" ? /Datenbank heute 700 MB[\s\S]*auf Dauer etwa 950 MB/ : /Database today 700 MB[\s\S]*in the long run about 950 MB/);
        await noOverflow(page, `detail ${lang}`);
        assert.deepEqual(await axe(page, "sm-detail-sheet .keep-edit"), []);
        // longer: in force at once
        await go.click();
        assert.equal(await panel.locator(".draftbar").count(), 0);
        await until(() => page.evaluate(() => window.__calls.filter((c) => c.type.endsWith("/apply")).map((c) => c.retention)), [{ [ID]: "365" }], "apply");
        assert.deepEqual(errors, []);
      } finally {
        await close();
      }
    }
  });

  test("where it cannot work the choice is off and the reason is there", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await tab(page, panel, "rules");
      await page.evaluate(async (id) => {
        window.__fixtures.entities.keep_longer = { unavailable: "purge_off", raised: false };
        const p = document.querySelector("storage-manager-panel");
        await p._loadEntities();
        await p._openDetail(id);
      }, ID);
      const sheet = panel.locator("sm-detail-sheet");
      const field = sheet.locator(".keep-edit");
      await field.waitFor();
      assert.equal(await field.locator(".chip", { hasText: "1 year" }).isDisabled(), true);
      assert.equal(await field.locator(".chip", { hasText: "7 days" }).isDisabled(), false);
      await field.locator("input").fill("400");
      assert.match(await field.locator(".keep-problem").textContent(), /nightly purge is off/);
      assert.match(await sheet.textContent(), /nightly purge is off/);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("the number in the user's own YAML: what to change is there, before and after", async () => {
    for (const [lang, viewport] of [["de", "phone"], ["en", "desktop"]]) {
      const { page, panel, errors, close } = await open(lang, viewport);
      try {
        await tab(page, panel, "rules");
        const set = (state) => page.evaluate(async (state) => {
          window.__fixtures.entities.keep_days = 60;
          window.__fixtures.entities.keep_longer = { unavailable: null, raised: false, recorder: 60, by_hand: true, line: 60, longest: 0, step: null, ...state };
          await document.querySelector("storage-manager-panel")._loadEntities();
        }, state);
        await set({});
        const change = lang === "de" ? /„purge_keep_days“ von 60 auf 365/ : /“purge_keep_days” from 60 to 365/;
        await page.evaluate((id) => document.querySelector("storage-manager-panel")._openDetail(id), ID);
        const sheet = panel.locator("sm-detail-sheet");
        await page.evaluate(() => { window.__fixtures.apply_preview = { ...window.__fixtures.apply_preview, entities: 0, entity_ids: [], bytes: 0, safety: null, overrides: [] }; });
        await sheet.locator(".keep-edit input").fill("365");
        // not saved yet: the number in the file would count for everything
        const go = sheet.locator(".keep-go:not([disabled])");
        await go.waitFor();
        assert.equal(await sheet.locator(".hand-step").count(), 0);
        assert.match(await sheet.locator(".hand-next").textContent(), lang === "de" ? /Danach zeigt dir Storage Manager noch einen Schritt/ : /After this, Storage Manager shows one more step/);
        await noOverflow(page, `hand next ${lang}`);
        // applied: now the step itself, in a message that stays
        const wait = { do: "change", now: 60, set: 365, standard: 60 };
        await page.evaluate((step) => { window.__fixtures.entities.keep_longer = { ...window.__fixtures.entities.keep_longer, longest: 365, asked: [365], step }; }, wait);
        await go.click();
        const dialog = panel.locator(".dialog");
        const step = dialog.locator(".hand-step");
        await step.waitFor();
        assert.match(await step.textContent(), change);
        assert.equal(await step.locator("pre").textContent(), "recorder:\n  purge_keep_days: 365");
        assert.match(await step.textContent(), lang === "de" ? /weiter bei 60 Tagen.*Lösche die Zeile auch später nicht/ : /at 60 days.*Do not simply delete the line/);
        await noOverflow(page, `hand step ${lang}`);
        await dialog.locator(".btn").last().click();

        // an entity that has its longer time already: the step is in its sheet too
        const forEntity = (days) => page.evaluate((days) => { const s = document.querySelector("storage-manager-panel"); return s._renderHandStep(s._handStepFor(days))?.values?.length ? s._handStepFor(days) : null; }, days);
        await page.evaluate(() => { const p = document.querySelector("storage-manager-panel"); p._draft = new Map(); p._detail = undefined; });

        // one entity already needs more: the larger number is named; the line is there: only the restart
        await set({ longest: 730, asked: [730] });
        assert.deepEqual(await forEntity(90), { do: "change", now: 60, set: 730, standard: 60 });
        await set({ line: 730, longest: 730, asked: [730] });
        assert.equal((await forEntity(365)).do, "restart");
        await set({ line: 1000, longest: 730, asked: [730] });
        assert.equal(await forEntity(365), null, "a number of the user's own is not called right");
        await set({ line: 730, longest: 730, asked: [730], recorder: 730, raised: true });
        assert.equal(await forEntity(365), null, "in force: nothing to do");

        // applied, and the step waits: on the page and on every other one
        const banner = panel.locator("main .banner .hand-step");
        const status = panel.locator(".statusline .status", { hasText: lang === "de" ? "noch ein Schritt" : "one more step" });
        await set({ longest: 365, step: { do: "change", now: 60, set: 365, standard: 60 } });
        assert.match(await banner.textContent(), change);
        await tab(page, panel, "overview");
        await status.click();
        await banner.waitFor();
        await set({ line: 365, longest: 365, step: { do: "restart", now: 365, set: 365, standard: 60 } });
        assert.equal(await panel.locator("main .banner .btn", { hasText: lang === "de" ? "Neu starten" : "Restart" }).count(), 1);
        await set({ line: null, longest: 365, step: { do: "add", now: null, set: 365, standard: 10 } });
        assert.match(await banner.textContent(), lang === "de" ? /Trage das ein/ : /Add this/);
        await set({ line: 365, recorder: 365, raised: true, step: { do: "lower", now: 365, set: 60, standard: 60 } });
        assert.match(await banner.textContent(), lang === "de" ? /von 365 auf 60/ : /from 365 to 60/);
        assert.equal(await status.count(), 0, "putting it back is no open step");
        await set({ line: 365, longest: 365, recorder: 365, raised: true });
        assert.equal(await banner.count(), 0);
        await noOverflow(page, `rules ${lang}`);
        assert.deepEqual(errors, []);
      } finally {
        await close();
      }
    }
  });

  test("Home Assistant runs without our settings: said on every page, with what is missing", async () => {
    for (const [lang, viewport] of [["de", "phone"], ["en", "desktop"]]) {
      const { page, panel, errors, close } = await open(lang, viewport);
      try {
        const set = (recorder) => page.evaluate((recorder) => {
          const p = document.querySelector("storage-manager-panel");
          const o = p._overview;
          p._state.setOverview({ ...o, data: { ...o.data, recorder: { ...o.data.recorder, ...recorder } } });
        }, recorder);
        const status = panel.locator(".statusline .status.bad", { hasText: lang === "de" ? "Recorder-Einstellungen wirken nicht" : "Recorder settings not in use" });
        assert.equal(await status.count(), 0);
        await set({ not_taken_over: { days: { wanted: 365, running: 10 }, entities: 3 }, restart_required: false });
        await status.click();
        const banner = panel.locator(".banner.not-taken");
        await banner.waitFor();
        const text = await banner.textContent();
        assert.match(text, lang === "de" ? /Gewünscht sind 365 Tage, der Recorder läuft aber mit 10/ : /365 days are set, but the recorder runs with 10/);
        assert.match(text, lang === "de" ? /3 ausgeschlossene Entitäten werden weiter aufgezeichnet/ : /3 excluded entities are still recorded/);
        assert.equal(await banner.locator("button").count(), 0);
        await noOverflow(page, `not taken over ${lang}`);
        await set({ not_taken_over: { entities: 1 }, restart_required: true });
        assert.match(await banner.textContent(), lang === "de" ? /1 ausgeschlossene Entität wird[\s\S]*Ein Neustart steht noch aus/ : /1 excluded entity is still[\s\S]*A restart is still pending/);
        assert.equal(await banner.locator("button").count(), 1);
        await set({ not_taken_over: null, restart_required: false });
        assert.equal(await banner.count(), 0);
        assert.deepEqual(errors, []);
      } finally {
        await close();
      }
    }
  });

  test("a standard of 90 days: 30 days is a shorter choice", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await tab(page, panel, "rules");
      await page.evaluate(async (id) => {
        window.__fixtures.entities.keep_days = 90;
        const p = document.querySelector("storage-manager-panel");
        await p._loadEntities();
        await p._openDetail(id);
      }, ID);
      const field = panel.locator("sm-detail-sheet .keep-edit");
      await field.waitFor();
      assert.deepEqual((await field.locator(".chip").allTextContents()).slice(0, 3).map((x) => x.trim()), ["1 year", "2 years", "Standard: 90 days"]);
      await field.locator("input").fill("30");
      await field.locator(".keep-go", { hasText: "Continue to the preview" }).waitFor();
      // the select of the full list: 30 days stands among the shorter ones
      const groups = await panel.evaluate((p) => [p._longOptions("default"), p._shortOptions("default")]);
      assert.deepEqual(groups, [["365", "730"], ["90", "30", "7", "3", "1", "drop", "excluded"]]);
      assert.deepEqual(await panel.evaluate((p) => [p._longOptions("400"), p._shortOptions("45").slice(0, 3)]), [["365", "400", "730"], ["90", "45", "30"]]);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("the ladder shows it, and one sentence says where the size goes", async () => {
    const { page, panel, errors, close } = await open("de", "phone");
    try {
      await page.evaluate(() => {
        const row = window.__fixtures.entities.rows.find((r) => r.entity_id === "sensor.weather_forecast_blob");
        row.tier = "365";
        window.__fixtures.statistics_retention.forever = ["sensor.a", "sensor.b"];
      });
      await tab(page, panel, "rules");
      await page.evaluate(() => document.querySelector("storage-manager-panel")._loadEntities());
      const ladder = panel.locator(".card.ladder");
      await ladder.locator(".outlook").waitFor();
      const text = (await ladder.textContent()).replace(/\s+/g, " ");
      assert.match(text, /Entitäten: 1 1 Jahr/);
      assert.match(text, /Statistiken ohne Grenze: 2 Für immer/);
      assert.match(text, /Heute ?700 MB ?In einem Jahr ?1,2 GB ?Mit Empfehlungen ?590 MB/);
      assert.equal(await ladder.locator(".outlook-bars").getAttribute("aria-label"), "Heute 700 MB, in einem Jahr etwa 1,2 GB, mit den Empfehlungen etwa 590 MB");
      await noOverflow(page, "rules with a longer entity");
      // no real difference: no second sentence; no estimate: none at all
      await page.evaluate(async () => {
        const p = document.querySelector("storage-manager-panel");
        window.__fixtures.outlook = { outlook: { now: 1e9, year: 1e9, year_advised: 0.99e9, statistics: 0 } };
        await p._loadOutlook();
        await p.updateComplete;
      });
      assert.doesNotMatch(await ladder.textContent(), /Mit Empfehlungen/);
      await page.evaluate(async () => {
        const p = document.querySelector("storage-manager-panel");
        window.__fixtures.outlook = { outlook: null };
        await p._loadOutlook();
        await p.updateComplete;
      });
      assert.equal(await ladder.locator(".outlook").count(), 0);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("one statistic is kept forever from its sheet, also opened on another page", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      const id = ID;
      await tab(page, panel, "database");
      await page.evaluate(async (e) => {
        window.__fixtures.entities.rows.find((r) => r.entity_id === e).stat_rows = 100;
        const p = document.querySelector("storage-manager-panel");
        await p._loadEntities();
        await p._openDetail(e);
      }, id);
      const box = panel.locator("sm-detail-sheet .stats-forever input");
      await box.waitFor();
      assert.equal(await box.isChecked(), false);
      await box.check();
      await until(() => box.isChecked(), true, "ticked");
      await box.uncheck();
      await panel.locator(".toast", { hasText: "Nothing is deleted until you apply it once more" }).waitFor();
      const calls = await page.evaluate(() => window.__calls.filter((c) => c.type.endsWith("/statistic_forever")).map((c) => [c.statistic_id, c.on]));
      assert.deepEqual(calls, [[id, true], [id, false]]);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("2.0: the detail sheet on every page", () => {
  test("an entity's name opens its sheet, also from Rules and Cleanup", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      const sheet = panel.locator("sm-detail-sheet .keep-edit");
      await tab(page, panel, "rules");
      await panel.locator("#sec-keep .chip", { hasText: "Entities" }).click();
      await panel.locator("#sec-keep button.keep-row").first().click();
      await panel.locator("#sec-keep .linklike", { hasText: "All about this entity" }).click();
      await sheet.waitFor();
      await page.keyboard.press("Escape");
      await sheet.waitFor({ state: "detached" });
      for (const name of ["overview", "cleanup", "database"]) {
        await tab(page, panel, name);
        await page.evaluate(() => document.querySelector("storage-manager-panel")._openDetail("sensor.weather_forecast_blob"));
        await sheet.waitFor();
        assert.equal(await panel.locator("sm-detail-sheet").count(), 1, name);
        await page.keyboard.press("Escape");
        await sheet.waitFor({ state: "detached" });
      }
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("2.1: the backup plan says what is true", () => {
  const load = (page, { options = {}, backups = {}, retention = { copies: 3, days: null }, configured = true, agents = [], checks, used, own } = {}) =>
    page.evaluate(({ options, backups, retention, configured, agents, checks, used, own }) => {
      const host = document.querySelector("storage-manager-panel");
      const o = host._overview;
      host._state.setOverview({ ...o, options: { ...o.options, ...options }, data: { ...o.data, backups: { ...o.data.backups, ...backups } } });
      window.__backup = {
        agents: [{ agent_id: "hassio.local", name: "local" }, ...agents],
        config: { automatic_backups_configured: configured, schedule: { recurrence: configured ? "daily" : "never" }, retention, agents: Object.fromEntries(Object.entries(own || {}).map(([id, r]) => [id, { protected: true, retention: r }])),
          create_backup: { agent_ids: used || (configured ? ["hassio.local"] : []), include_database: true, include_all_addons: true } },
      };
      if (checks) host._state.setHealth({ ...host._health, backups: { status: "warning", checks } });
      return Promise.all([host._loadRetention(), host._loadBackupSetup()]);
    }, { options, backups, retention, configured, agents, checks, used, own });

  test("weekly copies that never come, and older ones that are thinned", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      await tab(page, panel, "backups");
      const on = { backup_rotation: true, keep_daily: 7, keep_weekly: 4, keep_monthly: 6, require_offsite: true, nightly_run: true };
      const rotation = { rotation_enabled: true, thinning_paused: false };
      const thin = panel.locator(".plan-thin");
      await load(page, { options: on, backups: rotation });
      assert.match(await thin.locator(".warn-text").textContent(), /keeps here: the last 3\. Weekly and monthly copies do not build up/);
      await thin.locator("button").click();
      const dialog = panel.locator(".dialog");
      assert.match(await dialog.textContent(), /keeps here: the last 3/);
      const days = dialog.locator("input[type=number]").first();
      await days.fill("");
      await days.focus();
      await page.keyboard.type("30", { delay: 60 });
      assert.equal(await days.inputValue(), "30", "typed digit by digit, the focus stays in the field");
      await dialog.locator("input[type=number]").nth(1).fill("0");
      await dialog.locator("input[type=number]").nth(2).fill("0");
      await until(async () => /keeps here: the last 3/.test(await dialog.textContent()), false, "only daily ones wanted");
      await page.keyboard.press("Escape");

      // two weeks here: weekly ones come, monthly ones do not
      await load(page, { options: on, backups: rotation, retention: { copies: 14, days: null } });
      assert.match(await thin.locator(".warn-text").textContent(), /keeps here: the last 14\. Monthly copies do not build up/);
      await load(page, { options: { ...on, keep_monthly: 0 }, backups: rotation, retention: { copies: 14, days: null } });
      assert.equal(await thin.locator(".warn-text").count(), 0);

      const all = { copies: null, days: null };
      await load(page, { options: on, backups: rotation, retention: all });
      assert.equal(await thin.locator(".warn-text").count(), 0);
      assert.match(await panel.locator(".reach").textContent(), /none is deleted/);
      await load(page, { options: { ...on, require_offsite: false }, backups: rotation, retention: all });
      assert.match(await panel.locator(".reach").textContent(), /7 days, one every day, after that only single ones/);
      // the cloud keeps 7: with a copy there the older ones here are thinned, and nowhere else
      const cloud = { agents: [{ agent_id: "google_drive.01", name: "me" }], used: ["hassio.local", "google_drive.01"] };
      await load(page, { options: on, backups: rotation, retention: all, ...cloud, own: { "google_drive.01": { copies: 7, days: null } } });
      assert.match(await panel.locator(".reach").textContent(), /7 days, one every day, after that only single ones/);
      await load(page, { options: on, backups: rotation, retention: all, ...cloud });
      assert.match(await panel.locator(".reach").textContent(), /none is deleted/);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("a place is there, but Home Assistant's first setup is not done: no circle", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      await tab(page, panel, "backups");
      await load(page, {
        configured: false, agents: [{ agent_id: "google_drive.01", name: "me" }],
        checks: [{ key: "offsite", status: "warning", values: {} }],
      });
      await panel.locator(".bk-protect .check", { hasText: "Copy off this device" }).locator("button.btn", { hasText: "Finish the setup" }).click();
      const dialog = panel.locator(".dialog");
      assert.match(await dialog.textContent(), /Found: Google Drive.*takes you through its backup setup once/);
      await dialog.locator(".btn.primary").click();
      assert.equal(await page.evaluate(() => location.pathname), "/config/backup");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("\"Make one now\" uses what the dialog shows", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      await tab(page, panel, "backups");
      await page.evaluate(() => {
        window.__small = { ...document.querySelector("storage-manager-panel")._small, on: true };
        return document.querySelector("storage-manager-panel")._loadSmall();
      });
      await panel.locator(".plan-small button").click();
      const dialog = panel.locator(".dialog");
      await dialog.locator("select").first().selectOption("2");
      await dialog.locator("button", { hasText: "Make one now" }).click();
      await panel.locator(".plan-small", { hasText: "every 2 hours" }).waitFor();
      const calls = await page.evaluate(() => window.__calls.map((c) => c.type.split("/")[1]).filter((c) => c === "small_backups_set" || c === "small_backups_run"));
      assert.deepEqual(calls, ["small_backups_set", "small_backups_run"]);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("2.1: longer retention, found and brought back", () => {
  test("an Undo that needs a restart before the night says so, before and after", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      const id = await page.evaluate(() => {
        window.__fixtures.undo_preview.retention = { "sensor.a": "365" };
        window.__fixtures.undo = { ...(window.__fixtures.undo || {}), added: { states: 3 }, skipped: {}, retention: { "sensor.a": "365" } };
        return document.querySelector("storage-manager-panel")._loadEntities().then(() => "x");
      });
      assert.equal(id, "x");
      await page.evaluate(() => document.querySelector("storage-manager-panel")._previewUndo("0-1"));
      const dialog = panel.locator(".dialog");
      await dialog.waitFor();
      assert.match(await dialog.textContent(), /Restart Home Assistant afterwards, before 4 in the morning/);
      await dialog.locator(".btn.primary, .btn.danger").last().click();
      await until(async () => /Restart Home Assistant afterwards/.test(await dialog.textContent()) && (await dialog.locator(".btn").count()) === 1, true, "the reminder stays");
      // already raised: nothing to restart for
      await page.evaluate(async () => {
        const p = document.querySelector("storage-manager-panel");
        window.__fixtures.entities.keep_longer.raised = true;
        window.__fixtures.entities.keep_longer.recorder = 365;
        await p._loadEntities();
        await p._previewUndo("0-1");
      });
      assert.doesNotMatch(await dialog.textContent(), /Restart Home Assistant/);
      // raised, but only as far as a shorter time
      await page.evaluate(async () => {
        const p = document.querySelector("storage-manager-panel");
        window.__fixtures.entities.keep_longer.recorder = 90;
        await p._loadEntities();
        await p._previewUndo("0-1");
      });
      assert.match(await dialog.textContent(), /Restart Home Assistant/);
      // the number is the user's to write: the Undo names it too
      await page.evaluate(async () => {
        const p = document.querySelector("storage-manager-panel");
        window.__fixtures.entities.keep_longer = { unavailable: null, raised: false, recorder: 10, by_hand: true, line: 10, longest: 0, step: null };
        await p._loadEntities();
        await p._previewUndo("0-1");
      });
      assert.match(await dialog.textContent(), /Restart Home Assistant/);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("2.1: full review", () => {
  const small = (page, values) => page.evaluate((values) => {
    const host = document.querySelector("storage-manager-panel");
    host._small = { ...host._small, ...values };
    window.__small = { ...window.__small, ...values };
  }, values);

  const updates = (page) => page.evaluate(() => window.__calls.filter((c) => c.type === "backup/config/update"));
  // the backup page with these checks, and Home Assistant's backup settings
  const backupPage = (page, checks, { recurrence = "daily", create = {} } = {}) =>
    page.evaluate(({ checks, recurrence, create }) => {
      window.__backup = {
        agents: [{ agent_id: "hassio.local", name: "local" }],
        config: {
          automatic_backups_configured: true,
          schedule: { recurrence, days: [], time: null },
          create_backup: { agent_ids: ["hassio.local"], include_database: true, include_all_addons: true, ...create },
        },
      };
      const host = document.querySelector("storage-manager-panel");
      const ws = host._ws.bind(host);
      host._ws = async (type, msg) => (type === "health" ? { ...host._health, backups: { status: "warning", checks } } : ws(type, msg));
      return host._loadHealth(true).then(() => host._loadRetention());
    }, { checks, recurrence, create });
  const warning = (key, values = {}) => ({ key, status: "warning", values });

  test("a database outside Home Assistant: said, and no button that cannot help", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      await tab(page, panel, "backups");
      await small(page, { database_possible: false });
      await backupPage(page, [warning("schedule"), warning("database_included", { elsewhere: true }), { key: "newest", status: "ok", values: { date: "2026-12-25T03:00:00+00:00", elsewhere: true } }],
        { recurrence: "never", create: { include_database: false } });
      const row = (name) => panel.locator(".bk-protect .check", { hasText: name });
      const db = row("Database in the automatic backup");
      assert.match(await db.textContent(), /runs outside Home Assistant\. No backup here holds the history/);
      assert.equal(await db.locator("button.btn").count(), 0);
      await db.locator("button", { hasText: "Hide" }).waitFor();
      assert.equal(await row("Newest backup with database").count(), 0, "the newest backup does not hold it");
      // Home Assistant's own switch is off, which changes nothing here
      await row("Automatic backups").locator("button.btn", { hasText: "Switch on daily backups" }).click();
      assert.doesNotMatch(await panel.locator(".dialog").textContent(), /The database|the database/);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("every finding names its button and leads to a page Home Assistant has", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      await tab(page, panel, "backups");
      const keys = ["schedule", "last_attempt", "parts", "newest", "database_included", "offsite", "encryption", "agents", "size", "space", "restore_test", "emergency_kit"];
      await backupPage(page, keys.map((key) => warning(key, { date: "2026-12-25T03:00:00+00:00", agents: ["hassio.nas"] })));
      await page.evaluate(() => { document.querySelector("storage-manager-panel")._backupSetup = null; });
      await panel.locator(".bk-protect .check").first().waitFor();
      const labels = await panel.locator(".bk-protect .check button").allTextContents();
      assert.ok(labels.length > 5);
      for (const label of labels) assert.doesNotMatch(label, /_/, "no raw key");
      for (const [check, name] of [["Database in the automatic backup", "Open"], ["Encryption", "Open"]]) {
        await panel.locator(".bk-protect .check", { hasText: check }).locator("button.btn").first().click();
        assert.match(page.url(), /\/config\/backup\/settings$/, check);
      }
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("a backup that lost an app, and a second place that fell behind, are said by name", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      await tab(page, panel, "backups");
      const date = "2026-12-25T03:00:00+00:00";
      const places = [
        { agent: "google_drive.01", date, old: false },
        { agent: "google_drive.02", date: "2026-12-01T03:00:00+00:00", old: true },
        { agent: "hassio.usb", date: "2026-11-01T03:00:00+00:00", old: false, unused: true },
        { agent: "hassio.nas", date: null, old: false },
        { agent: "webdav.01", date: null, old: false, unreachable: true },
        { tool: "samba_backup", date },
      ];
      await page.evaluate(() => {
        const host = document.querySelector("storage-manager-panel");
        const ws = host.hass.callWS;
        host.hass.callWS = async (m) => (m.type === "backup/agents/info"
          ? { agents: [{ agent_id: "google_drive.01", name: "me" }, { agent_id: "google_drive.02", name: "partner" }] } : ws(m));
        host._overview.data.addons = { items: [{ slug: "core_zigbee", name: "Zigbee app" }] };
      });
      await backupPage(page, [
        warning("parts", { date, apps: ["core_zigbee", "gone_app"], folders: ["media", "addons/local"] }),
        warning("offsite", { date, days: 0, stale: ["google_drive.02"], places }),
      ]);
      const row = (name) => panel.locator(".bk-protect .check", { hasText: name });
      const parts = row("Backup contents");
      assert.match(await parts.textContent(), /saving it failed: Zigbee app, gone_app, the media folder, the folder of the local apps\./);
      assert.equal(await parts.locator("button", { hasText: "Hide" }).count(), 0, "a failure cannot be hidden");
      const offsite = row("Copy off this device");
      assert.match(await offsite.textContent(), /but outdated at: Google Drive \(partner\)\./);
      const lines = await offsite.locator("ul.copy-places li").allTextContents();
      assert.equal(lines.length, 6);
      assert.match(lines[0], /^Google Drive \(me\): [^·]*2026[^·]*$/);
      assert.match(lines[1], /^Google Drive \(partner\): .* · outdated$/);
      assert.match(lines[2], /^usb: .* · not in the automatic backup$/);
      assert.equal(lines[3], "nas: no copy yet");
      assert.match(lines[4], /: not reachable$/);
      assert.match(lines[5], /^Samba Backup: /);
      assert.equal(await panel.locator(".bk-protect button", { hasText: "Back up now" }).count(), 1, "one main action, at the top");
      await offsite.locator("button.btn").click();
      assert.match(page.url(), /\/config\/backup\/settings$/);
      await parts.locator("button.btn", { hasText: "See the error" }).click();
      assert.match(page.url(), /\/config\/logs\?provider=supervisor$/);
      // a failed run leads to its error, too; an app that uploads by itself shows it there
      const attempt = row("Last automatic attempt");
      await backupPage(page, [{ key: "last_attempt", status: "error", values: {} }, warning("newest", { date, hours: 90 })]);
      await attempt.locator("button.btn", { hasText: "See the error" }).click();
      assert.match(page.url(), /\/config\/logs$/);
      assert.equal(await panel.locator(".bk-protect button", { hasText: "Back up now" }).count(), 1);
      await backupPage(page, [warning("last_attempt", { tool: "samba_backup", date })]);
      await panel.locator(".bk-protect .check", { hasText: "Samba Backup reports a problem" }).waitFor();
      assert.equal(await attempt.locator("button").count(), 0);
      const wide = await panel.locator(".bk-protect").evaluate((el) => el.scrollWidth > el.clientWidth);
      assert.equal(wide, false, "nothing sticks out on a phone");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("Google Drive Backup that counts the small backups: said before they are switched on, and in the checks", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      await tab(page, panel, "backups");
      const slug = "x_hassio_google_drive_backup";
      await backupPage(page, [warning("small_counted", { slug, read: true })]);
      const row = panel.locator(".bk-protect .check", { hasText: "Google Drive Backup and the small backups" });
      assert.match(await row.textContent(), /can delete older full ones.*ignore_other_backups.*no longer those of Home Assistant/s);
      await row.locator("button", { hasText: "Hide" }).waitFor();
      await row.locator("button.btn", { hasText: "Open app settings" }).click();
      assert.match(page.url(), /\/config\/app\/x_hassio_google_drive_backup\/config$/);
      await backupPage(page, [warning("small_counted", { slug, read: false })]);
      assert.match(await row.textContent(), /settings could not be read/);

      const dialog = panel.locator(".dialog");
      const edit = () => page.evaluate(() => document.querySelector("storage-manager-panel")._editSmall());
      const note = dialog.locator(".warn-text", { hasText: "Google Drive Backup" });
      await small(page, { on: false, agents: ["hassio.local"], counted_by: { slug, read: true } });
      await edit();
      assert.match(await note.textContent(), /counts the small backups too/);
      // the app deletes full backups for them: a yes of its own first
      const yes = dialog.locator(".counted-yes input");
      assert.equal(await dialog.locator("button.primary").isDisabled(), true);
      // why the button waits is said beside it, where it is always in sight
      const wait = dialog.locator(".actions .typed-wait");
      assert.match(await wait.textContent(), /Tick the box under the warning first/);
      assert.equal(await dialog.locator("button.primary").getAttribute("aria-describedby"), "typed-wait");
      await yes.focus();
      await page.keyboard.press("Space");
      assert.equal(await dialog.locator("button.primary").isDisabled(), false);
      await page.waitForTimeout(100);
      assert.equal(await yes.evaluate((el) => el === el.getRootNode().activeElement), true, "the focus stays on the box");
      assert.equal(await wait.count(), 0);
      await dialog.locator("button.primary").click();
      await dialog.waitFor({ state: "detached" });
      const sent = await page.evaluate(() => window.__calls.filter((c) => c.type.endsWith("small_backups_set")).pop());
      assert.equal(sent.accept_counted, true);
      // every look asks the app: its setting may have changed a moment ago
      assert.ok(await page.evaluate(() => window.__calls.some((c) => c.type.endsWith("/small_backups") && c.fresh)));
      // they run there already: warned, not asked again
      await small(page, { on: true, agents: ["hassio.local"], counted_by: { slug, read: true } });
      await edit();
      await note.waitFor();
      assert.equal(await yes.count(), 0);
      assert.equal(await wait.count(), 0);
      await page.keyboard.press("Escape");
      // the Supervisor did not say which apps are there: asked too, without a link to nowhere
      await small(page, { on: false, agents: ["hassio.local"], counted_by: { slug: null, read: false } });
      await edit();
      assert.match(await note.textContent(), /Which apps run here could not be read/);
      assert.equal(await yes.count(), 1);
      assert.equal(await dialog.locator("button", { hasText: "Open app settings" }).count(), 0);
      await page.keyboard.press("Escape");
      await small(page, { on: false });
      // only in a cloud, where the app does not see them, or with its setting on
      for (const values of [{ agents: ["cloud.cloud"], encrypted: true }, { agents: ["hassio.local"], counted_by: null }]) {
        await small(page, { counted_by: { slug, read: true }, ...values });
        await edit();
        await dialog.waitFor();
        assert.equal(await note.count(), 0);
        await page.keyboard.press("Escape");
      }
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("a database app is included as an app", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await tab(page, panel, "backups");
      await backupPage(page, [warning("database_included", { addon: "core_mariadb" })], { create: { include_all_addons: false, include_addons: ["core_mosquitto"] } });
      const row = panel.locator(".bk-protect .check", { hasText: "Database in the automatic backup" });
      assert.match(await row.textContent(), /the app that runs the database is missing/);
      await row.locator("button.btn", { hasText: "Include the database" }).click();
      // meanwhile somebody chose another app in Home Assistant: it stays
      await page.evaluate(() => window.__backup.config.create_backup.include_addons.push("a0d7b954_grafana"));
      await panel.locator(".dialog button.primary").click();
      await until(async () => (await updates(page)).length, 1, "one change");
      assert.deepEqual(await updates(page), [{ type: "backup/config/update", create_backup: { include_addons: ["core_mosquitto", "a0d7b954_grafana", "core_mariadb"] } }]);

      // the daily backups are off as well: the same change with them
      await small(page, { database_possible: true, database_addon: "core_mariadb" });
      await page.evaluate(() => {
        const host = document.querySelector("storage-manager-panel");
        Object.assign(window.__backup.config.create_backup, { include_addons: ["core_mosquitto"] });
        return host._readBackupSetup().then((s) => { host._backupSetup = s; host._askDaily(); });
      });
      await panel.locator(".dialog button.primary").click();
      await until(async () => (await updates(page)).length, 2, "the second change");
      assert.deepEqual((await updates(page)).at(-1).create_backup, { include_addons: ["core_mosquitto", "core_mariadb"] });
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("the sheet can always be closed, and says what is not saved yet", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      await tab(page, panel, "backups");
      await page.evaluate(() => document.querySelector("storage-manager-panel")._openDetail("sensor.weather_forecast_blob"));
      const sheet = panel.locator("sm-detail-sheet");
      await sheet.locator(".keep-edit").waitFor();
      assert.equal(await sheet.locator(".draft-note").count(), 0);
      // a recommendation is planned first; a time of one's own applies at once
      const plan = () => page.evaluate(() => { const p = document.querySelector("storage-manager-panel"); p._setValue([p._rowById("sensor.weather_forecast_blob")], "7"); });
      await plan();
      const note = sheet.locator(".draft-note");
      await note.waitFor();
      assert.match(await note.textContent(), /Planned: 7 days instead of 10 days[\s\S]*Nothing has changed yet[\s\S]*Apply/);
      await sheet.locator(".sheet").evaluate((e) => (e.scrollTop = e.scrollHeight));
      const inside = await sheet.locator(".sheet-head .icon-btn").evaluate((e) => {
        const b = e.getBoundingClientRect();
        const root = e.getRootNode();
        const top = root.elementFromPoint(b.left + b.width / 2, b.top + b.height / 2);
        return b.top >= 0 && b.bottom <= window.innerHeight && (top === e || e.contains(top));
      });
      assert.ok(inside, "the way out stays in view, and nothing covers it");
      await noOverflow(page, "the sheet with a change");
      // from a page without the bar for changes
      await note.locator("button", { hasText: "Take back" }).click();
      await note.waitFor({ state: "detached" });
      await plan();
      await note.locator("button.primary").click();
      await panel.locator(".dialog").waitFor();
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("a dead entity kept on purpose says why it is not offered, and a gone app is named", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      await tab(page, panel, "cleanup");
      await panel.locator("#sec-dead").waitFor();
      await page.evaluate(() => {
        document.querySelector("storage-manager-panel")._dead = {
          items: [{ entity_id: "sensor.old_meter", name: "Old meter", kind: "unavailable", since: 1.79e9, bytes: 1000, used: null, selectable: false, kept: true }],
          disabled: [], bytes: 1000,
        };
      });
      await panel.locator("#sec-dead .fold-toggle").click();
      await until(async () => /You keep its history or its statistic longer on purpose/.test(await panel.locator("#sec-dead").textContent()), true, "the reason");
      await tab(page, panel, "backups");
      await small(page, { on: true, gone_addons: ["old_app"], last: "2026-12-25T03:00:00+00:00", size: 1e6 });
      await until(async () => /No longer installed: old_app\. The last small backup with it stays/.test(await panel.locator(".plan-small").textContent()), true, "the removed app");
      await small(page, { on: false });
      await backupPage(page, [warning("schedule")], { recurrence: "never" });
      assert.doesNotMatch(await panel.locator(".plan-small").textContent(), /The daily backup can be/, "there is none");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("what is gone can be taken out of the small backups", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      await tab(page, panel, "backups");
      await small(page, { on: true, addons: ["old_app"], agents: ["hassio.local", "webdav.01"], gone_addons: ["old_app"] });
      await panel.locator(".plan-small button").click();
      const dialog = panel.locator(".dialog");
      const app = dialog.locator("label", { hasText: "old_app (no longer installed)" }).locator("input");
      const place = dialog.locator("label", { hasText: "Webdav (not available now)" }).locator("input");
      assert.equal(await app.isChecked(), true);
      assert.equal(await place.isChecked(), true);
      await app.uncheck();
      await place.uncheck();
      await dialog.locator("button.primary").click();
      await until(() => page.evaluate(() => window.__calls.some((c) => c.type.endsWith("small_backups_set"))), true, "saved");
      const sent = await page.evaluate(() => window.__calls.find((c) => c.type.endsWith("small_backups_set")));
      assert.deepEqual([sent.addons, sent.agents], [[], ["hassio.local"]]);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("a statistic kept forever can always be let go", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      await tab(page, panel, "cleanup");
      await page.evaluate(async () => {
        const host = document.querySelector("storage-manager-panel");
        await host._loadEntities();
        window.__fixtures.statistics_retention.forever = ["sensor.weather_forecast_blob"];
        host._rowById("sensor.weather_forecast_blob").stat_rows = 0;
        await host._openDetail("sensor.weather_forecast_blob");
      });
      const box = panel.locator("sm-detail-sheet .stats-forever input");
      await box.waitFor();
      await until(() => box.isChecked(), true, "kept");
      await box.click(); // gone afterwards: this row has no statistic of its own
      await until(() => page.evaluate(() => window.__calls.some((c) => c.type.endsWith("statistic_forever") && c.on === false)), true, "let go");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("copies of a damaged database say what they may still hold", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      await tab(page, panel, "cleanup");
      await page.evaluate(() => {
        const host = document.querySelector("storage-manager-panel");
        const hog = { key: "corrupt_databases", safety: "review", size_bytes: 3e9, paths: ["home-assistant_v2.db.corrupt.2026-01-02"], path_count: 1 };
        const other = { key: "rotated_logs", safety: "review", size_bytes: 1e6, paths: ["home-assistant.log.1"], path_count: 1 };
        host._state.setOverview({ ...host._overview, data: { ...host._overview.data, files: { ...host._overview.data.files, hogs: [hog, other] } } });
      });
      const toggle = panel.locator("#sec-files .fold-toggle");
      if ((await toggle.count()) && (await toggle.getAttribute("aria-expanded")) !== "true") await toggle.click();
      const row = panel.locator("#sec-files .list-row", { hasText: "Corrupt database copies" });
      assert.match(await row.textContent(), /can still hold history and statistics from before the damage/);
      assert.doesNotMatch(await panel.locator("#sec-files .list-row", { hasText: "Old log files" }).textContent(), /before the damage/);
      await row.locator("button.danger").click();
      assert.match(await panel.locator(".dialog").textContent(), /can still hold history and statistics from before the damage/);
      assert.ok(await panel.locator(".dialog button.danger").isDisabled(), "a tick first");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("InfluxDB: set up, follow the copy, choose entities", async () => {
    const { page, panel, errors, close } = await open("en", "phone", "&theme=light");
    try {
      const calls = (type) => page.evaluate((x) => window.__calls.filter((c) => c.type.endsWith(x)), type);
      const axe = async (what) => {
        const found = await page.evaluate(async () => {
          const root = document.querySelector("storage-manager-panel").renderRoot;
          const box = root.querySelector(".dialog") || root.querySelector("#sec-influx");
          const result = await window.axe.run(box, { resultTypes: ["violations"], rules: { "target-size": { enabled: true } } });
          return result.violations.map((v) => `${v.id}: ${v.nodes[0].html.slice(0, 120)}`);
        });
        assert.deepEqual(found, [], `axe on ${what}`);
        await noOverflow(page, what);
      };
      const shot = async (name) => process.env.SHOTS && page.screenshot({ path: `${process.env.SHOTS}/${name}.png` });
      await tab(page, panel, "database");
      await page.addScriptTag({ content: AXE });
      // an offer that takes one line until it is opened
      const section = panel.locator("#sec-influx");
      await panel.locator("#to-longterm").waitFor();
      assert.equal(await section.count(), 0);
      await page.evaluate(() => window.__longterm());
      const main = section.locator(".setup-main");
      await main.waitFor();
      assert.match(await section.textContent(), /for years.*Use the app that is there.*InfluxDB app · running · with a sign-in.*optional.*Without Grafana.*not from InfluxDB/s);
      await axe("the offer");

      // an address of one's own: whoever does not answer is said at the field
      const field = (name) => section.locator(`.setup-part.influx input[name=${name}]`);
      const of = (kind, way) => section.locator(`.setup-part.${kind} input[value=${way}]`);
      await of("influx", "have").check();
      assert.ok(await main.isDisabled());
      await field("url").fill("https://192.0.2.10:8086");
      await section.getByLabel("Check the certificate").uncheck();
      await page.evaluate(() => (window.__influxFails = "influx_unreachable"));
      await main.click();
      await section.getByText("does not answer at this address").waitFor();
      assert.equal(await field("url").inputValue(), "https://192.0.2.10:8086");
      await axe("the address");
      await page.evaluate(() => (window.__influxFails = null));
      await main.click();
      await field("password").waitFor();
      assert.equal((await calls("influx_probe")).at(-1).verify_ssl, false);

      // the sign-in: refused, then right; what was typed stays meanwhile
      const connect = section.getByRole("button", { name: "Set up", exact: true });
      assert.ok(await connect.isDisabled());
      assert.equal(await page.evaluate(() => document.querySelector("storage-manager-panel").renderRoot.activeElement.name), "username");
      await field("username").fill("admin");
      await field("password").fill("secret");
      assert.match(await section.textContent(), /Sign in once.*not stored.*InfluxDB found.*Version 1.13.2 · https:\/\/192.0.2.10:8086/s);
      assert.equal(await section.locator(".graf-rights").count(), 0, "without Grafana");
      await axe("the sign-in");
      await shot("signin");
      await page.evaluate(() => (window.__influxFails = "influx_denied"));
      await connect.click();
      await section.getByText("Name or password is wrong").waitFor();
      assert.equal(await field("password").inputValue(), "secret");
      await page.evaluate(() => (window.__influxFails = null));
      await connect.click();
      await section.locator(".influx-flow.running").waitFor();
      const dialog = panel.locator(".dialog");
      const { type, request_id: _request, ...sent } = (await calls("influx_setup")).at(-1);
      assert.deepEqual(sent, { install: false, url: "https://192.0.2.10:8086", verify_ssl: false, database: "home_assistant", copy: true, username: "admin", password: "secret" });
      assert.match(await section.locator(".influx-flow").textContent(), /Copying … 20 %/);
      assert.equal(await page.evaluate(() => document.querySelector("storage-manager-panel")._su.influx.password), "", "not kept in the page");
      // a first copy grows from today backwards on the time axis
      const width = (cls) => section.locator(`.influx-spans i.${cls}`).evaluate((el) => parseFloat(el.style.width));
      assert.ok(Math.abs((await width("influx")) - 20.5) < 1 && (await width("ha")) === 100);
      assert.match(await section.textContent(), /You can leave this page/);
      assert.equal(await section.locator(".influx-check").count(), 0, "nothing to start while it runs");
      assert.equal(await section.locator(".influx-check-kpi").count(), 0, "nothing compared yet");
      await axe("the running copy");
      await section.scrollIntoViewIfNeeded();
      await shot("running");

      // done: the numbers; a message from Home Assistant brings them
      const set = (change) => page.evaluate((c) => {
        const s = window.__influx;
        window.__influx = { ...s, server: { ...s.server, ...c.server }, copy: { ...s.copy, ...c.copy }, choice: { ...s.choice, ...c.choice }, restart: !!c.restart };
        return document.querySelector("storage-manager-panel")._loadOverview();
      }, change);
      await set({ copy: { running: false, progress: null, checked_at: Date.now() / 1000 - 120, hours: 1234567, statistics: 233, first: Date.now() / 1000 - 365 * 86400, since: Date.now() / 1000 - 730 * 86400 } });
      await section.getByText("1,234,567 hourly values").waitFor();
      assert.ok(Math.abs((await width("ha")) - 50) < 1, "InfluxDB reaches back twice as far");
      await axe("the finished copy");
      await shot("done");
      await section.locator(".influx-check-kpi").click();
      await section.locator(".influx-flow.running").waitFor();

      // the choice: areas, labels, single entities, counted while choosing
      await set({ copy: { running: false } });
      await page.evaluate(() => Object.assign(window.__influxList, { own_filter: false, auto: { kind: "all", yaml: [], area_ids: [], label_ids: [], areas: [], labels: [] } }));
      await page.evaluate(() => document.querySelector("storage-manager-panel")._loadInfluxList());
      await section.getByRole("button", { name: "Choose what is sent" }).click();
      await dialog.getByText("812 of 812 entities, 233 with").waitFor();
      await dialog.getByRole("button", { name: "Only chosen ones" }).click();
      const save = dialog.getByRole("button", { name: "Save" });
      assert.ok(await save.isDisabled());
      assert.match(await dialog.textContent(), /Choose at least one/);
      await dialog.getByRole("button", { name: "Kitchen" }).click();
      await dialog.getByRole("button", { name: "Keep for long" }).click();
      await dialog.getByText("14 of 812 entities, 9 with").waitFor();
      const single = dialog.getByLabel("Add a single entity");
      await single.fill("nothing like that");
      await single.press("Enter");
      await dialog.getByText("No entity found with this name.").waitFor();
      const id = await page.evaluate(() => Object.keys(document.querySelector("storage-manager-panel").hass.states)[0]);
      await single.fill(id);
      await single.press("Enter");
      await dialog.locator(".influx-list li").waitFor();
      await axe("the choice");
      await shot("choice");
      await save.click();
      await until(async () => (await calls("influx_entities")).length > 2, true, "the list again");
      const chose = (await calls("influx_choose")).at(-1);
      assert.deepEqual([chose.mode, chose.entities, chose.areas, chose.labels, chose.dry_run], ["chosen", [id], ["kitchen"], ["keep"], undefined]);

      // what needs the person: InfluxDB deletes, the copy stands still, a filter of their own
      await set({
        server: { keeps: 30 * 86400, error: "unreachable" }, copy: { error: "unreachable" },
        choice: { state: "by_hand", yaml: "influxdb:\n  include:\n    entities:\n    - sensor.a\n" },
      });
      await section.getByText("deletes everything here after 30 days").waitFor();
      const text = await section.textContent();
      assert.match(text, /Connection trouble.*Copy stopped.*Try again.*Your own YAML filter.*sensor\.a/s);
      assert.doesNotMatch(text, /Everything copied/);
      assert.deepEqual(await page.evaluate(() => document.querySelector("storage-manager-panel")._longtermBad()), ["InfluxDB"]);
      await axe("the problems");
      await section.scrollIntoViewIfNeeded();
      await shot("problems");
      await section.locator(".influx-check").click();
      await section.locator(".influx-flow.running").waitFor();
      await set({ copy: { running: false } });
      await set({ server: { keeps: null, error: null }, copy: { error: null, checked_at: null }, choice: { state: "active", yaml: null }, restart: true });
      await section.getByText("only at the next restart").waitFor();
      assert.match(await section.textContent(), /Starts with the next hour/);

      await section.locator(".influx-stop").click();
      await dialog.getByRole("button", { name: "Stop copying" }).click();
      await section.locator(".influx-start").waitFor();
      assert.match(await section.textContent(), /Connected.*Copy long-term statistics\s*off.*adds the hourly values/s);
      await axe("connected, no copy");
      await section.locator(".influx-start").click();
      await until(async () => (await calls("influx_copy")).map((c) => c.on).join(), "false,true", "off and on again");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("InfluxDB: what it refuses is named, with the way out", async () => {
    for (const theme of ["light", "dark"]) {
      const { page, panel, errors, close } = await open("en", "phone", `&theme=${theme}`);
      try {
        await tab(page, panel, "database");
        await page.addScriptTag({ content: AXE });
        const calls = () => page.evaluate(() => window.__calls.filter((c) => c.type.endsWith("influx_refused")).map(({ attribute, out }) => [attribute, out]));
        const section = panel.locator("#sec-influx");
        const set = (refused) => page.evaluate(async (r) => {
          const host = document.querySelector("storage-manager-panel");
          host._influx = { ...host._influx, ...r.more, refused: { ...host._influx.refused, ...r } };
          await host.updateComplete;
        }, refused);
        const look = async (what, box = "#sec-influx") => {
          const found = await page.evaluate(async (at) => {
            const root = document.querySelector("storage-manager-panel").renderRoot;
            const node = root.querySelector(at) || root.querySelector("sm-detail-sheet").renderRoot.querySelector(at);
            const result = await window.axe.run(node, { resultTypes: ["violations"], rules: { "target-size": { enabled: true } } });
            return result.violations.map((v) => `${v.id}: ${v.nodes[0].html.slice(0, 160)}`);
          }, box);
          assert.deepEqual(found, [], `axe on ${what}`);
          await noOverflow(page, what);
          if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/refused-${what.replaceAll(" ", "-")}-${theme}.png`, fullPage: true });
        };
        const id = await page.evaluate(async () => {
          const now = Date.now() / 1000;
          const host = document.querySelector("storage-manager-panel");
          const first = host._entities.rows[0].entity_id;
          const one = { sent: "string", held: "float", detail: "", never: false, since: now - 4 * 86400 };
          window.__influxRefused = { rows: [
            { ...one, id: first, reason: "attribute", name: "state" },
            { ...one, id: "sensor.router_uptime", reason: "value", name: "lx", sent: "float", held: "integer", since: null, never: true },
            { ...one, id: "sensor.washer_power", reason: "limit", name: "W", detail: "max-values-per-tag limit exceeded" },
          ] };
          await host._ws("influx_connect", { url: "http://192.0.2.10:8086", database: "ha", copy: false });
          await window.__longterm();
          await host._loadInflux(true);
          await host._loadInfluxList();
          return first;
        });

        // the notice leads to them, each with its reason
        const note = section.locator(".refused-note");
        assert.match(await note.textContent(), /3 entities do not arrive.*Nothing is missing in Home Assistant/s);
        await look("notice");
        await note.getByRole("button", { name: "Show" }).click();
        const chip = section.locator(".influx-filters .chip", { hasText: "Refused" });
        assert.equal(await chip.getAttribute("aria-pressed"), "true");
        const rows = section.locator("li.refused");
        assert.equal(await rows.count(), 3);
        assert.match(await rows.nth(0).textContent(), /The attribute “state” does not fit: text sent, decimal number expected\..*Has not arrived since/s);
        assert.match(await rows.nth(1).textContent(), /does not fit the table “lx”: decimal number sent, whole number expected\..*Has never arrived/s);
        assert.match(await rows.nth(2).textContent(), /A limit in InfluxDB is reached: max-values-per-tag/);
        await look("list");
        await rows.nth(1).getByRole("button", { name: /^What helps/ }).click();
        assert.match(await panel.locator(".dialog").textContent(), /In “lx” it came from another program/);
        await page.keyboard.press("Escape");
        await section.locator("#sec-influx-list .influx-search").fill("washer");
        assert.equal(await rows.count(), 1);
        await section.locator("#sec-influx-list .influx-search").fill("");

        // in the sheet: since when, why, and what to do; then that it arrives again
        await page.evaluate((one) => document.querySelector("storage-manager-panel")._openDetail(one), id);
        const box = panel.locator(".refused-box");
        assert.match(await box.textContent(), /InfluxDB refuses the values.*missing since.*will be missing in InfluxDB for all/s);
        const lines = await box.locator(".refused-axis span:not(.gap)").evaluateAll((all) => all.map((e) => {
          const range = document.createRange();
          range.selectNodeContents(e);
          return new Set([...range.getClientRects()].map((r) => Math.round(r.top))).size;
        }));
        assert.deepEqual(lines, [1, 1], "the two days stand in one line each");
        await look("sheet", ".refused-box");
        await box.getByRole("button", { name: /^Leave attribute out/ }).click();
        const again = panel.locator(".refused-ok");
        await again.getByText("Arrives again").waitFor();
        assert.match(await again.textContent(), /Values added from Home Assistant: 1,240\./);
        assert.deepEqual(await calls(), [["state", true]]);
        await look("again", ".refused-ok");
        // the button that is gone takes no focus with it: Escape still closes the sheet
        await page.keyboard.press("Escape");
        await panel.locator(".sheet").waitFor({ state: "detached" });

        // what is left out, and back
        assert.equal(await rows.count(), 2);
        await section.locator(".refused-out").getByRole("button", { name: /^Send again/ }).click();
        await section.locator(".refused-out").waitFor({ state: "detached" });
        assert.deepEqual((await calls()).at(-1), ["state", false]);

        // looking now; it did not work; InfluxDB 3; nothing left
        await section.getByRole("button", { name: "Check now" }).click();
        await until(async () => (await calls()).length, 3, "looked");
        await set({ error: "unreachable", more: { server: { version: "3.12.4" } } });
        await section.getByText("The last check did not finish.").waitFor();
        await section.getByText("InfluxDB 3 also drops values of other entities").waitFor();
        await set({ running: true });
        await section.getByText("Checking …").waitFor();
        await set({ running: false, error: null, rows: [] });
        await section.getByText("InfluxDB takes all values.").waitFor();
        assert.equal(await note.count(), 0);
        assert.deepEqual(errors, []);
      } finally {
        await close();
      }
    }
  });

  test("InfluxDB: one list, a switch for each entity", async () => {
    const { page, panel, errors, close } = await open("en", "phone", "&theme=light");
    try {
      await tab(page, panel, "database");
      await page.addScriptTag({ content: AXE });
      const calls = (type) => page.evaluate((x) => window.__calls.filter((c) => c.type.endsWith(x)).map(({ type: _type, request_id: _id, ...c }) => c), type);
      const section = panel.locator("#sec-influx-list");
      const dialog = panel.locator(".dialog");
      const load = (change = {}) => page.evaluate(async (c) => {
        const host = document.querySelector("storage-manager-panel");
        Object.assign(window.__influxList || {}, c);
        await host._loadInfluxList();
        await host.updateComplete;
      }, change);
      const look = async (what, box = "#sec-influx") => {
        const found = await page.evaluate(async (at) => {
          const root = document.querySelector("storage-manager-panel").renderRoot;
          const node = root.querySelector(at) || root.querySelector("sm-detail-sheet").renderRoot.querySelector(at);
          const result = await window.axe.run(node, { resultTypes: ["violations"], rules: { "target-size": { enabled: true } } });
          return result.violations.map((v) => `${v.id}: ${v.nodes[0].html.slice(0, 160)}`);
        }, box);
        assert.deepEqual(found, [], `axe on ${what}`);
        await noOverflow(page, what);
        if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/list-${what.replaceAll(" ", "-")}.png`, fullPage: true });
      };
      await page.evaluate(async () => {
        const host = document.querySelector("storage-manager-panel");
        await host._ws("influx_connect", { url: "http://192.0.2.10:8086", database: "ha", copy: false });
        await window.__longterm();
        await host._loadInflux(true);
      });
      const chip = (name) => section.locator(".influx-filters .chip", { hasText: new RegExp(`^${name}\\s`) });
      const text = async () => (await section.textContent()).replace(/\s+/g, " ");
      const devices = () => section.locator(".dev-head b").allTextContents();
      const row = (name) => section.getByRole("switch", { name, exact: true });

      // folded devices, five at first; what cannot be found is not offered
      await chip("Sent").waitFor();
      assert.match(await text(), /39 of 43 entities.*All 43 ?Sent 39 ?Not sent 4 ?New 1 ?Suggestions 3/);
      assert.deepEqual(await devices(), ["Heating", "Lamp", "Meter", "Phone", "Router"]);
      assert.match(await text(), /Lamp ?0 of 1 · new/);
      assert.deepEqual(await section.locator(".dev-head ha-icon").evaluateAll((all) => all.map((i) => i.getAttribute("icon"))), ["mdi:gauge", "mdi:lightbulb", "mdi:thermostat", "mdi:gauge", "mdi:router-wireless"]);
      assert.equal(await section.locator(".influx-pick input").count(), 0);
      await section.locator(".influx-more").click();
      assert.deepEqual((await devices()).slice(5), ["Sun", "Washer"]);
      await look("folded");

      // a device with many entities shows them bit by bit
      await section.locator(".dev-head", { hasText: "Heating" }).click();
      assert.equal(await section.locator(".influx-pick input").count(), 30);
      await section.getByRole("button", { name: "Show 5 more" }).click();
      assert.equal(await section.locator(".influx-pick input").count(), 35);
      await section.locator(".dev-head", { hasText: "Heating" }).click();
      assert.equal(await section.locator(".influx-pick input").count(), 0);

      // named singly in the YAML: locked, and which line it is
      await section.locator(".dev-head", { hasText: "Meter" }).click();
      assert.ok(await row("climate.meter").isDisabled());
      assert.ok(await row("climate.meter").isChecked());
      await section.getByRole("button", { name: "Why?" }).click();
      assert.match(await dialog.textContent(), /Delete this line there:.*- climate\.meter.*restart Home Assistant/s);
      assert.doesNotMatch(await dialog.textContent(), /sends everything/);
      await page.keyboard.press("Escape");

      // a search opens what it finds; one switched on goes at once, and back
      const search = section.getByRole("searchbox", { name: "Search by name" });
      await search.fill("washer");
      assert.deepEqual(await devices(), ["Washer"]);
      assert.match(await text(), /sensor\.washer_power ?YAML: domain sensor/);
      await row("binary_sensor.washer_door").click();
      await panel.locator(".toast").getByText("binary_sensor.washer_door is sent now.").waitFor();
      await section.getByText("Being applied").waitFor();
      await until(async () => /40 of 43/.test(await text()), true, "counted");
      await look("switched on");
      await panel.locator(".toast").getByRole("button", { name: "Undo" }).click();
      await panel.locator(".toast").getByText("binary_sensor.washer_door is no longer sent.").waitFor();
      assert.equal(await panel.locator(".toast button").count(), 0);
      assert.equal(await row("binary_sensor.washer_door").isChecked(), false);
      assert.deepEqual((await calls("influx_switch")).map((c) => [c.names[0], c.on]), [["binary_sensor.washer_door", true], ["binary_sensor.washer_door", false]]);

      // off and on again quickly: one after the other, the last one stays
      await search.fill("");
      await chip("Sent").click();
      await search.fill("router");
      await row("sensor.router_uptime").click();
      assert.ok(await row("sensor.router_uptime").isVisible(), "it stays in view in the filter it no longer fits");
      await row("sensor.router_uptime").click();
      await row("sensor.router_uptime").click();
      await until(async () => (await calls("influx_switch")).length, 5, "all three asked");
      assert.deepEqual((await calls("influx_switch")).slice(2).map((c) => c.on), [false, true, false]);
      await page.evaluate(() => {
        const l = window.__influxList;
        l.rows = l.rows.map((r) => ({ ...r, pending: undefined }));
      });
      await load();
      await section.getByText("Switched off by you").waitFor();
      await search.fill("");
      await chip("Changed").click();
      assert.deepEqual(await devices(), ["Router"]);

      // new ones, and what brings little there: the largest first
      await chip("New").click();
      assert.match(await text(), /light\.lamp ?New since .* · Not in the YAML/);
      await chip("Suggestions").click();
      assert.match(await text(), /You decide\. ?sensor\.phone_ssid ?Mostly sends the same value again · 14% of all values ?Named one by one.*sensor\.strike_48291 and similar \(\+126\) ?Each was there for less than a day · < 1% of all values/);
      assert.equal(await section.locator(".influx-pick input:not(:disabled)").count(), 1);
      await look("suggestions");
      await section.locator(".influx-pick li", { hasText: "strike" }).getByRole("switch").click();
      await until(async () => (await calls("influx_switch")).at(-1).names[0], "sensor.strike_[0-9]*", "the pattern");
      await chip("Changed").click();
      await section.locator(".influx-pick li", { hasText: "strike" }).getByText("Switched off by you").waitFor();
      await search.fill("nothing like that");
      await section.getByText("Nothing found.").waitFor();
      await search.fill("");

      // new devices: what comes along, and an area to that
      const auto = section.locator(".influx-auto");
      assert.match(await auto.textContent(), /Comes along by itself: sensor \(YAML\)\./);
      await auto.getByRole("button", { name: "Choose a room or label" }).click();
      await dialog.getByRole("button", { name: "Kitchen" }).click();
      await dialog.getByRole("button", { name: "Save" }).click();
      await auto.getByText("sensor (YAML), room Kitchen").waitFor();
      assert.deepEqual((await calls("influx_along"))[0], { areas: ["kitchen"], labels: [] });

      // the same switch in the sheet of an entity
      const id = await page.evaluate(() => document.querySelector("storage-manager-panel")._entities.rows[0].entity_id);
      await page.evaluate((one) => window.__influxList.rows.push({ id: one, sent: true, why: "rest" }), id);
      await load();
      await page.evaluate((one) => document.querySelector("storage-manager-panel")._openDetail(one), id);
      const own = panel.locator(".influx-one");
      await own.getByRole("switch", { name: "Send to InfluxDB" }).click();
      await own.getByText("Being applied").waitFor();
      assert.deepEqual((await calls("influx_switch")).at(-1), { names: [id], on: false });
      await look("sheet", ".influx-one");
      await page.evaluate(() => (document.querySelector("storage-manager-panel")._detail = undefined));

      // refused: taken back, and why; the last line of the YAML; nothing to write to; lines nobody can read
      await page.evaluate(() => (window.__influxFails = "influx_named"));
      await chip("All").click();
      await search.fill("lamp");
      await row("light.lamp").click();
      await panel.locator(".toast").getByText("Take it out there first").waitFor();
      await page.evaluate(() => (window.__influxFails = null));
      await load({ error: "filter" });
      await until(() => row("light.lamp").isChecked(), false, "as it is");
      await section.getByText("What was set before applies again.").first().waitFor();
      await load({ error: null, auto: { kind: "some", yaml: [], area_ids: [], label_ids: [], areas: [], labels: [] }, analysed: false });
      assert.match(await auto.textContent(), /Nothing new comes along by itself/);
      await section.getByText("after the next analysis").waitFor();
      await search.fill("meter");
      await section.getByRole("button", { name: "Why?" }).click();
      await dialog.getByText("Home Assistant sends everything").waitFor();
      await page.keyboard.press("Escape");
      await page.evaluate(async () => {
        window.__influx.restart = true;
        await document.querySelector("storage-manager-panel")._loadInflux();
      });
      await section.getByText("only at the next restart").waitFor();
      await load({ state: "packages", auto: { kind: "rest", yaml: ["sun"], area_ids: [], label_ids: [], areas: [], labels: [] } });
      await section.locator(".influx-what").getByText("there is no packages folder").waitFor();
      assert.equal(await section.locator(".influx-pick input:not(:disabled)").count(), 0);
      assert.match(await auto.textContent(), /except what your YAML leaves out: sun/);
      assert.equal(await auto.locator("button").count(), 0);
      await load({ state: "unreadable", rows: [], patterns: [], auto: null });
      assert.equal(await section.locator(".influx-pick").count(), 0);
      await load({ state: "not_connected" });
      assert.equal(await section.locator(".influx-what").count(), 0);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  for (const theme of ["light", "dark"])
    test(`InfluxDB and Grafana: installed and set up from the page (${theme})`, async () => {
      const { page, panel, errors, close } = await open("en", "phone", `&theme=${theme}`);
      try {
        const calls = (type) => page.evaluate((x) => window.__calls.filter((c) => c.type.endsWith(x)), type);
        await page.route("**/api/hassio_ingress/**", (route) => route.fulfill({ contentType: "text/html", body: "<title>Grafana</title>" }));
        await page.addScriptTag({ content: AXE });
        const good = async (selector, what) => {
          assert.deepEqual(await axe(page, selector), [], `axe on ${what}`);
          await noOverflow(page, what);
          if (process.env.SHOTS) await panel.locator(selector).screenshot({ path: `${process.env.SHOTS}/${what.replaceAll(" ", "-")}-${theme}.png` });
        };
        const influx = panel.locator("#sec-influx");
        const grafana = panel.locator("#sec-grafana");
        const state = (name, change) =>
          page.evaluate(async ([n, c]) => {
            Object.assign(window[`__${n}`], c);
            await document.querySelector("storage-manager-panel")[n === "influx" ? "_loadInflux" : "_loadGrafana"]();
          }, [name, change]);
        await tab(page, panel, "database");
        await panel.locator("#to-longterm").waitFor();

        // nothing is there: both in one block, InfluxDB as an app and Grafana left out
        const main = influx.locator(".setup-main");
        const way = (kind, value) => influx.locator(`.setup-part.${kind} input[value=${value}]`);
        await state("influx", { apps: [], can_install: true, free: 48 * 1024 ** 3 });
        await state("grafana", {});
        assert.equal(await grafana.count(), 0, "it needs InfluxDB first");
        await page.evaluate(() => window.__longterm());
        await main.waitFor();
        assert.match(await influx.textContent(), /Recommended · about 1 GB · no password.*optional.*Without Grafana.*about 3 GB.*Needs about 1 GB, 48 GB are free.*Install and set up/s);
        assert.ok((await way("influx", "app").isChecked()) && (await way("grafana", "none").isChecked()));
        await good("#sec-influx", "both install");
        await way("grafana", "app").check();
        assert.match(await influx.textContent(), /Needs about 4 GB/);
        // what a beginner agrees to stands there without opening anything
        const agreed = influx.locator(".setup-agree");
        assert.ok(await agreed.isVisible());
        assert.match(await agreed.textContent(), /sends all live values.*Community Apps.*run all the time and use memory.*Settings > Apps.*several minutes/s);
        assert.match(await influx.locator("h2").textContent(), /Long-term data and charts/, "a title for both");
        assert.match(await influx.locator(".graf-rights").textContent(), /an access of its own to InfluxDB that can only read/);
        // too little space: said, and not begun; not known: nothing is claimed
        await state("influx", { free: 2 * 1024 ** 3 });
        assert.match(await influx.locator(".warn-text").textContent(), /Not enough space: about 4 GB needed, 2 GB free/);
        assert.ok(await main.isDisabled());
        await good("#sec-influx", "no space");
        await way("grafana", "none").check();
        assert.ok(await main.isEnabled(), "InfluxDB alone fits");
        await way("grafana", "app").check();
        await state("influx", { free: null });
        await state("grafana", { found: { app: null, can_install: true, free: null, other: null } });
        assert.match(await influx.textContent(), /Needs about 4 GB(?!,)/);
        assert.ok(await main.isEnabled());

        // one click; the steps of both stay on the page, a failed one says why
        await main.click();
        await influx.locator(".setup-run").waitFor();
        // the button is gone: the focus is on what took its place, and says the step
        await until(() => focused(page), "Setting up InfluxDB: Install the app", "the focus follows");
        const asked = (await calls("influx_setup")).at(-1);
        assert.deepEqual([asked.install, asked.copy, asked.grafana.install, asked.grafana.words.title], [true, true, true, "Long-term data"]);
        assert.equal(await influx.locator("li[aria-current=step]").textContent(), "Install the app: in progress");
        assert.deepEqual(await influx.locator(".setup-run h3").allTextContents(), ["InfluxDB", "Grafana"]);
        assert.equal(await influx.locator("li.open").count(), 7);
        await good("#sec-influx", "both at work");
        await state("influx", { setup_running: false, setup: { steps: ["install", "start", "connect"], after: ["source"], step: "start", error: "app_start" } });
        assert.match(await influx.textContent(), /InfluxDB: setup stopped.*does not start or does not answer/s);
        assert.equal(await influx.locator("li.done").count(), 1);
        // not by the color and the icon alone
        assert.deepEqual(await influx.locator("li .sr-only").allTextContents(), [": done", ": failed", ": still to do", ": still to do"]);
        assert.match(await influx.locator("b[role=status]").textContent(), /setup stopped: Start the app/);
        await good("#sec-influx", "influx stopped");
        await influx.locator(".setup-again").click();
        await until(async () => (await calls("influx_setup")).length, 2, "tried again");
        const again = (await calls("influx_setup")).at(-1);
        assert.deepEqual([again.install, again.grafana.install], [true, true]);
        // after a reload: the apps need nothing entered, an address does
        await page.evaluate(() => (document.querySelector("storage-manager-panel")._setupLast = undefined));
        await state("influx", { setup_running: false, setup: { steps: ["start", "connect"], after: ["source"], step: "start", error: "app_start" } });
        assert.equal(await influx.locator(".setup-again").count(), 0);
        await influx.locator(".setup-choose").click();
        await main.waitFor();
        await state("influx", { setup: { steps: ["start", "connect"], after: [], step: "start", error: "app_start" } });
        assert.equal(await influx.locator(".setup-again").count(), 1);

        // InfluxDB is done, Grafana still at work: one list until the last step
        await state("influx", { setup: null, connected: true, server: { url: "http://x:8086", database: "ha", version: "1.13.2", keeps: null, error: null } });
        const before = ["install", "start", "connect"];
        await state("grafana", { influx: true, running: true, job: { before, steps: ["source", "dashboard", "check"], step: "source", error: null } });
        assert.equal(await influx.locator("li.done").count(), 3);
        assert.equal(await grafana.count(), 0);
        // it fails: InfluxDB stays done, the problem stands at Grafana
        await state("grafana", { running: false, job: { before, steps: ["install", "start", "source"], step: "source", error: "grafana_source" } });
        await grafana.waitFor();
        assert.equal(await influx.locator(".setup-run").count(), await grafana.locator(".setup-run").count(), "only Grafana's steps are left");
        await until(() => page.evaluate(() => document.querySelector("storage-manager-panel").renderRoot.activeElement?.id), "sec-grafana", "the page goes along to where it ended");
        assert.deepEqual(await page.evaluate(() => document.querySelector("storage-manager-panel")._longtermBad()), ["Grafana"]);
        assert.match(await grafana.textContent(), /does not reach InfluxDB/);
        assert.equal(await grafana.locator(".setup-run h3").count(), 0, "its own steps only");
        await good("#sec-grafana", "grafana stopped");
        await grafana.locator(".setup-again").click();
        await until(async () => (await calls("grafana_setup")).length, 1, "tried again");
        assert.equal((await calls("grafana_setup")).at(-1).install, true);

        // the InfluxDB app is there: preselected, started where it is stopped
        await state("grafana", { influx: false, running: false, job: null });
        await state("influx", { connected: false, server: null, can_install: false, apps: [{ slug: "a0d7b954_influxdb", name: "InfluxDB", version: "6.0.1", started: false, alone: true, url: "http://x:8086" }] });
        await influx.getByRole("button", { name: "Start and set up" }).waitFor();
        assert.match(await influx.textContent(), /InfluxDB app 6.0.1 · stopped · no password/);
        await influx.getByRole("switch").uncheck();
        await good("#sec-influx", "influx app");
        await main.click();
        await influx.locator(".setup-run").waitFor();
        const alone = (await calls("influx_setup")).at(-1);
        assert.deepEqual([alone.copy, alone.install, "grafana" in alone, "url" in alone], [false, false, false, false]);
        // before 2026.3 the connection is written by hand
        await state("influx", { setup_running: false, setup: null, lines: "influxdb:\n  host: x\n" });
        assert.match(await influx.locator("pre").textContent(), /host: x/);
        await state("influx", { lines: null, connected: true, server: { url: "http://x:8086", database: "ha", version: "1.13.2", keeps: null, error: null } });

        // Grafana later, on its own: what it may do in InfluxDB is said before
        await state("grafana", { influx: true });
        await page.evaluate(() => window.__longterm());
        await grafana.locator(".setup-main").waitFor();
        assert.equal(await grafana.locator("input[value=none]").count(), 0);
        assert.match(await grafana.textContent(), /about 3 GB.*could also write and delete there/s);
        await state("grafana", { read_only: true });
        assert.match(await grafana.textContent(), /an access of its own to InfluxDB that can only read/);
        await good("#sec-grafana", "grafana install");

        // the app is there already, with dashboards and a data source
        await state("grafana", {
          running: false, job: null,
          found: { app: { slug: "a0d7b954_grafana", name: "Grafana", version: "13.1.0", started: true }, can_install: false, other: { url: "http://a0d7b954-grafana:3000", version: "13.3.0" } },
        });
        // nobody has signed in yet: nothing is promised
        assert.match(await grafana.textContent(), /Grafana app 13.1.0 · running(?! ·)/);
        assert.match(await grafana.locator(".graf-rights").textContent(), /already has a data source that fits, it stays/);
        await good("#sec-grafana", "grafana app");
        // its sign-in was changed: the click finds out, and asks for the other one
        await page.evaluate(() => (window.__grafanaFails = "grafana_denied"));
        await grafana.locator(".setup-main").click();
        await grafana.getByText("another sign-in than the usual one").waitFor();
        await until(() => page.evaluate(() => document.querySelector("storage-manager-panel").renderRoot.activeElement?.name), "password", "the first empty field");
        await good("#sec-grafana", "grafana app sign in");
        await page.evaluate(() => (window.__grafanaFails = null));
        await grafana.locator("input[name=password]").fill("theirs");
        await grafana.locator(".setup-main").click();
        await grafana.locator(".setup-run").waitFor();
        const signed = (await calls("grafana_setup")).at(-1);
        assert.deepEqual([signed.username, signed.password, "url" in signed], ["admin", "theirs", false]);
        // the same found out only after the app was started
        await page.evaluate(() => (document.querySelector("storage-manager-panel")._setupLast = undefined));
        await state("grafana", { running: false, job: { before: [], steps: ["start", "source"], step: "source", error: "grafana_denied" } });
        assert.equal(await grafana.locator(".setup-again").count(), 0, "the same again is refused again");
        await grafana.locator(".setup-choose").click();
        assert.match(await grafana.textContent(), /running · with a sign-in/);
        await until(() => page.evaluate(() => document.querySelector("storage-manager-panel").renderRoot.activeElement?.name), "setup-grafana", "the choice has the focus");
        await page.evaluate(() => (document.querySelector("storage-manager-panel")._setupState = undefined));
        await state("grafana", { running: false, job: null });

        // ready: the chart on the page, the dashboard over it, and for one entity
        const ready = { url: "http://a0d7b954-grafana:3000", app: "a0d7b954_grafana", access: "app", source: "My Influx", source_made: false, entity: "kitchen", empty: false, link: null, version: "13.3.0", dashboards: 6, moved: false, error: null };
        await state("grafana", { ready, copy: true });
        await influx.locator("iframe.graf-chart").waitFor();
        assert.match(await influx.locator("iframe.graf-chart").getAttribute("src"), new RegExp(`^/api/hassio_ingress/page/d-solo/storage_manager\\?var-entity=kitchen&theme=${theme}&panelId=3$`));
        await good("#sec-grafana", "grafana ready");
        await grafana.locator(".graf-open").click();
        const view = panel.locator("dialog.graf-view");
        await view.waitFor();
        assert.match(await view.locator("iframe").getAttribute("src"), /page\/d\/storage_manager\?var-entity=kitchen/);
        await view.getByRole("button", { name: "Close" }).click();
        await view.waitFor({ state: "detached" });
        // Back closes the dashboard, not the page
        await grafana.locator(".graf-open").click();
        await view.waitFor();
        await page.goBack();
        await view.waitFor({ state: "detached" });
        assert.equal(await grafana.count(), 1);
        await page.evaluate(() => document.querySelector("storage-manager-panel")._openDetail("sensor.power"));
        // all years is meant: from the first hour InfluxDB has; version 3 cannot read that much
        await state("influx", { server: { version: "3.12.4" }, copy: { ...(await page.evaluate(() => window.__influx.copy)), since: 1700000000 } });
        assert.match(await panel.locator(".graf-entity").textContent(), /Open in Grafana/);
        await state("influx", { server: { version: "1.13.2" } });
        assert.match(await panel.locator(".graf-entity").textContent(), /See all years/);
        await panel.locator(".graf-entity").click();
        assert.match(await view.locator("iframe").getAttribute("src"), /var-entity=weather_forecast_blob&.*from=1700000000000&to=now/);
        const [bar, close] = await Promise.all([view.locator(".graf-bar").boundingBox(), view.getByRole("button", { name: "Close" }).boundingBox()]);
        assert.ok(bar.x + bar.width - close.x - close.width < 30, "Close is at the right edge");
        await page.keyboard.press("Escape");
        await view.waitFor({ state: "detached" });
        assert.equal(await panel.locator(".sheet").count(), 1, "Escape closes the dashboard, not the sheet under it");
        await panel.locator(".graf-entity").click();
        await view.waitFor();
        await page.goBack();
        await view.waitFor({ state: "detached" });
        assert.equal(await panel.locator(".sheet").count(), 1, "and so does Back");
        await page.keyboard.press("Escape");

        // a dashboard deleted there is offered again; removing says what stays
        await state("grafana", { ready: { ...ready, error: "gone" } });
        assert.match(await grafana.textContent(), /no longer exists in Grafana/);
        await state("grafana", { ready: { ...ready, error: "unreachable", dashboards: null } });
        assert.match(await grafana.textContent(), /cannot be reached right now.*Dashboards of your own\s*unknown/s);
        await state("grafana", { ready: { ...ready, app: null, link: "http://192.0.2.10:3000", error: "denied", dashboards: null } });
        assert.match(await grafana.locator(".influx-head").textContent(), /refuses Storage Manager's access.*deleted or changed there/s);
        await state("grafana", { ready: { ...ready, moved: true } });
        assert.match(await grafana.locator(".influx-head.bad").textContent(), /does not show the current data.*still reads from the old one/s);
        assert.deepEqual(await page.evaluate(() => document.querySelector("storage-manager-panel")._longtermBad()), ["Grafana"]);
        await state("grafana", { ready });
        await grafana.locator(".graf-remove").click();
        assert.match(await panel.locator(".dialog").textContent(), /only its own dashboard.*This stays.*The Grafana app.*data source.*all data in InfluxDB/s);
        await good(".dialog", "grafana remove");
        await panel.locator(".dialog").getByRole("button", { name: "Remove the dashboard" }).click();
        await until(async () => (await calls("grafana_remove")).length, 1, "removed");
        assert.deepEqual(errors, []);
      } finally {
        await close();
      }
    });

  test("Grafana somewhere else: found by its address, signed in to once", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      const calls = (type) => page.evaluate((x) => window.__calls.filter((c) => c.type.endsWith(x)), type);
      const load = (change) =>
        page.evaluate(async (c) => {
          Object.assign(window.__grafana, c);
          const host = document.querySelector("storage-manager-panel");
          await host._loadInflux();
          await host._loadGrafana();
        }, change);
      await tab(page, panel, "database");
      await page.addScriptTag({ content: AXE });
      await panel.locator("#to-longterm").waitFor();
      const grafana = panel.locator("#sec-grafana");
      await page.evaluate(() => document.querySelector("storage-manager-panel")._ws("influx_connect", { url: "http://192.0.2.10:8086", database: "ha", copy: true }));
      await load({ influx: true, supervised: false, copy: true, found: { app: null, can_install: false, free: null, other: null } });
      await page.evaluate(() => window.__longterm());
      const main = grafana.locator(".setup-main");
      await main.waitFor();
      assert.equal(await grafana.locator("input[type=radio]").count(), 0, "nothing to choose where no app can be installed");
      assert.equal(await grafana.getByRole("switch").count(), 0, "the copy is on already");
      assert.ok(await main.isDisabled());

      // looking around, only on a click: at work, nothing, no network, one
      assert.equal((await calls("network_search")).length, 0);
      const search = grafana.locator(".setup-search");
      await page.evaluate(() => { window.__searchWait = new Promise((done) => (window.__searchGo = done)); });
      await search.click();
      await grafana.getByText("Searching the network").waitFor();
      // pressed again nothing is asked twice, and the focus stays on it
      await search.click({ force: true });
      assert.equal((await calls("network_search")).length, 1);
      assert.match(await focused(page), /Search the network/);
      await page.evaluate(() => window.__searchGo());
      await grafana.getByText("Nothing found. Searched 192.0.2.1 to 192.0.2.254, port 3000.").waitFor();
      assert.deepEqual(await axe(page, "#sec-grafana"), []);
      await page.evaluate(() => (window.__searchFails = "search_no_network"));
      await search.click();
      await grafana.getByText("knows no home network").waitFor();
      await page.evaluate(() => { window.__searchFails = null; window.__network = { grafana: [{ url: "http://192.0.2.31:3000", name: "nas.local", version: "13.3.0" }] }; });
      await search.click();
      await grafana.getByText("nas.local").waitFor();
      assert.equal(await grafana.locator("input[name=url]").inputValue(), "http://192.0.2.31:3000");
      assert.equal(await grafana.locator("input[type=radio]").count(), 0, "one alone is no choice");
      assert.match(await grafana.textContent(), /Found: 1.*nas.local.*Grafana 13.3.0 · 192.0.2.31:3000/s);
      assert.deepEqual(await axe(page, "#sec-grafana"), []);
      await noOverflow(page, "the search");

      await grafana.locator("input[name=url]").fill("https://192.0.2.10:3000");
      await grafana.getByLabel("Check the certificate").uncheck();
      await page.evaluate(() => (window.__grafanaFails = "grafana_not_grafana"));
      await main.click();
      await grafana.getByText("Something other than Grafana").waitFor();
      await page.evaluate(() => (window.__grafanaFails = null));
      await main.click();
      const form = grafana.locator(".setup-sign");
      await form.waitFor();
      assert.match(await grafana.textContent(), /Version 13.3.0 · https:\/\/192.0.2.10:3000/);
      assert.equal(await page.evaluate(() => document.querySelector("storage-manager-panel").renderRoot.activeElement.name), "password");
      await form.locator("input[name=password]").fill("wrong");
      await page.evaluate(() => (window.__grafanaFails = "grafana_denied"));
      await main.click();
      await form.getByText("Name or password is wrong, or the user is not an administrator.").waitFor();
      await page.evaluate(() => (window.__grafanaFails = null));
      await form.getByRole("button", { name: "Enter a token instead" }).click();
      await form.locator("input[name=token]").fill("glsa_x");
      assert.deepEqual(await axe(page, "#sec-grafana"), []);
      await main.click();
      await grafana.locator(".setup-run").waitFor();
      const { url, verify_ssl, token, password } = (await calls("grafana_setup")).at(-1);
      assert.deepEqual([url, verify_ssl, token, password], ["https://192.0.2.10:3000", false, "glsa_x", undefined]);
      // failed: a password is asked for again, not repeated from memory
      await load({ running: false, job: { before: [], steps: ["source", "dashboard", "check"], step: "dashboard", error: "grafana_answer" } });
      assert.equal(await grafana.locator(".setup-again").count(), 0);
      await grafana.getByRole("button", { name: "Back to the choice" }).click();
      await main.waitFor();
      assert.equal(await form.count(), 0);

      // ready: opens in a tab of its own
      await load({ job: null, ready: { url: "https://192.0.2.10:3000", app: null, access: "own", source: "Home Assistant (InfluxDB)", source_made: true, entity: "kitchen", empty: true, link: "https://192.0.2.10:3000", version: "13.3.0", dashboards: 2, moved: false, error: null } });
      assert.match(await grafana.textContent(), /held nothing yet at setup.*access of its own in Grafana/s);
      // what holds for the access is said as it came out
      await load({ ready: { ...(await page.evaluate(() => window.__grafana.ready)), access: null, source_made: false } });
      assert.match(await grafana.textContent(), /got no access of its own in Grafana.*was there already, with the rights it had/s);
      await load({ ready: { ...(await page.evaluate(() => window.__grafana.ready)), access: "own", source_made: true } });
      assert.equal(await grafana.locator("iframe").count(), 0);
      await page.evaluate(() => (window.open = (...args) => (window.__opened = args)));
      await grafana.locator(".graf-open").click();
      assert.match((await page.evaluate(() => window.__opened))[0], /^https:\/\/192.0.2.10:3000\/d\/storage_manager\?var-entity=kitchen/);
      // the app was stopped or removed since: offered as at first, not only "look again"
      await load({ ready: { ...(await page.evaluate(() => window.__grafana.ready)), app: "a0d7b954_grafana", error: "off" }, found: { app: { slug: "a0d7b954_grafana", name: "Grafana", version: "13", started: false }, other: null, can_install: false, free: null } });
      await grafana.getByRole("button", { name: "Start and set up" }).waitFor();
      assert.doesNotMatch(await grafana.textContent(), /no longer exists/);
      assert.match(await grafana.locator(".banner").textContent(), /app is stopped or no longer installed/);
      await load({ ready: { ...(await page.evaluate(() => window.__grafana.ready)), app: null, error: null }, found: null });
      // Home Assistant sends elsewhere by now: signed in to again
      await page.evaluate(() => (window.__grafana.ready.moved = true));
      await load({});
      await grafana.locator(".graf-again").click();
      await form.waitFor();
      assert.equal(await form.locator("input[name=password]").inputValue(), "");
      await form.locator(".setup-return").click();
      assert.equal(await grafana.locator("input[name=url]").inputValue(), "https://192.0.2.10:3000");
      await until(() => page.evaluate(() => document.querySelector("storage-manager-panel").renderRoot.activeElement?.name), "url", "Back takes the focus along");
      // a deletion in InfluxDB: what the dashboards read is not known
      const said = await page.evaluate(() => {
        const host = document.querySelector("storage-manager-panel");
        host._state.ask({ title: "x", body: host._grafanaReads({ entities: 0, dashboards: [], count: 0, unknown: true }), confirm: "x", action: () => {} });
        return host.updateComplete.then(() => host.renderRoot.querySelector("sm-dialog").updateComplete).then(() => host.renderRoot.querySelector("sm-dialog").renderRoot.textContent);
      });
      assert.match(said, /could not be read completely\. More may be affected/);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("InfluxDB: old history moves to the archive", async () => {
    const { page, panel, errors, close } = await open(process.env.SHOT_LANG || "en", process.env.SHOT_AT || "phone", `&theme=${process.env.SHOT_THEME || "light"}`);
    const words = !process.env.SHOT_LANG;
    try {
      await tab(page, panel, "database");
      await page.addScriptTag({ content: AXE });
      const calls = (type) => page.evaluate((x) => window.__calls.filter((c) => c.type.endsWith(x)).map(({ type: _type, request_id: _id, ...c }) => c), type);
      const section = panel.locator("#sec-influx-archive");
      const dialog = panel.locator(".dialog");
      const look = async (what, box = "#sec-influx-archive") => {
        const found = await page.evaluate(async (at) => {
          const root = document.querySelector("storage-manager-panel").renderRoot;
          const inside = (tag) => root.querySelector(tag)?.renderRoot.querySelector(at);
          const node = root.querySelector(at) || inside("sm-detail-sheet") || inside("sm-dialog");
          node.scrollIntoView();
          const result = await window.axe.run(node, { resultTypes: ["violations"], rules: { "target-size": { enabled: true } } });
          return result.violations.map((v) => `${v.id}: ${v.nodes[0].html.slice(0, 160)}`);
        }, box);
        assert.deepEqual(found, [], `axe on ${what}`);
        await noOverflow(page, what);
        if (process.env.SHOTS) {
          const at = `${process.env.SHOTS}/archive-${what.replaceAll(" ", "-")}.png`;
          if (box.startsWith("#sec")) await panel.locator(box).screenshot({ path: at });
          else await page.screenshot({ path: at });
        }
      };
      const load = (change = {}, status = {}) => page.evaluate(async ([c, s]) => {
        const host = document.querySelector("storage-manager-panel");
        for (const [id, r] of Object.entries(c)) Object.assign(window.__archive[id], r);
        Object.assign(window.__influx.archive, s);
        await host._loadInflux();
        await host._loadArchive();
        await host.updateComplete;
      }, [change, status]);
      await page.evaluate(async () => {
        const host = document.querySelector("storage-manager-panel");
        await host._ws("influx_connect", { url: "http://192.0.2.10:8086", database: "ha", copy: false });
        await host._loadInflux(true);
        await host._openLongterm();
      });

      // folded with "off" while nothing is archived
      const toggle = section.locator(".fold-toggle");
      assert.equal(await toggle.getAttribute("aria-expanded"), "false");
      if (words) assert.match(await section.textContent(), /Archive history.*Off/s);
      await look("folded");
      await load({ "sensor.power": { on: true } });
      await load();
      if (words) assert.doesNotMatch(await section.textContent(), /Off/);
      await load({ "sensor.power": { on: false } });
      await load();
      await section.locator(".fold-toggle[aria-expanded=false]").click();
      // what is worth it comes first, with one button for all of it; nothing is deleted by switching on
      await section.locator(".arch-all").waitFor();
      assert.equal(await section.locator(".influx-pick li").count(), 2);
      assert.equal(await section.locator(".arch-shorten").count(), 0);
      await look("choose");
      await section.locator(".arch-all").click();
      await section.locator(".arch-shorten").waitFor();
      assert.deepEqual(await calls("influx_archive_switch"), [{ names: ["sensor.power", "light.hall"], on: true }]);
      await section.locator(".influx-filters .chip").last().click();
      if (words) {
        await section.getByText("Stays here 7 days: a dashboard shows more days").waitFor();
        await section.getByText("a helper reads its history").waitFor();
        await section.getByText("Is not recorded").waitFor();
      }
      const mean = section.locator(".influx-pick .switch-line").nth(3).getByRole("switch");
      await mean.click();
      await until(async () => (await calls("influx_archive_switch")).length, 2, "one more");
      assert.equal(await section.locator(".influx-pick .switch-line").nth(4).getByRole("switch").isDisabled(), true);
      await look("checked");

      // while it compares, the page says how far it is
      await load({}, { running: { step: "checking", done: 22, of: 36 } });
      await section.locator(".arch-running").waitFor();
      assert.equal(await section.locator(".arch-shorten").count(), 0);
      await look("running");
      await load({}, { running: null });

      // shorter in Home Assistant: first what goes for good, with its tick; also what someone wanted longer
      await load({ "sensor.power": { longer: 400 } });
      await section.locator(".arch-shorten").click();
      await dialog.locator(".copy-part.gone").waitFor();
      const go = dialog.locator(".btn.danger");
      assert.equal(await go.isDisabled() || (await go.getAttribute("aria-disabled")) === "true", true);
      if (words) {
        const said = (await dialog.textContent()).replace(/\s+/g, " ");
        assert.match(said, /Shorten to 3 days in Home Assistant\?.*From then on, for good.*older than 3 days leaves Home Assistant, without Undo/);
        assert.match(said, /Stays as it is: a helper reads its history/);
        assert.match(said, /Were to be kept longer so far, shorter from then on.*So far 400 days/);
      }
      await look("ask", ".dialog");
      await dialog.locator(".copy-yes input").check();
      await go.click();
      await until(async () => (await calls("influx_archive_shorten")).at(-1).expect, { "sensor.power": 3, "light.hall": 3 }, "what was shown, with its days");
      if (words) await section.getByText("Active: Home Assistant keeps 3 days, older values are in the archive").first().waitFor();
      else await section.locator(".influx-head").waitFor();
      await look("active");
      assert.equal(await section.locator(".arch-shorten").count(), 0, "nothing left to do");

      // where to look at what is in the archive: Grafana, once it is set up, here and in the entity's sheet
      assert.equal(await section.locator(".graf-entity").count(), 0);
      await page.evaluate(async () => {
        window.__grafana = { influx: true, ready: { url: "http://192.0.2.10:3000", app: null, access: "own", link: "http://192.0.2.10:3000", source: "InfluxDB", source_made: true, read_only: true, entity: "power", empty: false, version: "13.3.0", dashboards: 0, moved: false, error: null } };
        window.open = (url) => (window.__opened = url);
        await document.querySelector("storage-manager-panel")._loadGrafana();
      });
      await section.locator(".graf-entity").click();
      assert.match(await page.evaluate(() => window.__opened), /^http:\/\/192\.0\.2\.10:3000\/d\/storage_manager\?var-entity=(power|hall)&/, "an archived one");
      // without the copy: as far back as the archive can go
      await load({}, { from: 1700000000 });
      await section.locator(".graf-entity", { hasText: words ? "See all years" : "" }).click();
      assert.match(await page.evaluate(() => window.__opened), /&from=1700000000000&to=now$/);
      await look("with grafana");

      // longer deletes nothing: at once
      await section.locator(".arch-days").selectOption("7");
      await section.locator(".arch-shorten").click();
      await until(async () => (await calls("influx_archive_shorten")).at(-1), { days: 7, expect: { "sensor.power": 7, "light.hall": 7 } }, "at once");
      assert.equal(await dialog.count(), 0);
      await section.locator(".arch-days").selectOption("3");
      await section.locator(".arch-shorten").waitFor();

      // InfluxDB away: it waits, and until when that is safe
      await load({ "sensor.power": { problem: "refused", missing: 38 } }, { error: "unreachable", deadline: Date.now() / 1000 + 5 * 86400 });
      await section.locator(".influx-head.bad").waitFor();
      if (words) await section.getByText(/Home Assistant itself deletes values that are not confirmed/).waitFor();
      await look("away");
      await page.evaluate(() => (window.__influxFails = "influx_unreachable"));
      await section.locator(".arch-days").selectOption("7");
      await page.evaluate(() => (window.__influxFails = null));
      await load({ "sensor.power": { problem: null, missing: null } }, { error: null, deadline: null });

      // off again: asked where Home Assistant keeps less by now
      const first = section.locator(".influx-pick .switch-line").first().getByRole("switch");
      await first.click();
      await dialog.waitFor();
      assert.equal(await first.isChecked(), true);
      await page.keyboard.press("Escape");

      // no longer sent means no longer archived: asked too; and the sheet has it all in one place
      const id = await page.evaluate(() => {
        const host = document.querySelector("storage-manager-panel");
        const one = host._entities.rows[0].entity_id;
        window.__influxList.rows.push({ id: one, sent: true, why: "rest" });
        window.__archive[one] = { ...window.__archive["sensor.power"], on: true, short: true, before: 10 };
        host._entities.rows[0].tier = "3";
        host._state.setEntities({ ...host._entities, rows: [...host._entities.rows] });
        return one;
      });
      await load();
      await page.evaluate((one) => {
        const host = document.querySelector("storage-manager-panel");
        return host._loadInfluxList().then(() => host._openDetail(one));
      }, id);
      if (words) await panel.locator(".keep-edit.in-sheet").getByText("Set by the archive.").waitFor();
      const box = panel.locator(".ds-box", { hasText: "InfluxDB" }).last();
      await box.locator(".influx-one").nth(1).waitFor();
      assert.equal(await box.locator("select").count(), 0, "its time is the archive's");
      await box.locator(".graf-entity").waitFor();
      await look("sheet", ".sheet");
      const switches = await calls("influx_switch");
      await box.locator(".influx-one").first().getByRole("switch").click();
      await dialog.waitFor();
      assert.equal((await calls("influx_switch")).length, switches.length, "asked first");
      await dialog.locator(".btn.primary, .btn.danger").first().click();
      await until(async () => (await calls("influx_switch")).at(-1), { names: [id], on: false }, "off");
      await page.evaluate(() => (document.querySelector("storage-manager-panel")._detail = undefined));

      // a shorter time or a loaded setting: what goes at night is said in their previews, and needs the tick
      await page.evaluate(() => {
        const host = document.querySelector("storage-manager-panel");
        const archived = { entities: 1, bytes: 5e6, names: ["sensor.power"] };
        host._showCopy({}, null, { source: {}, changes: [{ key: "retention", n: 1, names: ["sensor.power"] }], left_out: [], entities: 0, entity_ids: [], events: [], safety: null, archived, token: "x" });
      });
      await dialog.locator(".copy-part.gone").waitFor();
      if (words) assert.match(await dialog.textContent(), /at night the values are compared with InfluxDB/);
      assert.equal(await dialog.locator(".copy-yes input").isChecked(), false);
      await look("later", ".dialog");
      await page.keyboard.press("Escape");

      // among what is set, the archive is one line that leads there
      await tab(page, panel, "rules");
      await panel.locator("#sec-keep .keep-kinds .chip").first().click();
      const line = panel.locator("#sec-keep .keep-row", { hasText: words ? "Archive history" : "" }).first();
      await line.waitFor();
      if (words) assert.match(await line.textContent(), /1 entit.*3 days/s);
      await look("set", "#sec-keep");

      // the time of the archive is a rule; less of it takes the only copy
      await page.evaluate(() => document.querySelector("storage-manager-panel")._goTo("influx-keep"));
      const keep = panel.locator("#sec-influx-keep");
      await keep.locator(".arch-keep").selectOption("365");
      await keep.locator(".btn.primary").click();
      await dialog.locator(".copy-part.gone").waitFor();
      if (words) assert.match((await dialog.textContent()).replace(/\s+/g, " "), /Keep the archive only 1 year\?.*This is the only copy/);
      await look("shorter", ".dialog");
      await dialog.locator(".copy-yes input").check();
      await dialog.locator(".btn.danger").click();
      await until(async () => (await calls("influx_keep")).at(-1).archive, 365, "the time of the archive");
      await unfold(page, "influx-archive");

      // a server that deletes by itself is no archive
      await page.evaluate(() => {
        window.__archiveState = "keeps";
        window.__influx.server.keeps = 30 * 86400;
        for (const r of Object.values(window.__archive)) Object.assign(r, { on: false, short: false });
      });
      await load({}, { on: 0, short: 0, last: null });
      await section.locator("details.hand-step").waitFor();
      await section.locator("details.hand-step > summary").click();
      assert.equal(await section.locator(".influx-pick").count(), 0);
      await look("server");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("InfluxDB: a setup from configuration.yaml is read and explained", async () => {
    const { page, panel, errors, close } = await open("en", "phone", "&theme=light");
    try {
      await tab(page, panel, "database");
      await page.addScriptTag({ content: AXE });
      const section = panel.locator("#sec-influx");
      const show = (yaml, more = {}) => page.evaluate(({ yaml, more }) => {
        const s = window.__influx || {};
        window.__influx = {
          restart: false, apps: [], ...s, connected: true, sending: true, yaml,
          server: { url: "http://192.0.2.10:8086", database: "homeassistant", version: "1.13.2", keeps: null, error: null },
          choice: { ...s.choice, own_filter: true }, ...more,
        };
        const host = document.querySelector("storage-manager-panel");
        return host._loadInflux().then(() => host._openLongterm());
      }, { yaml, more });
      const yaml = {
        readable: true, connection: "taken_over", total: 812, sent: 412, gone: ["sensor.sold_last_year"],
        filter: {
          include: { domains: ["sensor", "climate"], entity_globs: [], entities: ["sensor.sold_last_year"] },
          exclude: { domains: [], entity_globs: ["sensor.*_max"], entities: ["sensor.a", "sensor.b"] },
        },
        table: "one", table_name: "ha", table_else: null, precision: "ms", exceptions: 1, tags: 2, ignored_attributes: 0, retries: 3,
      };
      await show(yaml);
      await section.getByText("What goes to InfluxDB").waitFor();
      const text = (await section.textContent()).replace(/\s+/g, " ");
      assert.match(text, /Connected ?InfluxDB 1\.13\.2/);
      assert.match(text, /Included ?sensor, climate, 1 single one.*Left out ?sensor\.\*_max, 2 single ones.*homeassistant, kept for good/);
      const setup = section.locator("#sec-influx-setup");
      const line = async () => (await setup.locator(".fold-toggle .txt").textContent()).replace(/\s+/g, " ").trim();
      const isOpen = async () => (await setup.locator(".fold-toggle").getAttribute("aria-expanded")) === "true";
      assert.equal(await line(), "Your setup sensor, climate, 1 single one · 2 notes");
      assert.equal(await isOpen(), true, "something is wrong: open by itself");
      assert.doesNotMatch(text, /All entities named one by one still exist/);
      assert.match(text, /1 entity named there no longer exists: sensor\.sold_last_year.*already taken over the address/);
      assert.match(text, /in one table: ha\..*Precision of the time: ms.*Exceptions.*: 1.*Extra tags.*: 2.*tries again 3 times/);
      assert.doesNotMatch(text, /not sent along/);
      await section.locator("#sec-influx-setup .fold-toggle").scrollIntoViewIfNeeded();
      const found = await page.evaluate(async () => {
        const root = document.querySelector("storage-manager-panel").renderRoot;
        const result = await window.axe.run(root.querySelector("#sec-influx"), { resultTypes: ["violations"], rules: { "target-size": { enabled: true } } });
        return result.violations.map((v) => `${v.id}: ${v.nodes[0].html.slice(0, 120)}`);
      });
      assert.deepEqual(found, []);
      await noOverflow(page, "a setup from YAML");
      await section.scrollIntoViewIfNeeded();
      if (process.env.SHOTS) await section.screenshot({ path: `${process.env.SHOTS}/yaml.png` });

      // all well: one folded line, a long filter in short; what the user opened or closed stays that way
      const many = { domains: ["sensor", "climate", "light", "switch"], entity_globs: ["person.*"], entities: ["sensor.a"] };
      await show({ ...yaml, gone: [], filter: { ...yaml.filter, include: many } });
      await section.getByText("sensor, climate, light, +2, 1 single one · 1 note").waitFor();
      assert.equal(await isOpen(), false);
      await setup.locator(".fold-toggle").click();
      await section.getByText("All entities named one by one still exist.").waitFor();
      await setup.locator(".fold-toggle").click();
      // notes open it once more; closed with them, it stays closed
      await show(yaml);
      await section.getByText("· 2 notes").waitFor();
      assert.equal(await isOpen(), true, "something new to look at");
      await setup.locator(".fold-toggle").click();
      await show(yaml);
      assert.equal(await isOpen(), false, "closed by the user");
      await setup.locator(".fold-toggle").click();

      // only left out; another address in the file; no filter Home Assistant takes; a file nobody can read
      await show({ ...yaml, connection: "other", gone: [], filter: { ...yaml.filter, include: { domains: [], entity_globs: [], entities: [] } }, table: "unit", table_else: "rest", retries: 0 }, { sending: false });
      await section.getByText("names another address or database").waitFor();
      assert.match(await section.textContent(), /sends nothing to InfluxDB at the moment.*everything else.*no unit is under rest.*adds the values of that time afterwards/s);
      await show({ ...yaml, connection: null, gone: [], filter: null, sent: null });
      await section.getByText("The filter in the YAML has a mistake").waitFor();
      await show({ readable: false });
      await section.getByText("could not be read").waitFor();
      assert.doesNotMatch(await section.textContent(), /Read from your configuration/);

      // lines without an address: which one is missing, not an offer to set it up
      await show({ ...yaml, connection: "no_address" }, { connected: false, sending: null, server: null });
      await section.getByText("names no address for InfluxDB").waitFor();
      assert.match(await section.textContent(), /Not connected.*host:/s);
      assert.equal(await section.locator(".influx-setup").count(), 0);
      const bare = await page.evaluate(async () => {
        const root = document.querySelector("storage-manager-panel").renderRoot;
        const result = await window.axe.run(root.querySelector("#sec-influx"), { resultTypes: ["violations"], rules: { "target-size": { enabled: true } } });
        return result.violations.map((v) => v.id);
      });
      assert.deepEqual(bare, []);
      await noOverflow(page, "no address");
      if (process.env.SHOTS) await section.screenshot({ path: `${process.env.SHOTS}/no-address.png` });
      await show({ readable: false });

      // the copy is off and folded; it opens by itself while it runs
      await section.locator("#sec-influx-copy .fold-toggle").click();
      await section.locator(".influx-start").click();
      await section.locator(".influx-flow.running").waitFor();
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("InfluxDB: how long it keeps values, for all and for one entity", async () => {
    const { page, panel, errors, close } = await open("en", "phone", "&theme=light");
    try {
      const calls = () => page.evaluate(() => window.__calls.filter((c) => c.type.endsWith("influx_keep")).map(({ type, request_id, ...c }) => c));
      const host = (fn, arg) => page.evaluate(`(${fn})(document.querySelector("storage-manager-panel"), ${JSON.stringify(arg ?? null)})`);
      await tab(page, panel, "rules");
      await page.addScriptTag({ content: AXE });
      const look = async (selector, what) => {
        const found = await page.evaluate(async (sel) => {
          const root = document.querySelector("storage-manager-panel").renderRoot;
          const result = await window.axe.run(root.querySelector(sel), { resultTypes: ["violations"], rules: { "target-size": { enabled: true } } });
          return result.violations.map((v) => `${v.id}: ${v.nodes[0].html.slice(0, 120)}`);
        }, selector);
        assert.deepEqual(found, [], `axe on ${what}`);
        await noOverflow(page, what);
      };
      const section = panel.locator("#sec-influx-keep");
      assert.equal(await section.count(), 0, "nothing without a connection");
      const show = (change) => host(`async (h, c) => {
        if (!window.__influx?.connected) await h._ws("influx_connect", { url: "http://192.0.2.10:8086", database: "ha", copy: false });
        Object.assign(window.__influx.keep, c);
        h._setFold("influx-keep", true);
        await h._loadInflux();
        await h.updateComplete;
      }`, change);
      await show({});
      await section.waitFor();
      assert.match(await panel.locator(".ladder").textContent(), /In InfluxDB\s*Forever/);
      assert.equal(await section.getByRole("button", { name: "Preview" }).count(), 0, "nothing changed yet");

      // a shorter time asks first; what can be undone needs no tick
      await section.locator("select").selectOption("365");
      const dialog = panel.locator(".dialog");
      // while it counts, the button stays where it is, so that the keyboard does too
      await host(`(h) => { const ws = h._ws.bind(h); h._ws = async (type, data) => { if (data?.dry_run) await new Promise((r) => (window.__counted = r)); return ws(type, data); }; h.__ws = ws; }`);
      await section.getByRole("button", { name: "Preview" }).click();
      await section.getByText("Counting the values …").waitFor();
      assert.equal(await section.getByRole("button", { name: "Preview" }).getAttribute("aria-disabled"), "true");
      assert.equal(await host("(h) => h.renderRoot.activeElement?.textContent.trim()"), "Preview");
      await section.getByRole("button", { name: "Preview" }).click({ force: true });
      await host("(h) => { h._ws = h.__ws; window.__counted(); }");
      await dialog.getByText("Keep only 1 year in InfluxDB?").waitFor();
      assert.match((await dialog.textContent()).replace(/\s+/g, " "), /3\.5 GB ?Undo for 14 days.*408 ?entities affected.*Today ?5\.4 GB ?After ?about 1\.9 GB.*Home Assistant keeps the hourly values.*Nothing of it stays in InfluxDB.*every night what gets older, without Undo/);
      await look(".dialog", "the question");
      assert.deepEqual(await calls(), [{ default: 365, dry_run: true }]);
      await dialog.getByRole("button", { name: "Shorten now" }).click();
      await section.getByText("Values deleted: 5,120,000. Undo is under Activity.").waitFor();
      assert.deepEqual((await calls())[1], { default: 365, final: false });
      assert.match(await panel.locator(".ladder").textContent(), /In InfluxDB\s*1 year/);
      await look("#sec-influx-keep", "the times");

      // what cannot come back needs the tick, and says why
      await page.evaluate(() => (window.__influxGoes = { no_undo: "too_many", bytes: null, uncovered: 12, uncovered_names: ["sensor.x"] }));
      await section.locator("select").selectOption("30");
      await section.getByRole("button", { name: "Preview" }).click();
      const go = dialog.getByRole("button", { name: "Shorten now" });
      assert.ok(await go.isDisabled());
      assert.match((await dialog.textContent()).replace(/\s+/g, " "), /5,120,000 ?values, gone for good.*cannot save that many values first.*nothing is left of this time ?12/);
      await look(".dialog", "the question without a way back");
      await dialog.getByRole("checkbox").check();
      await go.click();
      await section.getByText("Values deleted: 5,120,000", { exact: true }).waitFor();
      assert.deepEqual((await calls()).at(-1), { default: 30, final: true });

      // the way back ends after 14 days, and the line no longer points to it
      await show({ last: { at: Date.now() / 1000 - 15 * 86400, points: 5, error: null, undo: true } });
      await section.getByText("Values deleted: 5", { exact: true }).waitFor();

      // longer: nothing to look at first, unless an exception still deletes
      await page.evaluate(() => (window.__influxGoes = { points: 0, shorter: true, names: [], entities: 0 }));
      await section.locator("select").selectOption("");
      await section.getByRole("button", { name: "Save" }).click();
      await dialog.getByText("Delete in InfluxDB by these times?").waitFor();
      await dialog.getByRole("button", { name: "Cancel" }).click();
      await section.locator("select").selectOption("30");

      // one entity: folded, a time of its own opens it; a longer one asks nothing
      await page.evaluate(() => (window.__influxGoes = { points: 0, shorter: false }));
      const id = await host("(h) => h._entities.rows[0].entity_id");
      await host("(h, id) => h._openDetail(id)", id);
      const own = panel.locator("#detail-influx");
      await own.getByText("In InfluxDB: 30 days, the default").click();
      await own.locator("select").selectOption("0");
      await own.getByText("In InfluxDB: Forever, its own time").waitFor();
      assert.deepEqual((await calls()).at(-1), { own: { [id]: 0 }, final: false });
      assert.equal(await dialog.count(), 0);
      assert.equal(await own.locator("select").inputValue(), "0");

      // nothing that old yet: the nights delete from now on, so it asks; cancelled, the old time shows
      await page.evaluate(() => (window.__influxGoes = { points: 0, shorter: true, names: [], entities: 0, foreign: ["W (site)"] }));
      await own.locator("select").selectOption("90");
      await dialog.getByText("Nothing is deleted today.", { exact: true }).waitFor();
      await dialog.getByRole("button", { name: "Cancel" }).click();
      await page.evaluate(() => (window.__influxGoes = { points: 0, shorter: true, names: [], entities: 0 }));
      await own.locator("select").selectOption("90");
      await dialog.getByText("Nothing is deleted today: there are no values that old yet.").waitFor();
      assert.equal(await dialog.locator(".copy-tile").count(), 0);
      await dialog.getByRole("button", { name: "Cancel" }).click();
      assert.equal(await own.locator("select").inputValue(), "0");
      // a run cut short goes along: it says that it is about more than this entity
      await page.evaluate(() => (window.__influxGoes = { all: true, foreign: ["W_1h"], copied: true }));
      await own.locator("select").selectOption("90");
      await dialog.getByText("Delete in InfluxDB by these times?").waitFor();
      assert.match((await dialog.textContent()).replace(/\s+/g, " "), /Default for all entities ?30 days.*Exceptions: 1.*: 90 days.*408 ?entities affected.*Long-term statistics cover this time, in InfluxDB too.*not clearly from this Home Assistant ?1 ?W_1h/);
      await look(".dialog", "the question about all");
      await dialog.getByRole("button", { name: "Cancel" }).click();

      // paused: a single time would confirm all of them, so the way leads to the rules
      await show({ paused: true });
      assert.ok(await own.locator("select").isDisabled());
      await look("#detail-influx", "the sheet while paused");
      await own.getByRole("button", { name: "To the rules" }).click();
      await own.waitFor({ state: "detached" });
      await show({ paused: false });
      // from the list the sheet opens at this place
      await section.getByText("Exceptions: 1", { exact: true }).click();
      await section.locator(".list-row button").click();
      await until(() => host(`(h) => h.renderRoot.querySelector("sm-detail-sheet")?.renderRoot.activeElement?.id || document.querySelector("storage-manager-panel").renderRoot.activeElement?.id`), "detail-influx", "the keyboard goes along");
      await host("(h) => { h._detail = undefined; }");
      await section.getByText("Exceptions: 1", { exact: true }).click();
      await section.getByText("Exceptions: 1", { exact: true }).click();

      // at work, cut short, another database, and a server that cannot delete
      await show({ running: "saving", last: null });
      await section.getByText(/being saved, then deleted/).waitFor();
      assert.ok(await section.locator("select").isDisabled());
      await show({ running: null, open: true, last: { error: "unreachable" } });
      await section.getByText(/does not answer.*It goes on at night/).waitFor();
      await show({ open: false, last: null, paused: true });
      await section.getByText(/Nothing is deleted here until you confirm the times/).waitFor();
      await page.evaluate(() => (window.__influxGoes = {}));
      await section.getByRole("button", { name: "Preview" }).click();
      await dialog.getByText("Delete in InfluxDB by these times?").waitFor();
      await dialog.getByRole("button", { name: "Cancel" }).click();
      assert.match(await panel.locator(".ladder").textContent(), /In InfluxDB\s*30 days, paused/);

      // away: the times are shown, nothing can be chosen
      const fails = (error) => host("async (h, e) => { window.__influx.server.error = e; await h._loadInflux(); await h.updateComplete; }", error);
      await show({ paused: true, away: true });
      await fails("unreachable");
      await section.getByText(/You can confirm or change the times once/).waitFor();
      assert.doesNotMatch(await section.textContent(), /still apply/);
      await fails("denied");
      await section.getByText(/InfluxDB refuses/).waitFor();
      await show({ paused: false });
      await fails("unreachable");
      await section.getByText(/These times still apply/).waitFor();
      assert.equal(await section.locator("select, button.primary").count(), 0);
      await look("#sec-influx-keep", "while InfluxDB is away");
      await fails(null);
      await show({ away: false });

      // a longer time is saved at once: the keyboard stays in the section
      await page.evaluate(() => (window.__influxGoes = { points: 0, shorter: false }));
      await section.locator("select").selectOption("90");
      await section.getByRole("button", { name: "Save" }).press("Enter");
      await until(() => host("(h) => h.renderRoot.activeElement?.localName"), "select", "the focus after Save");
      await section.locator("select").selectOption("30");
      await section.getByRole("button", { name: "Preview" }).click();
      await until(() => host("() => window.__influx.keep.default"), 30, "back to 30 days");

      // InfluxDB itself deletes earlier: that is what applies
      await host("async (h) => { window.__influx.server.keeps = 7 * 86400; window.__influx.keep.paused = false; await h._loadInflux(); }");
      await until(async () => /In InfluxDB\s*7 days/.test(await panel.locator(".ladder").textContent()), true, "the shorter of the two");
      await host("async (h) => { window.__influx.server.keeps = null; await h._loadInflux(); }");

      // the activity says which time, how much went, and that it is gone
      const said = (action, details) => host(`(h, x) => { const p = h._historyParts(x); return [p.title, p.what, h._goneNote(x, [])]; }`, { action, details, time: new Date().toISOString() });
      assert.deepEqual(await said("influx_keep", { days: 365, points: 5120000 }), ["Retention in InfluxDB changed", "1 year · 5,120,000 values deleted", "for good"]);
      assert.deepEqual(await said("influx_keep", { own: { "sensor.gone_long_ago": null }, points: 1, undo: { id: "x" } }), ["Retention in InfluxDB changed", "sensor.gone_long_ago: like the default · 1 value deleted", ""]);
      assert.deepEqual(await said("influx_keep", { days: 365, points: 5, failed: "left" }), ["Deleting in InfluxDB not completed", "1 year", ""]);
      assert.equal((await said("influx_keep_run", { count: 1234 }))[2], "for good");
      assert.equal(await host(`(h) => h._historyStopped({ details: { failed: "x" } })`), "stopped by an error");
      assert.deepEqual((await said("influx_filled", { count: 1234 })).slice(0, 2), ["Missing values added to InfluxDB", "1,234"]);
      assert.equal((await said("rename_leftover", { to: "sensor.b", influx: 7 }))[1], "sensor.b keeps its values there");

      // version 2 with api_version 1 does not say how long it keeps values: nothing promises "forever"
      const server = (change) => page.evaluate((c) => Object.assign(window.__influx.server, c), change);
      await server({ keeps: null, keeps_known: false });
      await show({ default: null, own: {} });
      await section.getByText("InfluxDB does not say whether it deletes old values itself. With InfluxDB 2 this takes api_version: 2").waitFor();
      assert.match(await section.textContent(), /as set on the server/);
      assert.doesNotMatch(await section.textContent(), /forever/i);
      const ladder = panel.locator(".ladder-row", { hasText: "In InfluxDB" });
      assert.match(await ladder.textContent(), /as set on the server/);
      assert.equal(await ladder.locator(".fill").count(), 0, "no bar for a time nobody knows");
      await look("#sec-influx-keep", "the time is unknown");
      if (process.env.SHOTS) await section.screenshot({ path: `${process.env.SHOTS}/unknown.png` });
      await tab(page, panel, "database");
      await page.evaluate(() => window.__longterm());
      const facts = panel.locator("#sec-influx");
      await facts.locator(".influx-kept", { hasText: "Kept: as set on the server" }).waitFor();
      assert.match(await facts.locator("#sec-influx-setup .influx-facts").textContent(), /, as set on the server/);
      assert.doesNotMatch(await facts.textContent(), /kept for good/);
      await tab(page, panel, "rules");
      await server({ keeps_known: true });
      await show({ default: 30 });

      // the InfluxDB section leads here, or says that single values stay
      await tab(page, panel, "database");
      await page.evaluate(() => window.__longterm());
      await panel.locator(".influx-kept", { hasText: "Kept: 30 days" }).click();
      await section.waitFor();
      await show({ possible: false });
      await section.waitFor({ state: "detached" });
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("InfluxDB: how it is doing, send less", async () => {
    const { page, panel, errors, close } = await open("en", "phone", "&theme=light");
    try {
      const calls = (type) => page.evaluate((x) => window.__calls.filter((c) => c.type.endsWith(x)), type);
      await tab(page, panel, "database");
      await page.addScriptTag({ content: AXE });
      const section = panel.locator("#sec-influx");
      const text = async () => (await section.textContent()).replace(/\s+/g, " ");
      const show = (change = {}) => page.evaluate(async (c) => {
        const host = document.querySelector("storage-manager-panel");
        if (!window.__influx?.connected) await host._ws("influx_connect", { url: "http://192.0.2.10:8086", database: "ha", copy: false });
        const s = window.__influx;
        window.__influx = { ...s, ...c, sparse: { ...s.sparse, ...c.sparse }, server: { ...s.server, ...c.server } };
        await window.__longterm();
        await host._loadInflux();
      }, change);
      const look = async (what) => {
        const found = await page.evaluate(async () => {
          const root = document.querySelector("storage-manager-panel").renderRoot;
          const result = await window.axe.run(root.querySelector("#sec-influx"), { resultTypes: ["violations"], rules: { "target-size": { enabled: true } } });
          return result.violations.map((v) => `${v.id}: ${v.nodes[0].html.slice(0, 120)}`);
        });
        assert.deepEqual(found, [], `axe on ${what}`);
        await noOverflow(page, what);
        if (process.env.SHOTS) await section.screenshot({ path: `${process.env.SHOTS}/${what.replaceAll(" ", "-")}.png` });
      };
      const width = (cls) => section.locator(`.influx-bars i.${cls}`).evaluate((el) => parseFloat(el.style.width));

      // the state, the size, and what sending less would bring
      await show();
      await section.getByText("InfluxDB 1.13.2").waitFor();
      assert.match(await text(), /Connected.*5\.4 GB ?used in InfluxDB ?\+1\.9 GB ?added per year/);
      assert.match(await text(), /Today ?1\.9 GB a year ?After ?about 720 MB/);
      assert.equal(await width("less"), 37);
      assert.match(await text(), /no longer finds new values/);

      await look("how it starts");

      // on: first being measured, then measured
      await section.getByRole("switch", { name: "Send less" }).click();
      await section.getByText(/What it saves is being measured and shown here from/).waitFor();
      assert.equal((await calls("influx_sparse"))[0].on, true);
      await show({ sparse: { now: (0.6 * 1024 ** 3) / 365 } });
      await section.getByText("Measured over a week: 68% less than before.").waitFor();
      assert.match(await text(), /Before ?5\.33 MB a day ?Now ?1\.68 MB a day/);
      await show({ sparse: { before: null } });
      await section.getByText("Measured over a week.", { exact: true }).waitFor();
      await show({ sparse: { before: 5e6 } });

      // away, coming back, made up for
      const now = Date.now() / 1000;
      await show({ away_since: now - 600, server: { error: "unreachable" } });
      await section.getByText(/Not reachable since/).waitFor();
      assert.match(await text(), /is added by itself afterwards/);
      assert.doesNotMatch(await text(), /does not answer at this address/);
      assert.deepEqual(await page.evaluate(() => document.querySelector("storage-manager-panel")._longtermBad()), ["InfluxDB"]);
      await look("away");
      const asked = (await calls("influx_status")).length;
      await section.locator(".influx-again").click();
      await until(async () => (await calls("influx_status")).length > asked, true, "asked again");
      await show({ away_since: null, filling: true, server: { error: null } });
      await section.getByText("Adding the missing values").waitFor();
      await show({ filling: false, filled: { from: now - 3000, to: now - 600, points: 1234 } });
      await section.getByText(/Gap filled: .* to .*Values added: 1,234/).waitFor();
      await look("a week later");
      await show({ filled: { from: now - 30 * 86400, to: now - 29 * 86400, points: 5 }, size: { bytes: 5e9, at: now - 5 * 86400, per_day: null } });
      assert.doesNotMatch(await text(), /Gap filled/);
      assert.match(await text(), /used, as of .*growth per year, known from/);

      // nothing measured: the share alone; no folder to write to: why, and the lines
      await show({ size: null, sparse: { on: false, before: null, state: "packages" } });
      assert.match(await text(), /Today ?100% ?After ?about 37%/);
      assert.match(await text(), /there is no packages folder.*precision: ms/);
      assert.ok(await section.getByRole("switch", { name: "Send less" }).isDisabled());
      await show({ sparse: { expected: null } });
      assert.equal(await section.locator(".influx-bars").count(), 0);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("InfluxDB: what each version asks for, and both at addresses of their own", async () => {
    const { page, panel, errors, close } = await open("de", "desktop", "&theme=dark");
    try {
      await tab(page, panel, "database");
      await page.addScriptTag({ content: AXE });
      const load = (influx, grafana = {}) =>
        page.evaluate(async ([i, g]) => {
          const host = document.querySelector("storage-manager-panel");
          Object.assign(window.__influx, i);
          Object.assign(window.__grafana, g);
          await host._loadInflux();
          await host._loadGrafana();
        }, [influx, grafana]);
      await panel.locator("#to-longterm").waitFor();
      // an app Storage Manager cannot sign in to by itself, and which does not run
      await load({ apps: [{ slug: "x_influxdbv2", name: "InfluxDB v2", started: false, alone: false, url: "http://x-influxdbv2:8086" }] });
      await page.evaluate(() => window.__longterm());
      const section = panel.locator("#sec-influx");
      await section.getByRole("button", { name: "App öffnen" }).waitFor();
      const main = section.locator(".setup-main");
      const step = async (found) => {
        await page.evaluate((f) => (window.__influxFound = f), found);
        await main.click();
        await section.locator(".setup-sign").waitFor();
        return section.locator(".setup-sign").textContent();
      };
      const back = () => section.getByRole("button", { name: "Zurück", exact: true }).click();
      assert.match(await step({ version: "2.10.3", major: 2, needs: "new" }), /InfluxDB v2.*Noch nicht eingerichtet.*Mindestens 8 Zeichen/s);
      assert.equal((await page.evaluate(() => window.__calls.filter((c) => c.type.endsWith("influx_probe")).at(-1))).url, "http://x-influxdbv2:8086");
      await back();
      assert.match(await step({ version: "1.8.10", major: 1, needs: "nothing" }), /verlangt keine Anmeldung/);
      assert.equal(await section.locator("input[type=password]").count(), 0);
      await back();

      // no apps at all: InfluxDB is only an address, one beside Home Assistant is filled in
      await load({ apps: [], near: { url: "http://influxdb.local:8086", version: "3.12.4" } }, { found: { app: null, can_install: false, free: null, other: null } });
      assert.equal(await section.locator(".setup-part.influx input[name=url]").inputValue(), "http://influxdb.local:8086");
      assert.match(await section.textContent(), /Gefunden: 1.*influxdb\.local:8086.*InfluxDB 3\.12\.4/s);
      assert.equal(await section.locator(".setup-part.influx input[name=setup-influx]").count(), 0);
      assert.deepEqual(await section.locator(".setup-part.grafana input[name=setup-grafana]").evaluateAll((all) => all.map((el) => el.value)), ["none", "have"]);
      await section.locator(".setup-part.grafana input[value=have]").check();
      await section.locator(".setup-part.grafana input[name=url]").fill("http://192.0.2.20:3000");
      assert.deepEqual(await axe(page, "#sec-influx"), []);

      // who may do what is said before: version 3 has no access that only reads
      assert.match(await step({ version: "3.12.4", major: 3, needs: "token" }), /deutlich langsamer.*speichert dieses Token.*Grafana gefunden.*denselben Zugang/s);
      await back();
      assert.match(await step({ version: "2.10.3", major: 2, needs: "token" }), /Mit einem Token für alles/);
      await back();
      assert.match(await step({ version: "1.13.2", major: 1, needs: "password" }), /eigenen Zugang zu InfluxDB, der nur lesen darf/);
      const field = (kind, name) => section.locator(`.setup-part.${kind} input[name=${name}]`);
      await field("influx", "username").fill(" root ");
      await field("influx", "password").fill("pw");
      assert.ok(await main.isDisabled(), "Grafana's password is missing");
      await field("grafana", "password").fill("theirs");
      assert.deepEqual(await axe(page, "#sec-influx"), []);
      if (process.env.SHOTS) await section.screenshot({ path: `${process.env.SHOTS}/sign-in-dark.png` });
      // refused by Grafana: said there, not at InfluxDB
      await page.evaluate(() => (window.__influxFails = "grafana_denied"));
      await main.click();
      await section.locator(".setup-part.grafana .warn-text").waitFor();
      assert.equal(await section.locator(".setup-part.influx .warn-text").count(), 0);
      await page.evaluate(() => { window.__influxFails = null; window.__influxMade = { lines: "influxdb:\n  api_version: 2\n" }; });
      await main.click();
      await section.locator("pre", { hasText: "api_version: 2" }).waitFor();
      const sent = await page.evaluate(() => window.__calls.filter((c) => c.type.endsWith("influx_setup")).at(-1));
      assert.deepEqual([sent.url, sent.username, sent.password], ["http://influxdb.local:8086", "root", "pw"]);
      assert.deepEqual([sent.grafana.url, sent.grafana.username, sent.grafana.password], ["http://192.0.2.20:3000", "admin", "theirs"]);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  const rescueWait = (page) => page.evaluate(() => { window.__rescueWait = new Promise((done) => (window.__rescueDone = done)); });
  const rescueIs = (page, rescue) => page.evaluate((r) => {
    const host = document.querySelector("storage-manager-panel");
    host._rescueWaits = undefined;
    host._state.setOverview({ ...host._overview, rescue: r });
  }, rescue);

  test("old statistics come back: choose, read, look, bring back", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      await tab(page, panel, "cleanup");
      const toggle = panel.locator("#sec-files .fold-toggle");
      if ((await toggle.getAttribute("aria-expanded")) !== "true") await toggle.click();
      const button = panel.locator("#sec-files .list-row", { hasText: "Corrupt database copies" }).locator(".rescue-open");
      const dialog = panel.locator(".dialog");
      const calls = (type) => page.evaluate((x) => window.__calls.filter((c) => c.type.endsWith(x)), type);
      const press = (name) => dialog.getByRole("button", { name, exact: true }).click();
      await page.addScriptTag({ content: AXE });
      const axe = async (when) => assert.deepEqual(await page.evaluate(async () => {
        const box = document.querySelector("storage-manager-panel").renderRoot.querySelector(".dialog");
        const result = await window.axe.run(box, { resultTypes: ["violations"], rules: { "target-size": { enabled: true } } });
        return result.violations.map((v) => v.id);
      }), [], `axe: ${when}`);
      const shot = async (name) => process.env.SHOTS && dialog.screenshot({ path: `${process.env.SHOTS}/${name}.png` });

      assert.equal(await button.textContent(), "Bring statistics back");
      await button.click();
      await dialog.getByText("Bring back from where?").first().waitFor();
      const sources = dialog.locator("input[type=radio]");
      assert.equal(await sources.count(), 2);
      assert.match(await dialog.textContent(), /joins up/);
      assert.match(await dialog.textContent(), /before-the-move\.db[^]*days missing after it: 19/);
      assert.match(await dialog.textContent(), /up to 7\d\d MB/);
      for (const box of await dialog.locator("label.rescue-source").all()) assert.ok((await box.boundingBox()).height >= 44);
      for (const box of await sources.all()) assert.ok((await box.boundingBox()).width >= 24);
      await axe("where from");
      await shot("source");
      await sources.nth(1).check();
      await until(async () => /up to 2\d\d(\.\d)? MB/.test(await dialog.textContent()), true, "the room the other one needs");
      assert.equal((await calls("rescue_preview")).length, 0, "nothing is read before the button");
      await press("Read");
      await dialog.locator(".rescue-strip").waitFor();
      assert.equal((await calls("rescue_preview"))[0].name, "before-the-move.db");
      const text = await dialog.textContent();
      assert.match(text, /This comes back/);
      assert.match(text, /comes back: Jan 1, 2024/);
      assert.match(text, /Days that stay empty: 19/);
      assert.match(text, /512,345\s*Hourly values/);
      assert.match(text, /at most 57 hourly values/);
      assert.match(text, /keeps no statistics today: 3\.\s*sensor\.old_plug/);
      assert.match(text, /Older than what you keep, and therefore left out: 1\.\s*sensor\.meter_1/);
      const fold = (name) => dialog.locator("details", { hasText: name }).first();
      for (const [name, count] of [["On the Energy dashboard", 4], ["Converted to the unit", 2], ["Meters run on", 12], ["All that get", 61]]) {
        assert.ok((await fold(name).locator("summary").boundingBox()).height >= 43.5, name);
        assert.match(await fold(name).locator("summary").textContent(), new RegExp(`${count}\\s*$`));
        assert.equal(await fold(name).locator("li").count(), count, name);
      }
      await shot("result");
      await fold("Meters run on").locator("summary").click();
      await axe("what comes back");
      await press("Bring back");
      await panel.locator(".dialog", { hasText: "Old statistics are back" }).waitFor();
      assert.equal((await calls("rescue_statistics"))[0].scan, "0123456789abcdef");
      assert.match(await dialog.textContent(), /Days still missing: 19/);
      assert.ok(await dialog.getByRole("button", { name: "See the Energy dashboard" }).count());
      await axe("done");
      await shot("done");
      // the days still missing from another source, without looking for the way in
      await dialog.locator(".rescue-fill").click();
      await dialog.getByText("Bring back from where?").first().waitFor();
      await press("Read");
      await dialog.locator(".rescue-strip").waitFor();
      assert.doesNotMatch(await dialog.textContent(), /stay empty/, "this one joins up");
      await press("Bring back");
      await panel.locator(".dialog", { hasText: "Old statistics are back" }).waitFor();
      // from here straight to its Undo, which asks first
      await dialog.locator(".rescue-undo").click();
      await until(async () => (await calls("undo_preview")).at(-1)?.undo_id, "9-rescue", "the Undo asked for");
      await press("Cancel");

      // stopped half way: the rest can be read again
      await page.evaluate(() => (window.__rescued = { done: false, changed: 2 }));
      await rescueIs(page, { reading: null, read: null });
      await button.click();
      await press("Read");
      await dialog.locator(".rescue-strip").waitFor();
      await press("Bring back");
      await panel.locator(".dialog", { hasText: "Stopped before the end" }).waitFor();
      assert.match(await dialog.textContent(), /Changed since the preview and therefore left out: 2/);
      await press("Close");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("old statistics: an old entity gets a successor", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      const dialog = panel.locator(".dialog");
      const calls = (type) => page.evaluate((x) => window.__calls.filter((c) => c.type.endsWith(x)), type);
      const press = (name) => dialog.getByRole("button", { name, exact: true }).click();
      const shot = async (name) => process.env.SHOTS && dialog.screenshot({ path: `${process.env.SHOTS}/${name}.png` });
      await page.addScriptTag({ content: AXE });
      const axe = async (when) => assert.deepEqual(await page.evaluate(async () => {
        const box = document.querySelector("storage-manager-panel").renderRoot.querySelector(".dialog");
        const result = await window.axe.run(box, { resultTypes: ["violations"], rules: { "target-size": { enabled: true } } });
        return result.violations.map((v) => v.id);
      }), [], `axe: ${when}`);
      await page.evaluate(() => {
        const old = (statistic_id, more) => ({ statistic_id, unit: "kWh", meter: true, energy: false, hours: 9000, first: 1704067200, last: 1746700000,
          cost: null, target: null, brought: 0, ...more });
        window.__rescue = { left: {}, olds: [
          old("sensor.meter_old", { energy: true, cost: "sensor.meter_old_cost" }), old("sensor.meter_old_cost", { unit: "EUR" }),
          old("sensor.meter_2019", { first: 1549152000, last: 1704900000 }), old("sensor.meter_trial", { first: 1709251200, last: 1717200000 }),
          old("sensor.garden", { unit: "\u00b0C", meter: false }), old("sensor.sold", {}), old("sensor.plain", {}), old("sensor.seventh", {}), old("sensor.last_one", {})] };
        window.__successors = { "sensor.meter_old": [{ entity_id: "sensor.meter_new", name: "Electricity meter" }, { entity_id: "sensor.solar", name: "Solar yield" },
          ...Array.from({ length: 40 }, (_, i) => ({ entity_id: `sensor.plug_${i}`, name: `Plug ${i}` }))] };
        for (const id of ["sensor.meter_2019", "sensor.meter_trial", "sensor.sold"]) window.__successors[id] = window.__successors["sensor.meter_old"].slice(0, 2);
        const joins = { brought: 9000, until: 1746700000, next: "sensor.meter_new", next_start: 1746705600, empty_days: 0, both_days: 0, aged: false,
          then: 9.04, now: 11.2, unit_now: "kWh", far: false, role: null, role_now: null };
        window.__found = {
          "sensor.meter_old": joins,
          "sensor.meter_2019": { ...joins, until: 1704060000, next: "sensor.meter_old", both_days: 14, aged: true },
          "sensor.meter_trial": { ...joins, brought: 0, until: null, next: "sensor.meter_old", then: 310, far: true },
          "sensor.sold": { ...joins, empty_days: 40, next_start: 1750160000, role: "grid", role_now: "return" },
        };
      });
      await tab(page, panel, "database");
      const toggle = panel.locator("#sec-rescue .fold-toggle");
      if ((await toggle.getAttribute("aria-expanded")) !== "true") await toggle.click();
      await panel.locator("#sec-rescue .rescue-open").click();
      await press("Read");
      await dialog.locator(".rescue-strip").waitFor();
      assert.match(await dialog.textContent(), /Old entities without a successor: 9/);
      await axe("old entities in the result");
      await shot("olds-1-result");
      await dialog.locator(".rescue-olds-open").click();

      // the Energy dashboard's first, the others fold; nothing is chosen by itself
      const rows = dialog.locator(".rescue-olds > li");
      assert.equal(await rows.count(), 5);
      assert.match(await rows.first().textContent(), /sensor\.meter_old.*kWh, .*On the Energy dashboard/s);
      assert.equal(await dialog.locator(".rescue-to").count(), 0);
      await dialog.locator("summary", { hasText: "More" }).click();
      await until(() => rows.count(), 9, "the others");
      await dialog.locator("input[type=search]").fill("LAST");
      await until(() => rows.count(), 1, "found by name");
      await dialog.locator("input[type=search]").fill("nothing like it");
      await until(async () => /Nothing found/.test(await dialog.textContent()), true, "nothing found");
      await dialog.locator("input[type=search]").fill("");

      const choose = async (old, name) => {
        await dialog.getByRole("button", { name: new RegExp(`: ${old}$`) }).click();
        await dialog.getByRole("radio", { name }).waitFor();
        if (old === "sensor.meter_old" && name === "Electricity meter") {
          assert.ok(await dialog.getByRole("radio", { name: "No successor" }).isChecked(), "nothing is chosen beforehand");
          assert.equal(await dialog.locator("input[type=radio]").count(), 31);
          assert.match(await dialog.textContent(), /Not shown: 12/);
          for (const box of await dialog.locator(".rescue-pick label").all()) assert.ok((await box.boundingBox()).height >= 44);
          await axe("who goes on");
          await shot("olds-3-pick");
          await dialog.locator("input[type=search]").fill("meter_new");
          await until(() => dialog.locator("input[type=radio]").count(), 1, "one found");
        }
        await dialog.getByRole("radio", { name }).check();
        await press("Choose");
        await dialog.locator(".rescue-olds").waitFor();
      };
      await choose("sensor.meter_old", "Electricity meter");
      const first = await rows.first().textContent();
      assert.match(first, /Joins up with its own values from May 8, 2025/);
      assert.match(first, /Then 9 kWh a day, now 11/);
      assert.match(first, /statistic of their own: sensor\.meter_old_cost/);
      await choose("sensor.meter_2019", "Electricity meter");
      await choose("sensor.meter_trial", "Electricity meter");
      await dialog.locator("input[type=search]").fill("sold");
      await choose("sensor.sold", "Solar yield");
      assert.deepEqual((await calls("rescue_assign")).at(-1).successors, {
        "sensor.meter_old": "sensor.meter_new", "sensor.meter_2019": "sensor.meter_new", "sensor.meter_trial": "sensor.meter_new", "sensor.sold": "sensor.solar" });
      const row = async (name) => (await rows.filter({ hasText: name }).first().textContent()).replace(/\s+/g, " ");
      assert.match(await row("sensor.meter_2019"), /Joins up with sensor\.meter_old.*Days on which both ran: 14.*older than you keep stays out/);
      assert.match(await row("sensor.meter_trial"), /Lies entirely within the time of sensor\.meter_old.*Then 310 kWh a day, now 11\. Really the same device/);
      // it is beyond the first five, and stays in sight with its choice
      assert.match(await row("sensor.sold"), /stay empty: 40.*Then grid consumption, now return to grid/);
      await axe("what was chosen");
      await shot("olds-2-chosen");

      await press("Continue to the preview");
      await dialog.getByText("This comes back").waitFor();
      assert.match(await dialog.textContent(), /524,177[^]*without a successor: 5/);
      const from = dialog.locator("details", { hasText: "From old entities" }).first();
      assert.match(await from.locator("summary").textContent(), /3\s*$/);
      await from.locator("summary").click();
      assert.match(await from.textContent(), /from sensor\.meter_old, Jan 1, 2024 – May 8, 2025/);
      // the days that stay empty are said in the last look before writing too
      assert.match(await from.textContent(), /from sensor\.sold[^]*Days that stay empty: 40/);
      await shot("olds-4-after");

      // Back takes back what was chosen since this step was opened
      await from.getByRole("button", { name: "Change" }).click();
      await dialog.getByRole("button", { name: "Change: sensor.sold" }).click();
      await dialog.getByRole("radio", { name: "No successor" }).check();
      await press("Choose");
      await until(async () => (await calls("rescue_assign")).at(-1).successors["sensor.sold"] === undefined, true, "one less");
      await dialog.locator(".rescue-olds").waitFor();
      await press("Back");
      await dialog.getByText("This comes back").waitFor();
      assert.equal((await calls("rescue_assign")).at(-1).successors["sensor.sold"], "sensor.solar");
      const asked = (await calls("rescue_assign")).length;
      await dialog.locator(".rescue-olds-open").click();
      await press("Back");
      await dialog.getByText("This comes back").waitFor();
      assert.equal((await calls("rescue_assign")).length, asked, "nothing changed, nothing asked");

      await press("Bring back");
      await panel.locator(".dialog", { hasText: "Old statistics are back" }).waitFor();
      assert.equal((await calls("rescue_statistics")).at(-1).scan, "fedcba9876543210");
      await dialog.locator("summary", { hasText: "From old entities" }).click();
      assert.match(await dialog.textContent(), /from sensor\.meter_2019/);
      assert.equal(await dialog.getByRole("button", { name: "Change" }).count(), 0);
      await axe("done");
      await shot("olds-5-done");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("old statistics: only old entities, none that fits, and a result that is gone", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      const dialog = panel.locator(".dialog");
      const press = (name) => dialog.getByRole("button", { name, exact: true }).click();
      await page.evaluate(() => {
        const old = { statistic_id: "sensor.gas_total", unit: "m³", meter: true, energy: false, hours: 9000, first: 1704067200, last: 1746700000, cost: null, target: null, brought: 0 };
        window.__rescue = { none: true, hours: 0, items: [], timeline: [], left: {}, olds: [old, { ...old, statistic_id: "sensor.gas_old" }] };
        window.__successors = { "sensor.gas_old": [{ entity_id: "sensor.gas", name: "Gas" }] };
        window.__found = { "sensor.gas_old": { brought: 0, aged: true, next: "sensor.gas" } };
      });
      await tab(page, panel, "database");
      const toggle = panel.locator("#sec-rescue .fold-toggle");
      if ((await toggle.getAttribute("aria-expanded")) !== "true") await toggle.click();
      await panel.locator("#sec-rescue .rescue-open").click();
      await press("Read");
      await dialog.getByText("Nothing comes back by itself").waitFor();
      assert.match(await dialog.textContent(), /Only values of old entities/);
      await press("Choose successor");
      await dialog.getByRole("button", { name: "Choose successor: sensor.gas_total" }).click();
      await dialog.getByText("No entity of today with a matching unit (m³)").waitFor();
      assert.match(await dialog.textContent(), /appears after its first full hour/);
      await press("Back");
      await dialog.getByRole("button", { name: "Choose successor: sensor.gas_old" }).click();
      await dialog.getByRole("radio", { name: "Gas" }).check();
      await press("Choose");
      await dialog.getByText("Older than what you keep. Nothing comes back here.").waitFor();
      // what was read was thrown away meanwhile
      await page.evaluate(() => (window.__assignFails = true));
      await dialog.getByRole("button", { name: "Change: sensor.gas_old" }).click();
      await dialog.getByRole("radio", { name: "No successor" }).check();
      await press("Choose");
      await panel.locator(".toast", { hasText: "no longer valid" }).waitFor();
      assert.equal(await dialog.count(), 0);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("the Undo dialog names what is undone", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      const dialog = panel.locator(".dialog");
      const ask = async (patch) => {
        await page.evaluate((x) => {
          Object.assign(window.__fixtures.undo_preview, { corrected: null, rescued: null, moved: null }, x);
          return document.querySelector("storage-manager-panel")._previewUndo("1-x");
        }, patch);
        const button = await dialog.locator(".actions .primary").textContent();
        return [(await dialog.getByRole("heading").first().textContent()).trim(), button.trim()];
      };
      assert.deepEqual(await ask({}), ["Undo cleanup", "Bring back"]);
      assert.deepEqual(await ask({ corrected: { statistic_id: "sensor.a", at: 1 } }), ["Undo the correction", "Undo"]);
      assert.deepEqual(await ask({ rescued: { statistics: 2 } }), ["Undo bringing back", "Undo"]);
      assert.deepEqual(await ask({ moved: { statistic_id: "sensor.a", target: "sensor.b" } }), ["Undo the move", "Undo"]);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("old statistics: what stands in the way is said, with the next step", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      await tab(page, panel, "database");
      const button = panel.locator("#sec-rescue .rescue-open");
      const dialog = panel.locator(".dialog");
      const press = (name) => dialog.getByRole("button", { name, exact: true }).click();
      // without a damaged database it is a folded line
      const unfold = async () => {
        const toggle = panel.locator("#sec-rescue .fold-toggle");
        if ((await toggle.getAttribute("aria-expanded")) !== "true") await toggle.click();
      };
      const one = { kind: "file", name: "old.db", size: 1e9, at: 1790000000, until: null, short: null, need: 2.5e8 };
      const ask = async (answer = {}) => {
        await page.evaluate((a) => { window.__sources = { sources: [a.one] }; window.__rescue = a.answer; }, { one, answer });
        await rescueIs(page, { reading: null, read: null });
        await unfold();
        await button.click();
        await dialog.getByText("Last changed on").waitFor();
        assert.equal(await dialog.locator("input[type=radio]").count(), 0, "one source is no choice");
        await press("Read");
      };

      // too little room to write it
      await ask({ free: 1e8 });
      await dialog.locator(".warn-text", { hasText: "free" }).waitFor();
      assert.equal(await dialog.getByRole("button", { name: "Bring back" }).count(), 0);
      await press("Close");

      // everything is there, or nothing of it fits
      await ask({ hours: 0, statistics: 0, items: [], timeline: [], left: {} });
      await dialog.getByText("Nothing is missing here").waitFor();
      await press("Another source");
      await dialog.getByText("Bring back from where?").first().waitFor();
      await press("Cancel");
      await ask({ hours: 0, statistics: 0, items: [], timeline: [] });
      await dialog.getByText("Nothing to bring back in it").waitFor();
      assert.match(await dialog.textContent(), /Does not come back\s*4/);
      await press("Close");

      // no room to read it: the way to make some
      await page.evaluate(() => (window.__rescueFails = "rescue_no_space"));
      await ask();
      await dialog.getByText("Too little space").waitFor();
      await press("Make room");
      await until(() => page.evaluate(() => document.querySelector("storage-manager-panel")._tab), "cleanup", "the files to clean");
      await tab(page, panel, "database");
      // it cannot be read at all
      await page.evaluate(() => (window.__rescueFails = "rescue_unreadable"));
      await ask();
      await dialog.locator(".warn-text", { hasText: "too badly damaged" }).waitFor();
      await press("Close");

      // no source at all
      await page.evaluate(() => (window.__sources = { sources: [] }));
      await unfold();
      await button.click();
      await dialog.getByText("No source found").waitFor();
      await page.evaluate(() => (window.__sources = undefined));
      await press("Search again");
      await dialog.locator("input[type=radio]").first().waitFor();
      await press("Cancel");

      // the database of now comes first
      await page.evaluate(() => {
        const host = document.querySelector("storage-manager-panel");
        const database = { ...host._overview.data.database, integrity: { result: "corrupt" } };
        host._state.setOverview({ ...host._overview, data: { ...host._overview.data, database } });
      });
      await unfold();
      await button.click();
      await dialog.getByText("Repair the database first").waitFor();
      await press("To the repair");
      await until(() => dialog.count(), 0, "the dialog gone");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("old statistics out of the copy in InfluxDB: where it reaches, how far it is, when it is away", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      await tab(page, panel, "database");
      const dialog = panel.locator(".dialog");
      const press = (name) => dialog.getByRole("button", { name, exact: true }).click();
      await page.evaluate(() => {
        const at = 1790823600 - 3600;
        window.__influx = (more) => ({ sources: [{ kind: "influx", name: "influx:statistics", size: 0, at, until: at, short: 0, need: 4e6, ...more }] });
        window.__sources = window.__influx();
      });
      await unfold(page, "rescue");
      await panel.locator("#sec-rescue .rescue-open").click();
      const way = dialog.locator(".rescue-source", { hasText: "Copy in InfluxDB" });
      await way.waitFor();
      assert.match(await way.textContent(), /up to .*, joins up/);
      assert.match(await dialog.textContent(), /Needs up to 3\.81 MB/);
      await press("Cancel");

      // not known how much there is, nor how far back
      await page.evaluate(() => (window.__sources = window.__influx({ at: 0, until: null, short: null, need: 0 })));
      await panel.locator("#sec-rescue .rescue-open").click();
      await dialog.getByText("How far it goes back shows once it is read").waitFor();
      assert.doesNotMatch(await dialog.textContent(), /for a while|1970/);
      await rescueWait(page);
      await page.evaluate(() => (window.__rescueStep = { step: "fetch", share: 0.3 }));
      await press("Read");
      await dialog.getByText("Taking the hourly values out of InfluxDB").waitFor();
      await page.evaluate(() => (window.__rescueStep = { step: "read", share: 0.1 }));
      await dialog.getByText("Hourly values taken out").waitFor();
      await page.evaluate(() => window.__rescueDone());
      await dialog.locator(".rescue-strip").waitFor();
      await press("Cancel");
      assert.match(await panel.locator("#sec-rescue").textContent(), /Read: Copy in InfluxDB/);

      // connected, but without an answer: said beside the other sources, and without any
      await rescueIs(page, { reading: null, read: null });
      await page.evaluate(() => (window.__sources = { influx_away: true }));
      await panel.locator("#sec-rescue .rescue-open").click();
      await dialog.getByText("InfluxDB does not answer right now").waitFor();
      assert.equal(await dialog.locator("input[type=radio]").count(), 2, "it cannot be chosen");
      await press("Cancel");
      await page.evaluate(() => (window.__sources = { sources: [], influx_away: true }));
      await panel.locator("#sec-rescue .rescue-open").click();
      await dialog.getByText("No source found").waitFor();
      assert.match(await dialog.textContent(), /InfluxDB does not answer right now/);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("old statistics out of a backup: which one, its key, how far it is", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      await tab(page, panel, "database");
      const dialog = panel.locator(".dialog");
      const press = (name) => dialog.getByRole("button", { name, exact: true }).click();
      const asked = () => page.evaluate(() => window.__calls.filter((c) => c.type.endsWith("rescue_preview")).map(({ name, key }) => ({ name, key })));
      await page.addScriptTag({ content: AXE });
      const axe = async (when) => assert.deepEqual(await page.evaluate(async () => {
        const box = document.querySelector("storage-manager-panel").renderRoot.querySelector(".dialog");
        const result = await window.axe.run(box, { resultTypes: ["violations"], rules: { "target-size": { enabled: true } } });
        return result.violations.map((v) => v.id);
      }), [], `axe: ${when}`);
      await page.evaluate(() => {
        const at = 1790823600 - 17 * 86400;
        window.__backups = [
          { name: "backup:a", at, until: at, short: 17, place: "hassio.nas", locked: true },
          { name: "backup:b", at: at - 86400, until: at - 86400, short: 18 },
          { name: "backup:c", at: at + 40 * 86400 },
        ];
        window.__rescueKey = "right";
      });
      assert.equal(await page.evaluate(() => window.__calls.filter((c) => c.type.endsWith("rescue_sources") && c.backups).length), 0, "the locations are asked only for the choice");
      await unfold(page, "rescue");
      await panel.locator("#sec-rescue .rescue-open").click();
      const way = dialog.locator("label.rescue-source", { hasText: "With the database: 3" });
      await way.waitFor();
      assert.equal(await dialog.locator("input[type=radio]").count(), 3, "all backups are one way");
      assert.equal(await dialog.locator("select").count(), 1, "the first one is a backup here");
      assert.match(await way.textContent(), /days missing after it: 17/);
      assert.match(await dialog.textContent(), /Encrypted\. Home Assistant's own key is tried first/);
      assert.match(await dialog.textContent(), /as the database in the backup/);
      assert.ok((await dialog.locator("select").boundingBox()).height >= 44);
      await axe("which backup");
      // another one, and back
      await dialog.locator("select").selectOption({ index: 2 });
      await until(async () => /after today's values began/.test(await way.textContent()), true, "the one from after the loss");
      assert.doesNotMatch(await dialog.textContent(), /Encrypted/);
      await dialog.locator("select").selectOption({ index: 0 });
      await press("Read");

      // Home Assistant's key does not fit: now it is asked for, and the field has the focus
      const key = dialog.locator("input[type=password]");
      await key.waitFor();
      assert.match(await dialog.textContent(), /needs a key Home Assistant does not have[^]*emergency kit/);
      await until(() => key.evaluate((el) => el.getRootNode().activeElement === el), true, "the focus");
      await key.fill("wrong");
      await press("Read");
      await dialog.getByText("The key does not fit").waitFor();
      assert.equal(await key.inputValue(), "");
      await axe("the key");
      if (process.env.SHOTS) await dialog.screenshot({ path: `${process.env.SHOTS}/key.png` });
      await rescueWait(page);
      await page.evaluate(() => (window.__rescueStep = { step: "fetch", share: 0.3 }));
      await key.fill("right");
      await press("Read");
      await dialog.getByText("Taking the database out of the backup").waitFor();
      assert.doesNotMatch(await dialog.textContent(), /Database taken out/);
      await page.evaluate(() => (window.__rescueStep = { step: "read", share: 0.1 }));
      await dialog.getByText("Database taken out").waitFor();
      await page.evaluate(() => window.__rescueDone());
      await dialog.locator(".rescue-strip").waitFor();
      assert.deepEqual(await asked(), [{ name: "backup:a", key: undefined }, { name: "backup:a", key: "wrong" }, { name: "backup:a", key: "right" }]);
      await press("Cancel");
      assert.match(await panel.locator("#sec-rescue").textContent(), /Read: Backup, Sep 14, 2026, nas/);
      await until(() => page.evaluate(() => JSON.stringify(document.querySelector("storage-manager-panel")._choice).includes("right")), false, "the key kept nowhere");

      // only one backup and nothing else: no choice, and what else there could be
      await rescueIs(page, { reading: null, read: null });
      await page.evaluate(() => {
        window.__rescueKey = window.__rescueWait = undefined;
        const at = 1790823600 - 17 * 86400;
        window.__sources = { sources: [{ kind: "backup", name: "backup:a", at, until: at, short: 17, place: "hassio.nas", locked: false, size: 2e9, need: 0 }] };
      });
      await panel.locator("#sec-rescue .rescue-open").click();
      await dialog.getByText("None found. Put it into the config folder").waitFor();
      assert.equal(await dialog.locator("input, select").count(), 0);
      assert.match(await dialog.textContent(), /nas, 1\.86 GB/);
      await press("Cancel");
      // looking can take a while: it can be left
      await page.evaluate(() => {
        const host = document.querySelector("storage-manager-panel");
        const ws = host._ws.bind(host);
        host._ws = async (type, msg) => {
          if (type === "rescue_sources") await new Promise((done) => (window.__found = done));
          return ws(type, msg);
        };
      });
      await panel.locator("#sec-rescue .rescue-open").click();
      await dialog.getByText("Looking for sources").waitFor();
      await press("Cancel");
      await page.evaluate(() => window.__found());
      await page.evaluate(() => document.querySelector("storage-manager-panel").updateComplete);
      assert.equal(await dialog.count(), 0, "no dialog out of nowhere");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("old statistics: its section opens after a loss, and the reading goes on without the dialog", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      await tab(page, panel, "database");
      const section = panel.locator("#sec-rescue");
      const button = section.locator(".rescue-open");
      await section.locator(".warn-text").waitFor();
      assert.match(await section.textContent(), /Damaged database from[^]*found/);
      await section.locator(".fold-toggle").click();
      await button.waitFor();
      assert.match(await section.textContent(), /before: missing/);
      assert.equal(await button.textContent(), "Bring back");
      if (process.env.SHOTS) await section.screenshot({ path: `${process.env.SHOTS}/section.png` });
      const dialog = panel.locator(".dialog");
      const press = (name) => dialog.getByRole("button", { name, exact: true }).click();
      const start = async () => {
        await button.click();
        await press("Read");
        await dialog.getByText("You can leave the page").waitFor();
      };
      await rescueWait(page);
      await start();
      assert.equal(await dialog.getByRole("button", { name: "Bring back" }).count(), 0);
      await until(() => dialog.locator("[role=progressbar]").getAttribute("aria-valuenow"), "62", "how far it is");
      if (process.env.SHOTS) await dialog.screenshot({ path: `${process.env.SHOTS}/wait.png` });
      await press("Close");
      await until(async () => button.textContent(), "Reading …", "the button while reading");
      // back to it, and away again
      await button.click();
      await dialog.getByText("You can leave the page").waitFor();
      await press("Close");
      await page.evaluate(() => window.__rescueDone());
      await panel.locator(".toast", { hasText: "The old statistics are read" }).waitFor();
      assert.equal(await dialog.count(), 0, "not forced on anyone");
      assert.equal(await button.textContent(), "See the result");
      assert.match(await section.textContent(), /Read: Damaged database/);
      await button.click();
      await dialog.locator(".rescue-strip").waitFor();
      await press("Cancel");
      // the page left and opened again: the server says how far it is
      await rescueIs(page, { reading: "home-assistant_v2.db.corrupt.2026-10-01", read: null });
      await until(async () => button.textContent(), "Reading …", "after coming back");
      await button.click();
      await dialog.locator(".rescue-strip").waitFor();
      assert.equal(await page.evaluate(() => window.__calls.filter((c) => c.type.endsWith("rescue_preview")).at(-1).name), "home-assistant_v2.db.corrupt.2026-10-01");
      await press("Another source");
      await dialog.getByRole("button", { name: "Read", exact: true }).waitFor();
      await press("Cancel");

      // no longer wanted: stopped, and it can begin anew
      await rescueIs(page, { reading: null, read: null });
      await rescueWait(page);
      await start();
      await press("Stop");
      await panel.locator(".toast", { hasText: "Reading was stopped" }).waitFor();
      assert.equal(await dialog.count(), 0);
      assert.equal(await button.textContent(), "Bring back");

      // left open: the answer comes into it, and the focus stays inside
      await rescueWait(page);
      await start();
      await page.evaluate(() => window.__rescueDone());
      await dialog.locator(".rescue-strip").waitFor();
      await until(() => page.evaluate(() => {
        const root = document.querySelector("storage-manager-panel").renderRoot;
        return !!root.activeElement && root.querySelector(".dialog").contains(root.activeElement);
      }), true, "the focus");
      await press("Cancel");

      // nothing lost: one folded line, still the same way in
      await rescueIs(page, { reading: null, read: null });
      await page.evaluate(() => {
        const host = document.querySelector("storage-manager-panel");
        host._sources = { ...host._sources, begins: 1704067200 };
      });
      await until(() => button.count(), 0, "folded");
      assert.match(await section.textContent(), /Hourly values from Jan 1, 2024/);
      await section.locator(".fold-toggle").click();
      await button.waitFor();
      assert.doesNotMatch(await section.textContent(), /missing:|Damaged database/);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("a cache can be kept, and let go again", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      await tab(page, panel, "cleanup");
      await page.evaluate(() => {
        const host = document.querySelector("storage-manager-panel");
        const kept = new Set();
        const show = () => {
          const hogs = [
            { key: "tts_cache", safety: "safe", size_bytes: 3e6, paths: ["tts"], path_count: 1, kept: kept.has("tts_cache") },
            { key: "rotated_logs", safety: "review", size_bytes: 1e6, paths: ["home-assistant.log.1"], path_count: 1, kept: false },
          ];
          host._state.setOverview({ ...host._overview, data: { ...host._overview.data, files: { ...host._overview.data.files, hogs } } });
        };
        show();
        host._loadOverview = async () => show();
        const ws = host._ws.bind(host);
        host._ws = async (type, msg) => {
          if (type !== "keep_files") return ws(type, msg);
          kept[msg.keep ? "add" : "delete"](msg.key);
          return { kept: [...kept] };
        };
      });
      const toggle = panel.locator("#sec-files .fold-toggle");
      if ((await toggle.count()) && (await toggle.getAttribute("aria-expanded")) !== "true") await toggle.click();
      const row = panel.locator("#sec-files .list-row", { hasText: "Text-to-speech cache" });
      const logs = panel.locator("#sec-files .list-row", { hasText: "Old log files" });
      assert.equal(await logs.locator(".keep-hog").count(), 0, "never recommended: nothing to keep");
      assert.equal(await row.locator(".keep-hog").getAttribute("aria-label"), "Keep: Text-to-speech cache");
      await row.locator(".keep-hog").click();
      await row.locator(".tag", { hasText: "kept" }).waitFor();
      assert.equal(await row.locator("button.danger").count(), 0, "no way to delete it by mistake");
      assert.match(await panel.locator(".toast").textContent(), /no longer recommended and not cleaned up/);
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
      await row.locator(".keep-hog", { hasText: "Stop keeping" }).click();
      await row.locator("button.danger").waitFor();
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("small backups say what goes at each location, and when they are readable", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      await tab(page, panel, "backups");
      // switched off, 24 left on the NAS; Home Assistant's own backup setup never done
      await small(page, { on: false, keep: 12, agents: ["hassio.nas"], encrypted: false });
      await page.evaluate(() => {
        const h = document.querySelector("storage-manager-panel");
        h._state.setOverview({ ...h._overview, data: { ...h._overview.data, backups: { ...h._overview.data.backups, small: { "hassio.nas": 24 } } } });
      });
      await panel.locator(".plan-small button").click();
      const dialog = panel.locator(".dialog");
      assert.match(await dialog.locator(".small-goes").textContent(), /deleted for good: 13 \(/);
      assert.match(await dialog.textContent(), /There is no key for this location yet[\s\S]*every password in your configuration would be readable/);
      assert.equal(await dialog.locator("button.primary").isDisabled(), true, "not to be switched on like that");
      await dialog.locator("button.btn", { hasText: "Open the setup" }).waitFor();
      await dialog.locator("label", { hasText: /^\s*(On this|This|Local)/ }).locator("input").check();
      await dialog.locator("label", { hasText: /nas/i }).locator("input").uncheck();
      assert.equal(await dialog.locator(".small-goes").count(), 0);
      assert.doesNotMatch(await dialog.textContent(), /There is no key/);
      assert.equal(await dialog.locator("button.primary").isDisabled(), false);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("a tool whose backups cannot be looked into gets no green verdict", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      await tab(page, panel, "backups");
      const ok = (key, values = {}) => ({ key, status: "ok", values });
      const date = "2026-12-25T03:00:00+00:00";
      const show = (checks, status = "ok") => page.evaluate(({ checks, status }) => {
        const h = document.querySelector("storage-manager-panel");
        h._state.setHealth({ ...h._health, backups: { status, checks } });
      }, { checks, status });
      const google = [ok("schedule", { tool: "google_drive_backup", recurrence: "never", date }), { key: "newest", status: "info", values: { tool: "google_drive_backup", date } },
        { key: "emergency_kit", status: "info", values: {} }, { key: "restore_test", status: "info", values: {} }];
      await show(google);
      const card = panel.locator(".bk-protect");
      await until(async () => /Protected as far as can be checked/.test(await card.textContent()), true, "the verdict");
      assert.match(await card.textContent(), /What is in them cannot be checked here/);
      assert.match(await panel.locator(".statusline").textContent(), /not fully checkable/);
      await show(google.map((c) => (c.key === "newest" ? ok("newest", { date, hours: 3 }) : c)));
      await until(async () => /Well protected/.test(await card.textContent()), true, "seen");
      assert.match(await card.textContent(), /only you can do them: 2/);
      await show([{ key: "newest", status: "error", values: { partial: true } }], "error");
      await until(async () => /No backup holds your Home Assistant configuration/.test(await card.textContent()), true, "apps only");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("the activity says what the thinning deleted, or why nothing", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      const label = (deleted) => page.evaluate((deleted) => document.querySelector("storage-manager-panel")._historyLabel({ action: "cleanup", details: { automatic: true, targets: ["backups"], deleted } }), deleted);
      assert.equal(await label({ backups: ["a", "b"], backups_count: 2 }), "Backups thinned out automatically, deleted: 2");
      assert.match(await label({ backups_skipped: ["hassio.nas"] }), /not thinned out: no answer from nas/);
      assert.equal(await label(undefined), "Backups thinned out automatically");
      await tab(page, panel, "backups");
      await page.evaluate(() => {
        const h = document.querySelector("storage-manager-panel");
        h._state.setOverview({ ...h._overview, data: { ...h._overview.data, backups: { ...h._overview.data.backups, count: 14, local_count: 0 } } });
        h._backups = { plan: [] };
        h._confirmBackupNow();
      });
      assert.match(await panel.locator(".bk-list").textContent(), /Backups on this device[\s\S]*only at other locations: 14[\s\S]*None on this device/);
      assert.match(await panel.locator(".dialog").textContent(), /deletes the oldest automatic backups beyond its number/);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("old statistics that wait for a yes are named, with what to do", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      await tab(page, panel, "rules");
      await page.evaluate(async () => {
        const h = document.querySelector("storage-manager-panel");
        await h._loadStatsRetention();
        h._statsRet = { ...h._statsRet, stats_months: 12, active: true, waiting: ["sensor.old_meter"] };
      });
      const section = panel.locator("#sec-stats");
      if ((await section.locator(".fold-toggle").getAttribute("aria-expanded")) !== "true") await section.locator(".fold-toggle").click();
      assert.match(await section.locator(".stats-waiting").textContent(), /Waiting for your yes\. These have rows much older[\s\S]*sensor\.old_meter[\s\S]*Keep forever/);
      await noOverflow(page, "waiting statistics");
      // imported: no entity and no sheet, so it is kept right here
      await section.locator(".stats-waiting button", { hasText: "Keep forever" }).click();
      await until(() => page.evaluate(() => window.__calls.filter((c) => c.type.endsWith("statistic_forever")).map((c) => [c.statistic_id, c.on])), [["sensor.old_meter", true]], "kept");
      const items = await page.evaluate(async () => {
        const h = document.querySelector("storage-manager-panel");
        h._statsRet = { ...h._statsRet, waiting: ["import:gas"] };
        window.__fixtures.preview = { ...window.__fixtures.preview, statistics_age: { rows: 5, bytes: 500, groups: { other: { rows: 5, statistics: 2, bytes: 500, cutoff: 1.7e9 } } } };
        await h._previewAndClean(["statistics_age"]);
        return null;
      });
      assert.equal(items, null);
      await until(async () => /much older ones that wait for your yes: import:gas/.test(await panel.locator(".dialog").textContent()), true, "named before deleting");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("the panel review before 2.1.0b2", () => {
  const patch = (page, fn, arg) => page.evaluate(fn, arg);
  const damage = (page) => patch(page, () => {
    const host = document.querySelector("storage-manager-panel");
    const o = host._overview;
    host._state.setOverview({ ...o, recommendations: [], data: { ...o.data, database: { ...o.data.database, integrity: { result: "corrupt", at: 1 } } } });
    const db = host._health?.database || { checks: [] };
    host._state.setHealth({ ...host._health, database: { status: "error", checks: [{ key: "growth", status: "ok", values: {} }, { key: "integrity", status: "error", values: { at: 1 } }, ...db.checks.filter((c) => !["integrity", "growth"].includes(c.key))] } });
    const health = host._health;
    const ws = host._ws.bind(host);
    host._ws = async (type, msg) => (type === "health" ? health : ws(type, msg));
  });

  test("a damaged database: the overview warns, and the health check names the way to repair", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await damage(page);
      assert.match(await panel.locator(".banner.error").textContent(), /The database has errors/);
      assert.doesNotMatch(await panel.locator("#reclaim").textContent(), /All good|brought back/);
      await panel.locator(".banner.error .btn").click();
      const first = panel.locator("#sec-health .check.error, #sec-health .check.ok").first();
      await first.waitFor();
      assert.match(await first.textContent(), /Damaged .*Restore a backup/, "the error is on top");
      assert.equal(await first.locator(".btn", { hasText: "Open repairs" }).count(), 1);
      assert.equal(await first.locator(".btn", { hasText: "Restore a backup" }).count(), 1);
      assert.equal(await first.locator(".btn").count(), 3, "and the check again");
      const open = await page.evaluate(() => [...document.querySelector("storage-manager-panel").shadowRoot.querySelectorAll("main .btn.danger")].filter((b) => !b.disabled).map((b) => b.textContent.trim()));
      assert.deepEqual(open, [], "nothing deletes from the database");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("Escape closes a dialog and the detail sheet after a click on their text", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await page.evaluate(() => document.querySelector("storage-manager-panel")._confirmBackupNow());
      await panel.locator(".dialog p").first().click();
      await page.keyboard.press("Shift+Tab");
      assert.ok(await page.evaluate(() => !!document.querySelector("storage-manager-panel").shadowRoot.activeElement?.closest(".dialog, sm-dialog")), "Tab stays inside");
      await panel.locator(".dialog p").first().click();
      await page.keyboard.press("Escape");
      await panel.locator(".dialog").waitFor({ state: "detached" });
      await page.evaluate(() => document.querySelector("storage-manager-panel")._openDetail("sensor.weather_forecast_blob"));
      await panel.locator(".sheet h3").first().click();
      await page.keyboard.press("Escape");
      await panel.locator(".sheet").waitFor({ state: "detached" });
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("open and unanswered checks are not counted as checks without findings", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await tab(page, panel, "backups");
      const set = (statuses) => patch(page, (list) => {
        const host = document.querySelector("storage-manager-panel");
        host._state.setHealth({ ...host._health, backups: { status: "warning", checks: Object.entries(list).map(([key, status]) => ({ key, status, values: {} })) } });
      }, statuses);
      const card = panel.locator(".bk-protect");
      await set({ newest: "error", emergency_kit: "info", offsite: "unknown", schedule: "ok" });
      assert.equal(await card.locator(".check").count(), 2, "what is left to do stays in sight");
      assert.match(await card.locator(".checks-more").textContent(), /2 more checks, some without a result/);
      await set({ newest: "error", schedule: "ok", agents: "ok" });
      assert.match(await card.locator(".checks-more").textContent(), /2 more checks without findings/);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("one main action: with little space the banner has it, in the rules it is accepting all", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await patch(page, () => {
        const host = document.querySelector("storage-manager-panel");
        const o = host._overview;
        host._state.setOverview({ ...o, options: { ...o.options, low_space_percent: 100 }, data: { ...o.data, free_now: { ...o.data.free_now, files: 5e6 } } });
      });
      assert.equal(await panel.locator("main .btn.primary").count(), 1);
      await tab(page, panel, "rules");
      const main = await panel.locator("main .btn.primary").allTextContents();
      assert.ok(main.length <= 1, main.join(" | "));
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("the tabs are not faded: the header's own colours are the contrast", async () => {
    const { panel, errors, close } = await open("en", "desktop");
    try {
      const faded = await panel.locator("nav.tabs button").evaluateAll((els) => els.map((e) => getComputedStyle(e).opacity));
      assert.deepEqual([...new Set(faded)], ["1"]);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("found in the review before 2.1.0", () => {
  test("a cleanup that runs already shows its steps in a page loaded meanwhile, and how it ended", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    const since = "2099-01-01T10:00:00+00:00";
    const load = (change) => page.evaluate(async ([since, change]) => {
      const p = document.querySelector("storage-manager-panel");
      const o = window.__fixtures.overview;
      o.cleaning = change.on ? { targets: ["files", "orphans"], since } : null;
      o.data.busy = change.busy || null;
      if (change.entry) o.history = [{ action: "cleanup", time: "2099-01-01T10:01:00+00:00", ...change.entry }, ...o.history];
      await p._loadOverview();
      await p.updateComplete;
    }, [since, change]);
    try {
      const run = panel.locator(".card.run");
      await load({ on: true, busy: "orphans:40" });
      assert.deepEqual(await run.locator("ol.run-steps li").evaluateAll((els) => els.map((e) => e.className)), ["done", "done", "now"]);
      assert.notEqual(await panel.evaluate((el) => el.shadowRoot.activeElement?.id), "run-title", "nobody clicked: the focus stays");
      await load({ entry: { freed_bytes: 31 * 1024 ** 2, details: { targets: ["files", "orphans"], results: { orphans: 5 }, errors: [] } } });
      assert.match(await run.locator("h2").textContent(), /31(\.0)? MB freed/);
      await run.locator("button", { hasText: "Close" }).click();
      await load({ on: true });
      await load({ entry: { freed_bytes: 0, details: { failed: "no" } } });
      assert.equal(await run.evaluate((el) => el.className), "card run failed");
      await run.locator("button", { hasText: "Close" }).click();
      await load({ on: true });
      await load({ entry: { freed_bytes: 0, details: { blocked: "no_space" } } });
      assert.equal(await run.evaluate((el) => el.className), "card run blocked");
      await run.locator("button", { hasText: "Close" }).click();
      // a restart in between, or an end that is not in the activity: said, not just gone
      await load({ on: true });
      await load({ entry: { action: "interrupted", freed_bytes: 0, details: { interrupted_action: "cleanup" } } });
      assert.match(await run.textContent(), /Cleanup failed[\s\S]*restarted in the meantime/);
      await run.locator("button", { hasText: "Close" }).click();
      await page.evaluate(() => { const o = window.__fixtures.overview; o.history = o.history.filter((h) => !h.time.startsWith("2099")); });
      await load({ on: true });
      await load({});
      assert.match(await run.textContent(), /Cleanup ended[\s\S]*not in the activity/);
      assert.equal(await run.locator("button").count(), 1, "nothing to look at in the activity");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("Back in the browser returns to the area before, not out of the panel", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      const at = () => panel.locator('nav.tabs [aria-current="page"]').textContent();
      const address = page.url();
      await tab(page, panel, "backups");
      await tab(page, panel, "rules");
      await tab(page, panel, "rules"); // the same again is no step
      await page.goBack();
      await until(at, "Backups");
      await page.goBack();
      await until(at, "Overview");
      assert.equal(page.url(), address);
      await page.goForward();
      await until(at, "Backups");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("Back closes the dialog or the details first, then it leaves the area", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      const at = () => panel.locator('nav.tabs [aria-current="page"]').textContent();
      const address = page.url();
      await tab(page, panel, "rules");
      await tab(page, panel, "backups");
      await panel.evaluate((p) => { p._detail = { entity_id: "sensor.x", loading: true }; p._state.ask({ title: "Ask", body: "", confirm: "OK", action() {} }); });
      const dialog = panel.locator(".dialog", { hasText: "Ask" });
      await dialog.waitFor();
      await page.goBack();
      await dialog.waitFor({ state: "detached" });
      assert.equal(await panel.evaluate((p) => !!p._detail), true, "one at a time");
      await page.goBack();
      await until(() => panel.evaluate((p) => String(!!p._detail)), "false");
      await until(at, "Backups");
      await page.goBack();
      await until(at, "Rules");
      await page.goBack();
      await until(at, "Overview");
      assert.equal(page.url(), address);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("a dialog on the first page is a step for Back, and none once it is closed", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      const at = () => panel.locator('nav.tabs [aria-current="page"]').textContent();
      const show = async () => {
        await panel.evaluate((p) => { p._state.ask({ title: "Ask", body: "", confirm: "OK", action() {} }); });
        await panel.locator(".dialog", { hasText: "Ask" }).waitFor();
      };
      const gone = () => panel.locator(".dialog").waitFor({ state: "detached" });
      await show();
      await page.goBack();
      await gone();
      assert.equal(await at(), "Overview", "still in the panel");
      // closed with Escape: one Back leaves the area, without a press that does nothing
      await tab(page, panel, "backups");
      await show();
      await page.keyboard.press("Escape");
      await gone();
      await page.goBack();
      await until(at, "Overview");
      // the area opened after it takes its step
      await show();
      await page.keyboard.press("Escape");
      await gone();
      await tab(page, panel, "rules");
      await page.goBack();
      await until(at, "Overview");
      await page.goForward();
      await until(at, "Rules");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("a detail sheet closed while it loads stays closed", async () => {
    const { panel, errors, close } = await open("en", "desktop");
    try {
      const state = await panel.evaluate(async (p) => {
        const ws = p._ws.bind(p);
        let answer;
        p._ws = (type, data) => (type === "entity_detail" ? new Promise((r) => (answer = r)) : ws(type, data));
        const opened = p._openDetail("sensor.x");
        p._detail = undefined;
        answer({ entity_id: "sensor.x" });
        await opened;
        p._ws = ws;
        return p._detail === undefined;
      });
      assert.equal(state, true);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("the thinning is off: the way to what could go opens its dialog, not a page without it", async () => {
    const { page, panel, errors, close } = await open("en", "desktop", "&manybackups=1");
    const set = (on) => page.evaluate(async (on) => {
      const p = document.querySelector("storage-manager-panel");
      window.__fixtures.overview.options.backup_rotation = on;
      window.__fixtures.overview.data.backups.deletable_count = 3;
      await p._loadOverview();
      await p.updateComplete;
    }, on);
    try {
      await tab(page, panel, "backups");
      await set(false);
      const card = panel.locator("section.card", { has: page.locator(".kpis") }).first();
      await card.locator("button", { hasText: "Look at the thinning" }).click();
      await panel.locator(".dialog", { hasText: "Thin out local copies" }).waitFor();
      await page.keyboard.press("Escape");
      await set(true);
      await page.evaluate(() => { window.__fixtures.preview.backups = { bytes: 3 * 1024 ** 3, items: [1, 2, 3].map((n) => ({ backup_id: `x${n}`, name: `Backup ${n}`, bytes: 1024 ** 3 })) }; });
      await card.locator("button", { hasText: "Thin out now" }).click();
      const dialog = panel.locator(".dialog", { hasText: "Thin out local copies now?" });
      await dialog.waitFor();
      assert.ok(await dialog.locator("button.danger").isDisabled(), "a tick first");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("large enough to hit: the buttons of the header and the backups on the timeline", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      for (const box of await panel.locator("header .icon-btn").evaluateAll((els) => els.map((e) => e.getBoundingClientRect().toJSON()))) {
        assert.ok(box.width >= 44 && box.height >= 44, `${box.width} x ${box.height}`);
      }
      await tab(page, panel, "backups");
      const reach = await panel.locator(".bk-timeline .dot-area").first().evaluate((e) => e.getBoundingClientRect().width);
      assert.ok(reach >= 24, `${reach}px`);
      // fourteen daily backups: their areas overlap, and each dot still opens its own
      const wrong = await page.evaluate(async () => {
        const p = document.querySelector("storage-manager-panel");
        const day = 86400000;
        const plan = Array.from({ length: 14 }, (_, i) => ({
          ...window.__fixtures.backups.plan[0], backup_id: `b${i}`, name: `Backup ${i}`, date: new Date(Date.now() - (i + 0.5) * day).toISOString(),
          local_size: 9e8, remote_agents: i % 3 ? ["nas"] : [], action: "keep", reason: "daily",
        }));
        window.__fixtures.backups.plan = plan;
        await p._loadBackups();
        await p.updateComplete;
        let opened;
        p._showBackupRow = (id) => (opened = id);
        const svg = p.renderRoot.querySelector(".bk-timeline svg");
        svg.scrollIntoView({ block: "center" });
        const dots = [...svg.querySelectorAll(".dot")];
        const off = [];
        for (const dot of dots) {
          const box = dot.getBoundingClientRect();
          const [x, y] = [box.x + box.width / 2, box.y + box.height / 2];
          p.renderRoot.elementFromPoint(x, y).dispatchEvent(new MouseEvent("click", { bubbles: true, clientX: x, clientY: y, detail: 1 }));
          const own = plan.find((b) => dot.getAttribute("aria-label").startsWith(`${b.name} `)).backup_id;
          if (opened !== own) off.push([own, opened]);
        }
        return { dots: dots.length, off };
      });
      assert.deepEqual(wrong, { dots: 14, off: [] });
      // by keyboard in the order of the dates; the list folds without a stray word
      const names = await panel.locator(".bk-timeline .dot").evaluateAll((els) => els.map((e) => e.getAttribute("aria-label").split(" · ")[0]));
      assert.deepEqual(names, Array.from({ length: 14 }, (_, i) => `Backup ${i}`));
      await panel.locator(".bk-timeline .dot").first().focus();
      await page.keyboard.press("Tab");
      assert.equal(await panel.locator(".bk-timeline .dot-top").first().evaluate((e) => getComputedStyle(e).display), "none", "nothing covers the focus");
      const list = panel.locator(".bk-list");
      assert.doesNotMatch(await list.textContent(), /true|false/);
      await panel.evaluate((p) => p._setFold("backups:all", true));
      await list.locator("button", { hasText: "Show fewer" }).waitFor();
      assert.doesNotMatch(await list.textContent(), /true|false/);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("what a helper reads is not offered shorter than the standard, an automation alone locks nothing", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      const locked = await panel.evaluate((p) => {
        const row = (used, tier = "default") => ({ entity_id: "sensor.x", tier, advice: { used: { min_days: 0, ...used } } });
        const all = (r) => ["7", "3", "1", "drop"].map((tier) => p._tierLocked(r, tier));
        // drafted up from 3 days: the 3 days that are saved can be chosen again
        const back = row({ history: true }, "3");
        p._draft = new Map([["sensor.x", { value: "7", row: back }]]);
        const saved = all(back);
        p._draft = new Map();
        return { saved, history: all(row({ history: true })), automation: all(row({ automations: 1 })), dashboard: all(row({ min_days: 3 })) };
      });
      assert.deepEqual(locked, {
        saved: [false, false, true, true],
        history: [true, true, true, true],
        automation: [false, false, false, false],
        dashboard: [false, false, true, true],
      });
      // the same for many at once, and the reason is said
      const many = await panel.evaluate((p) => {
        const row = (id, used) => ({ entity_id: id, name: id, tier: "default", advice: { used } });
        const rows = [row("sensor.read", { min_days: 0, history: true }), row("sensor.free", { min_days: 0 })];
        p._selected = new Set(rows.map((r) => r.entity_id));
        p._setSelected({ rows }, "1");
        const asked = Object.keys(window.__calls.filter((c) => c.type.endsWith("/apply_preview")).pop().retention);
        p._selected = new Set();
        return { asked, toast: p._toast?.text || p._toast, why: p._whyLines(rows[0]).map((l) => l.text).join(" ") };
      });
      assert.deepEqual(many.asked, ["sensor.free"]);
      assert.match(JSON.stringify(many.toast), /1 entity stays as it is/);
      assert.match(many.why, /[Aa] helper or a program outside Home Assistant reads the history/);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("a name Home Assistant no longer takes is named, the rest of the draft goes on", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      const draft = (ids) => panel.evaluate(async (p, ids) => {
        window.__fixtures.apply_preview = { entities: 0, bytes: 0, entity_ids: [], not_accepted: ["sensor.a__b"] };
        const row = (id) => ({ entity_id: id, name: id, tier: "default", excluded: false });
        p._draft = new Map(ids.map((id) => [id, { value: "excluded", row: row(id) }]));
        await p._applyDraft();
        await p.updateComplete;
      }, ids);
      const dialog = panel.locator(".dialog");
      await draft(["sensor.a__b", "sensor.good"]);
      assert.match(await dialog.textContent(), /no longer accepts these names[^:]*: sensor\.a__b/);
      assert.match(await dialog.locator("h2").textContent(), /Apply 1 change\?/);
      assert.equal(await dialog.locator(".copy-part li .change").count(), 1);
      await page.keyboard.press("Escape");
      await draft(["sensor.a__b"]);
      assert.equal(await dialog.locator("button", { hasText: "Apply" }).count(), 0);
      assert.equal(await panel.evaluate((p) => p._draft.size), 0);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("why an Undo waits: the time of the newer change is said", async () => {
    const { panel, errors, close } = await open("en", "desktop");
    try {
      const say = (message) => panel.evaluate((p, message) => p._undoError({ message }), message);
      assert.match(await say("undo_later:1767225600"), /changed again on .*202[56].*Undo that newer change first/);
      assert.match(await say("undo_never:1767225600"), /202[56].*can no longer be undone/);
      assert.match(await say("undo_missing"), /no longer exists/);
      assert.match(await say("move_undo_done"), /already undone/);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("Plan all stands above the recommendations", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      await tab(page, panel, "rules");
      const all = panel.locator("button", { hasText: /^\s*Plan all/ });
      const one = panel.locator("button", { hasText: /^\s*Plan\s*$/ }).first();
      await one.waitFor();
      const y = (l) => l.evaluate((e) => e.getBoundingClientRect().top);
      assert.ok((await y(all)) < (await y(one)));
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("2.2: save and transfer the settings", () => {
  const STATES = [
    { id: "0123456789abcdef", at: 1798538400, until: 1798542000, changes: [{ key: "retention", n: 2 }, { key: "options", n: 1 }] },
    { id: "fedcba9876543210", at: 1798534800, until: 1798538400, changes: [] },
  ];
  // everything a preview can hold at once
  const FULL = {
    changes: [
      { key: "retention", n: 2, names: ["sensor.wohnzimmer_steckdose_leistung", "sensor.gone"] },
      { key: "options", n: 1, names: ["keep_daily"] },
      { key: "recorder", n: 1, names: ["purge_keep_days"] },
      { key: "group_rules", n: 60, names: ["Plug", "storage_manager"] },
      { key: "small_backups", n: 1, names: ["on"] },
    ],
    left_out: [{ reason: "entities", n: 1, names: ["sensor.elsewhere"] }, { reason: "not_understood", n: 1, names: ["kinds"] }],
    entities: 2, entity_ids: ["sensor.a", "sensor.b"], bytes: 2500000,
    events: [{ event_type: "noisy", days: 3, rows: 1200, bytes: 480000 }],
    standard: { from: 10, to: 5, purge_on: true, bytes: 9000000 },
    backups: { count: 7, bytes: 5e9, only_here: 1, names: ["a", "b", "c", "d", "e", "f", "g"] },
    small: { keep: 3 }, nightly_on: true, statistics_wait: true,
  };
  const start = async (lang, viewport, setup = {}) => {
    const opened = await open(lang, viewport);
    await opened.page.evaluate(({ states, setup: vars }) => {
      window.__copyStates = states;
      Object.assign(window, vars);
      if (window.__copyPreview?.events?.length) window.__copyPreview.safety = window.__fixtures.apply_preview.safety;
    }, { states: STATES, setup });
    await tab(opened.page, opened.panel, "rules");
    const card = opened.panel.locator("#sec-copy");
    await card.locator(".fold-toggle").click();
    await card.locator(".copy-states li").first().waitFor();
    return { ...opened, card, dialog: opened.panel.locator(".dialog") };
  };
  const calls = (page, type) => page.evaluate((name) => window.__calls.filter((c) => c.type.endsWith(`/${name}`)), type);
  const file = (content) => ({ name: "settings.json", mimeType: "application/json", buffer: Buffer.from(content) });
  const FILE = file(JSON.stringify({ type: "storage_manager_settings", format: 1, settings: {} }));

  for (const [lang, viewport] of [["de", "desktop"], ["en", "phone"], ["pl", "phone"]]) {
    test(`an earlier state: what changes, what goes now, later and not at all (${lang}, ${viewport})`, async () => {
      const { page, panel, card, dialog, errors, close } = await start(lang, viewport, { __copyPreview: FULL, __copyResult: { undo: { id: "u1" } } });
      try {
        // the one that equals the present has nothing to bring back
        assert.equal(await card.locator(".copy-states li").count(), 2);
        assert.equal(await card.locator(".copy-states li button").count(), 1);
        await noOverflow(page, "the card");
        assert.deepEqual(await axe(page, "#sec-copy"), [], "axe on the card");
        await card.locator(".copy-states li button").click();
        await dialog.waitFor();
        await noOverflow(page, "the dialog");
        assert.deepEqual(await axe(page, ".dialog"), [], "axe on the dialog");
        // what goes for good comes first and is ticked before anything can be confirmed
        const go = dialog.locator(".actions button.primary");
        const tick = dialog.locator(".copy-yes input");
        assert.equal(await go.isDisabled(), true);
        const y = (l) => l.evaluate((e) => e.getBoundingClientRect().top);
        assert.ok((await y(dialog.locator(".copy-part.gone h3"))) < (await y(dialog.locator(".actions"))), "for good: seen without scrolling");
        assert.ok((await y(tick)) < (await y(dialog.locator(".copy-checks"))));
        await tick.check();
        assert.equal(await go.isDisabled(), false);
        await tick.uncheck();
        assert.equal(await go.isDisabled(), true);
        await tick.check();
        const text = await dialog.textContent();
        assert.doesNotMatch(text, /copy_|undefined|\{\w+\}/);
        if (lang === "en") {
          assert.match(text, /^\s*Bring back the state[^.]*\?\s*4\.66 GB\s*gone for good\s*2\.38 MB\s*Undo for 14 days\s*Deleted for good\s*History older than 5 days\s*8\.58 MB.*Local backups: 7\s*4\.66 GB.*stored nowhere else: 1.*except the last 3.*Yes, delete for good/s);
          assert.match(text, /Deleted, Undo for 14 days\s*History, entities: 2\s*1\.93 MB.*Events noisy: 1,200/s);
          assert.match(text, /What changes\s*Entities\s*2/);
          assert.match(text, /Plug, Storage Manager and 58 more/);
          assert.equal(await dialog.locator(".copy-days").getAttribute("aria-label"), "History: 10 days so far, 5 after");
          // the checks went well: folded, not in the way
          assert.equal(await dialog.locator(".copy-checks").getAttribute("open"), null);
          assert.match(text, /Left out: 2.*do not exist here: sensor\.elsewhere/s);
        }
        await dialog.locator(".actions button.primary").click();
        await until(() => calls(page, "settings_load").then((c) => c.length), 1, "one load");
        const [load] = await calls(page, "settings_load");
        assert.deepEqual([load.state_id, load.token], [STATES[0].id, "a".repeat(32)]);
        // done: the way to Undo
        await dialog.locator(".dialog-links button").click();
        assert.equal(await panel.locator(".activity-link").getAttribute("aria-current"), "page");
        assert.deepEqual(errors, []);
      } finally {
        await close();
      }
    });
  }

  test("save as a file, and load one", async () => {
    const { page, panel, card, dialog, errors, close } = await start("en", "desktop", {
      __copyPreview: { changes: [{ key: "kind_rules", n: 1, names: ["noise"] }] },
    });
    try {
      const [download] = await Promise.all([page.waitForEvent("download"), card.getByRole("button", { name: "Save as a file" }).click()]);
      assert.equal(download.suggestedFilename(), "storage-manager-settings-2026-12-29.json");
      const saved = JSON.parse(await readFile(await download.path(), "utf8"));
      assert.equal(saved.type, "storage_manager_settings");

      const input = card.locator("#copy-file");
      for (const wrong of ["no json", "{\"type\":\"other\"}", "null"]) {
        await input.setInputFiles(file(wrong));
        await panel.locator(".toast", { hasText: "not a Storage Manager settings file" }).waitFor();
        await page.evaluate(() => (document.querySelector("storage-manager-panel")._toast = undefined));
      }
      assert.equal(await dialog.count(), 0);
      await input.setInputFiles(FILE);
      await dialog.waitFor();
      assert.match(await dialog.textContent(), /Load the file of .*Nothing is deleted.*Kinds of sensor\s*1/s);
      assert.equal(await dialog.locator("button.danger").count(), 0);
      await dialog.locator("button", { hasText: "Load the settings" }).click();
      await panel.locator(".toast", { hasText: "Settings loaded" }).waitFor();
      const [load] = await calls(page, "settings_load");
      assert.equal(load.content.type, "storage_manager_settings");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("a damaged database: settings only, nothing that deletes, and the way to the repair", async () => {
    const { page, card, dialog, close } = await start("en", "phone", { __copyPreview: FULL });
    try {
      await page.evaluate(async () => {
        window.__fixtures.overview.data.database.integrity = { ...window.__fixtures.overview.data.database.integrity, result: "corrupt" };
        await document.querySelector("storage-manager-panel")._loadOverview();
      });
      await card.locator(".copy-states li button").click();
      await dialog.waitFor();
      assert.match(await dialog.textContent(), /The database has errors/);
      assert.equal(await dialog.locator("button.danger").isDisabled(), true);
      assert.equal(await dialog.locator(".copy-yes").count(), 0);
      await dialog.locator("button", { hasText: "To the repair" }).click();
      assert.equal(await dialog.count(), 0);
      await tab(page, page.locator("storage-manager-panel"), "rules");
      await page.evaluate((changes) => (window.__copyPreview = { changes }), FULL.changes);
      await card.locator(".copy-states li button").click();
      await dialog.waitFor();
      assert.equal(await dialog.locator(".actions button.primary").isDisabled(), false);
    } finally {
      await close();
    }
  });

  test("a page opened while a load runs says so, and is free again after it", async () => {
    const { page, panel, close } = await open("en", "phone");
    try {
      await page.evaluate((states) => Object.assign(window, { __copyStates: states, __copyLoading: true }), STATES);
      await tab(page, panel, "rules");
      const card = panel.locator("#sec-copy");
      await card.locator(".copy-running").waitFor();
      assert.equal(await card.locator(".copy-buttons button").first().isDisabled(), true);
      await page.evaluate(async () => {
        window.__copyLoading = false;
        await document.querySelector("storage-manager-panel")._loadOverview();
      });
      await card.locator(".copy-running").waitFor({ state: "detached" });
    } finally {
      await close();
    }
  });

  test("nothing to change: what is left out is still said", async () => {
    const { page, card, dialog, close } = await start("en", "desktop", { __copyPreview: { left_out: FULL.left_out } });
    try {
      await card.locator("#copy-file").setInputFiles(FILE);
      await dialog.waitFor();
      assert.match(await dialog.textContent(), /set like this already.*Left out/s);
      assert.equal(await dialog.locator(".actions button").count(), 1);
      assert.equal((await calls(page, "settings_load")).length, 0);
    } finally {
      await close();
    }
  });

  test("something changed meanwhile, a stopped safety check, and what a load still needs", async () => {
    const { page, panel, card, dialog, close } = await start("en", "desktop", {
      __copyPreview: { changes: [{ key: "filters", n: 1, names: ["domains: sun"] }], backups: { count: null, bytes: 0, only_here: 0, names: [] } },
      __copyResult: { changed: true },
      __copyDelay: 400,
    });
    try {
      const ask = async () => {
        await card.locator(".copy-states li button").click();
        await dialog.waitFor();
        await dialog.locator(".copy-yes input").check();
        await dialog.locator("button.danger").click();
      };
      await ask();
      await card.locator(".copy-running").waitFor();
      await dialog.getByText("Changed in the meantime").waitFor();
      assert.match(await dialog.textContent(), /number not known yet/);
      assert.match(await dialog.locator(".copy-names").last().textContent(), /^sun$/);
      await page.evaluate(() => (window.__copyResult = { blocked: { reason: "corrupt", detail: "" } }));
      // a new preview needs its own tick
      assert.equal(await dialog.locator("button.danger").isDisabled(), true);
      await dialog.locator(".copy-yes input").check();
      await dialog.locator("button.danger").click();
      await dialog.getByText("Nothing deleted from the database").waitFor();
      await dialog.locator("button").click();

      await page.evaluate(() => (window.__copyResult = { events_blocked: [{ event_type: "noisy", reason: "disk_low" }], packages_missing: true, restart_required: true }));
      await ask();
      await dialog.getByText("Settings loaded").first().waitFor();
      assert.match(await dialog.textContent(), /rules for events \(noisy\).*packages folder.*after a restart/s);
      await dialog.locator("button").click();

      await page.evaluate(() => (window.__copyError = "settings_state_gone"));
      await card.locator(".copy-states li button").click();
      await panel.locator(".toast", { hasText: "no longer exists" }).waitFor();
    } finally {
      await close();
    }
  });
});

describe("the dialogs that delete", () => {
  for (const theme of ["light", "dark"]) {
    test(`say what goes for good first, with a tick in view on a phone (${theme})`, async () => {
      const { page, panel, errors, close } = await open("de", "phone", `&manybackups=kept&rotation=1&unlocked=1&theme=${theme}`);
      const dialog = panel.locator(".dialog");
      const ways = {
        cleanup: (p) => p._previewAndClean(["files", "orphans", "statistics"]),
        file: (p) => p._confirmHog(p._overview.data.files.hogs[0]),
        unkeep: (p) => p._askUnkeep(p._backups.plan.find((b) => b.goes_unkept)),
        thinNow: (p) => { window.__fixtures.preview.backups = { bytes: 3 * 1024 ** 3, items: [1, 2, 3].map((n) => ({ backup_id: `x${n}`, name: `Backup ${n}`, bytes: 1024 ** 3 })) }; return p._previewAndClean(["backups"]); },
        thin: (p) => p._editThin(),
        retention: (p) => { p._settingsDraft = { filters: {}, settings: { purge_keep_days: 3 } }; return p._saveSettings(); },
      };
      try {
        await tab(page, panel, "backups");
        await page.waitForFunction(() => document.querySelector("storage-manager-panel")._backups?.plan);
        for (const [name, way] of Object.entries(ways)) {
          await panel.evaluate(way);
          await dialog.locator(".copy-yes input").waitFor();
          assert.equal(await dialog.locator(".copy-part").first().evaluate((el) => el.classList.contains("gone")), true, name);
          assert.ok(await dialog.locator(".actions .btn.primary").isDisabled(), `${name}: not without the tick`);
          assert.match(await dialog.locator(".typed-wait").textContent(), /Häkchen/, name);
          const inView = await dialog.evaluate((el) => el.querySelector(".copy-yes").getBoundingClientRect().bottom <= el.querySelector(".actions").getBoundingClientRect().top);
          assert.ok(inView, `${name}: the tick is in view without scrolling`);
          assert.deepEqual(await axe(page, ".dialog"), [], `${name}: axe`);
          await noOverflow(page, name);
          if (process.env.SHOT) await page.screenshot({ path: `${process.env.SHOT}-${name}-${theme}.png` });
          await page.keyboard.press("Escape");
          await dialog.waitFor({ state: "detached" });
        }
        assert.deepEqual(errors, []);
      } finally {
        await close();
      }
    });
  }
});

describe("found in the independent review of the short pages", () => {
  // the panel as an example state needs it: `fn` changes it, then it is drawn
  const set = (page, fn, arg) => page.evaluate(`(async (arg) => {
    const p = document.querySelector("storage-manager-panel");
    await (${fn})(p, arg);
    await p.updateComplete;
  })(${JSON.stringify(arg ?? null)})`);
  const label = (page, details) => page.evaluate((details) => document.querySelector("storage-manager-panel")._historyLabel({ action: "cleanup", details }), details);

  test("fewer days say tonight where Storage Manager itself deletes by the standard", async () => {
    const { page, panel, errors, close } = await open("en", "desktop", "&unlocked=1");
    try {
      await tab(page, panel, "rules");
      await set(page, (p) => { window.__fixtures.settings = { packages_missing: false }; p._state.setEntities({ ...p._entities, keep_longer: { raised: true, unavailable: null } }); });
      if (!(await panel.locator("#sec-settings-body").count())) await panel.locator("#sec-settings .fold-toggle").click();
      const field = panel.locator('input[name="purge_keep_days"]');
      await field.fill("2");
      await field.dispatchEvent("change");
      await panel.locator("button.settings-save").click();
      const dialog = panel.locator(".dialog");
      await dialog.waitFor();
      assert.match(await dialog.textContent(), /Tonight, without a restart/);
      assert.doesNotMatch(await dialog.textContent(), /after the restart/);
      assert.ok(await page.evaluate(() => document.querySelector("storage-manager-panel").shadowRoot.activeElement?.matches(".copy-yes input")), "the tick has the focus");
      await dialog.locator(".copy-yes input").check();
      await dialog.locator("button.danger").click();
      await panel.locator(".toast", { hasText: "The days count from tonight" }).waitFor();
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("without an undo file, shortening the history needs a tick; the checks that worry are open", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      await tab(page, panel, "database");
      await set(page, async (p) => {
        const a = window.__fixtures.apply_preview;
        window.__fixtures.apply_preview = { ...a, safety: { ...a.safety, backup: { action: "stop_no_copy" } } };
        const row = p._rowById("sensor.weather_forecast_blob");
        // a long name beside a long tier: the name keeps its width
        const other = { ...p._rowById("sensor.noisy_power"), name: "Outdoor temperature of the garden house" };
        p._draft = new Map([[row.entity_id, { value: "1", row }], [other.entity_id, { value: "excluded", row: other }]]);
        await p._applyDraft();
      });
      const dialog = panel.locator(".dialog");
      const go = dialog.locator(".actions .btn.primary");
      assert.match(await dialog.locator(".copy-tile.gone").textContent(), /18\.5 MB/);
      assert.match(await dialog.locator(".copy-part.gone").textContent(), /There is no copy\. Storage Manager asks once more/, "beside the tick");
      assert.equal((await go.textContent()).trim(), "Shorten now");
      assert.ok(await go.isDisabled());
      assert.equal(await dialog.locator("details.copy-checks").evaluate((e) => e.open), true);
      await dialog.locator(".copy-yes input").check();
      assert.ok(await go.isEnabled());
      assert.deepEqual(await axe(page, ".dialog"), [], "axe on the dialog");
      await noOverflow(page, "the Apply dialog");
      const narrow = await dialog.locator(".copy-part .what").evaluateAll((els) => els.map((e) => e.getBoundingClientRect().width).filter((w) => w < 150));
      assert.deepEqual(narrow, [], "no column of single letters");
      // only settings change: nothing to tick, and no word of deleting
      await page.keyboard.press("Escape");
      await set(page, async (p) => {
        window.__fixtures.apply_preview = { entities: 0, entity_ids: [], bytes: 0, overrides: [], safety: null };
        await p._applyDraft();
      });
      assert.match(await dialog.textContent(), /Apply 2 changes\?[\s\S]*Nothing is deleted, only the settings change/);
      assert.ok(await go.isEnabled());
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("a cleanup that deleted nothing does not say it did", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      const say = (targets, results, more = {}) => label(page, { targets, results, ...more });
      assert.equal(await say(["backups"], { backups: 0 }, { deleted: { backups_count: 0 } }), "Nothing deleted");
      assert.equal(await say(["docker"], {}, { errors: ["docker cleanup needs the Supervisor"] }), "Nothing deleted");
      assert.equal(await say(["files"], { files: 0 }, { errors: ["file category kept: tts_cache"] }), "Nothing deleted");
      assert.equal(await say(["orphans"], { orphans: 0 }, { deleted: { entities: [] } }), "Nothing deleted");
      assert.equal(await say(["events"], { events: 0 }, { deleted: { event_types: ["a"], event_rows: 0 } }), "Nothing deleted");
      assert.equal(await say(["events"], { events: 0 }), "Nothing deleted", "gone between the preview and the run");
      assert.equal(await say(["dead"], { dead: 0 }, { deleted: { dead: [] } }), "Nothing deleted");
      assert.equal(await say(["repack"], {}, { errors: ["not enough free space for repack"] }), "Nothing deleted");
      assert.equal(await say(["files", "repack"], { files: 5 }), "Files deleted");
      assert.match(await say(["backups"], { backups: 0 }, { deleted: { backups_skipped: ["hassio.nas"] } }), /not thinned out: no answer from nas/, "also when started by hand");
      // what went wrong stands below, and whether it comes back
      const at = (i) => new Date(Date.now() - i * 1000).toISOString();
      const entries = [
        { time: at(1), action: "cleanup", freed_bytes: 5, details: { targets: ["files", "repack"], results: { files: 5 }, errors: ["not enough free space for repack"] } },
        { time: at(2), action: "cleanup", freed_bytes: 9, details: { targets: ["orphans"], results: { orphans: 9 }, deleted: { entities: ["sensor.a"] }, emergency: true, errors: [] } },
        { time: at(3), action: "cleanup", freed_bytes: 9, details: { targets: ["orphans"], results: { orphans: 9 }, deleted: { entities: ["sensor.a"] }, backup: "Before cleanup", errors: [] } },
      ];
      await tab(page, panel, "overview");
      await set(page, (p) => p._setTab("activity"));
      await panel.locator(".history-row").first().waitFor();
      await until(() => panel.evaluate((p) => !!p._history), true, "the page has loaded its own list");
      await set(page, (p, history) => { p._history = { history, undo_available: [] }; }, entries);
      const rows = panel.locator(".history-row");
      await until(() => rows.count(), 3, "three entries");
      assert.ok(await rows.nth(0).evaluate((e) => e.classList.contains("warn")));
      assert.match(await rows.nth(0).textContent(), /for good[\s\S]*space/);
      assert.match(await rows.nth(1).textContent(), /no copy saved, cannot be brought back/);
      assert.doesNotMatch(await rows.nth(2).textContent(), /no copy/, "a full backup holds it");
      assert.deepEqual(await axe(page, ".card.activity"), [], "axe on the activity");
      await noOverflow(page, "the activity");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("a preview says which backups lie nowhere else, and which files come again", async () => {
    const { page, panel, errors, close } = await open("en", "desktop", "&manybackups=1&rotation=1");
    const show = async (targets, preview, options = {}, backups = {}) => {
      await set(page, async (p, [targets, preview, options, backups]) => {
        Object.assign(window.__fixtures.preview, preview);
        const o = p._overview;
        p._state.setOverview({ ...o, options: { ...o.options, ...options }, data: { ...o.data, backups: { ...o.data.backups, ...backups } } });
        await p._previewAndClean(targets);
      }, [targets, preview, options, backups]);
      const text = await panel.locator(".dialog").textContent();
      await page.keyboard.press("Escape");
      return text;
    };
    try {
      const items = (lost) => ({ backups: { bytes: 3e9, items: [1, 2, 3].map((n) => ({ name: `Backup ${n}`, bytes: 1e9, only_here: n <= lost })) } });
      const both = await show(["backups"], items(2), { require_offsite: false, nightly_run: true }, { thinning_paused: false });
      assert.match(both, /2 of them are stored nowhere else/);
      assert.doesNotMatch(both, /Also stored at another location/);
      assert.match(both, /Otherwise this happens tonight/);
      assert.match(await show(["backups"], items(0)), /Also stored at another location/);
      const unsaid = { backups: { bytes: 1e9, items: [{ name: "Backup 1", bytes: 1e9 }] } };
      assert.doesNotMatch(await show(["backups"], unsaid), /Also stored/, "a backend from before the update does not say it");
      // no nightly run, or a paused thinning: nothing would happen tonight
      assert.doesNotMatch(await show(["backups"], items(0), { nightly_run: false }), /tonight/);
      assert.doesNotMatch(await show(["backups"], items(0), { nightly_run: true }, { thinning_paused: true }), /tonight/);
      const files = (...names) => ({ files: { bytes: 5e6, items: names.map((name) => ({ name, bytes: 5e6, paths: ["x"] })) } });
      assert.match(await show(["files"], files("tts_cache")), /creates this again when needed/);
      assert.doesNotMatch(await show(["files"], files("tts_cache", "core_dumps")), /creates this again/, "a crash report does not come again");
      // the nightly purge is no part of the undo file
      const mixed = { purge: { bytes: 4096, rows: 12 } };
      await set(page, async (p, mixed) => { Object.assign(window.__fixtures.preview, mixed); await p._previewAndClean(["purge", "orphans"]); }, mixed);
      const dialog = panel.locator(".dialog");
      assert.equal(await dialog.locator(".copy-part.gone .copy-yes").count(), 1);
      assert.match(await dialog.locator(".copy-tile.gone").textContent(), /4 KB/, "it counts as gone for good");
      assert.equal(await dialog.locator(".copy-part.undo").count(), 1);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("with a damaged database the thinning waits, and nothing counts the backups as free", async () => {
    const { page, panel, errors, close } = await open("en", "desktop", "&manybackups=1&rotation=1");
    try {
      await set(page, (p) => {
        const o = p._overview;
        // as the backend sends it with a damaged database: the files alone
        const reclaimable = { ...o.data.reclaimable, backups: 3e9, files: 5e6 };
        const free_now = { backups: 0, files: 5e6, orphans: 0, repack: 0, unused_attributes: 0, total: 5e6 };
        p._state.setOverview({ ...o, data: { ...o.data, reclaimable, free_now, database: { ...o.data.database, integrity: { result: "corrupt" } }, backups: { ...o.data.backups, deletable_count: 3, deletable_bytes: 3e9 } } });
      });
      assert.match(await panel.locator("#reclaim h2").textContent(), /4\.77 MB/);
      assert.equal(await page.evaluate(() => { const p = document.querySelector("storage-manager-panel"); return p._gain(p._overview.data); }), 5e6, "the forecast counts the same");
      await tab(page, panel, "backups");
      const thin = panel.locator(".bk-space button", { hasText: "Thin out now" });
      assert.equal(await thin.count(), 1);
      assert.ok(await thin.isDisabled());
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("all good needs an answer of the checks, and no open question about neighbours", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      const said = async (health, more = {}) => {
        await set(page, (p, [health, more]) => {
          const o = p._overview;
          const none = { files: 0, backups: 0, orphans: 0, repack: 0, unused_attributes: 0, total: 0, unknown: [] };
          p._state.setOverview({ ...o, recommendations: [], data: { ...o.data, disk: { ...o.data.disk, percent_used: 40 }, reclaimable: none, free_now: none, retention_potential: null, post_disable: [], ...more } });
          p._state.setHealth(health);
        }, [health, more]);
        return /All good/.test(await panel.locator("#reclaim").textContent());
      };
      const ok = { status: "ok", checks: [] };
      assert.equal(await said({ backups: ok, database: ok }), true);
      assert.equal(await said(null), false, "still loading");
      assert.equal(await said({ backups: { status: "unknown", checks: [] }, database: ok }), false);
      assert.equal(await said({ backups: ok, database: ok }, { post_disable: [{ id: "x", at: 1, title: "Hub", disabled: [], failed: [] }] }), false);
      // nothing measured yet is not "nothing to free"
      await said({ backups: ok, database: ok }, { reclaimable: { files: 0, backups: 0, orphans: 0, total: 0, unknown: ["files"] } });
      assert.match(await panel.locator("#reclaim h2").textContent(), /Not known yet what can go/);
      // too little for a step of its own: the backend does not count it as free now
      const little = { files: 0, backups: 0, orphans: 0, repack: 3e6, unused_attributes: 145005, total: 3145005, unknown: [] };
      assert.equal(await said({ backups: ok, database: ok }, { reclaimable: little }), true);
      await set(page, (p) => (p._state.setOverview({ ...p._overview, data: { ...p._overview.data, free_now: { ...p._overview.data.free_now, repack: 3e6, total: 3e6 } } })));
      assert.match(await panel.locator("#reclaim h2").textContent(), /2\.86 MB/, "only the step Cleanup has");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("nearly full: the emergency steps stand alone, without a second sum and button", async () => {
    const { page, panel, errors, close } = await open("en", "desktop", "&emergency=1");
    try {
      await panel.locator(".card.emergency").waitFor();
      assert.equal(await panel.locator("#reclaim").count(), 0);
      await panel.locator(".disk-head .big").click();
      assert.equal(await page.evaluate(() => document.querySelector("storage-manager-panel").shadowRoot.activeElement?.id), "emergency-title", "the number leads there");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("planning keeps the keyboard where it was working", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    const focus = () => page.evaluate(() => { const e = document.querySelector("storage-manager-panel").shadowRoot.activeElement; return e ? `${e.localName}.${e.className}` : ""; });
    try {
      await tab(page, panel, "rules");
      const plan = panel.locator("#sec-inbox .tip-accept");
      const n = await plan.count();
      assert.ok(n > 1);
      assert.match(await panel.locator(".inbox-all").textContent(), /Plan all 6\s*5 shorter, 1 longer · saves/);
      await plan.first().click();
      await until(focus, "button.btn tip-accept", "the next recommendation");
      assert.equal(await plan.count(), n - 1);
      await panel.locator(".inbox-all .btn.primary").click();
      await until(focus, "button.btn primary", "what is planned is applied next");
      assert.match(await panel.locator('.draftbar [role="status"]').textContent(), /changes planned/);
      await panel.locator(".draftbar .btn", { hasText: "Discard" }).click();
      // the sheet: the box changes under the button just pressed
      await set(page, (p) => p._openDetail("sensor.weather_forecast_blob"));
      await panel.locator(".ds-top.advise .btn.primary").click();
      await until(async () => (await focus()).startsWith("h3"), true, "the title of the planned change");
      assert.deepEqual(await axe(page, ".sheet"), [], "axe on the sheet");
      await panel.locator(".ds-top.planned .btn", { hasText: "Take back" }).click();
      await until(async () => (await focus()).startsWith("h3"), true, "back to the recommendation");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("a deleted entity's sheet offers to delete its history, only its own, and asks for no retention", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      await tab(page, panel, "database");
      await set(page, (p) => {
        const id = p._entities.rows.find((r) => r.orphan).entity_id;
        window.__fixtures.entity_detail = { ...window.__fixtures.entity_detail, entity_id: id };
        return p._openDetail(id);
      });
      const sheet = panel.locator(".sheet");
      await sheet.locator(".ds-top", { hasText: "Deleted entity: its history can go" }).waitFor();
      assert.equal(await sheet.locator("#detail-retention").count(), 0);
      await sheet.locator("button", { hasText: "Delete history" }).click();
      await panel.locator(".dialog", { hasText: "Delete this data?" }).waitFor();
      const call = await page.evaluate(() => window.__calls.filter((c) => c.type.endsWith("/preview")).pop());
      assert.deepEqual(call.targets, ["orphans"]);
      assert.equal(call.entity_ids.length, 1, "this one, not every deleted entity");
      assert.equal(await sheet.count(), 0);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("steps that free hardly anything say so instead of 0 bytes", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      await tab(page, panel, "cleanup");
      await set(page, (p) => p._cleanGroups && (p._cleanOff = new Set(["files", "orphans"]), p._cleanOn = new Set(["statistics"])));
      if (await panel.locator(".cl-bar-fixed").count()) assert.match(await panel.locator(".cl-bar-fixed").textContent(), /1 step, hardly any space/);
      assert.match(await panel.locator(".cl-summary").textContent(), /Hardly frees any space, but tidies up/);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("an exclusion of the recorder settings is listed there, not under the YAML file", async () => {
    const { page, errors, close } = await open("en", "desktop");
    try {
      const where = await page.evaluate(() => {
        const p = document.querySelector("storage-manager-panel");
        const o = p._overview;
        p._state.setOverview({ ...o, data: { ...o.data, recorder: { ...o.data.recorder, filters: { entities: [], domains: ["sun"], entity_globs: ["sensor.lamp_*"] } } } });
        const row = (id) => ({ entity_id: id, name: id, excluded_by_yaml: true, tier: "default" });
        return p._keepTargets({ rows: [row("sensor.lamp_1"), row("sensor.other"), row("sun.sun")], group_rules: {} }).set.filter((x) => x.row).map((x) => x.locked);
      });
      assert.deepEqual(where, ["settings", "yaml", "settings"]);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("a damaged database counts as a problem, not only as something to look at", async () => {
    const { page, panel, errors, close } = await open("en", "phone");
    try {
      await tab(page, panel, "database");
      assert.match(await panel.locator(".page-about").textContent(), /what fills the database/);
      await set(page, (p) => { p._state.setHealth({ ...p._health, database: { status: "error", checks: [{ key: "integrity", status: "error", values: { at: 1 } }, { key: "growth", status: "ok", values: {} }] } }); });
      assert.match(await panel.locator("#sec-health .copy-tile.bad").textContent(), /1\s*problem/);
      assert.equal(await panel.locator("#sec-health .copy-tile.look").count(), 0);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });
});

describe("found in the review before 2.2.0b3", () => {
  // connected, two entities archived, and the button to shorten there
  const archive = async (safety = null) => {
    const all = await open("en", "phone");
    const { page, panel } = all;
    await tab(page, panel, "database");
    await page.evaluate(async (s) => {
      const host = document.querySelector("storage-manager-panel");
      window.__safety = s;
      await host._ws("influx_connect", { url: "http://192.0.2.10:8086", database: "ha", copy: false });
      await host._loadInflux(true);
      await host._loadArchive();
      await host._openLongterm();
      // what the next shortening ends with
      const ws = host._ws.bind(host);
      host._ws = async (type, msg, ...more) => {
        const said = await ws(type, msg, ...more);
        if (type !== "influx_archive_shorten" || msg.dry_run || !window.__ends) return said;
        Object.assign(window.__influx.archive, window.__ends);
        return structuredClone(window.__influx.archive);
      };
    }, safety);
    const section = panel.locator("#sec-influx-archive");
    await section.locator(".fold-toggle").click();
    await section.locator(".arch-all").click();
    await section.locator(".arch-shorten").waitFor();
    return { ...all, section, dialog: panel.locator(".dialog"), focused: () => page.evaluate(() => document.querySelector("storage-manager-panel").renderRoot.activeElement?.className || "") };
  };
  const damage = (page) => page.evaluate(async () => {
    window.__fixtures.overview.data.database.integrity = { ...window.__fixtures.overview.data.database.integrity, result: "corrupt" };
    await document.querySelector("storage-manager-panel")._loadOverview();
  });
  const locked = async (dialog) => {
    await dialog.waitFor();
    assert.match(await dialog.textContent(), /The database has errors/);
    assert.equal(await dialog.locator(".actions .btn.danger").isDisabled(), true);
    assert.equal(await dialog.locator(".copy-yes").count(), 0);
    await dialog.locator("button", { hasText: "To the repair" }).waitFor();
  };

  test("shortening promises an Undo only where there is one", async () => {
    const { page, panel, section, dialog, errors, close } = await archive();
    try {
      const shorten = async () => {
        await section.locator(".arch-shorten").click();
        await dialog.locator(".copy-part.gone").waitFor();
        return (await dialog.textContent()).replace(/\s+/g, " ");
      };
      assert.match(await shorten(), /Undo for 14 days/);
      await page.keyboard.press("Escape");
      // no targeted backup: the same size is gone for good, and the red part names it
      await page.evaluate(() => { window.__safety = { space: { ok: true, free: 5e10, needed: 0 }, backup: { action: "disabled" } }; });
      assert.doesNotMatch(await shorten(), /Undo for 14 days/);
      assert.equal(await dialog.locator(".copy-tile.undo").count(), 0);
      assert.match(await dialog.locator(".copy-part.gone").textContent(), /History, entities: 2 132 MB/);
      await page.evaluate(() => { window.__ends = { last: { at: 5, entities: 2, bytes: 138e6, undo: false, error: null } }; });
      await dialog.locator(".copy-yes input").check();
      await dialog.locator(".btn.danger").click();
      const toast = panel.locator(".toast", { hasText: "freed in Home Assistant" });
      await toast.waitFor();
      assert.doesNotMatch(await toast.textContent(), /Undo/);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("a shortening that stopped says why, in words, by the button and as a message", async () => {
    const { page, panel, section, dialog, focused, errors, close } = await archive();
    try {
      const ends = {
        "The integrity check found damage": { error: "blocked", reason: "corrupt" },
        "Too little space on this device": { error: "blocked", reason: "no_space" },
        "Something went wrong": { error: "failed" },
        "Something went wrong. Home Assistant's log": { error: "blocked", reason: "nobody_knows" },
      };
      let at = 10;
      for (const [words, last] of Object.entries(ends)) {
        await page.evaluate((l) => { window.__ends = { last: l }; }, { at: at++, entities: 0, bytes: 0, undo: false, ...last });
        await page.evaluate(() => (document.querySelector("storage-manager-panel")._toast = undefined));
        await page.evaluate(() => { for (const r of Object.values(window.__archive)) r.short = false; });
        await page.evaluate(() => document.querySelector("storage-manager-panel")._loadArchive());
        await section.locator(".arch-shorten").click();
        await dialog.locator(".copy-yes input").check();
        await dialog.locator(".btn.danger").click();
        await panel.locator(".toast", { hasText: words }).waitFor();
        const note = section.locator(".arch-note.warn-text, .warn-text", { hasText: words }).first();
        await note.waitFor();
        assert.doesNotMatch(await section.textContent(), /Error: |corrupt|no_space|nobody_knows|\{/);
        assert.doesNotMatch(await focused(), /^$/, "the focus stays in the section");
      }
      // above what one presses, not below the list
      await page.evaluate(async () => {
        for (const r of Object.values(window.__archive)) r.short = false;
        await document.querySelector("storage-manager-panel")._loadArchive();
      });
      const box = (at) => section.locator(at).first().boundingBox();
      assert.ok((await box(".warn-text")).y < (await box(".arch-shorten")).y);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("what goes for good because of the archive's switch is asked in red", async () => {
    const { page, panel, section, dialog, errors, close } = await archive();
    try {
      const switched = () => page.evaluate(() => window.__calls.filter((c) => c.type.endsWith("influx_archive_switch")).map(({ names, on, final }) => ({ names, on, final })));
      const change = (rows) => page.evaluate(async (r) => {
        for (const [id, more] of Object.entries(r)) Object.assign(window.__archive[id], more);
        await document.querySelector("storage-manager-panel")._loadArchive();
      }, rows);
      const power = section.locator('[id="arch-sensor.power"]');
      const said = async () => {
        await dialog.locator(".copy-part.gone").waitFor();
        assert.equal(await dialog.locator(".actions .btn.danger").isDisabled(), true, "only with the tick");
        return (await dialog.textContent()).replace(/\s+/g, " ");
      };
      const confirm = async () => {
        await dialog.locator(".copy-yes input").check();
        await dialog.locator(".btn.danger").click();
        await dialog.waitFor({ state: "detached" });
      };
      await section.locator(".influx-filters .chip").last().click();
      const before = (await switched()).length;
      // off: values InfluxDB lacks waited here, the days before were fewer
      await change({ "sensor.power": { problem: "refused", missing: 1, short: true, before: 1, loses: { days: 1, bytes: 98e6 } } });
      await power.click();
      assert.match(await said(), /older than 1 day\. InfluxDB has not confirmed all of it\..*without Undo/);
      assert.equal((await switched()).length, before, "asked first");
      await page.keyboard.press("Escape");
      assert.equal(await power.isChecked(), true);
      await power.click();
      await said();
      await confirm();
      await until(async () => (await switched()).at(-1), { names: ["sensor.power"], on: false, final: true }, "off, confirmed");
      // on: the archive's time in InfluxDB is shorter than what counted there
      await change({ "sensor.power": { problem: null, loses: undefined, short: false, ends: 1095 } });
      await power.click();
      const ends = await said();
      assert.match(ends, /the archive's time applies to archived entities: 3 years\..*deletes what is older in InfluxDB, without Undo/);
      const name = (await section.locator('label[for="arch-sensor.power"]').first().textContent()).trim();
      assert.ok(name && (await dialog.locator("p b").first().textContent()).includes(name), "one alone is named at once");
      assert.equal(await power.isChecked(), false);
      await confirm();
      await until(async () => (await switched()).at(-1), { names: ["sensor.power"], on: true, final: true }, "on, confirmed");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("ending the sending asks the red question too, and the focus stays in the sheet", async () => {
    const { page, panel, dialog, errors, close } = await archive();
    try {
      const calls = (kind) => page.evaluate((k) => window.__calls.filter((c) => c.type.endsWith(k)).map(({ names, on, final }) => ({ names, on, final })), kind);
      await page.evaluate(async () => {
        const host = document.querySelector("storage-manager-panel");
        const one = "sensor.power";
        Object.assign(window.__archive[one], { on: true, problem: "refused", missing: 1, short: true, before: 1, loses: { days: 1, bytes: 98e6 } });
        const row = host._entities.rows[0].entity_id;
        window.__archive[row] = { ...window.__archive[one] };
        window.__influxList.rows.push({ id: row, sent: true, why: "rest" });
        window.__row = row;
        await host._loadArchive();
        await host._loadInfluxList();
        await host._openDetail(row);
      });
      const id = await page.evaluate(() => window.__row);
      const send = panel.locator(".sheet .influx-one").first().getByRole("switch");
      await send.click();
      await dialog.locator(".copy-part.gone").waitFor();
      assert.match(await dialog.textContent(), /older than 1 day\. InfluxDB has not confirmed all of it/);
      assert.equal(await dialog.locator(".actions .btn.danger").isDisabled(), true, "only with the tick");
      await page.keyboard.press("Escape");
      await dialog.waitFor({ state: "detached" });
      assert.deepEqual([(await calls("influx_archive_switch")).filter((c) => !c.on), await calls("influx_switch")], [[], []], "asked first");
      await until(() => send.evaluate((el) => el === el.getRootNode().activeElement), true, "the focus is on the switch again");
      await send.click();
      await dialog.locator(".copy-yes input").check();
      await dialog.locator(".btn.danger").click();
      await until(async () => (await calls("influx_switch")).at(-1), { names: [id], on: false, final: undefined }, "sending ends");
      assert.deepEqual((await calls("influx_archive_switch")).at(-1), { names: [id], on: false, final: true });
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("a cleanup names archived entities InfluxDB has not confirmed, a shortening what it left out", async () => {
    const { page, panel, section, dialog, errors, close } = await archive();
    try {
      await page.evaluate(() => { window.__ends = { last: { at: 5, entities: 1, bytes: 98e6, undo: true, error: null, left_out: 1 } }; });
      await section.locator(".arch-shorten").click();
      await dialog.locator(".copy-yes input").check();
      await dialog.locator(".btn.danger").click();
      await panel.locator(".toast", { hasText: "Changed meanwhile and not shortened: 1." }).waitFor();
      await page.evaluate(() => {
        const host = document.querySelector("storage-manager-panel");
        const ws = host._ws.bind(host);
        host._ws = async (type, ...more) => (type === "preview" ? { purge: { rows: 5, bytes: 1e6, archived: { entities: 1, names: ["sensor.power"] } } } : ws(type, ...more));
        host._previewAndClean(["purge"]);
      });
      await dialog.locator(".copy-part.gone").waitFor();
      assert.match((await dialog.textContent()).replace(/\s+/g, " "), /Among them archived entities whose values InfluxDB has not all confirmed 1 sensor\.power/);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("a shortening that goes on behind the page tells its end too", async () => {
    const { page, panel, section, dialog, errors, close } = await archive();
    try {
      await page.evaluate(() => { window.__ends = { last: null, running: { step: "deleting", done: 0, of: 2 } }; });
      await section.locator(".arch-shorten").click();
      await dialog.locator(".copy-yes input").check();
      await dialog.locator(".btn.danger").click();
      await section.locator(".arch-running").waitFor();
      assert.equal(await panel.locator(".toast", { hasText: "Nothing was shortened" }).count(), 0);
      await page.evaluate(async () => {
        Object.assign(window.__influx.archive, { running: null, last: { at: 7, entities: 0, bytes: 0, undo: false, error: "failed" } });
        await document.querySelector("storage-manager-panel")._loadArchive();
      });
      await panel.locator(".toast", { hasText: "Nothing was shortened in Home Assistant. Something went wrong" }).waitFor();
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("lists that do not load say so and can be asked again", async () => {
    const { page, panel, close } = await open("en", "phone");
    try {
      await tab(page, panel, "database");
      await page.evaluate(async () => {
        const host = document.querySelector("storage-manager-panel");
        await host._ws("influx_connect", { url: "http://192.0.2.10:8086", database: "ha", copy: false });
        const ws = host._ws.bind(host);
        window.__down = true;
        host._ws = async (type, ...more) => {
          if (window.__down && ["influx_archive", "influx_entities"].includes(type)) throw { code: "unknown_error", message: "no" };
          return ws(type, ...more);
        };
        await host._loadInflux(true);
        await host._openLongterm();
      });
      for (const at of ["#sec-influx-archive", "#sec-influx-list"]) {
        const box = panel.locator(at);
        await box.locator(".fold-toggle").click();
        await box.getByText("Storage Manager could not load its data").waitFor();
        assert.equal(await box.locator(".spinner").count(), 0);
        await page.evaluate(() => { window.__down = false; });
        await box.getByRole("button", { name: "Check again" }).click();
        await box.locator(".influx-pick li").first().waitFor();
        assert.equal(await box.locator(".list-unread").count(), 0);
        await page.evaluate(() => { window.__down = true; });
      }
    } finally {
      await close();
    }
  });

  test("a damaged database locks every dialog that would shorten", async () => {
    const { page, panel, section, dialog, errors, close } = await archive();
    try {
      await damage(page);
      await section.locator(".arch-shorten").click();
      await locked(dialog);
      await page.keyboard.press("Escape");
      await page.evaluate(() => {
        const host = document.querySelector("storage-manager-panel");
        const row = host._entities.rows.find((r) => r.device_id && r.tier === "default" && !r.excluded);
        host._askGroupRule(`device:${row.device_id}`, "Meter", "1");
      });
      await locked(dialog);
      await page.keyboard.press("Escape");
      await page.evaluate(() => {
        const host = document.querySelector("storage-manager-panel");
        const row = host._entities.rows.find((r) => r.tier === "default" && !r.excluded && !r.orphan);
        host._applyChanges(new Map([[row.entity_id, { value: "3", row }]]));
      });
      await locked(dialog);
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("the focus stays in the archive after its two buttons, and a name switches too", async () => {
    const { page, section, dialog, focused, errors, close } = await archive();
    try {
      assert.match(await focused(), /chip/, "after Switch on all");
      await section.locator(".arch-shorten").click();
      await dialog.locator(".copy-yes input").check();
      await dialog.locator(".btn.danger").click();
      await until(async () => (await dialog.count()) === 0 && /arch-|chip/.test(await focused()), true, "after Shorten");
      await section.locator(".influx-filters .chip").last().click();
      const calls = (type) => page.evaluate((x) => window.__calls.filter((c) => c.type.endsWith(x)).map((c) => c.names), type);
      const line = section.locator(".influx-pick .switch-line", { hasText: "mean" });
      await line.locator(".name").click();
      await until(async () => (await calls("influx_archive_switch")).at(-1), ["sensor.mean"], "the archive list");
      await unfold(page, "influx-list");
      const lamp = page.locator("storage-manager-panel .influx-what .switch-line", { hasText: "lamp" }).first();
      if (!(await lamp.count())) await page.locator("storage-manager-panel .influx-what input[type=search]").fill("lamp");
      await lamp.locator(".name").click();
      await until(async () => (await calls("influx_switch")).at(-1), ["light.lamp"], "the entity list");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("folded lines are 44 px high under a finger, on every page", async () => {
    const { page, errors, close } = await archive();
    try {
      const small = async () => page.evaluate(async () => {
        const host = document.querySelector("storage-manager-panel");
        await host.updateComplete;
        const roots = () => [host.renderRoot, ...[...host.renderRoot.querySelectorAll("*")].map((e) => e.renderRoot).filter(Boolean)];
        for (const r of roots()) r.querySelectorAll("details").forEach((d) => { d.open = true; });
        await new Promise(requestAnimationFrame);
        return roots().flatMap((r) => [...r.querySelectorAll("summary")])
          .map((s) => [s.textContent.trim().slice(0, 40), s.getBoundingClientRect().height]).filter(([, h]) => h > 0 && h < 44);
      });
      for (const name of TABS) {
        await page.evaluate((x) => document.querySelector("storage-manager-panel")._setTab(x), name);
        assert.deepEqual(await small(), [], name);
      }
      await page.evaluate(() => document.querySelector("storage-manager-panel")._openDetail("sensor.weather_forecast_blob"));
      await page.locator("storage-manager-panel .sheet details summary").first().waitFor();
      assert.deepEqual(await small(), [], "the sheet");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  const jumps = async (lang, viewport, query) => {
    const opened = await open(lang, viewport, query);
    await tab(opened.page, opened.panel, "database");
    await unfold(opened.page, "health");
    return { ...opened, part: opened.panel.locator("#sec-health .hs-part.jumps"), asked: (type) => opened.page.evaluate((x) => window.__calls.filter((c) => c.type === x), `storage_manager/${type}`) };
  };

  test("a possible wrong meter jump is shown, explained and corrected only on a click", async () => {
    const { page, panel, part, asked, errors, close } = await jumps("en", "desktop", "&jumps=5");
    try {
      await part.waitFor();
      assert.match(await part.textContent(), /Possible wrong meter jumps: 5/);
      assert.match(await part.textContent(), /4,812\s+kWh/);
      assert.equal(await part.locator(".jump-look:visible").count(), 3, "the rest is folded");
      await part.locator(".jump-look").first().click();
      const dialog = panel.locator("[role=dialog]");
      await dialog.waitFor();
      const text = (await dialog.textContent()).replace(/\s+/g, " ");
      assert.match(text, /2:00 PM to 3:00 PM/);
      assert.match(text, /Was it really 4,812 kWh in this hour\?/);
      assert.match(text, /highest hour 4,812 kWh.*highest hour 1\.4 kWh/);
      assert.match(text, /4,825 kWh, then 12\.3 kWh/);
      assert.match(text, /Cost of that day: 1,444 EUR, then 3\.69 EUR/);
      assert.equal(await dialog.locator(".jump-bars i.off").count(), 1, "the hour in question stands out once");
      assert.equal((await asked("meter_jump_correct")).length, 0, "looking changes nothing");
      await dialog.locator("button", { hasText: /^\s*Correct\s*$/ }).click();
      await until(async () => (await asked("meter_jump_correct")).length, 1, "the correction");
      await until(async () => /meter jumps: 4/.test(await part.textContent()), true, "one less");
      assert.match(await panel.locator(".toast").textContent(), /Meter jump corrected/);
      // the way back is in the message, not only named there
      await panel.locator(".toast button", { hasText: "Undo" }).click();
      await until(async () => (await asked("undo_preview")).length, 1, "its Undo");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("a meter jump counts as a finding of its own, before what is only a note", async () => {
    const { page, panel, part, errors, close } = await jumps("en", "desktop", "&jumps=2");
    try {
      await part.waitFor();
      const tiles = async () => (await panel.locator("#sec-health .hs-tiles").textContent()).replace(/\s+/g, " ");
      const cards = () => panel.locator("#sec-health .hs-part").evaluateAll((all) => all.map((x) => x.className.replace("hs-part ", "")));
      const set = (values) => page.evaluate((v) => {
        const host = document.querySelector("storage-manager-panel");
        const checks = [{ key: "statistics", status: "warning", values: { ...host._health.database.checks.find((c) => c.key === "statistics").values, ...v } },
          { key: "growth", status: "info", values: {} }];
        host._state.setHealth({ ...host._health, database: { ...host._health.database, checks } });
        return host.updateComplete;
      }, values);
      const gaps = { hours: 99, days: 30, spans: [{ start: 1790000000, end: 1790356400, hours: 99 }] };
      const item = { statistic_id: "sensor.a", type: "units_changed" };
      await set({ count: 1, duplicates: 0, items: [item], more: 0, gaps });
      assert.match(await tiles(), /2 ?to look at.*2 ?/);
      assert.deepEqual(await cards(), ["warning", "warning jumps", "info", "info gap"]);
      await set({ count: 0, duplicates: 0, items: [], more: 0, gaps: null });
      assert.match(await tiles(), /1 ?to look at/);
      assert.deepEqual(await cards(), ["warning jumps", "info"]);
      // the overview names it too
      await tab(page, panel, "overview");
      await until(async () => /Meter jumps/.test(await panel.locator(".dbcard").textContent()), true, "named in the overview");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("a meter jump taken for right is no longer reported, and can be reported again", async () => {
    const { page, panel, part, asked, errors, close } = await jumps("en", "desktop", "&jumps=1");
    try {
      await part.locator(".jump-look").click();
      await panel.locator(".jump-hide").click();
      await until(async () => (await asked("meter_jump_hide")).at(-1)?.hidden, true, "hidden");
      await until(() => part.count(), 0, "the warning is gone");
      const fine = panel.locator("#sec-health .jumps-fine");
      await fine.locator("summary").click();
      await fine.locator(".jump-look").click();
      await panel.locator(".jump-hide", { hasText: "Report it again" }).click();
      await until(async () => (await asked("meter_jump_hide")).at(-1)?.hidden, false, "shown again");
      await part.waitFor();
      // a cost that cannot be told apart is said, one without cost has no line
      for (const [cost, words] of [[{ statistic_id: "sensor.c", unit: "EUR", now: 1444, then: null }, /cost of that day stays as it is/], [null, null]]) {
        await page.evaluate((c) => (window.__jump = { cost: c }), cost);
        await part.locator(".jump-look").click();
        const dialog = panel.locator("[role=dialog]");
        await dialog.waitFor();
        if (words) assert.match(await dialog.textContent(), words);
        else assert.doesNotMatch(await dialog.textContent(), /cost/i);
        await page.keyboard.press("Escape");
        await dialog.waitFor({ state: "detached" });
      }
      await page.evaluate(() => (window.__jumpGone = true));
      await part.locator(".jump-look").click();
      await until(async () => /no longer there/.test(await panel.locator(".toast").textContent()), true, "gone meanwhile");
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("the Undo of a corrected meter jump names it, and says when it could not all go back", async () => {
    const { page, panel, errors, close } = await open("en", "desktop");
    try {
      for (const [changed, words] of [[0, /Correction undone/], [1, /Not everything could be undone/]]) {
        await page.evaluate((n) => {
          window.__fixtures.undo_preview.corrected = { statistic_id: "sensor.energy_meter", at: 1790823600 };
          window.__answers.undo = { corrected: 1 - n, changed: n };
          document.querySelector("storage-manager-panel")._previewUndo("9-jump");
        }, changed);
        const dialog = panel.locator("[role=dialog]");
        await dialog.waitFor();
        assert.match(await dialog.textContent(), /comes back, and all totals after it rise/);
        await dialog.locator("button").last().click();
        await until(async () => words.test(await panel.locator(".toast").textContent().catch(() => "")), true, `changed ${changed}`);
      }
      assert.deepEqual(errors, []);
    } finally {
      await close();
    }
  });

  test("the meter jumps read well on a phone, light and dark", async () => {
    for (const theme of ["", "&theme=dark"]) {
      const { page, panel, part, errors, close } = await jumps("de", "phone", `&jumps=5${theme}`);
      try {
        await part.locator("summary").first().click();
        await noOverflow(page, `jumps ${theme}`);
        assert.deepEqual(await axe(page, "#sec-health"), [], `axe on the list ${theme}`);
        await part.locator(".jump-look").first().click();
        await panel.locator("[role=dialog]").waitFor();
        await noOverflow(page, `jump dialog ${theme}`);
        assert.deepEqual(await axe(page, "[role=dialog]"), [], `axe on the dialog ${theme}`);
        if (process.env.JUMP_SHOTS) await page.screenshot({ path: `${process.env.JUMP_SHOTS}/dialog${theme ? "-dark" : ""}.png` });
        assert.deepEqual(errors, []);
      } finally {
        await close();
      }
    }
  });
});
