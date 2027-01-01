// Small backups between the daily ones (small_backups.py): the dialog with
// their settings. Their row is part of the plan (backup-plan.js).
import { html, nothing } from "lit";
import { bytes } from "./format.js";

const EVERY = [1, 2, 3, 4, 6, 8, 12];
const KEEP = [4, 8, 12, 16, 24, 48];
const REASONS = new Set(["no_key", "apps", "busy", "failed", "location", "no_location", "no_space", "not_verified", "unavailable"]);

/** @param {typeof import("./panel.js").PanelBase} Base */
export const SmallBackups = (Base) =>
  class extends Base {
    async _loadSmall() {
      try {
        this._small = await this._ws("small_backups");
      } catch {
        this._small = null; // the page works without the card
      }
    }

    /** Why the last one was not made, in the panel's language. */
    _smallReason(reason, detail) {
      return this.t(`small_err_${REASONS.has(reason) ? reason : "failed"}`, {
        detail: reason === "apps" ? this._appNames((detail || "").split(", ")) : reason === "location" || reason === "no_key" ? (detail || "").split(", ").map((a) => this._agentName(a)).join(", ") : detail || "–",
      });
    }

    /** Names of apps by their slug, as the overview knows them. */
    _appNames(slugs) {
      const items = this._overview?.data?.addons?.items || [];
      return slugs.map((slug) => items.find((a) => a.slug === slug)?.name || slug).join(", ");
    }

    /** Opens the dialog with what the backup app is set to now, not a minute ago. */
    async _editSmall() {
      const before = this._small;
      this._working = "small";
      try {
        this._small = await this._ws("small_backups", { fresh: true });
        // the check on the page says the same as the dialog
        if (before?.counted_by?.slug !== this._small.counted_by?.slug) this._loadHealth();
      } catch {
        // the dialog opens with what is known; saving asks the app again
      } finally {
        this._working = null;
      }
      if (this._small && !this._dialog) this._smallDialog();
    }

    _smallDialog() {
      const t = this.t;
      const s = this._small;
      this._smallDraft = { every: s.every, keep: s.keep, database: s.database, agents: [...s.agents], addons: [...(s.addons || [])] };
      // the database add-on has a choice of its own
      /** @type {{ slug: string, name: string }[]} */
      const apps = (this._overview?.data?.addons?.items || []).filter((a) => a.slug !== s.database_addon).sort((a, b) => a.name.localeCompare(b.name));
      // chosen, but not there any more: listed, so that they can be taken out
      for (const slug of s.addons || []) if (slug !== s.database_addon && !apps.some((a) => a.slug === slug)) apps.push({ slug, name: t("small_app_gone", { name: slug }) });
      /** @type {import("./panel.js").Place[]} */
      const places = [...s.places];
      for (const id of s.agents) if (!places.some((p) => p.id === id)) places.push({ id, name: "", gone: true });
      const there = this._overview?.data?.backups?.small || {};
      const local = new Set(s.places.filter((p) => p.local).map((p) => p.id));
      // without a key Home Assistant would store it readable: only here then
      const unsafe = (d) => s.encrypted === false && d.agents.some((id) => !local.has(id));
      // the app deletes full backups for them: a yes of its own, before they start there
      const seen = (agents) => agents.some((id) => id.startsWith("hassio."));
      const counted = (d) => s.counted_by && seen(d.agents);
      const ask = (d) => counted(d) && !(s.on && seen(s.agents));
      const blocked = (d) => !d.agents.length || unsafe(d) || (ask(d) && !d.accept_counted);
      // said at the button when only the tick is missing
      const wait = (d) => (d.agents.length && !unsafe(d) && ask(d) && !d.accept_counted ? t("small_counted_below") : undefined);
      const set = (change) => {
        this._smallDraft = { ...this._smallDraft, ...change };
        this._dialog = { ...this._dialog, disabled: blocked(this._smallDraft), wait: wait(this._smallDraft) };
      };
      const select = (key, values, label) => html`<label class="small-field"><span>${label}</span>
        <select .value=${String(this._smallDraft[key])} @change=${(e) => set({ [key]: Number(e.target.value) })}>
          ${[...new Set([...values, this._smallDraft[key]])].sort((a, b) => a - b).map((n) => html`<option value=${n} ?selected=${n === this._smallDraft[key]}>${t(`small_${key}_n`, { n })}</option>`)}
        </select></label>`;
      this._dialog = {
        title: t("small_title"),
        body: () => {
          const d = this._smallDraft;
          const hours = d.every * d.keep;
          // the new one takes a place: what is beyond the number goes, at every location
          const goes = d.agents.map((id) => [id, Math.max(0, (there[id] || 0) + 1 - d.keep)]).filter(([, n]) => n);
          const known = s.size && d.database === s.database && d.addons.length === (s.addons || []).length && d.addons.every((a) => s.addons.includes(a));
          return html`<p>${t("small_dialog")}</p>
            ${select("every", EVERY, t("small_every"))}
            ${select("keep", KEEP, t("small_keep"))}
            <p class="small" aria-live="polite">${hours < 48 ? t("small_reach_hours", { n: hours }) : t("small_reach_days", { n: Math.round(hours / 24) })}
              ${known ? t("small_total", { bytes: bytes(s.size * d.keep, this.lang) }) : t("small_total_unknown")}</p>
            ${s.database_possible === false
              ? html`<p class="muted small">${t("plan_db_elsewhere")}</p>`
              : html`<label class="setup-daily"><input type="checkbox" .checked=${d.database} @change=${(e) => set({ database: e.target.checked })} />
                  <span>${t("small_database")}</span></label>`}
            ${apps.length
              ? html`<details class="small-apps" ?open=${s.addons?.length > 0}><summary>${t("small_apps", { n: d.addons.length })}</summary>
                  <p class="muted small">${t("small_apps_text")}</p>
                  <fieldset class="move-pick"><legend class="sr-only">${t("small_apps", { n: d.addons.length })}</legend>
                    ${apps.map((a) => html`<label>
                      <input type="checkbox" .checked=${d.addons.includes(a.slug)}
                        @change=${(e) => set({ addons: e.target.checked ? [...this._smallDraft.addons, a.slug] : this._smallDraft.addons.filter((x) => x !== a.slug) })} />
                      <span>${a.name}</span></label>`)}</fieldset></details>`
              : nothing}
            ${places.length < 2 && d.agents.length ? nothing : html`<fieldset class="move-pick">
              <legend class="small">${t("small_where")}</legend>
              ${places.map((p) => html`<label>
                <input type="checkbox" .checked=${d.agents.includes(p.id)}
                  @change=${(e) => set({ agents: e.target.checked ? [...this._smallDraft.agents, p.id] : this._smallDraft.agents.filter((a) => a !== p.id) })} />
                <span>${p.gone ? t("small_place_gone", { name: this._setupAgentName(p) }) : this._setupAgentName(p)}</span></label>`)}
            </fieldset>`}
            ${unsafe(d) ? html`<p class="warn-text">${t("small_readable")}</p>
              <button class="btn" @click=${() => { this._dialog = undefined; this._navigate("/config/backup"); }}>${t("setup_open")}</button>` : nothing}
            ${counted(d)
              ? html`<p class="warn-text">${t(!s.counted_by.slug ? "small_apps_unknown" : `check_small_counted_warning${s.counted_by.read ? "" : "_unread"}`)}</p>
                ${ask(d)
                  ? html`<label class="setup-daily counted-yes"><input type="checkbox" .checked=${!!d.accept_counted} @change=${(e) => set({ accept_counted: e.target.checked || undefined })} />
                      <span>${t("small_counted_yes")}</span></label>`
                  : nothing}
                ${s.counted_by.slug
                  ? html`<button class="btn" @click=${() => { this._dialog = undefined; this._navigate(`/config/app/${s.counted_by.slug}/config`); }}>${t("app_open_settings")}</button>`
                  : nothing}`
              : nothing}
            ${goes.map(([id, n]) => html`<p class="small small-goes"><b>${t("small_goes_at", { n, place: this._setupAgentName(places.find((p) => p.id === id) || { id }) })}</b></p>`)}
            <p class="muted small">${t("small_consent")}</p>
            ${s.on
              ? html`<div class="dialog-links">
                  <button class="btn" ?disabled=${blocked(d)} @click=${async () => {
                    // with what the dialog shows now, not with what was saved before
                    this._dialog = undefined;
                    if (await this._setSmall({ on: true, ...this._smallDraft }, null)) await this._runSmall();
                  }}>${t("small_run")}</button>
                  <button class="btn" @click=${() => this._stopSmall()}>${t("small_disable")}</button></div>`
              : nothing}`;
        },
        confirm: t(s.on ? "settings_save" : "small_enable"),
        disabled: blocked(this._smallDraft),
        wait: wait(this._smallDraft),
        action: async () => {
          const first = !s.on;
          if ((await this._setSmall({ on: true, ...this._smallDraft }, first ? null : "small_saved")) && first) await this._runSmall();
        },
      };
    }

    async _setSmall(changes, done) {
      this._working = "small";
      try {
        this._small = await this._ws("small_backups_set", changes);
        if (done) this._showToast(this.t(done));
        return true;
      } catch (err) {
        this._showToast(this._errorText(err));
        return false;
      } finally {
        this._working = null;
        this._loadHealth();
      }
    }

    async _runSmall() {
      this._working = "small";
      this._showToast(this.t("small_running"));
      let failed = null;
      try {
        this._small = await this._ws("small_backups_run");
      } catch (err) {
        failed = err;
        await this._loadSmall();
      } finally {
        this._working = null;
      }
      const s = this._small;
      this._showToast(s?.error ? this._smallReason(s.error, s.detail) : failed ? this._errorText(failed) : this.t("small_done", { bytes: bytes(s.size, this.lang) }));
      await Promise.all([this._loadBackups(), this._loadHealth()]);
    }

    _stopSmall() {
      const t = this.t;
      this._dialog = {
        title: t("small_disable"),
        body: html`<p>${t("small_disable_text")}</p>`,
        confirm: t("small_disable"),
        action: () => this._setSmall({ on: false }, "small_disabled"),
      };
    }
  };
