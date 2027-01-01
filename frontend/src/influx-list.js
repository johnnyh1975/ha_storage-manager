// What goes to InfluxDB (influx_pick.py): one list with a switch for each entity, and the same switch in its sheet.
import { html, nothing } from "lit";
import { live } from "lit/directives/live.js";
import { deviceIcon } from "./device-icon.js";
import { dateOnly, number, percent } from "./format.js";

// devices shown at first, and entities of one device
const FIRST = 5;
const PAGE = 20;
const ROWS = 30;
// so few devices found: they open by themselves
const FEW = 3;
// from here on a share shows as more than nothing
const LEAST_SHARE = 0.005;
// the file is written five seconds after the last switch: then look again
const LOOK_AGAIN = 6500;

const FILTERS = {
  all: () => true,
  sent: (r) => r.sent,
  not_sent: (r) => !r.sent,
  changed: (r) => r.changed,
  new: (r) => r.new,
  hint: (r) => r.hint,
  // a list of its own (influx-refused.js)
  refused: () => false,
};
// always there; the others only while they hold something
const ALWAYS = ["all", "sent", "not_sent"];

/** @param {typeof import("./panel.js").PanelBase} Base */
export const InfluxList = (Base) =>
  class extends Base {
    // ----------------------------------------------------------- the state

    async _loadInfluxList() {
      await this._influxAskList("influx_entities");
    }

    /** One after the other, so that the last switch is the one that stays. */
    _influxAskList(type, data) {
      const ask = async () => {
        try {
          const list = await this._ws(type, data);
          // a switch meanwhile knows better; its own answer follows
          if (!this._influxWaiting) this._influxList = list;
          this._influxListFailed = false;
          clearTimeout(this._influxLook);
          if (list.pending) this._influxLook = setTimeout(() => this._loadInfluxList(), LOOK_AGAIN);
          return true;
        } catch (err) {
          if (type !== "influx_entities") this._showToast(this._errorText(err));
          else this._influxListFailed = true;
          return false;
        }
      };
      return (this._influxQueue = (this._influxQueue || Promise.resolve()).then(ask));
    }

    /**
     * Switch at once; the answer says what applies.
     * @param {string} id
     * @param {boolean} on
     * @param {{ name?: string, undo?: boolean }} [options]
     */
    async _influxSwitch(id, on, { name, undo = true } = {}) {
      const list = this._influxList;
      this._influxStay = new Set([...(this._influxStay || []), id]);
      const set = (r) => (r.id === id ? { ...r, sent: on, pending: true } : r);
      const row = list.rows.find((r) => r.id === id);
      const more = row && !row.gone && row.sent !== on ? (on ? 1 : -1) : 0;
      this._influxList = { ...list, rows: list.rows.map(set), patterns: list.patterns.map(set), sent: list.sent + more, error: null };
      this._influxWaiting = (this._influxWaiting || 0) + 1;
      // free again before the answer is read, so that the last one counts
      this._influxQueue = (this._influxQueue || Promise.resolve()).then(() => { this._influxWaiting -= 1; });
      const done = await this._influxAskList("influx_switch", { names: [id], on });
      if (!done) return this._loadInfluxList();
      const restart = this._influx?.restart;
      if (!name && !restart) return undefined; // in the sheet the line below the switch says it
      const text = restart ? this.t("influx_from_restart") : this.t(on ? "influx_switched_on" : "influx_switched_off", { name });
      this._showToast(text, undo && name ? { label: this.t("undo_button"), run: () => this._influxSwitch(id, !on, { name, undo: false }) } : undefined);
      return undefined;
    }

    // -------------------------------------------------------------- a row

    /** Its name, below its device without the device's own name. */
    _influxName(row, device) {
      const name = this.hass?.states?.[row.id]?.attributes?.friendly_name || row.id;
      return device && name.startsWith(`${device} `) ? name.slice(device.length + 1) : name;
    }

    /** Why it is sent or not. */
    _influxWhy(row) {
      const t = this.t;
      if (row.pending) return ["mdi:sync", t("influx_pending")];
      const icon = { on: "mdi:plus-circle-outline", off: "mdi:minus-circle-outline", named: "mdi:lock-outline", shut_out: "mdi:lock-outline" }[row.why];
      const why = t(`influx_by_${row.why}`, { name: row.by });
      if (row.gone) return [icon, `${why} · ${t("influx_no_state")}`];
      return row.new && !row.changed ? ["mdi:new-box", `${t("influx_new_since", { date: dateOnly(row.new, this.lang) })} · ${why}`] : [icon, why];
    }

    _influxWhyLine(row) {
      const [icon, text] = this._influxWhy(row);
      return html`<span class="why small ${row.changed ? "mine" : ""}">${icon ? html`<ha-icon icon=${icon}></ha-icon>` : nothing}<span>${text}
        ${row.locked ? html`<button class="linklike" @click=${() => this._influxLocked(row)}>${this.t("influx_why_locked")}</button>` : nothing}</span></span>`;
    }

    /** `id`: for the label that is its name; the sheet has none, the list may be behind it. */
    _influxToggle(row, label, name, id) {
      const ready = this._influxList.state === "ready" && !row.locked;
      return html`<input type="checkbox" role="switch" id=${id || nothing} aria-label=${label} .checked=${live(row.sent)} ?disabled=${!ready}
        @change=${(e) => {
          if (e.target.checked || !this._isArchived(row.id)) this._influxSwitch(row.id, e.target.checked, { name });
          else {
            e.target.checked = true;
            this._influxOffAsk(row, name);
          }
        }} />`;
    }

    /** One that is archived: without sending there is no archive either. */
    _influxOffAsk(row, name) {
      const t = this.t;
      if (this._archive?.rows[row.id]?.loses) {
        // something goes for good: the archive's own question, and sending ends after it
        this._archiveOff(row.id, () => !this._isArchived(row.id) && this._influxSwitch(row.id, false, { name, undo: false }));
        return;
      }
      this._state.ask({
        title: t("arch_send_off_title"),
        body: html`<p><b>${this._influxName(row)}</b></p><p>${t("arch_send_off_text")}</p>`,
        confirm: t("arch_send_off"),
        action: async () => {
          await this._influxSwitch(row.id, false, { name, undo: false });
          await this._loadArchive();
        },
      });
    }

    _influxShare(share) {
      return share == null ? "" : share < LEAST_SHARE ? `< ${percent(0.01, this.lang)}` : percent(share, this.lang);
    }

    /**
     * @param {any} row
     * @param {{ device?: string, hint?: unknown }} [options]
     */
    _influxRow(row, { device, hint } = {}) {
      const t = this.t;
      const full = this._influxName(row);
      const share = hint ? this._influxShare(row.share) : "";
      return html`<li class="switch-line"><span class="what"><label class="name" for=${`influx-${row.id}`}>${this._influxName(row, device)}</label>
          ${hint && row.hint && !row.pending ? html`<span class="why small">${t(`influx_why_${row.hint}`)}${share ? ` · ${t("influx_share", { share })}` : ""}</span>` : nothing}
          ${hint && row.hint && !row.pending && !row.locked ? nothing : this._influxWhyLine(row)}</span>
        ${this._influxToggle(row, full, full, `influx-${row.id}`)}</li>`;
    }

    /** Several of one kind that come and go, switched as one. */
    _influxPattern(p) {
      const t = this.t;
      const name = (this.hass?.states?.[p.example]?.attributes?.friendly_name || p.example).replaceAll("[0-9]*", "*");
      const label = p.count > 1 ? t("influx_and_more", { name, n: number(p.count - 1, this.lang) }) : name;
      const share = this._influxShare(p.share);
      const why = p.pending ? t("influx_pending") : p.sent ? `${t("influx_why_short_lived")}${share ? ` · ${t("influx_share", { share })}` : ""}` : t("influx_by_off");
      return html`<li class="switch-line"><span class="what"><label class="name" for=${`influx-${p.id}`}>${label}</label><span class="why small">${why}</span></span>
        ${this._influxToggle(p, label, label, `influx-${p.id}`)}</li>`;
    }

    /** One the YAML names: which line to take out there. */
    _influxLocked(row) {
      const t = this.t;
      const { auto } = this._influxList;
      this._state.ask({
        title: this._influxName(row),
        body: html`<p>${t("influx_locked_text")}</p><pre tabindex="0">- ${row.id}</pre>
          <p>${t("influx_locked_then")}</p>
          ${row.why === "named" && !auto?.yaml.length ? html`<p class="warn-text">${t("influx_locked_last")}</p>` : nothing}`,
        info: true,
      });
    }

    // ----------------------------------------------------------- the list

    _influxFind(rows) {
      const q = (this._influxSearch || "").trim().toLowerCase();
      const stay = this._influxStay;
      const fits = FILTERS[this._influxFilter || "all"];
      return rows.filter((r) => (fits(r) || stay?.has(r.id)) && (!q || [r.id, this._influxName(r), r.device].some((v) => (v || "").toLowerCase().includes(q))));
    }

    /** By device; without one by kind. */
    _influxGroups(rows) {
      const groups = new Map();
      for (const row of rows) {
        const domain = row.id.split(".")[0];
        const key = row.device_id || domain;
        if (!groups.has(key)) groups.set(key, { key, device: row.device, name: row.device || this._integrationName(domain), rows: [] });
        groups.get(key).rows.push(row);
      }
      return [...groups.values()].sort((a, b) => a.name.localeCompare(b.name, this.lang));
    }

    /** Another filter or search: begin from the top. */
    _influxBegin(change) {
      Object.assign(this, change);
      this._influxStay = undefined;
      this._influxTurned = new Set();
      this._influxLimit = FIRST;
      this._influxLimits = {};
      this.requestUpdate();
    }

    /** `list`: another list by device, with its own fields for what is open, its rows and its count. */
    _influxGroup(g, few, list = {}) {
      const t = this.t;
      const { turnedIn = "_influxTurned", limitsIn = "_influxLimits", row = (r) => this._influxRow(r, { device: g.device }), said } = list;
      const turned = this[turnedIn] || new Set();
      const open = turned.has(g.key) !== few;
      const count = (n) => number(n, this.lang);
      // by all it has, so that a filter does not change it
      const icon = deviceIcon(this.hass, (this._influxList?.rows || []).filter((r) => r.device_id === g.key).map((r) => r.id).concat(g.device ? [] : g.rows[0].id), g.device);
      const limit = this[limitsIn]?.[g.key] || ROWS;
      const left = g.rows.length - limit;
      const turn = () => {
        const now = new Set(turned);
        now.has(g.key) ? now.delete(g.key) : now.add(g.key);
        this[turnedIn] = now;
        this.requestUpdate();
      };
      return html`<li class="dev"><button class="dev-head" aria-expanded=${open ? "true" : "false"} @click=${turn}>
          <span class="tri" aria-hidden="true">${open ? "▾" : "▸"}</span>
          <ha-icon icon=${icon} aria-hidden="true"></ha-icon><b>${g.name}</b>
          <span class="muted small">${said || t("influx_of", { sent: count(g.rows.filter((r) => r.sent).length), total: count(g.rows.length) })}${g.rows.some((r) => r.new) ? ` · ${t("influx_is_new")}` : ""}</span></button>
        ${open
          ? html`<ul>${g.rows.slice(0, limit).map(row)}</ul>
              ${left > 0
                ? html`<button class="btn" @click=${() => { this[limitsIn] = { ...this[limitsIn], [g.key]: limit + ROWS }; this.requestUpdate(); }}>${t("show_more", { n: Math.min(ROWS, left) })}</button>`
                : nothing}`
          : nothing}</li>`;
    }

    _influxChipsRow(list) {
      const t = this.t;
      const here = list.rows.filter((r) => !r.gone);
      const patterns = (sent) => list.patterns.filter((p) => p.sent === sent).length;
      const counts = {
        all: list.total,
        sent: list.sent,
        not_sent: list.total - list.sent,
        changed: list.rows.filter(FILTERS.changed).length + patterns(false),
        new: here.filter(FILTERS.new).length,
        hint: here.filter(FILTERS.hint).length + patterns(true),
        refused: this._refused?.rows.length || 0,
      };
      const now = this._influxFilter || "all";
      return html`<div class="influx-filters" role="group" aria-label=${t("influx_filter")}>${Object.keys(FILTERS)
        .filter((key) => counts[key] || ALWAYS.includes(key) || key === now)
        .map((key) => html`<button class="chip" aria-pressed=${key === now ? "true" : "false"} @click=${() => this._influxBegin({ _influxFilter: key })}>${t(`influx_f_${key}`)}
          <span class="count">${number(counts[key], this.lang)}</span></button>`)}</div>`;
    }

    _influxFound(list) {
      const t = this.t;
      const filter = this._influxFilter || "all";
      if (filter === "refused" && this._refused) return this._refusedList();
      const q = (this._influxSearch || "").trim().toLowerCase();
      const rows = this._influxFind(list.rows);
      const patterns = ["changed", "hint"].includes(filter)
        ? list.patterns.filter((p) => (p.sent === (filter === "hint") || this._influxStay?.has(p.id)) && (!q || p.id.toLowerCase().includes(q)))
        : [];
      if (!rows.length && !patterns.length) return html`<p class="muted small">${t("influx_none_found")}</p>`;
      const limit = this._influxLimit || FIRST;
      const more = (n) => n > 0
        ? html`<button class="btn influx-more" @click=${() => { this._influxLimit = limit + PAGE; this.requestUpdate(); }}>${t("show_more", { n: number(Math.min(PAGE, n), this.lang) })}</button>`
        : nothing;
      if (filter === "hint") {
        // by what they take, not by device: the first ones bring the most
        const all = [...rows, ...patterns].sort((a, b) => (b.share || 0) - (a.share || 0));
        const most = limit + PAGE;
        return html`<p class="muted small">${t("influx_hint_text")}</p>
          <ul class="influx-pick">${all.slice(0, most).map((r) => ("example" in r ? this._influxPattern(r) : this._influxRow(r, { hint: true })))}</ul>${more(all.length - most)}`;
      }
      const groups = this._influxGroups(rows);
      const few = groups.length <= FEW && (filter !== "all" || !!q);
      return html`<ul class="influx-pick">${patterns.map((p) => this._influxPattern(p))}${groups.slice(0, limit).map((g) => this._influxGroup(g, few))}</ul>
        ${more(groups.length - limit)}`;
    }

    /** A list that did not load: said, with the way to ask again. */
    _influxUnread(again, busy = false) {
      return html`<div class="banner list-unread" role="status"><ha-icon icon="mdi:alert-outline"></ha-icon><div class="txt">${this.t("load_failed")}</div>
        <button class="btn" ?disabled=${busy} @click=${again}>${this.t("influx_look_again")}</button></div>`;
    }

    _renderInfluxList(s) {
      const t = this.t;
      const list = this._influxList;
      const title = html`<b class="cap">${t("influx_choose_title")}</b>`;
      if (!list && this._influxListFailed) return html`<div class="influx-block influx-what">${title}${this._influxUnread(() => this._loadInfluxList())}</div>`;
      if (!list || list.state === "not_connected") return nothing;
      const note = (text) => html`<p class="influx-made"><ha-icon icon="mdi:alert-outline"></ha-icon><span>${text}</span></p>`;
      if (list.state === "unreadable" || list.state === "refused") return html`<div class="influx-block influx-what">${title}${note(t(`influx_${list.state}`))}</div>`;
      const count = (n) => number(n, this.lang);
      return html`${this._refusedNotice()}<div class="influx-block influx-what">${title}
          <p class="muted small">${t("influx_list_text")}${list.own_filter ? ` ${t("influx_list_yaml")}` : ""}</p>
          ${list.state === "ready" ? nothing : note(t("err_influx_lines"))}
          <div role="status">${list.error ? note(`${t("influx_taken_back")} ${this._influxError(list.error)}`) : nothing}</div>
          <div class="influx-sent"><span><b class="big">${count(list.sent)}</b> <span class="muted">${t("influx_of_all", { total: count(list.total) })}</span></span>
            <div class="track" aria-hidden="true"><i style="width:${(100 * list.sent) / (list.total || 1)}%"></i></div></div>
          <input type="search" class="influx-search" placeholder=${t("influx_search")} aria-label=${t("influx_search")} .value=${live(this._influxSearch || "")}
            @input=${(e) => this._influxBegin({ _influxSearch: e.target.value })} />
          ${this._influxChipsRow(list)}
          ${this._influxFound(list)}
          ${this._refusedIgnored()}
          ${list.analysed ? nothing : html`<p class="muted small">${t("influx_leave_later")}</p>`}
          ${s.restart && (s.choice.mode !== "all" || list.rows.some((r) => r.changed)) ? html`<p class="small">${t("influx_restart")}</p>` : nothing}
        </div>
        ${this._influxAuto(s, list)}`;
    }

    // -------------------------------------------------------- new devices

    /** What comes along by itself, and where to change that. */
    _influxAuto(s, { auto, state, own_filter }) {
      const t = this.t;
      const { all_areas, all_labels } = s.choice;
      const names = (key, all) => (all.length ? [t(key, { names: all.join(", "), n: all.length })] : []);
      const parts = [...names("influx_auto_yaml", auto.yaml), ...names("influx_auto_areas", auto.areas), ...names("influx_auto_labels", auto.labels)];
      const text = auto.kind === "some"
        ? t(parts.length ? "influx_auto_some" : "influx_auto_none", { what: parts.join(", ") })
        : t(auto.yaml.length ? "influx_auto_rest" : "influx_auto_all", { names: auto.yaml.join(", ") });
      // beside a filter that only leaves things out, everything else comes along as it is
      const along = own_filter && (auto.kind === "some" || auto.area_ids.length + auto.label_ids.length > 0) && all_areas.length + all_labels.length > 0;
      /** @type {[string, () => unknown]} */
      const link = state !== "ready" ? null : !own_filter ? ["influx_auto_choose", () => this._influxChoose()] : along ? ["influx_auto_along", () => this._influxAlong(s, auto)] : null;
      return html`<div class="influx-block influx-auto"><b class="cap">${t("influx_auto_title")}</b>
        <p class="muted small">${text}</p>
        ${link ? html`<button class="linklike influx-choose" ?disabled=${!!this._working} @click=${link[1]}>${t(link[0])}</button>` : nothing}</div>`;
    }

    /** Areas or labels as buttons to press. */
    _influxChips(d, key, all, legend, change) {
      return all.length
        ? html`<div class="influx-chips" role="group" aria-label=${legend}><div class="small muted">${legend}</div>
            ${all.map((i) => {
              const on = d[key].includes(i.id);
              return html`<button class="chip pick" aria-pressed=${on ? "true" : "false"} @click=${() => {
                d[key] = on ? d[key].filter((x) => x !== i.id) : [...d[key], i.id];
                change();
              }}>${i.name}</button>`;
            })}</div>`
        : nothing;
    }

    _influxAlong(s, auto) {
      const t = this.t;
      const d = { areas: [...auto.area_ids], labels: [...auto.label_ids] };
      const again = () => this._dialogAgain();
      this._state.ask({
        title: t("influx_auto_along"),
        body: () => html`<p>${t("influx_along_text")}</p>
          ${this._influxChips(d, "areas", s.choice.all_areas, t("influx_areas"), again)}
          ${this._influxChips(d, "labels", s.choice.all_labels, t("influx_labels"), again)}`,
        confirm: t("settings_save"),
        action: async () => {
          if (await this._influxAskList("influx_along", d)) this._showToast(this._influxSaid("influx_choose_saved"));
        },
      });
    }

    // ----------------------------------------------- in the entity's sheet

    _influxSwitchOf(entityId) {
      const row = this._influx?.connected && this._influxList?.rows.find((r) => r.id === entityId);
      if (!row) return nothing;
      const label = this.t("influx_send_it");
      return html`<div class="switch-line influx-one"><span class="what"><span class="name">${label}</span>${this._influxWhyLine(row)}</span>
        ${this._influxToggle(row, label)}</div>`;
    }
  };
