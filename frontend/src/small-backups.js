// Small backups between the daily ones (small_backups.py): the card on the
// Backups page and the dialog with their settings.
import { html, nothing } from "lit";
import { bytes, dateTime } from "./format.js";

const EVERY = [1, 2, 3, 4, 6, 8, 12];
const KEEP = [4, 8, 12, 16, 24, 48];
const REASONS = new Set(["busy", "failed", "location", "no_location", "no_space", "not_verified", "unavailable"]);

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
        detail: reason === "location" ? (detail || "").split(", ").map((a) => this._agentName(a)).join(", ") : detail || "–",
      });
    }

    _renderSmall() {
      const s = this._small;
      if (!s?.available) return nothing;
      const t = this.t;
      const working = this._working === "small";
      const state = !s.on ? "off" : s.error ? "error" : "on";
      const places = s.agents.map((a) => this._agentName(a)).join(", ");
      return html`<section class="card bk-small" aria-labelledby="bk-small">
        <div class="row"><h2 id="bk-small" style="margin:0">${t("small_title")}</h2><span class="spacer"></span>
          <span class="tag ${state === "on" ? "ok" : state === "error" ? "warn" : ""}">${t(`small_state_${state}`)}</span></div>
        <p>${s.on ? t("small_on", { n: s.every, keep: s.keep }) : t("small_off")}</p>
        ${s.on
          ? html`<p class="muted small">${t(s.database ? "small_with_db" : "small_without_db")} ${t("small_places", { places })}</p>
              ${s.error ? html`<p class="small warn-text">${this._smallReason(s.error, s.detail)}</p>` : nothing}
              ${s.last
                ? html`<p class="small">${t("small_last", { date: dateTime(s.last, this.lang), bytes: bytes(s.size, this.lang) })}</p>`
                : nothing}`
          : nothing}
        <div class="row">
          <button class="btn" ?disabled=${!!this._working} @click=${() => this._editSmall()}>${t(s.on ? "small_change" : "small_enable")}</button>
          ${s.on
            ? html`<button class="btn" ?disabled=${!!this._working} @click=${() => this._runSmall()}>${working ? html`<span class="spinner"></span>` : nothing}${t("small_run")}</button>
                <button class="btn" ?disabled=${!!this._working} @click=${() => this._stopSmall()}>${t("small_disable")}</button>`
            : nothing}
        </div>
      </section>`;
    }

    _editSmall() {
      const t = this.t;
      const s = this._small;
      this._smallDraft = { every: s.every, keep: s.keep, database: s.database, agents: [...s.agents] };
      const set = (change) => {
        this._smallDraft = { ...this._smallDraft, ...change };
        this._dialog = { ...this._dialog, disabled: !this._smallDraft.agents.length };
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
          const known = s.size && d.database === s.database;
          return html`<p>${t("small_dialog")}</p>
            ${select("every", EVERY, t("small_every"))}
            ${select("keep", KEEP, t("small_keep"))}
            <p class="small" aria-live="polite">${hours < 48 ? t("small_reach_hours", { n: hours }) : t("small_reach_days", { n: Math.round(hours / 24) })}
              ${known ? t("small_total", { bytes: bytes(s.size * d.keep, this.lang) }) : t("small_total_unknown")}</p>
            <label class="setup-daily"><input type="checkbox" .checked=${d.database} @change=${(e) => set({ database: e.target.checked })} />
              <span>${t("small_database")}</span></label>
            <fieldset class="move-pick">
              <legend class="small">${t("small_where")}</legend>
              ${s.places.map((p) => html`<label>
                <input type="checkbox" .checked=${d.agents.includes(p.id)}
                  @change=${(e) => set({ agents: e.target.checked ? [...this._smallDraft.agents, p.id] : this._smallDraft.agents.filter((a) => a !== p.id) })} />
                <span>${this._setupAgentName(p)}</span></label>`)}
            </fieldset>
            <p class="muted small">${t("small_consent")}</p>`;
        },
        confirm: t(s.on ? "settings_save" : "small_enable"),
        disabled: !this._smallDraft.agents.length,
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
