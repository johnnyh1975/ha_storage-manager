// InfluxDB and Grafana set up in one go: each as an app, as found, or at an address of its own.
import { html, nothing } from "lit";
import { live } from "lit/directives/live.js";
import { bytes, list, number } from "./format.js";

// what the dashboard Storage Manager creates says (grafana_dashboard.py)
const WORDS = ["title", "entity", "last", "values", "long", "mean", "highest", "lowest", "used", "value", "states"];
// what the apps need on the disk, about
const NEEDS = { influx: 1024 ** 3, grafana: 3 * 1024 ** 3 };
const NAMES = { influx: "InfluxDB", grafana: "Grafana" };
const ICONS = { influx: "mdi:database", grafana: "mdi:chart-line" };
// how often a setup at work is asked how far it is
const LOOK = 2000;

const part = (username) => ({ way: null, url: null, verify_ssl: true, username, password: "", token: "", by_token: false, database: "home_assistant", probe: null, error: null, search: null });
const empty = (url) => !url.trim() || /^https?:\/*$/.test(url.trim());

export const LongtermSetup = (Base) =>
  class extends Base {
    /** What is chosen and entered; a password stays only until it is sent. */
    get _su() {
      return (this._setupState ??= { sign: false, copy: true, influx: part(""), grafana: part("admin") });
    }

    /** What there is to choose from for one of the two; `both`: they are set up in one go. */
    _setupOffer(kind, both) {
      const found = this._grafana?.found || {};
      const apps = this._influx?.apps || [];
      const app = kind === "influx" ? apps.find((a) => a.started) || apps[0] : found.app;
      const near = app ? null : kind === "influx" ? this._influx?.near : found.other;
      const can = !app && (kind === "influx" ? this._influx?.can_install : found.can_install);
      const ways = [...(app ? ["found"] : can ? ["app"] : []), "have"];
      if (kind === "grafana" && both) ways.splice(app ? ways.length : 0, 0, "none");
      const d = this._su[kind];
      const way = ways.includes(d.way) ? d.way : app ? "found" : near ? "have" : ways[0];
      const url = d.url ?? near?.url ?? "http://";
      // the InfluxDB app is signed in to by itself, the Grafana app with its standard sign-in
      const alone = kind === "influx" ? app?.alone : !found.other || found.other.signed_in;
      return { kind, app, near, ways, way, url, sign: way === "have" || (way === "found" && !alone) };
    }

    // ------------------------------------------------------------- choosing

    /** The page before anything is begun; `kinds`: what is still to be set up. */
    _setupChoice(kinds) {
      const t = this.t;
      const both = kinds.length > 1;
      const offers = kinds.map((kind) => this._setupOffer(kind, both));
      if (this._su.sign && offers.some((o) => o.sign)) return this._setupSignIn(offers);
      const need = offers.reduce((sum, o) => sum + (o.way === "app" ? NEEDS[o.kind] : 0), 0);
      const free = this._influx?.free ?? this._grafana?.found?.free;
      const grafana = offers.find((o) => o.kind === "grafana");
      const label = offers.some((o) => o.sign) ? "setup_to_sign_in" : need ? "setup_install" : offers.some((o) => o.app && !o.app.started) ? "setup_start_app" : "influx_setup";
      const wait = !!this._working || offers.some((o) => o.way === "have" && empty(o.url));
      return html`<form class="setup-form" @submit=${(e) => { e.preventDefault(); if (!wait) this._setupNext(offers); }}>
        ${offers.map((o) => this._setupPart(o, both))}
        ${this._setupCopyLine(both)}
        ${both || this._grafana?.found?.other?.source ? nothing : this._setupRights(grafana, null)}
        ${need ? html`<p class="muted small">${t("setup_need", { size: bytes(need, this.lang), free: free == null ? "–" : bytes(free, this.lang) })}</p>` : nothing}
        <button class="btn primary setup-main" ?disabled=${wait}>${this._working === "setup" ? html`<span class="spinner"></span> ` : nothing}${t(label)}</button></form>`;
    }

    _setupPart(o, both) {
      const t = this.t;
      const { kind, app, ways, way } = o;
      const d = this._su[kind];
      const text = {
        found: () => [t("setup_use_found"), this._setupAbout(o)],
        app: () => [t("setup_app"), t(`setup_app_${kind}`, { size: bytes(NEEDS[kind], this.lang) })],
        have: () => [t("setup_have"), way === "have" ? "" : t(app ? "setup_have_other" : "setup_have_text")],
        none: () => [t("setup_without"), t("setup_without_text")],
      };
      const choose = (value) => { d.way = value; d.error = null; this.requestUpdate(); };
      const option = (id) => {
        const [title, about] = text[id]();
        return html`<label class="setup-option"><input type="radio" name="setup-${kind}" value=${id} .checked=${live(way === id)} @change=${() => choose(id)} />
          <span>${title}${about ? html`<span class="muted small">${about}</span>` : nothing}</span></label>`;
      };
      return html`<div class="setup-way setup-part ${kind}" role="group" aria-labelledby="setup-${kind}">
        <h3 id="setup-${kind}"><ha-icon icon=${ICONS[kind]}></ha-icon>${NAMES[kind]}${kind === "grafana" && both ? html`<span class="muted small">${t("setup_optional")}</span>` : nothing}</h3>
        ${ways.map((id) => html`${ways.length > 1 ? option(id) : nothing}${id === "have" && way === "have" ? this._setupAddress(o, ways.length > 1) : nothing}`)}
        ${way === "found" && o.sign && !app.started
          ? html`<p class="small">${t("graf_stopped")}. <button type="button" class="linklike" @click=${() => this._navigate(`/config/app/${app.slug}/info`)}>${t("influx_app_open")}</button></p>`
          : nothing}
        ${way !== "have" && d.error ? html`<p class="warn-text" role="alert">${d.error}</p>` : nothing}</div>`;
    }

    /** The app that was found: version, whether it runs, and what stays there. */
    _setupAbout({ kind, app, sign }) {
      const t = this.t;
      const boards = kind === "grafana" && this._grafana.found.other?.dashboards;
      return [
        t("setup_app_name", { name: app.name, version: app.version || "" }).trim(),
        t(app.started ? "graf_runs" : "graf_stopped"),
        boards ? t("setup_boards_stay", { n: number(boards, this.lang) }) : t(sign ? "setup_with_sign_in" : "setup_no_password"),
      ].join(" · ");
    }

    _setupAddress({ kind, near, url }, inset) {
      const t = this.t;
      const d = this._su[kind];
      const s = d.search;
      const found = s?.found || (near && !s ? [near] : []);
      const pick = (value) => { d.url = value; d.error = null; this.requestUpdate(); };
      const row = (f) => {
        const where = new URL(f.url).host;
        const about = [`${NAMES[kind]} ${f.version || ""}`.trim(), ...(f.name ? [where] : [])].join(" · ");
        return html`<label class="setup-option"><input type="radio" name="search-${kind}" .checked=${live(url === f.url)} @change=${() => pick(f.url)} />
          <span>${f.name || where}<span class="muted small">${about}</span></span></label>`;
      };
      return html`<div class="setup-address ${inset ? "inset" : ""}">
        ${this._setupField({ url }, "url", t("influx_url"), { change: pick })}
        ${url.trim().startsWith("https:")
          ? html`<label class="setup-daily"><input type="checkbox" .checked=${live(d.verify_ssl)} @change=${(e) => (d.verify_ssl = e.target.checked)} /><span>${t("influx_verify")}</span></label>`
          : nothing}
        <div aria-live="assertive">${d.error ? html`<p class="warn-text">${d.error}</p>` : nothing}</div>
        <div role="status" class="small">${s?.busy
          ? html`<span class="spinner"></span> ${t("search_busy")}`
          : s?.error || (found.length ? t("search_found", { n: number(found.length, this.lang) }) : s ? t("search_none", { from: s.from, to: s.to, ports: list(s.ports.map(String), this.lang) }) : nothing)}</div>
        ${found.map(row)}
        ${s?.busy ? nothing : html`<button type="button" class="linklike setup-search" @click=${() => this._setupSearch(kind)}><ha-icon icon="mdi:magnify"></ha-icon> ${t("search_start")}</button>`}</div>`;
    }

    async _setupSearch(kind) {
      const d = this._su[kind];
      d.search = { busy: true };
      this.requestUpdate();
      try {
        d.search = await this._ws("network_search", { what: kind });
        // the only one is the one that is meant
        if (d.search.found.length === 1 && empty(d.url ?? "")) d.url = d.search.found[0].url;
      } catch (err) {
        d.search = { error: this._errorText(err) };
      }
      this.requestUpdate();
    }

    /** In one go the copy is always asked for; later only while it is off. */
    _setupCopyLine(both) {
      if (!both && this._grafana.copy) return nothing;
      const { copy } = this._su;
      const why = both ? (copy ? "influx_copy_why" : "influx_copy_without") : copy ? "graf_copy_on" : "graf_copy_off";
      return html`<label class="setup-copy switch-line"><ha-icon icon="mdi:chart-bell-curve"></ha-icon>
        <span class="what">${this.t("graf_copy")}<span class="muted small">${this.t(why)}</span></span>
        <input type="checkbox" role="switch" .checked=${live(copy)} @change=${(e) => { this._su.copy = e.target.checked; this.requestUpdate(); }} /></label>`;
    }

    /** What Grafana may do in InfluxDB, before the button that makes it so. */
    _setupRights(grafana, influx) {
      if (!grafana || grafana.way === "none") return nothing;
      const { major, needs } = (influx?.sign && this._su.influx.probe) || {};
      // the app with its sign-in switched off knows no users
      const reads = influx ? (!influx.sign && influx.app?.auth !== false) || (major === 1 && needs === "password") || (major === 2 && needs === "new") : this._grafana.read_only;
      return html`<p class="influx-made graf-rights"><ha-icon icon="mdi:shield-key-outline"></ha-icon><span>${this.t(reads ? "graf_rights_read" : major === 2 ? "graf_rights_token" : "graf_rights")}${grafana.way === "app" ? "" : ` ${this.t("graf_rights_there")}`}</span></p>`;
    }

    /** A text field; `d` holds what is entered. */
    _setupField(d, key, label, { type = "text", hint, auto = "off", change = (value) => { d[key] = value; this.requestUpdate(); } } = {}) {
      return html`<label class="field influx-field"><span>${label}</span>
        <input type=${type} name=${key} autocomplete=${auto} autocapitalize="none" spellcheck="false" .value=${live(d[key])} @input=${(e) => change(e.target.value)} />
        ${hint ? html`<span class="muted small">${hint}</span>` : nothing}</label>`;
    }

    // ----------------------------------------------------------- signing in

    /** Who answers there decides what is asked for next; apps alone begin at once. */
    async _setupNext(offers) {
      const sign = offers.filter((o) => o.sign);
      if (!sign.length) return this._setupGo(offers);
      this._working = "setup";
      const answers = await Promise.all(
        sign.map(async ({ kind, way, url, app }) => {
          const d = this._su[kind];
          d.error = null;
          try {
            // the Grafana app is known already, only its sign-in is another one
            d.probe = way === "found" && kind === "grafana" ? this._grafana.found.other : await this._ws(`${kind}_probe`, { url: way === "found" ? app.url : url, verify_ssl: way === "found" || d.verify_ssl });
            return true;
          } catch (err) {
            d.error = this._errorText(err);
            return false;
          }
        })
      );
      this._working = null;
      this._su.sign = answers.every(Boolean);
      this.requestUpdate();
      await this.updateComplete;
      const fields = [...this.renderRoot.querySelectorAll(".setup-sign .field input, .setup-sign .setup-main")];
      if (this._su.sign) (fields.find((el) => el.name !== "database" && !el.value) || fields[0])?.focus();
      return undefined;
    }

    _setupSignIn(offers) {
      const t = this.t;
      const sign = offers.filter((o) => o.sign);
      const of = (kind) => offers.find((o) => o.kind === kind);
      const ready = sign.every(({ kind }) => this._setupSigned(kind));
      const back = () => { this._su.sign = false; this.requestUpdate(); };
      return html`<form class="setup-form setup-sign" @submit=${(e) => { e.preventDefault(); if (ready && !this._working) this._setupGo(offers); }}>
        <b class="influx-cap">${t("graf_sign_in_once")}</b><p class="muted small">${t("setup_sign_in_text")}</p>
        ${sign.map((o) => this._setupSignPart(o))}
        ${this._setupRights(of("grafana"), of("influx"))}
        <button class="btn primary setup-main" ?disabled=${!!this._working || !ready}>${this._working === "setup" ? html`<span class="spinner"></span> ` : nothing}${t("influx_setup")}</button>
        <p><button type="button" class="linklike setup-return" @click=${back}>${t("setup_return")}</button></p></form>`;
    }

    _setupSigned(kind) {
      const d = this._su[kind];
      const needs = this._setupAsks(kind);
      if (kind === "influx" && !d.database.trim()) return false;
      return needs === "nothing" || (needs === "token" ? !!d.token.trim() : !!(d.username.trim() && d.password));
    }

    /** nothing, password, new (the first user of version 2) or token. */
    _setupAsks(kind) {
      const d = this._su[kind];
      return kind === "influx" ? d.probe.needs : d.by_token ? "token" : "password";
    }

    _setupSignPart({ kind, way, app }) {
      const t = this.t;
      const d = this._su[kind];
      const needs = this._setupAsks(kind);
      const { version, major, url } = d.probe;
      const about = [...(version ? [t("graf_version", { version })] : []), way === "found" ? t("setup_app_name", { name: app.name, version: "" }).trim() : url.replace(/^http:\/\//, "")].join(" · ");
      const said = kind === "grafana" ? (d.by_token ? "graf_token_text" : null) : needs === "password" ? null : `influx_needs_${needs}`;
      const hint = kind === "influx" ? t(major === 3 ? "influx_token_hint_3" : "influx_token_hint") : undefined;
      return html`<div class="setup-way setup-part ${kind}" role="group" aria-labelledby="sign-${kind}">
        <h3 id="sign-${kind}"><ha-icon class="good" icon="mdi:check-circle"></ha-icon>${t(kind === "influx" ? "influx_app_found" : "graf_found")}</h3><p class="muted small">${about}</p>
        ${said ? html`<p class="small">${t(said)}</p>` : nothing}${major === 3 ? html`<p class="small">${t("influx_v3")}</p>` : nothing}
        ${needs === "token"
          ? this._setupField(d, "token", t("influx_token"), { type: "password", hint })
          : needs === "nothing"
          ? nothing
          : html`${this._setupField(d, "username", t("setup_admin"))}
              ${this._setupField(d, "password", t("influx_password"), { type: "password", auto: needs === "new" ? "new-password" : "off", hint: needs === "new" ? t("influx_password_hint") : undefined })}`}
        ${kind === "grafana"
          ? html`<p><button type="button" class="linklike small" @click=${() => { d.by_token = !d.by_token; d.error = null; this.requestUpdate(); }}>${t(d.by_token ? "graf_with_name" : "graf_with_token")}</button></p>`
          : html`<details class="small-apps"><summary>${t("influx_database")}: ${d.database}</summary>
              ${this._setupField(d, "database", t("influx_database"), { hint: t("influx_database_hint") })}</details>`}
        <div aria-live="assertive">${d.error ? html`<p class="warn-text">${d.error}</p>` : nothing}</div></div>`;
    }

    // ------------------------------------------------------------- at work

    /** What the server is asked for one of the two. */
    _setupAsked({ kind, way, sign, app }) {
      const d = this._su[kind];
      const asked = { install: way === "app" };
      if (!sign) return asked;
      // the Grafana app is known by its name, not by an address
      if (way === "have" || kind === "influx") Object.assign(asked, { url: way === "found" ? app.url : d.probe.url, verify_ssl: way === "found" || d.verify_ssl });
      if (kind === "influx") asked.database = d.database;
      const needs = this._setupAsks(kind);
      return { ...asked, ...(needs === "token" ? { token: d.token.trim() } : needs === "nothing" ? {} : { username: d.username.trim(), password: d.password }) };
    }

    _setupGo(offers) {
      const { influx, grafana } = Object.fromEntries(offers.filter((o) => o.way !== "none").map((o) => [o.kind, this._setupAsked(o)]));
      return this._setupSend(influx, grafana, offers.some((o) => o.sign));
    }

    async _setupSend(influx, grafana, signed = false) {
      this._working = "setup";
      const { copy } = this._su;
      const words = Object.fromEntries(WORDS.map((w) => [w, this.t(`graf_w_${w}`)]));
      const charts = grafana && { ...grafana, words };
      this._su.influx.error = this._su.grafana.error = null;
      try {
        if (influx) this._influx = await this._ws("influx_setup", { ...influx, copy, ...(charts ? { grafana: charts } : {}) });
        else this._grafanaSet(await this._ws("grafana_setup", { ...charts, copy: !this._grafana.copy && copy }));
        // begun: what was entered is not needed any more, and not kept
        this._setupState = undefined;
        this._setupLast = signed ? null : { influx, grafana };
        if (influx) this._lookAgain();
      } catch (err) {
        const text = this._errorText(err);
        if (signed) this._su[String(err.message).startsWith("grafana_") || !influx ? "grafana" : "influx"].error = text;
        else this._showToast(text);
      } finally {
        this._working = null;
      }
    }

    /** A setup goes on in the background: its state comes again until it has ended. */
    _lookAgain() {
      clearTimeout(this._setupLook);
      if (!this.isConnected) return;
      this._setupLook = setTimeout(async () => {
        // InfluxDB first: when it has ended, Grafana has begun
        if (this._influx?.setup_running) await this._loadInflux();
        await this._loadGrafana();
        if (this._influx?.setup_running || this._grafana?.running) this._lookAgain();
      }, LOOK);
    }

    /** The steps: done, at work, failed, still to come; those of the other one of the two with them. */
    _setupRun(kind, job, running) {
      const t = this.t;
      const at = job.steps.indexOf(job.step);
      const step = (name, state) => {
        const icon = { done: "mdi:check-circle", open: "mdi:circle-outline", now: "mdi:progress-clock", bad: "mdi:alert-circle" }[state];
        return html`<li class=${state} aria-current=${state === "now" ? "step" : nothing}><ha-icon icon=${icon}></ha-icon><span>${t(`setup_step_${name}`)}</span></li>`;
      };
      const own = [kind, job.steps.map((name, i) => step(name, i < at ? "done" : i > at ? "open" : running ? "now" : "bad"))];
      const before = running && job.before?.length ? [["influx", job.before.map((name) => step(name, "done"))]] : [];
      const after = job.after?.length ? [["grafana", job.after.map((name) => step(name, "open"))]] : [];
      const groups = [...before, own, ...after];
      return html`${this._grafanaFlow(kind === "grafana", false)}<div class="setup-run">
        <b role="status">${t(running ? "setup_at_work" : "setup_stopped", { name: NAMES[kind] })}</b>
        ${groups.map(([name, steps]) => html`${groups.length > 1 ? html`<h3>${NAMES[name]}</h3>` : nothing}<ol>${steps}</ol>`)}
        ${running
          ? html`<p class="muted small">${t("setup_leave")}</p>`
          : html`<div class="banner"><ha-icon icon="mdi:alert-outline"></ha-icon><div class="txt">${this._errorText({ message: job.error })}</div></div>${this._setupAgain(kind, job)}`}
      </div>`;
    }

    /** By one click where nothing has to be entered: a password is not kept, it is asked for again. */
    _setupAgain(kind, job) {
      const app = (steps) => steps.includes("start");
      let last = this._setupLast;
      // after a reload: an app needs nothing entered
      if (last === undefined && app(job.steps) && (!job.after?.length || app(job.after)))
        last = kind === "grafana" ? { grafana: { install: true } } : { influx: { install: true }, grafana: job.after?.length ? { install: true } : undefined };
      const again = () => this._setupSend(kind === "influx" ? last.influx : undefined, last.grafana);
      const choose = () => {
        if (kind === "influx") this._influx = { ...this._influx, setup: null };
        else this._grafana = { ...this._grafana, job: null };
      };
      return html`${last ? html`<button class="btn primary setup-again" ?disabled=${!!this._working} @click=${again}>${this.t("influx_retry")}</button>` : nothing}
        <button class="${last ? "linklike" : "btn primary"} setup-choose" @click=${choose}>${this.t("setup_choose_again")}</button>`;
    }

    _setupFound(icon, title, about, cls = "") {
      return html`<div class="influx-head setup-found ${cls}"><ha-icon icon=${icon}></ha-icon>
        <div><b>${title}</b><span class="muted small">${about}</span></div></div>`;
    }
  };
