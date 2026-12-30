// Charts of the long-term data (grafana.py): find or install Grafana, set it up, show its dashboard.
import { html, nothing } from "lit";
import { live } from "lit/directives/live.js";
import { bytes, number } from "./format.js";

// the dashboard Storage Manager creates, and its chart shown on the page (grafana_dashboard.py)
const BOARD = "storage_manager";
const CHART = 3;
const WORDS = ["title", "entity", "last", "values", "long", "mean", "highest", "lowest", "used", "value", "states"];
// how often a setup at work is asked how far it is
const LOOK = 2000;
// Home Assistant's session for an app's page ends after a while without this
const KEEP_SESSION = 60000;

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
      this._grafana = status;
      if (status.ready && !status.ready.error) this._grafanaAt = undefined;
      if (status.running) this._lookAgain(() => this._loadGrafana());
      else if (status.ready?.app && !status.ready.error) this._grafanaOpenPage(status.ready.app);
    }

    /** A setup goes on in the background: its state comes again until it has ended. */
    _lookAgain(load) {
      clearTimeout(this._setupLook);
      if (this.isConnected) this._setupLook = setTimeout(load, LOOK);
    }

    // ------------------------------------------------- shared with InfluxDB

    /** The steps of a setup: done, at work, failed, still to come. */
    _setupSteps(name, job, running, again) {
      const t = this.t;
      const at = job.steps.indexOf(job.step);
      return html`<div class="setup-run">
        <b role="status">${t(running ? "setup_at_work" : "setup_stopped", { name })}</b>
        <ol>${job.steps.map((step, i) => {
          const state = i < at ? "done" : i > at ? "open" : running ? "now" : "bad";
          const icon = { done: "mdi:check-circle", open: "mdi:circle-outline", now: "mdi:progress-clock", bad: "mdi:alert-circle" }[state];
          return html`<li class=${state} aria-current=${state === "now" ? "step" : nothing}><ha-icon icon=${icon}></ha-icon><span>${t(`setup_step_${step}`)}</span></li>`;
        })}</ol>
        ${running
          ? html`<p class="muted small">${t("setup_leave")}</p>`
          : html`<div class="banner"><ha-icon icon="mdi:alert-outline"></ha-icon><div class="txt">${this._errorText({ message: job.error })}</div></div>${again}`}
      </div>`;
    }

    _setupFound(icon, title, about, cls = "") {
      return html`<div class="influx-head setup-found ${cls}"><ha-icon icon=${icon}></ha-icon>
        <div><b>${title}</b><span class="muted small">${about}</span></div></div>`;
    }

    _setupLine(icon, title, about, end = nothing) {
      return html`<li><ha-icon icon=${icon}></ha-icon><span class="what">${title}<span class="muted small">${about}</span></span>${end}</li>`;
    }

    /** One of two ways on: a frame with a title, a short text and what to do. */
    _setupWay(icon, title, text, body) {
      return html`<div class="setup-way"><h3><ha-icon icon=${icon}></ha-icon>${title}</h3>
        ${text ? html`<p class="muted small">${text}</p>` : nothing}${body}</div>`;
    }

    // ------------------------------------------------------------ section

    _renderGrafana() {
      const t = this.t;
      const g = this._grafana;
      if (!g) return nothing;
      const bad = g.influx && g.ready && (g.ready.error || g.ready.moved);
      return this._section(
        "grafana",
        {
          title: t("graf_title"),
          badge: bad || (g.job && !g.running) ? html`<span class="tag warn">${t("influx_problem")}</span>` : nothing,
          fold: true,
          open: !!(g.ready || g.job),
        },
        () => (!g.influx ? this._grafanaFirst() : g.job ? this._grafanaJob(g) : g.ready && !["gone", "off"].includes(g.ready.error) ? this._grafanaOn(g.ready) : this._grafanaOff(g))
      );
    }

    _grafanaFlow(influx, grafana) {
      const end = (icon, name, on = true) => html`<div class="end ${on ? "" : "off"}"><ha-icon icon=${icon}></ha-icon><b>${name}</b></div>`;
      const link = (on) => html`<i class=${on ? "on" : ""} aria-hidden="true"></i>`;
      return html`<div class="graf-flow">${end("mdi:home-assistant", "Home Assistant")}${link(influx)}${end("mdi:database", "InfluxDB", influx)}${link(grafana)}${end("mdi:chart-line", "Grafana", grafana)}</div>`;
    }

    _grafanaFirst() {
      const t = this.t;
      return html`<p>${t("graf_intro")}</p>${this._grafanaFlow(false, false)}
        <p>${t("graf_influx_first")}</p>
        <button class="btn" @click=${() => this._goTo("influx")}>${t("graf_to_influx")}</button>`;
    }

    _grafanaJob(g) {
      // after a reload: the app needs nothing entered. A password is not kept, it is asked for again
      const last = this._grafanaLast === undefined && g.job.steps.includes("start") ? { install: true } : this._grafanaLast;
      const again = html`${last ? html`<button class="btn primary graf-again" ?disabled=${!!this._working} @click=${() => this._grafanaSetUp(last)}>${this.t("influx_retry")}</button>` : nothing}
        <button class=${last ? "linklike" : "btn primary"} @click=${() => { this._grafana = { ...g, job: null }; }}>${this.t("graf_other_way")}</button>`;
      return html`${this._grafanaFlow(true, false)}${this._setupSteps("Grafana", g.job, g.running, again)}`;
    }

    /** Found, to be installed, or somewhere else: one main action each. */
    _grafanaOff(g) {
      const t = this.t;
      const { app, other, can_install, free } = g.found || {};
      const gone = g.ready?.error === "gone" ? html`<div class="banner"><ha-icon icon="mdi:alert-outline"></ha-icon><div class="txt">${t("graf_gone")}</div></div>` : nothing;
      const known = this._grafanaAt || other;
      let body;
      if (known && !known.signed_in) body = this._grafanaSignIn(known, app);
      else if (app) body = this._grafanaApp(g, app, other);
      else {
        body = html`${this._setupFound("mdi:magnify", t("graf_none"), t(g.supervised ? "graf_none_text" : "graf_none_text_host"), "plain")}
          ${can_install
            ? this._setupWay("mdi:download", t("setup_new"), t("setup_new_text", { size: bytes(3 * 1024 ** 3, this.lang), free: free == null ? "–" : bytes(free, this.lang) }),
                html`${this._grafanaCopyLine(g)}${this._grafanaRights()}
                  <button class="btn primary graf-install" ?disabled=${!!this._working} @click=${() => this._grafanaSetUp({ install: true })}>${t("setup_install")}</button>`)
            : nothing}
          ${this._setupWay("mdi:lan-connect", t("setup_have"), can_install ? "" : t("graf_no_apps"), this._grafanaAddress(!can_install))}`;
      }
      return html`<p>${t("graf_intro")}</p>${this._grafanaFlow(true, false)}${gone}${body}`;
    }

    _grafanaApp(g, app, other) {
      const t = this.t;
      const boards = other?.dashboards || 0;
      const n = number(boards, this.lang);
      const about = [`${app.name} ${app.version || ""}`.trim(), t(app.started ? "graf_runs" : "graf_stopped"), ...(other ? [t("graf_boards", { n })] : [])].join(" · ");
      return html`${this._setupFound(app.started ? "mdi:check-circle" : "mdi:pause-circle", t("graf_found"), about, app.started ? "" : "plain")}
        <b class="influx-cap">${t("graf_comes")}</b>
        <ul class="setup-list">
          ${this._setupLine("mdi:database-outline", t("graf_source"), other?.source ? t("graf_source_there", { name: other.source }) : t("graf_source_new"))}
          ${this._setupLine("mdi:view-dashboard-outline", t("graf_board", { name: t("graf_w_title") }), t("graf_board_text"))}
        </ul>
        ${this._grafanaCopyLine(g)}
        ${other?.source ? nothing : this._grafanaRights()}
        <p class="muted small">${boards ? `${t("graf_boards_stay", { n })} ` : ""}${t("graf_no_sign_in")}</p>
        <button class="btn primary graf-setup" ?disabled=${!!this._working} @click=${() => this._grafanaSetUp({})}>${t(app.started ? "graf_create" : "setup_start_app")}</button>`;
    }

    /** Only while the copy is off: it is what fills the years before today. */
    _grafanaCopyLine(g) {
      if (g.copy) return nothing;
      const on = this._grafanaCopy ?? true;
      return html`<label class="setup-copy switch-line"><ha-icon icon="mdi:chart-bell-curve"></ha-icon>
        <span class="what">${this.t("graf_copy")}<span class="muted small">${this.t(on ? "graf_copy_on" : "graf_copy_off")}</span></span>
        <input type="checkbox" role="switch" .checked=${live(on)} @change=${(e) => (this._grafanaCopy = e.target.checked)} /></label>`;
    }

    /** What the new data source may do, before the button that makes it. */
    _grafanaRights() {
      return html`<p class="influx-made graf-rights"><ha-icon icon="mdi:shield-key-outline"></ha-icon><span>${this.t(this._grafana.read_only ? "graf_rights_read" : "graf_rights")}</span></p>`;
    }

    _grafanaAddress(main) {
      const t = this.t;
      const d = (this._grafanaAsked ??= { url: "http://", verify_ssl: true });
      const empty = !d.url.trim() || /^https?:\/*$/.test(d.url.trim());
      return html`<form @submit=${(e) => { e.preventDefault(); if (!empty) this._grafanaProbe(d); }}>
        ${this._grafanaField(d, "url", t("influx_url"))}
        ${d.url.trim().startsWith("https:")
          ? html`<label class="setup-daily"><input type="checkbox" .checked=${d.verify_ssl} @change=${(e) => (d.verify_ssl = e.target.checked)} /><span>${t("influx_verify")}</span></label>`
          : nothing}
        <div aria-live="assertive">${d.error ? html`<p class="warn-text">${d.error}</p>` : nothing}</div>
        <button class="btn ${main ? "primary" : ""} graf-connect" ?disabled=${!!this._working || empty}>${t("influx_connect")}</button></form>`;
    }

    _grafanaField(d, key, label, type = "text") {
      return html`<label class="field influx-field"><span>${label}</span>
        <input type=${type} name=${key} autocomplete="off" autocapitalize="none" spellcheck="false" .value=${live(d[key] || "")}
          @input=${(e) => { d[key] = e.target.value; this.requestUpdate(); }} /></label>`;
    }

    async _grafanaProbe(d) {
      this._working = "grafana";
      d.error = undefined;
      try {
        this._grafanaAt = { ...(await this._ws("grafana_probe", { url: d.url, verify_ssl: d.verify_ssl })), verify_ssl: d.verify_ssl, entered: true };
      } catch (err) {
        d.error = this._errorText(err);
      } finally {
        this._working = null;
      }
      await this.updateComplete;
      this.renderRoot.querySelector(".graf-sign-in input")?.focus();
    }

    /** Signed in to once, with a name or a token. */
    _grafanaSignIn(at, app) {
      const t = this.t;
      const d = (this._grafanaSign ??= { username: "admin", password: "", token: "", by_token: false });
      const ready = d.by_token ? d.token.trim() : d.username.trim() && d.password;
      const send = async (e) => {
        e.preventDefault();
        if (!ready) return;
        const sign = d.by_token ? { token: d.token.trim() } : { username: d.username.trim(), password: d.password };
        // the app is known by its name, not by an address
        const where = app && !at.entered ? {} : { url: at.url, verify_ssl: at.verify_ssl ?? true };
        d.error = await this._grafanaSetUp({ ...where, ...sign }, true);
        if (!d.error) this._grafanaSign = undefined;
        this.requestUpdate();
      };
      return html`${this._setupFound("mdi:check-circle", t("graf_found"), [...(at.version ? [t("graf_version", { version: at.version })] : []), app && !at.entered ? app.name : at.url].join(" · "))}
        <form class="graf-sign-in" @submit=${send}><b class="influx-cap">${t("graf_sign_in_once")}</b>
          <p class="muted small">${t(d.by_token ? "graf_token_text" : "graf_sign_in_text")}</p>
          ${d.by_token
            ? this._grafanaField(d, "token", t("influx_token"), "password")
            : html`${this._grafanaField(d, "username", t("influx_username"))}${this._grafanaField(d, "password", t("influx_password"), "password")}`}
          <p><button type="button" class="linklike small" @click=${() => { d.by_token = !d.by_token; d.error = undefined; this.requestUpdate(); }}>${t(d.by_token ? "graf_with_name" : "graf_with_token")}</button></p>
          ${this._grafanaCopyLine(this._grafana)}${this._grafanaRights()}
          <div aria-live="assertive">${d.error ? html`<p class="warn-text">${d.error}</p>` : nothing}</div>
          <button class="btn primary" ?disabled=${!!this._working || !ready}>${t("graf_sign_in")}</button>
          ${at.entered ? html`<button type="button" class="linklike" @click=${() => { this._grafanaAt = undefined; }}>${t("influx_back")}</button>` : nothing}</form>`;
    }

    /** Begin; the error as a text when asked for, else as a message. */
    async _grafanaSetUp(data, quiet = false) {
      this._working = "grafana";
      // repeated by one click, but without a password
      const { password, token, username, ...kept } = data;
      this._grafanaLast = password || token ? null : kept;
      const words = Object.fromEntries(WORDS.map((w) => [w, this.t(`graf_w_${w}`)]));
      try {
        this._grafanaSet(await this._ws("grafana_setup", { ...data, words, copy: !this._grafana.copy && (this._grafanaCopy ?? true) }));
        return undefined;
      } catch (err) {
        const text = this._errorText(err);
        if (!quiet) this._showToast(text);
        return text;
      } finally {
        this._working = null;
      }
    }

    // --------------------------------------------------------------- ready

    _grafanaOn(r) {
      const t = this.t;
      const head = r.error
        ? this._setupFound("mdi:alert-circle", t("graf_troubled"), this._errorText({ message: `grafana_${r.error}` }), "bad")
        : this._setupFound("mdi:check-circle", t("graf_on"), t(r.empty ? "graf_empty" : "graf_checked"));
      const page = this._grafanaPage;
      return html`${this._grafanaFlow(true, !r.error)}${head}
        ${r.moved ? html`<div class="banner"><ha-icon icon="mdi:alert-outline"></ha-icon><div class="txt">${t("graf_moved")}</div></div>` : nothing}
        ${!r.error && page
          ? html`<iframe class="graf-chart" title=${t("graf_w_long")} src=${this._grafanaUrl(`${page}/d-solo`, r.entity, `&panelId=${CHART}`)}></iframe>`
          : nothing}
        ${r.moved || r.error === "denied"
          ? html`<button class="btn primary graf-again" ?disabled=${!!this._working} @click=${() => this._grafanaRepair(r)}>${t("graf_set_up_again")}</button>`
          : r.error
          ? html`<button class="btn graf-look" ?disabled=${!!this._grafanaLoading} @click=${() => this._loadGrafana()}>${t("influx_look_again")}</button>`
          : html`<button class="btn primary graf-open" @click=${() => this._grafanaOpen(r.entity)}>${t("graf_open")}</button>`}
        <dl class="influx-facts">
          ${r.dashboards == null ? nothing : html`<div><dt>${t("graf_others")}</dt><dd>${number(r.dashboards, this.lang)}</dd></div>`}
          <div><dt>${t("graf_source")}</dt><dd>${r.source}</dd></div>
        </dl>
        <details class="more-hint"><summary class="small">${t("graf_details")}</summary>
          <dl class="influx-facts">
            <div><dt>${t("influx_url")}</dt><dd>${r.app ? html`<button class="linklike" @click=${() => this._navigate(`/config/app/${r.app}/info`)}>${t("influx_app_open")}</button>` : r.link}</dd></div>
            ${r.version ? html`<div><dt>${t("graf_version_label")}</dt><dd>${r.version}</dd></div>` : nothing}
          </dl>
          <p class="muted small">${t(r.app ? "graf_access_app" : "graf_access_own")} ${r.source_made ? t(r.read_only ? "graf_rights_read" : "graf_rights") : ""}</p></details>
        <p><button class="linklike graf-remove" ?disabled=${!!this._working} @click=${() => this._grafanaRemove(r)}>${t("graf_remove")}</button></p>`;
    }

    /** Set up again: the app needs nothing, another Grafana the sign-in. */
    _grafanaRepair(r) {
      if (r.app && r.error !== "denied") return this._grafanaSetUp({});
      this._grafanaAt = { url: r.link || r.url, version: r.version, signed_in: false, entered: !r.app };
      this._grafana = { ...this._grafana, ready: null, found: { app: r.app ? { slug: r.app, name: "Grafana", started: true } : null, other: null } };
      return undefined;
    }

    _grafanaRemove(r) {
      const t = this.t;
      const stays = [r.app ? "graf_stays_app" : "graf_stays_own", "graf_stays_source", "graf_stays_boards"];
      this._dialog = {
        title: t("graf_remove_title"),
        body: html`<p>${t("graf_remove_text")}</p><b>${t("graf_stays")}</b><ul>${stays.map((key) => html`<li>${t(key)}</li>`)}</ul>`,
        confirm: t("graf_remove"),
        action: async () => {
          this._working = "grafana";
          try {
            const status = await this._ws("grafana_remove");
            this._grafanaClose();
            this._grafanaSet(status);
            this._showToast(t(status.left ? "graf_removed_left" : "graf_removed"));
          } catch (err) {
            this._showToast(this._errorText(err));
          } finally {
            this._working = null;
          }
        },
      };
    }

    // ------------------------------------------------------------ opening

    /** An address of our dashboard, in the look of the panel, with the entity chosen. */
    _grafanaUrl(start, entity, more = "") {
      const name = encodeURIComponent((entity || "").split(".").pop());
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

    /** In the entity's sheet: all its years, where Grafana shows them. */
    _grafanaOf(entityId) {
      const g = this._grafana;
      if (!g?.influx || !g.ready || g.ready.error) return nothing;
      // from the first hour InfluxDB has; version 3 cannot read that much at once
      const since = String(this._influx?.server?.version || "").startsWith("3") ? null : this._influx?.copy?.since;
      const more = since ? `&from=${Math.floor(since) * 1000}&to=now` : "";
      return html`<p><button class="linklike graf-entity" @click=${() => this._grafanaOpen(entityId, more)}><ha-icon icon="mdi:chart-line"></ha-icon> ${this.t(since ? "graf_entity" : "graf_open")} <span aria-hidden="true">›</span></button></p>`;
    }

    /** One line in the dialog of a deletion in InfluxDB. */
    _grafanaReads(reads) {
      if (!reads) return nothing;
      const n = (value) => number(value, this.lang);
      return html`<div class="copy-part"><ul>${this._line("mdi:chart-line", this.t("graf_reads"), n(reads.entities), reads.dashboards, reads.count)}</ul></div>`;
    }
  };
