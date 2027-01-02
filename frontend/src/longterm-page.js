// The page "Long-term data" inside Database: how InfluxDB and Grafana are doing on top,
// what goes to InfluxDB, and how it is set up. The parts live in influx-*.js and grafana-section.js.
import { html, nothing } from "lit";
import { number } from "./format.js";

const PAGE = "longterm";

/** @param {typeof import("./panel.js").PanelBase} Base */
export const LongtermPage = (Base) =>
  class extends Base {
    /** What needs a look there, by name. */
    _longtermBad() {
      const s = this._influx;
      const a = s?.connected && s.archive;
      return [
        ...(this._influxBad ? ["InfluxDB"] : []),
        ...(a && a.on && (a.error || a.problems) ? [this.t("arch_title")] : []),
        ...(this._grafana?.influx && !this._grafanaWithInflux && this._grafanaBad ? ["Grafana"] : []),
      ];
    }

    /** Whether its line is a warning: something is wrong, or a setup stopped halfway. */
    _longtermWarns() {
      const s = this._influx;
      const g = this._grafana;
      if (!s) return false;
      return this._longtermBad().length > 0 || (s.setup ? !s.setup_running : !!g?.job && !g.running);
    }

    /** The way there from the Database tab: how it is doing, in one line. */
    _longtermLine() {
      const t = this.t;
      const s = this._influx;
      if (!s) return nothing;
      const g = this._grafana;
      const bad = this._longtermBad();
      const at = s.setup ? { name: "InfluxDB", on: s.setup_running } : g?.job ? { name: "Grafana", on: g.running } : null;
      // the server deleting by itself may be meant so: said, and a warning only where the copy would lose values
      const keeps = this._influxServerDays ? ` (${t("influx_kept", { time: t("days", { n: number(this._influxServerDays, this.lang) }) })})` : "";
      const sub = at && (at.on || !bad.length)
        ? t(at.on ? "setup_at_work" : "setup_stopped", { name: at.name })
        : bad.length
        ? `${bad.join(", ")}: ${t("influx_problem")}`
        : s.connected
        ? [`InfluxDB${keeps}`, ...(s.archive?.on ? [t("arch_title")] : []), ...(g?.ready ? ["Grafana"] : [])].join(" · ")
        : /** @type {any} */ (s.yaml)?.connection === "no_address" ? `InfluxDB: ${t("influx_state_open")}` : t("long_offer");
      const warn = this._longtermWarns();
      return html`<button class="ov-row set-link ${warn ? "warn" : ""}" id="to-longterm" @click=${() => this._openLongterm()}>
        <ha-icon icon="mdi:database-clock-outline"></ha-icon>
        <span class="txt"><span class="name">${t("long_title")}</span>
          <span class="small ${warn ? "warn-text" : "muted"}">${warn ? html`<ha-icon icon="mdi:alert"></ha-icon>` : nothing}${sub}</span></span>
        <span class="go" aria-hidden="true">›</span></button>`;
    }

    async _openLongterm() {
      this._setTab("database", true, PAGE);
      await this.updateComplete;
      window.scrollTo(0, 0);
      this.renderRoot.getElementById("longterm-title")?.focus({ preventScroll: true });
    }

    async _leaveLongterm() {
      this._setTab("database");
      await this.updateComplete;
      const line = this.renderRoot.getElementById("to-longterm");
      line?.scrollIntoView({ block: "center" });
      line?.focus({ preventScroll: true });
    }

    _renderLongterm() {
      const t = this.t;
      const s = this._influx;
      return html`<button class="linklike page-back" @click=${() => this._leaveLongterm()}><span aria-hidden="true">‹</span> ${t("tab_database")}</button>
        <h1 class="page-title" id="longterm-title" tabindex="-1">${t("long_title")}</h1>
        <p class="muted page-about">${t("long_about")}</p>
        ${s
          ? this._renderInflux()
          : this._influxLoading
          ? html`<div class="card"><div class="center"><span class="spinner"></span></div></div>`
          : html`<div class="card">${this._influxUnread(() => this._loadInflux(true))}</div>`}`;
    }

    /** Connected: the state with its pictures, what is sent, and the setup. */
    _longtermOn(s) {
      const t = this.t;
      const r = this._grafana?.ready;
      const grafana = !!r && !r.error && !r.moved;
      const a = s.archive;
      return html`<section class="card long-state" aria-label=${t("long_title")}>
          ${this._influxHead(s)}
          ${this._influxAlerts(s)}
          ${this._grafanaFlow(!this._influxDown, grafana)}
          ${this._influxSpans(s.server, s.copy)}
          ${this._influxSize(s)}
          ${grafana ? html`${this._grafanaChart(r)}<button class="btn ${this._influxDown ? "" : "primary"} long-open" @click=${() => this._grafanaOpen(r.entity)}>${t("graf_open")}</button>` : nothing}
        </section>
        ${this._refusedNotice()}
        <div class="long-two">
          <section class="card all-settings" aria-labelledby="long-sends"><h2 id="long-sends">${t("influx_choose_title")}</h2>
            ${this._influxValuesLine(s)}
            ${this._influxCopyLine(s)}
            ${a ? this._renderArchive() : nothing}
          </section>
          <section class="card all-settings" aria-labelledby="long-setup"><h2 id="long-setup">${t("long_setup")}</h2>
            ${this._influxKeepLine(s)}
            ${this._influxSetup(s)}
            ${this._renderGrafana()}
          </section>
        </div>`;
    }

    /** The list of entities is not to be read, by Home Assistant or by this page. */
    get _influxListWrong() {
      const list = this._influxList;
      return list ? ["unreadable", "refused"].includes(list.state) : !!this._influxListFailed;
    }

    /** Which entities are sent: how many, and below the list and the smaller way to send. */
    _influxValuesLine(s) {
      const t = this.t;
      const list = this._influxList;
      const wrong = !!list && this._influxListWrong;
      const count = (n) => number(n, this.lang);
      return this._section("influx-list", {
        title: t("long_values"),
        icon: "mdi:format-list-checks",
        sub: this._influxListWrong ? t("influx_problem") : list?.total ? `${count(list.sent)} ${t("influx_of_all", { total: count(list.total) })}` : "",
        warn: this._influxListWrong,
        fold: true,
        open: wrong,
      }, () => html`${list || this._influxListFailed ? this._renderInfluxList(s) : html`<p class="muted small"><span class="spinner"></span></p>`}${this._influxSparse(s)}`);
    }

    _influxCopyLine(s) {
      const { copy } = s;
      const { kind, state } = this._influxState(copy);
      // it does not shut in front of someone who watches it finish
      if (copy.on && (copy.running || copy.error)) this._influxCopyOpen = true;
      return this._section("influx-copy", {
        title: this.t("influx_copy_fold"),
        icon: "mdi:chart-box-outline",
        sub: state,
        warn: kind === "bad",
        fold: true,
        open: !!this._influxCopyOpen,
        state: copy.on && copy.error && !copy.running ? "error" : "",
      }, () => this._influxCopy(s));
    }
  };
