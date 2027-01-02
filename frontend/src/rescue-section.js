// Old statistics out of another database: where from, read it, look, bring back (rescue.py).
import { html, nothing } from "lit";
import { bytes, number, dateOnly } from "./format.js";

const LEFT = ["missing", "bare", "unit", "new", "old", "external"];
const DAY = 86400;
// what the server calls our copy there
const INFLUX = "influx:statistics";
const ASK_EVERY = 2000;
const ICONS = { corrupt: "mdi:database-alert-outline", file: "mdi:file-outline", backup: "mdi:archive-outline", influx: "mdi:chart-timeline-variant" };
// in the order of the legend: what it is, and its words before and after the yes
const PARTS = { back: ["rescue_back", "rescue_was_back"], gap: ["rescue_gone", "rescue_gone"], now: ["rescue_there", "rescue_there"] };

const line = (icon, text, kind = "") => html`<p class="rescue-line ${kind}"><ha-icon icon=${icon}></ha-icon><span>${text}</span></p>`;

/** @param {typeof import("./panel.js").PanelBase} Base */
export const RescueSection = (Base) =>
  class extends Base {
    /** What there is to read from, for the section; without an answer there is no section. */
    async _loadSources() {
      try {
        this._sources = await this._ws("rescue_sources");
      } catch (err) {
        this._sources = undefined;
      }
    }

    /** The damaged database all statistics of now are younger than. */
    _rescueLoss() {
      const { sources = [], begins } = this._sources || {};
      return sources.find((s) => s.kind === "corrupt" && (begins == null || begins > s.at - DAY));
    }

    _renderRescue(level = 3) {
      const t = this.t;
      const s = this._sources;
      if (!s) return nothing;
      const { reading, read } = this._overview?.rescue || {};
      const lost = this._rescueLoss();
      const since = s.begins == null ? "" : dateOnly(s.begins, this.lang);
      return this._section(
        "rescue",
        {
          title: t("rescue_title"),
          icon: "mdi:database-arrow-left-outline",
          sub: reading ? t("rescue_reading_short") : read ? t("rescue_read_done", { what: this._sourceName(read) })
            : lost ? t("rescue_damaged_found", { date: dateOnly(lost.at, this.lang) }) : since ? t("rescue_since", { date: since }) : "",
          warn: !!lost && !reading && !read,
          level,
          fold: true,
          // a result waits for an answer
          open: !!(reading || read),
          // folded while it waits for a yes, it opens again when there is something new
          state: read ? "read" : lost?.name || "",
        },
        () => html`<p class="muted">${t("rescue_intro")}</p>
          ${lost && since
            ? this._rescueBar([{ kind: "gap", share: 70 }, { kind: "now", share: 30 }], { gap: t("rescue_lost_now"), now: t("rescue_since", { date: since }) })
            : nothing}
          ${read
            ? line("mdi:check-circle-outline", t("rescue_read_done", { what: this._sourceName(read) }), "ok")
            : lost ? line("mdi:database-alert-outline", t("rescue_damaged_found", { date: dateOnly(lost.at, this.lang) })) : nothing}
          ${this._rescueButton("rescue_confirm")}`
      );
    }

    /** The way in, in the section, beside the files and below a gap; it says when a result waits. */
    _rescueButton(label = "rescue_button") {
      const { reading, read } = this._overview?.rescue || {};
      return html`<button class="btn rescue-open" ?disabled=${!!this._working} @click=${() => this._askRescue()}>${this.t(
        reading ? "rescue_reading_short" : read ? "rescue_show" : label
      )}</button>`;
    }

    _sourceName(name) {
      const s = [...(this._choice?.sources || []), ...(this._sources?.sources || [])].find((x) => x.name === name);
      if (name.startsWith("backup:"))
        return s ? `${this.t("rescue_src_backup")}, ${dateOnly(s.at, this.lang)}, ${this._agentName(s.place)}` : this.t("rescue_src_backup");
      if (name === INFLUX) return this.t("rescue_src_influx");
      return s?.kind === "corrupt" ? `${this.t("rescue_src_corrupt")}, ${dateOnly(s.at, this.lang)}` : name;
    }

    /** Whether there is another source to fill what stays empty from. */
    _rescueOthers() {
      return (this._choice || this._sources)?.sources.length > 1;
    }

    /** What the server says with the next overview, already now. */
    _rescueIs(reading, read) {
      if (this._overview) this._state.setOverview({ ...this._overview, rescue: /** @type {any} */ ({ reading, read }) });
    }

    _rescueRedraw() {
      this.renderRoot.querySelector("sm-dialog")?.requestUpdate();
    }

    // ------------------------------------------------------------ where from

    /** What is being read or was read, else where from; reading starts with the button. */
    _askRescue() {
      const t = this.t;
      if (this._dbDamaged()) {
        this._state.ask({
          title: t("rescue_broken"),
          body: line("mdi:database-alert-outline", t("rescue_broken_hint"), "warn-text"),
          cancel: t("window_close"),
          confirm: t("cl_damaged_go"),
          action: () => this._goTo("health"),
        });
        return undefined;
      }
      const { reading, read } = this._overview?.rescue || {};
      const known = reading || read;
      return known ? this._readRescue(known) : this._pickRescue();
    }

    /** ``again``: the backup whose key did not fit, with what to say about it. */
    async _pickRescue(again = {}) {
      const t = this.t;
      // other locations for backups are asked as well: that can take a moment
      const looking = {
        title: t("rescue_where"),
        body: html`<p class="rescue-line" role="status"><span class="spinner"></span><span>${t("rescue_looking")}</span></p>`,
        info: true,
        close: t("cancel"),
      };
      this._state.ask(looking);
      let choice;
      try {
        choice = await this._ws("rescue_sources", { backups: true });
      } catch (err) {
        if (this._dialog === looking) this._state.close();
        this._showToast(this._errorText(err));
        return;
      }
      if (this._dialog !== looking) return;
      this._choice = choice;
      if (!choice.sources.length) {
        this._state.ask({
          title: t("rescue_where"),
          body: html`${line("mdi:magnify", t("rescue_no_source"))}${choice.influx_away ? line("mdi:alert", t("rescue_no_influx"), "warn-text") : nothing}<p class="muted">${t("rescue_no_source_hint")}</p>`,
          cancel: t("window_close"),
          confirm: t("rescue_again"),
          action: () => this._pickRescue(),
        });
        return;
      }
      this._state.ask(this._rescueChoice(choice, again));
    }

    _rescueChoice({ sources, free, influx_away: away }, again) {
      const t = this.t;
      const size = (n) => bytes(n, this.lang);
      const backups = sources.filter((s) => s.kind === "backup");
      // all backups are one way, with the one that reaches furthest first
      const ways = sources.filter((s) => s.kind !== "backup" || s === backups[0]);
      const several = ways.length > 1;
      let pick = sources.find((s) => s.name === again.name) || sources[0];
      let backup = pick.kind === "backup" ? pick : backups[0];
      let key = "";
      const choose = (s) => {
        pick = s;
        this._rescueRedraw();
      };
      const what = (s) =>
        s.kind === "file" ? `${s.name}, ${size(s.size)}`
        : s.kind === "corrupt" ? size(s.size)
        : s.kind === "influx" ? ""
        : backups.length > 1 ? t("rescue_backups", { n: number(backups.length, this.lang) })
        : `${this._agentName(s.place)}, ${size(s.size)}`;
      const option = (way) => {
        const s = way.kind === "backup" ? backup : way;
        return html`<div><label class="rescue-source">
            ${several
              ? html`<input type="radio" name="rescue-source" .checked=${s === pick} @change=${() => choose(s)} />`
              : html`<ha-icon icon=${ICONS[s.kind]}></ha-icon>`}
            <span><span>${t(`rescue_src_${s.kind}`)}</span>${what(s) ? html`<span class="muted small">${what(s)}</span>` : nothing}${this._sourceReach(s)}</span></label>
          ${s.kind === "backup" && s === pick ? this._backupChoice(s, backups, again, (b) => choose((backup = b)), (k) => (key = k)) : nothing}</div>`;
      };
      const room = () => {
        // how much there is in InfluxDB is not always known
        if (pick.kind === "influx" && !pick.need) return nothing;
        const tight = pick.need > free;
        return line(tight ? "mdi:alert" : "mdi:harddisk",
          pick.need ? t("rescue_room", { need: size(pick.need), free: size(free) }) : t("rescue_room_backup", { free: size(free) }),
          tight ? "warn-text" : "");
      };
      const none = (kind) => html`<div class="rescue-source"><ha-icon icon=${ICONS[kind]}></ha-icon>
        <span><span>${t(`rescue_src_${kind}`)}</span><span class="muted small">${t(`rescue_no_${kind}`)}</span></span></div>`;
      return {
        title: t("rescue_where"),
        body: () => html`<p class="muted">${t("rescue_read_note")}</p>
          ${several
            ? html`<fieldset class="move-pick rescue-sources"><legend class="sr-only">${t("rescue_where")}</legend>${ways.map(option)}</fieldset>`
            : html`<div class="rescue-sources">${option(ways[0])}</div>`}
          <div class="rescue-sources">${["backup", "file"].filter((k) => !sources.some((s) => s.kind === k)).concat(away ? ["influx"] : []).map(none)}</div>
          ${room()}${line("mdi:clock-outline", t("rescue_takes"))}`,
        confirm: t("rescue_read"),
        action: () => this._readRescue(pick.name, pick.kind === "backup" ? key : ""),
      };
    }

    /** Which backup, and its key once Home Assistant's own did not open it. */
    _backupChoice(s, backups, again, choose, type) {
      const t = this.t;
      const wrong = again.error === "rescue_key_wrong";
      return html`<div class="rescue-more">
        ${backups.length > 1
          ? html`<label class="small">${t("rescue_which")}
              <select @change=${(e) => choose(backups[e.target.selectedIndex])}>${backups.map((b) => html`<option
                ?selected=${b === s}>${dateOnly(b.at, this.lang)}, ${this._agentName(b.place)}, ${bytes(b.size, this.lang)}</option>`)}</select></label>`
          : nothing}
        ${again.error && s.name === again.name
          ? html`<label class="small">${t("rescue_key")}
                <input type="password" autocomplete="off" aria-describedby="rescue-key-hint" aria-invalid=${wrong ? "true" : nothing}
                  @input=${(e) => type(e.target.value.trim())} /></label>
              <p class="small" id="rescue-key-hint" role="status"><span class=${wrong ? "warn-text" : ""}>${t(`err_${again.error}`)}</span>
                ${t("rescue_key_where")}</p>`
          : s.locked ? line("mdi:lock-outline", t("rescue_locked"), "small muted") : nothing}</div>`;
    }

    /** How far a source reaches, and whether that is up to the hours there are now. */
    _sourceReach(s) {
      const t = this.t;
      const date = dateOnly(s.until ?? s.at, this.lang);
      const [icon, kind, text] =
        s.until == null ? ["mdi:calendar", "muted", t(`rescue_from_${s.kind}`, { date })]
        : s.short ? ["mdi:calendar-alert", "warn-text", t("rescue_until_short", { date, n: number(s.short, this.lang) })]
        : ["mdi:check-circle-outline", "muted ok", t("rescue_until_fits", { date })];
      return html`<span class="rescue-line small ${kind}"><ha-icon icon=${icon}></ha-icon><span>${text}</span></span>`;
    }

    // ------------------------------------------------------------ reading and looking

    async _readRescue(name, key = "") {
      const t = this.t;
      const host = this;
      let shown = null;
      let failed = null;
      let full = false;
      let step = null;
      let again = null;
      const dialog = {
        get title() {
          if (full) return t("rescue_full");
          if (failed) return t("rescue_title");
          if (!shown) return t("rescue_reading");
          return host._rescueAsks(shown).title;
        },
        body: () => html`<div aria-live="polite">${failed
          ? html`<p class="warn-text">${failed}</p>`
          : shown ? this._rescueBody(shown) : this._rescueWaiting(name, step)}</div>`,
        cancel: undefined,
        get confirm() {
          return full ? t("rescue_make_room") : shown ? host._rescueAsks(shown).confirm : t("rescue_confirm");
        },
        // nothing to say yes to: one button that closes
        get info() {
          return !full && (!shown || host._rescueAsks(shown).info);
        },
        close: t("window_close"),
        get also() {
          return shown || failed ? undefined : { label: t("rescue_stop"), action: () => host._stopRescue() };
        },
        action: () => (full ? this._goTo("files") : shown ? this._rescueAsks(shown).action() : this._pickRescue()),
      };
      this._state.ask(dialog);
      // only the newest one tells the end when several waited for it
      this._rescueWaits = dialog;
      if (this._overview?.rescue?.read !== name) this._rescueIs(name, null);
      const ask = setInterval(async () => {
        if (this._dialog !== dialog) return;
        const now = await this._ws("rescue_status").catch(() => null);
        if (now?.share == null || shown) return;
        step = now;
        this._rescueRedraw();
      }, ASK_EVERY);
      let stopped = false;
      try {
        shown = await this._ws("rescue_preview", { name, ...(key ? { key } : {}) });
      } catch (err) {
        stopped = err?.message === "rescue_stopped";
        full = err?.message === "rescue_no_space";
        if (["rescue_key_needed", "rescue_key_wrong"].includes(err?.message)) again = { name, error: err.message };
        failed = this._errorText(err);
      } finally {
        clearInterval(ask);
      }
      if (this._rescueWaits !== dialog) return;
      this._rescueIs(null, failed ? null : name);
      if (stopped) {
        if (this._dialog === dialog) this._state.close();
        this._showToast(failed);
        return;
      }
      if (again && this._dialog === dialog) {
        await this._pickRescue(again);
        return;
      }
      if (this._dialog === dialog) {
        const box = this.renderRoot.querySelector("sm-dialog");
        if (shown && !shown.hours) dialog.cancel = t("window_close");
        box?.requestUpdate();
        await box?.updateComplete;
        // the button that had the focus is gone with the answer
        if (!box?.contains(this.renderRoot.activeElement)) box?.querySelector(".actions button")?.focus({ preventScroll: true });
        return;
      }
      // closed meanwhile: the answer is not forced on anyone, a message and the button say it is there
      this._showToast(failed || t("rescue_ready", { button: t("rescue_show") }));
    }

    /** The result: its title, and what there is to say yes to. */
    _rescueAsks(p) {
      const t = this.t;
      const close = t("window_close");
      if (p.hours) {
        return { title: t("rescue_result"), info: p.free < p.need, close, confirm: t("rescue_confirm"), action: () => this._runRescue(p) };
      }
      if (p.olds?.length) {
        return { title: t("rescue_not_by_itself"), cancel: close, confirm: t("stat_move"), action: () => this._askOlds(p) };
      }
      return { title: t(this._rescueLeft(p) ? "rescue_nothing_fits" : "rescue_nothing"), cancel: close, confirm: t("rescue_other"), action: () => this._pickRescue() };
    }

    async _stopRescue() {
      try {
        await this._ws("rescue_stop");
      } catch (err) {
        this._showToast(this._errorText(err));
      }
    }

    _rescueWaiting(name, now) {
      const t = this.t;
      const percent = now ? Math.round(now.share * 100) : null;
      const influx = name === INFLUX;
      const fetched = (influx || name.startsWith("backup:")) && now?.step === "read";
      const step = influx && now?.step === "fetch" ? "influx" : now?.step;
      return html`<p class="muted small" style="overflow-wrap:anywhere">${this._sourceName(name)}</p>
        ${fetched ? line("mdi:check", t(influx ? "rescue_fetched_influx" : "rescue_fetched"), "ok") : nothing}
        ${line("mdi:progress-clock", html`${t(now ? `rescue_step_${step}` : "rescue_takes")}${percent == null ? nothing : html` <b class="num" aria-hidden="true">${percent} %</b>`}`)}
        <div class="progress rescue-progress" role="progressbar" aria-label=${t("rescue_reading")} aria-valuemin="0" aria-valuemax="100"
          aria-valuenow=${percent ?? nothing}><div style="width:${percent ?? 0}%"></div></div>
        <p class="muted small">${t("rescue_reading_close", { title: t("rescue_title") })}</p>`;
    }

    _rescueLeft(p) {
      return LEFT.reduce((sum, k) => sum + (p.left[k]?.count || 0), 0);
    }

    /** What comes back where: a strip, and below it in words what each colour is. */
    _rescueBar(parts, words) {
      return html`<div class="rescue-strip" aria-hidden="true">${parts.map((p) => html`<i class=${p.kind} style="flex-grow:${p.share}"></i>`)}</div>
        <ul class="rescue-legend small">${Object.keys(PARTS).filter((k) => words[k]).map((k) => html`<li><i class=${k} aria-hidden="true"></i><span>${words[k]}</span></li>`)}</ul>`;
    }

    _rescueTimeline(p, done = 0) {
      const t = this.t;
      const day = (ts) => dateOnly(ts, this.lang);
      const all = p.timeline || [];
      if (!all.length) return nothing;
      const words = {};
      for (const kind of Object.keys(PARTS)) {
        const own = all.filter((s) => s.kind === kind);
        if (!own.length) continue;
        const when = kind === "now" ? "" : ` ${own.map((s) => `${day(s.start)} – ${day(s.end)}`).join(", ")}`;
        words[kind] = `${t(PARTS[kind][done])}${when}`;
      }
      const whole = all.at(-1).end - all[0].start;
      return this._rescueBar(all.map((s) => ({ kind: s.kind, share: Math.max((100 * (s.end - s.start)) / whole, 1) })), words);
    }

    _rescueTiles(hours, statistics) {
      const n = (v) => number(v, this.lang);
      return html`<div class="copy-tiles">${this._tile("rescue-tile", "mdi:clock-outline", n(hours), this.t("rescue_tile_hours"))}
        ${this._tile("rescue-tile", "mdi:chart-line", n(statistics), this.t("rescue_tile_statistics"))}</div>`;
    }

    _rescueBody(p) {
      const t = this.t;
      const n = (v) => number(v, this.lang);
      const fold = (icon, label, count, body) => html`<details class="rescue-fold"><summary><ha-icon icon=${icon}></ha-icon><span>${label}</span><b class="num">${n(count)}</b></summary>${body}</details>`;
      const list = (items) => html`<ul class="rescue-list small">${items.map((i) => html`<li>${this._entityName(i.statistic_id)}
        <span class="muted">${dateOnly(i.first, this.lang)} – ${dateOnly(i.last, this.lang)}</span></li>`)}</ul>`;
      const some = (key) => p.items.filter((i) => i[key]);
      const left = this._rescueLeft(p);
      const swapped = this._oldBack(p).length;
      return html`${p.hours
          ? html`${this._rescueTimeline(p)}
            ${p.missing_days ? line("mdi:alert", t("rescue_empty", { n: n(p.missing_days) }), "warn-text") : nothing}
            ${this._rescueTiles(p.hours, p.statistics)}
            ${p.energy ? fold("mdi:lightning-bolt", t("rescue_energy"), p.energy, list(some("energy"))) : nothing}
            ${p.converted ? fold("mdi:scale-balance", t("rescue_converted"), p.converted, list(some("converted"))) : nothing}
            ${p.meters ? fold("mdi:counter", t("rescue_meters"), p.meters, html`<p class="muted small">${t("rescue_meters_why")}</p>${list(some("meter"))}`) : nothing}
            ${swapped ? fold("mdi:swap-horizontal", t("rescue_from_olds"), swapped, this._rescueOldList(p)) : nothing}
            ${fold("mdi:format-list-bulleted", t("rescue_names"), p.statistics, list(p.items))}`
          : p.olds?.length ? line("mdi:information-outline", t("rescue_only_olds")) : left ? nothing : line("mdi:check-circle-outline", t("rescue_none"), "ok")}
        ${this._rescueOldAsk(p)}
        ${left
          ? fold("mdi:close-circle-outline", t("rescue_left"), left, LEFT.filter((k) => p.left[k]).map((k) => html`<p class="small">${t(`rescue_left_${k}`, { count: n(p.left[k].count) })}
              <span class="muted" style="overflow-wrap:anywhere">${p.left[k].names.join(", ")}</span></p>`))
          : nothing}
        ${p.lost || p.bad || p.open_end
          ? html`<p class="small">${p.lost ? t("rescue_lost", { count: n(p.lost) }) : nothing}
              ${p.bad ? t("rescue_bad", { count: n(p.bad) }) : nothing}
              ${p.open_end ? t("rescue_open_end") : nothing}</p>`
          : nothing}
        ${p.hours
          ? html`${line("mdi:shield-check-outline", t("rescue_keeps"), "ok")}${line("mdi:undo", t(swapped ? "rescue_undo_all" : "rescue_undo_days"))}
              <p class="muted small">${t("rescue_only_hours")}</p>`
          : nothing}
        ${p.hours && p.free < p.need ? html`<p class="warn-text">${t("blocked_no_space", { need: bytes(p.need, this.lang) })}</p>` : nothing}
        ${p.hours && this._rescueOthers()
          ? html`<p><button class="linklike small" @click=${() => this._pickRescue()}>${t("rescue_other")}</button></p>`
          : nothing}`;
    }

    // ------------------------------------------------------------ bringing back

    async _runRescue(shown) {
      const t = this.t;
      this._state.begin("rescue");
      try {
        const res = await this._ws("rescue_statistics", { scan: shown.id });
        if (res.blocked) {
          const key = `blocked_${res.blocked}`;
          this._showToast(t(key, { need: bytes(Number(res.detail) || 0, this.lang), detail: res.detail || "" }));
        } else {
          // where to look, and what is left to do: worth a message that stays
          this._state.ask(this._rescueDone(shown, res));
        }
        // the gap under Database health is closed, or smaller
        await Promise.all([this._loadOverview(), this._loadSources(), ...(this._health ? [this._loadHealth()] : [])]);
      } catch (err) {
        this._showToast(this._errorText(err));
      } finally {
        this._state.end();
      }
    }

    _rescueDone(shown, res) {
      const t = this.t;
      const n = (v) => number(v, this.lang);
      const others = this._rescueOthers();
      return {
        title: t(res.done ? "rescue_done" : "rescue_part"),
        body: html`${res.done ? this._rescueTimeline(shown, 1) : html`<p>${t("rescue_part_how")}</p>`}
          ${this._rescueTiles(res.hours, res.statistics)}
          ${res.changed ? html`<p class="small">${t("rescue_changed", { count: n(res.changed) })}</p>` : nothing}
          ${res.done && shown.missing_days
            ? html`${line("mdi:alert", t("rescue_still", { n: n(shown.missing_days) }), "warn-text")}
                ${others ? html`<p><button class="btn rescue-fill" @click=${() => this._pickRescue()}>${t("rescue_fill")}</button></p>` : nothing}`
            : nothing}
          ${this._oldBack(shown).length
            ? html`<details class="rescue-fold"><summary><ha-icon icon="mdi:swap-horizontal"></ha-icon><span>${t("rescue_from_olds")}</span>
                <b class="num">${n(this._oldBack(shown).length)}</b></summary>${this._rescueOldList(shown, false)}</details>`
            : nothing}
          ${res.undo?.id
            ? html`<div class="rescue-back">${line("mdi:undo", t("rescue_undo_days"))}
                <button class="btn rescue-undo" @click=${() => this._previewUndo(res.undo.id)}>${t("undo_button")}</button></div>`
            : nothing}`,
        ...(shown.energy
          ? { cancel: t("window_close"), confirm: t("rescue_energy_go"), action: () => this._navigate("/energy") }
          : { info: true }),
      };
    }
  };
