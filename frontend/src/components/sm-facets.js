// Filters of the full entity list: integration, device, use, definition, age,
// retention and status.
//
// The values (`facets`) stay with the list in the panel: the list filters by
// them and other places open the list with a filter set (the treemap, the
// jump bar). So does `open`: the filters stay unfolded when the list view is
// left and opened again. The component sends `facets-change` (detail: the new
// values), `open-change` (detail: unfolded or not) and `select-matching`.
import { html, nothing } from "lit";
import { number } from "../format.js";
import { LONG_DAYS, TIER_ORDER, tierDays } from "../database-section.js";
import { LightElement } from "./light-element.js";

// what the status filter offers; statusIs() in database-section.js says which rows
export const STATUSES = ["active", "unavailable", "disabled", "orphan", "not_recorded"];

export class SmFacets extends LightElement {
  static properties = {
    // every row of the list, and the rows the filters (and the search) leave
    rows: { attribute: false },
    matches: { attribute: false },
    facets: { attribute: false },
    selected: { attribute: false },
    open: { attribute: false },
  };

  _set(facets) {
    this.dispatchEvent(new CustomEvent("facets-change", { detail: facets }));
  }

  render() {
    const t = this.t;
    const all = this.rows || [];
    const rows = /** @type {any} */ (this.matches || []);
    const selected = this.selected || new Set();
    const f = this.facets || {};
    const set = (key, value) => this._set({ ...f, [key]: value });
    const keyOf = (r) => r.integration || r.domain;
    const integrations = [...new Set(all.map(keyOf))].sort();
    const devices = [...new Set(all.filter((r) => !f.integration || keyOf(r) === f.integration).map((r) => r.device).filter(Boolean))].sort((x, y) => x.localeCompare(y, this.lang));
    // kinds of sensor whose rule recommends something (Settings links here)
    const kinds = [...new Set(all.map((r) => r.advice?.kind).filter(Boolean))].sort();
    // the usual times, and the numbers of days somebody typed
    const usual = [...TIER_ORDER.slice(0, 1), ...Object.keys(LONG_DAYS), ...TIER_ORDER.slice(1)];
    const times = [...usual, ...[...new Set(all.map((r) => r.tier))].filter((v) => tierDays(v) && !usual.includes(v)).sort((a, b) => a - b)];
    const active = Object.values(f).filter(Boolean).length;
    const open = this.open || active > 0;
    const sel = (key, label, options) => html`<select aria-label=${label} @change=${(e) => set(key, e.target.value)}>
        <option value="" ?selected=${!f[key]}>${label}</option>
        ${options.map(([v, l]) => html`<option value=${v} ?selected=${f[key] === v}>${l}</option>`)}
      </select>`;
    return html`
      ${open
        ? html`<div class="filters facets">
            ${sel("integration", t("facet_integration"), integrations.map((i) => [i, this.host._integrationName(i)]))}
            ${sel("device", t("facet_device"), devices.map((d) => [d, d]))}
            ${sel("used", t("facet_used"), ["yes", "no", "dynamic", "disabled"].map((v) => [v, t(`facet_used_${v}`)]))}
            ${sel("defined", t("facet_defined"), ["ui", "yaml", "yaml_no_id", "gone"].map((v) => [v, t(`facet_defined_${v}`)]))}
            ${sel("age", t("facet_age"), [["7", t("facet_age_7")], ["30", t("facet_age_30")], ["180", t("facet_age_180")]])}
            ${sel("retention", t("facet_retention"), times.map((v) => [v, this.host._tierLabel(v)]))}
            ${sel("status", t("facet_status"), STATUSES.map((v) => [v, t(`facet_status_${v}`)]))}
            ${kinds.length ? sel("kind", t("facet_kind"), kinds.map((k) => [k, t(`kind_${k}`)])) : nothing}
          </div>`
        : nothing}
      <div class="facet-bar small">
        <span class="muted">${t("facet_matches", { n: number(rows.length, this.lang) })}</span>
        ${rows.length && !rows.every((r) => selected.has(r.entity_id))
          ? html`<button class="linklike" @click=${() => this.dispatchEvent(new CustomEvent("select-matching"))}>${t("select_matching", { n: number(rows.length, this.lang) })}</button>`
          : nothing}
        <span class="spacer"></span>
        ${active
          ? html`<button class="linklike" @click=${() => this._set({})}>${t("facet_clear", { n: active })}</button>`
          : html`<button class="linklike" aria-expanded=${open ? "true" : "false"} @click=${() => this.dispatchEvent(new CustomEvent("open-change", { detail: !open }))}>${t(open ? "facet_less" : "facet_more")}</button>`}
      </div>`;
  }
}

if (!customElements.get("sm-facets")) customElements.define("sm-facets", SmFacets);
