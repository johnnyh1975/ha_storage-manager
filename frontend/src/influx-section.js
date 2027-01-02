// InfluxDB as the lasting store (influx.py): connect it, choose entities, copy the long-term statistics.
import { html, nothing } from "lit";
import { live } from "lit/directives/live.js";
import { bytes, clock, dateOnly, dateTime, dayKey, number, percent, relativeTime } from "./format.js";

const DAY = 86400;
// how long the page says what was made up for
const FILLED_SHOWN = 7 * DAY;
// counted again this long after the last tick or name
const COUNT_AFTER = 400;
// of the notes on the user's lines: all but what only informs
const NEEDS_LOOK = ([icon]) => icon !== "mdi:information-outline";

/** @param {typeof import("./panel.js").PanelBase} Base */
export const InfluxSection = (Base) =>
  class extends Base {
    async _loadInflux(again = false) {
      if (this._influxLoading) return;
      this._influxLoading = true;
      try {
        const was = this._influx;
        this._influx = await this._ws("influx_status");
        // connected elsewhere meanwhile: Grafana can draw from it
        if (was && !was.connected && !was.setup_running && this._influx.connected) this._loadGrafana();
        // what is sent, with what the last analysis suggests
        if (this._influx.connected && this._influx.archive) this._loadArchive();
        if (this._influx.connected && (again || !this._influxList || !this._influxList.analysed)) this._loadInfluxList();
        if (this._influx.setup_running) this._lookAgain();
      } catch {
        // the page works without the section; one shown already stays
      } finally {
        this._influxLoading = false;
        if (!this._influx) this.requestUpdate(); // the page of its own says so
      }
    }

    /** What went wrong, in the panel's language: a key of InfluxError. */
    _influxError(key) {
      return this._errorText({ message: `influx_${key}` });
    }

    /** What was just switched; where only a start reads it, that it waits for one. */
    _influxSaid(key) {
      return this.t(this._influx.restart ? "influx_from_restart" : key);
    }

    /** The dialog shows what changed in the values it holds. */
    _dialogAgain() {
      this.renderRoot.querySelector("sm-dialog")?.requestUpdate();
    }

    // ------------------------------------------------------------ section

    /** InfluxDB does not take what it is sent. */
    get _influxDown() {
      const s = this._influx;
      return !!(s?.connected && (s.server?.error || s.away_since || s.sending === false));
    }

    /** The choice of entities waits for the user: for lines to replace, or for the packages folder. */
    get _influxByHand() {
      return ["by_hand", "packages"].includes(this._influx?.choice?.state);
    }

    /** Something about it needs a look; while both are set up in one go the steps say how it goes. */
    get _influxBad() {
      const s = this._influx;
      return !this._grafanaWithInflux && !!(this._influxDown || (s?.connected && (s.copy.error || s.refused?.rows.length || (s.copy.on && s.server?.keeps) || this._influxListWrong || this._influxByHand || this._influxNotes(s.yaml).some(NEEDS_LOOK))));
    }

    /** All of it on the page "Long-term data": the setup, its steps, or how it is doing. */
    _renderInflux() {
      const s = this._influx;
      if (!s) return nothing;
      // set up in one go: the steps of both stand here until the last one
      const both = this._grafanaWithInflux;
      if (s.connected && !both) return html`<div id="sec-influx" tabindex="-1">${this._longtermOn(s)}</div>`;
      return this._section("influx", { title: this.t(s.connected ? "influx_title" : "setup_title") }, () =>
        both ? this._setupRun("grafana", this._grafana.job, true) : s.setup ? this._setupRun("influx", s.setup, s.setup_running) : this._influxOff(s)
      );
    }

    /**
     * Home Assistant on the left, InfluxDB on the right, and between them how the copy is doing.
     * @param {{ kind: string, icon: string, state: unknown, to: string, percent?: number }} flow
     */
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
      if (s.yaml?.connection === "no_address") {
        // set up already, only not to be reached: not an offer to set it up again
        return html`${this._influxFlow({ kind: "bad", icon: "mdi:alert-circle-outline", state: t("influx_state_open"), to: "InfluxDB" })}
          <p class="influx-no-address"><ha-icon icon="mdi:alert-outline"></ha-icon> ${t("influx_no_address")}</p>
          <pre tabindex="0">influxdb:\n  host: …</pre>`;
      }
      if (s.lines)
        return html`<p>${t("influx_lines")}</p><div class="hand-step"><pre tabindex="0">${s.lines}</pre>
          <button class="btn" @click=${() => this._copy(s.lines)}>${t("tpl_copy")}</button></div>
          <p class="muted small">${t("influx_lines_then")}</p>`;
      return html`<p>${t("setup_intro")}</p>${this._grafanaFlow(false, false)}
        ${this._setupChoice(["influx", "grafana"])}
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
      // switched off, it is not known how far what was copied reaches
      if (!copy.on || !copy.first) return nothing;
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

    /** Where it goes; the filter in the user's own words. */
    _influxFacts({ server, yaml, choice }) {
      const t = this.t;
      const own = choice.own_filter && yaml?.filter ? yaml : null;
      const named = ({ domains, entity_globs, entities }) =>
        [...domains, ...entity_globs, ...(entities.length ? [t("influx_singles", { n: number(entities.length, this.lang) })] : [])].join(", ");
      const left = own && named(own.filter.exclude);
      return html`<dl class="influx-facts">
          ${own ? html`<div><dt>${t("influx_in")}</dt><dd>${named(own.filter.include) || t("influx_rest")}</dd></div>` : nothing}
          ${left ? html`<div><dt>${t("influx_out")}</dt><dd>${left}</dd></div>` : nothing}
          <div><dt>${t("influx_database")}</dt><dd>${server.database}${server.keeps || server.error ? nothing : `, ${this._influxKeeps?.default || this._influxUnsaid ? this._influxTime(this._influxKeeps?.default) : t("influx_forever")}`}</dd></div>
          <div><dt>${t("influx_url")}</dt><dd>${server.url}</dd></div>
        </dl>`;
    }

    /** What stands out in the user's own lines. */
    _influxNotes(yaml) {
      const t = this.t;
      if (!yaml) return [];
      return !yaml.readable ? [["mdi:alert-outline", t("influx_unreadable")]] : [
        ...(yaml.filter ? [] : [["mdi:alert-outline", t("influx_refused")]]),
        ...(yaml.gone.length
          ? [["mdi:help-circle-outline", t("influx_gone", { n: number(yaml.gone.length, this.lang), names: yaml.gone.slice(0, 5).join(", ") + (yaml.gone.length > 5 ? " …" : "") })]]
          : []),
        ...(yaml.connection === "taken_over" ? [["mdi:information-outline", t("influx_taken_over")]] : []),
        ...(yaml.connection === "other" ? [["mdi:alert-outline", t("influx_other")]] : []),
      ];
    }

    _influxNoticed(yaml) {
      const t = this.t;
      const notes = this._influxNotes(yaml);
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
          ...(yaml.table_else ? [t("influx_named_else", { name: yaml.table_else })] : []),
          ...(yaml.precision ? [t("influx_precision", { unit: yaml.precision })] : []),
          ...some("influx_exceptions", yaml.exceptions),
          ...some("influx_tags", yaml.tags),
          ...some("influx_ignored", yaml.ignored_attributes),
          yaml.retries ? t("influx_retries", { n: number(yaml.retries, this.lang) }) : t("influx_no_retries"),
        ].map((line) => html`<p class="muted small">${line}</p>`)}</details>`;
    }

    /** A time today by the clock, else with its day. */
    _influxWhen(ts) {
      return dayKey(ts * 1000) === dayKey(Date.now()) ? clock(ts, this.lang) : dateTime(ts, this.lang);
    }

    /** Connected or not, and what was made up for. */
    _influxHead(s) {
      const t = this.t;
      const { server } = s;
      const away = s.away_since;
      const bad = away || server.error || s.sending === false;
      const title = away
        ? t("influx_away", { time: this._influxWhen(away) })
        : t(bad ? "influx_troubled" : "influx_on");
      const count = (n) => number(n, this.lang);
      const about = away
        ? t("influx_away_text")
        : `InfluxDB ${server.version || ""}`.trim();
      const filled = !bad && !s.filling && s.filled && s.filled.to > Date.now() / 1000 - FILLED_SHOWN ? s.filled : null;
      return html`<div class="influx-head ${bad ? "bad" : ""}" role="status"><ha-icon icon=${bad ? "mdi:alert-circle" : "mdi:check-circle"}></ha-icon>
          <div><b>${title}</b><span class="muted small">${about}</span></div></div>
        ${away
          ? html`<button class="btn primary influx-again" ?disabled=${!!this._influxLoading} @click=${() => this._loadInflux()}>${t("influx_look_again")}</button>`
          : nothing}
        ${s.filling && !bad ? html`<p class="influx-made"><ha-icon icon="mdi:sync"></ha-icon><span>${t("influx_filling")}</span></p>` : nothing}
        ${filled
          ? html`<p class="influx-made"><ha-icon icon="mdi:check"></ha-icon><span>${t("influx_filled", { from: this._influxWhen(filled.from), to: this._influxWhen(filled.to), n: count(filled.points) })}</span></p>`
          : nothing}`;
    }

    /** What InfluxDB takes, and how much a year adds. */
    _influxSize({ size, server, sparse }) {
      const t = this.t;
      if (!size) return nothing;
      const old = Date.now() / 1000 - size.at > 2 * DAY;
      return html`<div class="kpis influx-size">
        <div class="kpi"><div class="v">${bytes(size.bytes, this.lang)}</div>
          <div class="l">${old ? t("influx_size_old", { date: dateOnly(size.at, this.lang) }) : t("influx_size")}</div></div>
        ${size.per_year != null
          ? html`<div class="kpi"><div class="v">+${bytes(size.per_year, this.lang)}</div><div class="l">${t("influx_grows")}</div></div>`
          : !server.keeps && sparse?.measured_at
          ? html`<div class="kpi"><div class="v">…</div><div class="l">${t("influx_grows_from", { date: dateOnly(sparse.measured_at, this.lang) })}</div></div>`
          : nothing}
      </div>`;
    }

    /** How long it keeps values, and the way to change that. */
    _influxKeepLine({ server, keep }) {
      const t = this.t;
      if (server.error || !keep) return nothing;
      const line = (sub, go) => html`<ha-icon icon="mdi:timer-sand"></ha-icon>
        <span class="txt"><span class="name">${t("influx_keep_title")}</span><span class="muted small">${sub}</span></span>${go}`;
      if (!keep.possible) return html`<div class="set-row">${line(t("err_influx_no_delete"), nothing)}</div>`;
      return html`<button class="ov-row set-link influx-kept" @click=${() => this._goTo("influx-keep")}>${line(t("influx_kept", { time: this._influxKeptNow() }), html`<span class="go" aria-hidden="true">›</span>`)}</button>`;
    }

    _influxBar(name, share, value, cls) {
      return html`<span class="name">${name}</span>
        <div class="track" aria-hidden="true"><i class=${cls} style="width:${Math.max(1, 100 * share)}%"></i></div>
        <b class="value">${value}</b>`;
    }

    /** One switch: less with every value, and what it brings. */
    _influxSparse(s) {
      const t = this.t;
      const p = s.sparse;
      if (!p) return nothing;
      const size = (n) => bytes(n, this.lang);
      const year = (n) => t("influx_a_year", { size: size(n) });
      const day = (n) => t("influx_a_day", { size: size(n) });
      let text = t("influx_sparse_text");
      /** @type {unknown} */
      let bars = nothing;
      if (!p.on && p.expected) {
        const left = 1 - p.expected;
        bars = p.before
          ? [this._influxBar(t("influx_today"), 1, year(p.year), "now"), this._influxBar(t("influx_then"), left, t("influx_about", { size: size(p.year_less) }), "less")]
          : [this._influxBar(t("influx_today"), 1, percent(1, this.lang), "now"), this._influxBar(t("influx_then"), left, t("influx_about", { size: percent(left, this.lang) }), "less")];
      } else if (p.on && p.now) {
        const less = p.before ? Math.round(100 * (1 - p.now / p.before)) : 0;
        text = less > 0 ? t("influx_measured", { percent: percent(less / 100, this.lang) }) : t("influx_measured_now");
        const most = Math.max(p.before || 0, p.now);
        bars = [
          p.before ? this._influxBar(t("influx_before"), p.before / most, day(p.before), "now") : nothing,
          this._influxBar(t("influx_now"), p.now / most, day(p.now), "less"),
        ];
      } else if (p.on && s.size && p.measured_at) text = t("influx_measuring", { date: dateOnly(p.measured_at, this.lang) });
      const ready = p.on || p.state === "ready";
      return html`<div class="influx-block influx-sparse">
        <label class="switch-line"><span>${t("influx_sparse")}</span>
          <input type="checkbox" role="switch" .checked=${live(p.on)} ?disabled=${!!this._working || !ready}
            @change=${async (e) => { const on = e.target.checked; if (await this._influxDo("influx_sparse", { on })) this._showToast(this._influxSaid(on ? "influx_sparse_done" : "influx_sparse_undone")); }} /></label>
        <p class="muted small">${text}</p>
        ${bars === nothing ? nothing : html`<div class="influx-bars">${bars}</div>`}
        ${p.on ? nothing : html`<p class="influx-made"><ha-icon icon="mdi:view-dashboard-outline"></ha-icon><span>${t("influx_sparse_dashboards")}</span></p>`}
        ${ready ? nothing : html`<p class="influx-made"><ha-icon icon="mdi:alert-outline"></ha-icon><span>${t(p.state === "unreadable" ? "influx_unreadable" : "err_influx_lines")}</span></p>`}
        <details class="more-hint" ?open=${!ready}><summary class="small">${t("influx_details")}</summary>
          <dl class="influx-facts">
            ${p.attributes.length ? html`<div><dt>${t(p.on ? "influx_not_sent" : "influx_would_not_send")}</dt><dd>${p.attributes.join(", ")}</dd></div>` : nothing}
            <div><dt>${t("influx_time")}</dt><dd>${t("influx_time_ms")}</dd></div>
            <div><dt>${t("influx_where_written")}</dt><dd>${t("influx_own_file")}</dd></div>
          </dl>
          <details class="hand-step"><summary class="small">${t("influx_show_lines")}</summary>
            <pre tabindex="0">${p.yaml}</pre>
            <button class="btn" @click=${() => this._copy(p.yaml)}>${t("tpl_copy")}</button></details></details>
        ${s.restart && p.on ? html`<p class="small">${t("influx_restart")}</p>` : nothing}
      </div>`;
    }

    /** The copy of the long-term statistics. */
    _influxCopy(s) {
      const t = this.t;
      const { copy } = s;
      const busy = !!this._working;
      const count = (n) => number(n, this.lang);
      const failed = copy.on && !copy.running && copy.error;
      const compare = () => this._influxDo("influx_check");
      const { kind, icon, state, percent: done } = this._influxState(copy);
      return copy.on
        ? html`<div class="influx-flow ${kind}">
              <div class="end"><ha-icon icon="mdi:home-assistant"></ha-icon><b>Home Assistant</b></div>
              <div class="link"><div class="pipe" aria-hidden="true"><i style="width:${done ?? (kind === "ok" ? 100 : 0)}%"></i></div>
                <span class="state" role="status"><ha-icon icon=${icon}></ha-icon>${state}</span></div>
              <div class="end"><ha-icon icon="mdi:database"></ha-icon><b>InfluxDB</b></div></div>
            ${failed
              ? html`<div class="banner"><ha-icon icon="mdi:alert-outline"></ha-icon><div class="txt">${this._influxError(copy.error)}</div>
                  <button class="btn influx-check" ?disabled=${busy} @click=${compare}>${t("influx_retry")}</button></div>`
              : nothing}
            ${copy.running ? html`<p class="muted small">${t("influx_leave")}</p>` : nothing}
            ${copy.checked_at
              ? html`<div class="kpis influx-kpis">
                  <button class="kpi link influx-statistics" title=${t("influx_choose")} ?disabled=${busy} @click=${() => this._influxChoose()}>
                    <div class="v">${count(copy.statistics)}<span class="go" aria-hidden="true">›</span></div>
                    <div class="l">${t("influx_statistics", { hours: count(copy.hours) })}</div></button>
                  <button class="kpi link influx-check-kpi" title=${t("influx_check")} ?disabled=${busy || copy.running} @click=${compare}>
                    <div class="v">${relativeTime(copy.checked_at, t, this.lang)}<span class="go" aria-hidden="true">›</span></div>
                    <div class="l">${t("influx_compared")}</div></button></div>`
              : nothing}
            ${this._influxMore([t("influx_how"), t("influx_limits"), t("influx_no_undo")])}
            <button class="btn influx-stop" ?disabled=${busy} @click=${() => this._influxStop()}>${t("influx_stop")}</button>`
        : html`<p class="small">${t("influx_add_text")}</p>
            <button class="btn influx-start" ?disabled=${busy} @click=${() => this._influxDo("influx_copy", { on: true })}>${t("influx_start")}</button>
            ${this._influxMore([t("influx_how"), t("influx_limits"), t("influx_no_undo")])}`;
    }

    /** What is sent and where to; open by itself when the user's lines need a look. */
    _influxSetup(s) {
      const t = this.t;
      const { choice, yaml } = s;
      const own = this._influxByHand;
      const named = yaml?.readable && yaml.filter && !yaml.gone.length ? yaml.filter.include.entities.length + yaml.filter.exclude.entities.length : 0;
      // open by itself only when something is wrong; after a click it stays as the user left it
      const wrong = !!(own || (yaml && (!yaml.readable || !yaml.filter || yaml.gone.length || yaml.connection === "other")));
      // the line says in short what is below: what the filter takes, or the database, and how many notes
      const f = choice.own_filter && yaml?.filter?.include;
      const kinds = f ? [...f.domains, ...f.entity_globs] : [];
      const parts = [...kinds.slice(0, 3), ...(kinds.length > 3 ? [`+${number(kinds.length - 3, this.lang)}`] : []), ...(f && f.entities.length ? [t("influx_singles", { n: number(f.entities.length, this.lang) })] : [])];
      const notes = this._influxNotes(yaml);
      const warn = own || notes.some(NEEDS_LOOK);
      const line = [parts.join(", ") || (f ? t("influx_rest") : s.server.database), notes.length ? t("influx_notes", { n: number(notes.length, this.lang) }) : ""].filter(Boolean).join(" · ");
      return this._section("influx-setup", {
        title: t("influx_your_setup"), icon: "mdi:database-cog-outline", sub: line, warn, fold: true, open: wrong, state: wrong ? "look" : "",
      }, () => html`
        ${own
          ? html`<div class="banner"><ha-icon icon="mdi:filter-outline"></ha-icon><div class="txt">${t(`influx_${choice.state}`)}
              <details class="hand-step"><summary class="small">${t("influx_show_lines")}</summary>
                <pre tabindex="0">${choice.yaml}</pre>
                <button class="btn" @click=${() => this._copy(choice.yaml)}>${t("tpl_copy")}</button></details></div></div>`
          : nothing}
        ${this._influxFacts(s)}
        ${named ? html`<p class="influx-made"><ha-icon icon="mdi:check"></ha-icon><span>${t("influx_all_there")}</span></p>` : nothing}
        ${this._influxNoticed(yaml)}
        ${this._influxYaml(yaml)}
        ${choice.mode === "all" && choice.own_filter && s.copy.on ? html`<p class="muted small">${t("influx_own_filter")}</p>` : nothing}`);
    }

    /** What is wrong, or what the server itself deletes. */
    _influxAlerts(s) {
      const t = this.t;
      const { server } = s;
      return html`${server.error && !s.away_since
          ? html`<div class="banner"><ha-icon icon="mdi:alert-outline"></ha-icon><div class="txt">${this._influxError(server.error)}</div></div>`
          : nothing}
        ${!server.error && s.sending === false
          ? html`<div class="banner"><ha-icon icon="mdi:alert-outline"></ha-icon><div class="txt">${t("influx_not_sending")}</div></div>`
          : nothing}
        ${server.keeps
          ? html`<div class="banner"><ha-icon icon="mdi:timer-sand"></ha-icon>
              <div class="txt">${t(s.copy.on ? "influx_keeps" : "influx_keep_server", { n: number(this._influxServerDays, this.lang) })}</div></div>`
          : nothing}`;
    }

    /** One command that answers with the new state. */
    async _influxDo(type, data) {
      this._state.begin("influx");
      try {
        this._influx = await this._ws(type, data);
        return true;
      } catch (err) {
        this._showToast(this._errorText(err));
        return false;
      } finally {
        this._state.end();
      }
    }

    _influxStop() {
      const t = this.t;
      this._state.ask({
        title: t("influx_stop_title"),
        body: html`<p>${t("influx_stop_text")}</p>`,
        confirm: t("influx_stop"),
        action: () => this._influxDo("influx_copy", { on: false }),
      });
    }

    // ------------------------------------------------------------- choice

    _influxChoose() {
      const t = this.t;
      const { mode, entities, areas, labels, all_areas, all_labels, own_filter } = this._influx.choice;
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
      this._state.ask({
        title: t(own_filter ? "influx_copy_choose" : "influx_choose_title"),
        body: () => html`<p>${t(own_filter ? "influx_copy_choose_text" : "influx_choose_text")}</p>
          <div class="segmented" role="group" aria-label=${t("influx_choose_title")}>${how("all", t("influx_all"))}${how("chosen", t("influx_only"))}</div>
          ${share()}
          ${d.mode === "chosen"
            ? html`${this._influxChips(d, "areas", all_areas, t("influx_areas"), change)}${this._influxChips(d, "labels", all_labels, t("influx_labels"), change)}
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
          if (!(await this._influxDo("influx_choose", data()))) return;
          this._showToast(t("influx_choose_saved"));
          this._loadInfluxList();
        },
      });
      count();
    }
  };
