// The detail sheet of one entity: size, history, usage, attributes, raw rows,
// lean template and retention.
//
// The panel keeps `detail` (the entity_detail answer; Escape and the focus
// handling stay with it) and passes what the sheet shows from its own state:
// the row, the effective tier (the draft), busy and a lean set-up. The raw
// rows and the template being built (`raw`, `tpl`) are kept by the panel
// too (its `_raw`, `_tpl`): they stay when the Database tab is left and the
// sheet is opened again. Choices made here (accept, tier, set-up, removal)
// go through the panel's methods.
import { html, nothing } from "lit";
import { live } from "lit/directives/live.js";
import { bytes, number, percent, relativeTime, dateTime, hourClock } from "../format.js";
import { rate, inactiveName, outsideText } from "../util.js";
import { LONG_DAYS, TIER_DAYS } from "../database-section.js";
import { LightElement } from "./light-element.js";

export class SmDetailSheet extends LightElement {
  static properties = {
    detail: { attribute: false },
    row: { attribute: false },
    value: { attribute: false },
    busy: { attribute: false },
    setUp: { attribute: false },
    hass: { attribute: false },
    raw: { attribute: false },
    limits: { attribute: false },
    tpl: { attribute: false },
  };

  render() {
    const d = this.detail;
    if (!d) return nothing;
    const t = this.t;
    const close = () => this.dispatchEvent(new CustomEvent("close"));
    const row = this.row;
    const body = d.loading
      ? html`<div class="center"><span class="spinner"></span></div>`
      : this._detailBody(d, row);
    return html`<div class="scrim sheet-scrim" @click=${(e) => e.target === e.currentTarget && close()}>
      <div class="sheet" role="dialog" tabindex="-1" aria-modal="true" aria-label=${row?.name || d.entity_id}>
        <div class="sheet-head">
          <div>
            <h2>${row?.name || d.entity_id}</h2>
            <div class="muted small">${d.entity_id}</div>
          </div>
          <button class="icon-btn" aria-label=${t("run_close")} @click=${close}>✕</button>
        </div>
        ${body}
      </div>
    </div>`;
  }

  _inactiveName(i) {
    // a reference from something switched off, which does not count as use
    return inactiveName(this.t, this.hass, i);
  }

  _renderHours(d) {
    const t = this.t;
    const hourly = d.hourly || [];
    const total = hourly.reduce((a, v) => a + v, 0);
    if (!total) return nothing;
    const max = Math.max(...hourly, 1);
    const label = (h) => hourClock(h, this.lang);
    const busiest = d.busiest_hour;
    const summary = busiest != null
      ? t("detail_busiest", { from: label(busiest), to: label((busiest + 1) % 24), share: percent(d.busiest_share, this.lang) })
      : t(d.busiest_none === "few_rows" ? "detail_busiest_few" : "detail_busiest_none");
    return html`<h3>${t("detail_hours", { n: d.days })} <span class="tag live" title=${t("detail_live_hint")}>${t("detail_live")}</span></h3>
      <div class="spark hours" role="img" aria-label=${`${t("detail_hours", { n: d.days })}. ${summary}`}>
        ${hourly.map((v, h) => html`<div title=${`${label(h)}: ${number(v, this.lang)}`}
          style="height:${Math.max((v / max) * 100, v ? 3 : 0)}%" class=${h === busiest ? "today" : ""}></div>`)}
      </div>
      <div class="hours-axis muted small" aria-hidden="true"><span>00</span><span>06</span><span>12</span><span>18</span><span>24</span></div>
      <p class="small" style="margin-top:4px">${summary}</p>`;
  }

  _detailBody(d, row) {
    const t = this.t;
    const info = d.info || {};
    const advice = d.advice;
    const usage = d.usage || {};
    const maxDay = Math.max(...d.daily, 1);
    const value = this.value;
    const autoNames = (usage.automations || []).map((id) => this.hass.states[id]?.attributes?.friendly_name || id);
    const scriptNames = (usage.scripts || []).map((id) => this.hass.states[id]?.attributes?.friendly_name || id);
    return html`
      <div class="kpis">
        <div class="kpi"><div class="v">${bytes(info.est_bytes, this.lang)}</div><div class="l">${t("col_size")}</div></div>
        <div class="kpi"><div class="v">${number(info.rows, this.lang)}</div><div class="l">${t("col_rows")}</div></div>
        <div class="kpi"><div class="v">${rate(info.rows_24h, t, this.lang)}</div><div class="l">${t("detail_rate")}</div></div>
      </div>
      <p class="muted small source-line">${d.analysis_at
        ? t("detail_from_analysis", { when: relativeTime(d.analysis_at, t, this.lang) })
        : t("detail_no_analysis")} ${t("detail_live_hint")}</p>

      <h3>${t("detail_daily", { n: d.days })} <span class="tag live" title=${t("detail_live_hint")}>${t("detail_live")}</span></h3>
      <div class="spark" role="img" aria-label=${t("detail_daily", { n: d.days })}>
        ${d.daily.map((v, i) => html`<div title=${`${number(v, this.lang)}`} style="height:${Math.max((v / maxDay) * 100, v ? 3 : 0)}%"
          class=${i === d.daily.length - 1 ? "today" : ""}></div>`)}
      </div>
      ${this._renderHours(d)}

      ${d.sample_rows
        ? html`<p class="small">${t("detail_attr_only", {
            n: number(d.sample_attr_only, this.lang),
            total: number(d.sample_rows, this.lang),
          })}</p>`
        : nothing}
      ${(d.drivers || []).length
        ? html`<h3>${t("detail_drivers")} <span class="tag live" title=${t("detail_live_hint")}>${t("detail_live")}</span></h3>
            ${d.drivers.map(
              (a) => html`<div class="attr"><code>${a.name}</code>
                ${a.driver ? html`<span class="tag warn">${t("detail_driver")}</span>` : nothing}
                <span class="spacer"></span>
                <span class="muted small">${t("detail_driver_values", {
                  share: percent(a.share, this.lang),
                  rate: percent(a.change_rate, this.lang),
                  bytes: bytes(a.bytes, this.lang),
                })}</span></div>`
            )}
            <p class="muted small">${t("detail_drivers_hint")}</p>`
        : nothing}
      ${d.attributes.length
        ? html`<h3>${t("detail_attributes", { n: number(d.attribute_variants, this.lang) })} <span class="tag live" title=${t("detail_live_hint")}>${t("detail_live")}</span></h3>
            ${d.attributes.map(
              (a) => html`<div class="attr"><code>${a.name}</code><span class="spacer"></span><span class="muted small">${bytes(a.bytes, this.lang)}</span></div>`
            )}
            <p class="muted small">${t("detail_attributes_hint")}</p>`
        : nothing}

      <h3>${t("detail_usage")}</h3>
      <ul class="usage">
        ${autoNames.length ? html`<li>${t("detail_automations")}: ${autoNames.join(", ")}</li>` : nothing}
        ${scriptNames.length ? html`<li>${t("detail_scripts")}: ${scriptNames.join(", ")}</li>` : nothing}
        ${(usage.helpers || []).map((h) => html`<li>${t("detail_helper", { title: h.title, domain: h.domain })}
          ${["statistics", "history_stats", "filter"].includes(h.domain) ? html`<span class="tag ok">${t("protected_history_reader")}</span>` : nothing}</li>`)}
        ${(usage.dashboards || []).map((db) => html`<li>${t("detail_dashboard", { title: db.dashboard, card: db.card, days: db.days })}</li>`)}
        ${usage.energy ? html`<li>${t("note_energy")}</li>` : nothing}
        ${(usage.statistics_cards || []).length
          ? html`<li>${t("detail_statistics_cards", { titles: usage.statistics_cards.join(", ") })}</li>`
          : nothing}
        ${(usage.yaml || []).length
          ? html`<li>${t("detail_yaml")}: ${usage.yaml.map((y) => `${y.file}:${y.line}`).join(", ")}</li>`
          : nothing}
        ${(usage.outside || []).map((o) => html`<li>${outsideText(t, o)}</li>`)}
        ${this.host._otherCards(usage).length
          ? html`<li>${t("detail_dashboard_cards", { titles: this.host._otherCards(usage).join(", ") })}</li>`
          : nothing}
        ${(usage.dynamic || []).length
          ? html`<li class="muted">${t("detail_dynamic", { files: usage.dynamic.join(", ") })}</li>`
          : nothing}
        ${(usage.inactive || []).length
          ? html`<li class="muted">${t("detail_inactive", { names: usage.inactive.map((i) => this._inactiveName(i)).join(", ") })}</li>`
          : nothing}
        ${!autoNames.length && !scriptNames.length && !(usage.helpers || []).length && !(usage.dashboards || []).length && !usage.energy
          && !(usage.statistics_cards || []).length && !(usage.yaml || []).length && !(usage.dashboard_cards || []).length && !(usage.outside || []).length
          ? html`<li class="muted">${t("detail_unused")}</li>`
          : nothing}
        ${(usage.unseen || []).length
          ? html`<li class="muted">${t("detail_unseen", { names: usage.unseen.join(", ") })}</li>`
          : nothing}
      </ul>
      <p class="muted small">${t("detail_usage_limits")}</p>

      ${advice?.action
        ? html`<div class="banner ${advice.conflict ? "" : "info"}" style="margin:12px 0">
            <div class="txt"><b>${t("suggested", { tier: this.host._tierLabel(advice.action) })}</b><br />${this.host._reasonText(advice, row)}
              ${advice.saving ? html`<br /><span class="muted small">${t("detail_saving", { bytes: bytes(advice.saving, this.lang) })}</span>` : nothing}</div>
            <button class="btn primary" @click=${() => this.host._accept([d.entity_id])}>${t("inbox_accept")}</button>
          </div>`
        : nothing}

      ${this._renderTemplate(d, advice)}

      <h3 id="detail-retention">${t("col_retention")} <span class="muted small">· ${row?.name || d.entity_id}</span></h3>
      ${row ? this.host._tierSelect(row, (v) => this.host._setValue([row], v)) : nothing}
      ${this.host._draft?.has(d.entity_id)
        ? html`<div class="draft-note"><b>${t("draft_open")}</b>
            <button class="btn primary" ?disabled=${!!this.host._working} @click=${() => this.host._applyDraft()}>${t("apply")}</button></div>`
        : nothing}
      <p class="small">${this.host._isLonger(value)
        ? `${t("impact_longer", { tier: this.host._tierLabel(value), days: d.keep_days })}${(row?.stat_rows || 0) > 0 && this.limits && !this.limits.active ? ` ${t("impact_longer_stats")}` : ""}`
        : t(`impact_${value in LONG_DAYS ? "30" : value}`, { days: LONG_DAYS[value] ?? TIER_DAYS[value] ?? d.keep_days })}</p>
      ${this.host._keepLonger().unavailable
        ? html`<p class="muted small">${t(`err_keep_longer_${this.host._keepLonger().unavailable}`)}</p>`
        : !this.host._handStepFor(LONG_DAYS[value] || 0) ? nothing
        : this.host._draft?.has(d.entity_id) ? html`<p class="small hand-next">${t("hand_first")}</p>`
        : this.host._renderHandStep(this.host._handStepFor(LONG_DAYS[value]))}
      ${this.limits && ((row?.stat_rows || 0) > 0 || (this.limits.forever || []).includes(d.entity_id))
        ? html`<label class="small stats-forever"><input type="checkbox" .checked=${live((this.limits.forever || []).includes(d.entity_id))}
              ?disabled=${!!this.host._working} @change=${(e) => this.host._setStatisticForever(d.entity_id, e.target.checked)} />
            ${t("stats_forever")}</label>
            <p class="muted small" style="margin-top:0">${t("stats_forever_hint")}</p>`
        : nothing}
      ${this._renderInspector(d.entity_id)}
    `;
  }

  async _loadRaw(entityId, kind, more = false) {
    const prev = this.raw?.entity_id === entityId && this.raw.kind === kind ? this.raw : null;
    this.host._raw = { entity_id: entityId, kind, rows: more && prev ? prev.rows : [], next: null, loading: true };
    try {
      const res = await this.host._ws("raw_rows", {
        entity_id: entityId,
        kind,
        ...(more && prev?.next ? { before: prev.next } : {}),
        limit: 50,
      });
      this.host._raw = { entity_id: entityId, kind, rows: [...(more && prev ? prev.rows : []), ...res.rows], next: res.next, loading: false };
    } catch (err) {
      this.host._raw = undefined;
      this.host._showToast(this.host._errorText(err));
    }
  }

  _renderInspector(entityId) {
    const t = this.t;
    const r = this.raw?.entity_id === entityId ? this.raw : null;
    const hasStats = (this.host._rowById(entityId)?.stat_rows || 0) > 0;
    const kinds = hasStats ? ["states", "statistics", "statistics_short_term"] : ["states"];
    const val = (v) => (v == null ? "–" : typeof v === "number" ? number(Math.round(v * 1000) / 1000, this.lang) : v);
    return html`<details class="inspector" @toggle=${(e) => { if (e.target.open && !r) this._loadRaw(entityId, "states"); }}>
      <summary><h3>${t("raw_title")}</h3></summary>
      <p class="muted small" style="margin-top:0">${t("raw_hint")}</p>
      ${kinds.length > 1
        ? html`<div class="segmented" role="tablist">${kinds.map(
            (k) => html`<button role="tab" aria-selected=${r?.kind === k ? "true" : "false"}
              @click=${() => this._loadRaw(entityId, k)}>${t(`raw_${k}`)}</button>`
          )}</div>`
        : nothing}
      ${r
        ? html`${r.rows.length === 0 && !r.loading ? html`<p class="muted small">${t("raw_empty")}</p>` : nothing}
            ${r.kind === "states"
              ? html`<div class="raw-list">${r.rows.map(
                  (x) => html`<div class="raw-row">
                    <span class="muted small">${dateTime(x.ts, this.lang, true)}</span>
                    <b>${x.state ?? "–"}</b>
                    ${x.attributes
                      ? html`<details><summary class="small muted">${t("raw_attributes", { bytes: bytes(x.attributes.length, this.lang) })}</summary><pre>${this._prettyJson(x.attributes)}</pre></details>`
                      : nothing}
                  </div>`
                )}</div>`
              : html`<div class="table-scroll"><table class="raw-table"><thead><tr><th>${t("raw_start")}</th><th class="num">${t("raw_mean")}</th><th class="num">${t("raw_min")}</th><th class="num">${t("raw_max")}</th><th class="num">${t("raw_state")}</th><th class="num">${t("raw_sum")}</th></tr></thead>
                  <tbody>${r.rows.map((x) => html`<tr><td>${dateTime(x.ts, this.lang)}</td><td class="num">${val(x.mean)}</td><td class="num">${val(x.min)}</td><td class="num">${val(x.max)}</td><td class="num">${val(x.state)}</td><td class="num">${val(x.sum)}</td></tr>`)}</tbody></table></div>`}
            ${r.loading ? html`<div class="center"><span class="spinner"></span></div>` : nothing}
            ${r.next && !r.loading ? html`<button class="btn" @click=${() => this._loadRaw(entityId, r.kind, true)}>${t("raw_more")}</button>` : nothing}`
        : nothing}
    </details>`;
  }

  _prettyJson(text) {
    try {
      return JSON.stringify(JSON.parse(text), null, 2);
    } catch (err) {
      return text;
    }
  }

  _templateFits(d, advice) {
    if (["attributes", "attribute_updates"].includes(advice?.reason)) return true;
    if ((d.drivers || []).some((a) => a.driver)) return true;
    return d.sample_rows >= 20 && d.sample_attr_only / d.sample_rows >= 0.5;
  }

  _renderTemplate(d, advice) {
    const t = this.t;
    const setUp = this.setUp;
    if (setUp) return this._renderLeanSetUp(d.entity_id, setUp);
    if (!this._templateFits(d, advice)) return nothing;
    const state = this.hass.states[d.entity_id];
    if (!state) return nothing;
    const tpl = this.tpl?.entity_id === d.entity_id ? this.tpl : { entity_id: d.entity_id, attrs: new Set() };
    const names = Object.keys(state.attributes).filter(
      (n) => !["friendly_name", "unit_of_measurement", "device_class", "state_class", "icon", "entity_picture", "attribution", "supported_features"].includes(n)
    );
    const toggle = (name, on) => {
      const attrs = new Set(tpl.attrs);
      if (on) attrs.add(name);
      else attrs.delete(name);
      this.host._tpl = { ...tpl, attrs, result: undefined };
    };
    const r = tpl.result;
    return html`<h3>${t("tpl_title")}</h3>
      <p class="small" style="margin-top:0">${t("tpl_hint")}</p>
      ${names.length
        ? html`<details class="tpl-attrs"><summary class="small">${t("tpl_attrs", { n: tpl.attrs.size })}</summary>
            ${names.slice(0, 40).map((n) => html`<label class="check-line small"><input type="checkbox"
              .checked=${live(tpl.attrs.has(n))} ?disabled=${!tpl.attrs.has(n) && tpl.attrs.size >= 10}
              @change=${(e) => toggle(n, e.target.checked)} /><code>${n}</code></label>`)}
          </details>`
        : nothing}
      <button class="btn" ?disabled=${tpl.loading} @click=${() => this._buildTemplate(tpl)}>${t("tpl_build")}</button>
      ${r
        ? html`<div class="tpl-out">
            <pre>${r.yaml}</pre>
            <button class="btn" @click=${() => this.host._copy(r.yaml)}>${t("tpl_copy")}</button>
            <ol class="small tpl-steps">
              <li>${t(r.packages ? "tpl_step_add_packages" : "tpl_step_add")}</li>
              <li>${t("tpl_step_reload")}</li>
              <li>${t("tpl_step_new", { ids: r.entity_ids.join(", ") })}</li>
              ${r.switch.length
                ? html`<li>${t("tpl_step_switch")}<ul>${r.switch.map((s) => html`<li>${this.host._switchText(s)}</li>`)}</ul></li>`
                : nothing}
              <li>${t("tpl_step_drop")}</li>
            </ol>
            ${r.taken.length ? html`<p class="small warn-text">${t("tpl_taken", { ids: r.taken.join(", ") })}</p>` : nothing}
            ${r.packages
              ? html`<div class="tpl-direct">
                  <p class="small">${t("tpl_direct_hint")}</p>
                  <button class="btn primary" ?disabled=${!!this.busy} @click=${() => this._confirmLeanSetup(tpl, r)}>${t("tpl_direct")}</button>
                </div>`
              : html`<p class="small muted">${t("tpl_direct_no_packages")}</p>`}
          </div>`
        : nothing}`;
  }

  _renderLeanSetUp(entityId, setUp) {
    const t = this.t;
    return html`<h3>${t("tpl_title")}</h3>
      <div class="tpl-out">
        <p class="small" style="margin-top:0">${t("tpl_set_up", { date: dateTime(setUp.created, this.lang), ids: setUp.entity_ids.join(", ") })}</p>
        <p class="small muted">${t("tpl_set_up_hint")}</p>
        <button class="btn" ?disabled=${!!this.busy} @click=${() => this._confirmLeanRemove(entityId, setUp)}>${t("tpl_remove")}</button>
      </div>`;
  }

  _confirmLeanSetup(tpl, r) {
    const t = this.t;
    this.host._dialog = {
      title: t("tpl_direct"),
      body: html`<p>${t("tpl_direct_confirm")}</p>
        <ul>
          <li>${t("tpl_direct_new", { ids: r.entity_ids.join(", ") })}</li>
          <li>${t("tpl_direct_original", { id: tpl.entity_id })}</li>
          <li>${t("tpl_direct_keep")}</li>
          ${r.switch.length ? html`<li>${t("tpl_step_switch")}<ul>${r.switch.map((x) => html`<li>${this.host._switchText(x)}</li>`)}</ul></li>` : nothing}
        </ul>
        <details><summary class="small">${t("tpl_direct_yaml")}</summary><pre class="small">${r.yaml}</pre></details>`,
      confirm: t("tpl_direct"),
      action: () => this.host._leanSetup(tpl),
    };
  }

  _confirmLeanRemove(entityId, setUp) {
    const t = this.t;
    this.host._dialog = {
      title: t("tpl_remove"),
      body: html`<p>${t(setUp.excluded_by_us ? "tpl_remove_confirm" : "tpl_remove_confirm_kept", { ids: setUp.entity_ids.join(", "), id: entityId })}</p>`,
      confirm: t("tpl_remove"),
      danger: true,
      action: () => this.host._leanRemove(entityId),
    };
  }

  async _buildTemplate(tpl) {
    this.host._tpl = { ...tpl, loading: true };
    try {
      const result = await this.host._ws("attribute_template", { entity_id: tpl.entity_id, attributes: [...tpl.attrs], language: this.hass.language });
      this.host._tpl = { ...tpl, loading: false, result };
    } catch (err) {
      this.host._tpl = { ...tpl, loading: false };
      this.host._showToast(this.host._errorText(err));
    }
  }
}

if (!customElements.get("sm-detail-sheet")) customElements.define("sm-detail-sheet", SmDetailSheet);
