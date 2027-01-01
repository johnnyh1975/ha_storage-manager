// Database tab: recommendations inbox, top causes / groups / all, detail sheet, effect chart.
import { html, nothing, svg } from "lit";
import { live } from "lit/directives/live.js";
import { bytes, number, percent, relativeTime, dateTime, dateOnly, uses12h, hourClock, dayHour } from "./format.js";
import { TM_COLORS, changeCount, rate, readableOn, squarify, inactiveName, outsideText, sentences } from "./util.js";

export { rate };

export const TIER_ORDER = ["default", "7", "3", "1", "drop", "excluded"];
// the most days a tier can have (const.py)
export const KEEP_DAYS_MAX = 3650;

/** The days a tier keeps: any whole number of days is one; undefined for "default" and the like. */
export function tierDays(tier) {
  if (tier === "drop" || tier === "excluded") return 0;
  const days = /^[1-9]\d{0,3}$/.test(tier ?? "") ? Number(tier) : 0;
  return days && days <= KEEP_DAYS_MAX ? days : undefined;
}

// the usual ones to choose from, longer than the standard
export const LONG_DAYS = { "30": 30, "90": 90, "365": 365, "730": 730 };
const ENGINES = { sqlite: "SQLite", mysql: "MariaDB/MySQL", postgresql: "PostgreSQL" };
const PAGE = 150;
// the recorder's own default when purge_keep_days is not set
const HA_DEFAULT_KEEP_DAYS = 10;
// the full list starts short: the biggest first, more on request
export const FIRST = 15;
// sections of the Database tab that fold; open by default: none of them
export const FOLDS = ["health", "rescue", "dead", "switched_off", "unused", "events", "settings", "influx", "influx-archive", "influx-keep", "grafana", "files"];
// sections and the area they live in since 2.0 (the rest is in Database)
export const SECTION_TAB = { dead: "cleanup", switched_off: "cleanup", unused: "cleanup", events: "cleanup", files: "cleanup", inbox: "rules", settings: "rules", "influx-keep": "rules" };
const INBOX_SHOWN = 3;
const FOLD_KEY = "storage_manager.folds";

/** Whether a row of the entity list has a status of the status filter. */
export function statusIs(r, status) {
  const notRecorded = r.excluded_by_yaml || (r.excluded && !r.recorded);
  if (status === "orphan") return !!r.orphan;
  if (status === "disabled") return !!r.disabled;
  if (status === "unavailable") return !!r.unavailable;
  if (status === "not_recorded") return !!notRecorded;
  return !r.orphan && !r.disabled && !r.unavailable && !notRecorded;
}

/** "every 2 s" / "every 5 min" / "12× per day" from rows in the last 24 h. */

/** @param {typeof import("./panel.js").PanelBase} Base */
export const DatabaseSection = (Base) =>
  class extends Base {
    // ------------------------------------------------------------ helpers

    _tierLabel(tier) {
      const t = this.t;
      const keep = this._entities?.keep_days ?? this._overview?.data?.database?.keep_days;
      if (tier === "default") return t("tier_default", { days: keep });
      if (tier === "standard") return t("tier_standard", { days: keep });
      if (tier === "excluded")
        return this._entities?.packages_available === false ? t("tier_excluded_needs_packages") : t("tier_excluded");
      const days = tierDays(tier);
      return days && !(tier in LONG_DAYS) && !TIER_ORDER.includes(tier) ? t("days", { n: days }) : t(`tier_${tier}`);
    }

    _reasonText(advice, row) {
      const t = this.t;
      if (!advice) return "";
      const used = advice.used || {};
      const vars = {
        rate: rate(row?.rows_24h, t, this.lang),
        share: percent(advice.facts?.attr_share || 0, this.lang),
        attr_only: percent(advice.facts?.attr_only_share || 0, this.lang),
        days: used.min_days || "",
      };
      return t(`reason_${advice.reason}`, vars);
    }

    _noteChips(advice) {
      const t = this.t;
      if (!advice) return nothing;
      const used = advice.used || {};
      const chips = [];
      if (advice.protected) chips.push(html`<span class="tag ok">${t(`protected_${advice.protected}`)}</span>`);
      if (used.automations || used.scripts)
        chips.push(html`<span class="tag" title=${t("note_automation_hint")}>${t("note_automation", { n: used.automations + used.scripts })}</span>`);
      if (used.min_days) chips.push(html`<span class="tag">${t("note_dashboard", { days: used.min_days })}</span>`);
      if (used.history && !advice.protected) chips.push(html`<span class="tag" title=${t("why_history")}>${t("note_history")}</span>`);
      if (used.energy) chips.push(html`<span class="tag">${t("note_energy")}</span>`);
      if (advice.facts?.state_class) chips.push(html`<span class="tag" title=${t("note_statistics_hint")}>${t("note_statistics")}</span>`);
      if (advice.facts?.entity_category === "diagnostic") chips.push(html`<span class="tag">${t("note_diagnostic")}</span>`);
      return chips;
    }

    _integrationName(key) {
      const name = this.hass?.localize?.(`component.${key}.title`) || this._entities?.integration_names?.[key];
      return name || key.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());
    }

    _rowById(entityId) {
      return this._entities?.rows.find((r) => r.entity_id === entityId);
    }

    /** A recommendation planned from the inbox: its button is gone, the focus goes on to the next, then to "Apply". */
    async _acceptHere(entityIds, at = null) {
      this._accept(entityIds);
      await this.updateComplete;
      const left = [...this.renderRoot.querySelectorAll("#sec-inbox .tip-accept")];
      const next = at == null ? null : left.find((b) => b.compareDocumentPosition(at) & Node.DOCUMENT_POSITION_PRECEDING) || left[0];
      (next || this.renderRoot.querySelector(".draftbar .btn.primary"))?.focus();
    }

    _accept(entityIds) {
      const draft = new Map(this._draft);
      for (const id of entityIds) {
        const row = this._rowById(id);
        const action = row?.advice?.action;
        if (!row || !action || row.excluded_by_yaml) continue;
        if (action === this._original(row)) draft.delete(id);
        else draft.set(id, { value: action, row });
      }
      this._draft = draft;
    }

    async _dismiss(entityIds, undo = false) {
      try {
        await this._ws("dismiss", { entity_ids: entityIds, undo });
        await this._loadEntities();
      } catch (err) {
        this._showToast(this._errorText(err));
      }
    }

    /**
     * @param {string} entityId
     * @param {{ at?: number }} [options]
     */
    async _openDetail(entityId, { at } = {}) {
      const loading = { entity_id: entityId, loading: true };
      if (this._keepEdit?.sheet) this._keepEdit = { ...this._keepEdit, sheet: undefined };
      this._detail = loading;
      if (this._statsRet === undefined) this._loadStatsRetention(); // "keep forever" in the sheet
      if (this._influx === undefined) this._loadInflux();
      if (this._grafana === undefined) this._loadGrafana();
      try {
        const detail = await this._ws("entity_detail", { entity_id: entityId });
        if (this._detail !== loading) return; // closed meanwhile, or another one opened
        this._detail = detail;
        if (at) {
          await this.updateComplete;
          const sheet = this.renderRoot.querySelector("sm-detail-sheet");
          await sheet?.updateComplete;
          const part = sheet?.renderRoot.querySelector(`#detail-${at}`);
          part?.scrollIntoView({ block: "start" });
          part?.focus({ preventScroll: true });
        }
      } catch (err) {
        if (this._detail !== loading) return;
        this._detail = undefined;
        this._showToast(this._errorText(err));
      }
    }

    _engineNote(db, ent) {
      // MariaDB, MySQL and PostgreSQL are tested like SQLite (since 1.8 with MySQL)
      const dialect = ent?.dialect || db.dialect;
      if (!dialect || dialect === "sqlite") return nothing;
      const name = db.engine?.name || ENGINES[dialect] || dialect;
      const tested = ["MariaDB", "MySQL", "PostgreSQL"].includes(name);
      return html`<div class="banner ${tested ? "info" : ""}" style="margin-top:8px"><div class="txt">${this.t(tested ? "engine_sqlite_only" : "engine_untested", { engine: name })}</div></div>`;
    }

    // ----------------------------------------------------- sections, jumps

    _foldOpen(key, fallback = false) {
      if (!this._folds) {
        try {
          this._folds = JSON.parse(window.localStorage.getItem(FOLD_KEY) || "{}") || {};
        } catch (err) {
          this._folds = {};
        }
      }
      return this._folds[key] ?? fallback;
    }

    _setFold(key, open, remember = true) {
      this._folds = { ...(this._folds || {}), [key]: open };
      if (!remember) return;
      try {
        // only what the person chose: a jump opens a section for this visit
        const stored = JSON.parse(window.localStorage.getItem(FOLD_KEY) || "{}") || {};
        window.localStorage.setItem(FOLD_KEY, JSON.stringify({ ...stored, [key]: open }));
      } catch (err) {
        // private mode or storage off: the state lasts for this visit
      }
    }

    /**
     * A card of the Database tab: a target of the jump bar, and folding if
     * ``fold`` is set. ``state`` names what the fold state belongs to: when
     * it changes (a new problem), the default applies again.
     */
    /**
     * @param {string} key
     * @param {{ title: unknown, meta?: unknown, badge?: unknown, actions?: unknown, fold?: boolean, open?: boolean, state?: string, icon?: string, sub?: unknown, value?: unknown, warn?: boolean }} head
     * @param {() => unknown} body
     */
    _section(key, { title, meta = nothing, badge = nothing, actions = nothing, fold = false, open = false, state = "", icon = "", sub = "", value = "", warn = false }, body) {
      const foldKey = state ? `${key}:${state}` : key;
      const isOpen = !fold || this._foldOpen(foldKey, open);
      const titleId = `sec-${key}-title`;
      // with an icon it is a line in a list of settings: the name, how it is set, and the body below it
      if (icon)
        return html`<section class="setting" id=${`sec-${key}`} tabindex="-1" aria-labelledby=${titleId}>
          <h3 class="fold-title"><button class="fold-toggle" aria-expanded=${isOpen ? "true" : "false"}
            aria-controls=${isOpen ? `sec-${key}-body` : nothing} @click=${() => this._setFold(foldKey, !isOpen)}>
            <ha-icon icon=${icon}></ha-icon><span class="txt"><span class="name" id=${titleId}>${title}</span>
              <span class="small ${warn ? "warn-text" : "muted"}">${warn ? html`<ha-icon icon="mdi:alert"></ha-icon>` : nothing}${sub}</span></span>
            ${value ? html`<b class="num">${value}</b>` : nothing}<span class="chev" aria-hidden="true">${isOpen ? "▾" : "›"}</span></button></h3>
          ${isOpen ? html`<div id=${`sec-${key}-body`}>${body()}</div>` : nothing}
        </section>`;
      const head = fold
        ? html`<h2 class="fold-title" id=${titleId}><button class="fold-toggle" aria-expanded=${isOpen ? "true" : "false"}
            aria-controls=${isOpen ? `sec-${key}-body` : nothing} @click=${() => this._setFold(foldKey, !isOpen)}>
            <span class="chev" aria-hidden="true">${isOpen ? "▾" : "▸"}</span>${title}</button></h2>`
        : html`<h2 class="fold-title" id=${titleId}>${title}</h2>`;
      return html`<section class="card" id=${`sec-${key}`} tabindex="-1" aria-labelledby=${titleId}>
        <div class="fold-head">${head}${badge}<span class="spacer"></span>${meta}${actions}</div>
        ${isOpen ? html`<div id=${`sec-${key}-body`}>${body()}</div>` : nothing}
      </section>`;
    }

    _healthNotes() {
      const h = this._health?.database;
      // the worst first: the overview names the first one
      const rank = { error: 0, warning: 1 };
      // a meter jump is a finding of its own, with its own card, beside what Home Assistant reports
      const checks = (h?.checks || []).flatMap((c) => {
        const { jumps, count, duplicates } = (c.key === "statistics" && c.values) || {};
        if (!jumps?.count) return [c];
        return [...(count || duplicates ? [c] : []), { key: "meter_jumps", status: c.status, values: { jumps } }];
      });
      // a stuck cleanup is the reason the database grows then: one finding, not two
      const stuck = checks.some((c) => c.key === "purge" && c.status in rank);
      return checks.filter((c) => c.status in rank && !(stuck && c.key === "growth" && c.values?.stuck)).sort((a, b) => rank[a.status] - rank[b.status]);
    }

    _jumpItems(ent) {
      const t = this.t;
      const items = [];
      const h = this._health?.database;
      if (h) {
        const notes = this._healthNotes().length;
        items.push({ key: "health", label: t("jump_health"), note: notes ? t("jump_notes", { n: notes }) : null, bad: h.status === "error" });
      }
      const influx = this._influx;
      if (influx) {
        const wrong = influx.connected && (influx.server?.error || influx.copy.error);
        items.push({ key: "influx", label: "InfluxDB", note: wrong ? t("influx_problem") : null });
        const a = influx.connected && influx.archive;
        if (a) items.push({ key: "influx-archive", label: t("arch_title"), note: a.on && (a.error || a.problems) ? t("influx_problem") : null });
      }
      if (this._grafana?.influx && !this._grafanaWithInflux) items.push({ key: "grafana", label: "Grafana", note: this._grafanaBad ? t("influx_problem") : null });
      if (ent?.analysis_at) items.push({ key: "inbox", label: t("jump_inbox"), n: (ent.inbox || []).length });
      const d = this._dead;
      if (d && (d.items.length || d.disabled.length)) items.push({ key: "dead", label: t("jump_dead"), n: d.items.length || null });
      const so = this._switched;
      if (so?.items.length) items.push({ key: "switched_off", label: t("jump_switched_off"), n: so.items.length });
      const u = this._unused;
      if (u && (u.items.length || u.off.length)) items.push({ key: "unused", label: t("jump_unused"), n: u.items.length || null });
      if ((ent?.event_types || []).length) items.push({ key: "events", label: t("jump_events"), n: ent.event_types.length });
      if (ent?.analysis_at) items.push({ key: "entities", label: t("jump_entities"), n: ent.rows.length });
      return items;
    }

    _renderJumpBar(ent) {
      const items = this._jumpItems(ent);
      if (items.length < 2) return nothing;
      // chips on this page first; those that open another page say which, after a divider
      const here = items.filter((i) => !SECTION_TAB[i.key]);
      const away = items.filter((i) => SECTION_TAB[i.key]);
      const chip = (i) => html`<button class="chip ${SECTION_TAB[i.key] ? "away" : ""}" @click=${() => this._goTo(i.key)}>${i.label}${i.n != null
        ? html` <span class="count">${number(i.n, this.lang)}</span>`
        : i.note ? html` <span class="count ${i.bad ? "bad" : "warn"}">${i.note}</span>` : nothing}${SECTION_TAB[i.key]
        ? html` <span class="to">${this.t(`tab_${SECTION_TAB[i.key]}`)} ›</span>`
        : nothing}</button>`;
      return html`<nav class="jumpbar" aria-label=${this.t("jump_label")} @scroll=${(e) => this._edge(e.currentTarget)}>
        ${here.map(chip)}${here.length && away.length ? html`<span class="jump-divider" aria-hidden="true"></span>` : nothing}${away.map(chip)}
      </nav>`;
    }

    _edge(el) {
      // mark the side where more is hidden in a row that scrolls (it fades there)
      if (!el) return;
      const left = el.scrollLeft > 2;
      const right = el.scrollLeft + el.clientWidth < el.scrollWidth - 2;
      const more = left && right ? "both" : left ? "left" : right ? "right" : null;
      if (more) el.setAttribute("data-more", more);
      else el.removeAttribute("data-more");
    }

    _resetFilters() {
      // a drill-down shows its list as such, not narrowed by an earlier filter
      this._search = "";
      this._domain = "";
      this._facets = {};
      this._onlyOrphans = false;
      this._onlyChanged = false;
      this._onlyAdvice = false;
      this._limit = FIRST;
    }

    /**
     * Open the Database tab at a section; with ``view`` the entity list is prepared (drill-down).
     * @param {string} key
     * @param {{ view?: string, orphans?: boolean, sort?: string, facets?: object, advice?: boolean }} [show]
     */
    async _goTo(key, { view, orphans, sort, facets, advice } = {}) {
      const tab = SECTION_TAB[key] || "database";
      if (this._tab !== tab) this._setTab(tab);
      if (FOLDS.includes(key)) this._setFold(key, true, false);
      if (view) {
        this._resetFilters();
        this._view = view;
        if (orphans) this._onlyOrphans = true;
        if (advice) this._onlyAdvice = true;
        if (facets) this._facets = facets;
        if (sort) this._sort = sort;
      }
      // the section may wait for its data (entities, dead entities) to arrive
      let el;
      for (let i = 0; i < 50; i++) {
        await this.updateComplete;
        el = this.renderRoot?.getElementById?.(`sec-${key}`);
        if (el) break;
        await new Promise((r) => setTimeout(r, 100));
      }
      if (!el) return;
      el.scrollIntoView({ behavior: "smooth", block: "start" });
      el.focus({ preventScroll: true });
      // what loads above it meanwhile pushes it down: once more when it settled
      setTimeout(() => {
        if (el.isConnected && this.renderRoot.activeElement === el && Math.abs(el.getBoundingClientRect().top) > innerHeight / 2)
          el.scrollIntoView({ block: "start" });
      }, 900);
      // a short highlight shows where the jump landed, also after a click
      el.classList.remove("landed");
      void el.offsetWidth;
      el.classList.add("landed");
    }

    // ------------------------------------------------------------- render

    _renderDatabase() {
      const t = this.t;
      const ov = this._overview;
      const db = ov.data.database;
      const rec = ov.data.recorder;
      const ent = this._entities;
      const running = db.analysis_running || this._working === "analyze";
      return html`
        <h1 class="page-title">${t("tab_database")}</h1>
        <p class="muted page-about">${t("db_about")}</p>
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

        <div class="card db-head">
          <div>
            <div class="kpis">
              <button class="kpi link" title=${t("kpi_size_hint")} @click=${() => this._goTo("entities", { view: "all", sort: "size", orphans: false })}>
                <div class="v">${bytes(db.size, this.lang)}<span class="go" aria-hidden="true">›</span></div><div class="l">${t("db_size")}</div></button>
              <div class="kpi"><div class="v">${db.engine?.name || ENGINES[db.dialect] || db.dialect || t("value_unavailable")}</div>
                <div class="l">${t("db_engine")}${db.engine?.version && db.dialect !== "sqlite" ? ` ${db.engine.version}` : ""}</div></div>
              <button class="kpi link" title=${t("kpi_keep_hint")} @click=${() => this._setTab("rules")}>
                <div class="v">${t("days", { n: db.keep_days })}<span class="go" aria-hidden="true">›</span></div><div class="l">${t("db_keep")}</div></button>
              <div class="kpi"><div class="v">${running ? html`<span class="spinner" style="width:18px;height:18px"></span>` : relativeTime(db.analysis_at, t, this.lang)}</div>
                <div class="l">${t("db_analysis")}</div></div>
            </div>
            ${db.obsolete?.states || db.obsolete?.events
              ? html`<div class="row obsolete">
                  <span class="small">${t(rec.effective_settings?.auto_purge === false ? "obsolete_no_purge"
                    : ov.data.nightly_purge?.state === "stuck" ? "obsolete_stuck" : "obsolete", {
                    n: number((db.obsolete.states || 0) + (db.obsolete.events || 0), this.lang),
                    bytes: bytes(db.obsolete.bytes, this.lang),
                    age: t("age_days", { n: db.obsolete.keep_days }),
                  })}${db.analysis_at ? ` ${t("obsolete_as_of", { date: dateTime(db.analysis_at, this.lang) })}` : ""}</span>
                  <span class="spacer"></span>
                  <button class="btn" ?disabled=${!!this._working || this._dbDamaged()} title=${this._dbDamaged() ? t("cl_damaged_title") : nothing} @click=${() => this._previewAndClean(["purge"])}>${t("obsolete_purge")}</button>
                </div>`
              : nothing}
            <div class="row" style="margin-top:12px">
              <span class="muted small">${ent?.sizes_from_recorder ? t("db_from_recorder") : ent?.estimated_sizes === false ? t("db_calibrated") : ent?.dialect === "mysql" && ent?.calibrated ? t("db_estimated_innodb") : ent?.scaled_to_file ? t("db_scaled") : t("db_estimated")}
                ${rec.yaml_filters?.uses_include ? html` <b>${t("yaml_include_warning")}</b>` : nothing}</span>
              <span class="spacer"></span>
              <button class="btn" ?disabled=${running || !!this._working} @click=${this._analyze}>${t("analyze")}</button>
            </div>
            ${this._engineNote(db, ent)}
            ${this._renderAnalysisProgress(db)}
          </div>
        </div>
        ${this._renderJumpBar(ent)}
        ${!ent
          ? html`<div class="card"><div class="center"><span class="spinner"></span></div></div>`
          : !ent.analysis_at && ent.size_source !== "recorder"
          ? html`<div class="card"><p class="muted">${t("analysis_needed")}</p></div>`
          : this._renderFill(ent)}
        ${this._renderDbHealth()}
        ${this._renderRescue()}
        ${this._renderEffect(ent)}
        ${this._renderHeatmap()}
        ${this._window.renderResult()}
        ${this._renderInflux()}
        ${this._renderArchive()}
        ${this._renderGrafana()}
        ${ent?.analysis_at ? this._renderExplorer(ent) : nothing}
      `;
    }

    _renderDetailSheet() {
      // the sheet is a component; what it shows from the panel's state is passed in
      const d = this._detail;
      const row = d ? this._rowById(d.entity_id) : undefined;
      return html`<sm-detail-sheet .host=${this} .hass=${this.hass} .detail=${d} .row=${row}
        .value=${row ? this._effective(row) : "default"} .busy=${this._working} .raw=${this._raw} .tpl=${this._tpl} .limits=${this._statsRet} .influx=${this._influx} .influxList=${this._influxList} .grafana=${this._grafana} .archive=${this._archive} .keepEdit=${this._keepEdit?.sheet}
        .setUp=${d ? this._overview?.data?.lean_templates?.[d.entity_id] : undefined}
        @close=${() => (this._detail = undefined)}></sm-detail-sheet>`;
    }

    // ------------------------------------------------------ dead entities

    _renderDead() {
      const t = this.t;
      const d = this._dead;
      if (!d || (!d.items.length && !d.disabled.length)) return nothing;
      const sel = this._deadSel || new Set();
      const selectable = d.items.filter((i) => i.selectable);
      const others = d.items.filter((i) => !i.selectable);
      const busy = !!this._working;
      const chosen = selectable.filter((i) => sel.has(i.entity_id));
      const toggle = (id, on) => {
        const next = new Set(sel);
        if (on) next.add(id);
        else next.delete(id);
        this._deadSel = next;
      };
      const line = (i) => html`<span class="muted small">${i.entity_id} · ${t(`dead_kind_${i.kind}`)}
        · ${i.no_value_recorded ? t("dead_never", { date: dateTime(i.since, this.lang) }) : t("dead_since", { date: dateTime(i.since, this.lang) })}
        ${i.bytes ? ` · ${bytes(i.bytes, this.lang)}` : ""}</span>`;
      return this._section(
        "dead",
        {
          title: d.items.length ? t("dead_title_n", { n: d.items.length }) : t("dead_title"),
          icon: "mdi:ghost-outline",
          sub: t("dead_sub"),
          value: d.bytes ? bytes(d.bytes, this.lang) : "",
          fold: true,
        },
        () => html`
        ${this._shortHint(t("dead_hint"))}
        ${selectable.length
          ? html`<div class="dead-actions">
              <button class="linklike" ?disabled=${busy} @click=${() =>
                (this._deadSel = chosen.length === selectable.length ? new Set() : new Set(selectable.map((i) => i.entity_id)))}>
                ${t(chosen.length === selectable.length ? "dead_select_none" : "dead_select_all")}</button>
              <span class="spacer"></span>
              <button class="btn" ?disabled=${busy || !chosen.length} @click=${() => this._confirmDisableDead(chosen)}>
                ${t("dead_disable", { n: chosen.length })}</button>
              <button class="btn danger" ?disabled=${busy || this._dbDamaged() || !chosen.length}
                @click=${() => this._previewAndClean(["dead"], { entity_ids: chosen.map((i) => i.entity_id) })}>
                ${t("dead_disable_delete")}</button>
            </div>
            <ul class="dead-list">${selectable.map(
              (i) => html`<li><label class="check-line"><input type="checkbox" .checked=${live(sel.has(i.entity_id))}
                ?disabled=${busy} @change=${(e) => toggle(i.entity_id, e.target.checked)} />
                <span>${i.name}<br />${line(i)}${i.inactive?.length
                  ? html`<br /><span class="small">${t("detail_inactive", { names: this._inactiveNames(i) })}</span>`
                  : nothing}</span></label></li>`
            )}</ul>`
          : nothing}
        ${others.length
          ? html`<h3 class="sub">${t("dead_blocked_title", { n: others.length })}</h3>
              <p class="muted small" style="margin-top:0">${t("dead_blocked_hint")}</p>
              <ul class="group-members">${others.map(
                (i) => html`<li><button class="linklike" @click=${() => this._openDetail(i.entity_id)}>${i.name}</button><br />${line(i)}
                  <div class="small">${i.kind === "yaml" ? t("dead_yaml_hint") : this._usageSummary(i.used) ? t("dead_used", { list: this._usageSummary(i.used) }) : i.used?.unknown ? t("dead_use_unknown") : i.kept ? t("dead_kept") : nothing}</div></li>`
              )}</ul>`
          : nothing}
        ${d.disabled.length
          ? html`<h3 class="sub">${t("dead_disabled_title", { n: d.disabled.length })}</h3>
              <ul class="group-members">${d.disabled.map(
                (e) => html`<li>${e.name} <span class="muted small">${e.entity_id} · ${dateTime(e.at, this.lang)}</span>
                  <button class="linklike" ?disabled=${busy} @click=${() => this._enableDead([e.entity_id])}>${t("dead_enable")}</button></li>`
              )}</ul>
              <p class="muted small">${t("dead_enable_hint")}</p>`
          : nothing}`
      );
    }

    /** Apps whose files or settings cannot be read: what they use is not known. */
    _renderUnseen(style = "") {
      const names = this._overview?.data?.usage_unseen;
      if (!names?.length) return nothing;
      const t = this.t;
      const what = names.join(", ");
      return html`<div class="banner info" style=${style}><ha-icon icon="mdi:eye-off-outline"></ha-icon><div class="txt">${t("usage_unseen", { names: what })}</div>
        <button class="btn" aria-label=${t("action_for", { action: t("check_hide"), what })} @click=${() => this._hideUnseen(names)}>${t("check_hide")}</button></div>`;
    }

    async _hideUnseen(names) {
      try {
        await this._ws("hide_unseen", { names });
        await this._loadOverview();
      } catch (err) {
        this._showToast(this._errorText(err));
      }
    }

    _otherCards(usage) {
      // dashboards that show the entity without needing its history
      const shown = new Set([...(usage.dashboards || []).map((d) => d.dashboard), ...(usage.statistics_cards || [])]);
      return (usage.dashboard_cards || []).filter((title) => !shown.has(title));
    }

    _usageSummary(used) {
      const t = this.t;
      if (!used) return "";
      const parts = [];
      const count = (key, n) => n && parts.push(t(key, { n }));
      count("dead_used_automations", (used.automations || []).length);
      count("dead_used_scripts", (used.scripts || []).length);
      count("dead_used_helpers", (used.helpers || []).length);
      count("dead_used_dashboards", new Set([...(used.dashboard_cards || []), ...(used.statistics_cards || []), ...(used.dashboards || []).map((d) => d.dashboard)]).size);
      count("dead_used_yaml", (used.yaml || []).length);
      count("dead_used_outside", new Set((used.outside || []).map((o) => o.app)).size);
      if (used.energy) parts.push(t("dead_used_energy"));
      return parts.join(", ");
    }

    _inactiveNames(item) {
      return (item.inactive || []).map((ref) => inactiveName(this.t, this.hass, ref)).join(", ");
    }

    /** Dead entities switched-off things still name: they miss them when
     * switched on again. One line each, for a confirmation. */
    _deadInactiveNotes(items) {
      return items
        .filter((i) => i.inactive?.length)
        .map((i) => this.t("dead_inactive_note", { name: i.name, names: this._inactiveNames(i) }));
    }

    _confirmDisableDead(items) {
      const t = this.t;
      const notes = this._deadInactiveNotes(items);
      this._state.ask({
        title: t("dead_disable_title"),
        body: html`<p>${t("dead_disable_body")}</p>
          <ul>${items.slice(0, 30).map((i) => html`<li>${i.name} <span class="muted small">${i.entity_id}</span></li>`)}
            ${items.length > 30 ? html`<li class="muted">${t("more_n", { n: items.length - 30 })}</li>` : nothing}</ul>
          ${notes.map((n) => html`<p class="small">${n}</p>`)}`,
        confirm: t("dead_disable", { n: items.length }),
        typed: items.length >= 25 ? items.length : 0,
        action: () => this._disableDead(items.map((i) => i.entity_id)),
      });
    }

    async _disableDead(entityIds) {
      this._state.begin("disable_dead");
      try {
        const res = await this._ws("disable_dead", { entity_ids: entityIds });
        this._showToast(this.t("dead_disabled_done", { n: res.disabled.length }));
        this._deadSel = new Set();
        await Promise.all([this._loadDead(), this._loadOverview()]);
      } catch (err) {
        this._showToast(this._errorText(err));
      } finally {
        this._state.end();
      }
    }

    async _enableDead(entityIds) {
      this._state.begin("enable_dead");
      try {
        const res = await this._ws("enable_dead", { entity_ids: entityIds });
        this._showToast(this.t("dead_enabled_done", { n: res.enabled.length }));
        await Promise.all([this._loadDead(), this._loadOverview()]);
      } catch (err) {
        this._showToast(this._errorText(err));
      } finally {
        this._state.end();
      }
    }

    // --------------------------------------------- switched-off left-overs

    _renderSwitchedOff() {
      const t = this.t;
      const so = this._switched;
      if (!so?.items.length) return nothing;
      return this._section(
        "switched_off",
        {
          title: t("switched_off_title_n", { n: so.items.length }),
          icon: "mdi:power-plug-off-outline",
          sub: t("switched_off_sub"),
          value: so.bytes ? bytes(so.bytes, this.lang) : "",
          fold: true,
        },
        () => html`
        ${this._shortHint(t("switched_off_hint"))}
        ${so.items.map(
          (i) => html`<div class="list-row so-row">
            <div>${i.name} <span class="tag">${t(`switched_off_kind_${i.kind}`)}</span>
              <div class="muted small" style="overflow-wrap:anywhere">${i.entity_id} · ${t(i.left_over ? "switched_off_left_over" : i.disabled ? "switched_off_disabled" : "switched_off_off", { date: dateTime(i.since, this.lang) })}</div>
              ${i.inactive?.length ? html`<div class="small">${t("detail_inactive", { names: this._inactiveNames(i) })}</div>` : nothing}
            </div>
            <div class="num">${i.bytes ? bytes(i.bytes, this.lang) : nothing}</div>
            <div><button class="btn" aria-label=${t("action_for", { action: t("switched_off_open"), what: i.name })} @click=${() => this._navigate(i.path)}>${t("switched_off_open")}</button></div>
          </div>`
        )}
        <p class="muted small">${t("switched_off_after")}</p>`
      );
    }

    // ------------------------------------------------ unused statistics

    _renderUnused() {
      const t = this.t;
      const u = this._unused;
      if (!u || (!u.items.length && !u.off.length)) return nothing;
      const groups = ["noise", "time", "excluded", "disabled", "stale_import"]
        .map((kind) => ({ kind, items: u.items.filter((i) => i.kind === kind) }))
        .filter((g) => g.items.length);
      const busy = !!this._working;
      return this._section(
        "unused",
        {
          title: u.items.length ? t("unused_title_n", { n: u.items.length }) : t("unused_title"),
          icon: "mdi:chart-line-variant",
          sub: t("unused_sub"),
          value: u.bytes ? bytes(u.bytes, this.lang) : "",
          fold: true,
        },
        () => html`
        ${this._shortHint(t("unused_hint"))}
        ${groups.map((g) => {
          const open = this._unusedOpen === g.kind;
          const sum = g.items.reduce((a, i) => a + i.bytes, 0);
          const blocked = (g.kind === "noise" || g.kind === "time") && !u.packages;
          return html`<div class="list-row">
            <div>
              <button class="linklike group-toggle" aria-expanded=${open ? "true" : "false"}
                @click=${() => (this._unusedOpen = open ? null : g.kind)}>
                <span class="chev" aria-hidden="true">${open ? "▾" : "▸"}</span>${t(`unused_${g.kind}`, { n: g.items.length })}</button>
              <div class="muted small">${t(blocked ? "unused_needs_packages" : `unused_${g.kind}_hint`)}</div>
              ${open
                ? html`<ul class="group-members">${g.items.slice(0, 30).map(
                    (i) => html`<li>${i.name} <span class="muted small">${bytes(i.bytes, this.lang)}${i.last ? ` · ${t("unused_last", { date: dateTime(i.last, this.lang) })}` : ""}</span></li>`
                  )}${g.items.length > 30 ? html`<li class="muted">${t("more_n", { n: g.items.length - 30 })}</li>` : nothing}</ul>`
                : nothing}
            </div>
            <div class="num">${bytes(sum, this.lang)}</div>
            <div><button class="btn" ?disabled=${busy || blocked || this._dbDamaged()}
              aria-label=${t("action_for", { action: t(g.kind === "noise" || g.kind === "time" ? "unused_switch_off" : "unused_delete"), what: t(`unused_${g.kind}`, { n: g.items.length }) })}
              @click=${() => this._previewAndClean(["unused_statistics"], { statistic_ids: g.items.map((i) => i.statistic_id) })}>
              ${t(g.kind === "noise" || g.kind === "time" ? "unused_switch_off" : "unused_delete")}</button></div>
          </div>`;
        })}
        ${u.off.length
          ? html`<h3 class="sub">${t("unused_off_title", { n: u.off.length })}</h3>
              <p class="muted small" style="margin-top:0">${t("unused_off_hint")}</p>
              <ul class="group-members">${u.off.map(
                (e) => html`<li>${this.hass.states[e]?.attributes?.friendly_name || e}
                  <button class="linklike" ?disabled=${busy} @click=${() => this._statisticsOn([e])}>${t("unused_on")}</button></li>`
              )}</ul>`
          : nothing}`
      );
    }

    async _statisticsOn(entityIds) {
      this._state.begin("statistics_on");
      try {
        const res = await this._ws("statistics_on", { entity_ids: entityIds });
        this._showToast(this.t(res.packages_missing ? "packages_banner" : "unused_on_done"));
        await Promise.all([this._loadUnused(), this._loadOverview()]);
      } catch (err) {
        this._showToast(this._errorText(err));
      } finally {
        this._state.end();
      }
    }

    // ------------------------------------------------------------- events

    _renderEvents(ent) {
      const t = this.t;
      const events = ent?.event_types || [];
      if (!events.length) return nothing;
      const sys = this._overview?.data?.system_log;
      const busy = !!this._working;
      const excluded = events.filter((e) => e.excluded && e.deletable);
      const total = events.reduce((a, e) => a + (e.est_bytes || 0), 0);
      return this._section(
        "events",
        {
          title: t("events_title_n", { n: events.length }),
          icon: "mdi:lightning-bolt-outline",
          sub: t("events_sub"),
          value: total ? bytes(total, this.lang) : "",
          fold: true,
        },
        () => html`
        ${this._shortHint(t("events_hint"))}
        ${sys?.fire_event
          ? html`<div class="banner" style="margin:8px 0"><div class="txt">${t("system_log_fire_event", { rows: number(sys.rows, this.lang) })}</div></div>`
          : nothing}
        ${events.slice(0, this._foldOpen("events:all", false) ? events.length : 6).map(
          (e) => html`<div class="list-row">
            <div><code>${e.event_type}</code>
              ${e.excluded
                ? html` <span class="tag">${t("events_excluded")}</span>`
                : e.deletable
                ? html` <span class="tag warn" title=${t("events_still_recorded_hint")}>${t("events_still_recorded")}</span>`
                : nothing}
              ${e.logbook ? html` <span class="tag">${t("events_logbook")}</span>` : nothing}</div>
            <div class="num">${number(e.rows, this.lang)}${e.est_bytes ? html`<br /><span class="muted small">${bytes(e.est_bytes, this.lang)}</span>` : nothing}</div>
            <div>${e.deletable
              ? html`<button class="btn" ?disabled=${busy || this._dbDamaged()} aria-label=${t("action_for", { action: t("events_delete"), what: e.event_type })}
                  @click=${() => this._previewAndClean(["events"], { event_types: [e.event_type] })}>${t("events_delete")}</button>`
              : nothing}</div>
          </div>`
        )}
        ${events.length > 6
          ? html`<button class="linklike" @click=${() => this._setFold("events:all", !this._foldOpen("events:all", false))}>${this._foldOpen("events:all", false) ? t("exc_fewer") : t("exc_all", { n: events.length })}</button>`
          : nothing}
        ${excluded.length > 1
          ? html`<div class="row" style="margin-top:8px"><button class="btn" ?disabled=${busy || this._dbDamaged()}
              @click=${() => this._previewAndClean(["events"], { event_types: excluded.map((e) => e.event_type) })}>${t("events_delete_excluded", { n: excluded.length })}</button></div>`
          : nothing}`
      );
    }

    // -------------------------------------------------------------- inbox

    _renderInbox(ent) {
      const t = this.t;
      const items = ent.inbox || [];
      const ids = (a) => a.entity_ids || [a.entity_id];
      const pending = items.flatMap(ids).filter((id) => !this._draft.has(id));
      const all = this._foldOpen("inbox:all", false);
      // "all" may also keep some longer: said beside the button, not only in the list
      const longer = items.reduce((sum, a) => sum + ids(a).filter((id) => !this._draft.has(id) && this._rowById(id) && this._keepsMore(this._original(this._rowById(id)), a.action)).length, 0);
      const said = [
        longer ? t("inbox_split", { shorter: number(pending.length - longer, this.lang), longer: number(longer, this.lang) }) : "",
        ent.inbox_saving ? t("inbox_saves", { bytes: bytes(ent.inbox_saving, this.lang) }) : "",
      ].filter(Boolean);
      const shown = all ? items : items.slice(0, INBOX_SHOWN);
      const dismissed = ent.dismissed_count
        ? html`<button class="btn" @click=${() => this._dismiss([], true)}>${t("inbox_show_dismissed", { n: ent.dismissed_count })}</button>`
        : nothing;
      return this._section("inbox", { title: items.length ? t("inbox_count", { n: number(items.length, this.lang) }) : t("inbox_title") }, () =>
        items.length === 0
          ? html`<p class="muted">${t("inbox_empty")}</p>${dismissed}`
          : html`
              ${this._renderUnseen("margin-bottom: 16px")}
              <p class="muted small" style="margin-top:0">${t("inbox_hint")}</p>
              ${pending.length || said.length
                ? html`<div class="row inbox-all">
                    ${pending.length
                      ? html`<button class="btn primary" @click=${() => this._acceptHere(pending)}>${t("inbox_accept_all", { n: pending.length })}</button>`
                      : nothing}
                    ${said.length ? html`<span class="small muted">${said.join(" · ")}</span>` : nothing}</div>`
                : nothing}
              ${shown.map((a) => this._renderInboxItem(a))}
              ${items.length > INBOX_SHOWN
                ? html`<button class="linklike inbox-more" @click=${() => this._setFold("inbox:all", !all)}>${all ? t("exc_fewer") : t("exc_all", { n: items.length })}</button>`
                : nothing}
              ${ent.dismissed_count ? html`<div class="row" style="margin-top:12px">${dismissed}</div>` : nothing}`
      );
    }

    // ------------------------------------------------------- kinds of sensor

    _renderKindsBody(ent) {
      const t = this.t;
      if (!ent) return html`<div class="center"><span class="spinner"></span></div>`;
      const kinds = ent.kinds || [];
      // those with something to save first; a kind you do not have waits folded, unless it was set
      const here = kinds.filter((k) => k.entities || k.value || k.auto).sort((a, b) => (b.saving ? 1 : 0) - (a.saving ? 1 : 0));
      const absent = kinds.filter((k) => !here.includes(k));
      return html`<p class="muted small" style="margin-top:0">${t("kinds_hint")}</p>
        <details class="more-hint"><summary class="small">${t("more_about")}</summary>
          <p class="muted small">${t("kinds_more", { tier: t("tier_excluded") })}</p><p class="muted small">${t("kinds_auto_hint")}</p></details>
        ${kinds.length ? here.map((k) => this._renderKind(k)) : html`<p class="muted">${t("analysis_needed")}</p>`}
        ${absent.length
          ? html`<details class="copy-more kinds-absent"><summary class="linklike">${t("kinds_absent", { n: absent.length })}</summary>${absent.map((k) => this._renderKind(k))}</details>`
          : nothing}`;
    }

    /** An explanation as one sentence; the rest (and more paragraphs) under "More about it". */
    _shortHint(text, ...more) {
      const [first, ...rest] = sentences(text, this.lang);
      const paragraphs = [rest.join("").trim(), ...more].filter(Boolean);
      if (!paragraphs.length) return html`<p class="muted small" style="margin-top:0">${text}</p>`;
      return html`<p class="muted small" style="margin-top:0">${first.trim()}</p>
        <details class="more-hint"><summary class="small">${this.t("more_about")}</summary>
          ${paragraphs.map((p) => html`<p class="muted small">${p}</p>`)}
        </details>`;
    }

    _renderIncludeBody() {
      const t = this.t;
      const p = this._includePlan;
      const busy = !!this._working;
      const n = (v) => number(v, this.lang);
      return html`<div id="include">
        ${this._shortHint(t("include_hint"))}
        ${!p
          ? html`<button class="btn" ?disabled=${busy} @click=${() => this._loadInclude(true)}>${t("include_calc")}</button>
              ${this._working === "include_plan" ? html`<span class="muted small"> ${t("include_working")}</span>` : nothing}`
          : html`
            ${p.uses_include ? html`<p class="small warn-text">${t("include_already")}</p>` : nothing}
            ${p.conflicts && Object.keys(p.conflicts).length
              ? html`<p class="small warn-text">${t("include_conflict", { list: [...(p.conflicts.domains || []), ...(p.conflicts.entity_globs || [])].join(", ") })}</p>`
              : nothing}
            <p><b>${t("include_summary", { n: n(p.include), total: n(p.recorded) })}</b></p>
            <p class="small">${t(p.by_reason.unknown ? "include_reasons" : "include_reasons_known", { used: n(p.by_reason.used), statistics: n(p.by_reason.statistics), unknown: n(p.by_reason.unknown) })}${p.by_reason.copy ? ` ${t("include_copies", { n: n(p.by_reason.copy) })}` : ""}</p>
            <label class="check-line small"><input type="checkbox" .checked=${live(p.keep_statistics)} ?disabled=${busy}
              @change=${(e) => this._loadInclude(e.target.checked)} />${t("include_keep_statistics")}</label>
            <p>${p.dropped
              ? t("include_dropped", { n: n(p.dropped), rows: n(p.dropped_rows_24h), share: percent(p.dropped_share, this.lang), bytes: bytes(p.dropped_bytes, this.lang) })
              : t("include_nothing")}</p>
            ${p.biggest.length
              ? html`<h3 class="sub">${t("include_biggest")}</h3>
                  <div class="include-list">${p.biggest.map((b) => html`<div class="include-row">
                    <button class="linklike" @click=${() => this._openDetail(b.entity_id)}>${b.name}</button>
                    <code class="muted small">${b.entity_id}</code>
                    <span class="num small">${t("include_per_day", { n: n(b.rows_24h) })}</span>
                  </div>`)}</div>
                  ${p.dropped > p.biggest.length ? html`<p class="muted small">${t("include_more", { n: n(p.dropped - p.biggest.length) })}</p>` : nothing}`
              : nothing}
            ${p.include && !(p.conflicts && Object.keys(p.conflicts).length)
              ? html`<h3 class="sub">${t("include_before")}</h3>
                  <ul class="small include-notes">
                    <li>${t("include_note_new")}</li>
                    <li>${t("include_note_history")}</li>
                    <li>${t("include_note_exclude")}</li>
                    <li>${t("include_note_unknown")}</li>
                    <li>${t("include_note_where")}</li>
                  </ul>
                  <details class="include-yaml"><summary class="small">${t("include_yaml", { n: n(p.include) })}</summary>
                    <pre>${p.yaml}</pre>
                  </details>
                  <div class="dead-actions">
                    <button class="btn" ?disabled=${busy} @click=${() => this._loadInclude(p.keep_statistics)}>${t("include_recalc")}</button>
                    <span class="spacer"></span>
                    <button class="btn primary" @click=${() => this._copy(p.yaml)}>${t("include_copy")}</button>
                  </div>`
              : nothing}`}
      </div>`;
    }

    _renderStatsRetention() {
      const t = this.t;
      const r = this._statsRet;
      if (!r) return nothing;
      const d = this._statsDraft || {};
      const busy = !!this._working;
      const label = (m) => (m == null ? t("stats_ret_forever") : m === 12 ? t("stats_ret_year") : m % 12 === 0 ? t("stats_ret_years", { n: m / 12 }) : t("stats_ret_months", { n: m }));
      const select = (key) => html`<select .value=${String(d[key] ?? "")} ?disabled=${busy}
          aria-label=${t(key === "energy" ? "stats_ret_energy" : "stats_ret_other")}
          @change=${(e) => { this._statsDraft = { ...d, [key]: e.target.value === "" ? null : Number(e.target.value) }; this._loadStatsPlan(); }}>
          <option value="" ?selected=${d[key] == null}>${label(null)}</option>
          ${r.options.map((m) => html`<option value=${m} ?selected=${d[key] === m}>${label(m)}</option>`)}
        </select>`;
      const p = this._statsPlan;
      const changed = d.stats !== r.stats_months || d.energy !== r.energy_months;
      const line = (group) => {
        const g = p?.groups?.[group];
        if (!g || g.months == null) return t("stats_ret_kept");
        return g.rows
          ? t("stats_ret_frees", { n: number(g.statistics, this.lang), rows: number(g.rows, this.lang), bytes: bytes(g.bytes, this.lang), date: g.oldest ? dateTime(g.oldest, this.lang) : "" })
          : t("stats_ret_nothing_older");
      };
      const waits = (r.waiting || []).length > 0;
      return this._section("stats", {
        title: t("stats_ret_title"), fold: true, icon: "mdi:chart-line", warn: waits,
        sub: waits ? t("set_stats_wait") : t("set_stats", { other: label(r.stats_months), energy: label(r.energy_months) }),
      }, () => html`
        ${this._shortHint(t("stats_ret_hint"))}
        <div class="list-row kind-row">
          <div><div>${t("stats_ret_other")}</div><div class="muted small">${line("other")}</div></div>
          ${select("stats")}
        </div>
        <div class="list-row kind-row">
          <div><div>${t("stats_ret_energy")}</div><div class="muted small">${line("energy")}</div></div>
          ${select("energy")}
        </div>
        ${(r.forever || []).length
          ? html`<p class="small">${t("stats_forever_list", { names: r.forever.map((id) => this._rowById(id)?.name || id).join(", ") })}</p>`
          : nothing}
        ${(r.waiting || []).length
          ? html`<div class="stats-waiting"><p class="small warn-text">${t("stats_ret_waiting")}</p>
              ${r.waiting.map((id) => { const name = this._rowById(id)?.name || id; return html`<div class="list-row"><div>${name}</div>
                <button class="btn" ?disabled=${busy} aria-label=${t("action_for", { action: t("stats_keep"), what: name })}
                  @click=${() => this._setStatisticForever(id, true)}>${t("stats_keep")}</button></div>`; })}</div>`
          : nothing}
        <p class="small ${r.active ? "" : "muted"}">${r.active
          ? t("stats_ret_active")
          : d.stats == null && d.energy == null ? t("stats_ret_off") : t("stats_ret_pending")}</p>
        <div class="dead-actions">
          <span class="spacer"></span>
          <button class="btn" ?disabled=${busy || !changed} @click=${() => this._saveStatsRetention(false)}>${t("settings_save")}</button>
          <button class="btn danger" ?disabled=${busy || (d.stats == null && d.energy == null)} @click=${() => this._saveStatsRetention(true)}>${t("stats_ret_apply")}</button>
        </div>`);
    }

    _renderKind(k) {
      const t = this.t;
      const values = ["7", "3", "1", "drop", ...(k.statistics_only ? [] : ["excluded"]), "off"];
      const label = (v) => (v === "off" ? t("kind_off") : this._tierLabel(v));
      const name = t(`kind_${k.kind}`);
      const recs = this._kindRecs(k.kind);
      const facts = !k.entities ? "" : t(k.saving ? "kind_saves" : "kind_saves_not", { n: number(k.entities, this.lang), saving: bytes(k.saving, this.lang) });
      const auto = !!k.auto && k.value !== "off";
      const autoLabel = auto ? t("kind_auto_since", { date: dateTime(k.auto, this.lang) }) : t("kind_auto");
      return html`<div class="kind-rule">
        <div class="kind-head">
          <div class="txt"><div class="name">${name}</div>
            <div class="muted small">${t(`kind_${k.kind}_desc`)}</div>
            ${recs
              ? html`<button class="linklike small" aria-label=${`${facts ? `${facts}. ` : ""}${t("action_for", { action: t("kind_recs", { n: number(recs, this.lang) }), what: name })}`}
                  @click=${() => this._goTo("entities", { view: "all", facets: { kind: k.kind }, advice: true })}>${facts || t("kind_recs", { n: number(recs, this.lang) })}&nbsp;<span aria-hidden="true">›</span></button>`
              : facts ? html`<div class="muted small">${facts}</div>` : nothing}</div>
          <select aria-label=${name} ?disabled=${!!this._working}
            @change=${(e) => this._setKind(k.kind, e.target.value || null)}>
            <option value="" ?selected=${!k.value}>${t("kind_default", { tier: label(k.default) })}</option>
            ${values.map((v) => html`<option value=${v} ?selected=${k.value === v}>${label(v)}</option>`)}
          </select>
        </div>
        <label class="switch-line small kind-auto"><span>${autoLabel}</span>
          <input type="checkbox" role="switch" .checked=${auto} aria-label=${t("action_for", { action: autoLabel, what: name })}
            ?disabled=${!!this._working || k.value === "off"}
            @change=${(e) => this._setKindAuto(k.kind, e.target.checked)} /></label>
      </div>`;
    }

    /** Open recommendations a kind's rule makes (the list filtered on it shows them). */
    _kindRecs(kind) {
      return (this._entities?.rows || []).filter((r) => r.advice?.action && r.advice.kind === kind).length;
    }

    _setKind(kind, value) {
      return this._sendKinds({ rules: { [kind]: value } });
    }

    _setKindAuto(kind, enabled) {
      return this._sendKinds({ auto: { [kind]: enabled } });
    }

    async _sendKinds(payload) {
      this._state.begin("kinds");
      try {
        await this._ws("kind_rules", payload);
        await Promise.all([this._loadEntities(), this._loadOverview()]);
        this._showToast(this.t("kinds_saved"));
      } catch (err) {
        this._showToast(this._errorText(err));
      } finally {
        this._state.end();
      }
    }

    _toggleGroup(key) {
      const s = new Set(this._openGroups || []);
      s.has(key) ? s.delete(key) : s.add(key);
      this._openGroups = s;
    }

    _renderInboxItem(a) {
      const t = this.t;
      const row = this._rowById(a.entity_id);
      const ids = a.entity_ids || [a.entity_id];
      const inDraft = ids.every((id) => this._draft.get(id)?.value === a.action);
      const open = this._openGroups?.has(`inbox:${a.group}`);
      // the plain name, for the buttons that repeat on every item
      const what = a.entity_ids ? t("inbox_group_title", { integration: this._integrationName(a.integration), n: a.count }) : a.name;
      const title = a.entity_ids
        ? html`<button class="linklike t" @click=${() => this._toggleGroup(`inbox:${a.group}`)}>
            ${t("inbox_group_title", { integration: this._integrationName(a.integration), n: a.count })}</button>`
        : html`<button class="linklike t" @click=${() => this._openDetail(a.entity_id)}>${a.name}</button>`;
      // what it keeps now, when all of a group keep the same
      const now = [...new Set(ids.map((id) => this._tierShort(this._rowById(id))))];
      return html`<div class="rec tip ${a.conflict ? "conflict" : ""}">
        <ha-icon icon=${a.conflict ? "mdi:alert-outline" : a.entity_ids ? "mdi:format-list-group" : "mdi:lightbulb-on-outline"}></ha-icon>
        <div class="txt">
          <div class="tip-head">${title}${a.saving ? html`<span class="amount">${bytes(a.saving, this.lang)}</span>` : nothing}</div>
          <div class="small tip-change">${now.length === 1 && now[0] ? html`${now[0]} ` : nothing}→ <b>${this._tierLabel(a.action)}</b></div>
          <div class="muted small">${a.entity_ids ? t(`group_reason_${a.reason}`, { n: a.count }) : this._reasonText(a, row)}</div>
          ${a.hint ? html`<div class="small hint">${t(`hint_${a.hint}`)}</div>` : nothing}
          ${a.entity_ids && open
            ? html`<ul class="group-members">${a.entity_ids.map((id) => html`<li><button class="linklike" @click=${() => this._openDetail(id)}>${this._rowById(id)?.name || id}</button></li>`)}</ul>`
            : nothing}
          <div class="tip-act">
            ${inDraft
              ? html`<span class="tag ok">${t("inbox_in_draft")}</span>`
              : html`<button class="btn tip-accept" aria-label=${t("action_for", { action: t("inbox_accept"), what })} @click=${(e) => this._acceptHere(ids, e.currentTarget.closest(".tip"))}>${t("inbox_accept")}</button>
                  <button class="btn" aria-label=${t("action_for", { action: t("inbox_dismiss"), what })} @click=${() => this._dismiss(ids)}>${t("inbox_dismiss")}</button>`}
          </div>
        </div>
      </div>`;
    }

    /** What an entity keeps now, as short as it goes: the standard by its days. */
    _tierShort(row) {
      if (!row) return "";
      const tier = this._original(row);
      if (tier === "default" && row.group && !row.group.protected) return this._tierLabel(row.group.tier);
      const keep = this._entities?.keep_days ?? this._overview?.data?.database?.keep_days;
      return (tier === "default" || tier === "standard") && keep ? this.t("days", { n: keep }) : this._tierLabel(tier);
    }

    // ------------------------------------------------------------- effect

    // ------------------------------------------------------------ when it writes

    async _loadHeat() {
      try {
        this._heat = await this._ws("write_heatmap");
      } catch (err) {
        this._heat = null;
      }
    }

    /** Who wrote in one hour: the writers of that hour below the chart. */
    _heatPick(start, span = 3600) {
      this._window.load(start, start + span);
      return this._goTo("window");
    }

    _heatLabel(date, hour, start) {
      // in Home Assistant's time zone, like the grid's days and hours
      // (the server counts them), also when the browser is elsewhere
      if (start != null) return dayHour(start, this.lang, this.hass?.config?.time_zone || undefined);
      const day = new Intl.DateTimeFormat(this.lang, { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" })
        .format(new Date(`${date}T00:00:00Z`));
      // with AM/PM the language's "{hour} Uhr" pattern does not fit
      return uses12h(this.lang) ? `${day}, ${hourClock(hour, this.lang)}` : this.t("heat_cell", { day, hour: String(hour).padStart(2, "0") });
    }

    _renderHeatmap() {
      const h = this._heat;
      if (!h || !h.days?.length) return nothing;
      const t = this.t;
      const n = (v) => number(v, this.lang);
      const peak = h.peak;
      const w = this.narrow ? 320 : 960;
      const left = this.narrow ? 34 : 64;
      const top = 16;
      const cw = (w - left) / 24;
      const ch = this.narrow ? 16 : 24;
      const height = top + ch * h.days.length;
      const shade = (rows) => (rows === null ? 0 : h.max ? 0.12 + 0.88 * Math.sqrt(rows / h.max) : 0.12);
      const weekday = (date) => new Intl.DateTimeFormat(this.lang, { weekday: "short", timeZone: "UTC" }).format(new Date(`${date}T00:00:00Z`));
      const summary = peak
        ? t("heat_summary", { rows: n(h.total), peak: this._heatLabel(peak.date, peak.hour, peak.start), peak_rows: n(peak.rows) })
        : t("heat_empty");
      return this._section("heat", {
        title: t("heat_title"),
        meta: peak ? html`<span class="muted small">${t("heat_meta", { when: this._heatLabel(peak.date, peak.hour, peak.start) })}</span>` : nothing,
      }, () => html`
        <p class="small">${t("heat_intro")}</p>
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
        <div class="row heat-foot">
          <span class="heat-scale small" aria-hidden="true">${t("heat_few")}
            ${[0.12, 0.4, 0.7, 1].map((o) => html`<span class="sw" style="opacity:${o}"></span>`)}${t("heat_many")}
            <span class="sw none"></span>${t("heat_none")}</span>
          <span class="spacer"></span>
          ${peak ? html`<button class="btn" @click=${() => this._heatPick(peak.start)}>${t("heat_peak_who")}</button>` : nothing}
        </div>
        ${h.keep_days < 7 ? html`<p class="muted small">${t("heat_kept", { days: n(h.keep_days) })}</p>` : nothing}
        <p class="muted small">${summary}</p>`);
    }

    /** The heatmap by keyboard: arrows move over the hours, Enter shows who wrote then. */
    _heatFocus(h) {
      if (!this._heatCur) {
        const peak = h.peak;
        const row = peak ? Math.max(h.days.findIndex((d) => d.date === peak.date), 0) : h.days.length - 1;
        this._heatCur = { row, hour: peak ? peak.hour : 0 };
        this.requestUpdate();
      }
    }

    _heatCellText(h, cur) {
      const day = h.days[cur.row];
      const rows = day?.hours[cur.hour];
      if (!day) return "";
      const what = rows === null || rows === undefined ? this.t("heat_none") : this.t("heat_rows", { n: number(rows, this.lang) });
      return `${this._heatLabel(day.date, cur.hour, day.starts?.[cur.hour])}: ${what}`;
    }

    _heatKey(ev, h) {
      const cur = this._heatCur || { row: 0, hour: 0 };
      const moves = { ArrowLeft: [0, -1], ArrowRight: [0, 1], ArrowUp: [-1, 0], ArrowDown: [1, 0], Home: [0, -24], End: [0, 24] };
      if (moves[ev.key]) {
        ev.preventDefault();
        const [dr, dh] = moves[ev.key];
        this._heatCur = {
          row: Math.min(Math.max(cur.row + dr, 0), h.days.length - 1),
          hour: Math.min(Math.max(cur.hour + dh, 0), 23),
        };
        this.requestUpdate();
      } else if (ev.key === "Enter" || ev.key === " ") {
        ev.preventDefault();
        const day = h.days[cur.row];
        if (day && day.hours[cur.hour] !== null) this._heatPick(day.starts[cur.hour], day.spans?.[cur.hour] || 3600);
      }
    }

    _renderEffect(ent) {
      const t = this.t;
      const samples = (ent?.size_history || []).filter((s) => s[1] > 0 || s[2] > 0);
      const live = samples.filter((s) => s[3] === 1 && s[2] > 0);
      const changes = (ent?.changes || []).map((c) => new Date(c).getTime() / 1000);
      // what the chart compares: bytes in use where measured, else the file
      const series = live.length >= 2 ? live.map((s) => [s[0], s[2]]) : samples.map((s) => [s[0], s[1]]);
      let summary = t("effect_waiting");
      if (series.length >= 2 && changes.length) {
        const first = changes.find((c) => c >= series[0][0]) ?? changes[changes.length - 1];
        const before = [...series].reverse().find((s) => s[0] <= first) || series[0];
        const latest = series[series.length - 1];
        if (latest[0] > before[0] && before[1] > 0) {
          const delta = (latest[1] - before[1]) / before[1];
          summary = t(live.length >= 2 ? "effect_since_change_data" : "effect_since_change", {
            delta: `${delta <= 0 ? "−" : "+"}${percent(Math.abs(delta), this.lang)}`,
            bytes: bytes(Math.abs(latest[1] - before[1]), this.lang),
            date: dateTime(before[0], this.lang),
          });
        }
      } else if (series.length >= 2) {
        summary = t("effect_no_changes");
      }
      return html`<div class="card">
        <h2>${t("effect_title")}</h2>
        ${samples.length >= 2 ? this._sizeChart(samples, changes) : html`<p class="muted small">${t("effect_need_samples")}</p>`}
        <p class="small" style="margin:8px 0 0">${summary}</p>
        ${this._window.renderBar()}
        ${samples.length >= 2 && live.length < 2 ? html`<p class="muted small" style="margin:4px 0 0">${t("effect_data_soon")}</p>` : nothing}
      </div>`;
    }

    _sizeChart(all, changes) {
      // once the data line exists, its period is the chart: older file sizes
      // (before and after a repack) would squash the data changes flat
      const firstLive = all.find((s) => s[3] === 1 && s[2] > 0);
      const liveCount = all.filter((s) => s[3] === 1 && s[2] > 0).length;
      const samples = liveCount >= 2 ? all.filter((s) => s[0] >= firstLive[0]) : all;
      // full width since 2.0: a wider box keeps the labels at their size instead of scaling them up
      const w = this.narrow ? 320 : 960;
      const h = this.narrow ? 96 : 180;
      const left = 60; // room for the size labels, also in the larger phone font
      const xs = samples.map((s) => s[0]);
      const files = samples.map((s) => [s[0], s[1]]).filter((s) => s[1] > 0);
      const data = samples.filter((s) => s[3] === 1 && s[2] > 0).map((s) => [s[0], s[2]]);
      const values = [...files, ...data].map((s) => s[1]);
      const x0 = Math.min(...xs);
      const x1 = Math.max(...xs, x0 + 1);
      // a scale around the values, not from zero: a 3 % change must be visible
      const lo = Math.min(...values);
      const hi = Math.max(...values);
      const pad = Math.max((hi - lo) * 0.1, hi * 0.01, 1);
      const y0 = Math.max(lo - pad, 0);
      const y1 = hi + pad;
      const sx = (x) => left + ((x - x0) / (x1 - x0)) * (w - left);
      const sy = (y) => h - ((y - y0) / (y1 - y0)) * h;
      const path = (pts) => pts.map((p, i) => `${i ? "L" : "M"}${sx(p[0]).toFixed(1)},${sy(p[1]).toFixed(1)}`).join(" ");
      const toTime = (ev) => {
        const box = ev.currentTarget.getBoundingClientRect();
        const x = ((ev.clientX - box.left) / box.width) * w;
        return x0 + (Math.min(Math.max(x, left), w) - left) / (w - left) * (x1 - x0);
      };
      const clamp = (v) => Math.min(Math.max(v, x0), x1);
      const rawSel = this._window.selection();
      const drag = this._window.pointer(toTime);
      const sel = rawSel ? rawSel.map(clamp) : null;
      // the legend is text below the chart, readable at any width; on a phone
      // the axis shows the days alone, larger
      return html`<svg class="chart window" viewBox="0 0 ${w} ${h + 20}" role="img" aria-label=${this.t("effect_title")}
        @pointerdown=${drag.down} @pointermove=${drag.move} @pointerup=${drag.up}>
        ${sel ? svg`<rect x=${sx(Math.min(...sel))} y="0" width=${Math.max(Math.abs(sx(sel[1]) - sx(sel[0])), 1)} height=${h} fill="var(--primary-color)" opacity="0.15"></rect>` : nothing}
        ${svg`<line x1=${left} x2=${w} y1="0" y2="0" stroke="var(--divider-color)"></line>
          <line x1=${left} x2=${w} y1=${h} y2=${h} stroke="var(--divider-color)"></line>
          <text class="ax" x=${left - 4} y="12" font-size="12" text-anchor="end" fill="var(--secondary-text-color)">${bytes(y1, this.lang)}</text>
          <text class="ax" x=${left - 4} y=${h} font-size="12" text-anchor="end" fill="var(--secondary-text-color)">${bytes(y0, this.lang)}</text>
          ${changes.filter((c) => c >= x0 && c <= x1).map((c) => svg`<line x1=${sx(c)} x2=${sx(c)} y1="0" y2=${h} stroke="var(--warning-color, #ffa600)" stroke-dasharray="3 3"></line>`)}
          ${files.length >= 2 ? svg`<path d=${path(files)} fill="none" stroke="var(--secondary-text-color)" stroke-width="1.25" stroke-dasharray="4 3"></path>` : nothing}
          ${data.length >= 2 ? svg`<path d=${path(data)} fill="none" stroke="var(--sm-c1)" stroke-width="2"></path>` : nothing}
          <text class="ax long" x=${left} y=${h + 16} font-size="12" fill="var(--secondary-text-color)">${dateTime(x0, this.lang)}</text>
          <text class="ax long" x=${w} y=${h + 16} font-size="12" text-anchor="end" fill="var(--secondary-text-color)">${dateTime(x1, this.lang)}</text>
          <text class="ax short" x=${left} y=${h + 17} font-size="12" fill="var(--secondary-text-color)">${dateOnly(x0, this.lang)}</text>
          <text class="ax short" x=${w} y=${h + 17} font-size="12" text-anchor="end" fill="var(--secondary-text-color)">${dateOnly(x1, this.lang)}</text>`}
      </svg>
      <div class="legend chart-legend">
        ${data.length >= 2 ? html`<span><i class="key" style="border-top:2px solid var(--sm-c1)"></i>${this.t("effect_legend_data")}</span>` : nothing}
        <span><i class="key" style="border-top:1.5px dashed var(--secondary-text-color)"></i>${this.t("effect_legend_file")}</span>
        <span><i class="key" style="border-top:1.5px dashed var(--warning-color, #ffa600)"></i>${this.t("effect_legend_change")}</span>
      </div>`;
    }

    // ----------------------------------------------------------- explorer

    _renderExplorer(ent) {
      const t = this.t;
      const view = this._view || "top";
      return html`<section class="card" id="sec-entities" tabindex="-1" aria-labelledby="sec-entities-title">
        <div class="fold-head"><h2 class="fold-title" id="sec-entities-title">${t("entities_title")}</h2></div>
        <div class="row" style="margin-bottom:12px">
          <div class="segmented" role="tablist">
            ${["top", "groups", "all"].map(
              (v) => html`<button role="tab" aria-selected=${v === view ? "true" : "false"}
                @click=${() => { this._view = v; this._limit = FIRST; }}>${t(`view_${v}`)}</button>`
            )}
          </div>
          <span class="spacer"></span>
          <span class="muted small">${t("view_total", { n: number(ent.rows.length, this.lang), bytes: bytes(ent.total_bytes, this.lang) })}</span>
        </div>
        ${view === "groups" ? this._renderGroups(ent) : view === "all" ? this._renderAll(ent) : this._renderTop(ent)}
      </section>`;
    }

    _renderTop(ent) {
      const t = this.t;
      // orphaned entities are one line here, not a row each: they have no
      // retention to set, only their history to delete
      const top = ent.rows.filter((r) => r.top || this._draft.has(r.entity_id));
      const rows = top.filter((r) => !r.orphan);
      const orphans = ent.rows.filter((r) => r.orphan);
      // the history only: what the orphans cleanup frees (statistics are their own target)
      const orphanBytes = orphans.reduce((a, r) => a + (r.est_state_bytes ?? r.est_bytes ?? 0), 0);
      const max = rows.reduce((m, r) => Math.max(m, r.est_bytes), 1);
      // counted from what this view shows: the rows, the orphan line, the
      // rest; each entity in exactly one of them
      const size = (list) => list.reduce((a, r) => a + (r.est_bytes || 0), 0);
      const shown = new Set(rows.map((r) => r.entity_id));
      const rest = ent.rows.filter((r) => !r.orphan && !shown.has(r.entity_id));
      const restBytes = size(rest);
      const share = ent.total_bytes ? size(rows) / ent.total_bytes : 0;
      return html`
        <p class="muted small" style="margin-top:0">${t("top_hint", { n: rows.length, share: percent(share, this.lang) })}</p>
        ${orphans.length
          ? html`<div class="list-row orphan-line">
              <div>${t("top_orphans", { n: number(orphans.length, this.lang) })}
                <div class="muted small">${t("top_orphans_hint")}</div></div>
              <div class="num"><b>${bytes(orphanBytes, this.lang)}</b></div>
              <div class="row">
                <button class="btn" @click=${() => this._goTo("entities", { view: "all", orphans: true })}>${t("rec_show_list")}</button>
                <button class="btn danger" ?disabled=${!!this._working || this._dbDamaged()} title=${this._dbDamaged() ? t("cl_damaged_title") : nothing}
                  @click=${() => this._previewAndClean(["orphans"])}>${t("orphan_delete")}</button>
              </div>
            </div>`
          : nothing}
        ${this._table(rows, max)}
        ${rest.length
          ? html`<div class="restline">
              <span>${t("top_rest", { n: number(rest.length, this.lang), bytes: bytes(restBytes, this.lang), share: percent(ent.total_bytes ? restBytes / ent.total_bytes : 0, this.lang) })}</span>
              <button class="btn" @click=${() => (this._view = "all")}>${t("top_show_all")}</button>
            </div>`
          : nothing}`;
    }

    _groups(ent) {
      const groups = new Map();
      for (const r of ent.rows) {
        const key = r.integration || r.domain;
        if (!groups.has(key)) groups.set(key, { key, rows: [], bytes: 0, advice: [], saving: 0 });
        const g = groups.get(key);
        g.rows.push(r);
        g.bytes += r.est_bytes;
        if (r.advice?.action) {
          g.advice.push(r.entity_id);
          g.saving += r.advice.saving || 0;
        }
      }
      return [...groups.values()].sort((a, b) => b.bytes - a.bytes);
    }

    _renderGroups(ent) {
      const t = this.t;
      const groups = this._groups(ent);
      const open = this._openGroups || new Set();
      const total = ent.total_bytes || 1;
      return html`${groups.map((g) => {
        const isOpen = open.has(g.key);
        const max = g.rows.reduce((m, r) => Math.max(m, r.est_bytes), 1);
        return html`<div class="group">
          <div class="group-head">
            <button class="linklike group-toggle" aria-expanded=${isOpen ? "true" : "false"} @click=${() => {
              const s = new Set(open);
              isOpen ? s.delete(g.key) : s.add(g.key);
              this._openGroups = s;
            }}>
              <span class="chev" aria-hidden="true">${isOpen ? "▾" : "▸"}</span>
              <span><b>${this._integrationName(g.key)}</b> <span class="muted small">${t("group_count", { n: g.rows.length })}</span></span>
            </button>
            <span class="spacer"></span>
            ${g.advice.length
              ? html`<button class="btn" @click=${() => this._accept(g.advice)}>${t("group_accept", { n: g.advice.length, bytes: bytes(g.saving, this.lang) })}</button>`
              : nothing}
            <button class="linklike small" @click=${() => this._drillIntegration(g.key)}>${t("group_list")}</button>
            <span class="num"><b>${bytes(g.bytes, this.lang)}</b></span>
          </div>
          <div class="bar"><div style="width:${Math.max((g.bytes / total) * 100, 0.5)}%;background:var(--sm-c1)"></div></div>
          ${isOpen ? this._table(g.rows.slice(0, PAGE), max) : nothing}
        </div>`;
      })}`;
    }

    /** Rows of one treemap level: integrations, or the devices of one integration. */
    _fillTiles(ent) {
      const measure = this._measure === "rows" ? (r) => r.rows_24h || 0 : (r) => r.est_bytes || 0;
      const level = this._tmLevel;
      const groups = new Map();
      for (const r of ent.rows) {
        if (r.orphan) continue;
        const integration = r.integration || r.domain;
        if (level && integration !== level) continue;
        const key = level ? (r.device ? `d:${r.device}` : `e:${r.entity_id}`) : integration;
        if (!groups.has(key)) groups.set(key, { key, integration, device: r.device, rows: [], value: 0, bytes: 0 });
        const g = groups.get(key);
        g.rows.push(r);
        g.value += measure(r);
        g.bytes += r.est_bytes || 0;
      }
      const tiles = [...groups.values()].filter((g) => g.value > 0).sort((a, b) => b.value - a.value);
      if (level || this._measure === "rows") return tiles;
      // the parts that are no entity's history, so the map adds up to the database
      const orphans = ent.rows.filter((r) => r.orphan);
      const orphanBytes = orphans.reduce((a, r) => a + (r.est_bytes || 0), 0);
      const eventBytes = (ent.events || []).reduce((a, e) => a + (e.est_bytes || 0), 0);
      const entityBytes = ent.rows.reduce((a, r) => a + (r.est_bytes || 0), 0);
      const tableBytes = Object.values(ent.table_sizes || {}).reduce((a, v) => a + (v || 0), 0);
      const restBytes = tableBytes - entityBytes - eventBytes;
      const extra = [
        { key: "__orphans", special: "orphans", value: orphanBytes, bytes: orphanBytes, rows: orphans },
        { key: "__events", special: "events", value: eventBytes, bytes: eventBytes, rows: [] },
        { key: "__rest", special: "rest", value: restBytes, bytes: restBytes, rows: [] },
      ].filter((g) => g.value > 0);
      return [...tiles, ...extra].sort((a, b) => b.value - a.value);
    }

    /** Open what a tile that is no integration stands for. */
    _openSpecial(g) {
      if (g.special === "orphans") this._goTo("entities", { view: "all", orphans: true });
      else if (g.special === "events") this._openSection("rules", "evret");
    }

    async _openSection(tab, id) {
      this._setTab(tab);
      this._setFold(id, true);
      await this.updateComplete;
      this.renderRoot.getElementById?.(`sec-${id}`)?.scrollIntoView({ block: "start" });
    }

    _tileName(g) {
      if (g.special) return this.t(`fill_${g.special}`);
      if (!this._tmLevel) return this._integrationName(g.key);
      return g.device || g.rows[0]?.name || g.key.slice(2);
    }

    /** What fills the database: a treemap down to the device, and the device beside it. */
    _renderFill(ent) {
      const t = this.t;
      const tiles = this._fillTiles(ent);
      if (!tiles.length && !this._tmLevel) return nothing;
      const total = tiles.reduce((a, g) => a + g.value, 0) || 1;
      // Tiles under one percent become one quiet "more" tile, so the map has no unreadable slivers.
      const big = tiles.filter((g, i) => i < 14 && g.value / total >= 0.01);
      const rest = tiles.slice(big.length);
      const shown = rest.length
        ? [...big, { key: "__more", more: rest.length, value: rest.reduce((a, g) => a + g.value, 0), rows: [] }]
        : big;
      // the phone gets a squarer map, so names stay readable at its width
      const W = this.narrow ? 360 : 640;
      const H = this.narrow ? 400 : 360;
      const rects = squarify(shown.map((g) => ({ g, v: g.value })), 0, 0, W, H);
      const showRest = this._tmPick === "__more";
      const selected = this._tmLevel && !showRest ? tiles.find((g) => g.key === this._tmPick) || tiles[0] : null;
      const value = (g) => (this._measure === "rows" ? t("fill_rows", { n: number(g.value, this.lang) }) : bytes(g.value, this.lang));
      const pick = (g) => {
        if (g.more) this._tmPick = "__more";
        else if (g.special) this._openSpecial(g);
        else if (!this._tmLevel) {
          this._tmLevel = g.key;
          this._tmPick = undefined;
        } else this._tmPick = g.key;
      };
      const key = (ev, g) => {
        if (ev.key === "Enter" || ev.key === " ") {
          ev.preventDefault();
          pick(g);
        }
      };
      return html`<section class="card fill" id="sec-fill" aria-labelledby="sec-fill-title">
        <div class="fold-head"><h2 class="fold-title" id="sec-fill-title">${t("fill_title")}</h2><span class="spacer"></span>
          <div class="segmented" role="group" aria-label=${t("fill_measure")}>
            ${["size", "rows"].map((m) => html`<button aria-pressed=${(this._measure || "size") === m ? "true" : "false"}
              @click=${() => (this._measure = m)}>${t(`fill_measure_${m}`)}</button>`)}
          </div>
        </div>
        ${ent.size_source === "recorder" ? html`<p class="small muted" style="margin:0 0 8px">${t("fill_from_recorder")}</p>` : nothing}
        <nav class="crumbs" aria-label=${t("fill_level")}>
          ${this._tmLevel
            ? html`<button class="linklike" @click=${() => { this._tmLevel = undefined; this._tmPick = undefined; }}>${t("fill_all")}</button>
                <span aria-hidden="true">›</span><span aria-current="location">${this._integrationName(this._tmLevel)} · ${value({ value: total })}</span>`
            : html`<span aria-current="location">${t("fill_all")} · ${value({ value: total })}</span>`}
        </nav>
        ${this._tmLevel && ent.rows.some((r) => r.integration === this._tmLevel)
          ? this._groupRuleControl(`integration:${this._tmLevel}`, this._integrationName(this._tmLevel))
          : nothing}
        <div class="fill-grid">
          <div class="fill-map">
            <svg class="treemap big" viewBox="0 0 ${W} ${H}" role="group" aria-label=${t("treemap_label")}>
              ${rects.map((r, i) => {
                const box = { x: r.x + 2, y: r.y + 2, w: Math.max(r.w - 4, 0), h: Math.max(r.h - 4, 0) };
                if (r.g.more || r.g.special) {
                  // quiet tiles: the small rest (a list beside the map), deleted entities, events, the rest of the file
                  const label = `${r.g.more ? t("fill_more", { n: r.g.more }) : this._tileName(r.g)}: ${value(r.g)}`;
                  const action = r.g.more || r.g.special !== "rest";
                  return action
                    ? svg`<g class="tm more ${showRest && r.g.more ? "on" : ""}" tabindex="0" role="button" aria-label=${label}
                        @click=${() => pick(r.g)} @keydown=${(ev) => key(ev, r.g)}>
                        <rect x=${box.x} y=${box.y} width=${box.w} height=${box.h} rx="8"><title>${label}</title></rect></g>`
                    : svg`<g class="tm more rest" role="img" aria-label=${label}>
                        <rect x=${box.x} y=${box.y} width=${box.w} height=${box.h} rx="8"><title>${label}</title></rect></g>`;
                }
                const on = selected && r.g.key === selected.key;
                const label = `${this._tileName(r.g)}: ${value(r.g)} (${percent(r.g.value / total, this.lang)})`;
                return svg`<g class="tm ${on ? "on" : ""}" tabindex="0" role="button" aria-pressed=${on ? "true" : "false"} aria-label=${label}
                  @click=${() => pick(r.g)} @keydown=${(ev) => key(ev, r.g)}>
                  <rect x=${box.x} y=${box.y} width=${box.w} height=${box.h} rx="8" fill=${TM_COLORS[i % TM_COLORS.length]}><title>${label}</title></rect></g>`;
              })}
              ${/* The shortened names sit on a layer of their own: each tile's label names it in full. */ ""}
              <g class="tm-text" aria-hidden="true">
                ${rects.map((r, i) => {
                  if (r.w <= 70 || r.h <= 34) return nothing;
                  const quiet = r.g.more || r.g.special;
                  const color = quiet ? null : TM_COLORS[i % TM_COLORS.length];
                  const name = r.g.more ? t("fill_more", { n: r.g.more }) : this._tileName(r.g);
                  return svg`<text x=${r.x + 12} y=${r.y + 24} class="tm-label" fill=${color ? readableOn(color) : "currentColor"}>${this._clip(name, r.w)}</text>
                    ${r.g.more ? nothing : svg`<text x=${r.x + 12} y=${r.y + r.h - 12} class="tm-sub" fill=${color ? readableOn(color) : "currentColor"}>${value(r.g)}</text>`}`;
                })}
              </g>
            </svg>
            ${tiles.length
              ? html`<p class="muted small">${t(this._tmLevel ? "fill_hint_devices" : "fill_hint_integrations", { n: tiles.filter((g) => !g.special).length })}</p>`
              : html`<p class="muted">${t("fill_level_empty")}</p>`}
          </div>
          <aside class="fill-sheet" aria-live="polite">
            ${selected
              ? this._renderDeviceSheet(selected, total)
              : showRest
              ? this._renderFillTop(rest.filter((g) => g.special !== "rest"), total, pick, value, t("fill_more_title", { n: rest.length }), rest.length)
              : tiles.length
              ? this._renderFillTop(tiles.filter((g) => !g.special), total, pick, value, t(this._tmLevel ? "fill_biggest_devices" : "fill_biggest"))
              : nothing}
          </aside>
        </div>
      </section>`;
    }

    _clip(text, width) {
      const max = Math.max(4, Math.floor((width - 24) / 7.5));
      return text.length > max ? `${text.slice(0, max - 1)}…` : text;
    }

    /** Before a pick: the biggest integrations as a list, one click to their devices. */
    _renderFillTop(tiles, total, pick, value, title, limit = 6) {
      const t = this.t;
      return html`<h3>${title}</h3>
        <ol class="fill-top">${tiles.slice(0, limit).map((g) => html`<li>
          <button class="linklike" @click=${() => pick(g)}>${this._tileName(g)}</button>
          <span class="muted small">${t("group_count", { n: g.rows.length })}</span>
          <span class="spacer"></span><b>${value(g)}</b>
          <div class="bar"><div style="width:${Math.max((g.value / total) * 100, 1)}%"></div></div>
        </li>`)}</ol>`;
    }

    /** One device (or entity without device): its entities with their retention, into the draft. */
    _renderDeviceSheet(g, total) {
      const t = this.t;
      const rows = [...g.rows].sort((a, b) => (b.est_bytes || 0) - (a.est_bytes || 0));
      const perDay = rows.reduce((a, r) => a + (r.rows_24h || 0), 0);
      const advice = rows.filter((r) => r.advice?.action && this._effective(r) !== r.advice.action).map((r) => r.entity_id);
      return html`<div class="muted small">${this._integrationName(g.integration)}${g.device ? ` · ${t("fill_device")}` : ""}</div>
        <h3 class="sheet-title">${this._tileName(g)}</h3>
        <div class="kpis small">
          <div class="kpi"><div class="v">${bytes(g.bytes, this.lang)}</div><div class="l">${t("fill_share", { share: percent(g.bytes / (this._entities?.total_bytes || total), this.lang) })}</div></div>
          <div class="kpi"><div class="v">${number(perDay, this.lang)}</div><div class="l">${t("fill_rows_day")}</div></div>
          <div class="kpi"><div class="v">${number(rows.length, this.lang)}</div><div class="l">${t("fill_entities")}</div></div>
        </div>
        ${advice.length
          ? html`<button class="btn primary" @click=${() => this._accept(advice)}>${t("fill_accept", { n: advice.length })}</button>`
          : nothing}
        ${g.device && rows[0]?.device_id ? this._groupRuleControl(`device:${rows[0].device_id}`, this._tileName(g)) : nothing}
        ${this._recordingChips(rows)}
        <ul class="fill-ents">${rows.slice(0, 12).map((r) => html`<li class=${this._draft.has(r.entity_id) ? "changed" : ""}>
          <div class="row"><button class="linklike" @click=${() => this._openDetail(r.entity_id)}>${r.name}</button>
            <span class="spacer"></span><span class="num">${bytes(r.est_bytes, this.lang)}</span></div>
          <div class="row"><label class="muted small">${t("col_retention")}</label>${this._tierSelect(r, (v) => this._setOwn([r], v))}</div>
          <div class="chips">${this._noteChips(r.advice)}</div>
        </li>`)}</ul>
        ${rows.length > 12 ? html`<button class="linklike" @click=${() => this._drillIntegration(g.integration)}>${t("group_list")}</button>` : nothing}`;
    }

    /** Whether a device's entities are recorded: off, partly, or ending at the next restart. */
    _recordingChips(rows) {
      const t = this.t;
      const live = rows.filter((r) => !r.orphan);
      const off = live.filter((r) => r.recorded === false).length;
      const ending = live.filter((r) => r.recorded !== false && (r.rule_excluded || r.excluded)).length;
      const chips = [];
      if (live.length && off === live.length) chips.push(t("rec_off"));
      else if (off) chips.push(t("rec_partly", { n: number(off, this.lang), total: number(live.length, this.lang) }));
      if (ending) chips.push(t("rec_ending", { n: number(ending, this.lang) }));
      return chips.length ? html`<div class="chips rec-state">${chips.map((c) => html`<span class="tag">${c}</span>`)}</div>` : nothing;
    }

    _drillIntegration(key) {
      // like every drill-down: fresh filters, and the focus goes to the list
      this._goTo("entities", { view: "all", facets: { integration: key || "" } });
    }


    _filteredRows(rows) {
      const q = (this._search || "").trim().toLowerCase();
      let out = rows.filter((r) => {
        if (this._domain && r.domain !== this._domain) return false;
        if (this._onlyOrphans && !r.orphan) return false;
        if (this._onlyChanged && !this._draft.has(r.entity_id) && r.tier === "default" && !r.excluded) return false;
        if (this._onlyAdvice && !r.advice?.action) return false;
        const f = this._facets || {};
        if (f.integration && (r.integration || r.domain) !== f.integration) return false;
        if (f.kind && r.advice?.kind !== f.kind) return false;
        if (f.device && (r.device || "") !== f.device) return false;
        // "disabled": disabled in Home Assistant, but something switched on still names it
        if (f.used === "disabled" ? !(r.disabled && r.used === "yes") : f.used && r.used !== f.used) return false;
        if (f.defined && r.defined_in !== f.defined) return false;
        // the saved retention: a row changed in the draft stays in the list
        // excluded in YAML: not recorded, whatever the tier says
        if (f.retention && (r.excluded_by_yaml ? "excluded" : this._original(r)) !== f.retention) return false;
        if (f.status && !statusIs(r, f.status)) return false;
        if (f.age) {
          const limit = Date.now() / 1000 - Number(f.age) * 86400;
          if (r.newest && r.newest >= limit) return false;
          if (!r.newest && !r.rows) return false;
        }
        if (!q) return true;
        return [r.entity_id, r.name, r.integration, r.area, r.device].some((v) => (v || "").toLowerCase().includes(q));
      });
      if (this._sort === "rate") out = [...out].sort((a, b) => b.rows_24h - a.rows_24h);
      else if (this._sort === "name") out = [...out].sort((a, b) => (a.name || "").localeCompare(b.name || "", this.lang));
      return out;
    }

    _renderFacets(ent, rows) {
      return html`<sm-facets .host=${this} .rows=${ent.rows} .matches=${rows} .facets=${this._facets} .selected=${this._selected} .open=${this._facetsOpen}
        @open-change=${(e) => (this._facetsOpen = e.detail)}
        @facets-change=${(e) => { this._facets = e.detail; this._limit = FIRST; }}
        @select-matching=${() => (this._selected = new Set([...this._selected, ...rows.map((r) => r.entity_id)]))}></sm-facets>`;
    }

    _renderAll(ent) {
      const t = this.t;
      const domains = [...new Set(ent.rows.map((r) => r.domain))].sort();
      const rows = this._filteredRows(ent.rows);
      const max = rows.reduce((m, r) => Math.max(m, r.est_bytes), 1);
      const shown = rows.slice(0, this._limit);
      return html`
        <div class="filters">
          <input type="search" placeholder=${t("search")} .value=${this._search}
            @input=${(e) => { this._search = e.target.value; this._limit = FIRST; }} />
          <select @change=${(e) => { this._domain = e.target.value; this._limit = FIRST; }} aria-label=${t("all_domains")}>
            <option value="">${t("all_domains")}</option>
            ${domains.map((d) => html`<option value=${d} ?selected=${d === this._domain}>${d}</option>`)}
          </select>
          <select @change=${(e) => (this._sort = e.target.value)} aria-label=${t("sort_label")}>
            ${["size", "rate", "name"].map((s) => html`<option value=${s} ?selected=${s === this._sort}>${t(`sort_${s}`)}</option>`)}
          </select>
          <button class="chip" aria-pressed=${this._onlyAdvice ? "true" : "false"}
            @click=${() => (this._onlyAdvice = !this._onlyAdvice)}>${t("filter_advice")}</button>
          <button class="chip" aria-pressed=${this._onlyChanged ? "true" : "false"}
            @click=${() => (this._onlyChanged = !this._onlyChanged)}>${t("filter_changed")}</button>
          <button class="chip" aria-pressed=${this._onlyOrphans ? "true" : "false"}
            @click=${() => (this._onlyOrphans = !this._onlyOrphans)}>${t("filter_orphans")}</button>
        </div>
        ${ent.disabled_used && (this._facets || {}).used !== "disabled"
          ? html`<div class="banner" style="margin-bottom:8px">
              <div class="txt">⚠ ${t("disabled_used_banner", { n: number(ent.disabled_used, this.lang) })}</div>
              <button class="btn" @click=${() => { this._facets = { used: "disabled" }; this._facetsOpen = true; this._limit = FIRST; }}>${t("disabled_used_show")}</button>
            </div>`
          : nothing}
        ${this._renderFacets(ent, rows)}
        ${this._selected.size
          ? html`<div class="banner info" style="margin-bottom:8px">
              <div class="txt">${t("selected", { n: this._selected.size })}</div>
              ${this._tierSelect(null, (v) => this._setSelected(ent, v), t("set_for_selection"))}
              <button class="btn" @click=${() => (this._selected = new Set())}>${t("clear_selection")}</button>
            </div>`
          : nothing}
        ${this._table(shown, max, true)}
        ${rows.length > this._limit
          ? html`<div class="row" style="justify-content:center;margin-top:12px">
              <button class="btn" @click=${() => (this._limit += PAGE)}>${t("show_more", { n: Math.min(PAGE, rows.length - this._limit) })}</button></div>`
          : nothing}`;
    }

    _table(rows, max, selectable = false) {
      const t = this.t;
      const allSelected = selectable && rows.length > 0 && rows.every((r) => this._selected.has(r.entity_id));
      return html`<table class="responsive ${selectable ? "" : "noselect"}">
        <thead><tr>
          ${selectable
            ? html`<th style="width:28px"><input type="checkbox" .checked=${allSelected} aria-label=${t("select_all_label")}
                @change=${(e) => {
                  const s = new Set(this._selected);
                  rows.forEach((r) => (e.target.checked ? s.add(r.entity_id) : s.delete(r.entity_id)));
                  this._selected = s;
                }} /></th>`
            : nothing}
          <th>${t("col_entity")}</th>
          <th class="num">${t("col_size")}</th>
          <th class="num">${t("col_rate")}</th>
          <th>${t("col_retention")}</th>
        </tr></thead>
        <tbody>${rows.map((r) => this._row(r, max, selectable))}</tbody>
      </table>`;
    }

    _row(r, max, selectable) {
      const t = this.t;
      const changed = this._draft.has(r.entity_id);
      const meta = [r.entity_id, r.integration, r.area].filter(Boolean).join(" · ");
      const advice = r.advice;
      const suggestion = advice?.action && this._effective(r) !== advice.action;
      return html`<tr class=${changed ? "changed" : ""}>
        ${selectable
          ? html`<td class="c-check"><input type="checkbox" .checked=${this._selected.has(r.entity_id)} aria-label=${r.entity_id}
              @change=${(e) => {
                const s = new Set(this._selected);
                e.target.checked ? s.add(r.entity_id) : s.delete(r.entity_id);
                this._selected = s;
              }} /></td>`
          : nothing}
        <td class="c-ent ent">
          <div class="n"><button class="linklike" @click=${() => this._openDetail(r.entity_id)}>${r.name}</button>
            ${r.orphan ? html`<span class="tag bad">${t("orphan")}</span>` : nothing}
            ${r.disabled ? html`<span class="tag ${r.used === "yes" ? "warn" : ""}" title=${r.used === "yes" ? t("disabled_used_hint") : ""}>${t("tag_disabled")}</span>` : nothing}
            ${r.excluded_by_yaml ? html`<span class="tag">${t("excluded_by_yaml")}</span>` : nothing}
            ${r.excluded && !r.recorded ? html`<span class="tag ok">${t("tier_excluded")}</span>` : nothing}
          </div>
          <div class="i">${meta}</div>
          <div class="chips">
            ${suggestion
              ? html`<button class="tag ${advice.conflict ? "warn" : "ok"} tagbtn" title=${this._reasonText(advice, r)}
                  aria-label=${t("action_for", { action: t("suggested", { tier: this._tierLabel(advice.action) }), what: r.name || r.entity_id })}
                  @click=${() => this._accept([r.entity_id])}>${advice.conflict ? "⚠ " : ""}${t("suggested", { tier: this._tierLabel(advice.action) })}</button>`
              : nothing}
            ${this._noteChips(advice)}
          </div>
        </td>
        <td class="c-size num">${bytes(r.est_bytes, this.lang)}
          <div class="sizebar" style="width:${Math.max((r.est_bytes / max) * 100, 1)}%"></div></td>
        <td class="c-rate num">${rate(r.rows_24h, t, this.lang)}</td>
        <td class="c-tier">${r.orphan
          ? html`<button class="btn danger" ?disabled=${!!this._working || this._dbDamaged()} aria-label=${t("action_for", { action: t("orphan_delete"), what: r.name || r.entity_id })}
              @click=${() => this._previewAndClean(["orphans"], { entity_ids: [r.entity_id] })}>${t("orphan_delete")}</button>`
          : this._tierSelect(r, (v) => this._setOwn([r], v))}</td>
      </tr>`;
    }

    _tierSelect(row, onChange, placeholder) {
      const t = this.t;
      const value = row ? this._effective(row) : "";
      // named per row: a screen reader hears whose retention it is
      const name = row ? row.name || row.entity_id : "";
      const why = this._keepLonger().unavailable;
      const option = (tier) => {
        const locked = this._tierLocked(row, tier);
        const label = tier === "default" && row?.group ? this._groupLabel(row.group) : this._tierLabel(tier);
        const off = (locked || (why && this._isLonger(tier))) && tier !== value;
        return html`<option value=${tier} ?selected=${tier === value} ?disabled=${off}>${label}${locked ? ` (${t("tier_locked")})` : ""}</option>`;
      };
      return html`<select aria-label=${row ? t("retention_for", { name }) : placeholder || t("col_retention")} ?disabled=${row?.excluded_by_yaml} .value=${live(value)}
        @change=${(e) => { onChange(e.target.value); if (!row) e.target.value = ""; }}>
        ${placeholder ? html`<option value="" selected disabled>${placeholder}</option>` : nothing}
        ${option("default")}
        ${row && (row.rule || value === "standard") ? option("standard") : nothing}
        <optgroup label=${t("tier_longer")}>${this._longOptions(value).map(option)}</optgroup>
        <optgroup label=${t("tier_shorter")}>${this._shortOptions(value).map(option)}</optgroup>
      </select>`;
    }

    /** The usual times longer than the standard, and the one that is set. */
    _longOptions(current) {
      const usual = Object.keys(LONG_DAYS);
      return (tierDays(current) && !usual.includes(current) ? [...usual, current] : usual).filter((k) => this._isLonger(k)).sort((a, b) => a - b);
    }

    _shortOptions(current) {
      const usual = [...Object.keys(LONG_DAYS), ...TIER_ORDER.slice(1)];
      return (tierDays(current) && !usual.includes(current) ? [...usual, current] : usual)
        .filter((k) => !this._isLonger(k)).sort((a, b) => (tierDays(b) - tierDays(a)) || /** @type {any} */ (a === "excluded") - /** @type {any} */ (b === "excluded"));
    }

    /** One tier for everything ticked; what something reads for longer stays, as in its own list. */
    _setSelected(ent, tier) {
      const picked = ent.rows.filter((r) => this._selected.has(r.entity_id));
      const free = picked.filter((r) => !this._tierLocked(r, tier));
      this._setOwn(free, tier);
      const n = picked.length - free.length;
      if (n) this._showToast(this.t("bulk_locked", { n }));
    }

    /**
     * Whether longer is possible and in force, and what is left to do by hand (keep_longer.py).
     * @returns {import("./panel.js").KeepLonger}
     */
    _keepLonger() {
      return this._entities?.keep_longer || this._overview?.data?.recorder?.keep_longer || {};
    }

    /** The step in configuration.yaml that keeping something this many days would need. */
    _handStepFor(days) {
      const k = this._keepLonger();
      if (!k.by_hand || k.unavailable || !this._isLonger(String(days))) return null;
      const set = Math.max(days, k.longest || 0);
      const step = { now: k.line, standard: this._entities?.keep_days ?? this._overview?.data?.database?.keep_days };
      if ((k.line ?? 0) < set) return { ...step, do: k.line == null ? "add" : "change", set };
      return k.recorder < set && (k.line === set || (k.asked || []).includes(k.line)) ? { ...step, do: "restart", set: k.line } : null;
    }

    /** What to write into configuration.yaml, ready to copy. The number is only made larger. */
    _renderHandStep(step) {
      if (!step) return nothing;
      const t = this.t;
      if (step.do === "restart" || step.do === "lower") return html`<p class="hand-step">${t(`hand_${step.do}`, step)}</p>`;
      return html`<div class="hand-step">
        <p><b>${t("hand_title")}</b></p>
        <p>${t(`hand_${step.do}`, step)}</p>
        <pre>${`recorder:\n  purge_keep_days: ${step.set}`}</pre>
        <p class="small">${t("hand_rest", step)}</p>
      </div>`;
    }

    /** The days everything keeps that has no time of its own. */
    _standardDays() {
      return this._entities?.keep_days ?? this._overview?.data?.database?.keep_days ?? HA_DEFAULT_KEEP_DAYS;
    }

    /** Whether a change of tier keeps more than before (an hour to a week, a week to the standard). */
    _keepsMore(before, after) {
      const days = (tier) => (tier === "excluded" ? -1 : tierDays(tier) ?? this._standardDays());
      return days(after) > days(before);
    }

    /** Whether a tier keeps an entity longer than everything else. */
    _isLonger(tier) {
      return (tierDays(tier) || 0) > this._standardDays();
    }

    /**
     * Usage protection: a tier shorter than what a dashboard shows is offered locked, and one shorter
     * than the standard when a helper or a program outside Home Assistant reads the history itself,
     * unless the entity already keeps less, so raising it towards the need stays possible. What is
     * saved now can always be chosen again.
     */
    _tierLocked(row, tier) {
      const used = row?.advice?.used;
      if (!used || tier === this._original(row)) return false;
      const min = Math.max(used.min_days || 0, used.history ? this._standardDays() : 0);
      const days = tierDays(tier);
      if (!min || days === undefined || days >= min) return false;
      const now = tierDays(this._effective(row));
      return now === undefined || days < now;
    }

    // ----------------------------------------------------------- settings

    _settingsState(rec) {
      if (!this._settingsDraft) {
        this._settingsDraft = {
          filters: JSON.parse(JSON.stringify(rec.filters || {})),
          settings: { ...(rec.settings || {}) },
        };
      }
      return this._settingsDraft;
    }

    /** Something in the recorder settings is changed and not saved yet. */
    _settingsChanged(rec) {
      const d = this._settingsDraft;
      if (!d) return false;
      // an emptied field (null) is a change where nothing was set
      const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
      const was = { settings: rec.settings || {}, filters: rec.filters || {} };
      return ["settings", "filters"].some((part) =>
        [...new Set([...Object.keys(d[part]), ...Object.keys(was[part])])].some((k) => !same(d[part][k], was[part][k])));
    }

    _renderSettings(ent) {
      const t = this.t;
      const rec = this._overview.data.recorder;
      const orphans = rec.exclusion_orphans || { entities: [], domains: [], entity_globs: [] };
      const orphanCount = orphans.entities.length + orphans.domains.length + orphans.entity_globs.length;
      return this._section(
        "settings",
        {
          title: t("settings_title"),
          icon: "mdi:database-cog-outline",
          warn: !!orphanCount,
          sub: orphanCount ? t("orphans_text", { n: orphanCount }) : t("set_rec"),
          fold: true,
          open: this._settingsChanged(rec),
        },
        () => this._settingsBody(rec, ent, orphans, orphanCount)
      );
    }

    _settingsBody(rec, ent, orphans, orphanCount) {
      const t = this.t;
      const st = this._settingsState(rec);
      const locked = rec.locked_settings || {};
      const eff = rec.effective_settings || {};
      const update = () => (this._settingsDraft = { ...st });
      const lockNote = html`<ha-icon class="lock" icon="mdi:lock-outline"></ha-icon>${t("setting_locked")}`;
      const numberField = (key, icon, min, max, unit) => {
        const isLocked = key in locked;
        const text = (note) => html`<ha-icon icon=${icon}></ha-icon>
          <span class="txt"><span class="name">${t(`setting_${key}`)}</span><span class="muted small">${note}</span></span>`;
        if (isLocked) return html`<div class="set-row">${text(lockNote)}<b class="set-value">${number(locked[key], this.lang)} ${unit}</b></div>`;
        const read = (e) => {
          const v = e.target.value === "" ? null : Number(e.target.value);
          st.settings = { ...st.settings, [key]: v };
          update();
          return v;
        };
        return html`<label class="set-row field">${text(t(`setting_${key}_hint`))}
          <span class="set-input"><input type="number" name=${key} min=${min} max=${max} .value=${String(st.settings[key] ?? "")} placeholder=${String(eff[key] ?? "")}
            @input=${read}
            @change=${(e) => { const v = read(e); if (key === "purge_keep_days" && v) this._loadWhatif([v]); }} />
            <span class="muted small">${unit}</span></span></label>`;
      };
      const toggleField = (key, icon) => {
        const isLocked = key in locked;
        const value = isLocked ? locked[key] : st.settings[key] ?? eff[key];
        return html`<label class="set-row switch-line"><ha-icon icon=${icon}></ha-icon>
          <span class="txt"><span class="name">${t(`setting_${key}`)}</span>
            <span class="muted small">${isLocked ? lockNote : t(`setting_${key}_hint`, { time: hourClock(4, this.lang, 12) })}</span></span>
          <input type="checkbox" role="switch" name=${key} .checked=${!!value} ?disabled=${isLocked}
            @change=${(e) => { st.settings = { ...st.settings, [key]: e.target.checked }; update(); }} />
        </label>`;
      };
      const domains = [...new Set((ent?.rows || []).map((r) => r.domain))].sort();
      const eventTypes = (ent?.events || []).map((e) => e.event_type);
      const listField = (key, suggestions) => {
        const values = st.filters[key] || [];
        const listId = `sm-${key}`;
        const open = this._filterNew === key;
        // Enter or the button: the typed value joins the list
        const add = (input) => {
          const value = input.value.trim();
          if (!value) return;
          st.filters = { ...st.filters, [key]: [...new Set([...values, value])] };
          input.value = "";
          update();
        };
        const show = async () => {
          this._filterNew = open ? null : key;
          await this.updateComplete;
          this.renderRoot.querySelector(`input[list="${listId}"]`)?.focus();
        };
        return html`<div class="set-row set-list" data-list=${key}>
          <div class="txt"><div class="name">${t(`filter_${key}`)}</div>
            <div class="chips">
              ${values.map((v) => html`<span class="tag">${v}
                <button class="tagx" aria-label=${t("remove_value", { value: v })} @click=${() => { st.filters = { ...st.filters, [key]: values.filter((x) => x !== v) }; update(); }}><span aria-hidden="true">✕</span></button></span>`)}
            </div></div>
          <button class="btn" aria-expanded=${open ? "true" : "false"} aria-label=${t("action_for", { action: t("filter_new"), what: t(`filter_${key}`) })} @click=${show}>+ ${t("filter_new")}</button>
          ${open
            ? html`<div class="field set-new"><span class="row">
                <input type="text" list=${listId} placeholder=${t(`filter_${key}_placeholder`)} aria-label=${t(`filter_${key}`)}
                  @keydown=${(e) => {
                    if (e.key !== "Enter") return;
                    add(e.target);
                  }} />
                <button class="btn" aria-label=${t("action_for", { action: t("add"), what: t(`filter_${key}`) })} @click=${(e) => add(e.target.closest(".row").querySelector("input"))}>${t("add")}</button>
                <datalist id=${listId}>${suggestions.map((sug) => html`<option value=${sug}></option>`)}</datalist>
              </span>
              <span class="muted small">${t(`filter_${key}_hint`)}</span></div>`
            : nothing}
        </div>`;
      };
      return html`
        <p class="muted small" style="margin-top:0">${t("settings_hint")}</p>
        ${orphanCount
          ? this._hsPart("warning orphans", "mdi:alert", t("orphans_text", { n: orphanCount }), html`
              <p class="muted small">${[...orphans.entities, ...orphans.domains, ...orphans.entity_globs].slice(0, 8).join(", ")}</p>
              <button class="btn" @click=${() => this._askExclusionOrphans(orphans)}>${t("orphans_remove")}</button>`)
          : nothing}
        ${numberField("purge_keep_days", "mdi:calendar-range", 1, 3650, t("unit_days"))}
        ${this._renderWhatif(st, locked, eff)}
        ${numberField("commit_interval", "mdi:timer-outline", 0, 30, t("unit_seconds"))}
        ${toggleField("auto_purge", "mdi:weather-night")}
        ${toggleField("auto_repack", "mdi:arrow-collapse-vertical")}
        <h4 class="set-group"><ha-icon icon="mdi:eye-off-outline"></ha-icon>${t("settings_filters")}</h4>
        ${listField("domains", domains)}
        ${listField("entity_globs", [])}
        ${listField("event_types", eventTypes)}
        ${this._settingsChanged(rec)
          ? html`<div class="row set-save">
              <span class="spacer"></span>
              <button class="btn" @click=${() => (this._settingsDraft = undefined)}>${t("discard")}</button>
              <button class="btn primary settings-save" ?disabled=${!!this._working} @click=${() => this._saveSettings()}>${t("settings_save")}</button>
            </div>`
          : nothing}`;
    }

    async _loadWhatif(extra = []) {
      const days = [...new Set([3, 5, 7, 14, 30, ...extra])].sort((a, b) => a - b);
      try {
        const res = await this._ws("retention_whatif", { days });
        this._whatif = { ...(this._whatif || {}), ...Object.fromEntries(res.results.map((r) => [r.days, r])) };
      } catch (err) {
        this._whatif = this._whatif || {};
      }
    }

    _renderWhatif(st, locked, eff) {
      const t = this.t;
      if (!this._whatif) {
        this._whatif = {};
        this._loadWhatif();
        return nothing;
      }
      const current = Number(eff.purge_keep_days);
      const chosen = "purge_keep_days" in locked ? current : Number(st.settings.purge_keep_days ?? current);
      const fmt = (r) => (r.bytes <= 0 ? `−${bytes(-r.bytes, this.lang)}` : `+${bytes(r.bytes, this.lang)}`);
      const rows = Object.values(this._whatif)
        .filter((r) => r.days !== current && r.days !== chosen)
        .sort((a, b) => a.days - b.days);
      if (!rows.length && chosen === current) return nothing;
      const mine = chosen !== current ? this._whatif[chosen] : null;
      const most = Math.max(...rows.map((r) => Math.abs(r.bytes)), 1);
      const isLocked = "purge_keep_days" in locked;
      const row = (r) => {
        const share = (Math.abs(r.bytes) / most) * 100;
        const bars = html`<span class="days">${t("days", { n: r.days })}</span>
          <span class="less" aria-hidden="true"><i style="width:${r.bytes < 0 ? share : 0}%"></i></span>
          <span class="more" aria-hidden="true"><i style="width:${r.bytes > 0 ? share : 0}%"></i></span><span class="num">${fmt(r)}</span>`;
        return isLocked
          ? html`<div class="wi-row">${bars}</div>`
          : html`<button class="wi-row" title=${t("whatif_pick")} @click=${() => this._pickKeepDays(st, r.days)}>${bars}</button>`;
      };
      return html`<div class="whatif">
        ${mine
          ? html`<b class="small">${t(mine.bytes <= 0 ? "whatif_less" : "whatif_more", { days: chosen, bytes: bytes(Math.abs(mine.bytes), this.lang) })}</b>`
          : nothing}
        <div class="muted small">${t("whatif_title")}</div>
        ${rows.map(row)}
        <details class="more-hint"><summary class="small">${t("more_about")}</summary><p class="muted small">${t("whatif_hint", { days: current })}</p></details>
      </div>`;
    }

    /** A what-if chip sets the field; saving stays a step of its own. */
    _pickKeepDays(st, days) {
      st.settings = { ...st.settings, purge_keep_days: days };
      this._settingsDraft = { ...st };
    }

    async _saveSettings(confirmed = false) {
      const st = this._settingsDraft;
      if (!st) return;
      const t = this.t;
      const locked = this._overview.data.recorder.locked_settings || {};
      const settings = Object.fromEntries(Object.entries(st.settings).filter(([k, v]) => !(k in locked) && v !== "" && v !== undefined));
      const eff = /** @type {Record<string, any>} */ (this._overview.data.recorder.effective_settings || {});
      const current = Number(eff.purge_keep_days);
      // emptied: the line goes from the file and Home Assistant's default applies
      const emptied = settings.purge_keep_days === null;
      const chosen = emptied ? HA_DEFAULT_KEEP_DAYS : Number(settings.purge_keep_days);
      // switched on: tonight's purge deletes what the setting was holding back
      const purgeOn = settings.auto_purge === true && eff.auto_purge === false;
      const shorter = !!chosen && !!current && chosen < current;
      // the recorder's number raised by hand for longer entities: Storage Manager
      // deletes by the standard itself then, from this night on
      const tonight = shorter && !!this._keepLonger().raised && !purgeOn && eff.auto_purge !== false;
      if (confirmed !== true && (purgeOn || shorter)) {
        // a shorter global retention, or the purge switched on, is deleted by
        // Home Assistant's own nightly run, without Storage Manager's backup or
        // undo; both settings count from the next restart
        let freed = shorter ? this._whatif?.[chosen] : undefined;
        if (shorter && !freed) {
          try {
            freed = (await this._ws("retention_whatif", { days: [chosen] })).results.find((r) => r.days === chosen);
          } catch (err) {
            freed = undefined;
          }
        }
        const days = chosen || current;
        const gone = freed && freed.bytes < 0 ? -freed.bytes : 0;
        this._yes = false;
        this._state.ask({
          title: t("keep_title", { n: days }),
          body: () => html`<p class="muted copy-intro">${t("keep_intro")}</p>
            ${emptied ? html`<p class="small">${t("keep_default_days", { days: HA_DEFAULT_KEEP_DAYS })}</p>` : nothing}
            ${this._tiles({ gone })}
            ${this._gonePart(t("copy_later_title"), html`
              ${this._line("mdi:history", t("copy_older", { days }), gone ? bytes(gone, this.lang) : "")}
              ${shorter ? this._daysBar({ from: current, to: chosen }) : nothing}
              ${purgeOn ? this._line("mdi:broom", t("purge_turns_on")) : nothing}
              ${this._line("mdi:weather-night", t(tonight ? "keep_when_now" : "keep_when"))}
              ${this._line("mdi:backup-restore", t("del_back_full"))}`)}`,
          confirm: shorter ? t("keep_go", { n: chosen }) : t("settings_save"),
          danger: true,
          disabled: true,
          wait: t("copy_yes_wait"),
          action: () => this._saveSettings(true),
        });
        return;
      }
      this._state.begin("settings");
      try {
        const res = await this._ws("settings", { filters: st.filters, settings });
        this._showToast(res.packages_missing ? this.t("packages_banner") : this.t(tonight ? "settings_saved_now" : "settings_saved"));
        this._settingsDraft = undefined;
        this._whatif = undefined;
        await Promise.all([this._loadOverview(), this._loadEntities()]);
      } catch (err) {
        this._showToast(this._errorText(err));
      } finally {
        this._state.end();
      }
    }

    _askExclusionOrphans(orphans) {
      const t = this.t;
      const items = [...orphans.entities, ...orphans.domains, ...orphans.entity_globs];
      this._state.ask({
        title: t("orphans_confirm_title"),
        body: html`<p>${t("orphans_confirm_body")}</p>
          <ul>${items.slice(0, 20).map((i) => html`<li><code>${i}</code></li>`)}${items.length > 20
            ? html`<li>${t("apply_more", { n: items.length - 20 })}</li>`
            : nothing}</ul>`,
        confirm: t("orphans_remove"),
        action: () => this._removeExclusionOrphans(orphans),
      });
    }

    async _removeExclusionOrphans(orphans) {
      try {
        const res = await this._ws("remove_exclusion_orphans");
        this._showToast(this.t(res.packages_missing ? "orphans_removed_no_packages" : "orphans_removed", { n: res.removed }));
        // edits not yet saved in this form stay; only the removed items leave it
        const draft = this._settingsDraft;
        if (draft?.filters) {
          for (const key of ["domains", "entity_globs"]) {
            const gone = new Set(orphans?.[key] || []);
            draft.filters[key] = (draft.filters[key] || []).filter((v) => !gone.has(v));
          }
          this._settingsDraft = { ...draft };
        }
        await Promise.all([this._loadOverview(), this._loadEntities()]);
      } catch (err) {
        this._showToast(this._errorText(err));
      }
    }

    // ------------------------------------------------------------- detail

    async _leanSetup(tpl) {
      this._state.begin("lean_template");
      try {
        const res = await this._ws("lean_template_setup", { entity_id: tpl.entity_id, attributes: [...tpl.attrs], language: this.hass.language });
        this._tpl = null;
        const key = !res.reloaded ? "tpl_direct_done_restart" : res.restart_required ? "tpl_direct_done" : "tpl_direct_done_now";
        this._showToast(this.t(key, { ids: res.entity_ids.join(", ") }));
        await this._loadOverview();
      } catch (err) {
        this._showToast(this._errorText(err));
      } finally {
        this._state.end();
      }
    }

    async _leanRemove(entityId) {
      this._state.begin("lean_template");
      try {
        await this._ws("lean_template_remove", { entity_id: entityId });
        this._showToast(this.t("tpl_removed"));
        await this._loadOverview();
      } catch (err) {
        this._showToast(this._errorText(err));
      } finally {
        this._state.end();
      }
    }

    _switchText(s) {
      const t = this.t;
      if (s.type === "dashboard") return t("detail_dashboard", { title: s.dashboard, card: s.card, days: s.days });
      if (s.type === "statistics_card") return t("tpl_switch_statistics", { title: s.dashboard });
      if (s.type === "helper") return t("detail_helper", { title: s.title, domain: s.domain });
      if (s.type === "outside") return outsideText(t, s);
      return t("note_energy");
    }

    async _copy(text) {
      try {
        await navigator.clipboard.writeText(text);
        this._showToast(this.t("tpl_copied"));
      } catch (err) {
        this._showToast(this.t("tpl_copy_failed"));
      }
    }
  };
