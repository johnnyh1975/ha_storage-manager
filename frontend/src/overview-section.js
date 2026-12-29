// The overview: what can be freed, the disk by area next to the forecast, the
// database next to the apps, the folders next to the latest actions.
import { html, svg, nothing } from "lit";
import { bytes, clock, dateTime, percent } from "./format.js";
import { before } from "./util.js";

const LATEST = 3; // the three latest actions; the rest is in the activity
const APPS = 3; // the three biggest apps; the rest opens with a click
const UNDO_DAYS = 14; // how long an undo file is kept (undo.KEEP_DAYS)
// what the backend adds up under "reclaimable"; other cleanups are suggestions without a sum
const COUNTED = new Set(["files", "backups", "orphans", "unused_attributes", "repack"]);
const HISTORY_ICONS = {
  cleanup: "mdi:broom",
  undo: "mdi:undo",
  undo_failed: "mdi:undo",
  lean_template: "mdi:content-copy",
  rename_followed: "mdi:rename-outline",
  rename_leftover: "mdi:rename-outline",
  retention: "mdi:calendar-clock",
  retention_run: "mdi:calendar-clock",
  event_retention: "mdi:calendar-clock",
  event_retention_run: "mdi:calendar-clock",
  statistics_retention: "mdi:calendar-clock",
  group_rule: "mdi:shape-outline",
  auto_rules: "mdi:shape-outline",
  recorder_changes: "mdi:database-cog-outline",
  settings_loaded: "mdi:content-save-cog-outline",
  small_backups: "mdi:backup-restore",
  backup_series: "mdi:backup-restore",
  disable_dead: "mdi:power-plug-off-outline",
  enable_dead: "mdi:power-plug-outline",
  statistic_moved: "mdi:chart-line",
  statistics_rescued: "mdi:chart-line",
  statistics_on: "mdi:chart-line",
  statistics_age: "mdi:chart-line",
  statistics_forever: "mdi:chart-line",
  purge_entities: "mdi:trash-can-outline",
  interrupted: "mdi:alert-outline",
};
const MIB = 1024 * 1024;
const DAY_MS = 86400000;
export const CATEGORY_COLORS = {
  homeassistant: "var(--sm-c1)",
  apps_data: "var(--sm-c2)",
  apps_config: "var(--sm-c6)",
  backup: "var(--sm-c4)",
  media: "var(--sm-c3)",
  share: "var(--sm-c5)",
  ssl: "var(--sm-c6)",
  system: "var(--sm-c7)",
  // measured by Storage Manager itself, without the Supervisor
  database: "var(--sm-c1)",
  config: "var(--sm-c6)",
  backups: "var(--sm-c4)",
  other: "var(--sm-c7)",
};

export const OverviewSection = (Base) =>
  class extends Base {
    _renderOverview() {
      const t = this.t;
      const { data } = this._overview;
      return html`
        <h1 class="sr-only">${t("tab_overview")}</h1>
        ${this._renderDamaged()}
        ${this._renderEmergency()}
        ${this._renderPostDisable()}
        ${this._renderFirstRun(data)}
        ${this._renderFree(data)}
        <div class="ov-grid">
          ${this._renderDiskCard(data)}
          ${this._renderForecast(data)}
        </div>
        ${this._renderRest(data)}
      `;
    }

    /** The database next to the apps, the folders next to the latest actions; without apps the folders move up. */
    _renderRest(data) {
      const db = this._renderDbCard(data);
      const apps = this._renderAddons();
      const latest = this._renderLatest(data);
      const folders = html`<sm-folder-explorer .host=${this} .busy=${this._working} .folder=${this._folder} .folders=${this._folders}></sm-folder-explorer>`;
      // an open folder needs the width for its map
      const wide = this._folder ? "one" : "";
      return apps === nothing
        ? html`<div class="ov-grid ${wide}">${db}${folders}</div>${latest}`
        : html`<div class="ov-grid">${db}${apps}</div><div class="ov-grid ${wide}">${folders}${latest}</div>`;
    }

    /**
     * The first visit: the own analysis has not run yet. Say what is already
     * there, what follows, and that the page may be left meanwhile.
     */
    _renderFirstRun(data) {
      const db = data.database || {};
      if (db.analysis_at) return nothing;
      const t = this.t;
      const running = !!db.analysis_running;
      return html`<section class="card first-run" aria-labelledby="first-run-title">
        <h2 id="first-run-title">${t(running ? "first_run_title" : "first_run_idle_title")}</h2>
        <p>${t(running ? "first_run_body" : "first_run_idle_body")}</p>
        ${running
          ? this._renderAnalysisProgress(db)
          : html`<button class="btn primary" ?disabled=${!!this._working} @click=${() => this._analyze()}>${t("first_run_start")}</button>`}
      </section>`;
    }

    // ------------------------------------------------------------ the disk

    /**
     * The disk by area. The Supervisor names its areas; without it Storage Manager
     * names what it measures itself, and the rest lies outside Home Assistant.
     */
    _segments(data) {
      const d = data.disk;
      const t = this.t;
      const out = [];
      const add = (id, label, size, go = null) => {
        if (size > 0) out.push({ id, label, bytes: size, share: size / d.total, color: CATEGORY_COLORS[id] || "var(--sm-c7)", go });
      };
      const children = data.breakdown?.children;
      if (children?.length) {
        for (const c of children) {
          const label = t(`cat_${c.id}`) !== `cat_${c.id}` ? t(`cat_${c.id}`) : c.label || c.id;
          add(c.id, label, c.used_bytes || 0, this._categoryJump(c.id));
        }
      } else {
        const db = data.database?.dialect === "sqlite" ? data.database?.size || 0 : 0;
        const local = data.backups?.local_total || 0;
        const config = data.files?.config_dir_bytes || 0;
        add("database", t("seg_database"), db, () => this._setTab("database"));
        add("backups", t("seg_backups"), local, () => this._setTab("backups"));
        // the database file and the local backups live in the config folder
        if (config) add("config", t("seg_config"), Math.max(config - db - local, 0));
        // before the first file scan the config folder is unknown: the rest is not "outside" yet
        add("other", t(config ? "seg_other" : "seg_unmeasured"), Math.max(d.used - Math.max(config, db + local), 0));
      }
      if (!out.length) add("other", t("used_cap"), d.used);
      out.sort((a, b) => b.bytes - a.bytes);
      return out;
    }

    _renderDiskCard(data) {
      const t = this.t;
      const d = data.disk;
      const segments = this._segments(data);
      const supervised = !!data.breakdown?.children?.length;
      const low = 100 - d.percent_used < this._overview.options.low_space_percent;
      return html`<section class="card hero disk" aria-labelledby="ov-disk">
        <h2 class="sr-only" id="ov-disk">${t("ov_disk_title")}</h2>
        <div class="disk-head">
          <div>
            <button class="big linklike" aria-label=${t("free_jump", { free: bytes(d.free, this.lang) })}
              @click=${() => this._jumpReclaim()}>${bytes(d.free, this.lang)}</button>
            <div class="muted">${t("ov_free_of", { total: bytes(d.total, this.lang) })}</div>
          </div>
          <div class="used ${low ? "low" : ""}">${percent(d.percent_used / 100, this.lang)} ${t("used")}</div>
        </div>
        <div class="diskbar" aria-hidden="true">
          ${segments.map((s) => html`<div style="width:${Math.max(s.share * 100, 0.6)}%;background:${s.color}"></div>`)}
          <div class="free" style="width:${Math.max((d.free / d.total) * 100, 0.6)}%"></div>
        </div>
        <ul class="disk-legend" aria-label=${t("ov_disk_parts")}>
          ${segments.map((s) => html`<li><span class="dot" style="background:${s.color}" aria-hidden="true"></span>
            ${s.go ? html`<button class="linklike" @click=${s.go}>${s.label}</button>` : html`<span>${s.label}</span>`}
            <span class="spacer"></span><span class="num">${bytes(s.bytes, this.lang)}</span></li>`)}
          <li><span class="dot free" aria-hidden="true"></span><span>${t("cat_free")}</span>
            <span class="spacer"></span><span class="num">${bytes(d.free, this.lang)}</span></li>
        </ul>
        ${supervised ? nothing : html`<p class="muted small">${t("ov_measured_note")}</p>`}
      </section>`;
    }

    /** Where a category of the disk is looked after (or nowhere). */
    _categoryJump(id) {
      if (id === "backup") return () => this._setTab("backups");
      if (id === "homeassistant") return () => this._setTab("database");
      if (id === "media" || id === "share") return () => this._showFolder(id);
      if (id === "apps_data" || id === "apps_config") return () => this._showAddons();
      return null;
    }

    // ------------------------------------------------------------ the forecast

    /** A day from now, as a date: a range of dates needs no plural forms. Years away, the year says enough. */
    _when(days) {
      const at = new Date(Date.now() + days * DAY_MS);
      if (days >= 730) return String(at.getFullYear());
      // Polish needs the month's genitive after "około": a month standing alone is
      // nominative ("styczeń"), so the month is given as a number there ("01.2029")
      const monthOnly = this.lang.startsWith("pl") ? { month: "2-digit", year: "numeric" } : { month: "long", year: "numeric" };
      const opts = days < 60 ? { day: "numeric", month: "long" } : monthOnly;
      return at.toLocaleDateString(this.lang, opts);
    }

    /** From one day to another, or around one when both read the same. */
    _whenRange(key, atKey, lo, hi) {
      const from = this._when(lo);
      const to = this._when(hi);
      return from === to ? this.t(atKey, { at: from }) : this.t(key, { from, to });
    }

    /** What the forecast says, in sentences: drawn as lines, read as text. */
    _forecastText(data) {
      const t = this.t;
      const fc = data.forecast;
      const gain = data.reclaimable?.total || 0;
      const g = fc.growth_per_day;
      if (g === null) return null;
      const lo = fc.days_full_min ?? fc.days_until_full;
      const hi = fc.days_full_max;
      let today;
      if (g <= MIB) today = t("fc_today_flat");
      else if (hi != null) today = this._whenRange("fc_today_range", "fc_today_at", lo, Math.max(lo, hi));
      else today = t("fc_today_from", { from: this._when(lo) });
      // a gain under one percent of the free space would draw the same line twice
      const after = g > MIB && gain > data.disk.free * 0.01 ? this._afterText(fc, data.disk.free + gain) : null;
      return { today, after };
    }

    _afterText(fc, start) {
      const g = fc.growth_per_day;
      const lo = start / Math.max(fc.growth_high ?? g, g);
      const slow = fc.growth_low ?? g;
      if (slow <= MIB) return this.t("fc_after_from", { from: this._when(lo) });
      return this._whenRange("fc_after_range", "fc_after", lo, start / slow);
    }

    _renderForecast(data) {
      const t = this.t;
      const fc = data.forecast;
      const text = this._forecastText(data);
      const growth = fc.growth_per_day;
      const growing = growth !== null && growth > MIB;
      return html`<section class="card forecast" aria-labelledby="ov-fc">
        <div class="row"><h2 id="ov-fc" style="margin:0">${t("fc_title")}</h2><span class="spacer"></span>
          ${fc.span_days ? html`<span class="muted small">${t("fc_measured", { days: Math.round(fc.span_days) })}</span>` : nothing}</div>
        ${!text
          ? html`<p class="muted">${t("growth_unknown")}</p>`
          : html`${this._forecastChart(data, text)}
            <ul class="fc-legend">
              <li><span class="key today" aria-hidden="true"></span>${text.today}</li>
              ${text.after ? html`<li><span class="key after" aria-hidden="true"></span>${text.after}</li>` : nothing}
            </ul>
            <p class="muted small" style="margin:0">${growing
              ? t("growth_ok", { growth: bytes(growth, this.lang) })
              : t("growth_none")}${growing && this._dbExplainsGrowth(growth)
              ? html` <button class="linklike small" @click=${() => this._showWriters()}>${t("growth_causes")} <span aria-hidden="true">›</span></button>`
              : nothing}</p>`}
      </section>`;
    }

    /** Days the chart shows: a little past the latest full day, at least a month, at most three years. */
    _forecastSpan(data) {
      const fc = data.forecast;
      const g = Math.max(fc.growth_per_day || 0, 0);
      const reach = data.disk.free + (data.reclaimable?.total || 0);
      const ends = [g, Math.max(fc.growth_low ?? g, 0), Math.max(fc.growth_high ?? g, 0)].filter((x) => x > MIB).map((x) => reach / x);
      return Math.min(Math.max(ends.length ? Math.max(...ends) * 1.1 : 365, 30), 1095);
    }

    /** Whether the database grows enough to be worth naming as a cause of the disk growth. */
    _dbExplainsGrowth(diskGrowth) {
      const db = (this._health?.database?.checks || []).find((c) => c.key === "growth")?.values?.per_day;
      return db == null || db >= diskGrowth * 0.25;
    }

    _forecastChart(data, text) {
      const t = this.t;
      const fc = data.forecast;
      const free = data.disk.free;
      const gain = data.reclaimable?.total || 0;
      const g = Math.max(fc.growth_per_day || 0, 0);
      const gl = Math.max(fc.growth_low ?? g, 0);
      const gh = Math.max(fc.growth_high ?? g, 0);
      const span = this._forecastSpan(data);
      // a phone gets a narrower box, so the labels keep their size instead of shrinking with it
      const W = this.narrow ? 360 : 560;
      const H = this.narrow ? 220 : 200;
      const L = 56;
      const T = 10;
      const PW = W - L - 12;
      const PH = H - T - 26;
      const top = (free + gain) * 1.05 || 1;
      const x = (day) => L + (day / span) * PW;
      const y = (v) => T + (1 - v / top) * PH;
      // where a line of this start and growth ends inside the chart
      const end = (start, growth) => {
        const zero = growth > 0 ? start / growth : Infinity;
        return zero < span ? [zero, 0] : [span, start - growth * span];
      };
      const pt = ([day, v]) => `${x(day).toFixed(1)},${y(v).toFixed(1)}`;
      const eHigh = end(free, gh);
      const eLow = end(free, gl);
      const band = [[0, free], eHigh, ...(eHigh[1] === 0 && eLow[1] > 0 ? [[span, 0]] : []), eLow];
      const parts = this.narrow ? 2 : 3;
      const ticks = Array.from({ length: parts + 1 }, (_, i) => (span * i) / parts);
      return html`<svg class="fc-chart" viewBox="0 0 ${W} ${H}" role="img"
        aria-label=${[text.today, text.after].filter(Boolean).join(". ")}>
        ${[0, 0.5, 1].map((f) => svg`<line class="grid" x1=${L} x2=${W - 12} y1=${y(top * f)} y2=${y(top * f)}></line>
          <text class="ax" x=${L - 6} y=${y(top * f) + 4} text-anchor="end">${bytes(top * f, this.lang)}</text>`)}
        ${ticks.map((day, i) => svg`<text class="ax" x=${x(day)} y=${H - 6} text-anchor=${i === 0 ? "start" : i === parts ? "end" : "middle"}>${i === 0
          ? t("fc_now")
          : new Date(Date.now() + day * DAY_MS).toLocaleDateString(this.lang, span > 400 ? { year: "numeric" } : { month: "short", year: "numeric" })}</text>`)}
        ${gh !== gl ? svg`<polygon class="band" points=${band.map(pt).join(" ")}></polygon>` : nothing}
        <line class="today" x1=${x(0)} y1=${y(free)} x2=${x(end(free, g)[0])} y2=${y(end(free, g)[1])}></line>
        ${text.after
          ? svg`<line class="after" x1=${x(0)} y1=${y(free + gain)} x2=${x(end(free + gain, g)[0])} y2=${y(end(free + gain, g)[1])}></line>`
          : nothing}
      </svg>`;
    }

    // ------------------------------------------------------------ what can be freed

    /** What can go, as one bar: how much goes for good, comes back, or costs nothing. */
    _renderFree(data) {
      const t = this.t;
      const r = data.reclaimable;
      const o = this._overview.options;
      const damaged = this._dbDamaged();
      const low = 100 - data.disk.percent_used < o.low_space_percent;
      const days = data.forecast.days_until_full;
      const soon = days !== null && days < o.forecast_warning_days;
      const parts = this._freeParts(data, damaged);
      const total = parts.reduce((a, p) => a + (p.key === "plan" ? 0 : p.bytes), 0);
      const plan = parts.find((p) => p.key === "plan");
      const unknown = r.unknown || [];
      // steps without a sum of their own: named by their number, the list is in Cleanup
      const more = (this._overview.recommendations || []).filter((x) => x.id !== "retention" && !(x.action === "clean" && (x.targets || []).every((y) => COUNTED.has(y)))).length;
      const analyzed = !!data.database?.analysis_at;
      const wellKept = !low && !soon && !total && !plan && !unknown.length && !more && !damaged && analyzed
        && !this._healthNotes().length && !["warning", "error"].includes(this._health?.backups?.status);
      if (wellKept)
        return html`<section class="card free" id="reclaim" tabindex="-1" aria-labelledby="ov-free">
          <div class="free-ok"><ha-icon icon="mdi:check-circle-outline"></ha-icon>
            <div><h2 id="ov-free">${t("free_ok_title")}</h2><div class="muted small">${t("free_ok")}</div></div></div>
        </section>`;
      const title = total ? t("free_title", { bytes: bytes(total, this.lang) })
        : plan ? t("free_title_later", { bytes: bytes(plan.bytes, this.lang) })
        : t("free_none_title");
      const why = low ? t("free_low") : soon ? t("forecast_banner", { days: Math.round(days) }) : "";
      const then = damaged ? t("reclaim_none_damaged")
        : total || plan ? t("free_safe")
        : unknown.length && !low ? t("reclaim_pending")
        : low ? t(analyzed ? "free_low_rules" : "free_low_unknown") : "";
      const rules = !total && !damaged && (plan || (low && analyzed));
      // the emergency and the first visit have the page's main action
      const main = this._emergency?.active || (!analyzed && !data.database?.analysis_running) ? "btn" : "btn primary";
      return html`<section class="card free" id="reclaim" tabindex="-1" aria-labelledby="ov-free">
        <div class="free-head">
          <div><h2 id="ov-free">${title}</h2>
            ${why || then ? html`<p class="muted small">${[why, then].filter(Boolean).join(" ")}</p>` : nothing}</div>
          ${total || rules
            ? html`<button class="${main} free-go" @click=${() => this._setTab(total ? "cleanup" : "rules")}>${t(total ? "free_go" : "free_go_rules")}</button>`
            : nothing}
        </div>
        ${parts.length > 1
          ? html`<div class="free-bar" aria-hidden="true">${parts.map((p) => html`<i class=${p.key} style="flex-grow:${p.bytes}"></i>`)}</div>`
          : nothing}
        ${parts.length
          ? html`<ul class="free-parts">${parts.map((p) => html`<li>
              <i class="key ${p.key}" aria-hidden="true"></i>
              <div class="txt"><div class="t"><span>${p.title}</span><b>${bytes(p.bytes, this.lang)}</b></div>
                <div class="muted small">${p.text}</div></div>
              ${p.key === "plan" && total ? html`<button class="btn" @click=${() => this._goTo("inbox")}>${t("tab_rules")}</button>` : nothing}
            </li>`)}</ul>`
          : nothing}
        ${more
          ? html`<button class="linklike small" @click=${() => this._setTab("cleanup")}>${t("free_more", { n: more })} <span aria-hidden="true">›</span></button>`
          : nothing}
        ${unknown.length
          ? html`<p class="muted small">${t("reclaim_unknown", { parts: unknown.map((p) => t(`part_${p}`)).join(", ") })}</p>`
          : nothing}
      </section>`;
    }

    /** The parts of what can go. With a damaged database only the files: an older backup may hold the last healthy one. */
    _freeParts(data, damaged) {
      const t = this.t;
      const r = data.reclaimable;
      const out = [];
      const add = (key, title, size, text) => {
        if (size > 0) out.push({ key, title, bytes: size, text });
      };
      const names = (...x) => x.filter(([size]) => size > 0).map(([, key]) => t(key)).join(" · ");
      const backups = damaged ? 0 : r.backups || 0;
      add("good", t("free_good"), (r.files || 0) + backups, names([backups, "free_backups"], [r.files, "free_files"]));
      if (damaged) return out;
      // deleted history only comes back when the targeted backup saves it first
      const back = this._overview.options.targeted_backup;
      const later = data.database?.dialect === "sqlite" ? ` ${t("free_disk_later")}` : "";
      add(back ? "back" : "dbgood", back ? t("free_back", { days: UNDO_DAYS }) : t("free_db_good"), r.orphans || 0, `${t("free_orphans")}.${later}`);
      add("plain", t("free_plain"), (r.unused_attributes || 0) + (r.repack || 0), names([r.repack, "free_repack"], [r.unused_attributes, "free_attributes"]));
      const plan = data.retention_potential;
      add("plan", t("free_plan"), plan?.bytes || 0, t("free_plan_n", { n: plan?.count ?? 0 }));
      return out;
    }

    // ------------------------------------------------------------ database and latest

    /** A line that leads somewhere: icon, what, and the number. */
    _ovRow({ icon, title, text, value, warn = false, go }) {
      return html`<button class="ov-row ${warn ? "warn" : ""}" @click=${go}>
        <ha-icon icon=${icon}></ha-icon>
        <span class="txt"><span class="t">${title}</span> <span class="muted small">${text}</span></span>
        ${value ? html`<b class="num">${value}</b>` : nothing}<span class="go" aria-hidden="true">›</span></button>`;
    }

    _renderDbCard(data) {
      const t = this.t;
      const db = data.database || {};
      if (db.size == null) return nothing;
      const growth = (this._health?.database?.checks || []).find((c) => c.key === "growth")?.values?.per_day;
      const top = this._biggestIntegration();
      const notes = this._healthNotes();
      const open = () => this._setTab("database");
      return html`<section class="card dbcard" aria-labelledby="ov-db">
        <h2 id="ov-db">${t("seg_database")}</h2>
        ${this._ovRow({
          icon: "mdi:database-outline",
          title: bytes(db.size, this.lang),
          text: growth ? t("dbc_growing", { growth: bytes(growth, this.lang) }) : t("dbc_keeps", { days: db.keep_days }),
          go: open,
        })}
        ${top ? this._ovRow({ icon: "mdi:shape-outline", title: top.name, text: t("dbc_top", { n: top.n }), value: bytes(top.bytes, this.lang), go: open }) : nothing}
        ${notes.length
          ? this._ovRow({ icon: "mdi:alert", warn: true, title: t("dbc_notes", { n: notes.length }), text: notes.map((c) => t(`check_${c.key}`)).join(", "), go: () => this._goTo("health") })
          : nothing}
      </section>`;
    }

    _biggestIntegration() {
      const rows = this._entities?.rows;
      if (!rows?.length) return null;
      const sums = new Map();
      for (const r of rows) {
        if (r.orphan) continue;
        const key = r.integration || r.domain;
        const s = sums.get(key) || { key, bytes: 0, n: 0 };
        s.bytes += r.est_bytes || 0;
        s.n += 1;
        sums.set(key, s);
      }
      const best = [...sums.values()].sort((a, b) => b.bytes - a.bytes)[0];
      return best?.bytes ? { name: this._integrationName(best.key), bytes: best.bytes, n: best.n } : null;
    }

    // ------------------------------------------------------------ the apps

    _renderAddons() {
      const t = this.t;
      const a = this._overview.data.addons;
      if (!a || !(a.items.length || a.leftovers.length)) return nothing;
      const title = t(before(this.hass?.config?.version, 2026, 2) ? "addons_title_old" : "addons_title");
      const max = Math.max(1, ...a.items.map((x) => x.total), ...a.leftovers.map((x) => x.total));
      const all = this._foldOpen("addons:all", false);
      const items = all ? a.items : (a.measured ? a.items.filter((x) => x.total > 0) : a.items).slice(0, APPS);
      const split = (x) => (all && a.measured ? html`<div class="muted small addon-split">${t("addons_split", { data: bytes(x.data, this.lang), config: bytes(x.config, this.lang) })}</div>` : nothing);
      return html`<section class="card apps" id="addons" aria-labelledby="ov-apps">
        <h2 id="ov-apps">${a.measured ? t("addons_sum", { title, bytes: bytes(a.total, this.lang) }) : title}</h2>
        <p class="muted small">${t(a.measured ? "addons_short" : "addons_unmeasured")}</p>
        ${items.map((x) => html`<div class="addon-row">
          <div class="t"><button class="linklike" @click=${() => this._navigate(`/config/app/${x.slug}/info`)}>${x.name}</button>
            ${x.state !== "started" ? html`<span class="tag">${t(x.state === "stopped" ? "addons_state_stopped" : "addons_state_other", { state: x.state })}</span>` : nothing}
            <span class="spacer"></span>${a.measured ? html`<b class="num">${bytes(x.total, this.lang)}</b>` : nothing}</div>
          ${a.measured ? html`<span class="bar"><span style=${`width:${x.total ? Math.max((x.total / max) * 100, 0.5) : 0}%`}></span></span>` : nothing}
          ${split(x)}</div>`)}
        ${a.stopped_bytes ? html`<p class="muted small">${t("addons_stopped")}</p>` : nothing}
        ${a.leftovers.map((x) => html`<div class="addon-row left"><ha-icon icon="mdi:folder-alert-outline"></ha-icon>
          <div class="txt"><div class="t"><code>${x.slug}</code><span class="spacer"></span><b class="num">${bytes(x.total, this.lang)}</b></div>
            <div class="muted small">${t("addons_leftover")}</div>${split(x)}</div></div>`)}
        ${all && a.measured ? html`<p class="muted small">${t("addons_hint")}</p>` : nothing}
        ${all || items.length < a.items.length
          ? html`<button class="linklike" aria-expanded=${all ? "true" : "false"} @click=${() => this._setFold("addons:all", !all)}>${all ? t("exc_fewer") : t("addons_all", { n: a.items.length })}</button>`
          : nothing}
      </section>`;
    }

    // ------------------------------------------------------------ the latest actions

    /** Today's actions with their time, older ones with the date. */
    _historyWhen(h) {
      const at = new Date(h.time);
      return at.toDateString() === new Date().toDateString() ? clock(at.getTime() / 1000, this.lang) : dateTime(h.time, this.lang);
    }

    _renderLatest(data) {
      const t = this.t;
      const { history } = this._overview;
      const open = () => this._setTab("activity");
      return html`<section class="card latest" aria-labelledby="ov-latest">
        <div class="row"><h2 id="ov-latest">${t("history_title")}</h2><span class="spacer"></span>
          ${history.length ? html`<button class="linklike small" @click=${open}>${t("activity_all")} <span aria-hidden="true">›</span></button>` : nothing}</div>
        ${history.length === 0 ? html`<p class="muted">${t("history_empty")}</p>` : nothing}
        ${history.slice(0, LATEST).map((h) => {
          // "what happened: to what" reads as a line and its detail
          const [, title, what] = this._historyLabel(h).match(/^(.+?)\s?: (?!\d+$)(.+)$/) || [null, this._historyLabel(h), ""];
          return this._ovRow({
            icon: h.details?.failed || h.details?.blocked ? "mdi:alert-outline" : HISTORY_ICONS[h.action] || "mdi:history",
            title,
            text: [what, this._historyWhen(h)].filter(Boolean).join(" · "),
            value: h.freed_bytes > 0 ? bytes(h.freed_bytes, this.lang) : "",
            go: open,
          });
        })}
        ${data.freed_total ? html`<p class="muted small">${t("history_total", { bytes: bytes(data.freed_total, this.lang) })}</p>` : nothing}
      </section>`;
    }
  };
