// Unit tests for the panel's pure helpers.
//
import { test } from "node:test";
import assert from "node:assert/strict";
import { squarify, rate, contrast, readableOn, TM_COLORS, connectionLost, pagePath } from "../src/util.js";
import { loadLanguage, translator } from "../src/i18n.js";
import { fr } from "../src/lang/fr.js";
import { dayTitle, list, bytes, number, percent, dateOnly, dateTime, setUnavailable, setTimeSettings, wallClock, fromWallClock, hourClock, uses12h } from "../src/format.js";
import { deviceIcon } from "../src/device-icon.js";
import { foldUndone } from "../src/activity-section.js";
import { problems } from "../scripts/check-fields.mjs";

test("squarify fills the rectangle in proportion and without overlap", () => {
  const items = [60, 25, 10, 5].map((v, i) => ({ v, i }));
  const rects = squarify(items, 0, 0, 600, 220);
  assert.equal(rects.length, 4);
  const area = (r) => r.w * r.h;
  const total = rects.reduce((a, r) => a + area(r), 0);
  assert.ok(Math.abs(total - 600 * 220) < 1e-6);
  for (const r of rects) {
    assert.ok(Math.abs(area(r) / total - r.v / 100) < 1e-9, "area follows the value");
    assert.ok(r.x >= -1e-9 && r.y >= -1e-9 && r.x + r.w <= 600 + 1e-6 && r.y + r.h <= 220 + 1e-6);
  }
  for (let a = 0; a < rects.length; a++) {
    for (let b = a + 1; b < rects.length; b++) {
      const p = rects[a];
      const q = rects[b];
      const overlap =
        Math.min(p.x + p.w, q.x + q.w) - Math.max(p.x, q.x) > 1e-6 &&
        Math.min(p.y + p.h, q.y + q.h) - Math.max(p.y, q.y) > 1e-6;
      assert.ok(!overlap, "no two areas overlap");
    }
  }
  assert.deepEqual(squarify([], 0, 0, 10, 10), []);
  assert.deepEqual(squarify([{ v: 0 }], 0, 0, 10, 10), []);
});

test("rate reads like a person would say it", () => {
  const t = translator({ language: "en" });
  assert.equal(rate(0, t, "en"), "–"); // measured: nothing in the last day
  assert.equal(rate(undefined, t, "en"), "n/a"); // not measured
  assert.equal(rate(null, translator({ language: "de" }), "de"), "k. A.");
  assert.match(rate(86400 / 2, t, "en"), /2/);
  assert.equal(rate(24 * 60, t, "en"), "every minute"); // not "every 1 min"
  assert.match(rate(6, t, "en"), /6/);
});

test("translator: language, fallback, placeholders and one of something", () => {
  const de = translator({ language: "de" });
  const en = translator({ locale: { language: "en-GB" } });
  assert.equal(de("window_rows", { n: "1" }), "1 Eintrag");
  assert.equal(de("window_rows", { n: "1.000" }), "1.000 Einträge");
  assert.equal(en("window_rows", { n: 2 }), "2 rows");
  // the counted value decides, not another number in the text
  assert.match(de("stats_ret_frees", { rows: "5", n: 1, bytes: "1 KB", date: "x" }), /5 Einträge/);
  assert.equal(translator({ language: "xx" })("window_rows", { n: 3 }), "3 rows");
  assert.equal(en("no_such_key"), "no_such_key");
});

test("translator: one of something also for {count}, never in English inside a language", async () => {
  const de = translator({ language: "de" });
  assert.equal(de("rec_retention", { count: 1 }), "Kürzere Aufbewahrung für 1 Entität");
  assert.equal(de("rec_retention", { count: 2 }), "Kürzere Aufbewahrung für 2 Entitäten");
  assert.equal(de("days", { n: 1 }), "1 Tag");
  // every language has its own singular, never the English one
  await loadLanguage({ language: "pl" });
  const pl = translator({ language: "pl" });
  assert.equal(pl("rec_retention", { count: 1 }), "Krótsze przechowywanie dla 1 encji");
  assert.equal(pl("rec_retention", { count: 5 }), "Krótsze przechowywanie dla encji (5)");
});

test("formatting follows the profile: 24 hours, the server's time zone, French octets", () => {
  setTimeSettings({ time_format: "24", time_zone: "server" }, { time_zone: "Asia/Tokyo" });
  try {
    // 2026-01-01 00:00 UTC is 09:00 in Tokyo, written with 24 hours also in English
    assert.match(dateTime(Date.UTC(2026, 0, 1, 0, 0) / 1000, "en"), /\b09:00\b/);
    assert.doesNotMatch(dateTime(Date.UTC(2026, 0, 1, 15, 0) / 1000, "en"), /PM/);
  } finally {
    setTimeSettings(undefined, undefined);
  }
  assert.match(bytes(1536, "fr"), /Ko$/);
  assert.match(bytes(1536, "de"), /KB$/);
});

test("a day alone is written like a day with a time, in every language", () => {
  const at = Date.UTC(2026, 11, 28, 12) / 1000;
  for (const lang of ["de", "en", "es", "fr", "it", "nl", "pl", "pt"]) {
    assert.ok(dateTime(at, lang).startsWith(dateOnly(at, lang)), `${lang}: ${dateOnly(at, lang)} / ${dateTime(at, lang)}`);
    assert.match(dateOnly(at, lang), /2026/, lang);
  }
  assert.equal(dateOnly(at, "de"), "28.12.2026");
});

test("formatting", () => {
  assert.equal(bytes(0, "en"), "0 B");
  assert.match(bytes(1536, "en"), /KB/);
  assert.equal(number(1234, "de"), "1.234");
  assert.match(dateTime(1795850000, "en", true), /\d{1,2}:\d{2}:\d{2}/);
  assert.equal(dateTime(null, "en"), "–");
});

test("a value nobody knows reads as n/a, never as 0", () => {
  setUnavailable("n/a");
  try {
    for (const value of [null, undefined, Number.NaN]) {
      assert.equal(bytes(value, "en"), "n/a");
      assert.equal(number(value, "en"), "n/a");
      assert.equal(percent(value, "en"), "n/a");
    }
    assert.equal(dateTime(null, "en"), "n/a");
    // a real 0 stays a 0
    assert.equal(bytes(0, "en"), "0 B");
    assert.equal(number(0, "en"), "0");
    assert.equal(percent(0, "en"), "0%");
  } finally {
    setUnavailable(undefined);
  }
  assert.equal(bytes(null, "en"), "–");
});

test("treemap labels are readable on every area colour", () => {
  assert.ok(Math.abs(contrast("#ffffff", "#000000") - 21) < 1e-9);
  assert.equal(contrast("#777777", "#777777"), 1);
  for (const fill of TM_COLORS) {
    // large bold text (WCAG AA): 3:1 at least
    assert.ok(contrast(fill, readableOn(fill)) >= 3, `${fill} with ${readableOn(fill)}`);
  }
  assert.equal(readableOn("#1f1f1f"), "#ffffff");
  assert.equal(readableOn("#f5f5f5"), "#1f1f1f");
});

test("a dropped connection is recognised in every shape the socket library uses", () => {
  // as recorded from a real Home Assistant when the socket closed mid-command
  assert.ok(connectionLost({ type: "result", success: false, error: { code: 3, message: "Connection lost" } }));
  // nothing connected while sending
  assert.ok(connectionLost(3));
  assert.ok(connectionLost({ code: 3, message: "Connection lost" }));
  // anything else is a real error and must not be sent again
  assert.ok(!connectionLost({ type: "result", success: false, error: { code: "home_assistant_error", message: "busy" } }));
  assert.ok(!connectionLost({ code: "unknown_command" }));
  assert.ok(!connectionLost(new Error("no fixture")));
  assert.ok(!connectionLost(undefined));
});


test("the time window's fields use the time zone the panel shows times in", () => {
  // the server in Tokyo, the profile says "server": 09:00 there is 00:00 UTC
  setTimeSettings({ time_zone: "server" }, { time_zone: "Asia/Tokyo" });
  try {
    const ts = Date.UTC(2026, 11, 16, 0, 0) / 1000;
    assert.equal(wallClock(ts), "2026-12-16T09:00");
    assert.equal(fromWallClock("2026-12-16T09:00"), ts);
    // across a daylight saving change
    setTimeSettings({ time_zone: "server" }, { time_zone: "Europe/Berlin" });
    const summer = Date.UTC(2026, 2, 29, 1, 30) / 1000; // 03:30 summer time
    assert.equal(wallClock(summer), "2026-03-29T03:30");
    assert.equal(fromWallClock("2026-03-29T03:30"), summer);
    assert.ok(Number.isNaN(fromWallClock("")));
    // a skipped hour goes forward in every zone, a doubled one is the first
    assert.equal(wallClock(fromWallClock("2026-03-29T02:30")), "2026-03-29T03:30");
    assert.equal(fromWallClock("2026-10-25T02:30"), Date.UTC(2026, 9, 25, 0, 30) / 1000);
    setTimeSettings({ time_zone: "server" }, { time_zone: "America/New_York" });
    assert.equal(wallClock(fromWallClock("2026-03-08T02:30")), "2026-03-08T03:30");
    assert.equal(fromWallClock("2026-11-01T01:30"), Date.UTC(2026, 10, 1, 5, 30) / 1000);
    assert.equal(fromWallClock("2026-07-01T12:00"), Date.UTC(2026, 6, 1, 16, 0) / 1000);
  } finally {
    setTimeSettings({}, {});
  }
});


test("hours follow the profile's 12 or 24 hours", () => {
  try {
    setTimeSettings({ time_format: "12" }, {});
    assert.ok(uses12h("de"));
    assert.match(hourClock(19, "en"), /^7:00\sPM$/);
    setTimeSettings({ time_format: "24" }, {});
    assert.ok(!uses12h("en"));
    assert.equal(hourClock(7, "en"), "07:00");
  } finally {
    setTimeSettings({}, {});
  }
});

test("probe: statistics of disabled or excluded entities do not stay forever", async () => {
  const t = translator({ language: "en" });
  for (const key of ["unused_disabled_hint", "unused_excluded_hint"]) {
    assert.doesNotMatch(t(key), /forever|for good|permanently/, key);
  }
});

test("texts promise no statistics kept for good and no '(0 days)' for the last hour", async () => {
  for (const lang of ["de", "en", "es", "fr", "it", "nl", "pl", "pt"]) {
    await loadLanguage({ language: lang });
    const t = translator({ language: lang });
    const en = translator({ language: "en" });
    for (const key of ["impact_drop", "impact_excluded"]) {
      const text = t(key, { days: 0 });
      if (lang !== "en") assert.notEqual(text, en(key, { days: 0 }), `${lang} loaded`);
      assert.doesNotMatch(text, /\b0\b/, `${lang} ${key}: ${text}`);
    }
  }
  const t = translator({ language: "en" });
  // the panel's own statistics limit can delete long-term statistics
  for (const key of ["reason_statistics_kept", "group_reason_statistics_kept", "reason_power_statistics", "group_reason_power_statistics", "impact_default"]) {
    assert.doesNotMatch(t(key, { rate: "1/s", days: 10 }), /for good|permanently/, key);
  }
});

test("a changed recorder setting counts once for the restart, not as its old and new value", async () => {
  const { changeCount } = await import("../src/util.js");
  assert.equal(changeCount(["sensor.a", "purge_keep_days=10", "purge_keep_days=30", "statistics_off:sensor.b"]), 3);
  assert.equal(changeCount(undefined), 0);
});

test("a reload between unload and setup counts as not ready (reads are retried)", async () => {
  const { notReady } = await import("../src/util.js");
  assert.ok(notReady({ code: "storage_manager_error", message: "not_loaded" }));
  assert.ok(notReady({ error: { code: "unknown_command", message: "Unknown command." } }));
  assert.ok(!notReady({ code: "storage_manager_error", message: "busy" }));
});

test("French guillemets hold their words with a no-break space", () => {
  const bad = Object.entries(fr).filter(([, v]) => typeof v === "string" && /« | »/.test(v)).map(([k]) => k);
  assert.deepEqual(bad, []);
});

test("French puts a no-break space before : ; ? ! in the panel and the integration", async () => {
  const { readFile } = await import("node:fs/promises");
  // YAML quoted as code keeps its own spaces ("!include")
  const prose = (v) => v.replace(/ !include/g, "");
  const bad = Object.entries(fr).filter(([, v]) => typeof v === "string" && / [:;?!]/.test(prose(v))).map(([k]) => k);
  assert.deepEqual(bad, [], "panel");
  const strings = [];
  const walk = (v, path) => {
    if (typeof v === "string") { if (/ [:;?!]/.test(v.replace(/ !include/g, ""))) strings.push(path); }
    else if (v && typeof v === "object") for (const [k, x] of Object.entries(v)) walk(x, `${path}.${k}`);
  };
  walk(JSON.parse(await readFile(new URL("../../custom_components/storage_manager/translations/fr.json", import.meta.url), "utf8")), "fr");
  assert.deepEqual(strings, [], "integration");
});

test("no language says statistics stay forever", async () => {
  const forever = { de: /für immer/, en: /forever|for good|permanently/, es: /para siempre/, fr: /pour toujours|à jamais/, it: /per sempre/, nl: /voor altijd/, pl: /na zawsze/, pt: /para sempre/ };
  for (const [lang, re] of Object.entries(forever)) {
    await loadLanguage({ language: lang });
    const t = translator({ language: lang });
    for (const key of ["unused_disabled_hint", "unused_excluded_hint"]) assert.doesNotMatch(t(key), re, `${lang} ${key}`);
  }
});

test("the page of an app is where the running Home Assistant has it", () => {
  const page = "/config/app/core_mariadb/config";
  for (const version of ["2025.12.0", "2025.12.4", "2026.1.3"]) {
    assert.equal(pagePath(page, version), "/hassio/addon/core_mariadb/config", version);
  }
  for (const version of ["2026.2.0", "2026.12.1", "2027.1.0b0", undefined]) {
    assert.equal(pagePath(page, version), page, String(version));
  }
  assert.equal(pagePath("/config/backup/settings", "2025.12.0"), "/config/backup/settings");
});

test("the way to Home Assistant's tools is the one of the version that runs", async () => {
  const at = (version, language = "en") => translator({ language, config: { version } })("err_move_interrupted");
  assert.match(at("2025.12.4"), /under Developer tools → Statistics/);
  assert.match(at("2026.2.0"), /under Settings → Developer tools → Statistics/);
  assert.match(at("2026.7.4"), /under Settings → Developer tools → Statistics/);
  assert.match(at("2026.8.0"), /under Settings → Tools → Statistics/);
  assert.match(at(undefined), /under Settings → Tools → Statistics/);
  assert.match(at("2025.12.4", "de"), /unter Entwicklerwerkzeuge → Statistik/);
  await loadLanguage({ language: "pt" });
  assert.match(at("2026.10.4", "pt"), /Configuração → Ferramentas → Estatísticas/);
});

test("a day is named by its distance, in Home Assistant's time zone", () => {
  setTimeSettings({ time_zone: "server" }, { time_zone: "Europe/Berlin" });
  try {
    const now = Date.parse("2026-12-28T23:30:00Z"); // 29 December in Berlin
    assert.equal(dayTitle("2026-12-28T23:05:00Z", "de", now), "Heute");
    assert.equal(dayTitle("2026-12-28T22:55:00Z", "de", now), "Gestern");
    assert.equal(dayTitle("2026-12-23T12:00:00Z", "de", now), "23. Dezember");
    assert.match(dayTitle("2025-12-23T12:00:00Z", "de", now), /2025/);
    assert.equal(list(["a", "b", "c"], "de"), "a, b und c");
  } finally {
    setTimeSettings(undefined, undefined);
  }
});

test("an Undo that worked stands in the entry it undid; nothing else is hidden", () => {
  const cleanup = { action: "cleanup", time: "2026-12-01T10:00:00Z", details: { deleted: { dead: ["sensor.a"] }, undo: { id: "u" }, undone: "2026-12-01T10:05:00Z" } };
  const undo = { action: "undo", time: "2026-12-01T10:05:00Z", details: { undo_id: "u" } };
  const on = { action: "enable_dead", time: "2026-12-01T10:04:59Z", details: { entities: ["sensor.a"] } };
  assert.deepEqual(foldUndone([undo, on, cleanup]), [cleanup]);
  const other = { ...on, details: { entities: ["sensor.a", "sensor.b"] } };
  const failed = { ...undo, details: { undo_id: "u", failed: true } };
  const early = { ...on, time: "2026-12-01T09:00:00Z" };
  assert.deepEqual(foldUndone([undo, other, cleanup]), [other, cleanup]);
  assert.deepEqual(foldUndone([undo, cleanup, early]), [cleanup, early]);
  assert.deepEqual(foldUndone([failed, on, cleanup]), [failed, on, cleanup]);
  // the entry it undid is no longer in the list: the Undo stays
  assert.deepEqual(foldUndone([undo]), [undo]);
});

test("a device gets the picture of what it is, not of its battery", () => {
  const hass = (all) => ({
    states: Object.fromEntries(Object.entries(all).map(([id, { platform: _platform, ...attributes }]) => [id, { attributes }])),
    entities: Object.fromEntries(Object.entries(all).map(([id, { platform }]) => [id, { platform }])),
  });
  const icon = (name, all) => deviceIcon(hass(all), Object.keys(all), name);
  // its name, in any language, or an icon somebody gave one of its entities
  assert.equal(icon("Waschmaschine", { "sensor.a": { device_class: "power" } }), "mdi:washing-machine");
  assert.equal(icon("Lave-vaisselle", { "switch.a": {} }), "mdi:dishwasher");
  assert.equal(icon("Miele WCI", { "sensor.a": { icon: "mdi:washing-machine" } }), "mdi:washing-machine");
  assert.equal(icon("Waschküche", { "sensor.a": { device_class: "temperature" } }), "mdi:thermometer");
  // where it is from
  assert.equal(icon("Pixel 9", { "sensor.a": { platform: "mobile_app", device_class: "battery" } }), "mdi:cellphone");
  // what it does: the most telling entity
  assert.equal(icon("Flur", { "sensor.b": { device_class: "battery" }, "binary_sensor.a": { device_class: "window" } }), "mdi:window-closed");
  assert.equal(icon("Bad", { "sensor.h": { device_class: "humidity" }, "climate.a": {}, "sensor.t": { device_class: "temperature" } }), "mdi:thermostat");
  assert.equal(icon("Zähler", { "sensor.p": { device_class: "power" } }), "mdi:lightning-bolt");
  assert.equal(icon("Steckdose", { "switch.a": {}, "sensor.p": { device_class: "power" } }), "mdi:power-plug");
  assert.equal(icon("Lampe", { "light.a": {}, "switch.a": {}, "sensor.p": { device_class: "power" } }), "mdi:lightbulb");
  // nothing known, and entities without a device
  assert.equal(icon("Ding", { "image.a": {} }), "mdi:devices");
  assert.equal(deviceIcon(undefined, ["foo.a"], "Ding"), "mdi:devices");
  assert.equal(icon(undefined, { "automation.router": {} }), "mdi:robot");
});

test("no text is written down twice, where the second would silently win", async () => {
  const { readFile, readdir } = await import("node:fs/promises");
  const files = ["i18n.js", ...(await readdir(new URL("../src/lang/", import.meta.url))).map((f) => `lang/${f}`)];
  for (const file of files) {
    let seen = new Set();
    const twice = [];
    for (const line of (await readFile(new URL(`../src/${file}`, import.meta.url), "utf8")).split("\n")) {
      if (line.startsWith("}")) seen = new Set();
      const key = /^  (\w+):/.exec(line)?.[1];
      if (key && seen.has(key)) twice.push(key);
      if (key) seen.add(key);
    }
    assert.deepEqual(twice, [], file);
  }
});

// every language's own texts, by key
const languages = async () => {
  const { readFile } = await import("node:fs/promises");
  const source = await readFile(new URL("../src/i18n.js", import.meta.url), "utf8");
  // German and English live in the module itself and are not exported whole
  const own = (name) => new Function(`${source.slice(source.indexOf(`const ${name} = {`), source.indexOf("\n};", source.indexOf(`const ${name} = {`)) + 3)}; return ${name};`)();
  const out = { de: own("de"), en: own("en") };
  for (const lang of ["es", "fr", "it", "nl", "pl", "pt"]) out[lang] = (await import(`../src/lang/${lang}.js`))[lang];
  return out;
};
const found = (texts, re, but = []) => Object.entries(texts).filter(([k, v]) => typeof v === "string" && !but.includes(k) && re.test(v)).map(([k, v]) => `${k}: ${v}`);

test("a room is called a room everywhere, in every language", async () => {
  const all = await languages();
  const ROOM = { de: /Raum|Räume/, en: /[Rr]oom/, es: /habitaci/i, fr: /pièce/i, it: /stanz/i, nl: /ruimte/i, pl: /pomieszcze/i, pt: /divis/i };
  const AREA = { de: /\bBereiche?n?\b/, en: /\b[Aa]reas?\b/, es: /\b[áÁ]reas?\b/, fr: /\bzones?\b/i, it: /\baree?\b/i, nl: /\bgebied/i, pl: /\bobszar/i, pt: /(^|\s)[áÁ]reas?\b/ };
  for (const [lang, texts] of Object.entries(all)) {
    for (const key of ["influx_areas", "influx_choose_note", "influx_by_area", "influx_auto_areas", "influx_auto_along", "arch_own_time"]) {
      assert.match(texts[key], ROOM[lang], `${lang} ${key}`);
      assert.doesNotMatch(texts[key], AREA[lang], `${lang} ${key}`);
    }
  }
  assert.match(all.en.arch_own_time, /device, room, kind of sensor or integration/);
});

test("one day is not one days, in every language", async () => {
  const all = await languages();
  const keys = ["arch_goes_after", "arch_no_curve", "arch_dashboards", "arch_server_keeps", "arch_off_text", "arch_longer", "arch_standard_short"];
  const many = { de: /\b1 Tagen?\b/, en: /\b1 days\b/, es: /\b1 días\b/, fr: /\b1 jours\b/, it: /\b1 giorni\b/, nl: /\b1 dagen\b/, pl: /\b1 dni\b/, pt: /\b1 dias\b/ };
  for (const [lang, texts] of Object.entries(all)) {
    for (const key of keys) {
      assert.ok(texts[`${key}_one`], `${lang} ${key}_one`);
      const said = texts[`${key}_one`].replace(/\{(days|n|count|rows)\}/g, "1");
      if (lang !== "de") assert.doesNotMatch(said, many[lang], `${lang} ${key}`);
      else assert.doesNotMatch(said, /\b1 Tage\b/, `${lang} ${key}`);
    }
  }
});

test("Spanish and Portuguese address people formally", async () => {
  const { es, pt } = await languages();
  // the second person, and orders at the start of a sentence (elsewhere the same form is "it adds")
  assert.deepEqual(found(es, /(^|[^\p{L}])(tu|tus|tú|ti|contigo|puedes|quieres|tienes|eliges|decides)(?!\p{L})/iu), []);
  assert.deepEqual(found(es, /(^|[.:;] )(Elige|Pulsa|Añade|Comprueba|Quita|Introduce|Abre|Toca|Pon|Reinicia|Busca) /u), []);
  assert.deepEqual(found(pt, /(^|[^\p{L}])(tu|teu|tua|teus|tuas|podes|queres|tens|escolhes|decides)(?!\p{L})/iu), []);
  assert.deepEqual(found(pt, /(^|[.:;] )(Escolhe|Toca|Adiciona|Verifica|Retira|Introduz|Abre|Põe|Reinicia|Procura) /u), []);
});

test("one word for what is recorded, for the history, for Undo and for the search", async () => {
  const all = await languages();
  assert.deepEqual(found(all.it, /\bstoric[oi]\b/i), []);
  assert.deepEqual(found(all.nl, /\b(opnemen|opgenomen)\b/i), []);
  assert.deepEqual(found(all.es, /\bgrab(ar|a|an|ado|ada|ados|adas|ando)\b/i), []);
  assert.deepEqual(found(all.pt, /\bgrav(ar|a|am|ado|ada|ados|adas|ando)\b/i), []);
  for (const [lang, texts] of Object.entries(all)) {
    assert.equal(texts.influx_search, texts.hold_search, lang);
    assert.ok(texts.arch_later.toLowerCase().includes(texts.undo_button.toLowerCase()), `${lang}: ${texts.arch_later} / ${texts.undo_button}`);
  }
});

test("taking a rescue back names one statistic as one, and its button does not say restore", async () => {
  for (const language of ["de", "en", "es", "fr", "it", "nl", "pl", "pt"]) {
    await loadLanguage({ language });
    const t = translator({ language });
    // Polish writes "statystyki: 1", the same for any number
    if (language !== "pl") assert.notEqual(t("undo_rescued", { count: "1" }), t("undo_rescued", { count: "2" }).replace("2", "1"), language);
    // Undo also takes hours away again: it must not read as bringing something back
    assert.notEqual(t("undo_button"), t("undo_confirm"), language);
    assert.ok(t("undo_saved").includes(t("undo_button")), language);
  }
});

test("a room that can only stay longer says so, in every language", async () => {
  const only = { de: /nur länger/, en: /only be kept longer/, es: /solo se pueden? conservar más/, fr: /que plus longtemps/, it: /solo più a lungo/, nl: /alleen langer/, pl: /tylko dłużej/, pt: /só pode(m)? ser (mantid|guardad|conservad)\S+ (durante )?mais/ };
  for (const [lang, texts] of Object.entries(await languages())) assert.match(texts.hold_only_longer, only[lang], lang);
});

test("a misspelt field or method of the panel is found, and so is one nobody uses", () => {
  const panel = (body) => ({ "a.js": `class A {\n  static properties = { _seen: { state: true } };\n  render() {\n    ${body}\n  }\n}` });
  assert.deepEqual(problems(panel("return this._seen;")), []);
  assert.deepEqual(problems(panel("this._x = 1; return this._seen + this._x;")), []);
  assert.deepEqual(problems(panel("return this._sen + this._seen;")), ["a.js: _sen is used, but nobody sets it"]);
  assert.deepEqual(problems(panel("this._x = 1; return this._seen;")), ["a.js: _x is there, but nobody uses it"]);
  assert.deepEqual(problems(panel("return this.host._sheet(this._seen);")), ["a.js: _sheet is used, but nobody sets it"]);
  // named in a comment only, or compared: neither sets it
  assert.deepEqual(problems(panel("// this._x = 1\n    return this._seen && this._x === 1;")), ["a.js: _x is used, but nobody sets it"]);
  // handed on by name or in an object
  assert.deepEqual(problems(panel('this._set({ _x: 1 }); return this[this._seen ? "_x" : "_x"];\n  }\n  _set(o) {\n    Object.assign(this, o);')), []);
});
