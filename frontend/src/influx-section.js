// InfluxDB as the lasting store (influx.py): connect it, choose entities, copy the long-term statistics.
import { html, nothing } from "lit";
import { live } from "lit/directives/live.js";
import { dateOnly, number, relativeTime } from "./format.js";

const DAY = 86400;
// counted again this long after the last tick or name
const COUNT_AFTER = 400;

export const InfluxSection = (Base) =>
  class extends Base {
    async _loadInflux() {
      if (this._influxLoading) return;
      this._influxLoading = true;
      try {
        this._influx = await this._ws("influx_status");
      } catch {
        // the page works without the section; one shown already stays
      } finally {
        this._influxLoading = false;
      }
    }

    /** What went wrong, in the panel's language: a key of InfluxError. */
    _influxError(key) {
      return this._errorText({ message: `influx_${key}` });
    }

    /** The dialog shows what changed in the values it holds. */
    _dialogAgain() {
      this.renderRoot.querySelector("sm-dialog")?.requestUpdate();
    }

    // ------------------------------------------------------------ section

    _renderInflux() {
      const t = this.t;
      const s = this._influx;
      if (!s) return nothing;
      const bad = s.connected && (s.server?.error || s.copy.error);
      return this._section(
        "influx",
        {
          title: t("influx_title"),
          badge: bad ? html`<span class="tag warn">${t("influx_problem")}</span>` : nothing,
          fold: true,
          // set up: how it is doing; not set up: an offer that takes little room
          open: s.connected,
        },
        () => (s.connected ? this._influxOn(s) : this._influxOff(s))
      );
    }

    /** Home Assistant on the left, InfluxDB on the right, and between them how the copy is doing. */
    _influxFlow({ kind, icon, state, to, percent }) {
      return html`<div class="influx-flow ${kind}">
        <div class="end"><ha-icon icon="mdi:home-assistant"></ha-icon><b>Home Assistant</b></div>
        <div class="link">
          <div class="pipe" aria-hidden="true"><i style="width:${percent ?? (kind === "ok" ? 100 : 0)}%"></i></div>
          <span class="state" role="status"><ha-icon icon=${icon}></ha-icon>${state}</span>
        </div>
        <div class="end"><ha-icon icon="mdi:database"></ha-icon><b>${to}</b></div>
      </div>`;
    }

    _influxOff(s) {
      const t = this.t;
      const app = s.apps.find((a) => a.started) || s.apps[0];
      return html`<p>${t("influx_intro")}</p>
        ${this._influxFlow({ kind: "off", icon: "mdi:connection", state: t("influx_state_open"), to: "InfluxDB" })}
        <p>${t("influx_steps")}</p>
        <div class="row influx-row">
          <span class="small muted">${app
            ? t(app.started ? "influx_app" : "influx_app_stopped", { name: app.name })
            : t("influx_app_none")}</span>
          <span class="spacer"></span>
          ${app && !app.started
            ? html`<button class="btn" @click=${() => this._navigate(`/config/app/${app.slug}/info`)}>${t("influx_app_open")}</button>`
            : nothing}
          <button class="btn influx-setup" ?disabled=${!!this._working} @click=${() => this._influxAddress(app)}>${t("influx_setup")}</button>
        </div>
        ${this._influxMore([t("influx_how"), t("influx_limits"), t("influx_no_undo")])}`;
    }

    _influxMore(lines) {
      return html`<details class="more-hint"><summary class="small">${this.t("more_about")}</summary>
        ${lines.map((line) => html`<p class="muted small">${line}</p>`)}</details>`;
    }

    /** What the picture says about the copy. */
    _influxState(copy) {
      const t = this.t;
      if (!copy.on) return { kind: "off", icon: "mdi:pause-circle-outline", state: t("influx_state_off") };
      if (copy.running) {
        const percent = copy.progress ? Math.round((100 * copy.progress.done) / copy.progress.of) : 0;
        return { kind: "running", icon: "mdi:sync", percent, state: t("influx_state_running", { percent }) };
      }
      if (copy.error) return { kind: "bad", icon: "mdi:alert-circle-outline", state: t("influx_state_bad") };
      return copy.checked_at
        ? { kind: "ok", icon: "mdi:check-circle-outline", state: t("influx_state_ok") }
        : { kind: "off", icon: "mdi:clock-outline", state: t("influx_state_wait") };
    }

    /** How far back each of the two reaches, on one time axis. */
    _influxSpans(server, copy) {
      const t = this.t;
      if (!copy.first) return nothing;
      const now = Date.now() / 1000;
      // a first copy at work grows from today backwards
      const growing = copy.running && !copy.checked_at;
      let since = growing ? copy.progress?.at : copy.checked_at ? copy.since : null;
      if (since && server.keeps) since = Math.max(since, now - server.keeps);
      const start = Math.min(copy.first, since || copy.first);
      const bar = (name, from, cls) => html`<span class="name">${name}</span>
        <div class="track" aria-hidden="true">${from ? html`<i class=${cls} style="width:${Math.max(1, (100 * (now - from)) / (now - start || 1))}%"></i>` : nothing}</div>
        <span class="from">${from ? t("influx_since", { date: dateOnly(from, this.lang) }) : "–"}</span>`;
      return html`<div class="influx-spans">${bar("Home Assistant", copy.first, "ha")}${bar("InfluxDB", since, "influx")}</div>`;
    }

    /** The two ways into InfluxDB: Home Assistant's live values, and the copy of the statistics. */
    _influxLanes(s) {
      const t = this.t;
      const live = s.sending !== false && !s.server.error;
      const lane = (name, { kind, icon, state, percent }) => html`<div class="lane ${kind}">
        <div class="names"><span>${name}</span><span class="state" role="status"><ha-icon icon=${icon}></ha-icon>${state}</span></div>
        <div class="pipe" aria-hidden="true"><i style="width:${percent ?? (kind === "ok" ? 100 : 0)}%"></i></div></div>`;
      const copy = this._influxState(s.copy);
      return html`<div class="influx-flow ${copy.kind}">
        <div class="end"><ha-icon icon="mdi:home-assistant"></ha-icon><b>Home Assistant</b></div>
        <div class="link">${lane(t("influx_lane_live"), live
          ? { kind: "ok", icon: "mdi:check-circle-outline", state: t("influx_live_on") }
          : { kind: "bad", icon: "mdi:alert-circle-outline", state: t("influx_live_off") })}
          ${lane(t("influx_lane_statistics"), copy)}</div>
        <div class="end"><ha-icon icon="mdi:database"></ha-icon><b>InfluxDB ${s.server.version || ""}</b></div>
      </div>`;
    }

    /** What Home Assistant sends and where to; the filter in the user's own words. */
    _influxFacts({ server, yaml, choice }) {
      const t = this.t;
      const own = choice.own_filter && yaml?.filter ? yaml : null;
      const named = ({ domains, entity_globs, entities }) =>
        [...domains, ...entity_globs, ...(entities.length ? [t("influx_singles", { n: number(entities.length, this.lang) })] : [])].join(", ");
      const left = own && named(own.filter.exclude);
      return html`${own
          ? html`<div class="influx-sent"><b>${t("influx_sent", { sent: number(own.sent, this.lang), total: number(own.total, this.lang) })}</b>
              <span class="muted small">${t("influx_sent_to")}</span>
              <div class="track" aria-hidden="true"><i style="width:${(100 * own.sent) / (own.total || 1)}%"></i></div></div>
              ${own.entities?.length ? this._influxNames(own.entities) : nothing}`
          : nothing}
        <dl class="influx-facts">
          ${own ? html`<div><dt>${t("influx_in")}</dt><dd>${named(own.filter.include) || t("influx_rest")}</dd></div>` : nothing}
          ${left ? html`<div><dt>${t("influx_out")}</dt><dd>${left}</dd></div>` : nothing}
          <div><dt>${t("influx_database")}</dt><dd>${server.database}${server.keeps || server.error ? nothing : `, ${t("influx_forever")}`}</dd></div>
          <div><dt>${t("influx_url")}</dt><dd>${server.url}</dd></div>
        </dl>`;
    }

    /** The entities the filter lets through, by name. */
    _influxNames(ids) {
      const t = this.t;
      const states = this.hass?.states || {};
      return html`<details class="more-hint influx-names"><summary class="small">${t("influx_which")}</summary>
        <ul tabindex="0" aria-label=${t("influx_which")}>${ids.map((id) => html`<li>${states[id]?.attributes?.friendly_name || id} <span class="muted small">${id}</span></li>`)}</ul></details>`;
    }

    /** What stands out in the user's own lines. */
    _influxNoticed(yaml) {
      const t = this.t;
      if (!yaml) return nothing;
      const notes = !yaml.readable ? [["mdi:alert-outline", t("influx_unreadable")]] : [
        ...(yaml.filter ? [] : [["mdi:alert-outline", t("influx_refused")]]),
        ...(yaml.gone.length
          ? [["mdi:help-circle-outline", t("influx_gone", { n: number(yaml.gone.length, this.lang), names: yaml.gone.slice(0, 5).join(", ") + (yaml.gone.length > 5 ? " …" : "") })]]
          : []),
        ...(yaml.connection === "taken_over" ? [["mdi:information-outline", t("influx_taken_over")]] : []),
        ...(yaml.connection === "other" ? [["mdi:alert-outline", t("influx_other")]] : []),
      ];
      return notes.length
        ? html`<b class="influx-cap">${t("influx_noticed")}</b>
            <ul class="influx-notes">${notes.map(([icon, text]) => html`<li><ha-icon icon=${icon}></ha-icon><span>${text}</span></li>`)}</ul>`
        : nothing;
    }

    /** The rest of the lines: how values are named, and what happens without a connection. */
    _influxYaml(yaml) {
      const t = this.t;
      if (!yaml?.readable) return nothing;
      const some = (key, n) => (n ? [t(key, { n: number(n, this.lang) })] : []);
      return html`<details class="more-hint influx-yaml"><summary class="small">${t("influx_from_yaml")}</summary>
        ${[
          t(`influx_named_${yaml.table}`, { name: yaml.table_name }),
          ...some("influx_exceptions", yaml.exceptions),
          ...some("influx_tags", yaml.tags),
          ...some("influx_ignored", yaml.ignored_attributes),
          yaml.retries ? t("influx_retries", { n: number(yaml.retries, this.lang) }) : t("influx_no_retries"),
        ].map((line) => html`<p class="muted small">${line}</p>`)}</details>`;
    }

    _influxOn(s) {
      const t = this.t;
      const { server, copy, choice, yaml } = s;
      const busy = !!this._working;
      const count = (n) => number(n, this.lang);
      const own = choice.state === "by_hand" || choice.state === "packages";
      const failed = copy.on && !copy.running && copy.error;
      const compare = () => this._influxDo("influx_check");
      const bad = failed || server.error;
      // with a filter of their own, "all" would be wrong for the live values
      const chooser = !(choice.own_filter && choice.mode === "all") && (copy.on || choice.mode !== "all");
      return html`<div class="influx-head ${bad ? "bad" : ""}"><ha-icon icon=${bad ? "mdi:alert-circle" : "mdi:check-circle"}></ha-icon>
          <div><b>${copy.on ? t("influx_copied_title") : t("influx_ready")}</b>
            <span class="muted small">${copy.on ? t("influx_how") : t(yaml?.readable ? "influx_ready_yaml" : "influx_ready_dialog")}</span></div></div>
        ${this._influxLanes(s)}
        ${bad
          ? html`<div class="banner"><ha-icon icon="mdi:alert-outline"></ha-icon>
              <div class="txt">${this._influxError(bad)}</div>
              ${failed ? html`<button class="btn influx-check" ?disabled=${busy} @click=${compare}>${t("influx_retry")}</button>` : nothing}</div>`
          : nothing}
        ${server.keeps
          ? html`<div class="banner"><ha-icon icon="mdi:timer-sand"></ha-icon>
              <div class="txt">${t("influx_keeps", { n: count(Math.round(server.keeps / DAY)) })}</div></div>`
          : nothing}
        ${copy.on ? this._influxSpans(server, copy) : this._influxFacts(s)}
        ${copy.running ? html`<p class="muted small">${t("influx_leave")}</p>` : nothing}
        ${chooser || copy.checked_at
          ? html`<div class="kpis influx-kpis">
              ${chooser
                ? html`<button class="kpi link influx-choose" title=${t("influx_choose")} ?disabled=${busy} @click=${() => this._influxChoose()}>
                    <div class="v">${choice.mode === "all" ? t("influx_everything") : count(choice.count)}<span class="go" aria-hidden="true">›</span></div>
                    <div class="l">${t("influx_entities")}</div></button>`
                : nothing}
              ${copy.checked_at
                ? html`<button class="kpi link influx-statistics" title=${t("influx_choose")} ?disabled=${busy} @click=${() => this._influxChoose()}>
                      <div class="v">${count(copy.statistics)}<span class="go" aria-hidden="true">›</span></div>
                      <div class="l">${t("influx_statistics", { hours: count(copy.hours) })}</div></button>
                    <button class="kpi link influx-check-kpi" title=${t("influx_check")} ?disabled=${busy || copy.running || !copy.on} @click=${compare}>
                      <div class="v">${relativeTime(copy.checked_at, t, this.lang)}<span class="go" aria-hidden="true">›</span></div>
                      <div class="l">${t("influx_compared")}</div></button>`
                : nothing}
            </div>`
          : nothing}
        ${own
          ? html`<div class="banner"><ha-icon icon="mdi:filter-outline"></ha-icon><div class="txt">${t(`influx_${choice.state}`)}
              <details class="hand-step"><summary class="small">${t("influx_show_lines")}</summary>
                <pre tabindex="0">${choice.yaml}</pre>
                <button class="btn" @click=${() => this._copy(choice.yaml)}>${t("tpl_copy")}</button></details></div></div>`
          : s.restart && choice.mode !== "all" ? html`<p class="small">${t("influx_restart")}</p>` : nothing}
        ${this._influxNoticed(yaml)}
        ${copy.on
          ? nothing
          : html`<div class="influx-add"><b>${t("influx_add_title")}</b><p class="small">${t("influx_add_text")}</p>
              <button class="btn primary influx-start" ?disabled=${busy} @click=${() => this._influxDo("influx_copy", { on: true })}>${t("influx_start")}</button></div>`}
        ${copy.on
          ? html`<details class="more-hint influx-setup-facts"><summary class="small">${t("influx_your_setup")}</summary>${this._influxFacts(s)}</details>`
          : nothing}
        ${this._influxYaml(yaml)}
        <div class="row influx-row">
          <div class="txt">${this._influxMore([
            ...(copy.on ? [] : [t("influx_how")]),
            ...(choice.mode === "all" && choice.own_filter ? [t("influx_own_filter")] : []), t("influx_limits"), t("influx_no_undo"),
          ])}</div>
          ${copy.on
            ? html`<button class="btn influx-stop" ?disabled=${busy} @click=${() => this._influxStop()}>${t("influx_stop")}</button>`
            : nothing}
        </div>`;
    }

    /** One command that answers with the new state. */
    async _influxDo(type, data) {
      this._working = "influx";
      try {
        this._influx = await this._ws(type, data);
        return true;
      } catch (err) {
        this._showToast(this._errorText(err));
        return false;
      } finally {
        this._working = null;
      }
    }

    _influxStop() {
      const t = this.t;
      this._dialog = {
        title: t("influx_stop_title"),
        body: html`<p>${t("influx_stop_text")}</p>`,
        confirm: t("influx_stop"),
        action: () => this._influxDo("influx_copy", { on: false }),
      };
    }

    // -------------------------------------------------------------- setup

    /** A text field of the setup; `d` holds what is entered. */
    _influxField(d, key, label, { type = "text", hint, auto = "off" } = {}) {
      return html`<label class="field influx-field"><span>${label}</span>
        <input type=${type} name=${key} autocomplete=${auto} autocapitalize="none" spellcheck="false" .value=${live(d[key])}
          @input=${(e) => { d[key] = e.target.value; this._dialogAgain(); }} />
        ${hint ? html`<span class="muted small">${hint}</span>` : nothing}</label>`;
    }

    _influxStep(n) {
      return html`<div class="influx-step"><i class="on"></i><i class=${n > 1 ? "on" : ""}></i><span class="muted small">${this.t("influx_step", { step: n })}</span></div>`;
    }

    /** Step 1: where it is. */
    _influxAddress(app, d) {
      const t = this.t;
      d ??= { url: app?.url || "http://", verify_ssl: true, database: "home_assistant", username: "", password: "", token: "", copy: true };
      this._dialog = {
        title: t("influx_setup_title"),
        body: () => html`${this._influxStep(1)}<p>${t("influx_where")}</p>
          ${this._influxField(d, "url", t("influx_url"), { hint: t("influx_url_hint") })}
          ${d.url.trim().startsWith("https:")
            ? html`<label class="setup-daily"><input type="checkbox" .checked=${d.verify_ssl} @change=${(e) => (d.verify_ssl = e.target.checked)} />
                <span>${t("influx_verify")}</span></label>`
            : nothing}
          <div aria-live="assertive">${d.error ? html`<p class="warn-text">${d.error}</p>` : nothing}</div>`,
        confirm: t("influx_next"),
        get disabled() {
          return !d.url.trim() || /^https?:\/*$/.test(d.url.trim());
        },
        action: async () => {
          const found = await this._influxAsk("influx_probe", { url: d.url, verify_ssl: d.verify_ssl }, d, () => this._influxAddress(app, d));
          if (found) this._influxSignIn(app, { ...d, url: found.url }, found);
        },
      };
    }

    /** Ask with a dialog that says so. It fails: back to the step, with the reason. */
    async _influxAsk(type, data, d, back) {
      const t = this.t;
      const wait = { title: t("influx_setup_title"), body: html`<p role="status"><span class="spinner"></span> ${t(`${type}_wait`)}</p>`, info: true, close: t("window_close") };
      this._dialog = wait;
      this._working = "influx";
      d.error = undefined;
      try {
        const answer = await this._ws(type, data);
        const seen = this._dialog === wait;
        if (seen) this._dialog = undefined;
        // the address answered, but nobody waits for the next step any more
        return seen || type === "influx_connect" ? answer : undefined;
      } catch (err) {
        d.error = this._errorText(err);
        if (this._dialog === wait) back();
        else this._showToast(d.error);
        return undefined;
      } finally {
        this._working = null;
      }
    }

    /** Step 2: sign in, as the version found wants it. */
    _influxSignIn(app, d, found) {
      const t = this.t;
      const { needs, major } = found;
      const named = needs === "password" || needs === "new";
      this._dialog = {
        title: t("influx_setup_title"),
        body: () => html`${this._influxStep(2)}<p><b>${t("influx_found", { version: found.version })}</b> ${t(`influx_needs_${needs}`)}</p>
          ${major === 3 ? html`<p class="small">${t("influx_v3")}</p>` : nothing}
          ${named
            ? html`${this._influxField(d, "username", t("influx_username"), { auto: "off" })}
                ${this._influxField(d, "password", t("influx_password"), { type: "password", auto: needs === "new" ? "new-password" : "off", hint: needs === "new" ? t("influx_password_hint") : undefined })}`
            : needs === "token"
            ? this._influxField(d, "token", t("influx_token"), { type: "password", hint: t(major === 3 ? "influx_token_hint_3" : "influx_token_hint") })
            : nothing}
          <label class="setup-daily"><input type="checkbox" .checked=${d.copy} @change=${(e) => (d.copy = e.target.checked)} />
            <span>${t("influx_copy_too")}</span></label>
          <details class="small-apps"><summary>${t("influx_database")}: ${d.database}</summary>
            ${this._influxField(d, "database", t("influx_database"), { hint: t("influx_database_hint") })}</details>
          <p class="muted small">${t("influx_sends")}</p>
          <div aria-live="assertive">${d.error ? html`<p class="warn-text">${d.error}</p>` : nothing}</div>
          <p><button class="linklike small" @click=${() => { d.error = undefined; this._influxAddress(app, d); }}>${t("influx_back")}</button></p>`,
        confirm: t("influx_connect"),
        get disabled() {
          return !d.database.trim() || (named && (!d.username.trim() || !d.password)) || (needs === "token" && !d.token.trim());
        },
        action: async () => {
          const { url, verify_ssl, database, copy } = d;
          const signIn = named ? { username: d.username.trim(), password: d.password } : needs === "token" ? { token: d.token.trim() } : {};
          const made = await this._influxAsk("influx_connect", { url, verify_ssl, database, copy, ...signIn }, d, () => this._influxSignIn(app, d, found));
          if (!made) return;
          if (made.yaml) this._influxLines(made.yaml);
          else this._showToast(t("influx_connected"));
          this._loadInflux();
        },
      };
    }

    /** Before Home Assistant 2026.3 the connection is written by hand. */
    _influxLines(yaml) {
      const t = this.t;
      this._dialog = {
        title: t("influx_setup_title"),
        body: html`<p>${t("influx_lines")}</p>
          <div class="hand-step"><pre tabindex="0">${yaml}</pre>
            <button class="btn" @click=${() => this._copy(yaml)}>${t("tpl_copy")}</button></div>`,
        info: true,
      };
    }

    // ------------------------------------------------------------- choice

    _influxChoose() {
      const t = this.t;
      const { mode, entities, areas, labels, all_areas, all_labels } = this._influx.choice;
      const d = { mode, entities: [...entities], areas: [...areas], labels: [...labels], count: null, note: "" };
      const states = this.hass?.states || {};
      const name = (id) => states[id]?.attributes?.friendly_name || id;
      const known = Object.keys(states).sort();
      let asked = 0;
      let total = null; // everything there is: the whole of the bar
      let timer;
      const data = () => ({ mode: d.mode, entities: d.entities, areas: d.areas, labels: d.labels });
      const count = async () => {
        const mine = ++asked;
        try {
          total ??= await this._ws("influx_choose", { mode: "all", dry_run: true });
          const found = d.mode === "all" ? total : await this._ws("influx_choose", { ...data(), dry_run: true });
          if (mine === asked) d.count = found;
        } catch {
          if (mine === asked) d.count = null; // saving says what is wrong
        }
        this._dialogAgain();
      };
      const change = () => {
        clearTimeout(timer);
        timer = setTimeout(count, COUNT_AFTER);
        this._dialogAgain();
      };
      const chips = (key, all, legend) => all.length
        ? html`<div class="influx-chips" role="group" aria-label=${legend}><div class="small muted">${legend}</div>
            ${all.map((i) => {
              const on = d[key].includes(i.id);
              return html`<button class="chip pick" aria-pressed=${on ? "true" : "false"} @click=${() => {
                d[key] = on ? d[key].filter((x) => x !== i.id) : [...d[key], i.id];
                change();
              }}>${i.name}</button>`;
            })}</div>`
        : nothing;
      const add = (e) => {
        const q = e.target.value.trim();
        if (!q) return;
        const id = states[q] ? q : known.find((k) => name(k) === q);
        d.note = id ? "" : t("why_unknown");
        if (id) {
          if (!d.entities.includes(id)) d.entities = [...d.entities, id];
          e.target.value = "";
        }
        change();
      };
      const empty = () => d.mode === "chosen" && !d.entities.length && !d.areas.length && !d.labels.length;
      const how = (value, label) => html`<button aria-pressed=${d.mode === value ? "true" : "false"}
        @click=${() => { d.mode = value; change(); }}>${label}</button>`;
      const share = () => {
        const shown = d.count && !empty() ? d.count : null;
        const part = shown && total ? Math.min(100, (100 * shown.entities) / (total.entities || 1)) : 0;
        return html`<div class="influx-share" role="status">
          <div class="bar" aria-hidden="true"><div style="width:${part}%"></div></div>
          <div class="small">${shown && total
            ? t("influx_count", { entities: number(shown.entities, this.lang), all: number(total.entities, this.lang), statistics: number(shown.statistics, this.lang) })
            : nothing}</div></div>`;
      };
      this._dialog = {
        title: t("influx_choose_title"),
        body: () => html`<p>${t("influx_choose_text")}</p>
          <div class="segmented" role="group" aria-label=${t("influx_choose_title")}>${how("all", t("influx_all"))}${how("chosen", t("influx_only"))}</div>
          ${share()}
          ${d.mode === "chosen"
            ? html`${chips("areas", all_areas, t("influx_areas"))}${chips("labels", all_labels, t("influx_labels"))}
                <label class="field influx-field"><span>${t("influx_single")}</span>
                  <input type="text" list="influx-names" autocomplete="off" placeholder=${t("why_placeholder")} @change=${add}
                    @input=${(e) => { if (!e.inputType || e.inputType === "insertReplacementText") add(e); }} /></label>
                <datalist id="influx-names">${known.map((id) => html`<option value=${id}>${name(id)}</option>`)}</datalist>
                <span class="small warn-text" aria-live="polite">${d.note}</span>
                ${d.entities.length
                  ? html`<ul class="influx-list">${d.entities.map((id) => html`<li><span>${name(id)} <span class="muted small">${id}</span></span>
                      <button class="btn" aria-label=${t("influx_remove", { name: name(id) })} @click=${() => { d.entities = d.entities.filter((x) => x !== id); change(); }}>${t("influx_take_out")}</button></li>`)}</ul>`
                  : nothing}`
            : nothing}
          <p class="muted small">${t("influx_choose_note")}</p>`,
        confirm: t("settings_save"),
        get disabled() {
          return empty();
        },
        wait: t("influx_choose_wait"),
        action: async () => {
          clearTimeout(timer);
          asked++;
          if (await this._influxDo("influx_choose", data())) this._showToast(t("influx_choose_saved"));
        },
      };
      count();
    }
  };
