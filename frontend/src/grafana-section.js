// Charts of the long-term data (grafana.py): find or install Grafana, set it up, show its dashboard.
import { html, nothing } from "lit";
import { number } from "./format.js";

// the dashboard Storage Manager creates, and its chart shown on the page (grafana_dashboard.py)
const BOARD = "storage_manager";
const CHART = 3;
// Home Assistant's session for an app's page ends after a while without this
const KEEP_SESSION = 60000;

/** @param {typeof import("./panel.js").PanelBase} Base */
export const GrafanaSection = (Base) =>
  class extends Base {
    /** The panel is left: nothing goes on asking. */
    _grafanaStop() {
      clearTimeout(this._setupLook);
      this._grafanaClose();
      clearInterval(this._grafanaKeeping);
      this._grafanaPage = undefined;
    }

    async _loadGrafana() {
      if (this._grafanaLoading) return;
      this._grafanaLoading = true;
      try {
        this._grafanaSet(await this._ws("grafana_status"));
      } catch {
        // the page works without the section; one shown already stays
      } finally {
        this._grafanaLoading = false;
      }
    }

    _grafanaSet(status) {
      const both = this._grafanaWithInflux;
      this._grafana = status;
      // begun in InfluxDB's place and ended in this one: the person comes along
      if (both && !this._grafanaWithInflux && this._page === "longterm" && !this._dialog && !this._detail) {
        const at = this.renderRoot.activeElement;
        if (!at || this.renderRoot.getElementById("sec-influx")?.contains(at)) this._goTo("grafana");
      }
      if (status.running) this._lookAgain();
      else if (status.ready?.app && !status.ready.error) this._grafanaOpenPage(status.ready.app);
    }

    /** Set up together with InfluxDB, and still at work: shown there. */
    get _grafanaWithInflux() {
      return !!(this._grafana?.running && this._grafana.job?.before?.length);
    }

    // ------------------------------------------------------------ section

    /** Whether something is wrong with it that the person should see. */
    get _grafanaBad() {
      const g = this._grafana;
      return !!(g?.ready?.error || g?.ready?.moved || (g?.job && !g.running));
    }

    _renderGrafana() {
      const t = this.t;
      const g = this._grafana;
      // it draws from InfluxDB: before that is connected, both are offered there
      if (!g?.influx || this._grafanaWithInflux) return nothing;
      const bad = this._grafanaBad;
      return this._section(
        "grafana",
        {
          title: t("graf_title"),
          icon: "mdi:chart-line",
          sub: bad ? t("influx_problem") : g.job ? t("setup_at_work", { name: "Grafana" }) : g.ready ? t("graf_on") : t("arch_off_state"),
          warn: bad,
          fold: true,
          open: !!(bad || g.job),
          state: bad ? "look" : "",
        },
        () => (g.job ? this._setupRun("grafana", g.job, g.running) : g.ready && !["gone", "off"].includes(g.ready.error) ? this._grafanaOn(g.ready) : this._grafanaOff(g))
      );
    }

    _grafanaFlow(influx, grafana) {
      const end = (icon, name, on = true) => html`<div class="end ${on ? "" : "off"}"><ha-icon icon=${icon}></ha-icon><b>${name}</b></div>`;
      const link = (on) => html`<i class=${on ? "on" : ""} aria-hidden="true"></i>`;
      return html`<div class="graf-flow">${end("mdi:home-assistant", "Home Assistant")}${link(influx)}${end("mdi:database", "InfluxDB", influx)}${link(grafana)}${end("mdi:chart-line", "Grafana", grafana)}</div>`;
    }

    /** Found, to be installed, or somewhere else; what is there of an earlier setup is said. */
    _grafanaOff(g) {
      const t = this.t;
      // not begun with, but not there any more: deleted in Grafana, or the app stopped or removed
      const gone = g.ready ? html`<div class="banner"><ha-icon icon="mdi:alert-outline"></ha-icon><div class="txt">${t(`graf_${g.ready.error}`)}</div></div>` : nothing;
      return html`<p>${t("graf_intro")}</p>${this._grafanaFlow(true, false)}${gone}${this._setupChoice(["grafana"])}`;
    }

    // --------------------------------------------------------------- ready

    /** Our chart of the app, right on the page. */
    _grafanaChart(r) {
      const page = this._grafanaPage;
      return page
        ? html`<iframe class="graf-chart" title=${this.t("graf_w_long")} src=${this._grafanaUrl(`${page}/d-solo`, r.entity, `&panelId=${CHART}`)}></iframe>`
        : nothing;
    }

    _grafanaOn(r) {
      const t = this.t;
      const head = r.error
        ? this._setupFound("mdi:alert-circle", t(r.error === "denied" ? "graf_refused" : "graf_troubled"), r.error === "denied" ? t("graf_refused_text") : this._errorText({ message: `grafana_${r.error}` }), "bad")
        : r.moved
        ? this._setupFound("mdi:alert-circle", t("graf_outdated"), t("graf_moved"), "bad")
        : this._setupFound("mdi:check-circle", t("graf_on"), t(r.empty ? "graf_empty" : "graf_checked"));
      return html`${head}
        ${r.moved || r.error === "denied"
          ? html`<button class="btn primary graf-again" ?disabled=${!!this._working} @click=${() => this._grafanaRepair(r)}>${t("graf_set_up_again")}</button>`
          : r.error
          ? html`<button class="btn graf-look" ?disabled=${!!this._grafanaLoading} @click=${() => this._loadGrafana()}>${t("influx_look_again")}</button>`
          : html`<button class="btn graf-open" @click=${() => this._grafanaOpen(r.entity)}>${t("graf_open")}</button>`}
        <dl class="influx-facts">
          <div><dt>${t("graf_others")}</dt><dd>${r.dashboards == null ? t("unknown") : number(r.dashboards, this.lang)}</dd></div>
          <div><dt>${t("graf_source")}</dt><dd>${r.source}</dd></div>
        </dl>
        <details class="more-hint"><summary class="small">${t("graf_details")}</summary>
          <dl class="influx-facts">
            <div><dt>${t("influx_url")}</dt><dd>${r.app ? html`<button class="linklike" @click=${() => this._navigate(`/config/app/${r.app}/info`)}>${t("influx_app_open")}</button>` : r.link}</dd></div>
            ${r.version ? html`<div><dt>${t("graf_version_label")}</dt><dd>${r.version}</dd></div>` : nothing}
          </dl>
          <p class="muted small">${t(`graf_access_${r.access || "none"}`)} ${t(!r.source_made ? "graf_rights_kept" : r.read_only ? "graf_rights_read" : "graf_rights")}</p></details>
        <p><button class="linklike graf-remove" ?disabled=${!!this._working} @click=${() => this._grafanaRemove(r)}>${t("graf_remove")}</button></p>`;
    }

    /** Set up again: the app needs nothing, another Grafana the sign-in. */
    _grafanaRepair(r) {
      if (r.app && r.error !== "denied") return this._setupSend(undefined, {});
      const at = { url: r.link || r.url, version: r.version };
      Object.assign(this._su.grafana, { way: r.app ? "found" : "have", url: r.app ? null : at.url, probe: at, denied: !!r.app });
      this._su.sign = true;
      this._grafana = { ...this._grafana, ready: null, found: /** @type {any} */ (r.app ? { app: { slug: r.app, name: "Grafana", started: true }, other: at } : { app: null, other: null }) };
      return undefined;
    }

    _grafanaRemove(r) {
      const t = this.t;
      const stays = [...(r.app ? ["graf_stays_app"] : r.access ? ["graf_stays_own"] : []), "graf_stays_source", "graf_stays_boards"];
      this._state.ask({
        title: t("graf_remove_title"),
        body: html`<p>${t("graf_remove_text")}</p><b>${t("graf_stays")}</b><ul>${stays.map((key) => html`<li>${t(key)}</li>`)}</ul>`,
        confirm: t("graf_remove"),
        action: async () => {
          this._state.begin("grafana");
          try {
            const status = await this._ws("grafana_remove");
            this._grafanaClose();
            this._grafanaSet(status);
            this._showToast(t(status.left ? "graf_removed_left" : "graf_removed"));
          } catch (err) {
            this._showToast(this._errorText(err));
          } finally {
            this._state.end();
          }
        },
      });
    }

    // ------------------------------------------------------------ opening

    /** An address of our dashboard, in the look of the panel, with the entity chosen. */
    _grafanaUrl(start, entity, more = "") {
      const name = encodeURIComponent((entity || this._grafana.ready.entity || "").split(".").pop());
      return `${start}/${BOARD}?var-entity=${name}&theme=${this.hass?.themes?.darkMode ? "dark" : "light"}${more}`;
    }

    /** The app's page inside Home Assistant: its address, and the session a browser needs for it. */
    async _grafanaOpenPage(slug) {
      if (this._grafanaPage || this._grafanaOpening) return;
      this._grafanaOpening = true;
      const ask = (endpoint, method = "get", data) => this.hass.callWS({ type: "supervisor/api", endpoint, method, ...(data ? { data } : {}) });
      try {
        const info = await ask(`/addons/${slug}/info`);
        const start = async () => {
          const { session } = await ask("/ingress/session", "post");
          document.cookie = `ingress_session=${session};path=/api/hassio_ingress/;SameSite=Strict${location.protocol === "https:" ? ";Secure" : ""}`;
          return session;
        };
        let session = await start();
        clearInterval(this._grafanaKeeping);
        this._grafanaKeeping = setInterval(async () => {
          try {
            await ask("/ingress/validate_session", "post", { session });
          } catch {
            session = await start().catch(() => session);
          }
        }, KEEP_SESSION);
        this._grafanaPage = (info.ingress_url || info.ingress_entry).replace(/\/$/, "");
      } catch {
        // no picture on the page; the button opens the app itself
      } finally {
        this._grafanaOpening = false;
      }
    }

    /** Our dashboard: of the app inside the panel, of another Grafana in a tab of its own. */
    async _grafanaOpen(entity, more = "") {
      const r = this._grafana.ready;
      if (!r.app) {
        window.open(this._grafanaUrl(`${r.link}/d`, entity, more), "_blank", "noopener");
        return;
      }
      if (!this._grafanaPage) await this._grafanaOpenPage(r.app);
      if (!this._grafanaPage) {
        this._navigate(`/app/${r.app}`);
        return;
      }
      this._grafanaShown = this._grafanaUrl(`${this._grafanaPage}/d`, entity, more);
      await this.updateComplete;
      this.renderRoot.querySelector("dialog.graf-view")?.showModal();
    }

    _grafanaClose() {
      this._grafanaShown = undefined;
    }

    _renderGrafanaView() {
      if (!this._grafanaShown) return nothing;
      const t = this.t;
      return html`<dialog class="graf-view" aria-label=${t("graf_w_title")} @close=${() => this._grafanaClose()}>
        <div class="graf-bar"><b>${t("graf_w_title")}</b><span class="spacer"></span>
          <button class="btn" @click=${() => this.renderRoot.querySelector("dialog.graf-view").close()}>${t("window_close")}</button></div>
        <iframe title=${t("graf_w_title")} src=${this._grafanaShown}></iframe></dialog>`;
    }

    /** The first hour InfluxDB can have: of the copied statistics or of the archive. */
    get _influxSince() {
      const all = [this._influx?.copy?.since, this._influx?.archive?.from].filter(Boolean);
      return all.length ? Math.min(...all) : null;
    }

    /** In the entity's sheet and the archive: all years of one, where Grafana shows them. */
    _grafanaOf(entityId) {
      const g = this._grafana;
      if (!g?.influx || !g.ready || g.ready.error) return nothing;
      // from the first hour InfluxDB has; version 3 cannot read that much at once
      const since = String(this._influx?.server?.version || "").startsWith("3") ? null : this._influxSince;
      const more = since ? `&from=${Math.floor(since) * 1000}&to=now` : "";
      return html`<p><button class="linklike graf-entity" @click=${() => this._grafanaOpen(entityId, more)}><ha-icon icon="mdi:chart-line"></ha-icon> ${this.t(since ? "graf_entity" : "graf_open")} <span aria-hidden="true">›</span></button></p>`;
    }

    /** One line in the dialog of a deletion in InfluxDB. */
    _grafanaReads(reads) {
      if (!reads) return nothing;
      const n = (value) => number(value, this.lang);
      return html`<div class="copy-part"><ul>${reads.entities ? this._line("mdi:chart-line", this.t("graf_reads"), n(reads.entities), reads.dashboards, reads.count) : nothing}
        ${reads.unknown ? this._warnLine(this.t("graf_reads_unknown")) : nothing}</ul></div>`;
    }
  };
