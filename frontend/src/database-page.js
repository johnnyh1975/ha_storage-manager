// The Database tab itself: how big it is, what fills it, the two charts over time, and the lines
// to everything else. What a line opens lives in the section it belongs to.
import { html, nothing, svg } from "lit";
import { bytes, dateTime, hourClock, number, percent, relativeTime, uses12h } from "./format.js";
import { changeCount } from "./util.js";

const ENGINES = { sqlite: "SQLite", mysql: "MariaDB/MySQL", postgresql: "PostgreSQL" };
// so many of the biggest entities on a phone
const BIGGEST = 5;

/** @param {typeof import("./panel.js").PanelBase} Base */
export const DatabasePage = (Base) =>
  class extends Base {
    _renderDatabase() {
      const t = this.t;
      const ov = this._overview;
      const db = ov.data.database;
      const rec = ov.data.recorder;
      const ent = this._entities;
      const running = db.analysis_running || this._working === "analyze";
      return html`
        ${this._page === "longterm" ? nothing : html`<h1 class="page-title">${t("tab_database")}</h1>
        <p class="muted page-about">${t("db_about")}</p>`}
        ${db.schema && !db.schema.ok
          ? html`<div class="banner"><ha-icon icon="mdi:database-alert"></ha-icon>
              <div class="txt">${db.schema.error
                ? t("schema_banner_error", { error: db.schema.error })
                : t("schema_banner", { version: db.schema.version ?? t("value_unavailable") })}</div></div>`
          : nothing}
        ${rec.restart_required
          ? html`<div class="banner"><ha-icon icon="mdi:restart-alert"></ha-icon>
              <div class="txt">${t("restart_banner", { n: changeCount(rec.pending_restart) })}</div>
              <button class="btn primary" @click=${this._confirmRestart}>${t("restart")}</button></div>`
          : nothing}
        ${rec.unwritten.length && !rec.packages.available
          ? html`<div class="banner"><ha-icon icon="mdi:package-variant"></ha-icon>
              <div class="txt">${t("packages_banner")}</div>
              <button class="btn" @click=${() => this._navigate("/config/repairs")}>${t("packages_open")}</button></div>`
          : nothing}
        ${rec.core_entity_options === "writable"
          ? html`<div class="banner info"><ha-icon icon="mdi:new-box"></ha-icon>
              <div class="txt">${t("core_options_banner")}</div></div>`
          : nothing}
        ${ov.gui_recorder && !ov.gui_recorder_imported
          ? html`<div class="banner info"><ha-icon icon="mdi:import"></ha-icon>
              <div class="txt">${t("gui_recorder_banner")}</div>
              <button class="btn" ?disabled=${!!this._working} @click=${this._importGuiRecorder}>${t("gui_recorder_import")}</button></div>`
          : nothing}
        ${ov.db_storage_manager && !ov.db_storage_imported
          ? html`<div class="banner info"><ha-icon icon="mdi:import"></ha-icon>
              <div class="txt">${t("dbs_banner")}</div>
              <button class="btn" ?disabled=${!!this._working} @click=${this._importDbStorage}>${t("gui_recorder_import")}</button></div>`
          : nothing}
        ${ov.rs_db_hygiene && !ov.rs_db_hygiene_seen
          ? html`<div class="banner rs-banner"><ha-icon icon="mdi:alert-outline"></ha-icon>
              <div class="txt">${t("rs_banner")}${rec.effective_settings?.purge_keep_days != null
                ? html`<br /><span class="small">${t(rec.effective_settings.auto_purge === false ? "rs_now_off" : "rs_now_on", {
                    days: number(rec.effective_settings.purge_keep_days, this.lang),
                  })}</span>`
                : nothing}</div>
              <button class="btn" @click=${() => this._goTo("settings")}>${t("rs_go")}</button>
              <button class="btn" @click=${() => this._rsSeen()}>${t("rs_seen")}</button></div>`
          : nothing}
        ${this._page === "longterm" ? this._renderLongterm() : this._databaseCards(ov, ent, running)}
      `;
    }

    _databaseCards(ov, ent, running) {
      const t = this.t;
      const head = this._databaseHead(ov, ent, running);
      const ready = ent && (ent.analysis_at || ent.size_source === "recorder");
      // on a phone the size and the map of it are one card
      const fill = ready ? this._renderFill(ent, this.narrow ? head : nothing) : nothing;
      const notes = this._healthNotes();
      // what needs a look stands on top, in the same order as the lines at the end; a damaged copy
      // stays there while it is read, so that it does not move away under the finger;
      // a cleanup that hangs is one of the findings already
      const lines = [
        { look: notes.length > 0, draw: () => this._renderDbHealth() },
        { look: this._obsoleteWarns(ov) && !notes.some((c) => c.key === "purge"), draw: () => this._obsoleteLine(ov) },
        { look: !!this._rescueLoss(), draw: (level) => this._renderRescue(level) },
        { look: this._longtermWarns(), draw: () => this._longtermLine() },
      ];
      const look = lines.filter((l) => l.look);
      const rest = lines.filter((l) => !l.look).map((l) => l.draw(3)).filter((x) => x !== nothing);
      const bad = this._health?.database?.status === "error";
      return html`
        ${look.length ? html`<div class="card db-look ${bad ? "bad" : ""}">${look.map((l) => l.draw(2))}</div>` : nothing}
        ${this.narrow && fill !== nothing ? nothing : html`<div class="card">${head}</div>`}
        ${!ent
          ? html`<div class="card"><div class="center"><span class="spinner"></span></div></div>`
          : ready ? fill : html`<div class="card"><p class="muted">${t("analysis_needed")}</p></div>`}
        ${ent?.analysis_at ? this._renderExplorer(ent) : nothing}
        <div class="db-charts">${this._renderEffect(ent)}${this._renderHeatmap()}</div>
        ${this._window.renderResult()}
        ${rest.length ? html`<section class="card all-settings" aria-labelledby="db-more"><h2 id="db-more">${t("db_more")}</h2>${rest}</section>` : nothing}`;
    }

    /** The size, how long everything stays, and the analysis; how exact it is, folded. */
    _databaseHead(ov, ent, running) {
      const t = this.t;
      const db = ov.data.database;
      const rec = ov.data.recorder;
      const growth = (this._health?.database?.checks || []).find((c) => c.key === "growth")?.values?.per_day;
      const engine = `${db.engine?.name || ENGINES[db.dialect] || db.dialect || t("value_unavailable")}${db.engine?.version && db.dialect !== "sqlite" ? ` ${db.engine.version}` : ""}`;
      const when = db.analysis_at ? relativeTime(db.analysis_at, t, this.lang) : "";
      const exact = ent?.sizes_from_recorder ? "db_from_recorder" : ent?.estimated_sizes === false ? "db_calibrated" : ent?.dialect === "mysql" && ent?.calibrated ? "db_estimated_innodb" : ent?.scaled_to_file ? "db_scaled" : "db_estimated";
      const note = this._engineNote(db, ent);
      return html`<div class="db-head">
        <div class="db-kpis">
          <div class="kpis">
            <button class="kpi link" title=${t("kpi_size_hint")} @click=${() => this._goTo("entities", { view: "all", sort: "size", orphans: false })}>
              <div class="v">${bytes(db.size, this.lang)}<span class="go" aria-hidden="true">›</span></div>
              <div class="l">${growth > 0 ? t("dbc_growing", { growth: bytes(growth, this.lang) }) : t("db_size")}</div></button>
            <button class="kpi link" title=${t("kpi_keep_hint")} @click=${() => this._setTab("rules")}>
              <div class="v">${t("days", { n: db.keep_days })}<span class="go" aria-hidden="true">›</span></div><div class="l">${t("db_keep")}</div></button>
            <div class="kpi engine"><div class="v">${engine}</div><div class="l">${t("db_engine")}</div></div>
          </div>
          <button class="btn db-again" ?disabled=${running || !!this._working} @click=${this._analyze}>
            ${running ? html`<span class="spinner"></span>` : html`<ha-icon icon="mdi:refresh"></ha-icon>`}<span><span class="what">${t("analyze")}</span>${when ? html` <span class="when">${when}</span>` : nothing}</span></button>
        </div>
        ${this._renderAnalysisProgress(db)}
        ${rec.yaml_filters?.uses_include ? html`<p class="small"><b>${t("yaml_include_warning")}</b></p>` : nothing}
        <details class="more-hint"><summary class="small">${t("more_about")}</summary>
          <p class="muted small">${t(exact)}</p>${note}</details>
      </div>`;
    }

    /** Rows past their time that nothing deletes: the nightly cleanup is off or hangs. */
    _obsoleteWarns(ov) {
      const { obsolete: old } = ov.data.database;
      return !!(old?.states || old?.events) && (ov.data.recorder.effective_settings?.auto_purge === false || ov.data.nightly_purge?.state === "stuck");
    }

    /** Rows past their time: whether Home Assistant deletes them tonight, and the way to do it now. */
    _obsoleteLine(ov) {
      const t = this.t;
      const { obsolete: old, analysis_at: at } = ov.data.database;
      const n = (old?.states || 0) + (old?.events || 0);
      if (!n) return nothing;
      const off = ov.data.recorder.effective_settings?.auto_purge === false;
      const stuck = ov.data.nightly_purge?.state === "stuck";
      const warn = this._obsoleteWarns(ov);
      const locked = this._dbDamaged();
      return html`<div class="set-row obsolete"><ha-icon icon="mdi:broom"></ha-icon>
        <span class="txt"><span class="name">${t("db_outdated")}</span>
          <span class="small ${warn ? "warn-text" : "muted"}">${warn ? html`<ha-icon icon="mdi:alert"></ha-icon>` : nothing}${t(off ? "obsolete_no_purge" : stuck ? "obsolete_stuck" : "obsolete", {
            n: number(n, this.lang),
            bytes: bytes(old.bytes, this.lang),
            age: t("age_days", { n: old.keep_days }),
          })}${at ? ` ${t("obsolete_as_of", { date: dateTime(at, this.lang) })}` : ""}</span></span>
        <button class="btn" ?disabled=${!!this._working || locked} title=${locked ? t("cl_damaged_title") : nothing} @click=${() => this._previewAndClean(["purge"])}>${t("obsolete_purge")}</button></div>`;
    }

    /** On a phone: the biggest entities with what they cost; a tap opens the sheet with the choice. */
    _renderBiggest(ent) {
      const t = this.t;
      const top = ent.rows.filter((r) => r.top && !r.orphan);
      const rows = top.slice(0, BIGGEST);
      const max = Math.max(...rows.map((r) => r.est_bytes), 1);
      const row = (r) => {
        const now = this._effective(r);
        const advice = r.advice?.action && r.advice.action !== now ? r.advice.action : null;
        return html`<button class="ov-row big-row" @click=${() => this._openDetail(r.entity_id)}>
          <span class="txt"><span class="t">${r.name}</span>
            <span class="muted small">${this._tierLabel(now)}</span>
            ${advice ? html`<span class="small"><span class="tag ok">${t("suggested", { tier: this._tierLabel(advice) })}</span></span>` : nothing}
            <span class="big-bar" aria-hidden="true"><i style="width:${Math.max(2, (r.est_bytes / max) * 100)}%"></i></span></span>
          <b class="num">${bytes(r.est_bytes, this.lang)}</b><span class="go" aria-hidden="true">›</span></button>`;
      };
      return html`<section class="card" id="sec-entities" tabindex="-1" aria-labelledby="sec-entities-title">
        <h2 id="sec-entities-title">${t("db_biggest")}</h2>
        ${rows.length ? rows.map(row) : html`<p class="muted small">${t("db_biggest_none")}</p>`}
        ${this._orphanLine(ent)}
        <button class="btn big-all" @click=${() => this._goTo("entities", { view: "all" })}>${t("db_browse", { n: number(ent.rows.length, this.lang) })}</button>
      </section>`;
    }

    // ------------------------------------------------- the two charts over time

    /** A chart with its result beside the title; what can be done with it is folded below. */
    _chartCard(key, title, value, body, fold, more) {
      const open = this._foldOpen(`chart-${key}`, false);
      return html`<section class="card" id=${`sec-${key}`} tabindex="-1" aria-labelledby=${`sec-${key}-title`}>
        <div class="fold-head"><h2 class="fold-title" id=${`sec-${key}-title`}>${title}</h2><span class="spacer"></span>${value}</div>
        ${body}
        ${more
          ? html`<button class="linklike chart-more" aria-expanded=${open ? "true" : "false"} aria-label=${this.t("action_for", { action: fold, what: title })}
              @click=${() => this._setFold(`chart-${key}`, !open)}>
              <span class="chev" aria-hidden="true">${open ? "▾" : "▸"}</span>${fold}</button>${open ? more() : nothing}`
          : nothing}
      </section>`;
    }

    _renderEffect(ent) {
      const t = this.t;
      const samples = (ent?.size_history || []).filter((s) => s[1] > 0 || s[2] > 0);
      const live = samples.filter((s) => s[3] === 1 && s[2] > 0);
      const changes = (ent?.changes || []).map((c) => new Date(c).getTime() / 1000);
      // what the chart compares: bytes in use where measured, else the file
      const series = live.length >= 2 ? live.map((s) => [s[0], s[2]]) : samples.map((s) => [s[0], s[1]]);
      let summary = t("effect_waiting");
      let changed = "";
      if (series.length >= 2 && changes.length) {
        const first = changes.find((c) => c >= series[0][0]) ?? changes[changes.length - 1];
        const before = [...series].reverse().find((s) => s[0] <= first) || series[0];
        const latest = series[series.length - 1];
        if (latest[0] > before[0] && before[1] > 0) {
          const delta = (latest[1] - before[1]) / before[1];
          changed = `${delta <= 0 ? "−" : "+"}${percent(Math.abs(delta), this.lang)}`;
          summary = t(live.length >= 2 ? "effect_since_change_data" : "effect_since_change", {
            delta: changed,
            bytes: bytes(Math.abs(latest[1] - before[1]), this.lang),
            date: dateTime(before[0], this.lang),
          });
        }
      } else if (series.length >= 2) {
        summary = t("effect_no_changes");
      }
      const beside = !!this._heat?.days?.length;
      return this._chartCard("effect", t("db_size_time"), changed ? html`<b class="chart-value">${changed}</b>` : nothing,
        html`${samples.length >= 2 ? this._sizeChart(samples, changes, beside) : html`<p class="muted small">${t("effect_need_samples")}</p>`}
          <p class="small">${summary}</p>
          ${samples.length >= 2 && live.length < 2 ? html`<p class="muted small">${t("effect_data_soon")}</p>` : nothing}`,
        t("db_who_wrote"), () => this._window.renderBar());
    }

    _renderHeatmap() {
      const h = this._heat;
      if (!h || !h.days?.length) return nothing;
      const t = this.t;
      const n = (v) => number(v, this.lang);
      const peak = h.peak;
      const w = this.narrow ? 320 : 560;
      const left = this.narrow ? 34 : 44;
      const top = 16;
      const cw = (w - left) / 24;
      const ch = this.narrow ? 16 : 22;
      const height = top + ch * h.days.length;
      const shade = (rows) => (rows === null ? 0 : h.max ? 0.12 + 0.88 * Math.sqrt(rows / h.max) : 0.12);
      const weekday = (date) => new Intl.DateTimeFormat(this.lang, { weekday: "short", timeZone: "UTC" }).format(new Date(`${date}T00:00:00Z`));
      const summary = peak
        ? t("heat_summary", { rows: n(h.total), peak: this._heatLabel(peak.date, peak.hour, peak.start), peak_rows: n(peak.rows) })
        : t("heat_empty");
      return this._chartCard("heat", t("heat_title"),
        peak ? html`<span class="small chart-value">${t("heat_meta", { when: this._heatLabel(peak.date, peak.hour, peak.start) })}</span>` : nothing,
        html`
        <svg class="heatmap" viewBox="0 0 ${w} ${height}" role="group" tabindex="0" aria-label=${`${summary} ${t("heat_keys")}`}
          @keydown=${(ev) => this._heatKey(ev, h)} @focus=${() => this._heatFocus(h)} @blur=${() => { this._heatCur = null; this.requestUpdate(); }}>
          ${[0, 3, 6, 9, 12, 15, 18, 21].map((hour) => svg`<text class="heat-hour" x=${left + hour * cw + 2} y="11">${uses12h(this.lang) ? hourClock(hour, this.lang).replace(":00", "") : String(hour).padStart(2, "0")}</text>`)}
          ${h.days.map((day, row) => svg`
            <text class="heat-day" x="0" y=${top + row * ch + ch * 0.7}>${weekday(day.date)}</text>
            ${day.hours.map((rows, hour) => rows === null
              ? svg`<rect class="heat-none" x=${left + hour * cw + 1} y=${top + row * ch + 1} width=${cw - 2} height=${ch - 2} rx="2"></rect>`
              : svg`<rect class="heat-cell${peak && peak.start === day.starts[hour] ? " peak" : ""}" x=${left + hour * cw + 1} y=${top + row * ch + 1}
                  width=${cw - 2} height=${ch - 2} rx="2" style="fill-opacity:${shade(rows).toFixed(2)}"
                  @click=${() => this._heatPick(day.starts[hour], day.spans?.[hour] || 3600)}><title>${this._heatLabel(day.date, hour, day.starts?.[hour])}: ${t("heat_rows", { n: n(rows) })}</title></rect>`)}`)}
          ${this._heatCur
            ? svg`<rect class="heat-cursor" x=${left + this._heatCur.hour * cw} y=${top + this._heatCur.row * ch} width=${cw} height=${ch} rx="3"></rect>`
            : nothing}
        </svg>
        <p class="sr-only" aria-live="polite">${this._heatCur ? this._heatCellText(h, this._heatCur) : ""}</p>
        <div class="heat-scale small" aria-hidden="true">${t("heat_few")}
          ${[0.12, 0.4, 0.7, 1].map((o) => html`<span class="sw" style="opacity:${o}"></span>`)}${t("heat_many")}
          <span class="sw none"></span>${t("heat_none")}</div>
        ${h.keep_days < 7 ? html`<p class="muted small">${t("heat_kept", { days: n(h.keep_days) })}</p>` : nothing}`,
        t("db_who_wrote"), () => html`<p class="small">${t("heat_intro")}</p><p class="muted small">${summary}</p>
          ${peak ? html`<button class="btn" @click=${() => this._heatPick(peak.start)}>${t("heat_peak_who")}</button>` : nothing}`);
    }
  };
