// Hours in which a meter seems to have used too much, below "Database health" (meter_jumps.py).
import { html, nothing } from "lit";
import { number, dateOnly, clock } from "./format.js";

const HOUR = 3600;
const SHOWN = 3;

/** @param {typeof import("./panel.js").PanelBase} Base */
export const MeterJumps = (Base) =>
  class extends Base {
    _amount(value, unit) {
      const digits = Math.abs(value) >= 100 ? 0 : Math.abs(value) >= 10 ? 1 : 2;
      return `${number(Number(value.toFixed(digits)), this.lang)}${unit ? `\u00a0${unit}` : ""}`;
    }

    _jumpName(jump) {
      return this.hass?.states?.[jump.statistic_id]?.attributes?.friendly_name || jump.statistic_id;
    }

    /** The possible jumps, each to look at; those taken for right folded below. */
    _jumpPart(jumps) {
      if (!jumps || !(jumps.count || jumps.hidden)) return nothing;
      const t = this.t;
      const n = (v) => number(v, this.lang);
      const row = (j) => this._hsRow(
        this._jumpName(j),
        t("jump_row", { date: dateOnly(j.at, this.lang), time: clock(j.at, this.lang), use: this._amount(j.use, j.unit) }),
        html`<button class="btn jump-look" ?disabled=${!!this._working} aria-label=${t("action_for", { action: t("jump_look"), what: this._jumpName(j) })}
          @click=${() => this._askJump(j)}>${t("jump_look")}</button>`
      );
      const open = jumps.items.filter((j) => !j.hidden);
      const fine = jumps.items.filter((j) => j.hidden);
      const fold = (label, items) => html`<details class="copy-more"><summary class="linklike">${label}</summary><ul class="stat-issues">${items.map(row)}</ul></details>`;
      const right = fine.length ? fold(t("jump_fine_ones", { n: n(jumps.hidden) }), fine) : nothing;
      if (!jumps.count) return html`<div class="jumps-fine small">${right}</div>`;
      return this._hsPart("warning jumps", "mdi:alert", t("jump_title", { n: n(jumps.count) }), html`
        <ul class="stat-issues">${open.slice(0, SHOWN).map(row)}</ul>
        ${open.length > SHOWN ? fold(t("hs_more_here", { n: n(open.length - SHOWN) }), open.slice(SHOWN)) : nothing}
        ${jumps.count > open.length ? html`<p class="muted small">${t("jump_more", { n: n(jumps.count - open.length) })}</p>` : nothing}
        ${right}`);
    }

    async _askJump(jump) {
      const t = this.t;
      const which = { metadata_id: jump.metadata_id, at: jump.at };
      let p;
      try {
        p = await this._ws("meter_jump", which);
      } catch (err) {
        this._showToast(this._errorText(err));
        if (err?.message === "jump_gone") await this._loadHealth();
        return;
      }
      this._state.ask({
        title: t("jump_one"),
        body: html`${this._jumpBody(p)}
          <p class="rescue-line"><ha-icon icon=${p.hidden ? "mdi:eye-outline" : "mdi:eye-off-outline"}></ha-icon>
            <span><button class="linklike jump-hide" @click=${() => this._hideJump(which, !p.hidden)}>${t(p.hidden ? "jump_report" : "jump_fine")}</button>
              ${p.hidden ? nothing : html`<br /><span class="muted small">${t("jump_fine_hint")}</span>`}</span></p>`,
        confirm: t("jump_correct"),
        action: () => this._correctJump(which),
      });
    }

    _jumpBody(p) {
      const t = this.t;
      const use = (v) => this._amount(v, p.unit);
      const day = dateOnly(p.at, this.lang);
      const line = (icon, text, kind = "") => html`<p class="rescue-line ${kind}"><ha-icon icon=${icon}></ha-icon><span>${text}</span></p>`;
      const chart = (key, label) => {
        const most = Math.max(...p.hours.map((h) => h[key]), 0);
        const top = t("jump_most", { use: use(most) });
        return html`<div class="jump-label small"><span>${label}</span><span class="muted">${top}</span></div>
          <div class="jump-bars" role="img" aria-label="${label}: ${top}">${p.hours.map((h) => html`<i class=${key === "now" && h.start === p.at ? "off" : ""}
            style="height:${most > 0 ? Math.max((100 * Math.max(h[key], 0)) / most, 2) : 2}%"></i>`)}</div>`;
      };
      const cost = p.cost;
      return html`<p><b>${this._jumpName(p)}</b><br />${t("jump_when", { date: day, start: clock(p.at, this.lang), end: clock(p.at + HOUR, this.lang) })}</p>
        <p>${t("jump_ask", { use: use(p.use) })}</p>
        <p class="muted small">${t("jump_why")}</p>
        ${chart("now", t("jump_now"))}${chart("then", t("jump_then"))}
        <div class="jump-label small muted" aria-hidden="true"><span>${clock(p.hours[0].start, this.lang)}</span><span>${clock(p.hours.at(-1).start + HOUR, this.lang)}</span></div>
        ${line("mdi:calendar-today", t("jump_day", { date: day, now: use(p.day_now), then: use(p.day_then) }))}
        ${!cost ? nothing
          : cost.then == null ? line("mdi:cash", t("jump_cost_stays"), "warn-text")
          : line("mdi:cash", t("jump_cost", { now: this._amount(cost.now, cost.unit), then: this._amount(cost.then, cost.unit) }))}
        ${line("mdi:undo", t("rescue_undo_days"))}`;
    }

    async _hideJump(which, hidden) {
      this._state.close();
      try {
        this._state.setHealth(await this._ws("meter_jump_hide", { ...which, hidden }));
        this._showToast(this.t(hidden ? "jump_hidden" : "jump_reported"));
      } catch (err) {
        this._showToast(this._errorText(err));
      }
    }

    async _correctJump(which) {
      const t = this.t;
      this._state.begin("meter_jump");
      try {
        const res = await this._ws("meter_jump_correct", which);
        if (res.blocked) this._showToast(t(`blocked_${res.blocked}`, { detail: res.detail || "" }));
        else this._showToast(`${t("jump_done")} ${t("undo_saved")}`, this._undoAction(res));
      } catch (err) {
        this._showToast(this._errorText(err));
      } finally {
        this._state.end();
      }
      await Promise.all([this._loadOverview(), this._loadHealth()]);
    }
  };
