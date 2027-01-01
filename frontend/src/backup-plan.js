// "Your backup plan" on the Backups page: how far back it takes you, and one
// row for each part (Home Assistant's daily backup, the small ones in between,
// the thinning on this device). Every row opens a dialog that changes it.
import { html, nothing } from "lit";
import { bytes, dateTime } from "./format.js";

const SETTINGS = "/config/backup/settings";
const NAMES_SHOWN = 5;
const LOCAL = new Set(["hassio.local", "backup.local"]);

/** @param {typeof import("./panel.js").PanelBase} Base */
export const BackupPlan = (Base) =>
  class extends Base {
    /** "36 hours", "14 days" */
    _span(hours) {
      return hours < 48 ? this.t("plan_hours", { n: hours }) : this.t("plan_days", { n: Math.round(hours / 24) });
    }

    /** Who makes the full backups: Home Assistant ("on"), somebody else, or nobody. */
    _dailyState() {
      const s = this._retention;
      if (!s) return "unknown";
      if (s.configured && s.recurrence !== "never") return "on";
      const check = (this._health?.backups?.checks || []).find((c) => c.key === "schedule");
      return check?.status === "ok" ? "other" : "off";
    }

    /** Whether Home Assistant's backup holds the history: the file, its add-on, or not at all. */
    _dailyHoldsHistory() {
      const s = this._retention;
      const { database_possible: possible, database_addon: app } = this._small || {};
      if (possible === false) return false;
      return app ? s.allApps || s.apps.includes(app) : s.database;
    }

    /** What Home Assistant's backup holds, in words; and what is not in it. */
    _dailyContent() {
      const t = this.t;
      const s = this._retention;
      const { database_addon: database } = this._small || {};
      const supervised = (this.hass?.config?.components || []).includes("hassio");
      const apps = (this._overview?.data?.addons?.items || []).filter((a) => a.slug !== database);
      const without = s.allApps || !supervised ? 0 : apps.filter((a) => !s.apps.includes(a.slug)).length;
      const history = this._dailyHoldsHistory();
      const all = supervised && !without && (s.allApps || apps.length > 0);
      const folders = supervised ? ["media", "share"].filter((f) => !s.folders.includes(f)) : [];
      return {
        what: t(history ? (all ? "plan_what_all" : "plan_what_history") : all ? "plan_what_apps" : "plan_what_config"),
        without,
        folders: folders.map((f) => t(`plan_folder_${f}`)).join(", "),
      };
    }

    /**
     * How many days back there is a backup of every day (Infinity: all of them),
     * and whether older ones are thinned out after that.
     */
    _dailyDays() {
      const { rotation_enabled: on, thinning_paused: paused } = this._overview?.data?.backups || {};
      const s = this._retention;
      const o = this._overview.options;
      // without a copy elsewhere the thinning only deletes when the user allowed it
      const thins = on && !paused && (o.require_offsite === false || s.used.some((id) => !LOCAL.has(id)));
      const kept = s.used.map((id) => {
        const rule = s.own[id] || s.retention;
        const days = rule?.copies || rule?.days || Infinity;
        return { days, dense: thins && LOCAL.has(id) ? Math.min(days, o.keep_daily ?? 7) : days };
      });
      const dense = Math.max(0, ...kept.map((k) => k.dense));
      return { dense, more: kept.some((k) => k.days > dense) };
    }

    /** Whether Home Assistant deletes older automatic backups after a new one (null: not known). */
    _dailyDeletes() {
      const s = this._retention;
      if (!s) return null;
      return s.used.some((id) => { const r = s.own[id] || s.retention; return !!(r?.copies || r?.days); });
    }

    /** One line per kind of backup: how far back, and how close together. */
    _planReach() {
      const t = this.t;
      const lines = [];
      const small = this._small;
      if (small?.available && small.on)
        lines.push(t(small.database ? "plan_reach_small_db" : "plan_reach_small", { n: small.every, span: this._span(small.every * small.keep) }));
      const s = this._retention;
      const state = this._dailyState();
      if (state === "on") {
        const { what } = this._dailyContent();
        if (s.recurrence === "daily") {
          // the location that keeps the most decides how far back it goes
          const { dense, more } = this._dailyDays();
          lines.push(dense === Infinity
            ? t("plan_reach_daily_all", { what })
            : t(more ? "plan_reach_daily_then" : "plan_reach_daily", { what, span: t("plan_days", { n: dense }) }));
        } else lines.push(t("plan_reach_custom", { what }));
      } else if (state === "other") lines.push(t("plan_reach_other"));
      return lines;
    }

    /** @param {{ key: string, icon: string, title: string, text: unknown, warn?: boolean, action?: () => unknown, label?: string }} row */
    _planRow({ key, icon, title, text, warn, action, label }) {
      return html`<li class="plan-${key}">
        <ha-icon icon=${icon} aria-hidden="true"></ha-icon>
        <div class="txt"><div>${title}</div>
          ${[text].flat().filter(Boolean).map((line) => html`<div class="muted small">${line}</div>`)}
          ${warn ? html`<div class="small warn-text">${warn}</div>` : nothing}</div>
        ${action
          ? html`<button class="btn" ?disabled=${!!this._working} aria-label=${this.t("action_for", { action: label, what: title })} @click=${action}>${label}</button>`
          : nothing}
      </li>`;
    }

    _renderPlan(summary) {
      const t = this.t;
      const reach = this._planReach();
      return html`<section class="card bk-plan" aria-labelledby="bk-plan">
        <h2 id="bk-plan">${t("plan_title")}</h2>
        ${reach.length
          ? html`<p class="small muted">${t("plan_reach")}</p><ul class="reach">${reach.map((line) => html`<li>${line}</li>`)}</ul>`
          : this._retention ? html`<p>${t("plan_reach_none")}</p>` : nothing}
        <ul class="rows">${this._planDaily()}${this._planSmall()}${this._planThin(summary)}</ul>
      </section>`;
    }

    _planDaily() {
      const t = this.t;
      const s = this._retention;
      const state = this._dailyState();
      const row = { key: "daily", icon: "mdi:calendar-check", title: t("plan_daily") };
      const open = () => this._navigate(SETTINGS);
      if (state === "unknown") return this._planRow({ ...row, text: t("plan_daily_unknown"), action: open, label: t("open") });
      if (state === "other") {
        const v = this._health.backups.checks.find((c) => c.key === "schedule").values || {};
        return this._planRow({ ...row, title: t("plan_other"), text: v.tool ? this._toolName(v.tool) : t("plan_other_regular") });
      }
      if (state === "off")
        return this._planRow({ ...row, text: t("plan_daily_off"), action: s.configured ? () => this._askDaily() : open, label: t("plan_enable") });
      const { without, folders } = this._dailyContent();
      return this._planRow({
        ...row,
        title: t(s.recurrence === "daily" ? "plan_daily" : "plan_custom"),
        text: [s.used.map((id) => `${this._placeName(id)}: ${this._retentionText(s.own[id] || s.retention)}`).join(" · "),
          this._small?.database_possible === false ? t("plan_db_elsewhere") : this._dailyHoldsHistory() ? null : t("plan_no_database"),
          folders ? t("plan_no_folders", { folders }) : null],
        warn: without ? t("plan_no_apps", { n: without }) : null,
        action: () => this._showDaily(),
        label: t("plan_change"),
      });
    }

    _planSmall() {
      const s = this._small;
      if (!s?.available) return nothing;
      const t = this.t;
      return this._planRow({
        key: "small",
        icon: "mdi:clock-fast",
        title: s.on ? t("plan_small", { n: s.every }) : t("small_title"),
        text: s.on
          ? [`${[t(s.database ? "small_with_db" : s.addons?.length ? "small_config" : "small_without_db"), s.addons?.length ? t("small_apps_list", { apps: this._appNames(s.addons) }) : ""].filter(Boolean).join(" ")}`,
             `${s.agents.map((a) => this._agentName(a)).join(", ")}: ${t("ret_copies", { n: s.keep })}`,
             s.last ? t("small_last", { date: dateTime(s.last, this.lang), bytes: bytes(s.size, this.lang) }) : null,
             s.gone_addons?.length ? t("small_gone", { apps: this._appNames(s.gone_addons) }) : null]
          : t(this._dailyState() === "on" ? "small_off" : "small_off_only"),
        warn: !s.on ? null : s.error ? this._smallReason(s.error, s.detail) : s.database && this._dbDamaged?.() ? t("bk_thin_held") : null,
        action: () => this._editSmall(),
        label: t(s.on ? "plan_change" : "plan_enable"),
      });
    }

    _planThin(summary) {
      const t = this.t;
      const o = this._overview.options;
      const on = !!summary.rotation_enabled;
      const last = on ? this._lastThinning() : null;
      // one state: what actually happens tonight
      const warn = !on ? null
        : summary.thinning_paused ? t("bk_thin_paused")
        : this._dbDamaged?.() ? t("bk_thin_held")
        : o.nightly_run === false ? t("bk_thin_no_nightly") : this._thinTooShort(o);
      return this._planRow({
        key: "thin",
        icon: "mdi:broom",
        title: t("plan_thin"),
        text: on
          ? [t("bk_thin_on", { d: o.keep_daily, w: o.keep_weekly, m: o.keep_monthly }), last ? t("bk_thin_last", { date: dateTime(last.time, this.lang), bytes: bytes(last.freed_bytes, this.lang) }) : null]
          : t(this._small?.on ? "bk_thin_off_small" : "bk_thin_off"),
        warn,
        action: () => this._editThin(),
        label: t(on ? "plan_change" : "plan_enable"),
      });
    }

    /** Home Assistant deletes here before a week or a month is over: those copies never come. */
    _thinTooShort(o) {
      const s = this._retention;
      if (this._dailyState() !== "on") return null;
      const id = s.used.find((a) => LOCAL.has(a));
      const rule = id && (s.own[id] || s.retention);
      // a number of backups only says how far back it goes when there is one every day
      const kept = rule?.days || (s.recurrence === "daily" ? rule?.copies : null);
      if (!kept) return null;
      const key = kept <= 7 && o.keep_weekly ? "plan_thin_short" : kept <= 31 && o.keep_monthly ? "plan_thin_short_month" : null;
      return key && this.t(key, { rule: this._retentionText(rule) });
    }

    _placeName(id) {
      const agent = this._retention?.agents.find((a) => a.id === id) || { id };
      return this._setupAgentName(agent);
    }

    /** Home Assistant's backup: how many stay at each location, one more location, the rest on its page. */
    _showDaily() {
      const t = this.t;
      const s = this._retention;
      const free = s.agents.filter((a) => !s.used.includes(a.id));
      const go = (action) => () => { this._dialog = undefined; action(); };
      this._dialog = {
        title: t(s.recurrence === "daily" ? "plan_daily" : "plan_custom"),
        body: html`<p class="small">${t("ret_text")}</p>
          <ul class="places">${s.used.map((id) => html`<li>
            <div class="txt"><div>${this._placeName(id)}</div><div class="muted small">${this._retentionText(s.own[id] || s.retention)}</div></div>
            <button class="btn" aria-label=${t("action_for", { action: t("plan_change"), what: this._placeName(id) })} @click=${() => this._askRetention(id, this._placeName(id))}>${t("plan_change")}</button></li>`)}</ul>
          <div class="dialog-links">
            <button class="btn" @click=${() => (free.length ? this._askUsePlace(free) : this._showPlaces())}>${t("plan_add_place")}</button>
            <button class="btn" @click=${go(() => this._navigate(SETTINGS))}>${t("plan_in_ha")}</button>
          </div>`,
        info: true,
      };
    }

    // ---------------------------------------------------------- thinning

    _editThin() {
      const t = this.t;
      const o = this._overview.options;
      const on = !!this._overview.data.backups.rotation_enabled;
      const paused = !!this._overview.data.backups.thinning_paused;
      this._thinDraft = { keep_daily: o.keep_daily ?? 7, keep_weekly: o.keep_weekly ?? 4, keep_monthly: o.keep_monthly ?? 6, require_offsite: o.require_offsite !== false };
      this._thinShown = null;
      this._thinOn = true;
      this._yes = false;
      const limits = { keep_daily: [1, 60], keep_weekly: [0, 52], keep_monthly: [0, 36] };
      const valid = () => Object.entries(limits).every(([k, [lo, hi]]) => Number.isInteger(this._thinDraft[k]) && this._thinDraft[k] >= lo && this._thinDraft[k] <= hi);
      // a run every night needs a yes when it is switched on, and whenever something goes tonight
      const asks = () => this._thinOn && (!on || paused || (!!this._thinShown?.count && !this._thinShown.held));
      // nothing can be confirmed before its preview is there, or when it was off and stays off
      const stop = () => (this._thinOn ? !valid() || !this._thinShown : !on);
      const ready = () => {
        if (!this._dialog?.thin) return;
        this._dialog = { ...this._dialog, disabled: stop() || (asks() && !this._yes), wait: !stop() && asks() ? t("copy_yes_wait") : undefined,
          danger: asks(), confirm: t(this._thinOn && (!on || paused) ? "small_enable" : "settings_save") };
      };
      const look = async () => {
        const asked = this._thinDraft;
        this._thinShown = null;
        this._yes = false; // other numbers, another yes
        ready();
        if (!valid()) return;
        try {
          const shown = await this._ws("thinning_preview", { ...asked });
          if (asked !== this._thinDraft) return; // changed meanwhile: its own answer follows
          this._thinShown = shown;
        } catch (err) {
          this._showToast(this._errorText(err));
        }
        ready();
      };
      const set = (change) => { this._thinDraft = { ...this._thinDraft, ...change }; look(); };
      const number = (key, label) => html`<label><span class="small">${label}</span>
        <input type="number" inputmode="numeric" min=${limits[key][0]} max=${limits[key][1]} .value=${String(this._thinDraft[key])}
          @input=${(e) => set({ [key]: e.target.value === "" ? NaN : Number(e.target.value) })} /></label>`;
      const save = async (turnOn) => {
        this._working = "thinning";
        try {
          await this._ws("thinning_set", turnOn ? { on: true, ...this._thinDraft } : { on: false });
          this._showToast(t(turnOn ? "small_saved" : "plan_thin_stopped"));
        } catch (err) {
          this._showToast(this._errorText(err));
        } finally {
          this._working = null;
        }
        await Promise.all([this._loadOverview(), this._loadBackups(), this._loadHealth(true)]);
      };
      this._dialog = {
        thin: true,
        title: t("plan_thin"),
        body: () => {
          const p = this._thinShown;
          const nightly = this._overview.options.nightly_run !== false;
          const intro = html`<p class="muted copy-intro">${t("plan_thin_text")}</p>
            <label class="switch-line"><span>${t("thin_switch")}</span>
              <input type="checkbox" role="switch" .checked=${this._thinOn} @change=${(e) => { this._thinOn = e.target.checked; this._yes = false; ready(); }} /></label>`;
          if (!this._thinOn) return html`${intro}<p class="copy-safe"><ha-icon icon="mdi:check-circle-outline"></ha-icon>${t("thin_off_safe")}</p>`;
          return html`${intro}
            <div role="group" aria-labelledby="thin-count"><div class="thin-title" id="thin-count">${t("thin_count")}</div>
            <div class="thin-numbers">
              ${number("keep_daily", t("thin_daily"))}
              ${number("keep_weekly", t("thin_weekly"))}
              ${number("keep_monthly", t("thin_monthly"))}</div></div>
            <label class="setup-daily"><input type="checkbox" .checked=${this._thinDraft.require_offsite} @change=${(e) => set({ require_offsite: e.target.checked })} />
              <span>${t("plan_thin_offsite")}</span></label>
            ${valid() && this._thinTooShort(this._thinDraft) ? html`<p class="small warn-text">${this._thinTooShort(this._thinDraft)}</p>` : nothing}
            <div class="thin-preview" aria-live="polite">${!valid()
              ? html`<p class="small warn-text">${t("plan_thin_invalid")}</p>`
              : !p ? html`<p class="small muted">${t("plan_thin_wait")}</p>`
              : html`${p.held ? html`<p class="small warn-text">${t("bk_thin_held")}</p>` : nothing}
                ${this._gonePart(t(nightly && p.count && !p.held ? "thin_tonight" : "copy_later_title"), html`
                  ${p.held ? nothing : !p.count ? this._line("mdi:backup-restore", t("plan_thin_nothing"))
                    : this._line("mdi:backup-restore", t("copy_backups_go", { n: p.count }), bytes(p.bytes, this.lang), p.backups.map((b) => `${b.name} · ${dateTime(b.date, this.lang)}`), p.count)}
                  ${p.held || !p.count ? nothing : p.only_here ? this._warnLine(t("plan_thin_lost", { n: p.only_here })) : this._line("mdi:cloud-check-outline", t("del_elsewhere"))}
                  ${nightly ? this._line("mdi:weather-night", t("thin_every")) : this._warnLine(t("bk_thin_no_nightly"))}`, asks())}`}</div>`;
        },
        confirm: t(on && !paused ? "settings_save" : "small_enable"),
        disabled: true,
        stop,
        action: () => save(this._thinOn),
      };
      look();
    }
  };
