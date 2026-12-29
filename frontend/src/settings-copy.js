// Save and transfer the own rules and settings (Rules page): bring an earlier
// state back, save everything as a file, load such a file. Loading always
// goes through one dialog: what changes, what is deleted now (with Undo),
// what goes later for good, and what this Home Assistant does not have.
import { html, nothing } from "lit";
import { TYPED_FROM, bytes, dateTime, number } from "./format.js";

// a file of ours is far smaller; the connection takes no more than 4 MB
const FILE_MAX = 2 * 1024 * 1024;
const NAMES_SHOWN = 50;
// a part of the settings that has a name on the page already keeps it
const TITLES = {
  recorder: "settings_title",
  event_retention: "evret_title",
  kind_rules: "kinds_title",
  statistics_limits: "stats_ret_title",
  statistics_forever: "stats_forever",
  small_backups: "small_title",
};
const titleOf = (key) => TITLES[key] || `copy_key_${key}`;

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
        <p class="muted small copy-intro">${t("copy_intro")}</p>
        ${running
          ? html`<p class="copy-running" role="status"><span class="spinner"></span> ${t("copy_running")}</p>` : nothing}
        <h3 class="sub">${t("copy_file_title")}</h3>
        <p class="small muted">${t("copy_file_hint")}</p>
        <div class="copy-buttons">
          <button class="btn" ?disabled=${busy} @click=${() => this._saveCopyFile()}>${t("copy_save")}</button>
          <button class="btn" ?disabled=${busy} @click=${() => this.renderRoot.getElementById("copy-file").click()}>${t("copy_load")}</button>
          <input id="copy-file" type="file" accept=".json,application/json" hidden aria-label=${t("copy_load")}
            @change=${(e) => { const file = e.target.files[0]; e.target.value = ""; if (file) this._readCopyFile(file); }} />
        </div>
        <h3 class="sub">${t("copy_states_title")}</h3>
        ${!states ? html`<div class="center"><span class="spinner"></span></div>`
          : !states.length ? html`<p class="small muted">${t("copy_states_none")}</p>`
          : html`<p class="small muted">${t("copy_states_hint")}</p>
            <ul class="exc-list copy-states">${states.map((s) => {
              const until = dateTime(s.until, this.lang);
              return html`<li><div class="exc-name"><div>${t("copy_until", { date: until })}</div>
                  <div class="muted small">${s.changes.length
                    ? t("copy_differs", { what: s.changes.map((c) => `${t(titleOf(c.key))} (${number(c.n, this.lang)})`).join(", ") })
                    : t("copy_same")}</div></div>
                ${s.changes.length
                  ? html`<button class="btn" ?disabled=${busy} aria-label=${t("action_for", { action: t("copy_back"), what: t("copy_until", { date: until }) })}
                      @click=${() => this._askCopy({ state_id: s.id }, until)}>${t("copy_back")}</button>` : nothing}</li>`;
            })}</ul>`}`);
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

    /** "Label (n)", opening to the names. */
    _copyLine(label, n, names) {
      const t = this.t;
      const shown = names.filter(Boolean).slice(0, NAMES_SHOWN);
      const head = `${label} (${number(n, this.lang)})`;
      if (!shown.length) return html`<li>${head}</li>`;
      return html`<li><details class="copy-more"><summary>${head}</summary>
        <div class="muted copy-names">${shown.join(", ")}${n > shown.length ? ` ${t("plan_thin_more", { n: n - shown.length })}` : ""}</div></details></li>`;
    }

    /** What goes right away: with the safety chain and Undo. */
    _copyNow(p) {
      if (!p.safety) return nothing;
      const t = this.t;
      const size = (v) => bytes(v, this.lang);
      return html`<h3 class="sub">${t("copy_now_title")}</h3>
        <p><b>${t(p.safety.backup.action === "undo" ? "copy_now" : "copy_now_full", { bytes: size(p.bytes) })}</b></p>
        <ul class="copy-list">
          ${p.entities ? this._copyLine(t("copy_now_entities"), p.entities, p.entity_ids.map((e) => this._copyName("retention", e))) : nothing}
          ${p.events.map((e) => html`<li>${t("copy_now_events", { type: e.event_type, tier: this._tierLabel(String(e.days)), n: number(e.rows, this.lang) })}</li>`)}
        </ul>
        ${this._safetyItems(p.safety)}`;
    }

    /** What later runs delete because of the settings: no Undo. */
    _copyLater(p) {
      if (!p.standard && !p.backups && !p.small) return nothing;
      const t = this.t;
      const s = p.standard;
      const b = p.backups;
      return html`<h3 class="sub">${t("copy_later_title")}</h3>
        ${s ? html`
          ${s.to < s.from ? html`<p>${t("keep_shorter", { from: s.from, to: s.to })}</p>` : nothing}
          ${s.purge_on ? html`<p>${t("purge_turns_on", { days: s.to })}</p>` : nothing}
          ${s.bytes ? html`<p><b>${t("keep_shorter_bytes", { bytes: bytes(s.bytes, this.lang) })}</b></p>` : nothing}
          <p>${t("keep_shorter_no_undo")}</p>` : nothing}
        ${b ? html`<p>${b.count === null ? t("copy_backups_unknown") : t("copy_backups_go", { n: b.count, bytes: bytes(b.bytes, this.lang) })}</p>
          ${b.only_here ? html`<p class="warn-text">${t("plan_thin_lost", { n: b.only_here })}</p>` : nothing}
          ${b.names.length ? html`<ul class="copy-list small muted">${b.names.slice(0, 5).map((name) => html`<li>${name}</li>`)}
            ${b.count > 5 ? html`<li>${t("plan_thin_more", { n: b.count - 5 })}</li>` : nothing}</ul>` : nothing}` : nothing}
        ${p.small ? html`<p>${t("copy_small", { keep: p.small.keep })}</p>` : nothing}
        ${this._dbDamaged() ? nothing : html`<label class="setup-daily copy-yes"><input type="checkbox" .checked=${!!this._copyYes}
          @change=${(e) => { this._copyYes = e.target.checked; this._dialog = { ...this._dialog, disabled: this._dialog.stop || !this._copyYes }; }} />
          <span>${t("copy_yes")}</span></label>`}`;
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
      const left = p.left_out.length
        ? html`<h3 class="sub">${t("copy_left_title")}</h3>
          <ul class="copy-list">${p.left_out.map((l) => this._copyLine(t(`copy_left_${l.reason}`), l.n, l.names))}</ul>` : nothing;
      const deletes = !!p.safety;
      const later = !!(p.standard || p.backups || p.small);
      const title = until
        ? t("copy_back_title", { date: until })
        : p.source.at ? t("copy_load_title", { date: dateTime(p.source.at, this.lang) }) : t("copy_load_title_plain");
      if (!p.changes.length) {
        this._dialog = { title, body: html`<p>${t("copy_nothing")}</p>${left}`, info: true };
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
          ${damaged ? html`<p class="warn-text"><b>${t("cl_damaged_title")}</b> ${t("cl_damaged")}</p>
            <button class="btn" @click=${() => { this._dialog = undefined; this._goTo("health"); }}>${t("cl_damaged_go")}</button>` : nothing}
          ${this._copyLater(p)}
          ${this._copyNow(p)}
          <h3 class="sub">${t("copy_changes_title")}</h3>
          <p>${t("copy_replaces")}</p>
          <ul class="copy-list">${p.changes.map((c) => this._copyLine(t(titleOf(c.key)), c.n, c.names.map((name) => this._copyName(c.key, name))))}</ul>
          ${!deletes && !later ? html`<p>${t("copy_deletes_nothing")}</p>` : nothing}
          ${p.nightly_on ? html`<p class="small">${t("copy_nightly_on")}</p>` : nothing}
          ${p.statistics_wait ? html`<p class="small">${t("copy_statistics_wait")}</p>` : nothing}
          ${left}`,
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
