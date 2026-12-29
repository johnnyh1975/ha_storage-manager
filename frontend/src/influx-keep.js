// How long InfluxDB keeps values (influx_keep.py): the time for all on the Rules page, an entity's own in its sheet.
import { html, nothing } from "lit";
import { bytes, number } from "./format.js";

const DAY = 86400;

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
      return keeps ? Math.round(keeps / DAY) : null;
    }

    _influxTime(days) {
      const t = this.t;
      const n = days || this._influxServerDays;
      if (!n) return t("stats_ret_forever");
      if (n >= 365 && n % 365 === 0) return n === 365 ? t("stats_ret_year") : t("stats_ret_years", { n: n / 365 });
      return n === 180 ? t("stats_ret_months", { n: 6 }) : t("days", { n });
    }

    /** The choices; a longer time than the server's own would promise what it does not keep. */
    _influxTimes(chosen) {
      const most = this._influxServerDays;
      return this._influxKeeps.options.filter((n) => !most || n < most || n === chosen);
    }

    _influxKeepLadder() {
      const k = this._influxKeeps;
      if (!k) return [];
      const days = k.default || this._influxServerDays;
      return [{ key: "influx", label: this.t("influx_keep_ladder"), hours: days ? days * 24 : null, value: this._influxTime(k.default), go: "influx-keep", short: true }];
    }

    _renderInfluxKeep() {
      const t = this.t;
      const k = this._influxKeeps;
      if (!k) return nothing;
      const own = Object.entries(k.own);
      const chosen = this._influxKeepDraft === undefined ? k.default : this._influxKeepDraft;
      const busy = !!this._working || !!k.running;
      const count = own.length ? t("influx_keep_own", { n: number(own.length, this.lang) }) : "";
      const error = k.last?.error;
      const note = (icon, text, cls = "") => html`<p class="influx-made ${cls}" role="status"><ha-icon icon=${icon}></ha-icon><span>${text}</span></p>`;
      return this._section("influx-keep", {
        title: t("influx_keep_title"), fold: true, icon: "mdi:database-clock-outline", warn: k.paused || k.open || !!error,
        sub: [this._influxTime(k.default), count].filter(Boolean).join(", "),
      }, () => html`
        <label class="field influx-keep-all"><span>${t("influx_keep_all")}</span>
          <select ?disabled=${busy} @change=${(e) => { this._influxKeepDraft = e.target.value ? Number(e.target.value) : null; }}>
            <option value="" ?selected=${!chosen}>${this._influxTime(null)}</option>
            ${this._influxTimes(chosen).map((n) => html`<option value=${n} ?selected=${chosen === n}>${this._influxTime(n)}</option>`)}
          </select></label>
        <p class="muted small">${t("influx_keep_note")} ${t("influx_keep_single")}</p>
        ${this._influxServerDays ? note("mdi:information-outline", t("influx_keep_server", { n: number(this._influxServerDays, this.lang) })) : nothing}
        ${own.length
          ? html`<details class="copy-more"><summary>${count}</summary>
              ${own.map(([id, days]) => { const row = this._rowById(id); const name = row?.name || id; return html`<div class="list-row"><div>${row
                ? html`<button class="linklike" title=${id} @click=${() => this._openDetail(id, { at: "influx" })}>${name}</button>` : name}</div>
                <span class="muted">${this._influxTime(days)}</span></div>`; })}</details>`
          : nothing}
        ${k.running
          ? html`<p role="status"><span class="spinner"></span> ${t(`influx_keep_${k.running}`)}</p>`
          : k.paused ? note("mdi:pause-circle-outline", t("influx_keep_paused"), "warn-text")
          : error ? note("mdi:alert-outline", `${this._influxError(error)}${k.open && error !== "left" ? ` ${t("influx_keep_open")}` : ""}`, "warn-text")
          : k.open ? note("mdi:alert-outline", t("influx_keep_open"), "warn-text")
          : k.last?.points ? note("mdi:check", t(k.last.undo ? "influx_keep_done" : "influx_keep_done_final", { n: number(k.last.points, this.lang) }))
          : nothing}
        ${chosen === k.default && !k.paused
          ? nothing
          : html`<p><button class="btn primary" ?disabled=${busy}
              @click=${() => this._influxKeep(chosen === k.default ? {} : { default: chosen }, chosen)}>${t("influx_keep_preview")}</button></p>`}`);
    }

    /** In the sheet of an entity: one folded line, open when it has a time of its own. */
    _influxKeepOf(entityId) {
      const t = this.t;
      const k = this._influxKeeps;
      if (!k) return nothing;
      const own = k.own[entityId];
      const differs = own !== undefined;
      const time = this._influxTime(differs ? own : k.default);
      return html`<details class="copy-more" id="detail-influx" ?open=${differs}>
        <summary>${t(differs ? "influx_keep_differs" : "influx_keep_like", { time })}</summary>
        <select aria-label=${t("influx_keep_title")} ?disabled=${!!this._working || !!k.running}
          @change=${async (e) => {
            const { value } = e.target;
            const days = value === "" ? null : Number(value);
            // until it is confirmed, the page shows what applies
            e.target.value = differs ? String(own) : "";
            await this._influxKeep({ own: { [entityId]: days } }, days === null ? k.default : days);
          }}>
          <option value="" ?selected=${!differs}>${t("influx_keep_default", { time: this._influxTime(k.default) })}</option>
          ${this._influxTimes(own).map((n) => html`<option value=${n} ?selected=${own === n}>${this._influxTime(n)}</option>`)}
          <option value="0" ?selected=${own === 0}>${this._influxTime(0)}</option>
        </select></details>`;
    }

    /** Look first; nothing goes: saved at once. */
    async _influxKeep(change, days) {
      this._working = "influx";
      let p;
      try {
        p = await this._ws("influx_keep", { ...change, dry_run: true });
      } catch (err) {
        this._showToast(this._errorText(err));
        return;
      } finally {
        this._working = null;
      }
      if (p.points) this._influxKeepAsk(change, days, p);
      else await this._influxKeepSet(change, false);
    }

    async _influxKeepSet(change, final) {
      if (!(await this._influxDo("influx_keep", { ...change, final }))) return;
      this._influxKeepDraft = undefined;
      const { running, last } = this._influx.keep;
      if (!running) this._showToast(last?.error ? this._influxError(last.error) : this.t("influx_keep_saved"));
      this._loadOverview();
    }

    _influxKeepAsk(change, days, p) {
      const t = this.t;
      const n = (value) => number(value, this.lang);
      const size = (value) => bytes(value, this.lang);
      const final = !!p.no_undo;
      const known = p.bytes != null;
      const [name] = Object.keys(change.own || {});
      const kind = final ? "gone" : "undo";
      const icon = final ? "mdi:delete-forever-outline" : "mdi:undo-variant";
      const goes = t(final ? "copy_tile_gone" : "copy_tile_undo");
      this._yes = false;
      this._dialog = {
        title: Object.keys(change).length ? t("influx_keep_ask", { time: this._influxTime(days) }) : t("influx_keep_ask_again"),
        danger: final,
        disabled: final,
        wait: final ? t("copy_yes_wait") : undefined,
        confirm: t("influx_keep_do"),
        action: () => this._influxKeepSet(change, final),
        body: () => html`${name ? html`<p><b>${this._rowById(name)?.name || name}</b></p>` : nothing}
          <div class="copy-tiles">
            ${known ? this._tile(kind, icon, size(p.bytes), goes) : this._tile(kind, icon, n(p.points), `${t("influx_keep_values")}, ${goes}`)}
            ${name ? nothing : this._tile("", "mdi:shape-outline", n(p.entities), t("influx_keep_affected"))}</div>
          ${final ? this._gonePart(t("influx_keep_final"), [this._warnLine(t(`influx_keep_${p.no_undo}`))]) : nothing}
          ${known && p.size
            ? html`<div class="influx-bars">${this._influxBar(t("influx_today"), 1, size(p.size), "now")}
                ${this._influxBar(t("influx_then"), 1 - p.bytes / p.size, t("influx_about", { size: size(p.size - p.bytes) }), "less")}</div>`
            : nothing}
          ${p.uncovered
            ? html`<div class="copy-part"><ul>${this._line("mdi:alert-outline", t("influx_keep_uncovered"), n(p.uncovered), p.uncovered_names.map((id) => this._rowById(id)?.name || id), p.uncovered)}</ul></div>`
            : html`<p class="influx-made"><ha-icon icon="mdi:chart-line"></ha-icon><span>${t("influx_keep_covered")}</span></p>`}
          ${name ? nothing
            : html`<details class="copy-more"><summary>${t("influx_keep_which")}</summary>
                <div class="muted small copy-names">${p.names.map((id) => this._rowById(id)?.name || id).join(", ")}${p.entities > p.names.length ? ` ${t("plan_thin_more", { n: n(p.entities - p.names.length) })}` : ""}</div></details>`}
          <p class="muted small">${t("influx_keep_later")}</p>`,
      };
    }
  };
