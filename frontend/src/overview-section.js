// The overview: the disk by area, the forecast with its range, what can be freed,
// the next steps, the database at a glance and the latest actions.
import { html, svg, nothing } from "lit";
import { bytes, percent } from "./format.js";

export const NEXT_STEPS = 3; // the overview shows the three biggest steps; the rest is in Cleanup
export const LATEST = 3; // and the three latest actions; the rest is in the activity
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
      const d = data.disk;
      const fc = data.forecast;
      const lowSpace = 100 - d.percent_used < this._overview.options.low_space_percent;
      const soonFull = fc.days_until_full !== null && fc.days_until_full < this._overview.options.forecast_warning_days;
      const safe = this._safeBytes(data);
      let bannerText;
      if (!lowSpace) bannerText = t("forecast_banner", { days: Math.round(fc.days_until_full) });
      else if (data.reclaimable.total > 0)
        bannerText = t(safe > 0 ? "low_space_banner" : "low_space_banner_nosafe", {
          free: bytes(d.free, this.lang),
          reclaim: bytes(data.reclaimable.total, this.lang),
          safe: bytes(safe, this.lang),
        });
      else bannerText = t(data.database?.analysis_at ? "low_space_banner_db" : "low_space_banner_unknown", { free: bytes(d.free, this.lang) });
      // below the threshold, but the disk lasts long at today's growth: say so, not only "only X free"
      const farOff = lowSpace && !soonFull && fc.growth_per_day !== null
        && (fc.days_until_full === null || fc.days_until_full > 365);
      if (farOff) bannerText = `${bannerText} ${this._forecastText(data).today}`;
      return html`
        <h1 class="sr-only">${t("tab_overview")}</h1>
        ${this._renderDamaged()}
        ${this._renderEmergency()}
        ${(lowSpace || soonFull) && !this._emergency?.active
          ? html`<div class="banner"><ha-icon icon="mdi:harddisk-remove"></ha-icon>
              <div class="txt">${bannerText}</div>
              ${lowSpace && safe > 0
                ? html`<button class="btn primary" ?disabled=${!!this._working}
                    @click=${() => this._previewAndClean(this._safeTargets())}>${t("safe_cleanup")}</button>`
                : !lowSpace && this._dbExplainsGrowth(data.forecast?.growth_per_day || 0)
                ? html`<button class="btn" @click=${() => this._showWriters()}>${t("growth_causes")}</button>`
                : !lowSpace
                ? nothing
                : data.database?.analysis_at
                ? html`<button class="btn" @click=${() => this._setTab("rules")}>${t("tab_rules")}</button>`
                : html`<button class="btn" ?disabled=${!!this._working || !!data.database?.analysis_running} @click=${() => this._analyze()}>${t("first_run_start")}</button>`}
            </div>`
          : nothing}
        ${this._renderPostDisable()}
        ${this._renderFirstRun(data)}
        <div class="ov-grid">
          ${this._renderDiskCard(data)}
          ${this._renderForecast(data)}
        </div>
        ${this._renderActionBand(data)}
        <div class="ov-grid">
          ${this._renderNextSteps(data)}
          <div class="ov-col">
            ${this._renderDbCard(data)}
            ${this._renderLatest(data)}
          </div>
        </div>
        ${this._renderAddons()}
        <sm-folder-explorer .host=${this} .busy=${this._working} .folder=${this._folder} .folders=${this._folders}></sm-folder-explorer>
      `;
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
      const addons = data.addons;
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
        <div class="row">
          ${addons?.items?.length
            ? html`<button class="btn" @click=${() => this._showAddons()}>${t("addons_all", { n: addons.items.length })}</button>`
            : nothing}
          <button class="btn" @click=${() => this._showExplorer()}>${t("ov_folders")}</button>
        </div>
      </section>`;
    }

    async _showExplorer() {
      await this.updateComplete;
      this.renderRoot.getElementById?.("explorer")?.scrollIntoView({ block: "start" });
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

    /** A day from now, as a date: a range of dates needs no plural forms. */
    _when(days) {
      const at = new Date(Date.now() + days * DAY_MS);
      // Polish needs the month's genitive after "między", "około": a month standing alone is
      // nominative ("styczeń"), so the month is given as a number there ("01.2029")
      const monthOnly = this.lang.startsWith("pl") ? { month: "2-digit", year: "numeric" } : { month: "long", year: "numeric" };
      const opts = days < 60 ? { day: "numeric", month: "long" } : monthOnly;
      return at.toLocaleDateString(this.lang, opts);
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
      else if (hi != null && Math.round(hi) > Math.round(lo)) today = t("fc_today_range", { from: this._when(lo), to: this._when(hi) });
      else if (hi != null) today = t("fc_today_at", { at: this._when(lo) });
      else today = t("fc_today_from", { from: this._when(lo) });
      // a gain under one percent of the free space would draw the same line twice
      const after = g > MIB && gain > data.disk.free * 0.01 ? this._afterText(fc, data.disk.free + gain, gain) : null;
      return { today, after };
    }

    _afterText(fc, start, gain) {
      const t = this.t;
      const g = fc.growth_per_day;
      const lo = start / Math.max(fc.growth_high ?? g, g);
      const slow = fc.growth_low ?? g;
      const vars = { bytes: bytes(gain, this.lang) };
      if (slow <= MIB) return t("fc_after_from", { ...vars, from: this._when(lo) });
      const hi = start / slow;
      return Math.round(hi) > Math.round(lo)
        ? t("fc_after_range", { ...vars, from: this._when(lo), to: this._when(hi) })
        : t("fc_after", { ...vars, at: this._when(lo) });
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
            ${(() => {
              // the sentences may name a day past the chart's end: say how far the chart reaches
              const span = this._forecastSpan(data);
              // always more than one of the unit: "the next 2 years", never "the next 1 year"
              const reach = span >= 730
                ? t("age_years", { n: Math.round(span / 365) })
                : span >= 60
                ? t("age_months", { n: Math.round(span / 30.4) })
                : t("age_days", { n: Math.round(span) });
              return html`<p class="muted small fc-span">${t("fc_chart_span", { span: reach })}</p>`;
            })()}
            <ul class="fc-legend">
              <li><span class="key today" aria-hidden="true"></span>${text.today}</li>
              ${text.after ? html`<li><span class="key after" aria-hidden="true"></span>${text.after}</li>` : nothing}
            </ul>
            <p class="muted small" style="margin:0">${growing
              ? t("growth_ok", { growth: bytes(growth, this.lang) })
              : t("growth_none")}${text.after ? ` ${t("fc_after_note")}` : ""}${growing && this._dbExplainsGrowth(growth)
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
        aria-label=${[text.today, text.after].filter(Boolean).join(" ")}>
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

    _renderActionBand(data) {
      const t = this.t;
      const r = data.reclaimable;
      // files and backups go for good; in the database, deleted history can be brought back
      const disk = r.files + r.backups;
      const db = (r.orphans || 0) + (r.unused_attributes || 0) + (r.repack || 0);
      const retention = data.retention_potential?.bytes || 0;
      if (!r.total && !retention) return nothing;
      const parts = [];
      // deleted history only comes back when the targeted backup saves it first
      const back = this._overview.options.targeted_backup && r.orphans ? "" : "_plain";
      if (disk && db) parts.push(t(`act_split${back}`, { disk: bytes(disk, this.lang), db: bytes(db, this.lang) }));
      else if (disk) parts.push(t("act_disk", { disk: bytes(disk, this.lang) }));
      else if (db) parts.push(t(`act_db${back}`, { db: bytes(db, this.lang) }));
      if (retention) parts.push(t("act_retention", { bytes: bytes(retention, this.lang) }));
      return html`<section class="card action" aria-labelledby="ov-act">
        <div class="txt">
          <h2 id="ov-act">${t("act_title", { bytes: bytes(r.total || retention, this.lang) })}</h2>
          <p class="small">${parts.join(" ")}</p>
        </div>
        <button class=${this._otherMain(data) ? "btn" : "btn primary"} @click=${() => this._setTab(r.total ? "cleanup" : "rules")}>${t("act_review")}</button>
      </section>`;
    }

    /** What goes at once: files, and backups unless the database is damaged. */
    _safeBytes(data) {
      return data.reclaimable.files + (this._dbDamaged() ? 0 : data.reclaimable.backups);
    }

    /** Whether the low-space banner or the emergency already has the page's main action. */
    _otherMain(data) {
      const low = 100 - data.disk.percent_used < this._overview.options.low_space_percent;
      return !!this._emergency?.active || (low && this._safeBytes(data) > 0);
    }

    _renderNextSteps(data) {
      const t = this.t;
      const { recommendations } = this._overview;
      const unknownParts = data.reclaimable.unknown || [];
      return html`<section class="card steps" id="reclaim" tabindex="-1" aria-labelledby="ov-steps">
        <h2 id="ov-steps">${t("reclaim_title")}</h2>
        ${recommendations.length === 0
          ? html`<p class="muted">${t(this._dbDamaged() ? "reclaim_none_damaged" : unknownParts.length ? "reclaim_pending" : "reclaim_none")}</p>`
          : recommendations.slice(0, NEXT_STEPS).map((r) => this._renderRec(r))}
        ${recommendations.length > NEXT_STEPS
          ? html`<button class="linklike" @click=${() => this._setTab("cleanup")}>${t("reclaim_more", { n: recommendations.length })} <span aria-hidden="true">›</span></button>`
          : nothing}
        ${unknownParts.length
          ? html`<p class="muted small">${t("reclaim_unknown", { parts: unknownParts.map((p) => t(`part_${p}`)).join(", ") })}</p>`
          : nothing}
      </section>`;
    }

    // ------------------------------------------------------------ database and latest

    _renderDbCard(data) {
      const t = this.t;
      const db = data.database || {};
      if (db.size == null) return nothing;
      const growth = (this._health?.database?.checks || []).find((c) => c.key === "growth")?.values?.per_day;
      const top = this._biggestIntegration();
      const notes = this._healthNotes();
      return html`<section class="card dbcard" aria-labelledby="ov-db">
        <h2 id="ov-db" class="label">${t("seg_database")}</h2>
        <button class="linklike big-link" @click=${() => this._setTab("database")}>${growth
          ? t("dbc_growing", { size: bytes(db.size, this.lang), growth: bytes(growth, this.lang) })
          : t("dbc_keeps", { size: bytes(db.size, this.lang), days: db.keep_days })} <span aria-hidden="true">›</span></button>
        ${top
          ? html`<button class="linklike small" @click=${() => this._setTab("database")}>${t("dbc_top", { name: top.name, bytes: bytes(top.bytes, this.lang), n: top.n })}</button>`
          : nothing}
        ${notes.length
          ? html`<button class="linklike small warn" @click=${() => this._goTo("health")}>${t("dbc_notes", { n: notes.length, first: t(`check_${notes[0].key}`) })}</button>`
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

    _renderLatest(data) {
      const t = this.t;
      const { history } = this._overview;
      return html`<section class="card latest" aria-labelledby="ov-latest">
        <div class="row"><h2 id="ov-latest" style="margin:0">${t("history_title")}</h2><span class="spacer"></span>
          ${history.length
            ? html`<button class="linklike small" @click=${() => this._setTab("activity")}>${t("activity_all")} <span aria-hidden="true">›</span></button>`
            : nothing}</div>
        ${data.freed_total ? html`<p class="muted small">${t("history_total", { bytes: bytes(data.freed_total, this.lang) })}</p>` : nothing}
        ${history.length === 0
          ? html`<p class="muted">${t("history_empty")}</p>`
          : history.slice(0, LATEST).map((h) => this._historyRow(h))}
      </section>`;
    }
  };
