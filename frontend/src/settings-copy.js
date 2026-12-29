// Save and transfer the own rules and settings (Rules page): bring an earlier
// state back, save everything as a file, load such a file. Loading always
// goes through one dialog: what changes, what is deleted now (with Undo),
// what goes later for good, and what this Home Assistant does not have.
import { html, nothing } from "lit";
import { TYPED_FROM, bytes, dateTime, number } from "./format.js";

// a file of ours is far smaller; the connection takes no more than 4 MB
const FILE_MAX = 2 * 1024 * 1024;
const NAMES_SHOWN = 50;
const CHIPS = 3; // of a state's differences, the rest as a number

const ICONS = {
  retention: "mdi:shape-outline",
  standard_kept: "mdi:shield-check-outline",
  excluded: "mdi:eye-off-outline",
  filters: "mdi:filter-outline",
  recorder: "mdi:database-cog-outline",
  group_rules: "mdi:devices",
  event_retention: "mdi:flash-outline",
  kind_rules: "mdi:thermometer",
  kind_auto: "mdi:auto-fix",
  statistics_limits: "mdi:chart-bar",
  statistics_forever: "mdi:chart-line",
  statistics_off: "mdi:chart-line-variant",
  kept_files: "mdi:file-outline",
  small_backups: "mdi:backup-restore",
  options: "mdi:cog-outline",
};

export const SettingsCopy = (Base) =>
  class extends Base {
    async _loadCopyStates() {
      try {
        const { states, loading } = await this._ws("settings_states");
        this._copyStates = states;
        this._copyLoading = loading;
      } catch (err) {
        this._copyStates = this._copyStates || [];
      }
    }

    _renderSettingsCopy() {
      const t = this.t;
      const states = this._copyStates;
      // also when the load was started before this page was opened
      const running = this._working === "settings_load" || !!this._copyLoading;
      const busy = running || !!this._working;
      return this._section("copy", { title: t("copy_title"), fold: true, open: running, state: running ? "running" : "" }, () => html`
        ${running
          ? html`<p class="copy-running" role="status"><span class="spinner"></span> ${t("copy_running")}</p>` : nothing}
        <p class="muted copy-intro">${t("copy_intro")}</p>
        <div class="copy-buttons">
          <button class="btn" ?disabled=${busy} @click=${() => this._saveCopyFile()}><ha-icon icon="mdi:download"></ha-icon>${t("copy_save")}</button>
          <button class="btn" ?disabled=${busy} @click=${() => this.renderRoot.getElementById("copy-file").click()}><ha-icon icon="mdi:upload"></ha-icon>${t("copy_load")}</button>
          <input id="copy-file" type="file" accept=".json,application/json" hidden aria-label=${t("copy_load")}
            @change=${(e) => { const file = e.target.files[0]; e.target.value = ""; if (file) this._readCopyFile(file); }} />
          <span class="muted small">${t("copy_file_hint")}</span>
        </div>
        <h3 class="sub">${t("copy_states_title")}</h3>
        ${!states ? html`<div class="center"><span class="spinner"></span></div>`
          : !states.length ? html`<p class="small muted">${t("copy_states_none")}</p>`
          : html`<ul class="exc-list copy-states">${states.map((s) => {
              const until = dateTime(s.until, this.lang);
              return html`<li><div class="exc-name"><div>${t("copy_until", { date: until })}</div>
                  <div class="copy-chips">${s.changes.length ? html`<span class="muted small">${t("copy_differs")}</span>${this._copyChips(s.changes)}` : html`<span class="tag ok">${t("copy_same")}</span>`}</div></div>
                ${s.changes.length
                  ? html`<button class="btn" ?disabled=${busy} aria-label=${t("action_for", { action: t("copy_back"), what: t("copy_until", { date: until }) })}
                      @click=${() => this._askCopy({ state_id: s.id }, until)}>${t("copy_back")}</button>` : nothing}</li>`;
            })}</ul>`}`);
    }

    /** What differs from now, the parts with the most differences first. */
    _copyChips(changes) {
      const sorted = [...changes].sort((a, b) => b.n - a.n);
      return html`${sorted.slice(0, CHIPS).map((c) => html`<span class="tag"><ha-icon icon=${ICONS[c.key]}></ha-icon>${this.t(`copy_key_${c.key}`)} ${number(c.n, this.lang)}</span>`)}
        ${sorted.length > CHIPS ? html`<span class="tag">+${sorted.length - CHIPS}</span>` : nothing}`;
    }

    async _saveCopyFile() {
      try {
        const { filename, content } = await this._ws("settings_export");
        const url = URL.createObjectURL(new Blob([JSON.stringify(content, null, 2)], { type: "application/json" }));
        const a = document.createElement("a");
        a.href = url;
        a.download = filename;
        a.click();
        setTimeout(() => URL.revokeObjectURL(url), 60000);
        this._showToast(this.t("copy_saved", { name: filename }));
      } catch (err) {
        this._showToast(this._errorText(err));
      }
    }

    async _readCopyFile(file) {
      let content;
      try {
        if (file.size <= FILE_MAX) content = JSON.parse(await file.text());
      } catch (err) {
        content = undefined;
      }
      // the backend says the same of a file that is no settings file
      if (!content) this._showToast(this.t("err_settings_file_wrong"));
      else await this._askCopy({ content }, null);
    }

    /** The options by their name in Home Assistant's dialog; without it only their number is said. */
    async _loadOptionNames() {
      try {
        this._optionNames = await this.hass.loadBackendTranslation?.("options", "storage_manager");
      } catch (err) {
        this._optionNames = undefined;
      }
    }

    /** A name in a list of changes, in words ("" when there are none for it). */
    _copyName(key, name) {
      const t = this.t;
      const known = (text) => { const said = t(text); return said === text ? name : said; };
      if (key === "recorder") return known(`setting_${name}`);
      if (key === "kind_rules" || key === "kind_auto") return known(`kind_${name}`);
      if (key === "kept_files") return known(`hog_${name}`);
      if (key === "statistics_limits") return known(`stats_ret_${name}`);
      if (key === "small_backups") return "";
      if (key === "options") return this._optionNames?.(`component.storage_manager.options.step.init.data.${name}`) || "";
      if (key === "filters") return name.replace(/^\w+: /, "");
      // a device comes with its name; an integration by its key
      if (key === "group_rules") return this._entities?.rows.some((r) => r.integration === name) ? this._integrationName(name) : name;
      return this.hass.states?.[name]?.attributes?.friendly_name || name;
    }

    /** One line: what, how much, and the names to open. */
    _copyLine(icon, label, value, names = [], n = names.length) {
      const shown = names.filter(Boolean).slice(0, NAMES_SHOWN);
      const line = html`<ha-icon icon=${icon}></ha-icon><span class="what">${label}</span><span class="value">${value}</span>`;
      if (!shown.length) return html`<li><div class="line">${line}</div></li>`;
      return html`<li><details class="copy-more"><summary class="line">${line}</summary>
        <div class="muted small copy-names">${shown.join(", ")}${n > shown.length ? ` ${this.t("plan_thin_more", { n: n - shown.length })}` : ""}</div></details></li>`;
    }

    _copyPart(kind, icon, title, lines, more = nothing) {
      return html`<div class="copy-part ${kind}"><h3><ha-icon icon=${icon}></ha-icon>${title}</h3>
        <ul>${lines}</ul>${more}</div>`;
    }

    /** The history kept, before and after, as one bar. */
    _copyDays({ from, to }) {
      const t = this.t;
      const share = Math.max(8, Math.min(92, (to / from) * 100));
      return html`<li><div class="copy-days" role="img" aria-label=${t("copy_days", { from, to })}>
        <div class="bar"><div class="stays" style="width:${share}%">${t("days", { n: to })}</div><div class="goes"></div></div>
        <span class="small">${t("days", { n: from })}</span></div></li>`;
    }

    /** The two numbers that matter, large: for good, and with Undo. */
    _copyTiles(p) {
      const later = (p.standard?.bytes || 0) + (p.backups?.bytes || 0);
      const undo = p.safety?.backup.action === "undo";
      const tile = (kind, icon, size, label) => html`<div class="copy-tile ${kind}"><ha-icon icon=${icon}></ha-icon>
        <div><b>${bytes(size, this.lang)}</b><span>${this.t(label)}</span></div></div>`;
      if (!later && !p.safety) return nothing;
      return html`<div class="copy-tiles">
        ${later ? tile("gone", "mdi:delete-forever-outline", later, "copy_tile_gone") : nothing}
        ${p.safety ? tile(undo ? "undo" : "gone", undo ? "mdi:undo-variant" : "mdi:delete-outline", p.bytes, undo ? "copy_tile_undo" : "copy_tile_now") : nothing}</div>`;
    }

    /** What goes right away: with the safety chain and, as a rule, Undo. */
    _copyNow(p) {
      if (!p.safety) return nothing;
      const t = this.t;
      const n = (v) => number(v, this.lang);
      const { space, backup } = p.safety;
      const undo = backup.action === "undo";
      // the checks stay folded while there is nothing to worry about
      const fine = space.ok && !["unavailable", "without_database", "stop_no_copy"].includes(backup.action);
      return this._copyPart(undo ? "undo" : "gone", undo ? "mdi:undo-variant" : "mdi:delete-outline", t(undo ? "copy_now_undo" : "copy_now_title"), html`
        ${p.entities ? this._copyLine("mdi:shape-outline", t("copy_history_of", { n: n(p.entities) }), bytes(p.bytes - p.events.reduce((sum, e) => sum + e.bytes, 0), this.lang),
          p.entity_ids.map((e) => this._copyName("retention", e)), p.entities) : nothing}
        ${p.events.map((e) => this._copyLine("mdi:flash-outline", t("copy_events_of", { type: e.event_type, n: n(e.rows) }), bytes(e.bytes, this.lang)))}`,
        html`<details class="copy-more copy-checks" ?open=${!fine}><summary>${t("copy_checks")}</summary>${this._safetyItems(p.safety)}</details>`);
    }

    /** What later runs delete because of the settings: no Undo, so it needs a tick. */
    _copyLater(p) {
      const { standard: s, backups: b, small } = p;
      if (!s && !b && !small) return nothing;
      const t = this.t;
      const n = (v) => number(v, this.lang);
      return this._copyPart("gone", "mdi:delete-forever-outline", t("copy_later_title"), html`
        ${s ? this._copyLine("mdi:history", t("copy_older", { days: s.to }), s.bytes ? bytes(s.bytes, this.lang) : "") : nothing}
        ${s && s.to < s.from ? this._copyDays(s) : nothing}
        ${b ? this._copyLine("mdi:backup-restore", b.count === null ? t("copy_backups_unknown") : t("copy_backups_go", { n: n(b.count) }), b.count === null ? "" : bytes(b.bytes, this.lang), b.names, b.count || 0) : nothing}
        ${b?.only_here ? html`<li class="warn-text"><div class="line"><ha-icon icon="mdi:alert-outline"></ha-icon><span class="what">${t("copy_only_here", { n: n(b.only_here) })}</span></div></li>` : nothing}
        ${small ? this._copyLine("mdi:backup-restore", t("copy_small", { keep: small.keep }), "") : nothing}`,
        this._dbDamaged() ? nothing : html`<label class="setup-daily copy-yes"><input type="checkbox" .checked=${!!this._copyYes}
          @change=${(e) => { this._copyYes = e.target.checked; this._dialog = { ...this._dialog, disabled: this._dialog.stop || !this._copyYes }; }} />
          <span>${t("copy_yes")}</span></label>`);
    }

    /** The preview of a state (`until`: the time shown for it) or a file, then a yes. */
    async _askCopy(source, until) {
      this._working = "settings_preview";
      try {
        const [p] = await Promise.all([this._ws("settings_preview", source), this._loadOptionNames()]);
        this._showCopy(source, until, p);
      } catch (err) {
        this._showToast(this._errorText(err));
        if (err?.message === "settings_state_gone") this._loadCopyStates();
      } finally {
        this._working = null;
      }
    }

    _showCopy(source, until, p, again = false) {
      const t = this.t;
      const count = p.left_out.reduce((sum, l) => sum + l.n, 0);
      const left = (open) => (count ? html`<details class="copy-more copy-left" ?open=${open}><summary>${t("copy_left_title", { n: number(count, this.lang) })}</summary>
        <ul class="small muted">${p.left_out.map((l) => html`<li>${t(`copy_left_${l.reason}`)}: ${l.names.join(", ")}${l.n > l.names.length ? ` ${t("plan_thin_more", { n: l.n - l.names.length })}` : ""}</li>`)}</ul></details>` : nothing);
      const deletes = !!p.safety;
      const later = !!(p.standard || p.backups || p.small);
      const title = until
        ? t("copy_back_title", { date: until })
        : p.source.at ? t("copy_load_title", { date: dateTime(p.source.at, this.lang) }) : t("copy_load_title_plain");
      if (!p.changes.length) {
        this._dialog = { title, body: html`<p>${t("copy_nothing")}</p>${left(true)}`, info: true };
        return;
      }
      const damaged = (deletes || later) && this._dbDamaged();
      // not to be confirmed at all, whatever is ticked
      const stop = damaged || (deletes && !p.safety.space.ok);
      this._copyYes = false;
      this._dialog = {
        title,
        // what goes for good first: on a phone the end of the dialog is below the buttons
        body: () => html`${again ? html`<p class="warn-text">${t("copy_again")}</p>` : nothing}
          ${damaged ? html`<p class="warn-text"><b>${t("cl_damaged_title")}</b></p>
            <button class="btn" @click=${() => { this._dialog = undefined; this._goTo("health"); }}>${t("cl_damaged_go")}</button>` : nothing}
          ${this._copyTiles(p)}
          ${this._copyLater(p)}
          ${this._copyNow(p)}
          ${!deletes && !later ? html`<p class="copy-safe"><ha-icon icon="mdi:check-circle-outline"></ha-icon>${t("copy_deletes_nothing")}</p>` : nothing}
          ${this._copyPart("", "mdi:tune-variant", t("copy_changes_title"), html`
            ${p.changes.map((c) => this._copyLine(ICONS[c.key], t(`copy_key_${c.key}`), number(c.n, this.lang), c.names.map((name) => this._copyName(c.key, name)), c.n))}
            ${p.nightly_on ? this._copyLine("mdi:weather-night", t("copy_nightly_on"), "") : nothing}
            ${p.statistics_wait ? this._copyLine("mdi:chart-bar", t("copy_statistics_wait"), "") : nothing}`)}
          ${left(false)}`,
        confirm: t(until ? "copy_back" : "copy_load_go"),
        danger: deletes || later,
        typed: deletes && p.entities >= TYPED_FROM ? p.entities : 0,
        stop,
        disabled: stop || later,
        wait: damaged ? t("cl_damaged_title") : !stop && later ? t("copy_yes_wait") : undefined,
        action: () => this._loadCopy(source, until, p.token),
      };
    }

    async _loadCopy(source, until, token) {
      const t = this.t;
      this._working = "settings_load";
      try {
        const res = await this._ws("settings_load", { ...source, token });
        if (res.changed) {
          // something else is set by now: the new preview, and its own yes
          this._showCopy(source, until, res.preview, true);
          return;
        }
        if (res.blocked) {
          this._handleBlocked(res.blocked, null);
          return;
        }
        // drafts made from the old settings
        this._settingsDraft = undefined;
        await Promise.all([this._loadOverview(), this._loadEntities(), this._loadStatsRetention(), this._loadCopyStates()]);
        const notes = [t(res.undo ? "copy_done_undo" : "copy_done")];
        if (res.events_blocked.length) notes.push(t("copy_done_events", { types: res.events_blocked.map((e) => e.event_type).join(", ") }));
        if (res.packages_missing) notes.push(t("packages_banner"));
        if (res.restart_required) notes.push(t("copy_done_restart"));
        if (notes.length === 1 && !res.undo) this._showToast(notes[0]);
        // the way to Undo, or more than one thing to know: stays until it is read
        else this._dialog = {
          title: t("copy_done_title"),
          body: html`${notes.map((n) => html`<p>${n}</p>`)}${res.undo ? html`<div class="dialog-links">
            <button class="btn" @click=${() => { this._dialog = undefined; this._setTab("activity"); }}>${t("run_activity")}</button></div>` : nothing}`,
          info: true,
        };
      } catch (err) {
        this._showToast(this._errorText(err));
      } finally {
        this._working = null;
      }
    }
  };
