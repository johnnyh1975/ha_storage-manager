// The Rules page: what applies for good. Suggestions, the standard, every
// exception that acts (also from YAML), why an entity keeps what it keeps,
// and the kinds of sensor and the include list folded below.
import { html, nothing } from "lit";
import { TYPED_FROM, bytes, number } from "./format.js";

const SHOWN = 12; // exceptions shown before "show all"

export const RulesSection = (Base) =>
  class extends Base {
    _renderRulesTab() {
      const t = this.t;
      const ent = this._entities;
      return html`
        <div class="page-head">
          <h1 class="page-title">${t("tab_rules")}</h1>
          <p class="muted">${t("rules_intro")}</p>
        </div>
        ${this._renderNotTakenOver()}
        ${this._keepLonger().step
          ? html`<div class="banner"><ha-icon icon="mdi:file-edit-outline"></ha-icon>
              <div class="txt">${this._renderHandStep(this._keepLonger().step)}</div>
              ${this._keepLonger().step.do === "restart"
                ? html`<button class="btn primary" @click=${this._confirmRestart}>${t("restart")}</button>` : nothing}</div>`
          : nothing}
        ${this._renderLadder(ent)}
        ${!ent
          ? html`<div class="card"><div class="center"><span class="spinner"></span></div></div>`
          : !ent.analysis_at
          ? html`<div class="card"><p class="muted">${t("analysis_needed")}</p></div>`
          : this._renderInbox(ent)}
        ${ent?.analysis_at ? this._renderWhy(ent) : nothing}
        <section class="card all-settings" aria-labelledby="all-settings-title">
          <h2 id="all-settings-title">${t("set_all")}</h2>
          ${ent ? this._renderExceptions(ent) : nothing}
          ${this._renderSettings(ent)}
          ${ent ? this._renderEventRetention(ent) : nothing}
          ${this._renderStatsRetention()}
          ${this._renderInfluxKeep()}
          ${this._section("kinds", { title: t("kinds_title"), fold: true, icon: "mdi:thermometer", sub: this._kindsMeta(ent) }, () => this._renderKindsBody(ent))}
          ${this._section("include", { title: t("include_title"), fold: true, icon: "mdi:filter-check-outline", sub: t("set_include") }, () => this._renderIncludeBody())}
          ${this._renderSettingsCopy()}
        </section>`;
    }

    /** The package file held settings at the start that the recorder does not run with. */
    _renderNotTakenOver() {
      const { not_taken_over: gone, restart_required: restart } = this._overview?.data?.recorder || {};
      if (!gone) return nothing;
      const t = this.t;
      return html`<div class="banner error not-taken" role="alert"><ha-icon icon="mdi:alert-circle-outline"></ha-icon>
        <div class="txt"><b>${t("taken_title")}</b>
          ${gone.days ? html`<div>${t("taken_days", gone.days)}</div>` : nothing}
          ${gone.entities ? html`<div>${t("taken_entities", { n: gone.entities })}</div>` : nothing}
          <div class="small">${restart ? t("taken_restart") : nothing} ${t("taken_why")}</div></div>
        ${restart ? html`<button class="btn primary" @click=${this._confirmRestart}>${t("restart")}</button>` : nothing}</div>`;
    }

    // ------------------------------------------------------------ the ladder

    /** How long what stays: the standard, the exceptions by tier, events, statistics. */
    _ladderRows(ent) {
      const t = this.t;
      const keep = this._entities?.keep_days ?? this._overview?.data?.database?.keep_days ?? 10;
      const count = { "730": 0, "365": 0, "90": 0, "30": 0, "7": 0, "3": 0, "1": 0, drop: 0, excluded: 0 };
      for (const r of ent?.rows || []) {
        if (r.orphan) continue;
        let tier = this._effective(r);
        if (tier === "default" && r.group && !r.group.protected) tier = r.group.tier;
        if (r.excluded_by_yaml) tier = "excluded";
        if (tier in count) count[tier] += 1;
      }
      const n = (v) => number(v, this.lang);
      const rows = [{ key: "standard", label: t("ladder_standard"), hours: keep * 24, value: this._tierLabel("default"), go: "settings" }];
      for (const [tier, hours] of [["730", 17520], ["365", 8760], ["90", 2160], ["30", 720], ["7", 168], ["3", 72], ["1", 24], ["drop", 1]]) {
        if (count[tier]) rows.push({ key: tier, label: t("ladder_entities", { n: n(count[tier]) }), hours, value: this._tierLabel(tier), go: "exceptions", short: true });
      }
      if (count.excluded) rows.push({ key: "excluded", label: t("ladder_entities", { n: n(count.excluded) }), hours: 0, value: t("tier_excluded"), go: "exceptions", short: true });
      const ev = Object.values(ent?.event_retention || {});
      if (ev.length) rows.push({ key: "events", label: t("ladder_events", { n: n(ev.length) }), hours: Math.max(...ev) * 24, value: t("ladder_upto", { tier: this._tierLabel(String(Math.max(...ev))) }), go: "evret", short: true });
      rows.push(...this._influxKeepLadder());
      const st = this._statsRet;
      if (st) {
        const months = (m) => (m == null ? null : m * 730);
        const label = (m) => (m == null ? t("stats_ret_forever") : m === 12 ? t("stats_ret_year") : m % 12 === 0 ? t("stats_ret_years", { n: m / 12 }) : t("stats_ret_months", { n: m }));
        rows.push({ key: "stats", label: t("stats_ret_other"), hours: months(st.stats_months), value: label(st.stats_months), go: "stats", long: true });
        const forever = (st.forever || []).length;
        if (forever && (st.stats_months != null || st.energy_months != null)) {
          rows.push({ key: "forever", label: t("ladder_forever", { n: n(forever) }), hours: null, value: t("stats_ret_forever"), go: "stats", long: true });
        }
        rows.push({ key: "energy", label: t("stats_ret_energy"), hours: months(st.energy_months), value: label(st.energy_months), go: "stats", long: true });
      }
      return rows;
    }

    _renderLadder(ent) {
      const t = this.t;
      const rows = this._ladderRows(ent);
      const MAX = 5 * 8760; // the axis ends at five years; "for ever" goes past it
      const pos = (h) => (h == null ? 1 : h <= 0 ? 0 : Math.log1p(h) / Math.log1p(MAX));
      const ticks = [[1, t("ladder_hour")], [24, t("ladder_day")], [168, t("bk_tl_week")], [720, t("bk_tl_month")], [8760, t("bk_tl_year")]];
      const open = async (key) => {
        this._setFold(key, true);
        await this.updateComplete;
        this.renderRoot.getElementById?.(`sec-${key}`)?.scrollIntoView({ block: "start", behavior: "smooth" });
      };
      return html`<section class="card ladder" aria-labelledby="ladder-title">
        <h2 id="ladder-title">${t("ladder_title")}</h2>
        <p class="muted small" style="margin-top:0">${t("ladder_hint")}</p>
        <div class="ladder-rows" role="list">
          ${rows.map((r) => html`<div class="ladder-row ${r.short ? "short" : ""} ${r.long ? "long" : ""}" role="listitem">
            <button class="linklike name" aria-label=${`${r.label} · ${r.value}`} @click=${() => open(r.go)}>${r.label}</button>
            <div class="track" aria-hidden="true">
              <div class="fill ${r.hours == null ? "forever" : ""}" style="width:${Math.max(pos(r.hours) * 100, r.hours === 0 ? 0 : 1.5)}%"></div>
            </div>
            <span class="value">${r.value}</span>
          </div>`)}
          <div class="ladder-axis" aria-hidden="true"><span></span><div class="ticks">${ticks.map(([h, name]) => html`<span style="left:${pos(h) * 100}%">${name}</span>`)}</div><span></span></div>
        </div>
        ${this._renderOutlook()}
      </section>`;
    }

    /** The size today and in a year, and with the recommendations when that differs enough: as bars. */
    _renderOutlook() {
      const o = this._outlook;
      if (!o) return nothing;
      const t = this.t;
      const size = (v) => bytes(v, this.lang);
      const less = o.year - o.year_advised > Math.max(o.year * 0.05, 10 * 1024 * 1024);
      const most = Math.max(o.now, o.year, less ? o.year_advised : 0, 1);
      const bar = (label, value, cls) => html`<span>${t(label)}</span><div class="bar"><div class=${cls} style="width:${Math.max((value / most) * 100, 1)}%"></div></div><b>${size(value)}</b>`;
      const said = [t("outlook_label", { now: size(o.now), year: size(o.year) }), less ? t("outlook_label_with", { year: size(o.year_advised) }) : ""];
      return html`<div class="outlook"><h3>${t("outlook_title")}</h3>
        <div class="outlook-bars small" role="img" aria-label=${said.filter(Boolean).join(", ")}>
          ${bar("outlook_now", o.now, "now")}${bar("outlook_year", o.year, "year")}
          ${less ? bar("outlook_with", o.year_advised, "with") : nothing}</div></div>`;
    }

    _kindsMeta(ent) {
      const changed = (ent?.kinds || []).filter((k) => k.value).length;
      return changed ? this.t("kinds_changed", { n: changed }) : this.t("set_kinds");
    }

    // ------------------------------------------------------------ exceptions

    /** Every rule that makes an entity keep something else than the standard. */
    _exceptions(ent) {
      const t = this.t;
      const out = [];
      for (const [key, tier] of Object.entries(ent.group_rules || {})) {
        const [kind, ref] = key.split(":");
        const members = ent.rows.filter((r) => r.group?.rule === key).length;
        const name = kind === "device"
          ? ent.rows.find((r) => r.device_id === ref)?.device || ref
          : this._integrationName(ref);
        out.push({ key, name, scope: t(`exc_${kind}_rule`, { n: number(members, this.lang) }), group: { key, name, tier } });
      }
      // an exclusion of the recorder settings reaches it: changed there, not in the file
      const own = this._overview?.data?.recorder?.filters || {};
      const globs = (own.entity_globs || []).map((g) => new RegExp(`^${g.replace(/[.+^${}()|[\]\\]/g, "\\$&").replace(/\*/g, ".*").replace(/\?/g, ".")}$`));
      const set = (id) => (own.entities || []).includes(id) || (own.domains || []).includes(id.split(".")[0]) || globs.some((g) => g.test(id));
      for (const r of ent.rows) {
        if (r.orphan) continue;
        if (r.excluded_by_yaml) out.push({ key: r.entity_id, name: r.name, row: r, locked: set(r.entity_id) ? "settings" : "yaml" });
        else if (r.excluded || r.tier !== "default") out.push({ key: r.entity_id, name: r.name, row: r });
      }
      for (const k of ent.kinds || []) {
        if (k.value && k.value !== "off") out.push({ key: `kind:${k.kind}`, name: t(`kind_${k.kind}`), scope: t("exc_kind", { n: number(k.entities, this.lang) }), value: this._tierLabel(k.value), kind: k.kind });
      }
      const rec = this._overview?.data?.recorder || {};
      const ex = rec.yaml_filters?.exclude || {};
      const orphans = rec.exclusion_orphans || {};
      // those set under Recorder settings are changed there, the others only in the file
      const add = (key, kind) =>
        (ex[key] || []).forEach((v) => out.push({
          key: `${kind}:${v}`, name: v, scope: t(`exc_kind_${kind}`), locked: (rec.filters?.[key] || []).includes(v) ? "settings" : "yaml", gone: (orphans[key] || []).includes(v),
        }));
      add("domains", "domain");
      add("entity_globs", "glob");
      add("event_types", "event");
      return out;
    }

    _renderExceptions(ent) {
      const t = this.t;
      const all = this._exceptions(ent);
      const showAll = this._foldOpen("exceptions:all", false);
      const where = [
        ["", "mdi:shape-outline", "exc_here"],
        ["settings", "mdi:database-cog-outline", "exc_rec"],
        ["yaml", "mdi:lock-outline", "exc_yaml"],
      ].map(([key, icon, label]) => ({ key, icon, label, items: all.filter((x) => (x.locked || "") === key) }));
      let room = showAll ? all.length : SHOWN;
      const group = ({ key, icon, label, items }) => {
        const shown = items.slice(0, room);
        room -= shown.length;
        if (!shown.length) return nothing;
        return html`<h4 class="set-group"><ha-icon icon=${icon}></ha-icon>${t(label, { n: number(items.length, this.lang) })}</h4>
          ${key ? html`<p class="muted small set-note">${t(`${label}_hint`, { tier: t("tier_excluded"), settings: t("settings_title") })}</p>` : nothing}
          <ul class="exc-list">${shown.map((x) => this._exceptionRow(x))}</ul>`;
      };
      const open = this._excNew;
      const adder = (key, label) => html`<button class="btn" aria-expanded=${open === key ? "true" : "false"}
        @click=${() => (this._excNew = open === key ? null : key)}>+ ${t(label)}</button>`;
      return this._section(
        "exceptions",
        { title: `${t("exc_title")}: ${number(all.length, this.lang)}`, fold: true, icon: "mdi:playlist-edit", sub: t("set_exc") },
        () => html`<p class="muted small" style="margin-top:0">${t("exc_hint", { days: t("days", { n: this._entities?.keep_days ?? 10 }) })}</p>
          ${all.length === 0 ? html`<p class="muted">${t("exc_none")}</p>` : where.map(group)}
          ${all.length > SHOWN
            ? html`<button class="linklike" @click=${() => this._setFold("exceptions:all", !showAll)}>${showAll ? t("exc_fewer") : t("exc_all", { n: all.length })}</button>`
            : nothing}
          <div class="exc-add">${adder("entity", "exc_add_entity")}${adder("rule", "exc_add_rule")}</div>
          ${open === "entity" ? this._renderPickEntity(ent) : open === "rule" ? this._renderNewGroupRule(ent) : nothing}`
      );
    }

    _exceptionRow(x) {
      const t = this.t;
      return html`<li>
        <div class="exc-name">
          ${x.row ? html`<button class="linklike" title=${x.row.entity_id} @click=${() => this._openDetail(x.row.entity_id)}>${x.name}</button>` : html`<span>${x.name}</span>`}
          ${x.scope ? html` <span class="muted small">${x.scope}</span>` : nothing}
        </div>
        ${x.gone ? html`<span class="small warn-text"><ha-icon icon="mdi:alert"></ha-icon>${t("exc_gone")}</span>` : nothing}
        ${x.group
          ? this._groupRuleControl(x.group.key, x.group.name)
          : x.row && !x.locked
          ? this._tierSelect(x.row, (v) => this._setValue([x.row], v))
          : x.value ? html`<span class="exc-value">${x.value}</span>` : nothing}
        ${x.kind ? html`<button class="btn" @click=${() => this._openKinds()}>${t("exc_change")}</button>` : nothing}
      </li>`;
    }

    /** One entity by name: its sheet opens at the retention, with the longer choices. */
    _renderPickEntity(ent) {
      const t = this.t;
      const rows = ent.rows.filter((r) => !r.orphan);
      const open = (input, row) => {
        input.value = "";
        this._pickNote = undefined;
        this._openDetail(row.entity_id, { at: "retention" });
      };
      const exact = (q) => rows.find((r) => r.entity_id === q || r.name === q);
      // Enter, or the field is left: a part of the name is enough when only one entity has it
      const change = (e) => {
        const q = e.target.value.trim();
        if (!q) return;
        const lower = q.toLowerCase();
        const found = rows.filter((r) => r.entity_id.toLowerCase().includes(lower) || (r.name || "").toLowerCase().includes(lower));
        const row = exact(q) || (found.length === 1 ? found[0] : null);
        if (row) open(e.target, row);
        else this._pickNote = found.length ? t("exc_pick_many", { n: number(found.length, this.lang) }) : t("why_unknown");
      };
      // typing never opens anything: only a name picked from the list does
      const input = (e) => {
        this._pickNote = undefined;
        if (e.inputType && e.inputType !== "insertReplacementText") return;
        const row = exact(e.target.value.trim());
        if (row) open(e.target, row);
      };
      return html`<div class="new-rule"><label class="why-pick"><span class="muted small">${t("exc_pick")}</span>
        <input type="search" list="pick-names" placeholder=${t("why_placeholder")} @change=${change} @input=${input} /></label>
        <datalist id="pick-names">${rows.map((r) => html`<option value=${r.entity_id}>${r.name}</option>`)}</datalist>
        <span class="small warn-text pick-note" aria-live="polite">${this._pickNote || nothing}</span></div>`;
    }

    /** A new rule for a device or an integration, picked by name. */
    _renderNewGroupRule(ent) {
      const t = this.t;
      const f = this._newRule || { kind: "integration", ref: "", tier: "3" };
      const devices = new Map();
      const integrations = new Map();
      for (const r of ent.rows) {
        if (r.orphan) continue;
        if (r.device_id && !devices.has(r.device_id)) devices.set(r.device_id, r.device || r.device_id);
        // only what Home Assistant registered: YAML entities without a unique_id belong to no integration
        const i = r.integration;
        if (i && !integrations.has(i)) integrations.set(i, this._integrationName(i));
      }
      const choices = [...(f.kind === "device" ? devices : integrations).entries()].sort((a, b) => a[1].localeCompare(b[1]));
      const set = (patch) => (this._newRule = { ...f, ...patch });
      const name = choices.find(([k]) => k === f.ref)?.[1];
      return html`<div class="new-rule">
        <span class="small muted">${t("new_rule_title")}</span>
        <select aria-label=${t("new_rule_kind")} @change=${(e) => set({ kind: e.target.value, ref: "" })}>
          <option value="integration" ?selected=${f.kind === "integration"}>${t("new_rule_integration")}</option>
          <option value="device" ?selected=${f.kind === "device"}>${t("new_rule_device")}</option>
        </select>
        <select aria-label=${t("new_rule_which")} @change=${(e) => set({ ref: e.target.value })}>
          <option value="" ?selected=${!f.ref}>${t("new_rule_pick")}</option>
          ${choices.map(([k, v]) => html`<option value=${k} ?selected=${f.ref === k}>${v}</option>`)}
        </select>
        <select aria-label=${t("col_retention")} @change=${(e) => set({ tier: e.target.value })}>
          ${["7", "3", "1", "drop", ...(this._entities?.packages_available === false ? [] : ["excluded"])]
            .map((tier) => html`<option value=${tier} ?selected=${f.tier === tier}>${this._tierLabel(tier)}</option>`)}
        </select>
        <button class="btn" ?disabled=${!f.ref || !!this._working}
          @click=${() => this._askGroupRule(`${f.kind}:${f.ref}`, name, f.tier)}>${t("new_rule_go")}</button>
      </div>`;
    }

    // ------------------------------------------------------------ device and integration rules

    /** "As the device: 1 day" for an entity that follows a rule of its device or integration. */
    _groupLabel(group) {
      if (group.protected) return this.t("group_protected", { tier: this._tierLabel("default") });
      const kind = group.rule.split(":")[0];
      return this.t(`group_follows_${kind}`, { tier: this._tierLabel(group.tier) });
    }

    /** A select that sets the rule of a whole device or integration. */
    _groupRuleControl(key, name) {
      const t = this.t;
      const kind = key.split(":")[0];
      const current = this._entities?.group_rules?.[key] || "";
      return html`<label class="group-rule small">
        <span>${t(`group_rule_${kind}`)}</span>
        <select aria-label=${t(`group_rule_${kind}_for`, { name })} .value=${current} ?disabled=${!!this._working}
          @change=${(e) => { const v = e.target.value; e.target.value = current; this._askGroupRule(key, name, v || null); }}>
          <option value="" ?selected=${!current}>${t("group_rule_none")}</option>
          ${["7", "3", "1", "drop", ...(this._entities?.packages_available === false && current !== "excluded" ? [] : ["excluded"])]
            .map((tier) => html`<option value=${tier} ?selected=${current === tier}>${this._tierLabel(tier)}</option>`)}
        </select>
      </label>`;
    }

    /** What a rule would reach and delete now, the safety chain, then a confirmation. */
    async _askGroupRule(key, name, tier) {
      const t = this.t;
      let p;
      try {
        p = await this._ws("group_rule", { key, tier, dry_run: true });
      } catch (err) {
        this._showToast(this._errorText(err));
        return;
      }
      const n = (v) => number(v, this.lang);
      const deletes = !!p.safety;
      this._dialog = {
        title: t(tier ? "group_rule_confirm_title" : "group_rule_remove_title", { name }),
        typed: deletes && p.deletes >= TYPED_FROM ? p.deletes : 0,
        body: html`${tier
            ? html`<p>${tier === "excluded"
                ? t("group_rule_reaches_excluded", { n: n(p.entities) })
                : t("group_rule_reaches", { n: n(p.entities), tier: this._tierLabel(tier) })}</p>`
            : html`<p>${t("group_rule_remove_body")}</p>`}
          ${this._ruleForecast(p.forecast)}
          ${p.own.length ? html`<p class="small">${t("group_rule_own", { n: n(p.own.length) })}</p>` : nothing}
          ${p.protected.length ? html`<p class="small">${t("group_rule_protected", { n: n(p.protected.length) })}</p>` : nothing}
          ${p.waiting?.length ? html`<p class="small">${t("group_rule_waiting", { n: n(p.waiting.length) })}</p>` : nothing}
          ${tier ? html`<p class="small muted">${t(tier === "excluded" ? "group_rule_later_excluded" : "group_rule_later")}</p>` : nothing}
          ${deletes
            ? html`<p><b>${tier
                ? t("rule_deletes_now", { bytes: bytes(p.bytes, this.lang) })
                : t("rule_fallback_deletes", { bytes: bytes(p.bytes, this.lang), n: n(p.deletes) })}</b></p>${this._safetyItems(p.safety)}`
            : tier ? html`<p class="small">${t("rule_deletes_nothing_now")}</p>` : nothing}
          ${p.archived ? html`<p><b>${t("arch_later")}</b> (${bytes(p.archived.bytes, this.lang)})</p>` : nothing}`,
        confirm: t(tier ? "group_rule_set" : "group_rule_remove"),
        danger: deletes || !!p.archived,
        disabled: deletes && !p.safety.space.ok,
        // only what this preview listed goes right away
        action: () => this._saveRule("group_rule", { key, tier, expect: Object.values(p.by_tier || {}).flat() }, tier),
      };
    }

    /** What the rule's members hold for good, before and after: two bars. */
    _ruleForecast(fc) {
      if (!fc || fc.before === fc.after) return nothing;
      const t = this.t;
      const max = Math.max(fc.before, fc.after, 1);
      const b = (v) => bytes(v, this.lang);
      const row = (label, value, cls) => html`<span>${label}</span>
        <div class="bar"><div class=${cls} style="width:${Math.max((value / max) * 100, value ? 1 : 0)}%"></div></div>
        <span class="num">${b(value)}</span>`;
      return html`<div class="rule-fc">
        <div class="small">${t("rule_fc_title")}</div>
        <div class="rule-fc-bars" role="img" aria-label=${t("rule_fc_label", { before: b(fc.before), after: b(fc.after) })}>
          ${row(t("rule_fc_before"), fc.before, "was")}${row(t("rule_fc_after"), fc.after, "will")}
        </div>
        <div class="small muted">${t("rule_fc_hint")}</div>
      </div>`;
    }

    /** Save a rule; a stopped safety chain leaves it unset and says why. */
    async _saveRule(command, payload, setting) {
      const t = this.t;
      this._working = command;
      try {
        const res = await this._ws(command, payload);
        if (res?.blocked) {
          this._handleBlocked(res.blocked, null);
          return;
        }
        await Promise.all([this._loadEntities(), this._loadOverview()]);
        this._showToast(t(setting ? (res?.undo ? "rule_saved_undo" : "group_rule_saved") : "group_rule_removed"));
      } catch (err) {
        this._showToast(this._errorText(err));
      } finally {
        this._working = null;
      }
    }

    // ------------------------------------------------------------ events

    _renderEventRetention(ent) {
      const t = this.t;
      const events = (ent.event_types || []).filter((e) => e.deletable);
      if (!events.length) return nothing;
      const rules = ent.event_retention || {};
      const all = this._foldOpen("evret:all", false);
      const sorted = [...events].sort((a, b) => (rules[b.event_type] ? 1 : 0) - (rules[a.event_type] ? 1 : 0) || b.rows - a.rows);
      const shown = all ? sorted : sorted.slice(0, 6);
      const count = Object.keys(rules).length;
      return this._section(
        "evret",
        {
          title: t("evret_title"), fold: true, icon: "mdi:flash-outline",
          sub: t(count ? "set_ev_own" : "set_ev", { n: number(events.length, this.lang), own: number(count, this.lang) }),
        },
        () => html`${this._shortHint(t("evret_hint"))}
          <ul class="exc-list">${shown.map((e) => {
            const days = rules[e.event_type] || "";
            return html`<li>
              <div class="exc-name"><code>${e.event_type}</code>
                <div class="muted small">${t("events_rows", { n: number(e.rows, this.lang) })}${e.logbook ? ` · ${t("events_logbook")}` : ""}</div></div>
              <select aria-label=${t("evret_for", { type: e.event_type })} .value=${String(days)} ?disabled=${!!this._working}
                @change=${(ev) => { const v = ev.target.value; ev.target.value = String(days); this._askEventRetention(e, v ? Number(v) : null); }}>
                <option value="" ?selected=${!days}>${this._tierLabel("default")}</option>
                ${[7, 3, 1].map((d) => html`<option value=${d} ?selected=${days === d}>${this._tierLabel(String(d))}</option>`)}
              </select>
            </li>`;
          })}</ul>
          ${sorted.length > 6
            ? html`<button class="linklike" @click=${() => this._setFold("evret:all", !all)}>${all ? t("exc_fewer") : t("exc_all", { n: sorted.length })}</button>`
            : nothing}`
      );
    }

    async _askEventRetention(e, days) {
      const t = this.t;
      const payload = { event_type: e.event_type, days };
      if (!days) return this._saveRule("event_retention", payload, null);
      let p;
      try {
        p = await this._ws("event_retention", { ...payload, dry_run: true });
      } catch (err) {
        this._showToast(this._errorText(err));
        return undefined;
      }
      const deletes = !!p.safety;
      this._dialog = {
        title: t("evret_confirm_title", { type: e.event_type }),
        body: html`<p>${t("evret_confirm", { tier: this._tierLabel(String(days)) })}</p>
          ${e.logbook ? html`<p class="small">${t("evret_logbook")}</p>` : nothing}
          ${deletes
            ? html`<p><b>${t("evret_deletes_now", { n: number(p.rows, this.lang), bytes: bytes(p.bytes, this.lang) })}</b></p>${this._safetyItems(p.safety)}`
            : html`<p class="small">${t("rule_deletes_nothing_now")}</p>`}`,
        confirm: t("group_rule_set"),
        danger: deletes,
        disabled: deletes && !p.safety.space.ok,
        action: () => this._saveRule("event_retention", payload, days),
      };
      return undefined;
    }

    // ------------------------------------------------------------ why

    /** Why one entity keeps what it keeps, line by line. */
    _whyLines(row) {
      const t = this.t;
      const lines = [];
      const value = this._effective(row);
      const shown = value === "default" && row.group && !row.group.protected ? row.group.tier : value;
      lines.push({ strong: true, text: t("why_applies", { tier: this._tierLabel(shown) }) });
      if (this._draft.has(row.entity_id)) lines.push({ kind: "draft", text: t("why_draft", { tier: this._beforeLabel(row, this._original(row)) }) });
      if (row.excluded_by_yaml) lines.push({ text: t("why_yaml") });
      else if (row.excluded || row.tier !== "default") lines.push({ text: t("why_own") });
      else if (row.group) {
        lines.push({ text: t(`why_group_${row.group.rule.split(":")[0]}`, { tier: this._tierLabel(row.group.tier) }) });
        if (row.group.unknown) lines.push({ text: t("why_group_unknown") });
        else if (row.group.protected) lines.push({ text: t("why_group_protected") });
      }
      else lines.push({ text: t("why_none") });
      if (row.auto && !row.excluded_by_yaml && (row.excluded || row.tier !== "default")) lines.push({ text: t("why_auto") });
      for (const r of row.overridden || []) {
        lines.push({ text: t(`why_over_${r.rule.split(":")[0]}`, { tier: this._tierLabel(r.tier) }) });
      }
      const a = row.advice || {};
      if (a.action && a.action !== value) lines.push({ kind: "suggestion", text: t("why_suggestion", { tier: this._tierLabel(a.action) }) });
      const used = a.used || {};
      if (used.min_days) {
        const who = [
          used.dashboards ? t("why_dashboards", { n: used.dashboards }) : "",
          used.automations + (used.scripts || 0) ? t("why_automations", { n: used.automations + (used.scripts || 0) }) : "",
        ].filter(Boolean).join(", ");
        lines.push({ kind: "floor", text: t("why_floor", { days: used.min_days, who: who || t("why_something") }) });
      }
      if (used.history) lines.push({ kind: "floor", text: t("why_history") });
      if (used.energy) lines.push({ text: t("why_energy") });
      return lines;
    }

    _renderWhy(ent) {
      const t = this.t;
      const q = (this._whyQuery || "").trim();
      const rows = ent.rows.filter((r) => !r.orphan);
      const row = q ? rows.find((r) => r.entity_id === q || r.name === q) : null;
      // while a name is still being typed it is no mistake: only a query nothing starts with is
      const lower = q.toLowerCase();
      const typing = !!q && rows.some((r) => r.entity_id.toLowerCase().includes(lower) || (r.name || "").toLowerCase().includes(lower));
      return this._section("why", { title: t("why_title") }, () => html`
        <label class="why-pick"><span class="muted small">${t("why_label")}</span>
          <input type="search" aria-label=${t("why_title")} list="why-names" .value=${q} placeholder=${t("why_placeholder")}
            @change=${(e) => (this._whyQuery = e.target.value)} @input=${(e) => (this._whyQuery = e.target.value)} />
        </label>
        <datalist id="why-names">${rows.map((r) => html`<option value=${r.entity_id}>${r.name}</option>`)}</datalist>
        ${row
          ? html`<ol class="why-lines">${this._whyLines(row).map((l) => html`<li>${l.strong ? html`<b>${l.text}</b>` : l.text}</li>`)}</ol>
            ${row.excluded_by_yaml
              ? nothing
              : html`<div class="row why-change"><span class="muted small">${t("why_change")}</span>${this._tierSelect(row, (v) => this._setValue([row], v))}</div>`}`
          : q && !typing
          ? html`<p class="muted small">${t("why_unknown")}</p>`
          : nothing}`);
    }
  };
