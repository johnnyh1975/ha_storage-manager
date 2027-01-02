// A page that mounts the built panel with a fake `hass` answering from
// recorded WebSocket fixtures (example data from a test instance).
//
import { createServer } from "node:http";
import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";

const here = (p) => fileURLToPath(new URL(p, import.meta.url));
const BUILD = here("../../custom_components/storage_manager/frontend/");
const BUNDLE = BUILD + "storage-manager-panel.js";
const FIXTURES = here("./fixtures/ws.json");
// the names of the fields of both InfluxDB lists (tests/test_panel_fixtures.py)
const FIELDS = here("./fixtures/influx_fields.json");

const PAGE = `<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>body{margin:0;font-family:sans-serif}</style></head><body>
<script type="module">
const params = new URLSearchParams(location.search);
// Home Assistant's default themes, for the colour contrast check
const THEMES = {
  light: "--primary-color:#009ac7;--primary-text-color:#141414;--secondary-text-color:#5e5e5e;--card-background-color:#fff;--primary-background-color:#fafafa;--divider-color:rgba(0,0,0,.12);--error-color:#db4437;--warning-color:#ffa600;--success-color:#43a047;--info-color:#039be5;--text-primary-color:#fff;--app-header-background-color:#fff;--app-header-text-color:#141414",
  dark: "--primary-color:#009ac7;--primary-text-color:#e1e1e1;--secondary-text-color:#9b9b9b;--card-background-color:#1c1c1c;--primary-background-color:#111111;--divider-color:rgba(225,225,225,.12);--error-color:#db4437;--warning-color:#ffa600;--success-color:#43a047;--info-color:#039be5;--text-primary-color:#fff;--app-header-background-color:#101e24;--app-header-text-color:#e1e1e1",
};
if (THEMES[params.get("theme")]) {
  const style = document.createElement("style");
  style.textContent = "storage-manager-panel{" + THEMES[params.get("theme")] + "}";
  document.head.appendChild(style);
}
const lang = params.get("lang") || "en";
// what home-assistant-js-websocket rejects a command with when the socket
// closes before its answer (recorded from a real Home Assistant)
const LOST = { type: "result", success: false, error: { code: 3, message: "Connection lost" } };
const fixtures = await (await fetch("/fixtures.json")).json();
const fields = await (await fetch("/fields.json")).json();
// a replay with a field the backend does not send would test a panel that does not exist
const replayed = (where, names, ones) => {
  for (const one of ones) for (const key of Object.keys(one)) if (!names.includes(key)) console.error("not sent by the backend: " + where + "." + key);
};
// the recorded instance sets some recorder keys in YAML; a test can lift that
// the recorded example data moved to today (for screenshots): the last
// analysis three hours ago, the activity of the same morning
if (params.get("fresh")) {
  const db = fixtures.overview.data.database;
  const shift = Date.now() / 1000 - 3 * 3600 - db.analysis_at;
  db.analysis_at += shift;
  // the detail sheet and the entity list come from the same analysis
  if (fixtures.entity_detail?.analysis_at) fixtures.entity_detail.analysis_at += shift;
  if (fixtures.entities?.analysis_at) fixtures.entities.analysis_at += shift;
  // the example data is shown in English: one name for the lux sensor everywhere
  for (const r of fixtures.entities?.rows || []) if (r.name === "Lux Mittel") r.name = "Lux average";
  for (const a of fixtures.entities?.inbox || []) if (a.name === "Lux Mittel") a.name = "Lux average";
  for (const w of fixtures.writers?.states || []) if (w.name === "Lux Mittel") w.name = "Lux average";
  // the recorded detail counted attribute variants of rows already purged: no more than the rows that hold them
  const blob = fixtures.entities?.rows?.find((r) => r.entity_id === fixtures.entity_detail?.entity_id);
  if (blob && fixtures.entity_detail.attribute_variants > blob.rows) fixtures.entity_detail.attribute_variants = Math.round(blob.rows * 0.86);
  for (const entry of fixtures.overview.history || []) {
    entry.time = new Date(Date.parse(entry.time) + shift * 1000).toISOString();
  }
  if (fixtures.undo_preview?.created) fixtures.undo_preview.created += shift;
  if (fixtures.folder_scan?.scanned_at) fixtures.folder_scan.scanned_at += shift;
  for (const root of fixtures.folder_roots?.roots || []) if (root.scanned_at) root.scanned_at += shift;
}
if (params.get("unlocked")) fixtures.overview.data.recorder.locked_settings = {};
if (params.get("repack")) {
  // only making the file smaller: nothing is deleted
  fixtures.preview = {
    repack: { bytes: 5000000, plan: { ...fixtures.overview.data.database.repack, can_convert: true, method: "vacuum" } },
    safety: fixtures.preview.safety,
    total: 5000000,
  };
}
if (params.get("nocopy")) {
  // outdated rows with the nightly purge off, no copy chosen: the run will stop and ask
  fixtures.preview = {
    purge: { rows: 40000, bytes: 11.4 * 1024 ** 2 },
    safety: { ...fixtures.preview.safety, backup: { action: "stop_no_copy" } },
    total: 11.4 * 1024 ** 2,
  };
}
if (params.get("keep365")) {
  // a year kept, purge switched off: emptying or switching on deletes
  fixtures.overview.data.recorder.effective_settings.purge_keep_days = 365;
  fixtures.overview.data.recorder.effective_settings.auto_purge = false;
}
// a disabled entity an automation that is on still names; another entity only
// named by an automation that is off
if (params.get("disabled")) {
  const base = fixtures.entities.rows.find((r) => r.entity_id === "sensor.weather_forecast_blob");
  fixtures.entities.rows.push({
    ...structuredClone(base), entity_id: "sensor.old_lux", name: "Old lux", disabled: true, used: "yes",
    advice: { ...base.advice, action: null }, est_bytes: 0, rows: 0, top: false,
  });
  fixtures.entities.disabled_used = 1;
  fixtures.entity_detail.usage = {
    ...(fixtures.entity_detail.usage || {}),
    inactive: [{ type: "automation", id: "automation.basement_too_humid" }, { type: "helper", domain: "statistics", title: "Mean lux" }],
  };
}
// programs outside Home Assistant use the entity, and one cannot be looked into
if (params.get("outside")) {
  fixtures.entity_detail.usage = {
    ...(fixtures.entity_detail.usage || {}),
    outside: [{ app: "AppDaemon", where: "appdaemon/apps/h.py", reads: "history" }, { app: "Solar", where: "", reads: "settings" }],
    unseen: ["Node-RED"],
  };
}
// a nearly full disk: the overview offers the emergency path
if (params.get("emergency")) {
  fixtures.overview.data.emergency = true;
  const orphans = fixtures.entities.rows.filter((r) => r.orphan).slice(0, 12);
  fixtures.emergency_plan = {
    active: true, free: 300 * 1024 ** 2, total: 32 * 1024 ** 3, below: 1024 ** 3, step_floor: 64 * 1024 ** 2,
    files: 57 * 1024 ** 2, backups: 0, rotation: false, docker: false, server: false,
    orphans: orphans.map((r) => ({ entity_id: r.entity_id, bytes: r.est_bytes })),
    orphan_bytes: orphans.reduce((a, r) => a + r.est_bytes, 0),
    events: [{ event_type: "demo_noise", rows: 30, bytes: 3550 }], event_bytes: 3550,
    repack: fixtures.overview.data.database.repack, repack_possible: true,
  };
}
// a Supervisor installation: disk usage per category and per add-on (example data)
if (params.get("supervisor")) {
  const GB = 1024 ** 3;
  const node = (id, used, children = []) => ({ id, label: id, used_bytes: used, total_bytes: null, children });
  const d = fixtures.overview.data;
  d.is_hassio = true;
  d.breakdown = node("root", 0.6 * d.disk.used, [
    node("homeassistant", 0.25 * d.disk.used),
    node("apps_data", 1.9 * GB, [node("core_mariadb", 1.2 * GB), node("a0d7b954_influxdb", 0.6 * GB), node("old_addon_example", 0.1 * GB)]),
    node("apps_config", 0.05 * GB, [node("a0d7b954_influxdb", 0.04 * GB)]),
    node("system", 0.2 * d.disk.used),
  ]);
  const items = [
    { slug: "core_mariadb", name: "MariaDB", state: "started", version: "2.7.2", update_available: false, data: 1.2 * GB, config: 0, total: 1.2 * GB },
    { slug: "a0d7b954_influxdb", name: "InfluxDB", state: "stopped", version: "5.0.1", update_available: true, data: 0.6 * GB, config: 0.04 * GB, total: 0.64 * GB },
    { slug: "core_ssh", name: "Terminal & SSH", state: "started", version: "9.14.0", update_available: false, data: 0, config: 0, total: 0 },
  ];
  const leftovers = [{ slug: "old_addon_example", data: 0.1 * GB, config: 0, total: 0.1 * GB }];
  d.addon_names = Object.fromEntries(items.map((a) => [a.slug, a.name]));
  d.addons = { measured: true, items, leftovers, total: 1.84 * GB, leftover_bytes: 0.1 * GB, stopped_bytes: 0.64 * GB };
}
// a recorder schema this version does not know
// what the panel gets while values are not known yet: right after a start
// (database not ready, no analysis, no file scan) on a server database,
// without the backup integration
if (params.get("unknown")) {
  const d = fixtures.overview.data;
  Object.assign(d.database, { size: null, analysis_at: null, freelist_bytes: null, orphan_entities: null, orphan_entity_bytes: null, orphan_statistics: null, obsolete: null, repack: null });
  Object.assign(d.forecast, { days_until_full: null, growth_per_day: null, growth_low: null, growth_high: null, days_full_min: null, days_full_max: null, span_days: null, after: null });
  Object.assign(d.backups, { available: false, count: 0, local_count: 0, local_total: null, deletable_bytes: 0, deletable_count: 0 });
  d.reclaimable = { backups: 0, files: 0, orphans: 0, repack: 0, total: 0, unknown: ["backups", "files", "orphans", "repack"] };
  d.free_now = { backups: 0, files: 0, orphans: 0, unused_attributes: 0, repack: 0, total: 0 };
  d.files = null;
  d.dead_entities = null;
  d.unused_statistics = null;
  d.retention_potential = null;
}
if (params.get("schema")) fixtures.overview.data.database.schema = { ok: false, missing: ["states.state_id"], version: 99 };
// switched-off left-overs (always: every tab is checked with them)
{
  const day = 86400;
  const now = Date.now() / 1000;
  fixtures.switched_off = {
    items: [
      { entity_id: "automation.old_idea", name: "Old idea", kind: "automation", disabled: false, since: now - 45 * day, path: "/config/automation/edit/1700000000001", inactive: [], bytes: 3 * 1024 ** 2 },
      { entity_id: "input_boolean.guest_mode_test", name: "Guest mode test", kind: "helper", disabled: true, since: now - 60 * day, path: "/config/helpers", inactive: [{ type: "automation", id: "automation.holiday_lights" }], bytes: 0 },
      // a sensor the Energy dashboard no longer makes (since 1.10)
      { entity_id: "sensor.old_meter_grid_cost", name: "Old meter cost", kind: "energy", disabled: false, left_over: true, since: now - 2 * day, path: "/config/entities?domain=energy", inactive: [], bytes: 0 },
    ],
    bytes: 3 * 1024 ** 2,
  };
  fixtures.overview.data.switched_off = { count: 3, bytes: 3 * 1024 ** 2 };
}
// a neighbour failed after dead entities were disabled
if (params.get("followup")) {
  const day = 86400;
  const now = Date.now() / 1000;
  const disabled = { entity_id: "sensor.garden_hub_link_quality", name: "Garden hub link quality" };
  fixtures.overview.data.post_disable = [{
    id: "1765000000_example", at: now - day, title: "Garden hub",
    disabled: [disabled], failed: [{ entity_id: "sensor.garden_hub_temperature", name: "Garden hub temperature", since: now - day + 3600 }],
  }];
  fixtures.overview.history.unshift({ time: new Date((now - day) * 1000).toISOString(), action: "disable_dead", freed_bytes: 0, details: { entities: [disabled.entity_id] } });
}
// little space left, and everything that can be freed is in the database
if (params.get("lowspace")) {
  const d = fixtures.overview.data;
  d.disk.percent_used = 95;
  d.reclaimable = { backups: 0, files: 0, orphans: 40 * 1024 ** 2, repack: 80 * 1024 ** 2, total: 120 * 1024 ** 2, unknown: [] };
  d.free_now = { backups: 0, files: 0, orphans: 40 * 1024 ** 2, unused_attributes: 0, repack: 80 * 1024 ** 2, total: 120 * 1024 ** 2 };
  // the backend offers the repack from 50 MB on
  fixtures.overview.recommendations.push({ id: "repack", bytes: 80 * 1024 ** 2, action: "clean", targets: ["repack"] });
}
// checks that need a look: the database grows fast, an entity writes far
// more than usual, there is no backup with the database
if (params.get("checks")) {
  const db = fixtures.health.database;
  db.status = "warning";
  const growth = db.checks.find((c) => c.key === "growth");
  Object.assign(growth, { status: "warning", values: { bytes: 900 * 1024 ** 2, per_day: 128 * 1024 ** 2, before_per_day: 12 * 1024 ** 2 } });
  const writers = db.checks.find((c) => c.key === "writers");
  Object.assign(writers, { status: "warning", values: { count: 1, writers: [{ entity_id: "sensor.weather_forecast_blob", before: 120, per_day: 14400 }] } });
  const bk = fixtures.health.backups;
  bk.status = "error";
  Object.assign(bk.checks.find((c) => c.key === "newest"), { status: "error", values: {} });
}
// Home Assistant's nightly purge does not get through; the value is the reason ("unknown": none found)
if (params.get("purge")) {
  const cause = params.get("purge") === "unknown" ? null : params.get("purge");
  const db = fixtures.health.database;
  const stuck = { state: "stuck", cause, days: 41, keep_days: 10, rows: 812345 };
  db.status = "warning";
  Object.assign(db.checks.find((c) => c.key === "purge"), { status: "warning", values: stuck });
  Object.assign(db.checks.find((c) => c.key === "growth"), { status: "warning", values: { bytes: 900 * 1024 ** 2, per_day: 128 * 1024 ** 2, before_per_day: 12 * 1024 ** 2, stuck: true } });
  fixtures.overview.data.nightly_purge = stuck;
  fixtures.overview.data.database.obsolete = { states: 812000, events: 345, bytes: 160 * 1024 ** 2, keep_days: 10 };
}
// since 1.10: reported unavailable (the status filter), how many files and
// how old (the files tab), a large write-ahead log (its restart button)
{
  const live = fixtures.entities.rows.filter((r) => !r.orphan && !r.disabled);
  for (const r of fixtures.entities.rows) r.unavailable = false;
  live.slice(0, 3).forEach((r) => (r.unavailable = true));
  const corrupt = fixtures.overview.data.files?.hogs.find((h) => h.key === "corrupt_databases");
  if (corrupt) Object.assign(corrupt, { count: 12, oldest: Date.now() / 1000 - 9 * 86400, path_count: 12 });
  if (params.get("checks")) {
    Object.assign(fixtures.health.database.checks.find((c) => c.key === "wal"), { status: "warning", values: { bytes: 600 * 1024 ** 2, share: 0.4 } });
  }
}
// a lean copy in the history, set up and removed
fixtures.overview.history.unshift(
  { time: new Date().toISOString(), action: "lean_template", freed_bytes: 0, details: { entity_id: "sensor.weather_forecast_blob", entity_ids: [], set_up: false } },
  { time: new Date().toISOString(), action: "lean_template", freed_bytes: 0, details: { entity_id: "sensor.weather_forecast_blob", entity_ids: [], set_up: true } },
  { time: new Date().toISOString(), action: "rename_followed", freed_bytes: 0, details: { from: "sensor.washer_power", to: "sensor.washing_machine_power", kept: ["retention"] } },
);
// many backups over half a year: dailies, weeklies, monthlies, some only here, three to go
if (params.get("manybackups")) {
  const day = 86400000;
  const plan = [];
  const add = (age, reason, action, remote) => plan.push({
    // date and time: two backups of one day (the extra local one) keep their own names
    backup_id: "b" + age, name: "Automatic backup " + new Date(Date.now() - age * day).toISOString().slice(0, 16).replace("T", " "),
    date: new Date(Date.now() - age * day).toISOString(), local_agents: ["hassio.local"], remote_agents: remote ? ["hassio.nas"] : [],
    // one size for the copy here and the backup (the newest is the 2 GB the size check names)
    local_size: (2 - (age % 5) * 0.1) * 1024 ** 3, size: (2 - (age % 5) * 0.1) * 1024 ** 3, reason, action, automatic: true,
  });
  add(0, "newest", "keep", true);
  for (let d = 1; d < 7; d++) add(d, "daily", "keep", d !== 3);
  add(3.5, "only_local", "keep", false);
  for (let w = 1; w < 4; w++) add(7 * w + 1, "weekly", "keep", true);
  add(10, "daily", "delete_local", true);
  add(12, "daily", "delete_local", true);
  add(19, "daily", "delete_local", true);
  for (let m = 1; m < 6; m++) add(30 * m + 2, "monthly", "keep", true);
  // two a person made: one from before a rebuild, kept, and one the plan no longer needs
  if (params.get("manybackups") === "kept") {
    plan.push({ ...plan[0], backup_id: "hand", name: "Before the new wiring", date: new Date(Date.now() - 100 * day).toISOString(), automatic: false, action: "keep", reason: "kept", was: ["rotated", "delete_local"], goes_unkept: true });
    Object.assign(plan.find((b) => b.backup_id === "b12"), { name: "Before the update to 2026.10", automatic: false, reason: "rotated" });
    // made by Home Assistant before an app update: it deletes these itself
    Object.assign(plan.find((b) => b.backup_id === "b4"), { name: "File editor 5.8.0", automatic: false, app_update: true });
    Object.assign(plan.find((b) => b.backup_id === "b2"), { name: "Friday evening", automatic: false });
  }
  fixtures.backups.plan = plan.sort((a, b) => Date.parse(b.date) - Date.parse(a.date));
  // the summary, the disk card and the checks agree with that list: a daily
  // schedule, the newest backup today, a copy on the NAS
  const local = plan.reduce((sum, b) => sum + b.local_size, 0);
  const going = plan.filter((b) => b.action === "delete_local");
  const summary = {
    available: true, count: plan.length, local_count: plan.length, local_total: local,
    deletable_count: going.length, deletable_bytes: going.reduce((sum, b) => sum + b.local_size, 0),
    only_local_count: plan.filter((b) => !b.remote_agents.length).length, rotation_enabled: false,
  };
  fixtures.backups.summary = summary;
  // the folder explorer sees the same copies in /config/backups
  const scan = fixtures.folder_scan;
  const folder = scan?.children?.find((c) => c.name === "backups");
  if (folder) {
    scan.size += local - folder.size;
    scan.files += plan.length - folder.files;
    folder.size = local;
    folder.files = plan.length;
    scan.largest = [
      ...plan.map((b) => ({ path: "backups/" + b.name.replace(/[ :]/g, "_") + ".tar", size: b.local_size })),
      ...scan.largest.filter((f) => !f.path.startsWith("backups/")),
    ].sort((x, y) => y.size - x.size).slice(0, 12); // the backend keeps the 12 largest (explorer.LARGEST_SHOWN)
    // scanned after the newest backup, which it lists
    scan.scanned_at = Date.now() / 1000;
    const root = fixtures.folder_roots?.roots?.find((r) => r.config);
    if (root) Object.assign(root, { size: scan.size, scanned_at: scan.scanned_at });
    // and the overview's config folder holds them too
    if (fixtures.overview.data.files) fixtures.overview.data.files.config_dir_bytes = scan.size;
  }
  fixtures.overview.data.backups = { ...summary };
  const now = new Date().toISOString();
  const checks = fixtures.health.backups.checks;
  const set = (key, status, values) => Object.assign(checks.find((c) => c.key === key), { status, values });
  set("schedule", "ok", { recurrence: "daily" });
  set("newest", "ok", { date: now, hours: 0 });
  set("last_attempt", "ok", { attempted: now, completed: now });
  set("offsite", "ok", { date: now, days: 0 });
  set("size", "ok", { bytes: 2 * 1024 ** 3, typical: 2 * 1024 ** 3, ratio: 1 });
  set("encryption", "ok", { agents: [] });
  set("database_included", "ok", {});
  set("space", "ok", { free: checks.find((c) => c.key === "space").values.free, need: 3 * 1024 ** 3 });
  set("agents", "ok", { agents: ["hassio.local", "hassio.nas"] });
  fixtures.health.backups.status = "ok";
}
// the backup rotation is on and the nightly run thinned the backups out
if (params.get("paused")) fixtures.overview.data.backups.thinning_paused = true;
if (params.get("rotation")) {
  const o = fixtures.overview;
  o.options.backup_rotation = true;
  o.data.backups.rotation_enabled = true;
  if (fixtures.backups.summary) fixtures.backups.summary.rotation_enabled = true;
  // with the rotation on, the copies it would delete count as reclaimable (as the backend counts them)
  const going = fixtures.backups.summary?.deletable_bytes || 0;
  if (going) {
    const r = o.data.reclaimable;
    r.total += going - (r.backups || 0);
    r.backups = going;
    const now = o.data.free_now;
    now.total += going - now.backups;
    now.backups = going;
    // and offered in the cleanup, as advice.py does
    o.recommendations = (o.recommendations || []).filter((x) => x.id !== "backups" && x.id !== "backups_rotation_off");
    o.recommendations.unshift({ id: "backups", bytes: going, count: fixtures.backups.summary.deletable_count, action: "clean", targets: ["backups"] });
  }
  // "notyet": the rotation was just switched on and has not run, so copies are still due
  // (the screenshots); otherwise the nightly run just thinned out 2 GB
  if (!params.get("notyet")) {
    o.history.unshift({
      action: "cleanup", time: new Date(Date.now() + 60000).toISOString(), freed_bytes: 2 * 1024 ** 3,
      details: { targets: ["backups"], results: { backups: 2 * 1024 ** 3 }, errors: [], automatic: true },
    });
    o.data.freed_total = (o.data.freed_total || 0) + 2 * 1024 ** 3;
  }
}
{
  const dead = fixtures.dead_entities.items.find((i) => i.selectable);
  if (dead) dead.inactive = [{ type: "automation", id: "automation.holiday_lights" }];
}
const calls = [];
window.__calls = calls;
window.__fixtures = fixtures;
// a week of writes: busy days, a quiet night, one storm, hours still to come
{
  const days = [];
  // with fresh: the week up to today, like the other figures (the tests keep the fixed week)
  const today = new Date();
  const base = params.get("fresh")
    ? Date.UTC(today.getUTCFullYear(), today.getUTCMonth(), today.getUTCDate() - 6) / 1000
    : Date.UTC(2026, 11, 10) / 1000;
  const nowHour = params.get("fresh") ? today.getUTCHours() : 10;
  const dayName = (d) => new Date((base + d * 86400) * 1000).toISOString().slice(0, 10);
  let total = 0;
  let peak = null;
  for (let d = 0; d < 7; d++) {
    const hours = [];
    const starts = [];
    const spans = [];
    for (let h = 0; h < 24; h++) {
      const start = base + d * 86400 + h * 3600;
      starts.push(start);
      spans.push(3600);
      if (d === 6 && h > nowHour) { hours.push(null); continue; }
      const rows = (h >= 7 && h <= 22 ? 200 + ((h * 37) % 400) : 40) + (d === 2 && h === 14 ? 5000 : 0);
      hours.push(rows);
      total += rows;
      if (!peak || rows > peak.rows) peak = { date: dayName(d), hour: h, rows, start };
    }
    days.push({ date: dayName(d), hours, starts, spans });
  }
  fixtures.write_heatmap = { days, total, peak, max: peak.rows, keep_days: 10 };
}
// the statistics check: per statistic, with hours Home Assistant did not run
{
  const check = fixtures.health.database.checks.find((c) => c.key === "statistics");
  if (check) {
    check.values.items = [
      { statistic_id: "sensor.old_energy_meter", type: "no_state", data: { statistic_id: "sensor.old_energy_meter" }, orphan: true },
      { statistic_id: "sensor.disabled_plug_energy", type: "no_state", data: { statistic_id: "sensor.disabled_plug_energy" }, orphan: false },
      { statistic_id: "sensor.boiler_power", type: "units_changed", data: { statistic_id: "sensor.boiler_power", metadata_unit: "W", state_unit: "kW" }, orphan: false },
    ];
    // the rest of the 44 the count names
    check.values.more = check.values.count - check.values.items.length;
    // a gap nine days ago, inside the 30 days the check looks at
    const gap = Math.floor(Date.now() / 3600000 - 9 * 24) * 3600;
    check.values.gaps = { hours: 5, days: 30, spans: [{ start: gap, end: gap + 5 * 3600, hours: 5 }] };
    check.values.duplicates = 0;
  }
  // the database grows a little, as the history of the forecast says (not with &checks=1, which sets its own)
  // the last error check a day ago: the preview reuses it, as it says
  const integrity = fixtures.health.database.checks.find((c) => c.key === "integrity");
  if (integrity?.values) integrity.values.at = Date.now() / 1000 - 86400;
  const growth = fixtures.health.database.checks.find((c) => c.key === "growth");
  if (growth && !params.get("checks") && !params.get("purge")) Object.assign(growth, { values: { bytes: 14 * 1024 ** 2, per_day: 2 * 1024 ** 2, before_per_day: 2 * 1024 ** 2 } });
}
// &jumps=5: hours in which a meter seems to have counted its whole reading again
const jumpsOf = (check) => check.values.jumps;
if (params.get("jumps")) {
  const check = fixtures.health.database.checks.find((c) => c.key === "statistics");
  const at = new Date();
  at.setDate(at.getDate() - 6);
  at.setHours(14, 0, 0, 0);
  const items = Array.from({ length: +params.get("jumps") }, (_, i) => ({
    statistic_id: i ? "sensor.meter_" + i : "sensor.energy_meter", metadata_id: i + 1, unit: i === 1 ? "m³" : "kWh",
    at: at.getTime() / 1000 - i * 40 * 86400, use: i ? 812.4 + i : 4812.3, hidden: false }));
  Object.assign(check, { status: "warning", values: { ...check.values, jumps: { items, count: items.length, hidden: 0 } } });
}
// the socket's subscriptions; __reconnect drops them all and fires "ready"
// as home-assistant-js-websocket does after it connected again
const listeners = {};
const subs = [];
window.__subs = subs;
window.__subFail = 0;
window.__reconnect = (failures = 0) => {
  window.__subFail = failures;
  for (const sub of subs) sub.active = false;
  for (const fn of listeners.ready || []) fn();
};
window.__listeners = listeners;
// what the panel's changes answer: enough for the flows, nothing is changed
const answers = {
  apply: { restart_required: false, packages_missing: false, blocked: null, backup: null, undo: null, status: fixtures.overview.data.recorder },
  clean: {
    freed: 0, results: {}, backup: null, undo: null,
    // the rows could not be saved first, and no full backup may stand in
    blocked: params.get("blockedundo")
      ? { reason: "undo_failed", detail: params.get("blockedundo") === "purge" ? "purge" : "no_space" }
      : null,
    errors: params.get("cleanerrors")
      ? ["stopped: too little free space for the next step", "backup rotation skipped, not every backup location answered: hassio.nas", "purge still running: 7 rows left", "something odd"]
      : [],
  },
  folder_browse: fixtures.folder_scan,
  // statistics created anew since the change: their old rows stay out
  undo: params.get("partialundo")
    ? { added: { states: 3, statistics: 0, events: 0 }, skipped: { states: 2, statistics: 0, events: 0 }, recreated: ["sensor.energy_meter"] }
    : { added: { states: 5, statistics: 0, events: 0 }, skipped: { states: 0, statistics: 0, events: 0 }, recreated: [] },
  subscribe: null,
  attribute_template: {
    yaml: ["template:", "  - sensor:", "      - name: Weather forecast blob (history)", "        unique_id: storage_manager_weather_forecast_blob_state", "        state: '{{ states(sensor.weather_forecast_blob) }}'"].join(String.fromCharCode(10)),
    entity_ids: ["sensor.weather_forecast_blob_history"], blocks: [], switch: [], taken: [], packages: true,
  },
  folder_scan_cancel: { cancelled: true },
  watch_enable: { enabled: ["sensor.garden_hub_link_quality"] },
  watch_dismiss: { dismissed: true },
  lean_template_setup: { entity_ids: ["sensor.weather_forecast_blob_history"], reloaded: true, restart_required: true, switch: [] },
  lean_template_remove: { entity_ids: ["sensor.weather_forecast_blob_history"], reloaded: true, restart_required: true, packages_missing: false },
};
window.__answers = answers;
window.__answers = answers;
// a folder scan that is running
if (params.get("scanning")) {
  const root = fixtures.folder_roots.roots[0].path;
  fixtures.folder_roots.scanning = root;
  fixtures.folder_roots.progress = { root, items: 48000, started: 0 };
}
// a lean copy set up earlier for the entity of the detail sheet
if (params.get("failoverview")) window.__failOverview = Number(params.get("failoverview"));
if (params.get("lean")) {
  fixtures.overview.data.lean_templates = {
    "sensor.weather_forecast_blob": { entity_ids: ["sensor.weather_forecast_blob_history"], attributes: [], created: "2026-11-28T10:00:00+00:00", excluded_by_us: true },
  };
}
// the include plan, worked out from the recorded entity list like the backend does
{
  const live = fixtures.entities.rows.filter((r) => !r.orphan && r.recorded);
  const kept = live.filter((r) => r.used !== "no");
  const dropped = live.filter((r) => r.used === "no").sort((a, b) => b.rows_24h - a.rows_24h);
  const all24 = live.reduce((a, r) => a + r.rows_24h, 0);
  const d24 = dropped.reduce((a, r) => a + r.rows_24h, 0);
  answers.include_plan = {
    recorded: live.length, include: kept.length, dropped: dropped.length,
    by_reason: { used: kept.filter((r) => r.used === "yes").length, statistics: 0, unknown: kept.filter((r) => r.used !== "yes").length },
    dropped_rows_24h: d24, dropped_share: all24 ? d24 / all24 : 0, dropped_bytes: dropped.reduce((a, r) => a + r.est_bytes, 0),
    biggest: dropped.slice(0, 15).map((r) => ({ entity_id: r.entity_id, name: r.name, rows_24h: r.rows_24h, est_bytes: r.est_bytes })),
    keep_statistics: true, uses_include: false, analysis_at: fixtures.entities.analysis_at,
    yaml: ["recorder:", "  include:", "    entities:", ...kept.map((r) => "      - " + r.entity_id).sort(), ""].join(String.fromCharCode(10)),
  };
}
const states = {};
for (const row of fixtures.entities.rows) states[row.entity_id] = { entity_id: row.entity_id, state: "1", attributes: { friendly_name: row.name } };
window.hass = {
  language: lang,
  locale: { language: lang },
  // the heatmap fixture is built in UTC hours: the server's zone
  config: { time_zone: "UTC" },
  states,
  localize: () => "",
  callService: async (domain, service, data) => {
    calls.push({ type: "service/" + domain + "." + service, data });
    // Home Assistant's own message when automatic backups have no location yet
    if (window.__noBackupAgents && domain === "backup") {
      throw { code: "home_assistant_error", message: "At least one available backup agent must be selected, got []" };
    }
  },
  themes: { darkMode: params.get("theme") === "dark" },
  callWS: async (msg) => {
    const type = msg.type.replace("storage_manager/", "");
    calls.push(msg);
    // a dropped connection: the next __drop calls fail as home-assistant-js-websocket does
    if (window.__drop > 0) {
      window.__drop -= 1;
      throw LOST;
    }
    // a command refused before it begins (another change runs, a reload): its short key
    if (window.__refuse?.[type]) {
      const message = window.__refuse[type];
      delete window.__refuse[type];
      throw { code: "storage_manager_error", message };
    }
    // the way to an app's page inside Home Assistant
    if (type === "supervisor/api") return msg.endpoint === "/ingress/session" ? { session: "s1" } : { ingress_url: "/api/hassio_ingress/page/" };
    // the overview fails (the database unreachable) the next __failOverview times
    if (type === "overview" && window.__failOverview > 0) {
      window.__failOverview -= 1;
      throw { code: "storage_manager_error", message: "database_unavailable" };
    }
    // Home Assistant is back, Storage Manager still starting
    if (window.__notReady > 0) {
      window.__notReady -= 1;
      throw { code: "unknown_command", message: "Unknown command." };
    }
    // the action runs, but its answer is lost on the way back; the history
    // entry carries the panel's request id, as the backend writes it
    const now = () => new Date().toISOString();
    if (window.__loseAnswer === type) {
      window.__loseAnswer = undefined;
      const action = { apply: "recorder_changes", clean: "cleanup", undo: "undo" }[type] || type;
      const details = window.__lostDetails || {};
      window.__lostDetails = undefined;
      fixtures.overview.history.unshift({ time: now(), action, freed_bytes: 0, details, request_id: msg.request_id });
      throw LOST;
    }
    // a restart cut the action short: the start logs it as interrupted
    if (window.__interruptAnswer === type) {
      window.__interruptAnswer = undefined;
      fixtures.overview.history.unshift({ time: now(), action: "interrupted", freed_bytes: 0, details: { interrupted_action: "cleanup" }, request_id: msg.request_id });
      throw LOST;
    }
    // the answer is lost, and the hourly retention logs an entry meanwhile
    if (window.__foreignEntry === type) {
      window.__foreignEntry = undefined;
      fixtures.overview.history.unshift({ time: now(), action: "purge_entities", freed_bytes: 0, details: {} });
      throw LOST;
    }
    // Home Assistant's own backup page (backup-setup.js); null: it does not answer
    if (msg.type.startsWith("backup/")) {
      const setup = window.__backup;
      if (!setup) throw { code: "unknown_command", message: "Unknown command." };
      if (msg.type === "backup/info") return { backups: setup.list || [] };
      if (msg.type === "backup/agents/info") return { agents: setup.agents };
      if (msg.type === "backup/config/info") return { config: structuredClone(setup.config) };
      if (msg.type === "backup/config/update") {
        if (setup.fail) throw { code: "home_assistant_error", message: setup.fail };
        Object.assign(setup.config.schedule, msg.schedule || {});
        Object.assign(setup.config.create_backup, msg.create_backup || {});
        if (msg.retention) setup.config.retention = msg.retention;
        for (const [id, change] of Object.entries(msg.agents || {})) setup.config.agents = { ...setup.config.agents, [id]: { ...setup.config.agents?.[id], ...change } };
        return {};
      }
    }
    // thinning out the local copies (backup-plan.js)
    if (type === "thinning_preview") {
      if (window.__thinHold) await window.__thinHold;
      const n = Math.max(0, 9 - msg.keep_daily);
      return {
        count: n, bytes: n * 1e9, only_here: msg.require_offsite ? 0 : Math.min(n, 2), held: false,
        backups: Array.from({ length: n }, (_, i) => ({ name: "Backup " + (i + 1), date: "2026-11-01T03:00:00+00:00" })),
      };
    }
    if (type === "thinning_set") {
      const { data, options } = fixtures.overview;
      data.backups.rotation_enabled = options.backup_rotation = msg.on;
      if (msg.on) data.backups.thinning_paused = false;
      for (const key of ["keep_daily", "keep_weekly", "keep_monthly", "require_offsite"]) if (key in msg) options[key] = msg[key];
      return { count: 0, bytes: 0, only_here: 0, held: false, backups: [] };
    }
    // one backup kept for good: as backups.plan_rotation tells it
    if (type === "keep_backup") {
      const b = fixtures.backups.plan.find((x) => x.backup_id === msg.backup_id);
      if (!b) throw { code: "home_assistant_error", message: "backup_gone" };
      if (msg.keep) Object.assign(b, { was: [b.reason, b.action], goes_unkept: b.action !== "keep", reason: "kept", action: "keep" });
      else [b.reason, b.action] = b.was || [b.reason, b.action];
      return structuredClone(fixtures.backups);
    }
    // small backups in between (small-backups.js)
    if (type.startsWith("small_backups")) {
      const small = (window.__small ??= {
        available: true, on: false, every: 4, keep: 12, database: false, agents: ["hassio.local"], addons: [],
        database_possible: true, database_addon: null,
        places: [{ id: "hassio.local", name: "local", local: true }, { id: "hassio.nas", name: "nas", local: false }],
        last: null, size: null, error: null, detail: null, failed_at: null,
      });
      if (type === "small_backups_set") {
        for (const key of ["on", "every", "keep", "database", "agents", "addons"]) if (key in msg) small[key] = msg[key];
      }
      if (type === "small_backups_run") {
        if (window.__smallFail) {
          Object.assign(small, { error: window.__smallFail, detail: "disk on fire", failed_at: new Date().toISOString() });
          throw { code: "home_assistant_error", message: "The backup failed" };
        }
        Object.assign(small, { last: new Date().toISOString(), size: 25e6, error: null, detail: null });
      }
      return structuredClone(small);
    }
    // one statistic kept forever (statistics_age.py)
    if (type === "statistic_forever") {
      const ret = fixtures.statistics_retention;
      ret.forever = msg.on ? [...new Set([...ret.forever, msg.statistic_id])] : ret.forever.filter((id) => id !== msg.statistic_id);
      if (!msg.on) ret.active = false;
      return structuredClone(ret);
    }
    // the settings: earlier states, a file, and loading one (settings_copy.py)
    if (type === "settings_states") return structuredClone({ states: window.__copyStates || [], loading: !!window.__copyLoading });
    if (type === "settings_export") {
      return { filename: "storage-manager-settings-2026-12-29.json", content: { type: "storage_manager_settings", format: 1, version: "2.2.0", saved_at: "2026-12-29T10:00:00+00:00", settings: {} } };
    }
    if (type === "settings_preview" || type === "settings_load") {
      if (msg.content && msg.content.type !== "storage_manager_settings") throw { code: "home_assistant_error", message: "settings_file_wrong" };
      if (window.__copyError) throw { code: "home_assistant_error", message: window.__copyError };
      const preview = {
        source: { kind: msg.state_id ? "state" : "file", at: 1798538400 }, changes: [], left_out: [], entities: 0, entity_ids: [], events: [], bytes: 0,
        safety: null, standard: null, backups: null, small: null, nightly_on: false, statistics_wait: false, token: "a".repeat(32), ...(window.__copyPreview || {}),
      };
      if (type === "settings_preview") return structuredClone(preview);
      if (window.__copyDelay) await new Promise((resolve) => setTimeout(resolve, window.__copyDelay));
      return structuredClone({ changed: false, blocked: null, undo: null, events_blocked: [], packages_missing: false, restart_required: false, ...(window.__copyResult?.changed ? { preview } : {}), ...(window.__copyResult || {}) });
    }
    // retention per event type
    if (type === "event_retention") {
      const ent = fixtures.entities;
      const shorter = msg.days && (!ent.event_retention?.[msg.event_type] || msg.days < ent.event_retention[msg.event_type]);
      const preview = { event_type: msg.event_type, days: msg.days ?? null, rows: shorter ? 1200 : 0, bytes: shorter ? 480000 : 0, safety: shorter ? fixtures.apply_preview.safety : null };
      if (msg.dry_run) return preview;
      if (window.__blockRules) return { ...preview, blocked: { reason: "corrupt", detail: "" }, event_retention: ent.event_retention || {} };
      ent.event_retention = { ...(ent.event_retention || {}) };
      if (msg.days) ent.event_retention[msg.event_type] = msg.days;
      else delete ent.event_retention[msg.event_type];
      return { ...preview, blocked: null, undo: shorter ? { id: "u-ev" } : null, event_retention: ent.event_retention };
    }
    // rules for a room, a device, a kind of sensor or an integration: what they reach, and set
    if (type === "group_rule") {
      const ent = fixtures.entities;
      const [kind, ref] = msg.key.split(":");
      const field = { device: "device_id", area: "area_id", class: "sensor_class", integration: "integration" }[kind];
      const members = ent.rows.filter((r) => !r.orphan && r[field] === ref);
      const days = (tier) => ({ drop: 0, excluded: 0 }[tier] ?? (tier ? Number(tier) : ent.keep_days));
      const own = members.filter((r) => r.tier !== "default" || r.excluded).map((r) => r.entity_id);
      const prot = members.filter((r) => msg.tier && !own.includes(r.entity_id) && days(msg.tier) < ent.keep_days && (r.advice?.used?.min_days || 0) > days(msg.tier)).map((r) => r.entity_id);
      const before = ent.group_rules?.[msg.key];
      const reached = members.filter((r) => !own.includes(r.entity_id) && !prot.includes(r.entity_id)).map((r) => r.entity_id);
      const shorter = reached.length > 0 && days(msg.tier) < days(before);
      const longer = days(msg.tier) > days(before);
      const forecast = { now: 9000000, before: 6000000, after: longer ? 306000000 : shorter ? 1800000 : 6000000 };
      const preview = {
        key: msg.key, tier: msg.tier ?? null, forecast, entities: msg.tier ? reached.length : 0, deletes: shorter ? reached.length : 0, own, longer: [], shorter: [], restart: false,
        protected: prot, waiting: [], bytes: shorter ? 2500000 : 0, by_tier: shorter ? { [days(msg.tier)]: reached } : {}, safety: shorter ? fixtures.apply_preview.safety : null, ...(window.__rulePreview || {}),
      };
      if (msg.dry_run) return preview;
      if (window.__blockRules) return { ...preview, blocked: { reason: "corrupt", detail: "" }, rules: ent.group_rules };
      ent.group_rules = { ...(ent.group_rules || {}) };
      if (msg.tier) ent.group_rules[msg.key] = msg.tier;
      else delete ent.group_rules[msg.key];
      for (const r of members) {
        r.rule = msg.tier ? msg.key : null;
        if (own.includes(r.entity_id)) continue;
        r.group = msg.tier ? { tier: msg.tier, rule: msg.key, protected: prot.includes(r.entity_id), unknown: false } : null;
      }
      return { ...preview, blocked: null, undo: shorter ? { id: "u-gr" } : null, rules: ent.group_rules };
    }
    if (type === "keep_lapsed") {
      for (const at of [fixtures.entities, fixtures.overview.data.recorder]) at.keep_longer.lapsed = [];
      return { ok: true };
    }
    // a statistic to a successor: candidates, then a preview, then the move
    if (type === "statistic_successors") {
      return { statistic_id: msg.statistic_id, unit: "kWh", items: [
        { entity_id: "sensor.energy_meter_new", name: "Energy meter (new)", score: 0.8 },
        { entity_id: "sensor.heat_pump_energy", name: "Heat pump energy", score: 0.4 },
      ] };
    }
    if (type === "move_statistic") {
      const merge = msg.target === "sensor.energy_meter_new";
      const preview = merge
        ? { statistic_id: msg.statistic_id, target: msg.target, mode: "merge", blocked: null, old: { rows: 8760 }, new: { rows: 120 }, adjustment: 15234.5, continuity: null, energy: true }
        : { statistic_id: msg.statistic_id, target: msg.target, mode: "merge", blocked: "overlap", old: { rows: 8760 }, new: { rows: 900 }, adjustment: 0 };
      if (msg.dry_run) return preview;
      return { ...preview, done: true, undo: { id: "9-move" } };
    }
    // a damaged database copy: which there are, what is in one, bring it back
    // InfluxDB: not connected at first; a test sets window.__influx to begin elsewhere
    if (type.startsWith("influx_")) {
      if (window.__influxFails) throw { code: "storage_manager_error", message: window.__influxFails };
      const now = Date.now() / 1000;
      const s = (window.__influx ??= {
        connected: false, sending: null, yaml: null, server: null, restart: false,
        sent: null, size: null, sparse: null, away_since: null, filling: false, filled: null,
        apps: [{ slug: "a0d7b954_influxdb", name: "InfluxDB", started: true, url: "http://a0d7b954-influxdb:8086" }],
        copy: { on: false, running: false, progress: null, copied_to: null, checked_at: null, hours: 0, statistics: 0, error: null, failed_since: null, first: now - 730 * 86400, since: null },
        choice: {
          mode: "all", entities: [], areas: [], labels: [], state: "all", own_filter: false, count: null, yaml: null,
          all_areas: [{ id: "kitchen", name: "Kitchen" }, { id: "cellar", name: "Cellar" }], all_labels: [{ id: "keep", name: "Keep for long" }],
        },
      });
      if (type.startsWith("influx_archive")) {
        const a = s.archive;
        const rows = (window.__archive ??= {
          "sensor.power": { on: false, bytes: 140e6, frees: 98e6, days: 3, why: null, worth: true, locked: null, checked: false, values: null, without: null, missing: null, problem: null, short: false },
          "light.hall": { on: false, bytes: 60e6, frees: 40e6, days: 3, why: null, worth: true, locked: null, checked: false, values: null, without: null, missing: null, problem: null, short: false },
          "sensor.dryer_left": { on: false, bytes: 20e6, frees: 5e6, days: 7, why: "dashboard", worth: false, locked: null, checked: false, values: null, without: null, missing: null, problem: null, short: false },
          "sensor.mean": { on: false, bytes: 9e6, frees: 0, days: null, why: "reader", worth: false, locked: null, checked: false, values: null, without: null, missing: null, problem: null, short: false },
          "sensor.off": { on: false, bytes: 1e6, frees: 0, days: null, why: null, worth: false, locked: "excluded", checked: false, values: null, without: null, missing: null, problem: null, short: false },
        });
        const on = Object.entries(rows).filter(([, r]) => r.on);
        const ready = on.filter(([, r]) => r.days && !r.problem);
        if (type === "influx_archive_switch") for (const id of msg.names) Object.assign(rows[id], { on: msg.on, checked: msg.on, values: msg.on ? 700000 : null, short: false });
        if (type === "influx_archive_shorten" && msg.dry_run) {
          const p = {
            days: msg.days, standard: 10, entities: ready.length, entity_ids: ready.map(([id]) => id), plan: Object.fromEntries(ready.map(([id, r]) => [id, Math.max(r.days, msg.days)])), longer: Object.fromEntries(ready.filter(([, r]) => r.days > msg.days).map(([id, r]) => [id, r.days])),
            bytes: 138e6, before: 200e6, values: 1400000, were_longer: Object.fromEntries(ready.filter(([, r]) => r.longer).map(([id, r]) => [id, r.longer])), without: 212, stays: Object.fromEntries(on.filter(([, r]) => !r.days).map(([id, r]) => [id, r.why])),
            no_statistics: ["light.hall"], dashboards: 12, keep: null, safety: window.__safety || { space: { ok: true, free: 50e9, needed: 1e9 }, backup: { action: "undo" } },
          };
          replayed("influx_archive_shorten", fields.influx_archive_shorten, [p]);
          return p;
        }
        if (type === "influx_archive_shorten") {
          const cut = Object.keys(msg.expect);
          for (const id of cut) rows[id].short = true;
          Object.assign(a, { days: msg.days, freed: 138e6, last: { at: now, entities: cut.length, left_out: 0, bytes: 138e6, undo: true, error: null, reason: null, rows_left: null } });
        }
        a.on = Object.values(rows).filter((r) => r.on).length;
        a.short = Object.values(rows).filter((r) => r.short).length;
        a.problems = Object.values(rows).filter((r) => r.on && r.problem).length;
        s.keep.archived = a.on;
        replayed("influx_archive.rows", Object.keys(fields.influx_archive.rows[0]), Object.values(rows));
        replayed("influx_archive.status", Object.keys(fields.influx_archive.status), [a]);
        return structuredClone(type === "influx_archive" ? { state: window.__archiveState || "ready", rows, status: a } : a);
      }
      // the list of what is sent: a filter in YAML with a domain and one entity named singly
      if (["influx_entities", "influx_switch", "influx_along"].includes(type)) {
        const row = (id, sent, why, more = {}) => ({ id, sent, why, ...more });
        const of = (device, rows) => rows.map((r) => ({ ...r, device, device_id: device.toLowerCase() }));
        const l = (window.__influxList ??= {
          state: s.connected ? "ready" : "not_connected", pending: false, error: null, analysed: true, own_filter: true, total: 0, sent: 0,
          auto: { kind: "some", yaml: ["sensor"], area_ids: [], label_ids: [], areas: [], labels: [] },
          patterns: [{ id: "sensor.strike_[0-9]*", example: "sensor.strike_48291", count: 127, share: 0.003, sent: true }],
          rows: [
            ...of("Meter", [row("climate.meter", true, "named", { locked: true }), row("switch.meter", false, "absent")]),
            ...of("Washer", [row("sensor.washer_power", true, "domain", { by: "sensor" }), row("binary_sensor.washer_door", false, "absent")]),
            ...of("Lamp", [row("light.lamp", false, "absent", { new: now - 3 * 86400 })]),
            ...of("Router", [row("sensor.router_uptime", true, "domain", { by: "sensor", hint: "noise", share: 0.18 })]),
            ...of("Phone", [row("sensor.phone_ssid", true, "named", { locked: true, hint: "repeats", share: 0.14 })]),
            ...of("Heating", Array.from({ length: 35 }, (_, i) => row("sensor.heating_" + (i + 10), true, "domain", { by: "sensor" }))),
            row("sun.sun", false, "absent"),
          ],
        });
        if (type === "influx_switch") {
          l.error = null;
          const was = (r) => r.first ?? (r.first = [r.sent, r.why]);
          const set = (r) => {
            if (!msg.names.includes(r.id)) return r;
            const [sent, why] = was(r);
            return { ...r, hint: msg.on ? r.hint : undefined, sent: msg.on, why: msg.on === sent ? why : msg.on ? "on" : "off", changed: msg.on !== sent, pending: "example" in r ? undefined : msg.on !== sent };
          };
          l.rows = l.rows.map(set);
          l.patterns = l.patterns.map(set);
        }
        if (type === "influx_along")
          Object.assign(l.auto, { area_ids: msg.areas, label_ids: msg.labels, areas: s.choice.all_areas.filter((a) => msg.areas.includes(a.id)).map((a) => a.name), labels: s.choice.all_labels.filter((a) => msg.labels.includes(a.id)).map((a) => a.name) });
        l.total = l.rows.length;
        l.sent = l.rows.filter((r) => r.sent).length;
        replayed("influx_entities", fields.influx_entities, [l]);
        // "first" is the replay's own note
        replayed("influx_entities.rows", [...fields.influx_entities_row, "first"], l.rows);
        return structuredClone(l);
      }
      if (type === "influx_probe") return { url: msg.url, version: "1.13.2", major: 1, needs: "password", ...window.__influxFound };
      if (type === "influx_setup" && !msg.url) {
        s.setup_running = true;
        s.setup = { steps: [...(msg.install ? ["install"] : []), "start", "connect"], after: msg.grafana ? ["install", "start", "source", "dashboard", "check"].slice(msg.grafana.install ? 0 : 2) : [], step: msg.install ? "install" : "start", error: null };
      }
      // at an address of its own; the tests also connect this way
      if (type === "influx_connect" || (type === "influx_setup" && msg.url)) {
        if (window.__influxMade) return Object.assign(s, window.__influxMade);
        (window.__grafana ??= {}).influx = true;
        s.connected = true;
        s.sending = true;
        s.server = { url: msg.url, database: msg.database, version: "1.13.2", keeps: null, keeps_known: true, error: null };
        s.sent = { count: 812, total: 812 };
        s.size = { bytes: 5.4 * 1024 ** 3, at: now, per_day: (1.9 * 1024 ** 3) / 365, per_year: 1.9 * 1024 ** 3 };
        s.sparse = {
          on: false, state: "ready", attributes: ["friendly_name", "icon", "device_class", "state_class"], expected: 0.63,
          before: (1.9 * 1024 ** 3) / 365, now: null, year: 1.9 * 1024 ** 3, year_less: 0.37 * 1.9 * 1024 ** 3, measured_at: now + 5 * 86400, yaml: "influxdb:\\n  precision: ms\\n",
        };
        s.keep = { possible: true, options: [7, 30, 90, 180, 365, 730, 1095, 1825], away: false, default: null, own: {}, archive: null, archive_options: [90, 180, 365, 730, 1095, 1825], archived: 0, paused: false, running: null, open: false, last: null };
        s.refused = { at: now - 3600, running: false, error: null, rows: [], ignored: [], healed: {}, ...window.__influxRefused };
        s.archive = { on: 0, short: 0, days: 3, options: [1, 3, 7], standard: 10, keep: null, from: null, freed: null, problems: 0, unchecked: 0, running: null, error: null, last: null, deadline: null };
        if (msg.copy) s.copy = { ...s.copy, on: true, running: true, progress: { done: 10, of: 49, from: now, at: now - 150 * 86400 } };
        return structuredClone(s);
      }
      if (type === "influx_choose" && msg.dry_run) return { entities: msg.mode === "all" ? 812 : 14, statistics: msg.mode === "all" ? 233 : 9 };
      if (type === "influx_choose") s.choice = { ...s.choice, mode: msg.mode, entities: msg.entities, areas: msg.areas, labels: msg.labels, state: "active", count: 14 };
      if (type === "influx_copy") s.copy = { ...s.copy, on: msg.on, running: msg.on };
      if (type === "influx_sparse") s.sparse = { ...s.sparse, on: msg.on };
      if (type === "influx_refused") {
        const r = s.refused;
        r.at = now;
        const has = (x) => x.reason === "attribute" && x.name === msg.attribute;
        if (msg.attribute) {
          r.ignored = r.ignored.filter((a) => a !== msg.attribute).concat(msg.out ? [msg.attribute] : []);
          r.healed = msg.out ? Object.fromEntries(r.rows.filter(has).map((x) => [x.id, { at: now, points: 1240, attribute: msg.attribute }])) : {};
          if (msg.out) r.rows = r.rows.filter((x) => !has(x));
        }
        replayed("influx_refused", fields.influx_refused, [r]);
        replayed("influx_refused.rows", fields.influx_refused_row, r.rows);
      }
      if (type === "influx_keep" && msg.dry_run) {
        return {
          points: 5120000, entities: 408, names: ["sensor.power", "light.hall"], size: 5.4 * 1024 ** 3, bytes: 3.5 * 1024 ** 3,
          uncovered: 0, uncovered_names: [], no_undo: null, shorter: true, all: false, copied: false, foreign: [], ...window.__influxGoes,
        };
      }
      if (type === "influx_keep") {
        if ("default" in msg) s.keep.default = msg.default;
        if ("archive" in msg) s.keep.archive = s.archive.keep = msg.archive;
        for (const [id, days] of Object.entries(msg.own || {})) {
          if (days === null) delete s.keep.own[id];
          else s.keep.own[id] = days;
        }
        s.keep.last = { at: now, points: window.__influxGoes?.points ?? 5120000, error: null, undo: !msg.final };
      }
      if (type === "influx_check") s.copy = { ...s.copy, running: true };
      return structuredClone(s);
    }
    if (type === "network_search") {
      if (window.__searchWait) await window.__searchWait;
      if (window.__searchFails) throw { code: "storage_manager_error", message: window.__searchFails };
      return { from: "192.0.2.1", to: "192.0.2.254", ports: msg.what === "influx" ? [8086, 8181] : [3000], found: window.__network?.[msg.what] || [] };
    }
    // Grafana: a test sets window.__grafana to begin elsewhere
    if (type.startsWith("grafana_")) {
      if (window.__grafanaFails) throw { code: "storage_manager_error", message: window.__grafanaFails };
      const g = (window.__grafana = {
        influx: false, supervised: true, job: null, running: false, ready: null, copy: false,
        found: { app: null, can_install: true, free: 48 * 1024 ** 3, other: null }, ...window.__grafana,
      });
      if (type === "grafana_probe") return { url: msg.url, version: "13.3.0" };
      if (type === "grafana_setup") {
        g.running = true;
        g.job = { before: [], steps: ["install", "start", "source", "dashboard", "check"], step: "start", error: null };
      }
      if (type === "grafana_remove") g.ready = null;
      return structuredClone({ ...g, ...(type === "grafana_remove" ? { left: false } : {}) });
    }
    if (type === "rescue_sources") {
      const day = 86400;
      // backups: a test that wants some sets window.__backups
      const backup = (b) => ({ kind: "backup", size: 2e9, short: null, until: null, need: 0, place: "backup.local", locked: false, ...b });
      return { begins: 1790823600 + 7200, free: 5e10, sources: [
        ...(msg.backups ? (window.__backups || []).map(backup) : []),
        { kind: "corrupt", name: "home-assistant_v2.db.corrupt.2026-10-01", size: 3e9, at: 1790823600, until: 1790823600 - 3600, short: 0, need: 7.5e8 },
        { kind: "file", name: "before-the-move.db", size: 1e9, at: 1790823600 - 19 * day, until: 1790823600 - 19 * day, short: 19, need: 2.5e8 },
      ], ...window.__sources };
    }
    if (type === "rescue_status") return { reading: "x", read: null, step: "read", share: 0.62, ...window.__rescueStep };
    if (type === "rescue_stop") {
      window.__rescueStopped = true;
      window.__rescueDone?.();
      return { reading: null, read: null, share: null };
    }
    if (type === "rescue_preview") {
      if (window.__rescueWait) await window.__rescueWait;
      if (window.__rescueStopped) {
        window.__rescueStopped = false;
        throw { code: "storage_manager_error", message: "rescue_stopped" };
      }
      if (window.__rescueKey && msg.key !== window.__rescueKey)
        throw { code: "storage_manager_error", message: msg.key ? "rescue_key_wrong" : "rescue_key_needed" };
      if (window.__rescueFails) throw { code: "storage_manager_error", message: window.__rescueFails };
      const last = msg.name.endsWith(".db") ? 1790823600 - 19 * 86400 : 1790823600;
      return { id: "0123456789abcdef", name: msg.name, statistics: 61, hours: 512345, meters: 12, energy: 4, first: 1704067200, last,
        items: ["energy_meter", ...Array.from({ length: 60 }, (_, i) => "meter_" + i)].map((x, i) => ({
          statistic_id: "sensor." + x, rows: 8400, first: 1704067200, last, meter: i < 12, energy: i < 4, converted: i < 2 })),
        timeline: [{ kind: "back", start: 1704067200, end: last }, ...(last < 1790823600 ? [{ kind: "gap", start: last, end: 1790823600 }] : []),
          { kind: "now", start: 1790823600, end: 1798790400 }],
        missing_days: last < 1790823600 ? 19 : 0,
        left: { bare: { count: 3, names: ["sensor.old_plug", "sensor.old_lamp", "sensor.old_fan"] }, old: { count: 1, names: ["sensor.meter_1"] } },
        converted: 2, olds: [], lost: 57, bad: 2, open_end: true, whole: false, need: 7e8, free: 5e10, ...window.__rescue };
    }
    if (type === "rescue_successors") return { items: (window.__successors || [])[msg.statistic_id] || [] };
    if (type === "rescue_assign") {
      if (window.__assignFails) throw { code: "storage_manager_error", message: "rescue_expired" };
      // what it finds out about each choice is the backend's work: a test says it
      const p = window.__rescue;
      const olds = p.olds.map(({ statistic_id, unit, meter, energy, hours, first, last, cost }) => ({
        statistic_id, unit, meter, energy, hours, first, last, cost, target: null, brought: 0,
        ...(msg.successors[statistic_id] ? { target: msg.successors[statistic_id], ...window.__found[statistic_id] } : {}) }));
      window.__rescue = { ...p, id: "fedcba9876543210", olds, hours: p.none && !olds.some((o) => o.brought) ? 0 : 524177 };
      return { name: msg.scan, statistics: 61, meters: 12, energy: 4, converted: 0, items: [], timeline: [], missing_days: 0, left: {}, lost: 0, bad: 0,
        open_end: false, whole: true, need: 7e8, free: 5e10, ...window.__rescue };
    }
    if (type.startsWith("meter_jump")) {
      const jumps = jumpsOf(fixtures.health.database.checks.find((c) => c.key === "statistics"));
      const j = jumps.items.find((x) => x.metadata_id === msg.metadata_id && x.at === msg.at);
      if (!j || window.__jumpGone) throw { code: "storage_manager_error", message: "jump_gone" };
      const count = () => Object.assign(jumps, { count: jumps.items.filter((x) => !x.hidden).length, hidden: jumps.items.filter((x) => x.hidden).length });
      if (type === "meter_jump_hide") {
        j.hidden = msg.hidden;
        count();
        return structuredClone(fixtures.health);
      }
      if (type === "meter_jump_correct") {
        if (window.__jumpBlocked) return { blocked: "undo_failed", detail: "no_space" };
        jumps.items.splice(jumps.items.indexOf(j), 1);
        count();
        return { undo: { id: "9-jump" } };
      }
      const then = [0.4, 0.3, 0.6, 1.1, 0.9, 0.7, 0.5, 0.8, 1.4, 1.2, 0.6, 0.4];
      return { ...j, hours: then.map((v, i) => ({ start: j.at + (i - 6) * 3600, now: i === 6 ? j.use : v, then: v })),
        day_now: 4824.6, day_then: 12.3, cost: { statistic_id: "sensor.energy_meter_cost", unit: "EUR", now: 1444.2, then: 3.69 }, ...window.__jump };
    }
    if (type === "rescue_statistics") {
      return { done: true, statistics: 61, hours: 512345, changed: 0, undo: { id: "9-rescue" }, ...window.__rescued };
    }
    // the whole activity: the overview's latest and what came before
    if (type === "history") {
      return structuredClone({ history: [...fixtures.overview.history, ...(window.__olderHistory || [])], undo_available: fixtures.overview.undo_available });
    }
    // a cleanup that runs until the test lets it finish
    if (type === "clean" && window.__holdClean) {
      await new Promise((resolve) => (window.__releaseClean = resolve));
    }
    // who wrote in the asked period: the recorded day, scaled to its length;
    // Storage Manager's own entities under their English names
    if (type === "writers" && msg.start != null && msg.end != null) {
      const w = structuredClone(fixtures.writers);
      let share = Math.min(Math.max((msg.end - msg.start) / (w.end - w.start), 0), 1);
      // an hour of the heatmap: the list adds up to what its cell says
      const cell = fixtures.write_heatmap?.days.flatMap((d) => d.starts.map((st, i) => [st, d.hours[i]])).find(([st]) => st === msg.start);
      // the storm in the busiest hour is one noisy sensor, the rest writes as usual
      let storm = 0;
      if (cell && cell[1] && msg.end - msg.start === 3600) {
        const recorded = w.states.reduce((a, r) => a + r.rows, 0) || 1;
        storm = cell[1] > 5000 ? 5000 : 0;
        share = (cell[1] - storm) / recorded;
      }
      const scale = (rows) => rows.map((r) => ({ ...r, rows: Math.max(Math.round(r.rows * share), 1), bytes: Math.max(Math.round(r.bytes * share), 1) }));
      const EN = {
        storage_manager_freier_speicher: "storage_manager_free_disk_space", storage_manager_datenbankgrosse: "storage_manager_database_size",
        storage_manager_freigebbar: "storage_manager_reclaimable", storage_manager_insgesamt_freigegeben: "storage_manager_freed_in_total",
        storage_manager_speicher_belegt: "storage_manager_disk_used", storage_manager_datenbank_analysieren: "storage_manager_analyze_database",
        storage_manager_datenbank_neu_packen: "storage_manager_make_database_file_smaller", storage_manager_sicher_aufraumen: "storage_manager_safe_cleanup",
        storage_manager_lokale_backups: "storage_manager_local_backups", storage_manager_tage_bis_voll: "storage_manager_days_until_full",
      };
      const english = (r) => {
        const [domain, object] = r.entity_id.split(".");
        if (!EN[object]) return r;
        const name = EN[object].replace("storage_manager_", "Storage Manager ").replace(/_/g, " ").replace(/^lux/, "Lux");
        return { ...r, entity_id: domain + "." + EN[object], name };
      };
      let states = scale(w.states).map(english);
      if (storm) {
        states = states.map((r) => (r.entity_id === "sensor.noisy_power" ? { ...r, rows: r.rows + storm, bytes: r.bytes + Math.round((r.bytes / r.rows) * storm) } : r));
        states.sort((x, y) => y.rows - x.rows);
      }
      return { ...w, start: msg.start, end: msg.end, states, events: scale(w.events) };
    }
    if (type === "hide_unseen") {
      const data = fixtures.overview.data;
      data.usage_unseen = (data.usage_unseen || []).filter((n) => !msg.names.includes(n));
      return { hidden: msg.names };
    }
    if (type in fixtures) return structuredClone(fixtures[type]);
    if (type in answers) return structuredClone(answers[type]);
    throw new Error("no fixture for " + type);
  },
  connection: {
    addEventListener: (event, fn) => (listeners[event] ||= []).push(fn),
    removeEventListener: (event, fn) => {
      listeners[event] = (listeners[event] || []).filter((x) => x !== fn);
    },
    // fails while window.__subFail > 0, as a Home Assistant that is still
    // starting answers before Storage Manager registered its commands
    subscribeMessage: async (callback, msg, options) => {
      if (window.__subFail > 0) {
        window.__subFail -= 1;
        throw { code: "unknown_command", message: "Unknown command." };
      }
      const sub = { type: msg.type, options, active: true, callback };
      subs.push(sub);
      return async () => {
        sub.active = false;
      };
    },
  },
};
await import("/panel.js?v=1");
const panel = document.createElement("storage-manager-panel");
panel.hass = window.hass;
panel.narrow = innerWidth < 870;
panel.route = { path: "" };
panel.panel = { config: {} };
document.body.appendChild(panel);
// the page "Long-term data" with every line of it open, also as it is called while something is wrong
window.__longterm = async () => {
  const host = document.querySelector("storage-manager-panel");
  await host._openLongterm();
  for (const key of ["influx-list", "influx-copy", "influx-copy:error", "influx-setup", "influx-setup:look", "influx-archive", "influx-archive:look", "grafana", "grafana:look"])
    host._setFold(key, true, false);
  await host.updateComplete;
};
window.__ready = true;
</script></body></html>`;

export async function startServer() {
  const bundle = await readFile(BUNDLE);
  const fixtures = await readFile(FIXTURES);
  const fields = await readFile(FIELDS);
  const server = createServer((req, res) => {
    const path = new URL(req.url, "http://x").pathname;
    if (path === "/panel.js") {
      res.writeHead(200, { "content-type": "text/javascript" });
      res.end(bundle);
    } else if (/^\/[\w-]+\.js$/.test(path)) {
      // chunks the bundle imports (languages): next to /panel.js, as in
      // Home Assistant next to the panel
      readFile(BUILD + path.slice(1)).then(
        (chunk) => {
          res.writeHead(200, { "content-type": "text/javascript" });
          res.end(chunk);
        },
        () => {
          res.writeHead(404);
          res.end();
        },
      );
    } else if (path === "/fields.json") {
      res.writeHead(200, { "content-type": "application/json" });
      res.end(fields);
    } else if (path === "/fixtures.json") {
      res.writeHead(200, { "content-type": "application/json" });
      res.end(fixtures);
    } else {
      res.writeHead(200, { "content-type": "text/html" });
      res.end(PAGE);
    }
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const { port } = server.address();
  return { url: `http://127.0.0.1:${port}/`, close: () => new Promise((r) => server.close(r)) };
}
