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

    _influxOff(s) {
      const t = this.t;
      const app = s.apps.find((a) => a.started) || s.apps[0];
      return html`<p>${t("influx_intro")}</p>
        <p class="muted small">${t("influx_limits")}</p>
        <div class="row influx-row">
          <span class="small">${app
            ? t(app.started ? "influx_app" : "influx_app_stopped", { name: app.name })
            : t("influx_app_none")}</span>
          <span class="spacer"></span>
          ${app && !app.started
            ? html`<button class="btn" @click=${() => this._navigate(`/config/app/${app.slug}/info`)}>${t("influx_app_open")}</button>`
            : nothing}
          <button class="btn influx-setup" ?disabled=${!!this._working} @click=${() => this._influxAddress(app)}>${t("influx_setup")}</button>
        </div>`;
    }

    _influxOn(s) {
      const t = this.t;
      const { server, copy, choice } = s;
      const busy = !!this._working;
      const count = (n) => number(n, this.lang);
      const own = choice.state === "by_hand" || choice.state === "packages";
      return html`
        <p class="influx-server"><b>InfluxDB ${server.version || ""}</b> <span class="muted">${server.database} · ${server.url}</span></p>
        ${server.error && server.error !== copy.error ? html`<p class="warn-text">${this._influxError(server.error)}</p>` : nothing}
        ${server.keeps
          ? html`<p class="warn-text">${t("influx_keeps", { n: count(Math.round(server.keeps / DAY)) })}</p>`
          : nothing}
        <h3 class="sub">${t("influx_copy")}</h3>
        <div class="row influx-row"><div class="txt" aria-live="polite">${this._influxCopyText(copy)}</div><span class="spacer"></span>
          ${copy.on
            ? html`${copy.running
                ? nothing
                : html`<button class="btn influx-check" ?disabled=${busy} @click=${() => this._influxDo("influx_check")}>${t("influx_check")}</button>`}
              <button class="btn influx-stop" ?disabled=${busy} @click=${() => this._influxStop()}>${t("influx_stop")}</button>`
            : html`<button class="btn influx-start" ?disabled=${busy} @click=${() => this._influxDo("influx_copy", { on: true })}>${t("influx_start")}</button>`}
        </div>
        <h3 class="sub">${t("influx_entities")}</h3>
        <div class="row influx-row"><div class="txt">${choice.mode === "all"
            ? t(choice.own_filter ? "influx_own_filter" : "influx_all")
            : t("influx_chosen", { n: count(choice.count) })}</div><span class="spacer"></span>
          <button class="btn influx-choose" ?disabled=${busy} @click=${() => this._influxChoose()}>${t("influx_choose")}</button></div>
        ${own
          ? html`<p class="warn-text">${t(`influx_${choice.state}`)}</p>
              <div class="hand-step"><pre tabindex="0">${choice.yaml}</pre>
                <button class="btn" @click=${() => this._copy(choice.yaml)}>${t("tpl_copy")}</button></div>`
          : s.restart && choice.mode !== "all" ? html`<p class="small">${t("influx_restart")}</p>` : nothing}
        <p class="muted small">${t("influx_limits")} ${t("influx_no_undo")}</p>`;
    }

    _influxCopyText(copy) {
      const t = this.t;
      const count = (n) => number(n, this.lang);
      if (!copy.on) return t("influx_copy_off");
      if (copy.running) {
        const p = copy.progress;
        const share = p ? Math.round((100 * p.done) / p.of) : 0;
        return html`${p
            ? t("influx_copying", { from: dateOnly(p.from, this.lang), at: dateOnly(p.at, this.lang) })
            : t("influx_copy_starts")}
          <div class="progress influx-progress" role="progressbar" aria-label=${t("influx_copy")} aria-valuemin="0" aria-valuemax="100" aria-valuenow=${share}><div style="width:${share}%"></div></div>
          <div class="muted small">${t("influx_leave")}</div>`;
      }
      if (copy.error)
        return html`<span class="warn-text">${this._influxError(copy.error)}</span>
          <div class="small">${t("influx_again")} ${copy.checked_at
            ? t("influx_last", { when: relativeTime(copy.checked_at, t, this.lang) })
            : nothing}</div>`;
      return copy.checked_at
        ? t("influx_copied", { hours: count(copy.hours), statistics: count(copy.statistics), when: relativeTime(copy.checked_at, t, this.lang) })
        : t("influx_copy_first");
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

    /** Step 1: where it is. */
    _influxAddress(app, d) {
      const t = this.t;
      d ??= { url: app?.url || "http://", verify_ssl: true, database: "home_assistant", username: "", password: "", token: "", copy: true };
      this._dialog = {
        title: t("influx_setup_title"),
        body: () => html`<p>${t("influx_where")}</p>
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
        body: () => html`<p><b>${t("influx_found", { version: found.version })}</b> ${t(`influx_needs_${needs}`)}</p>
          ${major === 3 ? html`<p class="small">${t("influx_v3")}</p>` : nothing}
          ${named
            ? html`${this._influxField(d, "username", t("influx_username"), { auto: "off" })}
                ${this._influxField(d, "password", t("influx_password"), { type: "password", auto: needs === "new" ? "new-password" : "off", hint: needs === "new" ? t("influx_password_hint") : undefined })}`
            : needs === "token"
            ? this._influxField(d, "token", t("influx_token"), { type: "password", hint: t(major === 3 ? "influx_token_hint_3" : "influx_token_hint") })
            : nothing}
          ${this._influxField(d, "database", t("influx_database"), { hint: t("influx_database_hint") })}
          <label class="setup-daily"><input type="checkbox" .checked=${d.copy} @change=${(e) => (d.copy = e.target.checked)} />
            <span>${t("influx_copy_too")}</span></label>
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
      let timer;
      const data = () => ({ mode: d.mode, entities: d.entities, areas: d.areas, labels: d.labels });
      const count = async () => {
        const mine = ++asked;
        try {
          const found = await this._ws("influx_choose", { ...data(), dry_run: true });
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
      const ticks = (key, all, legend) => all.length
        ? html`<fieldset class="move-pick"><legend class="small">${legend}</legend>${all.map((i) => html`<label>
            <input type="checkbox" .checked=${d[key].includes(i.id)} @change=${(e) => {
              d[key] = e.target.checked ? [...d[key], i.id] : d[key].filter((x) => x !== i.id);
              change();
            }} /><span>${i.name}</span></label>`)}</fieldset>`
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
      const how = (value, label) => html`<label><input type="radio" name="influx-mode" .checked=${d.mode === value}
        @change=${() => { d.mode = value; change(); }} /><span>${label}</span></label>`;
      this._dialog = {
        title: t("influx_choose_title"),
        body: () => html`<p>${t("influx_choose_text")}</p>
          <fieldset class="move-pick influx-mode"><legend class="sr-only">${t("influx_entities")}</legend>
            ${how("all", t("influx_all"))}${how("chosen", t("influx_only"))}</fieldset>
          ${d.mode === "chosen"
            ? html`${ticks("areas", all_areas, t("influx_areas"))}${ticks("labels", all_labels, t("influx_labels"))}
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
          <p class="influx-count" aria-live="polite">${d.count && !empty()
            ? t("influx_count", { entities: number(d.count.entities, this.lang), statistics: number(d.count.statistics, this.lang) })
            : nothing}</p>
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
