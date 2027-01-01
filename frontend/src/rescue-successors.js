// Old entities in a source: which one of today goes on for each (rescue_successors.py).
import { html, nothing } from "lit";
import { live } from "lit/directives/live.js";
import { number, dateOnly } from "./format.js";

// so many are open to see; the others fold
const FIRST = 5;
// a search is worth its place from here on
const MANY = 8;
// of the entities of today, those with the most similar names
const LISTED = 30;

const note = (icon, text, kind = "muted") => html`<span class="rescue-line small ${kind}"><ha-icon icon=${icon}></ha-icon><span>${text}</span></span>`;
const has = (text, query) => text.toLowerCase().includes(query.trim().toLowerCase());
// 9.4 kWh a day, 0.042 as well
const rate = (v) => (Math.abs(v) < 10 ? Number(v.toPrecision(2)) : Math.round(v));

/** @param {typeof import("./panel.js").PanelBase} Base */
export const RescueSuccessors = (Base) =>
  class extends Base {
    _oldWithout(p) {
      return (p.olds || []).filter((o) => !o.target);
    }

    _oldBack(p) {
      return (p.olds || []).filter((o) => o.brought);
    }

    _entityName(id) {
      return this.hass?.states?.[id]?.attributes?.friendly_name || id;
    }

    /** The result after successors were chosen, or after they were not. */
    _showRescue(shown) {
      this._state.ask({ body: () => html`<div aria-live="polite">${this._rescueBody(shown)}</div>`, ...this._rescueAsks(shown) });
    }

    /** In the result: old entities nobody goes on for yet. */
    _rescueOldAsk(p) {
      const t = this.t;
      const count = this._oldWithout(p).length;
      if (!count) return nothing;
      return html`<div class="rescue-ask"><ha-icon icon="mdi:swap-horizontal"></ha-icon>
        <div><div>${t("rescue_olds_without", { n: number(count, this.lang) })}</div><div class="muted small">${t("rescue_olds_why")}</div>
          ${p.hours ? html`<button class="btn rescue-olds-open" @click=${() => this._askOlds(p)}>${t("stat_move")}</button>` : nothing}</div></div>`;
    }

    /** In the result and at the end: what came from which old entity. */
    _rescueOldList(p, change = true) {
      return html`<ul class="rescue-list small">${this._oldBack(p).map((o) => html`<li>${this._entityName(o.target)}
          <span class="muted">${this.t("rescue_from_old", { name: o.statistic_id })}, ${dateOnly(o.first, this.lang)} – ${dateOnly(o.until, this.lang)}</span>${o.empty_days
            ? html`<br><span class="muted">${this._oldGap(o)}</span>` : nothing}</li>`)}</ul>
        ${change ? html`<p><button class="linklike small" @click=${() => this._askOlds(p)}>${this.t("plan_change")}</button></p>` : nothing}`;
    }

    // ------------------------------------------------------------ all old entities

    /** ``entry``: the successors there were when this was opened; Back returns to them. */
    _askOlds(shown, entry = this._pairs(shown)) {
      const t = this.t;
      let query = "";
      let open = false;
      const same = () => JSON.stringify(entry) === JSON.stringify(this._pairs(shown));
      const body = () => {
        const all = shown.olds;
        const found = query ? all.filter((o) => has(`${o.statistic_id} ${o.target || ""}`, query)) : all;
        // what has a successor stays in sight
        const top = query ? found : all.filter((o, i) => i < FIRST || o.target);
        const rest = query ? [] : all.filter((o) => !top.includes(o));
        return html`<p class="muted">${t("rescue_olds_intro")}</p>
          ${all.length > MANY ? this._oldSearch(query, (v) => { query = v; this._rescueRedraw(); }) : nothing}
          ${query && !found.length ? html`<p role="status">${t("influx_none_found")}</p>` : nothing}
          <ul class="rescue-olds">${top.map((o) => this._oldRow(shown, o, entry))}</ul>
          ${rest.length
            ? html`<details class="rescue-fold" ?open=${open} @toggle=${(e) => { open = e.target.open; this._rescueRedraw(); }}>
                <summary><ha-icon icon="mdi:format-list-bulleted"></ha-icon><span>${t("rescue_olds_more")}</span><b class="num">${number(rest.length, this.lang)}</b></summary>
                ${open ? html`<ul class="rescue-olds">${rest.map((o) => this._oldRow(shown, o, entry))}</ul>` : nothing}</details>`
            : nothing}`;
      };
      this._state.ask({
        title: t("rescue_olds"),
        body,
        wide: true,
        cancel: t("rescue_back_step"),
        back: () => (same() ? this._showRescue(shown) : this._assignOlds(shown, entry, (now) => this._showRescue(now))),
        confirm: t("hold_preview"),
        action: () => this._showRescue(shown),
      });
    }

    _pairs(shown) {
      return Object.fromEntries((shown.olds || []).filter((o) => o.target).map((o) => [o.statistic_id, o.target]));
    }

    _oldSearch(query, set) {
      const label = this.t("influx_search");
      return html`<label class="keep-search"><ha-icon icon="mdi:magnify"></ha-icon>
        <input type="search" aria-label=${label} placeholder=${label} .value=${live(query)} @input=${(e) => set(e.target.value)} /></label>`;
    }

    _oldRow(shown, o, entry) {
      const t = this.t;
      const day = (ts) => dateOnly(ts, this.lang);
      const facts = [o.unit, `${day(o.first)} – ${day(o.last)}`, o.energy ? t("rescue_energy") : ""].filter(Boolean).join(", ");
      const choose = () => this._askSuccessor(shown, o, entry);
      return html`<li><b>${o.statistic_id}</b><span class="muted small">${facts}</span>
        ${o.target
          ? html`<div class="rescue-to"><ha-icon icon="mdi:arrow-right"></ha-icon>
                <span>${this._entityName(o.target)}${this._entityName(o.target) === o.target ? nothing : html`<span class="muted small">${o.target}</span>`}</span>
                <button class="linklike" aria-label=${`${t("plan_change")}: ${o.statistic_id}`} @click=${choose}>${t("plan_change")}</button></div>
              ${this._oldNotes(shown, o)}`
          : html`<button class="btn" aria-label=${`${t("stat_move")}: ${o.statistic_id}`} @click=${choose}>${t("stat_move")}</button>`}</li>`;
    }

    /** The days between the last hour of an old entity and what goes on behind it. */
    _oldGap(o) {
      return this.t("rescue_old_gap", { n: number(o.empty_days, this.lang), from: dateOnly(o.until, this.lang), to: dateOnly(o.next_start, this.lang) });
    }

    /** What a choice brings, and what could speak against it. */
    _oldNotes(shown, o) {
      const t = this.t;
      const n = (v) => number(v, this.lang);
      const day = (ts) => dateOnly(ts, this.lang);
      const out = [];
      if (!o.brought) {
        out.push(note("mdi:alert", o.aged ? t("rescue_old_aged_all") : t("rescue_old_inside", { name: o.next }), "warn-text"));
      } else {
        if (o.empty_days) {
          out.push(note("mdi:calendar-alert", this._oldGap(o)));
        } else {
          out.push(note("mdi:check-circle-outline",
            o.next === o.target ? t("rescue_old_joins", { date: day(o.next_start) }) : t("rescue_old_joins_old", { name: o.next }), "muted ok"));
        }
        if (o.both_days) out.push(note("mdi:calendar-arrow-right", t("rescue_old_both", { n: n(o.both_days) })));
        if (o.aged) out.push(note("mdi:calendar-clock", t("rescue_old_aged")));
      }
      if (o.role) {
        out.push(note("mdi:alert", t("rescue_old_role", { old: t(`rescue_role_${o.role}`), now: t(`rescue_role_${o.role_now}`) }), "warn-text"));
      }
      if (o.then != null && o.now != null) {
        const use = { then: n(rate(o.then)), now: n(rate(o.now)), unit: o.unit_now || "" };
        out.push(o.far ? note("mdi:alert", t("rescue_old_far", use), "warn-text") : note("mdi:chart-line", t("rescue_old_use", use)));
      }
      const cost = shown.olds.find((x) => x.statistic_id === o.cost);
      if (cost && !cost.target) out.push(note("mdi:cash", t("rescue_old_cost", { id: o.cost })));
      return out;
    }

    // ------------------------------------------------------------ one of them

    async _askSuccessor(shown, old, entry) {
      const t = this.t;
      const back = () => this._askOlds(shown, entry);
      let items;
      const waiting = this._oldWaiting(t("stat_move"), back);
      try {
        items = (await this._ws("rescue_successors", { scan: shown.id, statistic_id: old.statistic_id })).items;
      } catch (err) {
        this._oldFailed(waiting, err);
        return;
      }
      if (this._dialog !== waiting) return;
      if (!items.length) {
        this._state.ask({
          title: t("stat_move"),
          body: html`<p style="overflow-wrap:anywhere"><b>${old.statistic_id}</b></p>${note("mdi:magnify", t("rescue_old_nofit", { unit: old.unit || "–" }), "")}
            <p class="muted">${t("rescue_old_new")}</p>`,
          info: true,
          close: t("rescue_back_step"),
          back,
        });
        return;
      }
      let pick = old.target || "";
      let query = "";
      const option = (id, name) => html`<label><input type="radio" name="rescue-successor" .checked=${live(pick === id)}
          @change=${() => { pick = id; this._rescueRedraw(); }} /><span>${name}${id ? html`<span class="muted small">${id}</span>` : nothing}</span></label>`;
      this._state.ask({
        title: t("stat_move"),
        body: () => {
          const found = items.filter((i) => has(`${i.name} ${i.entity_id}`, query));
          const rest = found.length - LISTED;
          return html`<p style="overflow-wrap:anywhere"><b>${old.statistic_id}</b></p>
            <p class="muted">${t(old.meter ? "rescue_old_pick_meter" : "rescue_old_pick")}</p>
            ${items.length > MANY ? this._oldSearch(query, (v) => { query = v; this._rescueRedraw(); }) : nothing}
            <fieldset class="move-pick rescue-pick"><legend class="sr-only">${t("stat_move")}</legend>
              ${query ? nothing : option("", t("rescue_old_none"))}
              ${found.slice(0, LISTED).map((i) => option(i.entity_id, i.name))}</fieldset>
            <div role="status">${found.length ? nothing : t("influx_none_found")}${rest > 0 ? html`<p class="muted small">${t("rescue_old_rest", { n: number(rest, this.lang) })}</p>` : nothing}</div>
            ${note("mdi:clock-outline", t("rescue_old_new"))}`;
        },
        cancel: t("rescue_back_step"),
        back,
        confirm: t("rescue_old_take"),
        action: () => {
          if (pick === (old.target || "")) {
            back();
            return;
          }
          const { [old.statistic_id]: _before, ...pairs } = this._pairs(shown);
          if (pick) pairs[old.statistic_id] = pick;
          this._assignOlds(shown, pairs, (now) => this._askOlds(now, entry));
        },
      });
    }

    _oldWaiting(title, back) {
      const waiting = {
        title,
        body: html`<p class="rescue-line" role="status"><span class="spinner"></span><span>${this.t("move_checking")}</span></p>`,
        info: true,
        close: this.t(back ? "rescue_back_step" : "window_close"),
        back,
      };
      this._state.ask(waiting);
      return waiting;
    }

    _oldFailed(waiting, err) {
      if (this._dialog === waiting) this._state.close();
      this._showToast(this._errorText(err));
    }

    /** What comes back with these successors; nothing is written. */
    async _assignOlds(shown, pairs, then) {
      const waiting = this._oldWaiting(this.t("rescue_olds"));
      try {
        const now = await this._ws("rescue_assign", { scan: shown.id, successors: pairs });
        // closed meanwhile: the button in the section shows it
        if (this._dialog === waiting) then(now);
      } catch (err) {
        this._oldFailed(waiting, err);
      }
    }
  };
