// Statistics out of a damaged database copy: choose it, read it, look, bring back (rescue.py).
import { html, nothing } from "lit";
import { bytes, number, dateOnly, dateTime } from "./format.js";

const LEFT = ["missing", "unit", "new", "old", "external"];

export const RescueSection = (Base) =>
  class extends Base {
    /** The way in, beside the files and in the database health; it says when a result waits. */
    _rescueButton() {
      const { reading, read } = this._overview?.rescue || {};
      return html`<button class="btn rescue-open" ?disabled=${!!this._working} @click=${() => this._askRescue()}>${this.t(
        reading ? "rescue_reading_short" : read ? "rescue_show" : "rescue_button"
      )}</button>`;
    }

    /** What the server says with the next overview, already now. */
    _rescueIs(reading, read) {
      if (this._overview) this._overview = { ...this._overview, rescue: { reading, read } };
    }

    /** While a damaged copy lies there: where a person looks who misses their statistics. */
    _rescueHint() {
      if (!this._overview?.data?.files?.hogs?.some((h) => h.key === "corrupt_databases")) return nothing;
      const t = this.t;
      return this._hsPart("info", "mdi:information-outline", t("rescue_health"), html`<p class="muted small">${t("hs_copy_hint")}</p>${this._rescueButton()}`);
    }

    /** The copy that is being read or was read, else which one; reading starts with the button. */
    _askRescue() {
      const { reading, read } = this._overview?.rescue || {};
      const known = reading || read;
      return known ? this._readRescue(known) : this._pickRescue();
    }

    async _pickRescue() {
      const t = this.t;
      let copies;
      try {
        ({ copies } = await this._ws("rescue_copies"));
      } catch (err) {
        this._showToast(this._errorText(err));
        return;
      }
      if (!copies.length) {
        this._showToast(t("err_rescue_gone"));
        return;
      }
      let pick = copies[0].name;
      const label = (c) => t("rescue_copy", { date: dateTime(c.damaged_at, this.lang), bytes: bytes(c.size, this.lang) });
      this._dialog = {
        title: t("rescue_title"),
        body: html`<p>${t("rescue_intro")}</p>
          ${copies.length > 1
            ? html`<fieldset class="move-pick">
                <legend class="small">${t("rescue_pick")}</legend>
                ${copies.map((c, i) => html`<label>
                  <input type="radio" name="rescue-copy" .checked=${i === 0} @change=${() => (pick = c.name)} />
                  <span>${label(c)}</span></label>`)}
              </fieldset>`
            : html`<p>${label(copies[0])}</p>`}
          <p class="muted small">${t("rescue_read_note")}</p>`,
        confirm: t("rescue_read"),
        action: () => this._readRescue(pick),
      };
    }

    async _readRescue(name) {
      const t = this.t;
      let shown = null;
      let failed = null;
      const dialog = {
        title: t("rescue_title"),
        body: () => html`<div aria-live="polite">${failed
          ? html`<p class="warn-text">${failed}</p>`
          : shown ? this._rescueBody(shown) : html`<p>${t("rescue_reading")}</p><p class="muted small">${t("rescue_reading_close")}</p>`}</div>`,
        confirm: t("rescue_confirm"),
        // nothing to say yes to: one button that closes
        get info() {
          return !shown?.hours || shown.free < shown.need;
        },
        close: t("window_close"),
        action: () => this._runRescue(shown.id),
      };
      this._dialog = dialog;
      // only the newest one tells the end when several waited for it
      this._rescueWaits = dialog;
      if (this._overview?.rescue?.read !== name) this._rescueIs(name, null);
      try {
        shown = await this._ws("rescue_preview", { name });
      } catch (err) {
        failed = this._errorText(err);
      }
      if (this._rescueWaits !== dialog) return;
      this._rescueIs(null, failed ? null : name);
      if (this._dialog === dialog) {
        const box = this.renderRoot.querySelector("sm-dialog");
        box?.requestUpdate();
        await box?.updateComplete;
        // the button that had the focus is gone with the answer
        if (!box?.contains(this.renderRoot.activeElement)) box?.querySelector(".actions button")?.focus({ preventScroll: true });
        return;
      }
      // closed meanwhile: the answer is not forced on anyone, a message and the button say it is there
      this._showToast(failed || t("rescue_ready", { button: t("rescue_show") }));
    }

    _rescueBody(p) {
      const t = this.t;
      const n = (v) => number(v, this.lang);
      const day = (ts) => dateOnly(ts, this.lang);
      const name = (id) => this.hass?.states?.[id]?.attributes?.friendly_name || id;
      return html`${p.hours
          ? html`<p class="rescue-found"><b>${t("rescue_found", { hours: n(p.hours), count: n(p.statistics), from: day(p.first), to: day(p.last) })}</b>
              ${p.energy ? t("rescue_energy", { count: n(p.energy) }) : nothing}</p>
            <details class="small"><summary>${t("rescue_names")}</summary>
              <ul class="rescue-list">${p.items.map((i) => html`<li>${name(i.statistic_id)} <span class="muted">${day(i.first)} – ${day(i.last)}</span></li>`)}</ul></details>
            ${p.meters ? html`<p>${t("rescue_meters")}</p>` : nothing}
            ${p.converted ? html`<p class="small">${t("rescue_converted", { count: n(p.converted) })}</p>` : nothing}`
          : html`<p>${t("rescue_none")}</p>`}
        ${p.lost || p.bad || p.open_end
          ? html`<p class="small">${p.lost ? t("rescue_lost", { count: n(p.lost) }) : nothing}
              ${p.bad ? t("rescue_bad", { count: n(p.bad) }) : nothing}
              ${p.open_end ? t("rescue_open_end") : nothing}</p>`
          : nothing}
        ${LEFT.some((k) => p.left[k])
          ? html`<details class="small"><summary>${t("rescue_left")}</summary>
              ${LEFT.filter((k) => p.left[k]).map((k) => html`<p>${t(`rescue_left_${k}`, { count: n(p.left[k].count) })}
                <span class="muted" style="overflow-wrap:anywhere">${p.left[k].names.join(", ")}</span></p>`)}
            </details>`
          : nothing}
        ${p.hours ? html`<p class="muted small">${t("rescue_note")}</p>` : nothing}
        ${p.hours && p.free < p.need ? html`<p class="warn-text">${t("blocked_no_space", { need: bytes(p.need, this.lang) })}</p>` : nothing}
        ${this._overview?.data?.files?.hogs?.find((h) => h.key === "corrupt_databases")?.path_count > 1
          ? html`<p><button class="linklike small" @click=${() => this._pickRescue()}>${t("rescue_other")}</button></p>`
          : nothing}`;
    }

    async _runRescue(scan) {
      const t = this.t;
      this._working = "rescue";
      try {
        const res = await this._ws("rescue_statistics", { scan });
        if (res.blocked) {
          const key = `blocked_${res.blocked}`;
          this._showToast(t(key, { need: bytes(Number(res.detail) || 0, this.lang), detail: res.detail || "" }));
        } else {
          // where to look, and what is left to do: worth a message that stays
          this._dialog = {
            title: t("rescue_title"),
            body: html`<p>${t(res.done ? "rescue_done" : "rescue_part", { hours: number(res.hours, this.lang), count: number(res.statistics, this.lang) })}</p>
              ${res.changed ? html`<p>${t("rescue_changed", { count: number(res.changed, this.lang) })}</p>` : nothing}
              <p>${t("rescue_check")}</p>
              ${res.undo?.id
                ? html`<p class="muted small">${t("undo_saved")}</p>
                  <button class="btn rescue-undo" @click=${() => this._previewUndo(res.undo.id)}>${t("undo_button")}</button>`
                : nothing}`,
            info: true,
          };
        }
        await this._loadOverview();
      } catch (err) {
        this._showToast(this._errorText(err));
      } finally {
        this._working = null;
      }
    }
  };
