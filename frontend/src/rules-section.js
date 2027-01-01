// The Rules page: what applies for good. Suggestions, the list of what is kept
// longer or shorter (keep-list.js), the standard, and the kinds of sensor and
// the include list folded below.
import { html, nothing } from "lit";
import { TYPED_FROM, bytes, number } from "./format.js";
import { tierDays } from "./database-section.js";

/** @param {typeof import("./panel.js").PanelBase} Base */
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
        ${ent ? this._renderKeepList(ent) : nothing}
        <section class="card all-settings" aria-labelledby="all-settings-title">
          <h2 id="all-settings-title">${t("set_all")}</h2>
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
      const count = {};
      for (const r of ent?.rows || []) {
        if (r.orphan) continue;
        let tier = this._effective(r);
        if (tier === "default" && r.group && !r.group.protected) tier = r.group.tier;
        if (r.excluded_by_yaml) tier = "excluded";
        if (tier !== "default" && tier !== "standard") count[tier] = (count[tier] || 0) + 1;
      }
      const n = (v) => number(v, this.lang);
      const rows = [{ key: "standard", label: t("ladder_standard"), hours: keep * 24, value: this._tierLabel("default"), go: "settings" }];
      const longest = Object.keys(count).filter((tier) => tier !== "excluded").sort((a, b) => tierDays(b) - tierDays(a));
      for (const tier of longest) {
        rows.push({ key: tier, label: t("ladder_entities", { n: n(count[tier]) }), hours: tierDays(tier) * 24 || 1, value: this._tierLabel(tier), go: "keep", short: true });
      }
      if (count.excluded) rows.push({ key: "excluded", label: t("ladder_entities", { n: n(count.excluded) }), hours: 0, value: t("tier_excluded"), go: "keep", short: true });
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
        if (key === "keep") Object.assign(this, { _keepKind: "set", _keepQuery: "", _keepShown: 0 });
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
              ${r.unknown ? nothing : html`<div class="fill ${r.hours == null ? "forever" : ""}" style="width:${Math.max(pos(r.hours) * 100, r.hours === 0 ? 0 : 1.5)}%"></div>`}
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
      const why = this._keepLonger().unavailable;
      const option = (tier) => html`<option value=${tier} ?selected=${current === tier}
        ?disabled=${!!why && this._isLonger(tier) && current !== tier}>${this._tierLabel(tier)}</option>`;
      return html`<label class="group-rule small">
        <span>${t(`group_rule_${kind}`)}</span>
        <select aria-label=${t(`group_rule_${kind}_for`, { name })} .value=${current} ?disabled=${!!this._working}
          @change=${(e) => { const v = e.target.value; e.target.value = current; this._setGroupRule(key, name, v || null); }}>
          <option value="" ?selected=${!current}>${t("group_rule_none")}</option>
          <optgroup label=${t("tier_longer")}>${this._longOptions(current).map(option)}</optgroup>
          <optgroup label=${t("tier_shorter")}>${this._shortOptions(current)
            .filter((tier) => tier !== "excluded" || current === tier || this._entities?.packages_available !== false).map(option)}</optgroup>
        </select>
      </label>`;
    }

    /** From a select: what keeps more applies at once, what keeps less asks first (keep-list.js). */
    async _setGroupRule(key, name, tier) {
      const target = Object.values(this._keepTargets(this._entities)).flat().find((x) => x.key === key);
      if (!target || tier === "excluded") return this._askGroupRule(key, name, tier);
      let p;
      try {
        p = await this._ws("group_rule", { key, tier, dry_run: true });
      } catch (err) {
        return this._showToast(this._errorText(err));
      }
      return this._keepsLess(target, tier, p) ? this._askGroupRule(key, name, tier, p) : this._saveGroupRule(target, tier);
    }

    /** What a rule would reach and delete now, the safety chain, then a confirmation. */
    async _askGroupRule(key, name, tier, seen = null) {
      const t = this.t;
      let p = seen;
      try {
        p ||= await this._ws("group_rule", { key, tier, dry_run: true });
      } catch (err) {
        this._showToast(this._errorText(err));
        return;
      }
      const n = (v) => number(v, this.lang);
      const deletes = !!p.safety;
      const longer = !!tier && this._isLonger(tier);
      // with an undo file the rows come back; anything else is for good here
      const back = p.safety?.backup?.action === "undo";
      const ids = Object.values(p.by_tier || {}).flat();
      const names = ids.map((id) => this._rowById(id)?.name || id);
      const history = this._line("mdi:history", t("copy_history_of", { n: n(p.deletes) }), bytes(p.bytes || 0, this.lang), names, p.deletes, Infinity);
      const reaches = tier === "excluded" ? "group_rule_reaches_excluded" : longer ? "hold_stay" : "group_rule_reaches";
      const later = !!p.archived;
      const tick = later || (deletes && !back);
      const damaged = (deletes || later) && this._dbDamaged();
      // not to be confirmed at all, whatever is ticked
      const stop = damaged || (deletes && !p.safety.space.ok);
      this._yes = false;
      this._state.ask({
        title: t(tier ? "group_rule_confirm_title" : "group_rule_remove_title", { name }),
        typed: deletes && p.deletes >= TYPED_FROM ? p.deletes : 0,
        body: () => html`${this._damagedNote(damaged)}<p>${tier ? t(reaches, { n: n(p.entities), tier: this._keepLabel(tier) }) : t("group_rule_remove_body")}</p>
          ${later && (back || !deletes) ? this._gonePart(t("copy_later_title"), this._archivedLater(p), !stop) : nothing}
          ${deletes ? this._tiles(back ? { undo: p.bytes } : { gone: p.bytes }) : nothing}
          ${!deletes ? later ? nothing : html`<p class="small">${t("rule_deletes_nothing_now")}</p>` : back
            ? this._part("undo", "mdi:undo-variant", t("copy_now_undo"), html`${history}${this._line("mdi:arrow-u-left-top", t("del_undo_hint", { undo: t("undo_button") }))}`)
            : this._gonePart(t("copy_later_title"), html`${history}${this._archivedLater(p)}${this._noCopyLine(p.safety)}`, !stop)}
          ${p.own.length ? html`<p class="small">${t("group_rule_own", { n: n(p.own.length) })}</p>` : nothing}
          ${p.protected.length ? html`<p class="small">${t("group_rule_protected", { n: n(p.protected.length) })}</p>` : nothing}
          ${p.waiting?.length ? html`<p class="small">${t("group_rule_waiting", { n: n(p.waiting.length) })}</p>` : nothing}
          ${this._ruleForecast(p.forecast)}
          ${tier && !longer ? html`<p class="small muted">${t(tier === "excluded" ? "group_rule_later_excluded" : "group_rule_later")}</p>` : nothing}
          ${deletes ? this._checksFold(p.safety) : nothing}`,
        confirm: t(tier ? "group_rule_set" : "group_rule_remove"),
        danger: deletes || later,
        stop,
        disabled: stop || tick,
        wait: damaged ? t("cl_damaged_title") : !stop && tick ? t("copy_yes_wait") : undefined,
        // only what this preview listed goes right away
        action: () => this._saveRule("group_rule", { key, tier, expect: ids }, tier),
      });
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
    async _saveRule(command, payload, setting, said = null) {
      const t = this.t;
      this._state.begin(command);
      try {
        const res = await this._ws(command, payload);
        if (res?.blocked) {
          this._handleBlocked(res.blocked, null);
          return;
        }
        await Promise.all([this._loadEntities(), this._loadOverview()]);
        if (this._tab === "rules") this._loadOutlook();
        if (said && !res?.undo) this._showToast(said.text, said.undo);
        else this._showToast(t(setting ? (res?.undo ? "rule_saved_undo" : "group_rule_saved") : "group_rule_removed"));
        if (command === "group_rule") this._sayHandStep([setting]);
      } catch (err) {
        this._showToast(this._errorText(err));
      } finally {
        this._state.end();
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
      const damaged = deletes && this._dbDamaged();
      this._state.ask({
        title: t("evret_confirm_title", { type: e.event_type }),
        body: html`${this._damagedNote(damaged)}<p>${t("evret_confirm", { tier: this._tierLabel(String(days)) })}</p>
          ${e.logbook ? html`<p class="small">${t("evret_logbook")}</p>` : nothing}
          ${deletes
            ? html`<p><b>${t("evret_deletes_now", { n: number(p.rows, this.lang), bytes: bytes(p.bytes, this.lang) })}</b></p>${this._safetyItems(p.safety)}`
            : html`<p class="small">${t("rule_deletes_nothing_now")}</p>`}`,
        confirm: t("group_rule_set"),
        danger: deletes,
        disabled: damaged || (deletes && !p.safety.space.ok),
        wait: damaged ? t("cl_damaged_title") : undefined,
        action: () => this._saveRule("event_retention", payload, days),
      });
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

  };
