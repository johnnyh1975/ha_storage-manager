// What InfluxDB does not take (influx_refused.py): which entities, why, and the way out of it.
import { html, nothing } from "lit";
import { dateOnly, number } from "./format.js";

const DAY = 86400;

/** @param {typeof import("./panel.js").PanelBase} Base */
export const InfluxRefused = (Base) =>
  class extends Base {
    get _refused() {
      return (this._influx?.connected && this._influx.refused) || null;
    }

    _refusedRow(entityId) {
      return this._refused?.rows.find((r) => r.id === entityId);
    }

    /** Above the list: how many, and the way to them. */
    _refusedNotice() {
      const t = this.t;
      const n = this._refused?.rows.length;
      if (!n) return nothing;
      return html`<div class="banner refused-note" role="status"><ha-icon icon="mdi:alert-outline"></ha-icon>
        <div class="txt"><b>${t("influx_refused_title", { n: number(n, this.lang) })}</b><br />${t("influx_refused_text")}</div>
        <button class="btn" @click=${() => this._refusedShow()}>${t("influx_refused_see")}</button></div>`;
    }

    async _refusedShow() {
      this._influxBegin({ _influxSearch: "", _influxFilter: "refused" });
      await this._goTo("influx-list");
      const list = this.renderRoot.querySelector(".influx-filters");
      list?.scrollIntoView?.({ block: "start" });
      list?.querySelector("[aria-pressed=true]")?.focus({ preventScroll: true });
    }

    /** A kind of field in words; the server's own word where there is none. */
    _refusedKind(kind) {
      return { float: this.t("influx_type_float"), integer: this.t("influx_type_integer"), string: this.t("influx_type_string"), boolean: this.t("influx_type_boolean") }[kind] || kind || "?";
    }

    _refusedWhy(row) {
      const t = this.t;
      if (row.reason === "limit" || row.reason === "other") return html`${t(`influx_refused_${row.reason}`)} <code>${row.detail}</code>`;
      return t(`influx_refused_${row.reason}`, { name: row.name, sent: this._refusedKind(row.sent), held: this._refusedKind(row.held) });
    }

    _refusedSince(row) {
      if (row.never) return this.t("influx_refused_never");
      return row.since ? this.t("influx_refused_since", { date: dateOnly(row.since, this.lang) }) : "";
    }

    /** What can be done about it, the best first. */
    _refusedButtons(row) {
      const t = this.t;
      const busy = !!this._working || this._refused.running;
      const name = this._influxName(row);
      const listed = this._influxList?.rows.find((r) => r.id === row.id);
      const label = (key) => t("action_for", { action: t(key), what: name });
      const attribute = row.reason === "attribute";
      const possible = this._influx.sparse?.state === "ready";
      return html`${attribute && !possible
          ? html`<p class="small">${t("err_influx_lines")}</p><pre tabindex="0">influxdb:\n  ignore_attributes:\n    - ${row.name}</pre>`
          : nothing}
        <div class="refused-do">
        ${attribute && possible
          ? html`<button class="btn primary" aria-label=${label("influx_refused_leave")} ?disabled=${busy} @click=${() => this._refusedLeave(row.name, true)}>${t("influx_refused_leave")}</button>`
          : nothing}
        ${listed?.locked
          ? html`<button class="btn" aria-label=${label("influx_refused_stop")} @click=${() => this._influxLocked(listed)}>${t("influx_refused_stop")}</button>`
          : listed && this._influxList.state === "ready"
          ? html`<button class="btn" aria-label=${label("influx_refused_stop")} ?disabled=${busy || !listed.sent} @click=${() => (this._isArchived(row.id) ? this._influxOffAsk(listed, name) : this._influxSwitch(row.id, false, { name }))}>${t("influx_refused_stop")}</button>`
          : nothing}
        ${["value", "limit"].includes(row.reason)
          ? html`<button class="btn" aria-label=${label("influx_refused_help")} @click=${() => this._refusedHelp(row)}>${t("influx_refused_help")}</button>`
          : nothing}</div>`;
    }

    _refusedHelp(row) {
      const t = this.t;
      this._state.ask({
        title: t("influx_refused_help"),
        body: row.reason === "limit"
          ? html`<p>${t("influx_refused_help_limit")}</p>`
          : html`<p>${t("influx_refused_help_why", { name: row.name })}</p><p>${t("influx_refused_help_do")}</p>`,
        info: true,
      });
    }

    async _refusedLeave(attribute, out) {
      if (!(await this._influxDo("influx_refused", { attribute, out }))) return;
      this._showToast(this._influx.restart ? this.t("influx_from_restart") : this.t(out ? "influx_refused_left" : "influx_refused_back", { name: attribute }));
      // the button is gone: the focus stays in the sheet, so that Escape closes it, or in the list
      await this.updateComplete;
      const now = this.renderRoot.activeElement;
      if (!now || now.disabled) this.renderRoot.querySelector(this._detail ? ".sheet" : "#sec-influx .influx-filters [aria-pressed=true]")?.focus({ preventScroll: true });
    }

    /** The filter "refused": not by device, each with its reason. */
    _refusedList() {
      const t = this.t;
      const r = this._refused;
      const q = (this._influxSearch || "").trim().toLowerCase();
      const rows = r.rows.filter((row) => !q || [row.id, this._influxName(row)].some((v) => v.toLowerCase().includes(q)));
      const three = this._influx.server?.version?.startsWith("3");
      return html`<p class="muted small refused-look" role="status">${r.running
            ? t("influx_refused_busy")
            : html`${r.at ? t("influx_refused_checked", { when: this._influxWhen(r.at) }) : ""}
              <button class="linklike" ?disabled=${!!this._working} @click=${() => this._influxDo("influx_refused")}>${t("influx_refused_check")}</button>`}</p>
        ${r.error && !r.running ? html`<p class="influx-made"><ha-icon icon="mdi:alert-outline"></ha-icon><span>${t("influx_refused_failed")} ${this._influxError(r.error)}</span></p>` : nothing}
        ${three && rows.length ? html`<p class="influx-made"><ha-icon icon="mdi:alert-outline"></ha-icon><span>${t("influx_refused_three")}</span></p>` : nothing}
        ${rows.length
          ? html`<ul class="influx-pick">${rows.map((row) => html`<li class="refused"><button class="linklike name" @click=${() => this._openDetail(row.id)}>${this._influxName(row)}</button>
              <p class="small muted">${this._refusedWhy(row)}<br />${this._refusedSince(row)}</p>${this._refusedButtons(row)}</li>`)}</ul>`
          : html`<p class="muted small">${t(r.rows.length ? "influx_none_found" : "influx_refused_none")}</p>`}`;
    }

    /** Attributes left out, with the way back. */
    _refusedIgnored() {
      const t = this.t;
      const names = this._refused?.ignored || [];
      if (!names.length) return nothing;
      return html`<div class="refused-out"><b class="small">${t("influx_refused_ignored")}</b><ul>${names.map((name) => html`<li><code>${name}</code>
        <button class="linklike" aria-label=${t("action_for", { action: t("influx_refused_send"), what: name })} ?disabled=${!!this._working || this._refused.running}
          @click=${() => this._refusedLeave(name, false)}>${t("influx_refused_send")}</button></li>`)}</ul></div>`;
    }

    // ----------------------------------------------- in the entity's sheet

    _refusedOf(entityId) {
      const t = this.t;
      const row = this._refusedRow(entityId);
      const now = Date.now() / 1000;
      const start = now - (this._influx?.archive?.standard || 10) * DAY;
      const line = (part, between) => html`<div class="refused-line" aria-hidden="true"><i style="width:${100 * part}%"></i></div>
        <div class="refused-axis small muted"><span>${dateOnly(start, this.lang)}</span>${between ? html`<span class="gap">${between}</span>` : nothing}<span>${t("influx_today")}</span></div>`;
      if (row) {
        const part = row.since ? Math.max(0, (row.since - start) / (now - start)) : 0;
        return html`<div class="banner refused-box"><ha-icon icon="mdi:alert-outline"></ha-icon><div class="txt"><b>${t("influx_refused_box")}</b>
          ${row.since ? line(part, t("influx_refused_missing", { date: dateOnly(row.since, this.lang) })) : nothing}
          <p>${this._refusedWhy(row)}${row.never ? ` ${t("influx_refused_never")}` : ""}</p>
          ${this._refusedButtons(row)}
          ${row.reason === "attribute" ? html`<p class="small">${t("influx_refused_then")}</p>` : nothing}</div></div>`;
      }
      const healed = this._refused?.healed[entityId];
      if (!healed) return nothing;
      return html`<div class="refused-ok" role="status"><ha-icon icon="mdi:check-circle"></ha-icon><div class="txt"><b>${t("influx_refused_again")}</b>
        <p>${healed.points ? t("influx_refused_added", { n: number(healed.points, this.lang) }) : ""}
          ${healed.attribute
            ? html`${t("influx_refused_gone", { name: healed.attribute })}
                <button class="linklike" ?disabled=${!!this._working} @click=${() => this._refusedLeave(healed.attribute, false)}>${t("undo_button")}</button>`
            : nothing}</p></div></div>`;
    }
  };
