// The shared parts of every dialog that deletes: the numbers that matter as
// large tiles, what goes for good first and with a tick of its own, then what
// Undo brings back, the checks folded. The panel keeps the tick (`_yes`).
import { html, nothing } from "lit";
import { bytes, number } from "./format.js";

const NAMES_SHOWN = 50;

/** @param {typeof import("./panel.js").PanelBase} Base */
export const DeletePreview = (Base) =>
  class extends Base {
    _tile(kind, icon, value, label) {
      return html`<div class="copy-tile ${kind}"><ha-icon icon=${icon}></ha-icon><div><b>${value}</b> <span>${label}</span></div></div>`;
    }

    /** The space that goes for good and the space Undo brings back; nothing where there is no number. */
    _tiles({ gone = 0, undo = 0, goneLabel = "copy_tile_gone", more = nothing }) {
      if (!gone && !undo && more === nothing) return nothing;
      return html`<div class="copy-tiles">
        ${gone ? this._tile("gone", "mdi:delete-forever-outline", bytes(gone, this.lang), this.t(goneLabel)) : nothing}
        ${undo ? this._tile("undo", "mdi:undo-variant", bytes(undo, this.lang), this.t("copy_tile_undo")) : nothing}
        ${more}</div>`;
    }

    /** One line: what, how much, and the names to open. */
    _line(icon, label, value = "", names = [], n = names.length, limit = NAMES_SHOWN) {
      const shown = names.filter(Boolean).slice(0, limit);
      const line = html`<ha-icon icon=${icon}></ha-icon><span class="what">${label}</span> <span class="value">${value}</span>`;
      if (!shown.length) return html`<li><div class="line">${line}</div></li>`;
      return html`<li><details class="copy-more"><summary class="line">${line}</summary>
        <div class="muted small copy-names">${shown.join(", ")}${n > shown.length ? ` ${this.t("plan_thin_more", { n: number(n - shown.length, this.lang) })}` : ""}</div></details></li>`;
    }

    _warnLine(text) {
      return html`<li class="warn-text"><div class="line"><ha-icon icon="mdi:alert-outline"></ha-icon><span class="what">${text}</span></div></li>`;
    }

    /**
     * @param {string} kind
     * @param {string} icon
     * @param {unknown} title
     * @param {unknown} lines
     * @param {unknown} [more]
     */
    _part(kind, icon, title, lines, more = nothing) {
      return html`<div class="copy-part ${kind}"><h3><ha-icon icon=${icon}></ha-icon>${title}</h3>
        <ul>${lines}</ul>${more}</div>`;
    }

    /** What goes for good, with the tick it needs. */
    _gonePart(title, lines, tick = true) {
      return this._part("gone", "mdi:delete-forever-outline", title, lines, tick ? this._yesTick() : nothing);
    }

    /** Deleting stops and asks when nothing can be saved first: said where the tick is. */
    _noCopyLine(safety) {
      return safety?.backup?.action === "stop_no_copy" ? this._warnLine(this.t("del_no_copy")) : nothing;
    }

    _yesTick() {
      return html`<label class="setup-daily copy-yes"><input type="checkbox" .checked=${!!this._yes}
        @change=${(e) => { this._yes = e.target.checked; this._dialog = { ...this._dialog, disabled: this._stopped() || !this._yes }; }} />
        <span>${this.t("copy_yes")}</span></label>`;
    }

    /** A framed part with its title: a finding of the database health, and what looks like one elsewhere. */
    _hsPart(status, icon, title, body) {
      return html`<div class="hs-part ${status}"><h3><ha-icon icon=${icon}></ha-icon><span>${title}</span></h3>${body}</div>`;
    }

    /** Why nothing can be confirmed while the database is damaged, and the way to its repair. */
    _damagedNote(damaged) {
      return damaged
        ? html`<p class="warn-text"><b>${this.t("cl_damaged_title")}</b></p>
            <button class="btn" @click=${() => { this._dialog = undefined; this._goTo("health"); }}>${this.t("cl_damaged_go")}</button>`
        : nothing;
    }

    /** Not to be confirmed at all, whatever is ticked. */
    _stopped() {
      const stop = this._dialog?.stop;
      return !!(typeof stop === "function" ? stop() : stop);
    }

    /** The history kept, before and after, as one bar. */
    _daysBar({ from, to }) {
      const t = this.t;
      const share = Math.max(8, Math.min(92, (to / from) * 100));
      return html`<li><div class="copy-days" role="img" aria-label=${t("copy_days", { from, to })}>
        <div class="bar"><div class="stays" style="width:${share}%">${t("days", { n: to })}</div><div class="goes"></div></div>
        <span class="small">${t("days", { n: from })}</span></div></li>`;
    }

    /** The checks before a deletion: folded while there is nothing to worry about. */
    _checksFold(safety, targets) {
      if (!safety) return nothing;
      const fine = safety.space.ok && !["unavailable", "without_database", "stop_no_copy", "disabled"].includes(safety.backup.action);
      return html`<details class="copy-more copy-checks" ?open=${!fine}><summary>${this.t("copy_checks")}</summary>${this._safetyItems(safety, targets)}</details>`;
    }
  };
