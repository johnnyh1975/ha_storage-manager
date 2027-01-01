// How long InfluxDB keeps values (influx_keep.py): the time for all on the Rules page, an entity's own in its sheet.
import { html, nothing } from "lit";
import { live } from "lit/directives/live.js";
import { bytes, number } from "./format.js";

const DAY = 86400;
const UNDO_DAYS = 14;

/** @param {typeof import("./panel.js").PanelBase} Base */
export const InfluxKeep = (Base) =>
  class extends Base {
    /** Where values can be deleted, the times; else nothing. */
    get _influxKeeps() {
      const s = this._influx;
      return s?.connected && s.keep?.possible ? s.keep : undefined;
    }

    /** What InfluxDB deletes by itself, in days. */
    get _influxServerDays() {
      const keeps = this._influx?.server?.keeps;
      return keeps ? Math.max(1, Math.round(keeps / DAY)) : null;
    }

    /** InfluxDB does not say whether it deletes by itself: nothing here may promise "for ever". */
    get _influxUnsaid() {
      return this._influx?.server?.keeps_known === false;
    }

    _influxTime(days) {
      const t = this.t;
      const n = days || this._influxServerDays;
      if (!n) return t(this._influxUnsaid ? "influx_time_unsaid" : "stats_ret_forever");
      if (n >= 365 && n % 365 === 0) return n === 365 ? t("stats_ret_year") : t("stats_ret_years", { n: n / 365 });
      return n === 180 ? t("stats_ret_months", { n: 6 }) : t("days", { n });
    }

    /** What applies: InfluxDB's own retention ends a longer time early. */
    _influxKept(days) {
      const most = this._influxServerDays;
      return this._influxTime(most && days ? Math.min(days, most) : days);
    }

    /** The choices; a longer time than the server's own would promise what it does not keep. */
    _influxTimes(chosen) {
      const most = this._influxServerDays;
      return this._influxKeeps.options.filter((n) => !most || n < most || n === chosen);
    }

    _influxKeepLadder() {
      const k = this._influxKeeps;
      if (!k) return [];
      const days = Math.min(k.default || Infinity, this._influxServerDays || Infinity);
      return [{ key: "influx", label: this.t("influx_keep_ladder"), hours: days < Infinity ? days * 24 : null, unknown: days === Infinity && this._influxUnsaid, value: this._influxKeptNow(), go: "influx-keep", short: true }];
    }

    /** The time for all, and that it does not apply yet. */
    _influxKeptNow() {
      const k = this._influxKeeps;
      return `${this._influxKept(k.default)}${k.paused ? `, ${this.t("influx_keep_waits")}` : ""}`;
    }

    /** Why no time can be chosen now: InfluxDB is away, or it answers with an error. */
    _influxAway(k) {
      const { error } = this._influx.server;
      return error === "unreachable" ? this.t(k.paused ? "influx_keep_away_paused" : "influx_keep_away") : this._influxError(error);
    }

    _influxCountingLine() {
      return this._influxCounting ? html`<p class="small" role="status"><span class="spinner"></span> ${this.t("influx_keep_counting")}</p>` : nothing;
    }

    _renderInfluxKeep() {
      const t = this.t;
      const k = this._influxKeeps;
      if (!k) return nothing;
      const own = Object.entries(k.own);
      const chosen = this._influxKeepDraft === undefined ? k.default : this._influxKeepDraft;
      const busy = !!this._working || !!k.running;
      const counting = !!this._influxCounting;
      const archive = this._influxArchiveDraft === undefined ? k.archive : this._influxArchiveDraft;
      const change = { ...(chosen === k.default ? {} : { default: chosen }), ...(k.archived && archive !== k.archive ? { archive } : {}) };
      const changed = Object.keys(change).length > 0;
      const cuts = (was, now) => !!now && (!was || now < was);
      const longer = !cuts(k.default, chosen) && !cuts(k.archive, archive) && !k.paused && !k.open;
      const undoable = k.last?.undo && Date.now() / 1000 - k.last.at < UNDO_DAYS * DAY;
      const count = own.length ? t("influx_keep_own", { n: number(own.length, this.lang) }) : "";
      const error = k.last?.error;
      const note = (icon, text, cls = "") => html`<p class="influx-made ${cls}" role="status"><ha-icon icon=${icon}></ha-icon><span>${text}</span></p>`;
      return this._section("influx-keep", {
        title: t("influx_keep_title"), fold: true, icon: "mdi:database-clock-outline", warn: k.paused || k.open || !!error || k.away,
        sub: [this._influxKeptNow(), count].filter(Boolean).join(", "),
      }, () => html`
        ${k.away
          ? note("mdi:lan-disconnect", this._influxAway(k), "warn-text")
          : html`<label class="field influx-keep-all"><span>${t("influx_keep_all")}</span>
          <select .value=${live(chosen ? String(chosen) : "")} ?disabled=${busy} @change=${(e) => { this._influxKeepDraft = e.target.value ? Number(e.target.value) : null; }}>
            <option value="" ?selected=${!chosen}>${this._influxTime(null)}</option>
            ${this._influxTimes(chosen).map((n) => html`<option value=${n} ?selected=${chosen === n}>${this._influxTime(n)}</option>`)}
          </select></label>
          ${k.archived
            ? html`<label class="field influx-keep-all"><span>${t("arch_time", { n: number(k.archived, this.lang) })}</span>
                <select class="arch-keep" .value=${live(archive ? String(archive) : "")} ?disabled=${busy} @change=${(e) => { this._influxArchiveDraft = e.target.value ? Number(e.target.value) : null; }}>
                  <option value="" ?selected=${!archive}>${this._influxTime(null)}</option>
                  ${k.archive_options.map((n) => html`<option value=${n} ?selected=${archive === n}>${this._influxTime(n)}</option>`)}
                </select></label>`
            : nothing}`}
        <p class="muted small">${t("influx_keep_note")}${this._influx.copy.on && !this._influxServerDays && !this._influxUnsaid ? ` ${t("influx_keep_copy_stays")}` : ""} ${t("influx_keep_single")}</p>
        ${this._influxServerDays ? note("mdi:information-outline", t("influx_keep_server", { n: number(this._influxServerDays, this.lang) })) : nothing}
        ${this._influxUnsaid && !k.away ? note("mdi:help-circle-outline", t("influx_keep_unsaid")) : nothing}
        ${own.length
          ? html`<details class="copy-more"><summary>${count}</summary>
              ${own.map(([id, days]) => { const row = this._rowById(id); const name = row?.name || id; return html`<div class="list-row"><div>${row
                ? html`<button class="linklike" title=${id} @click=${() => this._openDetail(id, { at: "influx" })}>${name}</button>` : name}</div>
                <span class="muted">${this._influxKept(days)}</span></div>`; })}</details>`
          : nothing}
        ${k.running
          ? html`<p role="status"><span class="spinner"></span> ${t(`influx_keep_${k.running}`)}</p>`
          : k.paused ? note("mdi:pause-circle-outline", t("influx_keep_paused"), "warn-text")
          : error ? note("mdi:alert-outline", `${this._influxError(error)}${k.open && error !== "left" ? ` ${t("influx_keep_open")}` : ""}`, "warn-text")
          : k.open ? note("mdi:alert-outline", t("influx_keep_open"), "warn-text")
          : k.last?.points ? note("mdi:check", t(undoable ? "influx_keep_done" : "influx_keep_done_final", { n: number(k.last.points, this.lang) }))
          : nothing}
        ${k.away || (!changed && !k.paused)
          ? nothing
          : html`<p><button class="btn primary" ?disabled=${busy && !counting} aria-disabled=${counting ? "true" : nothing}
              @click=${() => this._influxKeep(change, "archive" in change ? archive : chosen)}>${t(longer ? "settings_save" : "influx_keep_preview")}</button></p>`}
        ${this._influxCountingLine()}`);
    }

    /** The line of the activity: which time, and how many values went. */
    _influxKeepSaid({ days, archive, own = {}, points, failed }) {
      const t = this.t;
      const title = t(failed ? "action_influx_keep_failed" : "action_influx_keep");
      const [first, ...more] = Object.entries(own);
      const what = [
        ...(days !== undefined ? [this._influxTime(days)] : []),
        ...(archive !== undefined ? [`${t("arch_kpi_on")}: ${this._influxTime(archive)}`] : []),
        ...(first ? [`${this._rowById(first[0])?.name || first[0]}: ${first[1] === null ? t("influx_keep_as_default") : this._influxTime(first[1])}`] : []),
        ...(more.length ? [t("plan_thin_more", { n: number(more.length, this.lang) })] : []),
        ...(points && !failed ? [t("influx_keep_went", { n: number(points, this.lang) })] : []),
      ];
      return what.length ? `${title}: ${what.join(" · ")}` : title;
    }

    /** In the sheet of an entity: one folded line, open when it has a time of its own. */
    _influxKeepOf(entityId) {
      const t = this.t;
      const k = this._influxKeeps;
      if (!k) return nothing;
      if (this._isArchived(entityId))
        return html`<p class="influx-made" id="detail-influx" tabindex="-1"><ha-icon icon="mdi:database-clock-outline"></ha-icon><button class="linklike"
          @click=${() => { this._detail = undefined; this._goTo("influx-keep"); }}>${t("arch_keep_link", { time: this._influxTime(k.archive) })} <span aria-hidden="true">›</span></button></p>`;
      const own = k.own[entityId];
      const differs = own !== undefined;
      const time = this._influxKept(differs ? own : k.default);
      return html`<details class="copy-more" id="detail-influx" tabindex="-1" ?open=${differs || k.paused}>
        <summary>${t(differs ? "influx_keep_differs" : "influx_keep_like", { time })}</summary>
        ${k.away ? html`<p class="small">${this._influxAway(k)}</p>` : html`<select aria-label=${t("influx_keep_title")} .value=${live(differs ? String(own) : "")}
          ?disabled=${(!!this._working && !this._influxCounting) || !!k.running || k.paused}
          @change=${async (e) => {
            const { value } = e.target;
            const days = value === "" ? null : Number(value);
            // until it is confirmed, the page shows what applies
            e.target.value = differs ? String(own) : "";
            await this._influxKeep({ own: { [entityId]: days } }, days === null ? k.default : days);
          }}>
          <option value="" ?selected=${!differs}>${t("influx_keep_default", { time: this._influxKept(k.default) })}</option>
          ${this._influxTimes(own).map((n) => html`<option value=${n} ?selected=${own === n}>${this._influxTime(n)}</option>`)}
          <option value="0" ?selected=${own === 0}>${this._influxTime(0)}</option>
        </select>`}
        ${this._influxCountingLine()}
        ${k.paused
          ? html`<p class="small">${t("influx_keep_paused")} <button class="linklike" @click=${() => { this._detail = undefined; this._goTo("influx-keep"); }}>${t("influx_keep_to_rules")} <span aria-hidden="true">›</span></button></p>`
          : nothing}</details>`;
    }

    /** Look first; no time gets shorter: saved at once. */
    async _influxKeep(change, days) {
      if (this._influxCounting) return; // the control stays, so that the focus does too
      this._influxCounting = true;
      this._state.begin("influx");
      /** @type {any} */
      let p;
      try {
        p = await this._ws("influx_keep", { ...change, dry_run: true });
      } catch (err) {
        this._showToast(this._errorText(err));
        return;
      } finally {
        this._influxCounting = false;
        this._state.end();
      }
      if (p.points || p.shorter) this._influxKeepAsk(change, days, p);
      else await this._influxKeepSet(change, false);
    }

    async _influxKeepSet(change, final) {
      if (!(await this._influxDo("influx_keep", { ...change, final }))) return;
      this._influxKeepDraft = undefined;
      this._influxArchiveDraft = undefined;
      const { running, last } = this._influx.keep;
      if (!running) this._showToast(last?.error ? this._influxError(last.error) : this.t("influx_keep_saved"));
      this._loadOverview();
      // the button is gone with the choice
      await this.updateComplete;
      if (!this.renderRoot.activeElement) this.renderRoot.querySelector("#sec-influx-keep select")?.focus();
    }

    _influxKeepAsk(change, days, p) {
      const t = this.t;
      const n = (value) => number(value, this.lang);
      const size = (value) => bytes(value, this.lang);
      const final = !!p.no_undo;
      // Home Assistant has the values of archived entities no more
      const only = "archive" in change && !!change.archive && (!this._influxKeeps.archive || change.archive < this._influxKeeps.archive);
      const known = p.bytes != null;
      const k = this._influxKeeps;
      const [single] = Object.keys(change.own || {});
      // a time not confirmed yet, or a run cut short: it is about more than the one chosen
      const whole = p.all || !single || p.names.some((id) => id !== single);
      const name = whole ? null : single;
      const named = (id) => this._rowById(id)?.name || id;
      const own = Object.entries({ ...k.own, ...change.own }).filter(([, time]) => time !== null);
      const times = whole && (own.length || p.all)
        ? html`<div class="copy-part"><ul>
            ${this._line("mdi:database-clock-outline", t("influx_keep_all"), this._influxTime(change.default === undefined ? k.default : change.default))}
            ${own.length ? this._line("mdi:clock-edit-outline", t("influx_keep_own", { n: n(own.length) }), "", own.map(([id, time]) => `${named(id)}: ${this._influxTime(time)}`)) : nothing}</ul></div>`
        : nothing;
      const kind = final ? "gone" : "undo";
      const icon = final ? "mdi:delete-forever-outline" : "mdi:undo-variant";
      const goes = t(final ? "copy_tile_gone" : "copy_tile_undo");
      this._yes = false;
      this._state.ask({
        title: only && Object.keys(change).length === 1 ? t("arch_time_ask", { time: this._influxTime(change.archive) }) : days && Object.keys(change).length && !p.all ? t("influx_keep_ask", { time: this._influxTime(days) }) : t("influx_keep_ask_again"),
        danger: final || only,
        disabled: final || only,
        wait: final || only ? t("copy_yes_wait") : undefined,
        confirm: t("influx_keep_do"),
        action: () => this._influxKeepSet(change, final),
        body: () => html`${name ? html`<p><b>${named(name)}</b></p>` : nothing}
          ${only ? this._gonePart(t("arch_only_copy"), [this._warnLine(t("arch_only_line")), ...(final ? [this._warnLine(t(`influx_keep_${p.no_undo}`))] : [])]) : nothing}${times}
          ${!p.points ? html`<p>${t(p.foreign?.length ? "influx_keep_nothing" : "influx_keep_nothing_yet")}</p>` : html`<div class="copy-tiles">
            ${known ? this._tile(kind, icon, size(p.bytes), goes) : this._tile(kind, icon, n(p.points), `${t("influx_keep_values")}, ${goes}`)}
            ${name ? nothing : this._tile("", "mdi:shape-outline", n(p.entities), t("influx_keep_affected"))}</div>`}
          ${final && !only ? this._gonePart(t("influx_keep_final"), [this._warnLine(t(`influx_keep_${p.no_undo}`))]) : nothing}
          ${known && p.points && p.size
            ? html`<div class="influx-bars">${this._influxBar(t("influx_today"), 1, size(p.size), "now")}
                ${this._influxBar(t("influx_then"), 1 - p.bytes / p.size, t("influx_about", { size: size(p.size - p.bytes) }), "less")}</div>`
            : nothing}
          ${!p.points ? nothing : p.uncovered
            ? html`<div class="copy-part"><ul>${this._line("mdi:alert-outline", t("influx_keep_uncovered"), n(p.uncovered), p.uncovered_names.map(named), p.uncovered)}</ul></div>`
            : html`<p class="influx-made"><ha-icon icon="mdi:chart-line"></ha-icon><span>${t(p.copied ? "influx_keep_covered" : "influx_keep_covered_ha")}</span></p>`}
          ${this._grafanaReads(p.grafana)}
          ${p.foreign?.length ? html`<div class="copy-part"><ul>${this._line("mdi:shield-check-outline", t("influx_keep_foreign"), n(p.foreign.length), p.foreign)}</ul></div>` : nothing}
          ${name || !p.points ? nothing
            : html`<details class="copy-more"><summary>${t("influx_keep_which")}</summary>
                <div class="muted small copy-names">${p.names.map(named).join(", ")}${p.entities > p.names.length ? ` ${t("plan_thin_more", { n: n(p.entities - p.names.length) })}` : ""}</div></details>`}
          <p class="muted small">${t("influx_keep_later")}</p>`,
      });
    }
  };
