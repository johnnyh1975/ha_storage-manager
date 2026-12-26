// Statistics out of a damaged database copy: choose it, read it, look, bring back (rescue.py).
import { html, nothing } from "lit";
import { bytes, number, dateOnly, dateTime } from "./format.js";

const LEFT = ["missing", "unit", "new", "external"];

export const RescueSection = (Base) =>
  class extends Base {
    /** Which copy; reading starts with the button. */
    async _askRescue() {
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
          : shown ? this._rescueBody(shown) : html`<p>${t("rescue_reading")}</p>`}</div>`,
        confirm: t("rescue_confirm"),
        get disabled() {
          return !shown?.hours || shown.free < shown.need;
        },
        action: () => this._runRescue(shown.id),
      };
      this._dialog = dialog;
      try {
        shown = await this._ws("rescue_preview", { name });
      } catch (err) {
        failed = this._errorText(err);
      }
      // closed meanwhile: the answer is not forced on anyone
      if (this._dialog === dialog) this.renderRoot.querySelector("sm-dialog")?.requestUpdate();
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
              <ul>${p.items.map((i) => html`<li>${name(i.statistic_id)} <span class="muted">${day(i.first)} – ${day(i.last)}</span></li>`)}
                ${p.statistics > p.items.length ? html`<li>${t("apply_more", { n: n(p.statistics - p.items.length) })}</li>` : nothing}</ul></details>
            ${p.meters ? html`<p>${t("rescue_meters")}</p>` : nothing}`
          : html`<p>${t("rescue_none")}</p>`}
        ${p.lost || p.bad || p.open_end
          ? html`<p class="small">${p.lost ? t("rescue_lost", { count: n(p.lost) }) : nothing}
              ${p.bad ? t("rescue_bad", { count: n(p.bad) }) : nothing}
              ${p.open_end ? t("rescue_open_end") : nothing}</p>`
          : nothing}
        ${LEFT.some((k) => p.left[k])
          ? html`<details class="small"><summary>${t("rescue_left")}</summary>
              ${LEFT.filter((k) => p.left[k]).map((k) => html`<p>${t(`rescue_left_${k}`, { count: n(p.left[k].count) })}
                <span class="muted" style="overflow-wrap:anywhere">${p.left[k].names.join(", ")}${p.left[k].count > p.left[k].names.length ? " …" : ""}</span></p>`)}
            </details>`
          : nothing}
        ${p.hours ? html`<p class="muted small">${t("rescue_note")}</p>` : nothing}
        ${p.hours && p.free < p.need ? html`<p class="warn-text">${t("blocked_no_space", { need: bytes(p.need, this.lang) })}</p>` : nothing}`;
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
              <p>${t("rescue_check")}</p>`,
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
