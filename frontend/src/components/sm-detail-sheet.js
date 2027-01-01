// The detail sheet of one entity: what to do first, then how long it stays, who
// uses it and what it writes; attributes, time of day, raw rows and the lean
// template open with a click.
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
import { tierDays } from "../database-section.js";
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
    influx: { attribute: false },
    influxList: { attribute: false },
    grafana: { attribute: false },
    archive: { attribute: false },
    tpl: { attribute: false },
    keepEdit: { attribute: false },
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

  _hours(d) {
    const t = this.t;
    const hourly = d.hourly || [];
    if (!hourly.reduce((a, v) => a + v, 0)) return nothing;
    const max = Math.max(...hourly, 1);
    const label = (h) => hourClock(h, this.lang);
    const busiest = d.busiest_hour;
    const summary = busiest != null
      ? t("detail_busiest", { from: label(busiest), to: label((busiest + 1) % 24), share: percent(d.busiest_share, this.lang) })
      : t(d.busiest_none === "few_rows" ? "detail_busiest_few" : "detail_busiest_none");
    const value = busiest != null ? `${label(busiest)} – ${label((busiest + 1) % 24)}` : d.busiest_none === "few_rows" ? "" : t("ds_hours_even");
    return this._more({ icon: "mdi:clock-outline", title: t("ds_hours"), value }, html`
      <p class="muted small">${t("detail_hours", { n: d.days })}</p>
      <div class="spark hours" role="img" aria-label=${`${t("detail_hours", { n: d.days })}. ${summary}`}>
        ${hourly.map((v, h) => html`<div title=${`${label(h)}: ${number(v, this.lang)}`}
          style="height:${Math.max((v / max) * 100, v ? 3 : 0)}%" class=${h === busiest ? "today" : ""}></div>`)}
      </div>
      <div class="hours-axis muted small" aria-hidden="true"><span>00</span><span>06</span><span>12</span><span>18</span><span>24</span></div>
      <p class="small">${summary}</p>`);
  }

  /** A line under "look closer": what it is and its short answer; a click shows the rest. */
  _more({ icon, title, sub = "", value = "", cls = "", open = false, toggle = null }, body) {
    return html`<details class="ds-more ${cls}" ?open=${open} @toggle=${toggle || (() => {})}>
      <summary><ha-icon icon=${icon}></ha-icon>
        <span class="txt"><span>${title}</span>${sub ? html`<span class="muted small">${sub}</span>` : nothing}</span>
        ${value ? html`<span class="small val">${value}</span>` : nothing}<span class="go" aria-hidden="true">›</span></summary>
      <div class="ds-body">${body}</div>
    </details>`;
  }

  /** What to do with this entity: a planned change, a recommendation, or nothing. */
  _top(d, row) {
    const t = this.t;
    const host = this.host;
    // deleted in Home Assistant: how long it is kept is no question any more
    if (row?.orphan)
      return html`<section class="ds-top advise"><h3 tabindex="-1"><ha-icon icon="mdi:ghost-outline"></ha-icon><span>${t("ds_orphan")}</span></h3>
        <p>${t("ds_orphan_text")}</p>
        <button class="btn primary" ?disabled=${!!host._working || host._dbDamaged()}
          @click=${() => { host._detail = undefined; host._previewAndClean(["orphans"], { entity_ids: [d.entity_id] }); }}>${t("ds_orphan_go")}</button></section>`;
    if (!row || !d.analysis_at) return nothing;
    const advice = d.advice || {};
    const now = host._tierShort(row);
    const tier = (v) => (v === "default" ? host._tierLabel(row.group && !row.group.protected ? row.group.tier : v) : host._tierLabel(v));
    const box = (kind, icon, title, body) => html`<section class="ds-top ${kind}">
      <h3 tabindex="-1"><ha-icon icon=${icon}></ha-icon><span>${title}</span></h3>${body}</section>`;
    // the button just pressed is gone with its box: the focus goes to what the box says now
    const then = async () => {
      await host.updateComplete;
      await this.updateComplete;
      this.renderRoot.querySelector(".ds-top h3")?.focus();
    };
    // the saving belongs to the recommended time only
    const sizes = (v) => {
      const size = d.info?.est_bytes || 0;
      if (v !== advice.action || !advice.saving || !size) return nothing;
      const after = Math.max(size - advice.saving, 0);
      return html`<div class="ds-sizes" role="img" aria-label=${t("ds_size_label", { now: bytes(size, this.lang), after: bytes(after, this.lang) })}>
        <span>${now}</span><i style="width:100%"></i><span class="num">${bytes(size, this.lang)}</span>
        <span>${tier(v)}</span><i class="after" style="width:${Math.max((after / size) * 100, 2)}%"></i><span class="num">${bytes(after, this.lang)}</span></div>`;
    };
    const planned = host._draft?.get(d.entity_id);
    if (planned)
      return box("planned draft-note", "mdi:pencil-outline", t("ds_planned", { tier: tier(planned.value), now }), html`
        <p>${t("ds_planned_hint")}</p>${sizes(planned.value)}
        ${host._draft.size > 1 ? html`<p class="small">${t("ds_planned_all", { n: host._draft.size })}</p>` : nothing}
        <div class="row"><button class="btn primary" ?disabled=${!!host._working} @click=${() => host._applyDraft()}>${t("apply")} …</button>
          <button class="btn" ?disabled=${!!host._working} @click=${() => { host._setValue([row], host._original(row)); then(); }}>${t("ds_unplan")}</button></div>`);
    if (advice.action && advice.action !== host._original(row) && !row.excluded_by_yaml)
      return box(advice.conflict ? "conflict" : "advise", advice.conflict ? "mdi:alert-outline" : "mdi:lightbulb-on-outline", t("ds_rec", { tier: tier(advice.action), now }), html`
        <p>${host._reasonText(advice, row)}</p>${sizes(advice.action)}
        <button class="btn primary" @click=${() => { host._accept([d.entity_id]); then(); }}>${t("ds_plan", { tier: tier(advice.action) })}</button>
        <p class="small muted">${t("ds_plan_hint")}</p>`);
    const floor = host._whyLines(row).filter((l) => l.kind === "floor");
    return box("good", "mdi:check-circle-outline", t("ds_good"),
      floor.length ? floor.map((l) => html`<p>${l.text}</p>`) : html`<p>${t("ds_good_text")}</p>`);
  }

  /** How long it stays: the choice, what it means, and why it is so. */
  _keep(d, row) {
    const t = this.t;
    const host = this.host;
    const value = this.value;
    const planned = host._draft?.has(d.entity_id);
    const recommends = d.advice?.action && d.advice.action !== (row && host._original(row));
    // the box above says what is recommended or planned; without either it names the lower limit
    const why = !row ? [] : planned ? host._whyLines(row).filter((l) => l.kind === "draft") : host._whyLines(row).filter((l) => !l.strong && l.kind !== "suggestion" && (l.kind !== "floor" || recommends || !d.analysis_at));
    return html`<section class="ds-box">
      <h3 id="detail-retention" tabindex="-1">${t("ds_keep")}</h3>
      ${row && !row.excluded_by_yaml ? host._keepEditor("sheet", host._entityTarget(row)) : nothing}
      <p class="small">${host._isLonger(value)
        ? `${t("impact_longer", { tier: host._tierLabel(value), days: d.keep_days })}${(row?.stat_rows || 0) > 0 && this.limits && !this.limits.active ? ` ${t("impact_longer_stats")}` : ""}`
        : t(`impact_${tierDays(value) ? (value === "1" ? "1" : "30") : value}`, { days: tierDays(value) ?? d.keep_days })}</p>
      ${why.map((l) => html`<p class="muted small">${l.text}</p>`)}
      ${host._keepLonger().unavailable
        ? html`<p class="muted small">${t(`err_keep_longer_${host._keepLonger().unavailable}`)}</p>`
        : !host._handStepFor(tierDays(value) || 0) ? nothing
        : planned ? html`<p class="small hand-next">${t("hand_first")}</p>`
        : host._renderHandStep(host._handStepFor(tierDays(value)))}
      ${this.limits && ((row?.stat_rows || 0) > 0 || (this.limits.forever || []).includes(d.entity_id))
        ? html`<label class="small stats-forever"><input type="checkbox" .checked=${live((this.limits.forever || []).includes(d.entity_id))}
              ?disabled=${!!host._working} @change=${(e) => host._setStatisticForever(d.entity_id, e.target.checked)} />
            ${t("stats_forever")}</label>
            <p class="muted small">${t("stats_forever_hint")}</p>`
        : nothing}
    </section>`;
  }

  /** Everything about InfluxDB in one place: sent or not, archived or not, how long it is kept there. */
  _influxBox(d) {
    const { host } = this;
    const parts = [host._influxSwitchOf(d.entity_id), host._refusedOf(d.entity_id), host._archiveOf(d.entity_id), host._influxKeepOf(d.entity_id), host._grafanaOf(d.entity_id)];
    return parts.every((part) => part === nothing) ? nothing : html`<section class="ds-box"><h3>InfluxDB</h3>${parts}</section>`;
  }

  /** Everything that names the entity, one line each; what cannot be seen is said too. */
  _uses(d) {
    const t = this.t;
    const u = d.usage || {};
    const names = (ids) => (ids || []).map((id) => this.hass.states[id]?.attributes?.friendly_name || id);
    const autos = names(u.automations);
    const scripts = names(u.scripts);
    const cards = this.host._otherCards(u);
    const out = [];
    const add = (icon, text, cls = "") => out.push({ icon, text, cls });
    if (autos.length) add("mdi:robot-outline", `${t("detail_automations")}: ${autos.join(", ")}`);
    if (scripts.length) add("mdi:script-text-outline", `${t("detail_scripts")}: ${scripts.join(", ")}`);
    for (const h of u.helpers || [])
      add("mdi:tools", html`${t("detail_helper", { title: h.title, domain: h.domain })}
        ${["statistics", "history_stats", "filter"].includes(h.domain) ? html`<span class="tag ok">${t("protected_history_reader")}</span>` : nothing}`);
    for (const x of u.dashboards || []) add("mdi:view-dashboard-outline", t("detail_dashboard", { title: x.dashboard, card: x.card, days: x.days }));
    if (u.energy) add("mdi:lightning-bolt-outline", t("note_energy"));
    if ((u.statistics_cards || []).length) add("mdi:chart-line", t("detail_statistics_cards", { titles: u.statistics_cards.join(", ") }));
    if ((u.yaml || []).length) add("mdi:file-code-outline", `${t("detail_yaml")}: ${u.yaml.map((y) => `${y.file}:${y.line}`).join(", ")}`);
    for (const o of u.outside || []) add("mdi:application-outline", outsideText(t, o));
    if (cards.length) add("mdi:view-dashboard-outline", t("detail_dashboard_cards", { titles: cards.join(", ") }));
    const used = out.length;
    if (!used) add("mdi:link-variant-off", t("detail_unused"));
    if ((u.dynamic || []).length) add("mdi:help-circle-outline", t("detail_dynamic", { files: u.dynamic.join(", ") }), "muted");
    if ((u.inactive || []).length) add("mdi:sleep", t("detail_inactive", { names: u.inactive.map((i) => this._inactiveName(i)).join(", ") }), "muted");
    if ((u.unseen || []).length) add("mdi:eye-off-outline", t("detail_unseen", { names: u.unseen.join(", ") }), "muted");
    return html`<section class="ds-box">
      <h3>${t("ds_uses")}</h3>
      <ul class="usage">${out.map((x) => html`<li class=${x.cls}><ha-icon icon=${x.icon}></ha-icon><span>${x.text}</span></li>`)}</ul>
      <details class="small muted"><summary>${t("ds_uses_about")}</summary>${t("detail_usage_limits")}</details>
    </section>`;
  }

  _writes(d) {
    const t = this.t;
    const info = d.info || {};
    const max = Math.max(...d.daily, 1);
    const daily = t("detail_daily", { n: d.days });
    return html`<section class="ds-box">
      <h3>${t("ds_writes")}</h3>
      <div class="kpis">
        <div class="kpi"><div class="v">${bytes(info.est_bytes, this.lang)}</div><div class="l">${t("col_size")}</div></div>
        <div class="kpi"><div class="v">${number(info.rows, this.lang)}</div><div class="l">${t("col_rows")}</div></div>
        <div class="kpi"><div class="v">${rate(info.rows_24h, t, this.lang)}</div><div class="l">${t("detail_rate")}</div></div>
      </div>
      <p class="muted small">${daily}</p>
      <div class="spark" role="img" aria-label=${`${daily}: ${d.daily.map((v) => number(v, this.lang)).join(", ")}`}>
        ${d.daily.map((v, i) => html`<div title=${`${number(v, this.lang)}`} style="height:${Math.max((v / max) * 100, v ? 3 : 0)}%"
          class=${i === d.daily.length - 1 ? "today" : ""}></div>`)}
      </div>
      <div class="hours-axis muted small" aria-hidden="true"><span>${t("ds_days_ago", { n: d.days })}</span><span>${t("outlook_now")}</span></div>
      <p class="muted small source-line">${d.analysis_at
        ? t("detail_from_analysis", { when: relativeTime(d.analysis_at, t, this.lang) })
        : t("detail_no_analysis")}</p>
    </section>`;
  }

  _drivers(d) {
    const t = this.t;
    const list = d.drivers || [];
    if (!list.length && !d.sample_rows) return nothing;
    return this._more({ icon: "mdi:flash-outline", title: t("detail_drivers"), value: list.filter((a) => a.driver).map((a) => a.name).slice(0, 2).join(", ") }, html`
      ${d.sample_rows
        ? html`<p class="small">${t("detail_attr_only", { n: number(d.sample_attr_only, this.lang), total: number(d.sample_rows, this.lang) })}</p>`
        : nothing}
      ${list.map((a) => html`<div class="attr"><code>${a.name}</code>
          ${a.driver ? html`<span class="tag warn">${t("detail_driver")}</span>` : nothing}
          <span class="spacer"></span>
          <span class="muted small">${t("detail_driver_values", { share: percent(a.share, this.lang), rate: percent(a.change_rate, this.lang), bytes: bytes(a.bytes, this.lang) })}</span></div>`)}
      ${list.length ? html`<p class="muted small">${t("detail_drivers_hint")}</p>` : nothing}`);
  }

  _attributes(d) {
    const t = this.t;
    if (!d.attributes.length) return nothing;
    return this._more({ icon: "mdi:code-braces", title: t("detail_attributes"), value: d.attributes[0].name }, html`
      ${d.attributes.map((a) => html`<div class="attr"><code>${a.name}</code><span class="spacer"></span><span class="muted small">${bytes(a.bytes, this.lang)}</span></div>`)}
      <p class="muted small">${t("detail_variants", { n: number(d.attribute_variants, this.lang) })} ${t("detail_attributes_hint")}</p>`);
  }

  _detailBody(d, row) {
    return html`${this._top(d, row)}${row?.orphan ? nothing : html`${this._keep(d, row)}${this._influxBox(d)}`}${this._uses(d)}${this._writes(d)}
      <section class="ds-box">
        <h3>${this.t("ds_more")}</h3>
        ${this._renderTemplate(d, d.advice)}${this._drivers(d)}${this._attributes(d)}${this._hours(d)}${this._renderInspector(d.entity_id)}
      </section>`;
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
    const load = (e) => { if (e.target.open && !r) this._loadRaw(entityId, "states"); };
    return this._more({ icon: "mdi:table", title: t("raw_title"), sub: t("raw_hint"), cls: "inspector", toggle: load }, html`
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
        : nothing}`);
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
    return this._more({ icon: "mdi:content-copy", title: t("tpl_title"), sub: t("ds_tpl_sub"), cls: "lean", open: !!r }, html`
      <p class="small">${t("tpl_hint")}</p>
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
        : nothing}`);
  }

  _renderLeanSetUp(entityId, setUp) {
    const t = this.t;
    return this._more({ icon: "mdi:content-copy", title: t("tpl_title"), sub: t("ds_tpl_on"), cls: "lean", open: true }, html`
      <div class="tpl-out">
        <p class="small">${t("tpl_set_up", { date: dateTime(setUp.created, this.lang), ids: setUp.entity_ids.join(", ") })}</p>
        <p class="small muted">${t("tpl_set_up_hint")}</p>
        <button class="btn" ?disabled=${!!this.busy} @click=${() => this._confirmLeanRemove(entityId, setUp)}>${t("tpl_remove")}</button>
      </div>`);
  }

  _confirmLeanSetup(tpl, r) {
    const t = this.t;
    this.host._state.ask({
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
    });
  }

  _confirmLeanRemove(entityId, setUp) {
    const t = this.t;
    this.host._state.ask({
      title: t("tpl_remove"),
      body: html`<p>${t(setUp.excluded_by_us ? "tpl_remove_confirm" : "tpl_remove_confirm_kept", { ids: setUp.entity_ids.join(", "), id: entityId })}</p>`,
      confirm: t("tpl_remove"),
      danger: true,
      action: () => this.host._leanRemove(entityId),
    });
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
