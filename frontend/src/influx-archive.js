// Old values in InfluxDB, a few days of them in Home Assistant (influx_archive.py): the section, the question before
// Home Assistant keeps less, and the line in an entity's sheet.
import { html, nothing } from "lit";
import { live } from "lit/directives/live.js";
import { TYPED_FROM, bytes, dateOnly, number } from "./format.js";

const FIRST = 20;
// so few devices found: they open by themselves
const FEW = 3;
const PAGE = 30;
// so many names one message takes
const AT_ONCE = 500;
// while it compares, the page looks again this often
const LOOK_AGAIN = 2500;
// a shortening whose end is not seen after this long is no longer waited for
const END_WITHIN = 10 * 60 * 1000;
// reasons with a sentence of their own; all others are those of InfluxError
const STAYS = ["reader", "outside", "dashboard", "unknown", "unchecked", "refused", "not_sent"];

const FILTERS = {
  worth: (r) => r.worth && !r.on,
  on: (r) => r.on,
  stays: (r) => r.on && (r.problem || (r.why && !r.days && !r.short)),
  all: () => true,
};

/** @param {typeof import("./panel.js").PanelBase} Base */
export const InfluxArchive = (Base) =>
  class extends Base {
    // ----------------------------------------------------------- the state

    get _archiveDays() {
      return this._archiveDraft ?? this._influx?.archive?.days ?? 3;
    }

    async _loadArchive() {
      if (!this._influx?.connected || !this._influx.archive || this._archiveLoading) return;
      this._archiveLoading = true;
      try {
        const { options } = this._influx.archive;
        const days = options.includes(this._archiveDays) ? this._archiveDays : options.at(-1);
        this._archive = await this._ws("influx_archive", days ? { days } : {});
        this._influx = { ...this._influx, archive: this._archive.status };
        this._archiveUnread = false;
      } catch {
        // what is shown stays; without anything the section says so
        this._archiveUnread = true;
      } finally {
        this._archiveLoading = false;
      }
      this._archiveEnded();
      this._archiveAgain();
    }

    /** It works behind the page: follow it while the page is open. */
    _archiveAgain() {
      clearTimeout(this._archiveLook);
      if ((this._influx?.archive?.running || this._archiveEnd) && this.isConnected) this._archiveLook = setTimeout(() => this._loadArchive(), LOOK_AGAIN);
    }

    /** The message at the end of a shortening, also of one that went on behind the page. */
    _archiveEnded() {
      const end = this._archiveEnd;
      const { last, running } = this._influx.archive;
      if (!end || running) return;
      if (last && last.at !== end.before) {
        this._archiveEnd = undefined;
        if (last.error || !last.entities) this._showToast(this._archiveNotDone(last));
        // more days than before: nothing went
        else if (!end.longer) this._showToast(this.t(last.undo === false ? "arch_done_final" : "arch_done", { size: bytes(last.bytes, this.lang) }) + this._archiveLeft(last));
      } else if (Date.now() > end.until) this._archiveEnd = undefined;
    }

    /** A button that is gone or waits takes the focus with it: on to the first of these that is there. */
    async _archiveFocus(...places) {
      await this.updateComplete;
      const now = this.renderRoot.activeElement;
      if (now && !now.disabled) return;
      const found = places.map((at) => this.renderRoot.querySelector(`#sec-influx-archive ${at}`));
      found.find((el) => el && !el.disabled)?.focus({ preventScroll: true });
    }

    async _archiveSwitch(names, on, final = false) {
      this._state.begin("archive");
      try {
        let status;
        for (let i = 0; i < names.length; i += AT_ONCE) status = await this._ws("influx_archive_switch", { names: names.slice(i, i + AT_ONCE), on, ...(final && { final }) });
        this._influx = { ...this._influx, archive: status };
        this._archiveStay = new Set([...(this._archiveStay || []), ...names]);
        this._showToast(this.t(on ? "arch_switched_on" : "arch_switched_off", { n: number(names.length, this.lang) }),
          { label: this.t("undo_button"), run: () => this._archiveSwitch(names, !on) });
        this._loadInfluxList();
      } catch (err) {
        this._showToast(this._errorText(err));
      } finally {
        this._state.end();
      }
      await this._loadArchive();
    }

    /** On: asked where InfluxDB kept the values longer so far than it keeps the archive. */
    async _archiveOn(names) {
      const t = this.t;
      const rows = this._archive?.rows || {};
      const ends = names.filter((id) => rows[id]?.ends);
      if (!ends.length) {
        await this._archiveSwitch(names, true);
        return;
      }
      this._archiveRed({
        title: t("arch_ends_title"),
        about: ends.length === 1 ? html`<p><b>${this._archiveName(ends[0])}</b></p>` : nothing,
        confirm: t("arch_ends_do"),
        action: () => this._archiveSwitch(names, true, true),
        lines: () => this._line("mdi:database-clock-outline", t("arch_ends", { time: this._influxTime(rows[ends[0]].ends) }), number(ends.length, this.lang), ends.map((id) => this._archiveName(id)), ends.length),
      });
    }

    /** Off: Home Assistant keeps more again, and what waited for InfluxDB goes. Asked where one of them is so. */
    _archiveOff(id, then) {
      const t = this.t;
      const { standard } = this._influx.archive;
      const row = this._archive?.rows[id];
      const about = html`<p><b>${this._archiveName(id)}</b></p>${row?.short ? html`<p>${t("arch_off_text", { days: row.before || standard })}</p>` : nothing}`;
      if (row?.loses) {
        const { days, bytes: size } = row.loses;
        this._archiveRed({
          title: t("arch_off_title"), about, confirm: t("arch_off"),
          action: async () => { await this._archiveSwitch([id], false, true); await then?.(); },
          lines: () => this._line("mdi:history", t("arch_loses", { n: days }), size ? bytes(size, this.lang) : ""),
        });
      } else if (row?.short) this._state.ask({ title: t("arch_off_title"), body: about, confirm: t("arch_off"), action: () => this._archiveSwitch([id], false) });
      else this._archiveSwitch([id], false);
    }

    /**
     * A question about something that goes for good: in red, with a tick.
     * @param {{ title: string, about?: unknown, confirm: string, action: () => unknown, lines: () => unknown }} ask
     */
    _archiveRed({ title, about = nothing, confirm, action, lines }) {
      this._yes = false;
      this._state.ask({
        title, confirm, action, danger: true, disabled: true, wait: this.t("copy_yes_wait"),
        body: () => html`${about}${this._gonePart(this.t("copy_later_title"), lines())}`,
      });
    }

    // ------------------------------------------------------------ section

    _archiveName(id) {
      return this.hass?.states?.[id]?.attributes?.friendly_name || this._rowById(id)?.name || id;
    }

    /** What it is, in one line; also for the closed section. */
    _archiveSaid(a) {
      const t = this.t;
      return a.short ? t("arch_active", { days: t("days", { n: a.days }) }) : a.on ? t("arch_copied", { n: number(a.on, this.lang) }) : t("arch_off_state");
    }

    _renderArchive() {
      const s = this._influx;
      const a = s?.connected && s.archive;
      if (!a) return nothing;
      const t = this.t;
      const bad = a.on && (a.error || a.problems);
      return this._section("influx-archive", {
        title: t("arch_title"),
        icon: "mdi:archive-arrow-down-outline",
        sub: bad ? t("influx_problem") : a.on ? this._archiveSaid(a) : t("long_archive"),
        value: a.on ? "" : t("arch_off_state"),
        warn: !!bad,
        fold: true,
        open: !!(bad || a.running),
        state: bad ? "look" : "",
      }, () => this._archiveBody(a));
    }

    _archiveNote(icon, text, cls = "") {
      return html`<p class="influx-made ${cls}"><ha-icon icon=${icon}></ha-icon><span>${text}</span></p>`;
    }

    /** Two tracks on one time axis: the last days in both, the rest in InfluxDB only. */
    _archiveSpans(days, standard) {
      const t = this.t;
      const { keep } = this._influx.archive;
      const share = Math.max(6, Math.min(40, (days / standard) * 40));
      const time = keep ? t("days", { n: keep }) : t(this._influxUnsaid ? "influx_time_unsaid" : "stats_ret_forever");
      return html`<div class="influx-spans arch-spans">
        <span class="name">Home Assistant</span><div class="track" aria-hidden="true"><i style="width:${share}%"></i></div><span class="from">${t("days", { n: days })}</span>
        <span class="name">InfluxDB</span><div class="track" aria-hidden="true"><i class="influx" style="width:100%"></i></div><span class="from">${time}</span></div>`;
    }

    _archiveReason(key) {
      return STAYS.includes(key) ? this.t(`arch_stays_${key}`) : this._influxError(key);
    }

    _archiveBody(a) {
      const t = this.t;
      const list = this._archive;
      if (!list) return this._archiveUnread ? this._influxUnread(() => this._loadArchive(), !!this._archiveLoading) : html`<p class="muted small"><span class="spinner"></span></p>`;
      const count = (n) => number(n, this.lang);
      const rows = Object.entries(list.rows).map(([id, r]) => ({ id, ...r }));
      const days = this._archiveDays;
      const waiting = rows.filter((r) => r.on && r.days && r.checked && !r.problem && (!r.short || days !== a.days));
      // more days than so far, and nothing new: that deletes nothing
      // right after an Undo the sizes are not known until the next analysis
      const frees = waiting.reduce((sum, r) => sum + r.frees, 0);
      const longer = days > a.days && waiting.every((r) => r.short);
      const busy = !!this._working || !!a.running;
      const locked = list.state !== "ready" ? list.state : null;
      return html`
        ${a.short
          ? html`<div class="influx-head ${a.error ? "bad" : ""}" role="status"><ha-icon icon=${a.error ? "mdi:pause-circle" : "mdi:check-circle"}></ha-icon>
              <div><b>${a.error ? t("arch_paused") : this._archiveSaid(a)}</b>${a.error ? html`<span class="muted small">${t("arch_paused_text")}</span>` : nothing}</div></div>`
          : html`<p>${t("arch_intro")}</p>`}
        ${locked === "keeps"
          ? html`<div class="banner"><ha-icon icon="mdi:timer-sand"></ha-icon><div class="txt">${t("arch_server_keeps", { n: count(this._influxServerDays || 0) })}
              <details class="hand-step"><summary class="small">${t("arch_server_how")}</summary><pre tabindex="0">ALTER RETENTION POLICY "autogen" ON "${this._influx.server.database}" DURATION INF</pre>
                <p class="small">${t("arch_server_how2")}</p></details></div></div>`
          : locked || a.error
          ? html`<div class="banner"><ha-icon icon="mdi:alert-outline"></ha-icon><div class="txt">${this._archiveWhy({ error: locked || a.error })}
              ${a.deadline ? html`<p class="small">${t("arch_deadline", { date: dateOnly(a.deadline, this.lang) })}</p>` : a.on ? html`<p class="small">${t("arch_nothing_goes")}</p>` : nothing}</div>
              <button class="btn arch-again" ?disabled=${busy} @click=${() => this._loadArchive()}>${t("influx_look_again")}</button></div>`
          : nothing}
        ${a.on
          ? html`<div class="kpis influx-kpis">
              <button class="kpi link" @click=${() => this._archiveBegin({ _archiveFilter: "on" })}><div class="v">${count(a.on)}<span class="go" aria-hidden="true">›</span></div><div class="l">${t("arch_kpi_on")}</div></button>
              ${a.freed ? html`<div class="kpi"><div class="v">${bytes(a.freed, this.lang)}</div><div class="l">${t("arch_kpi_freed")}</div></div>` : nothing}
              ${a.problems ? html`<button class="kpi link" @click=${() => this._archiveBegin({ _archiveFilter: "stays" })}><div class="v">${count(a.problems)}<span class="go" aria-hidden="true">›</span></div><div class="l">${t("arch_kpi_problems")}</div></button>` : nothing}</div>`
          : nothing}
        ${a.running
          ? html`<div class="arch-running" role="status"><b><span class="spinner"></span> ${t(`arch_run_${a.running.step}`)}</b>
              <div class="track" aria-hidden="true"><i style="width:${(100 * a.running.done) / (a.running.of || 1)}%"></i></div>
              <span class="muted small">${t("arch_run_of", { done: count(a.running.done), of: count(a.running.of) })} ${t("influx_leave")}</span></div>`
          : nothing}
        ${locked && !a.on ? nothing : a.options.length
          ? html`${this._archiveSpans(days, a.standard)}
              <label class="field influx-keep-all"><span>${t("arch_in_ha")}</span>
                <select class="arch-days" .value=${live(String(days))} ?disabled=${busy} @change=${(e) => { this._archiveDraft = Number(e.target.value); this._loadArchive(); }}>
                  ${a.options.map((n) => html`<option value=${n} ?selected=${n === days}>${t("days", { n })}</option>`)}</select></label>
              ${this._influxKeeps
                ? this._archiveNote("mdi:database-clock-outline", html`<button class="linklike" @click=${() => this._goTo("influx-keep")}>${t("arch_keep_link", { time: this._influxTime(a.keep || 0) })} <span aria-hidden="true">›</span></button>`)
                : nothing}
              ${a.on ? this._grafanaOf(rows.filter((r) => r.on).sort((x, y) => y.bytes - x.bytes)[0]?.id) : nothing}`
          : this._archiveNote("mdi:information-outline", t("arch_standard_short", { n: a.standard }))}
        ${this._archiveFailed(a)}
        ${waiting.length && !locked && !a.error && !a.running
          ? html`<div class="arch-next">${longer || !frees ? nothing : html`<p>${t("arch_waiting", { n: count(waiting.length), size: bytes(frees, this.lang) })}</p>`}
              <button class="btn primary arch-shorten" ?disabled=${busy} @click=${() => this._archiveLookFirst(days, longer)}>${t(longer ? "settings_save" : "arch_shorten")}</button></div>`
          : nothing}
        ${locked && !a.on ? nothing : this._archiveList(rows, busy || !!locked)}
        ${this._influxMore([...this._archiveLastSaid(a), t("arch_how"), t("arch_limits"), t("arch_back")])}`;
    }

    /** That the last change did not get through, and why; not twice while the banner above says why. */
    _archiveFailed({ last, error }) {
      if (!last?.error) return nothing;
      return this._archiveNote("mdi:alert-outline", last.error === error ? this.t("arch_not_done") : this._archiveNotDone(last), "warn-text");
    }

    _archiveNotDone(last) {
      return [this.t("arch_not_done"), last.error ? this._archiveWhy(last) : ""].filter(Boolean).join(" ") + this._archiveLeft(last);
    }

    /** Those another time was chosen for between the preview and the deletion. */
    _archiveLeft(last) {
      return last.left_out && !last.error ? ` ${this.t("arch_left_out", { n: number(last.left_out, this.lang) })}` : "";
    }

    /**
     * Why it stopped, in words: never a key, never a gap where a number is missing.
     * @param {{ error: string, reason?: string, detail?: string }} why
     */
    _archiveWhy({ error, reason, detail }) {
      const said = (key, vars) => { const text = this.t(key, vars); return text === key ? this.t("arch_failed") : text; };
      if (error === "failed") return this.t("arch_failed");
      if (error !== "blocked") return said(`err_influx_${error}`);
      if (!detail && reason === "no_space") return this.t("small_err_no_space");
      if (!detail && reason === "integrity_error") return this.t("integrity_error");
      return said(`blocked_${reason}`, { detail: detail || "–", need: bytes(Number(detail) || 0, this.lang) });
    }

    _archiveLastSaid({ last }) {
      if (!last || last.error || !last.entities) return [];
      const said = this.t("arch_last_text", { date: dateOnly(last.at, this.lang), n: number(last.entities, this.lang), size: bytes(last.bytes, this.lang) });
      return [`${this.t("arch_last")}, ${said}`];
    }

    // ----------------------------------------------------------- the list

    _archiveBegin(change) {
      Object.assign(this, change);
      this._archiveStay = undefined;
      this._archiveLimit = FIRST;
      this._archiveTurned = new Set();
      this._archiveLimits = {};
      this.requestUpdate();
    }

    _archiveRow(r, busy, device) {
      const t = this.t;
      const name = this._archiveName(r.id);
      const short = device && name.startsWith(`${device} `) ? name.slice(device.length + 1) : name;
      const why = r.problem
        ? ["mdi:alert-outline", r.problem === "refused" ? t("arch_refused", { n: number(r.missing || 0, this.lang) }) : this._archiveReason(r.problem)]
        : r.locked ? ["mdi:lock-outline", t(`arch_locked_${r.locked}`)]
        : r.on && !r.checked ? ["mdi:sync", t("arch_stays_unchecked")]
        : r.why && !r.short ? ["mdi:information-outline", r.days ? t("arch_longer", { n: r.days, why: t(`arch_stays_${r.why}`) }) : t(`arch_stays_${r.why}`)]
        : r.on ? ["mdi:check", t(r.short ? "arch_is_short" : "arch_is_checked", { n: number(r.values || 0, this.lang) })]
        : r.longer && !r.on ? ["mdi:clock-plus-outline", t("arch_so_far", { days: t("days", { n: r.longer }) })]
        : null;
      return html`<li class="switch-line"><span class="what"><label class="name" for=${`arch-${r.id}`}>${short}</label>
          <span class="why small">${why ? html`<ha-icon icon=${why[0]}></ha-icon>` : nothing}<span>${[bytes(r.bytes, this.lang), why?.[1]].filter(Boolean).join(" · ")}</span></span></span>
        <input type="checkbox" role="switch" id=${`arch-${r.id}`} aria-label=${name} .checked=${live(!!r.on)} ?disabled=${(busy && !r.on) || !!r.locked}
          @change=${(e) => { const on = e.target.checked; if (!on || r.ends) e.target.checked = !on; if (on) this._archiveOn([r.id]); else this._archiveOff(r.id); }} /></li>`;
    }

    /** All of them by device, as in the list of what is sent. */
    _archiveGroups(rows, busy) {
      const devices = new Map((this._influxList?.rows || []).map((r) => [r.id, r]));
      const groups = this._influxGroups(rows.map((r) => ({ ...r, device: devices.get(r.id)?.device, device_id: devices.get(r.id)?.device_id })));
      const n = (value) => number(value, this.lang);
      return groups.map((g) => this._influxGroup(g, groups.length <= FEW, {
        turnedIn: "_archiveTurned", limitsIn: "_archiveLimits", row: (r) => this._archiveRow(r, busy, g.device),
        said: this.t("arch_of", { n: n(g.rows.filter((r) => r.on).length), total: n(g.rows.length) }),
      }));
    }

    _archiveList(rows, busy) {
      const t = this.t;
      const counts = Object.fromEntries(Object.entries(FILTERS).map(([key, fits]) => [key, rows.filter(fits).length]));
      const now = this._archiveFilter || (counts.worth ? "worth" : counts.on ? "on" : "all");
      const q = (this._archiveSearch || "").trim().toLowerCase();
      const found = rows
        .filter((r) => (FILTERS[now](r) || this._archiveStay?.has(r.id)) && (!q || [r.id, this._archiveName(r.id)].some((v) => v.toLowerCase().includes(q))))
        .sort((a, b) => b.bytes - a.bytes || a.id.localeCompare(b.id));
      const limit = this._archiveLimit || FIRST;
      const worth = rows.filter(FILTERS.worth);
      // the others by size: the first ones bring the most
      const lines = now === "all" ? this._archiveGroups(found, busy) : found.map((r) => this._archiveRow(r, busy));
      return html`<div class="influx-block arch-what"><b class="cap">${t("arch_which")}</b>
        <p class="muted small">${t("arch_switch_text")}</p>
        <input type="search" class="influx-search" placeholder=${t("influx_search")} aria-label=${t("influx_search")} .value=${live(this._archiveSearch || "")}
          @input=${(e) => this._archiveBegin({ _archiveSearch: e.target.value, _archiveFilter: e.target.value ? "all" : undefined })} />
        <div class="influx-filters" role="group" aria-label=${t("influx_filter")}>${Object.keys(FILTERS)
          .filter((key) => counts[key] || key === "all" || key === now)
          .map((key) => html`<button class="chip" aria-pressed=${key === now ? "true" : "false"} @click=${() => this._archiveBegin({ _archiveFilter: key })}>${t(`arch_f_${key}`)}
            <span class="count">${number(counts[key], this.lang)}</span></button>`)}</div>
        ${now === "worth" && worth.length > 1
          ? html`<button class="btn arch-all" ?disabled=${busy} @click=${() => this._archiveAll(worth.map((r) => r.id))}>${t("arch_all_on", { n: number(worth.length, this.lang), size: bytes(worth.reduce((sum, r) => sum + r.frees, 0), this.lang) })}</button>`
          : nothing}
        ${lines.length ? html`<ul class="influx-pick">${lines.slice(0, limit)}</ul>` : html`<p class="muted small">${t("influx_none_found")}</p>`}
        ${lines.length > limit
          ? html`<button class="btn" @click=${() => { this._archiveLimit = limit + PAGE; this.requestUpdate(); }}>${t("show_more", { n: number(Math.min(PAGE, lines.length - limit), this.lang) })}</button>`
          : nothing}</div>`;
    }

    /** The button goes with what it switched: the focus stays at the list. */
    async _archiveAll(names) {
      await this._archiveOn(names);
      if (this._dialog) return;
      await this._archiveFocus('.influx-filters .chip[aria-pressed="true"]');
    }

    // ------------------------------------------- shorter in Home Assistant

    async _archiveLookFirst(days, longer) {
      this._state.begin("archive");
      /** @type {any} */
      let p;
      try {
        p = await this._ws("influx_archive_shorten", { days, dry_run: true });
      } catch (err) {
        this._showToast(this._errorText(err));
        return;
      } finally {
        this._state.end();
      }
      if (p.entities && longer) await this._archiveCut(p, true);
      else if (p.entities) this._archiveAsk(p);
      else await this._loadArchive();
    }

    async _archiveCut(p, longer = false) {
      this._state.begin("archive");
      const before = this._influx.archive.last?.at;
      try {
        const status = await this._ws("influx_archive_shorten", { days: p.days, expect: p.plan });
        this._influx = { ...this._influx, archive: /** @type {any} */ (status) };
        this._archiveDraft = undefined;
        this._archiveEnd = { before, longer, until: Date.now() + END_WITHIN };
      } catch (err) {
        this._showToast(this._errorText(err));
      } finally {
        this._state.end();
      }
      await this._loadArchive();
      this._loadOverview();
      await this._archiveFocus(".arch-shorten", ".arch-days", '.influx-filters .chip[aria-pressed="true"]');
    }

    _archiveAsk(p) {
      const t = this.t;
      const n = (value) => number(value, this.lang);
      const names = (ids) => ids.map((id) => this._archiveName(id));
      const stays = [...new Set(Object.values(p.stays))].map((why) => [why, Object.keys(p.stays).filter((id) => p.stays[id] === why)]);
      const longer = Object.keys(p.longer);
      const were = Object.keys(p.were_longer);
      const damaged = this._dbDamaged();
      const stop = damaged || !p.safety.space.ok;
      // with an undo file the first deletion comes back; anything else is for good at once
      const back = p.safety.backup.action === "undo";
      this._yes = false;
      this._state.ask({
        title: t("arch_ask", { days: t("days", { n: p.days }) }),
        danger: true,
        typed: p.entities >= TYPED_FROM ? p.entities : 0,
        stop,
        disabled: true,
        wait: damaged ? t("cl_damaged_title") : stop ? undefined : t("copy_yes_wait"),
        confirm: t("arch_do"),
        action: () => this._archiveCut(p),
        body: () => html`${this._damagedNote(damaged)}
          ${this._gonePart(t("arch_from_then"), [
            ...(p.bytes && !back ? [this._line("mdi:history", t("copy_history_of", { n: n(p.entities) }), bytes(p.bytes, this.lang), names(p.entity_ids), p.entities)] : []),
            this._line("mdi:calendar-clock-outline", t("arch_goes_after", { n: p.days })),
            ...(p.without ? [this._line("mdi:help-circle-outline", t("arch_goes_without"), n(p.without))] : []),
            ...(were.length ? [this._line("mdi:clock-minus-outline", t("arch_were_longer"), n(were.length), were.map((id) => `${this._archiveName(id)}: ${t("arch_so_far", { days: t("days", { n: p.were_longer[id] }) })}`), were.length, Infinity)] : []),
            this._noCopyLine(p.safety),
          ], !stop)}
          <div class="copy-tiles">${!p.bytes ? nothing : back
              ? this._tile("undo", "mdi:undo-variant", bytes(p.bytes, this.lang), t("copy_tile_undo"))
              : this._tile("gone", "mdi:delete-forever-outline", bytes(p.bytes, this.lang), t("copy_tile_gone"))}
            ${this._tile("", "mdi:shape-outline", n(p.entities), t("influx_keep_affected"))}</div>
          ${p.before && p.bytes
            ? html`<div class="influx-bars">${this._influxBar(t("influx_today"), 1, bytes(p.before, this.lang), "now")}
                ${this._influxBar(t("influx_then"), 1 - p.bytes / p.before, t("influx_about", { size: bytes(p.before - p.bytes, this.lang) }), "less")}</div>`
            : nothing}
          <div class="copy-part"><ul>
            ${this._line("mdi:check-all", t("arch_checked"), n(p.values), names(p.entity_ids), p.entities)}
            ${p.no_statistics.length ? this._line("mdi:chart-line-variant", t("arch_no_curve", { n: p.days }), n(p.no_statistics.length), names(p.no_statistics)) : nothing}
            ${p.dashboards ? this._line("mdi:view-dashboard-outline", t("arch_dashboards", { n: p.days }), n(p.dashboards)) : nothing}
            ${longer.length ? this._line("mdi:clock-plus-outline", t("arch_some_longer"), n(longer.length), longer.map((id) => `${this._archiveName(id)}: ${t("days", { n: p.longer[id] })}`)) : nothing}
            ${stays.map(([why, ids]) => this._line("mdi:shield-check-outline", `${t("arch_stay")} ${this._archiveReason(why)}`, n(ids.length), names(ids)))}</ul></div>
          <p class="muted small">${t("arch_own_time")}</p>
          ${this._checksFold(p.safety)}`,
      });
    }

    /** In a preview of other settings: what goes at night, once InfluxDB has it. */
    _archivedLater(p) {
      const a = p.archived;
      return a ? this._line("mdi:database-clock-outline", this.t("arch_later"), bytes(a.bytes, this.lang), a.names.map((id) => this._archiveName(id)), a.entities) : nothing;
    }

    // ----------------------------------------------- in the entity's sheet

    _archiveOf(entityId) {
      const a = this._influx?.connected && this._influx.archive;
      if (!a) return nothing;
      const row = this._archive?.rows[entityId];
      if (!row) return nothing;
      const t = this.t;
      const label = t("arch_it");
      const text = row.locked ? t(`arch_locked_${row.locked}`)
        : row.problem === "refused" ? t("arch_refused", { n: number(row.missing || 0, this.lang) })
        : row.problem ? this._archiveReason(row.problem)
        : row.on ? t("arch_it_on")
        : t("arch_it_off");
      const free = this._archive.state === "ready" && !this._working && !row.locked;
      return html`<div class="switch-line influx-one"><span class="what"><span class="name">${label}</span><span class="why small">${text}</span></span>
        <input type="checkbox" role="switch" aria-label=${label} .checked=${live(!!row.on)} ?disabled=${!row.on && !free}
          @change=${(e) => { const on = e.target.checked; if (!on || row.ends) e.target.checked = !on; if (on) this._archiveOn([entityId]); else this._archiveOff(entityId); }} /></div>`;
    }

    _isArchived(entityId) {
      return !!this._archive?.rows[entityId]?.on;
    }
  };
