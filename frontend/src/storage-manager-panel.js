// Storage Manager sidebar panel.
import { LitElement, html, nothing } from "lit";
import { DatabaseSection, FIRST, LONG_DAYS, TIER_DAYS } from "./database-section.js";
import { HealthSection } from "./health-section.js";
import { DbHealth } from "./db-health.js";
import { OverviewSection } from "./overview-section.js";
import { CleanupSection, REC_JUMPS } from "./cleanup-section.js";
import { RulesSection } from "./rules-section.js";
import { BackupsSection } from "./backups-section.js";
import { BackupSetup } from "./backup-setup.js";
import { BackupPlan } from "./backup-plan.js";
import { InfluxSection } from "./influx-section.js";
import { DeletePreview } from "./delete-preview.js";
import { SettingsCopy } from "./settings-copy.js";
import { RescueSection } from "./rescue-section.js";
import { SmallBackups } from "./small-backups.js";
import { styles } from "./styles.js";
import "./components/sm-dialog.js";
import "./components/sm-detail-sheet.js";
import "./components/sm-facets.js";
import { TimeWindow } from "./components/time-window.js";
import "./components/sm-folder-explorer.js";
import { translator, locale, loadLanguage } from "./i18n.js";
import { before, changeCount, connectionLost, notReady, pagePath } from "./util.js";
import { TYPED_FROM, bytes, number, relativeTime, dateTime, setTimeSettings, setUnavailable } from "./format.js";

const DOMAIN = "storage_manager";
// of a file category, the rest folded
const PATHS_SHOWN = 3;
// The address this code was loaded from ends in its version. After an update
// the open page keeps the old code (an element cannot be registered twice)
// while Home Assistant already names the new address.
const versionOf = (url) => (url ? new URL(url, location.href).searchParams.get("v") : null);
const LOADED = versionOf(import.meta.url);
// 2.0: five areas; the activity is a page of its own without a tab
const TABS = ["overview", "cleanup", "database", "rules", "backups"];
// links and bookmarks from 1.x keep working
const ALIASES = { files: "cleanup", settings: "rules" };
const route = (hash) => {
  const name = ALIASES[hash] || hash;
  return TABS.includes(name) || name === "activity" ? name : null;
};
// areas that show entity rows (the list, recommendations, event types)
const ENTITY_TABS = ["overview", "database", "rules", "cleanup"];
// Commands that only read: when the connection to Home Assistant drops (a
// restart, the browser in the background, a long action on a slow system)
// they are simply sent again. Everything else changes something and is not
// repeated: the panel waits until Home Assistant is back and has finished,
// then reads the history to say whether it ran.
const READS = new Set([
  "apply_preview", "attribute_template", "backups", "dead_entities", "emergency_plan",
  "entities", "entity_detail", "folder_browse", "folder_roots", "health", "include_plan",
  "orphans", "overview", "preview", "raw_rows", "retention_whatif", "statistics_age_plan",
  "switched_off", "undo_preview", "unused_statistics", "writers", "write_heatmap",
  "influx_status", "influx_probe", "statistic_successors", "rescue_copies", "rescue_preview", "history", "gui_recorder_preview", "db_storage_preview",
  "settings_states", "settings_export", "settings_preview",
]);
const RETRY_DELAYS = [1000, 2000, 3000, 5000, 5000, 5000];
// after a lost answer: up to ten minutes to get back (a slow start), half
// an hour to finish
const RECONNECT_DELAYS = Array(200).fill(3000);
const FINISH_POLLS = 600;
// subscribing again after a reconnect: no limit, at most every 30 seconds
const SUBSCRIBE_DELAYS = [1000, 2000, 3000, 5000, 10000, 20000, 30000];

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const REC_ICONS = {
  backups: "mdi:backup-restore",
  backups_rotation_off: "mdi:backup-restore",
  backups_offsite: "mdi:cloud-alert",
  files: "mdi:file-cabinet",
  orphans: "mdi:ghost-outline",
  statistics: "mdi:chart-box-outline",
  repack: "mdi:database-refresh",
  unused_attributes: "mdi:tag-off-outline",
  top_entities: "mdi:database-alert",
  unused_statistics: "mdi:chart-line-variant",
  dead_entities: "mdi:power-plug-off-outline",
  system_log_events: "mdi:text-box-remove-outline",
  system_log_rows: "mdi:text-box-remove-outline",
  debug_logging: "mdi:bug-outline",
  retention: "mdi:calendar-clock",
  switched_off: "mdi:toggle-switch-off-outline",
};


const svgIcon = (path) => html`<svg viewBox="0 0 24 24" width="24" height="24" aria-hidden="true">
  <path fill="currentColor" d=${path}></path></svg>`;
// the start of a problem the cleanup reports -> the panel's text for it
const CLEAN_ERRORS = [
  ["stopped: too little free space", "clean_err_stopped"],
  ["backup rotation skipped", "clean_err_agents"],
  ["docker cleanup needs the Supervisor", "clean_err_docker"],
  ["packages_missing", "packages_banner"],
  ["not enough free space for repack", "clean_err_repack_space"],
  ["backup integration not available", "clean_err_backup_integration"],
  ["purge still running", "clean_err_purge_running"],
  ["backup rotation is off", "clean_err_rotation_off"],
  ["file category kept", "clean_err_kept"],
];
const MENU = "M3,6H21V8H3V6M3,11H21V13H3V11M3,16H21V18H3V16Z";
const REFRESH = "M17.65,6.35C16.2,4.9 14.21,4 12,4A8,8 0 0,0 4,12A8,8 0 0,0 12,20C15.73,20 18.84,17.45 19.73,14H17.65C16.83,16.33 14.61,18 12,18A6,6 0 0,1 6,12A6,6 0 0,1 12,6C13.66,6 15.14,6.69 16.22,7.78L13,11H20V4L17.65,6.35Z";
const COG = "M12,15.5A3.5,3.5 0 0,1 8.5,12A3.5,3.5 0 0,1 12,8.5A3.5,3.5 0 0,1 15.5,12A3.5,3.5 0 0,1 12,15.5M19.43,12.97C19.47,12.65 19.5,12.33 19.5,12C19.5,11.67 19.47,11.34 19.43,11L21.54,9.37C21.73,9.22 21.78,8.95 21.66,8.73L19.66,5.27C19.54,5.05 19.27,4.96 19.05,5.05L16.56,6.05C16.04,5.66 15.5,5.32 14.87,5.07L14.5,2.42C14.46,2.18 14.25,2 14,2H10C9.75,2 9.54,2.18 9.5,2.42L9.13,5.07C8.5,5.32 7.96,5.66 7.44,6.05L4.95,5.05C4.73,4.96 4.46,5.05 4.34,5.27L2.34,8.73C2.21,8.95 2.27,9.22 2.46,9.37L4.57,11C4.53,11.34 4.5,11.67 4.5,12C4.5,12.33 4.53,12.65 4.57,12.97L2.46,14.63C2.27,14.78 2.21,15.05 2.34,15.27L4.34,18.73C4.46,18.95 4.73,19.03 4.95,18.95L7.44,17.94C7.96,18.34 8.5,18.68 9.13,18.93L9.5,21.58C9.54,21.82 9.75,22 10,22H14C14.25,22 14.46,21.82 14.5,21.58L14.87,18.93C15.5,18.67 16.04,18.34 16.56,17.94L19.05,18.95C19.27,19.03 19.54,18.95 19.66,18.73L21.66,15.27C21.78,15.05 21.73,14.78 21.54,14.63L19.43,12.97Z";

// marks the browser history step of an open dialog or detail sheet
const OWN_STEP = "storageManagerOpen";

class StorageManagerPanel extends InfluxSection(RescueSection(BackupPlan(SmallBackups(BackupSetup(BackupsSection(SettingsCopy(RulesSection(CleanupSection(OverviewSection(DbHealth(HealthSection(DatabaseSection(DeletePreview(LitElement)))))))))))))) {
  static properties = {
    hass: { attribute: false },
    narrow: { type: Boolean },
    route: { attribute: false },
    panel: { attribute: false },
    _tab: { state: true },
    _whatif: { state: true },
    _unused: { state: true },
    _unusedOpen: { state: true },
    _emergency: { state: true },
    _folds: { state: true },
    _dead: { state: true },
    _switched: { state: true },
    _okOpen: { state: true },
    _hiddenOpen: { state: true },
    _backupSetup: { state: true },
    _setupPick: { state: true },
    _setupDaily: { state: true },
    _small: { state: true },
    _influx: { state: true },
    _retention: { state: true },
    _retentionPick: { state: true },
    _retentionList: { state: true },
    _thinDraft: { state: true },
    _thinShown: { state: true },
    _smallDraft: { state: true },
    _deadSel: { state: true },
    _statsRet: { state: true },
    _statsDraft: { state: true },
    _statsPlan: { state: true },
    _outlook: { state: true },
    _copyStates: { state: true },
    _copyLoading: { state: true },
    _yes: { state: true },
    _thinOn: { state: true },
    _optionNames: { state: true },
    _includePlan: { state: true },
    _facets: { state: true },
    _facetsOpen: { state: true },
    _folder: { state: true },
    _folders: { state: true },
    _raw: { state: true },
    _tpl: { state: true },
    _overview: { state: true },
    _entities: { state: true },
    _backups: { state: true },
    _health: { state: true },
    _repackConvert: { state: true },
    _draft: { state: true },
    _selected: { state: true },
    _search: { state: true },
    _domain: { state: true },
    _onlyChanged: { state: true },
    _onlyOrphans: { state: true },
    _sort: { state: true },
    _limit: { state: true },
    _dialog: { state: true },
    _detail: { state: true },
    _view: { state: true },
    _openGroups: { state: true },
    _tmLevel: { state: true },
    _cleanOff: { state: true },
    _cleanOn: { state: true },
    _whyQuery: { state: true },
    _run: { state: true },
    _newRule: { state: true },
    _excNew: { state: true },
    _filterNew: { state: true },
    _bkPick: { state: true },
    _movePick: { state: true },
    _heat: { state: true },
    _history: { state: true },
    _movePreview: { state: true },
    _tmPick: { state: true },
    _measure: { state: true },
    _onlyAdvice: { state: true },
    _settingsDraft: { state: true },
    _pickNote: { state: true },
    _toast: { state: true },
    _working: { state: true },
    _error: { state: true },
  };

  static styles = styles;

  constructor() {
    super();
    this._window = new TimeWindow(this);
    this._tab = route(window.location.hash.replace("#", "")) || "overview";
    this._draft = new Map();
    this._selected = new Set();
    this._search = "";
    this._domain = "";
    this._onlyChanged = false;
    this._onlyOrphans = false;
    this._sort = "size";
    this._limit = FIRST;
    this._working = null;
  }

  get t() {
    const t = translator(this.hass);
    // a value nobody knows reads as the language's "n/a" everywhere
    setUnavailable(t("value_unavailable"));
    // times as the person set them in their profile (12/24 hours, time zone)
    setTimeSettings(this.hass?.locale, this.hass?.config);
    return t;
  }

  get lang() {
    return locale(this.hass);
  }

  connectedCallback() {
    super.connectedCallback();
    this._path = window.location.pathname;
    this._hashListener = () => {
      // Back from another area to the address without one: the overview
      const hash = window.location.hash.replace("#", "");
      const tab = route(hash) || (!hash && window.location.pathname === this._path ? "overview" : undefined);
      if (!tab || tab === this._tab) return;
      this._dialog = this._detail = undefined;
      this._setTab(tab, false);
    };
    // Back closes what is open first, as on a phone. For that, an open dialog or
    // detail sheet has a step of its own in the browser's history (see updated)
    this._ownStep = !!history.state?.[OWN_STEP];
    this._backListener = () => {
      const had = this._ownStep;
      this._ownStep = !!history.state?.[OWN_STEP];
      const hash = window.location.hash.replace("#", "");
      if (window.location.pathname !== this._path || (hash ? route(hash) : "overview") !== this._tab) return;
      if (this._dialog || this._detail) {
        this._closeTop();
        this._addStep(); // the sheet under the dialog
      } else if (had && !this._ownStep) history.back(); // closed before: its step is none for the person
    };
    window.addEventListener("popstate", this._backListener);
    window.addEventListener("hashchange", this._hashListener);
    this._resizeListener = () => {
      this._tabsEdge();
      this._edge(this.renderRoot?.querySelector("nav.jumpbar"));
    };
    window.addEventListener("resize", this._resizeListener);
    // Escape closes the open dialog, then the detail sheet, wherever the focus is
    this._keyListener = (e) => {
      if (e.key === "Tab") {
        this._trapFocus(e);
        return;
      }
      if (e.key !== "Escape") return;
      if (!this._dialog && !this._detail) return;
      this._closeTop();
      e.stopPropagation();
    };
    this.addEventListener("keydown", this._keyListener);
    // back in the page after Home Assistant showed another panel
    if (this._started) this._watch();
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    window.removeEventListener("hashchange", this._hashListener);
    window.removeEventListener("popstate", this._backListener);
    window.removeEventListener("resize", this._resizeListener);
    this.removeEventListener("keydown", this._keyListener);
    this._unwatch();
  }

  willUpdate(changed) {
    // a language that is a chunk of its own arrives after the first render:
    // draw the panel and its parts again once it is there
    if (changed.has("hass")) {
      loadLanguage(this.hass).then(async (loaded) => {
        if (!loaded) return;
        this.requestUpdate();
        await this.updateComplete;
        for (const part of this.renderRoot.querySelectorAll("sm-dialog, sm-detail-sheet, sm-facets, sm-folder-explorer")) part.requestUpdate();
      });
    }
  }

  updated(changed) {
    // something may have been set on this page: another earlier state then
    if (changed.has("_overview") && this._tab === "rules" && this._copyStates) this._loadCopyStates();
    // the dialog's body may read the panel's state (a function body): it is
    // drawn again with every render of the panel, as when it was part of it
    if (this._dialog && !changed.has("_dialog")) this.renderRoot.querySelector("sm-dialog")?.requestUpdate();
    if (changed.has("_dialog") || changed.has("_detail")) this._addStep();
    this._manageFocus(changed, "_dialog", ".dialog label.typed input, .dialog .actions .btn");
    this._manageFocus(changed, "_detail", ".sheet .icon-btn");
    this._runFocus(changed);
    if (changed.has("_tab") || changed.has("_overview")) {
      // on narrow screens the tab row scrolls: keep the active tab in view
      const active = this.renderRoot?.querySelector('nav.tabs [aria-current="page"]');
      const nav = active?.parentElement;
      if (nav && nav.scrollWidth > nav.clientWidth) {
        const left = active.getBoundingClientRect().left - nav.getBoundingClientRect().left + nav.scrollLeft;
        nav.scrollLeft = Math.max(0, left - (nav.clientWidth - active.offsetWidth) / 2);
      }
      this._tabsEdge();
    }
    this._edge(this.renderRoot?.querySelector("nav.jumpbar"));
    if (changed.has("_toast") || changed.has("_draft")) {
      // a message never covers the draft bar: it sits above it, however tall the bar wraps
      const bar = this.renderRoot?.querySelector(".draftbar");
      this.style.setProperty("--sm-draftbar-h", `${bar ? bar.offsetHeight : 0}px`);
    }
    if (changed.has("hass") && this.hass && !this._started) {
      this._started = true;
      this._loadOverview();
      this._loadTab(this._tab);
      this._watch();
    }
  }

  // ---------------------------------------------------- live updates

  _watch() {
    // Home Assistant pushes a message whenever data or the busy state change.
    // After a reconnect the panel subscribes again itself: the socket
    // library's own resubscribe comes too early after a restart, before
    // Storage Manager has registered its commands, and then is lost.
    const conn = this.hass?.connection;
    if (!conn || this._watching) return;
    this._watching = conn;
    this._onReady = () => {
      this._subscription = undefined; // gone with the old socket
      // once Storage Manager answers again: what changed while it was away
      this._subscribe(conn, () => {
        this._scheduleReload();
        this._loadTab(this._tab);
      });
    };
    conn.addEventListener("ready", this._onReady);
    this._subscribe(conn);
  }

  _unwatch() {
    this._watching?.removeEventListener?.("ready", this._onReady);
    this._watching = undefined;
    this._subscribing = undefined;
    const sub = this._subscription;
    this._subscription = undefined;
    sub?.then((unsub) => unsub?.()).catch(() => {});
  }

  _subscribe(conn, onSubscribed) {
    const attempt = {};
    this._subscribing = attempt;
    this._subscription = (async () => {
      for (let i = 0; ; i++) {
        try {
          const unsub = await conn.subscribeMessage(() => this._scheduleReload(), { type: `${DOMAIN}/subscribe` }, { resubscribe: false });
          // the panel left, or a newer attempt began, while this one waited
          if (this._subscribing !== attempt) {
            unsub().catch(() => {});
            return undefined;
          }
          onSubscribed?.();
          return unsub;
        } catch (err) {
          // Storage Manager is still starting (on a slow machine that takes
          // minutes), or the socket dropped again: keep trying while the
          // panel is open, less often the longer it takes
          if (!(notReady(err) || connectionLost(err)) || this._subscribing !== attempt) return undefined;
          await sleep(SUBSCRIBE_DELAYS[Math.min(i, SUBSCRIBE_DELAYS.length - 1)]);
          if (this._subscribing !== attempt) return undefined;
        }
      }
    })();
  }

  _trapFocus(e) {
    // Tab stays inside an open dialog (or the detail sheet): it is modal
    const box = this.renderRoot.querySelector(this._dialog ? ".dialog" : this._detail ? ".sheet" : ".none");
    if (!box) return;
    const items = [...box.querySelectorAll(
      'button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea, a[href], [tabindex]:not([tabindex="-1"])'
    )];
    if (!items.length) return;
    const first = items[0];
    const last = items[items.length - 1];
    const active = this.renderRoot.activeElement;
    if (e.shiftKey && (active === first || active === box || !box.contains(active))) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && (active === last || !box.contains(active))) {
      e.preventDefault();
      first.focus();
    }
  }

  _tabsEdge() {
    this._edge(this.renderRoot?.querySelector("nav.tabs"));
  }

  _manageFocus(changed, key, selector) {
    // move the focus into a dialog when it opens and back to where it came from
    if (!changed.has(key)) return;
    const was = changed.get(key);
    const now = this[key];
    // a dialog that replaces another one takes the focus too (the sheet only on opening);
    // the same one with its button enabled does not: someone is typing in it
    if (now && (!was || (key === "_dialog" && (now.body !== was.body || now.title !== was.title)))) {
      // one dialog replacing another keeps the original place to return to
      if (!was) this._returnFocus = this._returnFocus || this.renderRoot.activeElement;
      // a component renders after the panel: wait for it before moving the focus
      const parts = [...this.renderRoot.querySelectorAll("sm-dialog, sm-detail-sheet")];
      Promise.all(parts.map((p) => p.updateComplete)).then(() => {
        // on a phone the field to type in sits at the bottom: focusing it must not
        // scroll the title and the list of what goes out of view
        this.renderRoot.querySelector(selector)?.focus({ preventScroll: true });
        const box = this.renderRoot.querySelector(".dialog, .sheet");
        if (box) box.scrollTop = 0;
      });
    } else if (!now && was) {
      const back = this._returnFocus;
      this._returnFocus = undefined;
      if (back?.isConnected) back.focus();
    }
  }

  _runFocus(changed) {
    // a confirmed cleanup shows its steps at the top: the focus goes to them, and back
    // to where it was (or the open tab) when the card is closed
    if (!changed.has("_run")) return;
    const was = changed.get("_run");
    if (this._run && !was) {
      // found running after a reload: nobody clicked, so the focus stays
      if (this._run.adopted) return;
      this._runReturn = this.renderRoot.activeElement || undefined;
      this.renderRoot.querySelector("#run-title")?.focus({ preventScroll: false });
    } else if (!this._run && was) {
      const back = this._runReturn;
      this._runReturn = undefined;
      (back?.isConnected ? back : this.renderRoot.querySelector('nav.tabs [aria-current="page"]'))?.focus();
    }
  }

  // ------------------------------------------------------------------ data

  async _ws(type, data = {}) {
    if (READS.has(type)) return this._retry(() => this.hass.callWS({ type: `${DOMAIN}/${type}`, ...data }));
    // an action carries an id of its own: Home Assistant writes it into the
    // history entry, so after a lost answer the panel can look it up
    const request = `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
    try {
      return await this.hass.callWS({ type: `${DOMAIN}/${type}`, ...data, request_id: request });
    } catch (err) {
      if (!connectionLost(err)) throw err;
      throw await this._afterLostAnswer(request);
    }
  }

  async _retry(send, delays = RETRY_DELAYS) {
    for (let i = 0; ; i++) {
      try {
        return await send();
      } catch (err) {
        // the socket dropped, or Home Assistant is back but Storage Manager
        // not yet loaded
        if (!(connectionLost(err) || notReady(err)) || i >= delays.length) throw err;
        await sleep(delays[i]);
      }
    }
  }

  async _afterLostAnswer(request) {
    // The action was sent, its answer lost. Home Assistant keeps working on
    // it: wait until it is back and no longer busy, then the history entry
    // with the action's id says whether it ran. The error that comes back
    // says so in its text.
    this._showToast(this.t("lost_waiting"));
    const overview = () => this._retry(() => this.hass.callWS({ type: `${DOMAIN}/overview` }), RECONNECT_DELAYS);
    let ov = await overview();
    for (let i = 0; ov?.data?.busy && i < FINISH_POLLS; i++) {
      await sleep(3000);
      ov = await overview();
    }
    this._overview = ov;
    this._loadTab(this._tab);
    const mine = (ov?.history || []).filter((entry) => entry.request_id === request);
    const done = mine.find((entry) => entry.action !== "interrupted");
    const cut = mine.find((entry) => entry.action === "interrupted");
    const err = new Error(done ? "lost_ran" : cut ? "lost_interrupted" : "lost_unknown");
    err.action = done ? done.action : cut?.details?.interrupted_action;
    // it ran, but a safety step stopped it or a step failed: said as such
    err.details = done?.details;
    return err;
  }

  _scheduleReload() {
    clearTimeout(this._reloadTimer);
    this._reloadTimer = setTimeout(() => this._loadOverview(), 400);
  }

  async _loadOverview() {
    try {
      this._overview = await this._ws("overview");
      this._error = undefined;
      this._runAdopt(this._overview);
      this._runSeen(this._overview?.data?.busy);
    } catch (err) {
      this._error = err.message || String(err);
    }
    if (this._overview?.data?.emergency) await this._loadEmergency();
    else this._emergency = undefined;
    // the activity page shows the whole history: it follows each change too
    if (this._tab === "activity") await this._loadHistory();
    // how far the copy to InfluxDB is
    if (this._tab === "database" && this._influx?.connected) this._loadInflux();
  }

  async _retryLoad() {
    // the spinner while it tries again, then the page or the error once more
    this._error = undefined;
    await this._loadOverview();
  }

  async _loadEmergency() {
    try {
      this._emergency = await this._ws("emergency_plan");
    } catch (err) {
      this._emergency = undefined;
    }
  }

  async _loadEntities() {
    try {
      this._entities = await this._ws("entities");
    } catch (err) {
      this._showToast(this._errorText(err));
    }
  }

  async _loadUnused() {
    try {
      this._unused = await this._ws("unused_statistics");
    } catch (err) {
      this._unused = { items: [], off: [], bytes: 0, packages: false };
    }
  }

  /** Undone: when, under the label (the cell keeps at most the button; on a phone it would crush the label). */
  _undoneLine(h) {
    const u = h.details?.undo;
    if (!h.details?.undone || !u || typeof u !== "object") return nothing;
    return html`<div class="muted small">${this.t("undo_done_at")} · ${dateTime(h.details.undone, this.lang)}</div>`;
  }

  _undoCell(h) {
    const u = h.details?.undo;
    if (!u || typeof u !== "object") return nothing;
    // the date in the text itself: a title shows nothing on a phone or to a screen reader
    const available = (this._history?.undo_available || this._overview?.undo_available || []).includes(u.id);
    // undone: the "brought back" line goes under the label (_undoneLine); with
    // its file still there, doing it again brings back what went again
    if (h.details.undone && !available) return nothing;
    if (!available) return html`<span class="muted small">${this.t("undo_expired")}</span>`;
    return html`<button class="btn" ?disabled=${!!this._working}
      aria-label=${this.t("action_for", { action: this.t("undo_button"), what: `${this._historyLabel(h)}, ${dateTime(h.time, this.lang)}` })}
      @click=${() => this._previewUndo(u.id)}>${this.t("undo_button")}</button>`;
  }

  /** Why an Undo does not go; "undo_later:1767…" names the time of the newer change. */
  _undoError(err) {
    const [reason, when] = (err.message || "").replace("undo_", "").split(":");
    const key = `undo_error_${reason}`;
    const text = this.t(key, { date: when ? dateTime(new Date(Number(when) * 1000).toISOString(), this.lang) : "" });
    return text !== key ? text : this._errorText(err);
  }

  async _previewUndo(undoId) {
    const t = this.t;
    let p;
    try {
      p = await this._ws("undo_preview", { undo_id: undoId });
    } catch (err) {
      // why there is no Undo is worth a message that stays
      this._dialog = { title: t("undo_title"), body: html`<p>${this._undoError(err)}</p>`, info: true };
      return;
    }
    const rows = Object.entries(p.rows).filter(([, n]) => n);
    // rows come back with their old times: what the recorder keeps no longer goes again tonight
    const purge = this._overview?.data?.recorder?.effective_settings;
    // kept longer again: the recorder only knows after a restart
    const longer = this._restartAfterUndo(p.retention, true);
    const blocked = !p.schema_ok ? "undo_error_schema" : p.free < p.need ? "undo_error_no_space" : null;
    this._dialog = {
      title: t("undo_title"),
      body: p.rescued
        ? html`<p>${t("undo_rescued", { count: number(p.rescued.statistics, this.lang) })}</p>
          ${blocked ? html`<p class="warn-text">${t(blocked, { need: bytes(p.need, this.lang), missing: (p.missing || []).join(", ") })}</p>` : nothing}`
        : html`<p>${t("undo_body", { date: dateTime(p.created, this.lang) })}</p>
        ${p.moved
          ? html`<p>${t("undo_moved", { old: p.moved.statistic_id, target: p.moved.target })}</p>`
          : html`<ul>${rows.map(([k, n]) => html`<li>${t(`undo_rows_${k}`, { n: number(n, this.lang) })}</li>`)}</ul>`}
        ${p.enable.length ? html`<p>${t("undo_enable", { n: p.enable.length })}</p>` : nothing}
        ${p.statistics_on.length ? html`<p>${t("undo_statistics_on", { n: p.statistics_on.length })}</p>` : nothing}
        ${Object.keys(p.retention || {}).length ? html`<p>${t("undo_retention", { n: Object.keys(p.retention).length })}</p>` : nothing}
        ${longer}
        ${(p.include || []).length ? html`<p>${t("undo_include", { n: p.include.length })}</p>` : nothing}
        ${p.statistics_limits ? html`<p>${t("undo_statistics_limits")}</p>` : nothing}
        ${p.kept_shorter ? html`<p>${t("undo_kept_shorter", { n: number(p.kept_shorter, this.lang) })}</p>` : nothing}
        ${p.go_again
          ? html`<p>${t("undo_go_again", { n: number(p.go_again, this.lang), standard: this._tierLabel("standard") })}</p>`
          : nothing}
        ${p.events_go_again?.length
          ? html`<p>${t("undo_events_go_again", { n: number(p.events_go_again.length, this.lang), types: p.events_go_again.join(", ") })}</p>`
          : nothing}
        ${longer === nothing && !p.moved && (p.rows?.states || p.rows?.events) && purge?.auto_purge !== false && purge?.purge_keep_days
          ? html`<p class="muted small">${t("undo_purge_note", { days: number(purge.purge_keep_days, this.lang) })}</p>`
          : nothing}
        ${p.undone ? html`<p class="muted small">${t("undo_again")}</p>` : nothing}
        ${p.schema_changed && p.schema_ok ? html`<p class="muted small">${t("undo_schema_changed")}</p>` : nothing}
        <p class="muted small">${t("undo_note")}</p>
        ${blocked ? html`<p class="warn-text">${t(blocked, { need: bytes(p.need, this.lang), missing: (p.missing || []).join(", ") })}</p>` : nothing}`,
      confirm: t("undo_confirm"),
      disabled: !!blocked,
      action: () => this._runUndo(undoId),
    };
  }

  /**
   * What an Undo needs that sets an entity back to a longer tier than the recorder
   * runs with now; retention: {entity: tier} or {entity: [old, new]}.
   */
  _restartAfterUndo(retention, before = false) {
    const days = Math.max(0, ...Object.values(retention || {}).map((v) => LONG_DAYS[[v].flat()[0]] || 0));
    const { recorder = 0 } = this._keepLonger();
    if (days <= recorder || !this._isLonger(String(days))) return nothing;
    const step = this._handStepFor(days);
    return html`${step ? (before ? html`<p>${this.t("hand_next")}</p>` : this._renderHandStep(step)) : nothing}<p><b>${this.t("undo_restart")}</b></p>`;
  }

  async _runUndo(undoId) {
    const t = this.t;
    this._working = "undo";
    try {
      const res = await this._ws("undo", { undo_id: undoId });
      const added = Object.values(res.added || {}).reduce((a, b) => a + b, 0);
      const skipped = Object.values(res.skipped || {}).reduce((a, b) => a + b, 0);
      const recreated = res.recreated || [];
      const restart = this._restartAfterUndo(res.retention);
      if (skipped || recreated.length || restart !== nothing) {
        // not everything came back: say what and why, in a message that stays
        this._dialog = {
          title: t(skipped || recreated.length ? "undo_partial_title" : "undo_title"),
          body: html`<p>${t("undo_success", { n: number(added, this.lang) })}</p>
            ${restart}
            ${skipped ? html`<p>${t("undo_skipped", { n: number(skipped, this.lang) })}</p>` : nothing}
            ${recreated.length
              ? html`<p>${t("undo_recreated")}</p><ul>${recreated.slice(0, 20).map((s) => html`<li><code>${s}</code></li>`)}</ul>`
              : nothing}`,
          info: true,
        };
      } else {
        if (res.changed) {
          this._dialog = {
            title: t("undo_partial_title"),
            body: html`<p>${t("undo_rescued_done", { n: number(res.removed, this.lang) })}</p><p>${t("undo_rescued_left", { n: number(res.changed, this.lang) })}</p>`,
            info: true,
          };
        } else this._showToast(res.removed === undefined
          ? t("undo_success", { n: number(added, this.lang) })
          : t("undo_rescued_done", { n: number(res.removed, this.lang) }));
      }
      await this._loadOverview();
      if (this._unused) await this._loadUnused();
      if (this._dead) await this._loadDead();
    } catch (err) {
      this._showToast(this._undoError(err));
    } finally {
      this._working = null;
    }
  }

  async _loadDead() {
    try {
      this._dead = await this._ws("dead_entities");
    } catch (err) {
      this._dead = { items: [], disabled: [], bytes: 0 };
    }
    const ids = new Set(this._dead.items.filter((i) => i.selectable).map((i) => i.entity_id));
    this._deadSel = new Set([...(this._deadSel || [])].filter((id) => ids.has(id)));
  }

  async _loadSwitchedOff() {
    try {
      this._switched = await this._ws("switched_off");
    } catch (err) {
      this._switched = { items: [], bytes: 0 };
    }
  }

  async _loadBackups() {
    try {
      this._backups = await this._ws("backups");
      await Promise.all([this._loadSmall(), this._loadRetention()]);
    } catch (err) {
      this._showToast(this._errorText(err));
    }
  }

  _loadTab(tab) {
    if (ENTITY_TABS.includes(tab) && !this._entities) this._loadEntities();
    if (tab === "backups") this._loadBackups();
    // the status line shows the backup protection on every page
    if (tab === "database" || tab === "backups" || !this._health) this._loadHealth();
    if (tab === "database") {
      this._loadHeat();
      this._loadInflux();
    }
    if (tab === "cleanup") {
      this._loadUnused();
      this._loadDead();
      this._loadSwitchedOff();
    }
    if (tab === "rules") {
      this._loadStatsRetention();
      this._loadOutlook();
      this._loadCopyStates();
    }
    if (tab === "activity") this._loadHistory();
    // the explorer asks for the roots on every visit, also when the overview is chosen again
    if (tab === "overview") this.updateComplete.then(() => this.renderRoot.querySelector("sm-folder-explorer")?.reload());
  }

  /** The whole activity (the overview carries the latest only). */
  async _loadHistory() {
    try {
      this._history = await this._ws("history");
    } catch (err) {
      this._history = null;
    }
  }

  async _loadStatsRetention() {
    try {
      this._statsRet = await this._ws("statistics_retention");
      this._statsDraft = { stats: this._statsRet.stats_months, energy: this._statsRet.energy_months };
      await this._loadStatsPlan();
    } catch (err) {
      this._statsRet = null;
    }
  }

  /** The size in a year (Rules): only a sentence, so a failure leaves it out. */
  async _loadOutlook() {
    try {
      this._outlook = (await this._ws("outlook")).outlook;
    } catch (err) {
      this._outlook = null;
    }
  }

  async _setStatisticForever(statisticId, on) {
    this._working = "statistic_forever";
    const limited = this._statsRet?.active;
    try {
      this._statsRet = await this._ws("statistic_forever", { statistic_id: statisticId, on });
      this._showToast(this.t(!on && limited ? "stats_forever_off" : "stats_ret_saved"));
      this._loadStatsPlan();
    } catch (err) {
      this._showToast(this._errorText(err));
    } finally {
      this._working = null;
    }
  }

  async _loadInclude(keepStatistics = true) {
    this._working = "include_plan";
    try {
      this._includePlan = await this._ws("include_plan", { keep_statistics: keepStatistics });
    } catch (err) {
      this._showToast(this._errorText(err));
    } finally {
      this._working = null;
    }
  }

  async _loadStatsPlan() {
    const d = this._statsDraft || {};
    this._statsPlan = null;
    try {
      this._statsPlan = await this._ws("statistics_age_plan", { stats_months: d.stats ?? null, energy_months: d.energy ?? null });
    } catch (err) {
      this._statsPlan = null;
    }
  }

  async _saveStatsRetention(apply) {
    const d = this._statsDraft || {};
    this._working = "statistics_retention";
    try {
      this._statsRet = await this._ws("statistics_retention", { stats_months: d.stats ?? null, energy_months: d.energy ?? null });
      this._showToast(this.t("stats_ret_saved"));
    } catch (err) {
      this._showToast(this._errorText(err));
      return;
    } finally {
      this._working = null;
    }
    if (apply) {
      await this._previewAndClean(["statistics_age"]);
      await this._loadStatsRetention();
    }
  }

  /** A step in the browser's history for what is open, so that Back closes it. */
  _addStep() {
    if (this._ownStep || !(this._dialog || this._detail)) return;
    history.pushState({ ...history.state, [OWN_STEP]: true }, "");
    this._ownStep = true;
  }

  /** Close the open dialog, or else the detail sheet. */
  _closeTop() {
    if (this._dialog) this._dialog = undefined;
    else this._detail = undefined;
  }

  _setTab(tab, pushHash = true) {
    // each area is a step of its own: Back in the browser returns to the one before
    if (pushHash && tab !== this._tab) {
      const { [OWN_STEP]: own, ...state } = history.state || {};
      // the step of a dialog closed by now becomes that of the area
      history[own ? "replaceState" : "pushState"](state, "", `#${tab}`);
      this._ownStep = false;
    }
    this._tab = tab;
    this._loadTab(tab);
  }

  async _refreshAll() {
    this._working = "refresh";
    try {
      await this._ws("refresh");
      await this._loadOverview();
      if (ENTITY_TABS.includes(this._tab)) await this._loadEntities();
      if (this._tab === "backups") await this._loadBackups();
    } finally {
      this._working = null;
    }
  }

  _cleanErrorText(error) {
    // the cleanup reports what did not go in English (for automations and the
    // log): the known ones get the panel's text
    const text = String(error);
    const detail = text.includes(": ") ? text.slice(text.indexOf(": ") + 2) : text;
    // a count in it ("7 rows left") goes in as a number, in the panel's words
    const count = /(\d+) rows/.exec(text);
    const n = count ? number(Number(count[1]), this.lang) : undefined;
    for (const [start, key] of CLEAN_ERRORS) if (text.startsWith(start)) return this.t(key, n === undefined ? { detail } : { detail, n });
    return this.t("clean_err_other", { detail: text });
  }

  _errorText(err) {
    // known error codes from the backend have a text of their own
    // it ran, but a safety step stopped it or a step failed: not "it ran" alone
    const short = err?.message === "lost_ran" && (err.details?.blocked || err.details?.failed);
    const key = short ? "err_lost_ran_short" : `err_${err?.message}`;
    // an Undo that left statistics Home Assistant made anew says so, as in the activity
    const partly = err?.action === "undo" && err.details?.recreated?.length;
    const action = err?.action ? this.t(partly ? "action_undo_partly" : `action_${err.action}`) : "";
    const text = this.t(key, { action: action === `action_${err?.action}` ? err.action : action });
    return text !== key ? text : this.t("error", { msg: err?.message });
  }

  _showToast(text) {
    this._toast = text;
    clearTimeout(this._toastTimer);
    // time to read it: five seconds for a short line, more for a longer one
    const ms = Math.min(20000, 5000 + Math.max(0, String(text).length - 80) * 60);
    this._toastTimer = setTimeout(() => (this._toast = undefined), ms);
  }

  _navigate(path) {
    history.pushState(null, "", pagePath(path, this.hass?.config?.version));
    window.dispatchEvent(new CustomEvent("location-changed", { detail: { replace: false } }));
  }

  _toggleMenu() {
    this.dispatchEvent(new CustomEvent("hass-toggle-menu", { bubbles: true, composed: true }));
  }

  // --------------------------------------------------------------- actions

  async _previewAndClean(targets, extra = {}) {
    let preview;
    try {
      const select = {};
      if (extra.statistic_ids) select.statistic_ids = extra.statistic_ids;
      if (extra.event_types) select.event_types = extra.event_types;
      if (extra.entity_ids) select.entity_ids = extra.entity_ids;
      preview = await this._ws("preview", { targets, ...select });
    } catch (err) {
      this._showToast(this._errorText(err));
      return;
    }
    const t = this.t;
    const size = (v) => bytes(v || 0, this.lang);
    const n = (v) => number(v, this.lang);
    const note = (text) => html`<li class="muted small">${text}</li>`;
    // what goes for good apart from what comes back: two parts in the dialog
    const undoPlanned = preview.safety?.backup?.action === "undo";
    const groups = { gone: [], back: [], other: [] };
    const groupOf = (target) =>
      target === "repack" ? "other"
        : undoPlanned && !["files", "backups", "docker", "purge", "unused_attributes"].includes(target) ? "back" : "gone";
    for (const target of targets) {
      const p = preview[target];
      if (!p) continue;
      const lines = groups[groupOf(target)];
      const add = (...args) => lines.push(this._line(...args));
      if (target === "backups") {
        // every one of them is named: these go for good
        if (p.items.length) add("mdi:backup-restore", t("copy_backups_go", { n: n(p.items.length) }), size(p.bytes), p.items.map((b) => `${b.name} · ${size(b.bytes)}`), p.items.length, Infinity);
        if (p.items.length && this._overview.options.require_offsite !== false) add("mdi:cloud-check-outline", t("del_elsewhere"));
      } else if (target === "files") {
        p.items.forEach((f) => add("mdi:file-outline", t(`hog_${f.name}`), size(f.bytes), f.paths || []));
        if (p.items.length) lines.push(note(t("del_regrown")));
      } else if (target === "orphans") add("mdi:ghost-outline", `${t("rec_orphans")}: ${n(p.items.length)}`, size(p.bytes), p.items);
      else if (target === "statistics") add("mdi:chart-line", `${t("rec_statistics")}: ${n(p.items.length)}`, p.bytes ? size(p.bytes) : "", p.items);
      else if (target === "purge") add("mdi:history", t("obsolete_preview_item", { n: n(p.rows), bytes: size(p.bytes) }));
      else if (target === "unused_attributes") add("mdi:code-braces", t("left_attrs_preview_item", { n: n(p.rows), bytes: size(p.bytes) }));
      else if (target === "repack") add("mdi:arrow-collapse-vertical", `${t("rec_repack")} – ${this._repackPlanText(p.plan)}`, size(p.bytes));
      else if (target === "docker") add("mdi:docker", t("docker_title"));
      else if (target === "unused_statistics") {
        add("mdi:chart-line-variant", `${t("unused_title")}: ${n(p.items.length)}`, size(p.bytes), p.items.map((i) => i.name || i.statistic_id || i));
        if (p.switch_off) lines.push(note(t("unused_switch_off_note", { n: p.switch_off })));
      } else if (target === "statistics_age") {
        for (const [group, g] of Object.entries(p.groups || {})) {
          if (g.rows) add("mdi:chart-bar", t(`stats_ret_preview_${group}`, { n: n(g.statistics), rows: n(g.rows), bytes: size(g.bytes), date: g.cutoff ? dateTime(g.cutoff, this.lang) : "" }));
        }
        if (!p.rows) lines.push(note(t("stats_ret_nothing")));
        const waiting = this._statsRet?.waiting || [];
        if (p.rows && waiting.length) lines.push(note(t("stats_ret_preview_waiting", { names: waiting.map((id) => this._rowById(id)?.name || id).join(", ") })));
      } else if (target === "dead") {
        p.items.forEach((i) => add("mdi:ghost-off-outline", i.name, size(i.bytes)));
        lines.push(note(t("dead_confirm_note")));
        // the preview's items carry no usage: the dead list has it
        const known = new Map((this._dead?.items || []).map((i) => [i.entity_id, i]));
        this._deadInactiveNotes(p.items.map((i) => known.get(i.entity_id)).filter(Boolean)).forEach((text) => lines.push(note(text)));
      } else if (target === "events") {
        p.items.forEach((e) => add("mdi:flash-outline", t("copy_events_of", { type: e.event_type, n: n(e.rows) }), size(e.est_bytes)));
        if (p.items.some((e) => e.logbook)) lines.push(note(t("events_logbook_note")));
      }
    }
    const sum = (wanted) => targets.filter((x) => preview[x] && wanted(x)).reduce((a, x) => a + Number(preview[x].bytes || 0), 0);
    const onDisk = (x) => ["files", "backups", "docker"].includes(x);
    const inDatabase = sum((x) => !onDisk(x) && x !== "repack");
    const repackOnly = targets.length === 1 && targets[0] === "repack";
    const backupsOnly = targets.length === 1 && targets[0] === "backups";
    const canConvert = !!preview.repack?.plan?.can_convert;
    this._repackConvert = true;
    const stop = !!preview.safety && !preview.safety.space.ok;
    // what goes for good needs a tick of its own
    const tick = groups.gone.length > 0;
    this._yes = false;
    // the number to type counts what the list above names: the chosen steps only
    const chosen = (target) => (targets.includes(target) ? preview[target] : undefined);
    const entities =
      (chosen("orphans")?.items?.length || 0) + (chosen("dead")?.items?.length || 0) +
      (chosen("unused_statistics")?.items?.length || 0) + (chosen("statistics")?.items?.length || 0) +
      Object.values(chosen("statistics_age")?.groups || {}).reduce((a, g) => a + (g.statistics || 0), 0);
    // only making the file smaller deletes nothing: not the red button
    const confirm = t(repackOnly ? "rec_repack" : backupsOnly ? "bk_apply" : "del_go");
    const tonight = this._overview.options.nightly_run !== false && !this._overview.data.backups.thinning_paused;
    this._dialog = {
      title: t(repackOnly ? "rec_repack" : backupsOnly ? "thin_now_title" : "del_title"),
      typed: entities >= TYPED_FROM ? entities : 0,
      typedText: "typed_confirm_entities",
      body: () => { const t = this.t; return html`<p class="muted copy-intro">${repackOnly ? t("confirm_repack_only")
          : backupsOnly ? `${t("thin_now_intro")}${tonight ? ` ${t("thin_now_else")}` : ""}` : t("del_intro", { button: confirm })}</p>
        ${this._tiles({ gone: sum((x) => groupOf(x) === "gone"), undo: sum((x) => groupOf(x) === "back"), goneLabel: backupsOnly ? "del_here" : undefined })}
        ${tick ? this._gonePart(t("copy_later_title"), groups.gone, !stop) : nothing}
        ${groups.back.length
          ? this._part("undo", "mdi:undo-variant", t("copy_now_undo"), html`${groups.back}${this._line("mdi:arrow-u-left-top", t("del_undo_hint", { undo: t("undo_button") }))}`) : nothing}
        ${groups.other.length ? this._part("", "mdi:database-outline", t("copy_changes_title"), groups.other) : nothing}
        ${inDatabase && !targets.includes("repack") ? html`<p class="muted small">${t("del_db_space")}</p>` : nothing}
        ${this._checksFold(preview.safety, targets)}
        ${canConvert
          ? html`<label class="check-line"><input type="checkbox" .checked=${this._repackConvert}
              @change=${(e) => (this._repackConvert = e.target.checked)} />
              <span>${t("repack_convert")}<br /><span class="muted small">${t("repack_convert_hint")}</span></span></label>`
          : nothing}`; },
      confirm,
      danger: !repackOnly,
      stop,
      disabled: stop || tick,
      wait: tick && !stop ? t("copy_yes_wait") : undefined,
      action: () =>
        this._clean(targets, {
          ...extra,
          plan_id: preview.plan_id,
          ...(canConvert ? { convert: this._repackConvert } : {}),
        }),
    };
  }

  async _clean(targets, extra = {}) {
    this._working = targets.join(",");
    this._runStart(targets);
    try {
      const result = await this._ws("clean", { targets, ...extra });
      this._runEnd(result);
      // a step stopped (too little space): not "done", the same words as the card
      const cut = (result.errors || []).some((e) => String(e).startsWith("stopped"));
      const msg = cut
        ? `${this.t("run_cut", { bytes: bytes(result.freed || 0, this.lang) })}.`
        : result.freed > 0 ? this.t("done_freed", { bytes: bytes(result.freed, this.lang) }) : this.t("done");
      if (result.blocked) {
        this._handleBlocked(result.blocked, () => this._clean(targets, { ...extra, skip_backup: true }));
      } else {
        const backup = result.undo
          ? ` ${this.t("undo_saved")}`
          : result.backup ? ` ${this.t("backup_used", { name: result.backup.name })}` : "";
        const problems = (result.errors || []).map((e) => this._cleanErrorText(e));
        this._showToast(problems.length ? `${msg}${backup} ${problems.join(" ")}` : `${msg}${backup}`);
      }
      await this._loadOverview();
      if (this._entities) await this._loadEntities();
      if (this._unused) await this._loadUnused();
      if (this._dead) await this._loadDead();
      if (this._tab === "backups") await this._loadBackups();
    } catch (err) {
      this._runEnd(null, this._errorText(err), err?.message, err?.details);
      this._showToast(this._errorText(err));
    } finally {
      this._working = null;
    }
  }

  async _analyze() {
    this._working = "analyze";
    try {
      const res = await this._ws("analyze");
      if (res.cancelled) this._showToast(this.t("analysis_stopped"));
      await Promise.all([this._loadOverview(), this._loadEntities()]);
    } catch (err) {
      this._showToast(this._errorText(err));
    } finally {
      this._working = null;
    }
  }

  _confirmRestart() {
    this._dialog = {
      title: this.t("restart"),
      body: html`<p>${this.t("restart_confirm")}</p>`,
      confirm: this.t("restart"),
      danger: true,
      action: () => this.hass.callService("homeassistant", "restart"),
    };
  }

  async _importGuiRecorder() {
    // first a look at each exclusion: what speaks against taking it over
    let preview;
    // reading where each entity is used can take a moment on a big setup
    this._working = "gui_preview";
    try {
      preview = await this._ws("gui_recorder_preview");
    } catch (err) {
      this._showToast(this._errorText(err));
      return;
    } finally {
      this._working = undefined;
    }
    const items = preview.items || [];
    const chosen = new Set(items.filter((i) => i.group === "take" || i.group === "unknown").map((i) => i.entity_id));
    const t = (k, v) => this.t(k, v);
    const name = (id) => this.hass?.states?.[id]?.attributes?.friendly_name || id;
    // ticking a box changes the dialog in place: replacing it would move the focus to the top
    // nothing left to choose (all gone or excluded already): one button hides the notice
    const choosable = items.some((i) => ["record", "take", "unknown"].includes(i.group));
    const count = () => {
      d.confirm = choosable
        ? t("gui_import_chosen", { n: number(chosen.size, this.lang) })
        : t("gui_import_nothing");
      d.disabled = choosable && !chosen.size;
      this.renderRoot.querySelector("sm-dialog")?.requestUpdate();
    };
    const d = {
      title: t("gui_preview_title"),
      body: () => html`<p>${t("gui_preview_intro")}</p>
        ${["record", "take", "unknown"].map((group) => {
          const rows = items.filter((i) => i.group === group);
          if (!rows.length) return nothing;
          return html`<div role="group" aria-labelledby=${`gui-${group}`}>
            <h3 class="sub" id=${`gui-${group}`}>${t(`gui_group_${group}`, { n: number(rows.length, this.lang) })}</h3>
            ${group === "record" ? html`<p class="muted small" style="margin-top:0">${t("gui_record_hint")}</p>` : nothing}
            ${group === "unknown" ? html`<p class="muted small" style="margin-top:0">${t("gui_unknown_hint")}</p>` : nothing}
            <ul class="dead-list gui-list">${rows.map(
              (i) => html`<li><label class="check-line"><input type="checkbox" .checked=${chosen.has(i.entity_id)}
                @change=${(e) => {
                  (e.target.checked ? chosen.add : chosen.delete).call(chosen, i.entity_id);
                  count();
                }} />
                <span>${name(i.entity_id)}<br /><span class="muted small">${i.entity_id}</span>${i.reasons?.length
                  ? html`<br /><span class="small">${i.reasons.map((r) => t(`gui_reason_${r}`)).join(" · ")}</span>`
                  : nothing}</span></label></li>`
            )}</ul></div>`;
        })}
        ${["gone", "already"].map((group) => {
          const n = items.filter((i) => i.group === group).length;
          return n ? html`<p class="muted small">${t(`gui_group_${group}`, { n: number(n, this.lang) })}</p>` : nothing;
        })}
        <p class="sr-only" aria-live="polite">${choosable ? d.confirm : ""}</p>`,
      action: () => this._runGuiImport([...chosen]),
    };
    count();
    this._dialog = d;
  }

  async _rsSeen() {
    try {
      await this._ws("migration_seen", { source: "rs_db_hygiene" });
      await this._loadOverview();
    } catch (err) {
      this._showToast(this._errorText(err));
    }
  }

  async _importDbStorage() {
    // each rule judged first: what it would become, and what speaks against it
    let preview;
    this._working = "db_storage_preview";
    try {
      preview = await this._ws("db_storage_preview");
    } catch (err) {
      this._showToast(this._errorText(err));
      return;
    } finally {
      this._working = undefined;
    }
    const items = preview.items || [];
    const st = preview.statistics || {};
    const t = (k, v) => this.t(k, v);
    const name = (id) => this.hass?.states?.[id]?.attributes?.friendly_name || id;
    const chosen = new Set(items.filter((i) => i.group === "take" || i.group === "unknown").map((i) => i.entity_id));
    const hasStats = !st.own && (st.stats_months != null || st.energy_months != null);
    let stats = hasStats;
    const choosable = items.some((i) => ["keep", "take", "unknown"].includes(i.group)) || hasStats;
    const months = (m) => (m == null ? t("dbs_no_limit") : t("dbs_months", { n: number(m, this.lang) }));
    // ticking changes the dialog in place: replacing it would move the focus to the top
    const count = () => {
      d.confirm = choosable ? t("gui_import_chosen", { n: number(chosen.size + (stats ? 1 : 0), this.lang) }) : t("gui_import_nothing");
      d.disabled = choosable && !chosen.size && !stats;
      this.renderRoot.querySelector("sm-dialog")?.requestUpdate();
    };
    const d = {
      title: t("dbs_preview_title"),
      body: () => html`<p>${t("dbs_preview_intro")}</p>
        ${["keep", "take", "unknown"].map((group) => {
          const rows = items.filter((i) => i.group === group);
          if (!rows.length) return nothing;
          return html`<div role="group" aria-labelledby=${`dbs-${group}`}>
            <h3 class="sub" id=${`dbs-${group}`}>${t(`dbs_group_${group}`, { n: number(rows.length, this.lang) })}</h3>
            ${group === "keep" ? html`<p class="muted small" style="margin-top:0">${t("dbs_keep_hint")}</p>` : nothing}
            ${group === "unknown" ? html`<p class="muted small" style="margin-top:0">${t("dbs_unknown_hint")}</p>` : nothing}
            <ul class="dead-list gui-list">${rows.map(
              (i) => html`<li><label class="check-line"><input type="checkbox" .checked=${chosen.has(i.entity_id)}
                @change=${(e) => {
                  (e.target.checked ? chosen.add : chosen.delete).call(chosen, i.entity_id);
                  count();
                }} />
                <span>${name(i.entity_id)}<br /><span class="muted small">${i.entity_id} · ${t("dbs_row", { days: number(i.days, this.lang), tier: t(`tier_${i.tier}`) })}</span>${i.reasons?.length
                  ? html`<br /><span class="small">${i.reasons.map((r) => t(`dbs_reason_${r}`)).join(" · ")}</span>`
                  : nothing}</span></label></li>`
            )}</ul></div>`;
        })}
        ${hasStats
          ? html`<div role="group" aria-labelledby="dbs-stats"><h3 class="sub" id="dbs-stats">${t("dbs_stats_title")}</h3>
            <label class="check-line"><input type="checkbox" .checked=${stats}
              @change=${(e) => { stats = e.target.checked; count(); }} />
              <span>${t("dbs_stats_line", { stats: months(st.stats_months), energy: months(st.energy_months) })}<br />
              <span class="muted small">${t("dbs_stats_hint")}</span></span></label></div>`
          : st.own
            ? html`<p class="muted small">${t("dbs_stats_own")}</p>`
            : nothing}
        ${["longer", "own", "gone"].map((group) => {
          const n = items.filter((i) => i.group === group).length;
          return n ? html`<p class="muted small">${t(`dbs_group_${group}`, { n: number(n, this.lang) })}</p>` : nothing;
        })}
        <p class="sr-only" aria-live="polite">${choosable ? d.confirm : ""}</p>`,
      action: () => this._runDbStorageImport([...chosen], stats),
    };
    count();
    this._dialog = d;
  }

  async _runDbStorageImport(entityIds, statistics) {
    let res;
    try {
      res = await this._ws("import_db_storage", { entity_ids: entityIds, statistics });
    } catch (err) {
      this._showToast(this._errorText(err));
      return;
    }
    const done = () => {
      this._dialog = {
        title: this.t("dbs_done_title"),
        body: html`<p>${this.t(res.statistics ? "dbs_done_stats" : "dbs_done", { n: number(res.imported, this.lang) })}</p>`,
        info: true,
      };
    };
    const tiers = Object.entries(res.retention || {});
    if (!tiers.length) {
      await this._loadOverview();
      if (res.statistics) done();
      return;
    }
    // the tiers go through the usual way: the draft, then the preview of what
    // goes, with backup and Undo; the notice goes once they are applied
    if (!this._entities) await this._loadEntities();
    const draft = new Map(this._draft);
    for (const [entityId, tier] of tiers) {
      // an entity the list does not show (disabled, no state) still gets its tier
      const row = this._rowById(entityId) || { entity_id: entityId, name: entityId, tier: "default", excluded: false };
      draft.set(entityId, { value: tier, row });
    }
    this._draft = draft;
    this._afterApply = {
      tiers: Object.fromEntries(tiers),
      run: async () => {
        await this._ws("migration_seen", { source: "db_storage_manager" });
        done();
      },
    };
    await this._applyDraft();
  }

  async _runGuiImport(entityIds) {
    try {
      const res = await this._ws("import_gui_recorder", { entity_ids: entityIds });
      // the notice only hidden: nothing to say
      if (!entityIds.length) {
        await this._loadOverview();
        return;
      }
      // what is left to do keeps the history safe: a message that stays
      this._dialog = {
        title: this.t("gui_recorder_title"),
        body: html`<p>${this.t("gui_recorder_done", { n: res.imported })}</p>`,
        info: true,
      };
      await Promise.all([this._loadOverview(), this._loadEntities()]);
    } catch (err) {
      this._showToast(this._errorText(err));
    }
  }

  // ----------------------------------------------------------------- draft

  _effective(row) {
    const d = this._draft.get(row.entity_id);
    if (d) return d.value;
    return row.excluded ? "excluded" : row.tier;
  }

  /** What an entity keeps now: "default" that follows a rule says the rule's tier. */
  _beforeLabel(row, value) {
    return value === "default" && row?.group ? this._groupLabel(row.group) : this._tierLabel(value);
  }

  _original(row) {
    return row.excluded ? "excluded" : row.tier;
  }

  _setValue(rows, value) {
    const draft = new Map(this._draft);
    for (const row of rows) {
      if (row.excluded_by_yaml) continue;
      if (value === this._original(row)) draft.delete(row.entity_id);
      else draft.set(row.entity_id, { value, row });
    }
    this._draft = draft;
  }

  _draftEstimate() {
    let total = 0;
    for (const { value, row } of this._draft.values()) {
      if (!(value in TIER_DAYS) || !row.rows) continue;
      const keep = TIER_DAYS[value];
      const kept = keep === 0 ? 0 : Math.min(row.rows_24h * keep, row.rows);
      total += row.est_state_bytes * (1 - kept / row.rows);
    }
    return Math.max(total, 0);
  }

  async _applyDraft() {
    const t = this.t;
    const retention = {};
    const excluded = {};
    const changes = [];
    for (const [entityId, { value, row }] of this._draft) {
      const wasExcluded = row.excluded;
      const before = wasExcluded ? "excluded" : row.tier;
      if (value === "excluded") {
        if (!wasExcluded) excluded[entityId] = true;
      } else {
        if (wasExcluded) excluded[entityId] = false;
        if (value !== row.tier) retention[entityId] = value;
      }
      if (value !== before) changes.push({ name: row.name || entityId, before, after: value, row });
    }
    if (!Object.keys(retention).length && !Object.keys(excluded).length) return;
    let preview;
    try {
      preview = await this._ws("apply_preview", { retention, excluded });
    } catch (err) {
      this._showToast(this._errorText(err));
      return;
    }
    // ids of an old database Home Assistant no longer takes: the rest goes on without them
    const refused = preview.not_accepted || [];
    if (refused.length) {
      const draft = new Map(this._draft);
      for (const id of refused) {
        draft.delete(id);
        delete excluded[id];
        const i = changes.findIndex((c) => c.row.entity_id === id);
        if (i >= 0) changes.splice(i, 1);
      }
      this._draft = draft;
    }
    const refusedText = refused.length ? t("apply_not_accepted", { names: refused.join(", ") }) : "";
    const count = new Set([...Object.keys(retention), ...Object.keys(excluded)]).size;
    if (!count) {
      this._dialog = { title: t("confirm_title"), body: html`<p>${refusedText}</p>`, info: true };
      return;
    }
    const shown = changes.slice(0, 8);
    const longer = changes.filter((c) => this._isLonger(c.after));
    // at today's rate, once the longer time has passed
    const more = longer.reduce((sum, { row, after }) => {
      const per = row.rows ? row.est_state_bytes / row.rows : 0;
      return sum + per * (row.rows_24h || 0) * (LONG_DAYS[after] - (this._entities?.keep_days ?? 0));
    }, 0);
    this._dialog = {
      title: t("confirm_title"),
      body: html`<p>${t("apply_summary", { n: count })}</p>
        <ul class="changes">${shown.map(
          (c) => html`<li>${c.name}: ${this._beforeLabel(c.row, c.before)} → <b>${this._tierLabel(c.after)}</b></li>`
        )}${changes.length > shown.length ? html`<li class="muted">${t("apply_more", { n: changes.length - shown.length })}</li>` : nothing}</ul>
        ${refusedText ? html`<p>${refusedText}</p>` : nothing}
        ${preview.overrides?.length
          ? html`<p class="muted small">${t("apply_overrides", { n: number(preview.overrides.length, this.lang) })}</p>`
          : nothing}
        ${longer.length
          ? html`<p>${t("apply_longer", { n: number(longer.length, this.lang), days: this._entities?.keep_days })}
              ${more >= 1024 * 1024 ? t("apply_longer_size", { bytes: bytes(more, this.lang) }) : nothing}</p>
              ${this._handStepFor(Math.max(...longer.map((c) => LONG_DAYS[c.after]))) ? html`<p>${t("hand_next")}</p>` : nothing}`
          : nothing}
        ${preview.entities
          ? html`<p><b>${t("apply_deletes", { n: preview.entities, bytes: bytes(preview.bytes, this.lang) })}</b></p>
              ${preview.entity_ids?.length
                ? html`<ul class="scroll-list">${preview.entity_ids.map((id) => html`<li>${this._rowById(id)?.name || id} <code class="muted small">${id}</code></li>`)}</ul>`
                : nothing}
              ${this._safetyItems(preview.safety)}`
          : html`<p>${t("apply_no_delete")}</p>`}
        ${count >= TYPED_FROM ? html`<p>${t("apply_many", { n: count })}</p>` : nothing}`,
      typed: count >= TYPED_FROM ? count : undefined,
      typedText: "typed_confirm_entities",
      confirm: t("apply"),
      danger: !!preview.entities,
      // only what this dialog named is purged at once
      action: () => this._sendApply({ retention, excluded, purge_now: true, expect: preview.entity_ids || [] }),
    };
  }
  async _sendApply(payload) {
    this._working = "apply";
    try {
      const res = await this._ws("apply", payload);
      let after;
      if (res.blocked) {
        // the safety chain stopped: nothing was changed, so the draft (and a
        // switch-over waiting for it) stays for another try
        this._showToast(this.t("applied_purge_waits"));
        this._handleBlocked(res.blocked, () => this._sendApply({ ...payload, skip_backup: true }));
      } else {
        this._draft = new Map();
        this._selected = new Set();
        // a switch-over waiting for this apply (DB Storage Manager's rules):
        // done only when the applied changes hold all of its tiers
        const pending = this._afterApply;
        this._afterApply = undefined;
        const applied = payload.retention || {};
        if (pending && Object.entries(pending.tiers).every(([id, tier]) => applied[id] === tier)) after = pending.run;
        const parts = [this.t("applied")];
        if (res.backup) parts.push(this.t("backup_used", { name: res.backup.name }));
        // the recorder's purge outlasted the wait: it goes on by itself, the sizes follow later
        if (res.rows_left) parts.push(this.t("clean_err_purge_running", { n: number(res.rows_left, this.lang), detail: "" }));
        if (res.undo) parts.push(this.t("undo_saved"));
        this._showToast(parts.join(" "));
      }
      if (after) await after();
      await Promise.all([this._loadOverview(), this._loadEntities()]);
      if (this._tab === "rules") this._loadOutlook();
      if (res.packages_missing) this._showToast(this.t("packages_banner"));
      const { step } = this._keepLonger();
      if (!res.blocked && !this._dialog && step && step.do !== "lower" && Object.values(payload.retention || {}).some((v) => this._isLonger(v))) {
        // the file comes after the apply: only then the number counts as asked for
        this._dialog = { title: this.t("status_hand"), body: this._renderHandStep(step), info: true };
      }
    } catch (err) {
      this._showToast(this._errorText(err));
    } finally {
      this._working = null;
    }
  }

  // ---------------------------------------------------------------- render

  render() {
    if (!this.hass) return nothing;
    const t = this.t;
    return html`
      <header>
        <div class="toolbar">
          ${this.narrow
            ? html`<button class="icon-btn" @click=${this._toggleMenu} aria-label=${t("menu_label")}>${svgIcon(MENU)}</button>`
            : nothing}
          <div class="title">${t("title")}</div>
          <button class="icon-btn" title=${t("refresh")} aria-label=${t("refresh")}
            ?disabled=${!!this._working} @click=${this._refreshAll}>${svgIcon(REFRESH)}</button>
          <button class="icon-btn" title=${t("options")} aria-label=${t("options_label")}
            @click=${() => this._navigate("/config/integrations/integration/storage_manager")}>${svgIcon(COG)}</button>
        </div>
        <nav class="tabs" aria-label=${t("pages")} @scroll=${this._tabsEdge}>
          ${TABS.map(
            // pages, not tabs of one widget: a navigation with the current page marked
            (tab) => html`<button aria-current=${tab === this._tab ? "page" : "false"}
              @click=${() => this._setTab(tab)}>${t(`tab_${tab}`)}</button>`
          )}
        </nav>
      </header>
      ${this._overview ? this._renderStatusLine() : nothing}
      <main>
        ${this._error && this._overview ? html`<div class="banner"><div class="txt">${this._errorText({ message: this._error })}</div></div>` : nothing}
        ${this._updatedBanner()}
        ${this._busyBanner()}
        ${!this._overview && this._error
          ? html`<div class="center load-failed" role="alert">
              <p>${t("load_failed")}</p>
              <p class="muted">${this._errorText({ message: this._error })}</p>
              <button class="btn primary" @click=${() => this._retryLoad()}>${t("try_again")}</button>
            </div>`
          : !this._overview
            ? html`<div class="center"><span class="spinner"></span><p class="muted">${t("loading")}</p></div>`
            : this._renderTab()}
      </main>
      ${this._renderDraftBar()}
      <div class="live" role="status" aria-live="polite">${this._toast ? html`<div class="toast ${this._draft?.size ? "over-draft" : ""}">${this._toast}</div>` : nothing}</div>
      ${this._renderDetailSheet()}
      <sm-dialog .host=${this} .dialog=${this._dialog} @close=${() => (this._dialog = undefined)}></sm-dialog>
    `;
  }

  _updatedBanner() {
    const current = versionOf(this.panel?.config?._panel_custom?.module_url);
    if (!LOADED || !current || current === LOADED) return nothing;
    return html`<div class="banner info updated" role="status"><div class="txt">${this.t("panel_updated")}</div>
      <button class="btn primary" @click=${() => location.reload()}>${this.t("panel_reload")}</button></div>`;
  }

  _busyBanner() {
    // a cleanup shows its steps instead
    if (this._run) return this._renderRun();
    const busy = this._overview?.data?.busy || (this._working && this._working !== "refresh" ? this._working : null);
    if (!busy) return nothing;
    return html`<div class="banner info"><span class="spinner"></span><div class="txt">${this.t("busy", { what: this._busyText(busy) })}</div></div>`;
  }

  _renderTab() {
    switch (this._tab) {
      case "cleanup":
        return this._renderCleanup();
      case "database":
        return this._renderDatabase();
      case "rules":
        return this._renderRulesTab();
      case "backups":
        return this._renderBackups();
      case "activity":
        return this._renderActivity();
      default:
        return this._renderOverview();
    }
  }

  /** On every page: free space, backup protection, restart, the last action. */
  _renderStatusLine() {
    const t = this.t;
    const { data, history } = this._overview;
    const rec = data.recorder;
    const hidden = (this._health?.backups?.checks || []).filter((c) => c.hidden).length;
    // warnings the user hid are no protection
    const backups = this._health?.backups?.status === "ok" && hidden ? "hidden" : this._health?.backups?.status;
    const unseen = backups === "ok" && this._backupsUnseen();
    const dbBad = this._health?.database?.status === "error";
    const last = history[0];
    const lowSpace = 100 - data.disk.percent_used < this._overview.options.low_space_percent;
    return html`<div class="statusline">
      ${dbBad
        ? html`<button class="status bad" @click=${() => this._goTo("health")}><i class="dot" style="background:var(--error-color,#db4437)"></i>${t("status_db_error")}</button>`
        : nothing}
      <button class="status ${lowSpace ? "bad" : ""}" @click=${() => this._setTab("overview")}>${t("status_free", { free: bytes(data.disk.free, this.lang) })}</button>
      ${backups && backups !== "unknown"
        ? html`<button class="status" @click=${() => this._setTab("backups")}><i class="dot ${unseen ? "hidden" : backups}"></i>${t(`status_backups_${unseen ? "unseen" : backups}`, { n: hidden })}</button>`
        : nothing}
      ${rec.restart_required
        ? html`<span class="status warn">${t("status_restart", { n: changeCount(rec.pending_restart) })}
            <button class="btn" @click=${this._confirmRestart}>${t("restart")}</button></span>`
        : nothing}
      ${rec.not_taken_over
        ? html`<button class="status bad" @click=${() => this._setTab("rules")}>${t("status_taken")} <span aria-hidden="true">›</span></button>`
        : nothing}
      ${["add", "change", "restart"].includes(this._keepLonger().step?.do)
        ? html`<button class="status warn" @click=${() => this._setTab("rules")}>${t("status_hand")} <span aria-hidden="true">›</span></button>`
        : nothing}
      <span class="spacer"></span>
      <button class="status muted activity-link" aria-current=${this._tab === "activity" ? "page" : "false"}
        title=${t("activity_title")} @click=${() => this._setTab("activity")}><ha-icon icon="mdi:history"></ha-icon>${last
        ? t("status_last", { what: this._historyLabel(last), when: relativeTime(Date.parse(last.time) / 1000, t, this.lang) })
        : t("status_last_none")} <span aria-hidden="true">›</span></button>
    </div>`;
  }

  // -------------------------------------------------------------- overview

  _historyRow(h) {
    const t = this.t;
    return html`<div class="list-row history-row">
      <div>${this._historyLabel(h)}${this._postDisableTag(h)}<div class="muted small">${dateTime(h.time, this.lang)}${h.details?.interrupted_action
        ? ` · ${t(`action_${h.details.interrupted_action}`)}`
        : ""}${h.details?.settings_back ? ` · ${t("history_settings_back", { n: number(h.details.settings_back, this.lang) })}` : ""}${(h.details?.targets || []).length
        ? ` · ${h.details.targets.map((x) => t(`target_${x}`)).join(", ")}`
        : ""}${h.details?.blocked ? ` · ${t("history_blocked")}` : ""}${h.details?.failed ? ` · ${t("history_failed")}` : ""}</div>${(h.details?.deleted?.backups || []).length
        ? html`<details class="small muted"><summary>${t("backup_names")}</summary>${h.details.deleted.backups.map((name) => html`<div>${name}</div>`)}</details>`
        : nothing}${this._undoneLine(h)}</div>
      <div>${this._undoCell(h)}</div>
      <div class="num">${h.freed_bytes > 0 ? html`<b>${bytes(h.freed_bytes, this.lang)}</b>` : nothing}</div>
    </div>`;
  }

  /** Everything Storage Manager did, with Undo where it still can. */
  _renderActivity() {
    const t = this.t;
    const { data } = this._overview;
    const history = this._history?.history || this._overview.history;
    return html`<div class="card">
      <button class="linklike small" @click=${() => this._setTab("overview")}>‹ ${t("tab_overview")}</button>
      <h1 class="page-title">${t("activity_title")}</h1>
      <p class="muted">${t("history_total", { bytes: bytes(data.freed_total, this.lang) })}</p>
      ${history.length === 0 ? html`<p class="muted">${t("history_empty")}</p>` : history.map((h) => this._historyRow(h))}
    </div>`;
  }

  /** What can be freed, the database cleanups and the files: everything that deletes once. */
  /** From the free space to what can be freed. */
  _jumpReclaim() {
    const el = this.renderRoot?.getElementById?.("reclaim");
    if (!el) return;
    el.scrollIntoView({ behavior: "smooth", block: "start" });
    el.focus({ preventScroll: true });
  }

  /** The history line: what happened, with the entity where it says which. */
  _historyLabel(h) {
    const t = this.t;
    if (h.action === "small_backups" || h.action === "backup_series")
      return t(`action_${h.action}`, { n: h.details?.count ?? 0, series: h.details?.series || "" });
    if (h.action === "lean_template" && typeof h.details?.set_up === "boolean") {
      const id = h.details.entity_id;
      const name = this.hass.states[id]?.attributes?.friendly_name || id;
      return t(h.details.set_up ? "action_lean_template_on" : "action_lean_template_off", { name });
    }
    if (h.action === "cleanup" && h.details?.automatic && (h.details.targets || []).includes("backups")) {
      const { backups_count: n, backups_skipped: skipped } = h.details.deleted || {};
      if (skipped) return t("action_backups_skipped", { place: skipped.map((a) => this._agentName(a)).join(", ") });
      return n ? t("action_backups_thinned_n", { n: number(n, this.lang) }) : t("action_backups_thinned");
    }
    // an Undo that stopped half way: rows already back stay, trying again is safe
    if (h.action === "undo" && h.details?.failed) return t("action_undo_failed");
    if (h.action === "undo" && h.details?.recreated?.length) return t("action_undo_partly");
    if (h.action === "rename_followed") {
      return t("action_rename_followed", { old: h.details?.from ?? "", new: h.details?.to ?? "" });
    }
    if (h.action === "rename_leftover") {
      const vars = { new: h.details?.to ?? "" };
      const said = (h.details?.still || []).map((key) => t(`action_rename_still_${key}`, vars));
      return [...(h.details?.dropped ? [t("action_rename_dropped", vars)] : []), ...said].join(" · ")
        || t("action_rename_leftover", vars);
    }
    return t(`action_${h.action}`);
  }

  /** Entities a history entry disabled: the post-disable watch that names them. */
  _watchFor(h) {
    const ids = h.details?.entities || h.details?.deleted?.dead;
    if (!Array.isArray(ids) || !ids.length) return undefined;
    return (this._overview?.data?.post_disable || []).find((w) => w.disabled.some((d) => ids.includes(d.entity_id)));
  }

  _postDisableTag(h) {
    if (h.action !== "disable_dead" && h.action !== "cleanup") return nothing;
    const w = this._watchFor(h);
    if (!w) return nothing;
    return html` <span class="tag warn">${this.t("post_disable_tag", { n: w.failed.length })}</span>`;
  }

  /** Neighbours that failed after disabling dead entities: the hint, with its two answers. */
  _renderPostDisable() {
    const watches = this._overview?.data?.post_disable || [];
    if (!watches.length) return nothing;
    const t = this.t;
    const busy = !!this._working;
    return watches.map(
      (w) => html`<div class="banner post-disable"><ha-icon icon="mdi:link-variant-off"></ha-icon>
        <div class="txt">${t("post_disable_text", {
          integration: w.title,
          disabled: w.disabled.map((d) => d.name).join(", "),
          failed: w.failed.map((f) => f.name).join(", "),
        })}<div class="muted small">${t("post_disable_hint")}</div></div>
        <button class="btn primary" ?disabled=${busy} @click=${() => this._watchAnswer("watch_enable", w.id)}>${t("post_disable_enable")}</button>
        <button class="btn" ?disabled=${busy} @click=${() => this._watchAnswer("watch_dismiss", w.id)}>${t("post_disable_dismiss")}</button>
      </div>`
    );
  }

  async _watchAnswer(type, watchId) {
    this._working = type;
    try {
      const res = await this._ws(type, { watch_id: watchId });
      this._showToast(this.t(type === "watch_enable" ? "dead_enabled_done" : "post_disable_dismissed", { n: res.enabled?.length ?? 0 }));
      await Promise.all([this._loadOverview(), ...(this._dead ? [this._loadDead()] : [])]);
    } catch (err) {
      this._showToast(this._errorText(err));
    } finally {
      this._working = null;
    }
  }

  /** Who writes so much: the Database tab with the last seven days' writers. */
  _showWriters() {
    const now = Date.now() / 1000;
    this._window.load(now - 7 * 86400, now);
    return this._goTo("window");
  }

  // ------------------------------------------------------------- emergency

  _renderEmergency() {
    // the disk is nearly full: three steps, from harmless to the database
    const e = this._emergency;
    if (!e?.active) return nothing;
    const t = this.t;
    const busy = !!this._working;
    const outside = e.files + (e.rotation ? e.backups : 0);
    const dbItems = e.orphans.length + e.events.length;
    // every item not named here is counted: all of them go without a backup
    const hidden = dbItems - Math.min(e.orphans.length, 5) - Math.min(e.events.length, 3);
    return html`<section class="card emergency" aria-labelledby="emergency-title">
      <h2 id="emergency-title"><ha-icon icon="mdi:harddisk-remove"></ha-icon>${t("emergency_title")}</h2>
      <p>${t("emergency_intro", { free: bytes(e.free, this.lang), total: bytes(e.total, this.lang) })}</p>
      <ol class="emergency-steps">
        <li>
          <div class="t">${t("emergency_step1")}</div>
          <div class="muted small">${outside
            ? t(
                // backups only when the rotation deletes some; "elsewhere" only while that option is on
                !(e.rotation && e.backups > 0)
                  ? "emergency_step1_files"
                  : this._overview?.options?.require_offsite === false
                  ? "emergency_step1_amount_any"
                  : "emergency_step1_amount",
                { bytes: bytes(outside, this.lang) }
              )
            : t("emergency_step1_none")}${!e.rotation && (e.backups_if_on || 0) > 0
            ? html` ${t("emergency_rotation_off_amount", { bytes: bytes(e.backups_if_on, this.lang) })}`
            : nothing}${e.docker ? html` ${t("emergency_docker")}` : nothing}</div>
          <button class="btn primary" ?disabled=${busy || (!outside && !e.docker)} aria-label=${t("emergency_step1_preview")}
            @click=${() => this._previewAndClean([...this._safeTargets(), ...(e.docker ? ["docker"] : [])])}>${t("preview")}</button>
        </li>
        ${e.server
          ? html`<li><div class="t">${t("emergency_server")}</div></li>`
          : html`<li>
              <div class="t">${t("emergency_step2")}</div>
              <div class="muted small">${dbItems
                ? t("emergency_step2_amount", { n: dbItems, bytes: bytes(e.orphan_bytes + e.event_bytes, this.lang) })
                : t("emergency_step2_none")}</div>
              ${dbItems
                ? html`<ul class="group-members">${e.orphans.slice(0, 5).map(
                    (o) => html`<li><code>${o.entity_id}</code> <span class="muted small">${bytes(o.bytes, this.lang)}</span></li>`
                  )}${e.events.slice(0, 3).map(
                    (o) => html`<li><code>${o.event_type}</code> <span class="muted small">${bytes(o.bytes, this.lang)}</span></li>`
                  )}${hidden ? html`<li class="muted">${t("more_n", { n: hidden })}</li>` : nothing}</ul>`
                : nothing}
              <button class="btn danger" ?disabled=${busy || !dbItems} @click=${() => this._confirmEmergency(e)}>${t("emergency_step2_button")}</button>
            </li>
            <li>
              <div class="t">${t("emergency_step3")}</div>
              <div class="muted small">${this._repackPlanText(e.repack)}</div>
              <button class="btn" ?disabled=${busy || !e.repack_possible || (e.repack && !e.repack.free_pages_bytes)} aria-label=${t("emergency_step3_preview")}
                @click=${() => this._previewAndClean(["repack"])}>${t("preview")}</button>
            </li>`}
      </ol>
      ${e.server ? nothing : html`<p class="muted small">${t("emergency_note")}</p>`}
    </section>`;
  }

  _confirmEmergency(e) {
    const t = this.t;
    const n = e.orphans.length + e.events.length;
    this._dialog = {
      title: t("emergency_confirm_title"),
      // every one by name: they go without a backup
      body: html`<p>${t("emergency_confirm_body", { n, bytes: bytes(e.orphan_bytes + e.event_bytes, this.lang) })}</p>
        <ul class="scroll-list">${e.orphans.map((o) => html`<li><code>${o.entity_id}</code> · ${bytes(o.bytes, this.lang)}</li>`)}${e.events.map(
          (o) => html`<li><code>${o.event_type}</code> · ${bytes(o.bytes, this.lang)}</li>`
        )}</ul>
        <p><b>${t("emergency_confirm_no_backup")}</b></p>`,
      confirm: t("emergency_step2_confirm"),
      danger: true,
      // typing "1" adds nothing to a single item
      typed: n > 1 ? n : 0,
      action: () =>
        this._clean([...(e.orphans.length ? ["orphans"] : []), ...(e.events.length ? ["events"] : [])], {
          emergency: true,
          entity_ids: e.orphans.map((o) => o.entity_id),
          event_types: e.events.map((o) => o.event_type),
        }),
    };
  }

  _safeTargets() {
    // on a damaged database an older backup may hold the last healthy one
    return this._overview.options.backup_rotation && !this._dbDamaged() ? ["backups", "files"] : ["files"];
  }

  _renderRec(r) {
    const t = this.t;
    const { title, desc } = this._recText(r);
    const busy = !!this._working;
    const jump = REC_JUMPS[r.id];
    const go = jump ? () => this._goTo(jump.key, jump.opts) : null;
    return html`<div class="rec">
      <div class="ico"><ha-icon icon=${REC_ICONS[r.id] || "mdi:broom"}></ha-icon></div>
      <div>
        <div class="t">${title}</div>
        <div class="muted small">${desc}</div>
      </div>
      <div class="act row">
        ${r.bytes ? html`<span class="amount">${bytes(r.bytes, this.lang)}</span>` : nothing}
        ${r.action === "clean" && go
          ? html`<button class="btn" aria-label=${t("action_for", { action: t("rec_show_list"), what: title })} @click=${go}>${t("rec_show_list")}</button>`
          : nothing}
        ${r.action === "clean"
          ? html`<button class="btn" aria-label=${t("action_for", { action: t("preview"), what: title })} ?disabled=${busy || !!this._cleanLock(r)}
              @click=${() => this._previewAndClean(r.targets)}>${t("preview")}</button>`
          : html`<button class="btn" aria-label=${t("action_for", { action: t("open"), what: title })}
              @click=${() => (r.url ? this._navigate(r.url) : go ? go() : this._setTab(r.view))}>${t("open")}</button>`}
      </div>
    </div>`;
  }

  /** The overview's folder explorer at /media or /share. */
  async _showFolder(name) {
    this._setTab("overview");
    await this.updateComplete;
    const explorer = this.renderRoot.querySelector("sm-folder-explorer");
    await explorer?.reload?.();
    const root = (this._folders?.roots || []).find((r) => r.path.endsWith(`/${name}`));
    if (root && explorer && this._folder?.root !== root.path) {
      if (root.scanned_at) {
        try {
          this._folder = await this._ws("folder_browse", { root: root.path, path: root.path });
        } catch (err) {
          this._showToast(this._errorText(err));
        }
      } else {
        explorer._scanFolder(root.path);
      }
    }
    await this.updateComplete;
    this.renderRoot.getElementById?.("explorer")?.scrollIntoView({ block: "start" });
  }

  _renderDraftBar() {
    if (!this._draft.size || (this._tab !== "database" && this._tab !== "rules")) return nothing;
    const t = this.t;
    const estimate = this._draftEstimate();
    return html`<div class="draftbar" role="region" aria-label=${t("draft", { n: this._draft.size })}>
      <div>
        <div class="txt">${t("draft", { n: this._draft.size })}</div>
        ${estimate > 0 ? html`<div class="muted small">${t("draft_estimate", { bytes: bytes(estimate, this.lang) })}</div>` : nothing}
      </div>
      <button class="btn" @click=${() => { this._draft = new Map(); this._afterApply = undefined; }}>${t("discard")}</button>
      <button class="btn primary" ?disabled=${!!this._working} @click=${this._applyDraft}>${t("apply")}</button>
    </div>`;
  }

  // --------------------------------------------------------------- backups

  _agentName(agentId) {
    if (agentId === "hassio.local" || agentId === "backup.local") return this.t("bk_local");
    if (agentId === "cloud.cloud") return "Home Assistant Cloud";
    const [domain, name] = agentId.split(".", 2);
    if (domain === "hassio" && name) return name;
    return domain.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
  }

  // ----------------------------------------------------------------- files

  _renderFiles() {
    const t = this.t;
    const data = this._overview.data;
    const scan = data.files || { hogs: [], large_files: [] };
    const busy = !!this._working;
    const repackPlan = data.database.repack;
    const repackOk = repackPlan
      ? !!repackPlan.method && (repackPlan.free_pages_bytes > 0 || repackPlan.can_convert)
      : data.disk.free > (data.database.size || 0) * 1.1;
    const hogBytes = scan.hogs.reduce((a, h) => a + (h.size_bytes || 0), 0);
    return html`
      ${this._section("files", {
        title: t("files_hogs_n", { n: scan.hogs.length }),
        meta: hogBytes ? html`<span class="muted small">${bytes(hogBytes, this.lang)}</span>` : nothing,
        fold: true,
      }, () => html`${scan.hogs.length === 0
          ? html`<p class="muted">${t("files_none")}</p>`
          : scan.hogs.map(
              (h) => html`<div class="list-row hog-line">
                <div>
                  <div>${t(`hog_${h.key}`)} ${h.kept
                    ? html`<span class="tag">${t("hog_kept")}</span>`
                    : html`<span class=${h.safety === "safe" ? "tag ok" : "tag warn"}>${t(`safety_${h.safety}`)}</span>`}</div>
                  ${h.key === "corrupt_databases" ? html`<div class="muted small">${t("hog_corrupt_hint")}</div>
                    ${this._rescueButton()}` : nothing}
                  ${this._hogSummary(h)}
                </div>
                <div class="num"><b>${bytes(h.size_bytes, this.lang)}</b></div>
                <div class="row hog-actions">
                  ${h.safety === "safe"
                    ? html`<button class="btn keep-hog" ?disabled=${busy} aria-label=${t("action_for", { action: t(h.kept ? "hog_unkeep" : "hog_keep"), what: t(`hog_${h.key}`) })}
                        @click=${() => this._keepHog(h.key, !h.kept)}>${t(h.kept ? "hog_unkeep" : "hog_keep")}</button>`
                    : nothing}
                  ${h.kept
                    ? nothing
                    : html`<button class="btn danger" ?disabled=${busy} aria-label=${t("action_for", { action: t("delete"), what: t(`hog_${h.key}`) })}
                        @click=${() => this._confirmHog(h)}>${t("delete")}</button>`}
                </div>
              </div>`
            )}`)}

      ${this._section("maintenance", {
        title: t("maintenance"),
        meta: data.reclaimable.repack ? html`<span class="muted small">${bytes(data.reclaimable.repack, this.lang)}</span>` : nothing,
        fold: true,
      }, () => html`
        <div class="list-row">
          <div><div>${t("repack_title")}</div><div class="muted small">${repackPlan ? this._repackPlanText(repackPlan) : repackOk ? t("repack_desc") : t("repack_impossible")}</div></div>
          <div class="num">${data.reclaimable.repack ? bytes(data.reclaimable.repack, this.lang) : ""}</div>
          <button class="btn" ?disabled=${busy || !repackOk} @click=${() => this._previewAndClean(["repack"])}>${t("run")}</button>
        </div>
        ${data.is_hassio
          ? html`<div class="list-row">
              <div><div>${t("docker_title")}</div><div class="muted small">${t("docker_desc")}</div></div>
              <div></div>
              <button class="btn" ?disabled=${busy} @click=${() => this._previewAndClean(["docker"])}>${t("run")}</button>
            </div>`
          : nothing}`)}

      ${scan.large_files.length
        ? this._section("large", { title: t("files_large"), fold: true }, () => html`
            <p class="muted small" style="margin-top:0">${t("files_large_hint")}</p>
            ${scan.large_files.map((f) => html`<div class="list-row"><div style="overflow-wrap:anywhere"><code>${f.path}</code></div><div></div><div class="num">${bytes(f.size_bytes, this.lang)}</div></div>`)}`)
        : nothing}
    `;
  }

  /** How many files and since when; the names only unfolded. */
  _hogSummary(h) {
    const t = this.t;
    const count = h.count ?? h.paths.length;
    const age = h.oldest ? t("hog_oldest", { when: relativeTime(h.oldest, t, this.lang) }) : "";
    return html`<div class="muted small">${t("hog_files", { n: number(count, this.lang) })}${age ? ` · ${age}` : ""}</div>
      <details class="hog-names"><summary class="small">${t("hog_names")}</summary>
        <div class="muted small" style="overflow-wrap:anywhere">${h.paths.join(", ")}${count > h.paths.length ? " …" : ""}</div>
      </details>`;
  }

  _renderAddons() {
    const t = this.t;
    const a = this._overview.data.addons;
    if (!a || !(a.items.length || a.leftovers.length)) return nothing;
    const max = Math.max(1, ...a.items.map((x) => x.total), ...a.leftovers.map((x) => x.total));
    const row = (x, name, tag) => html`<div class="addon-row">
        <div class="addon-name">${name}${tag}</div>
        <span class="bar"><span style=${`width:${x.total ? Math.max((x.total / max) * 100, 0.5) : 0}%`}></span></span>
        <span class="num"><b>${bytes(x.total, this.lang)}</b></span>
        <span class="muted small addon-split">${t("addons_split", { data: bytes(x.data, this.lang), config: bytes(x.config, this.lang) })}</span>
      </div>`;
    return html`<div class="card" id="addons">
      <h2 class="wrap">${t(before(this.hass?.config?.version, 2026, 2) ? "addons_title_old" : "addons_title")}<span class="spacer"></span>
        ${a.measured ? html`<span class="muted small">${t("addons_total", { bytes: bytes(a.total, this.lang), n: a.items.length })}</span>` : nothing}</h2>
      <p class="muted small" style="margin-top:0">${a.measured ? t("addons_hint") : t("addons_unmeasured")}</p>
      ${a.stopped_bytes ? html`<p class="small">${t("addons_stopped", { bytes: bytes(a.stopped_bytes, this.lang) })}</p>` : nothing}
      ${a.items.map((x) => row(x, html`<button class="linklike" @click=${() => this._navigate(`/config/app/${x.slug}/info`)}>${x.name}</button>`, x.state !== "started"
        ? html` <span class="tag">${t(x.state === "stopped" ? "addons_state_stopped" : "addons_state_other", { state: x.state })}</span>`
        : nothing))}
      ${a.leftovers.length
        ? html`<h3 class="sub">${t("addons_leftovers")}</h3>
          <p class="muted small" style="margin-top:0">${t("addons_leftovers_hint")}</p>
          ${a.leftovers.map((x) => row(x, html`<code>${x.slug}</code>`, nothing))}`
        : nothing}
    </div>`;
  }

  _showAddons() {
    this._setTab("overview");
    this.updateComplete.then(() => this.shadowRoot?.getElementById("addons")?.scrollIntoView({ block: "start" }));
  }

  async _keepHog(key, keep) {
    try {
      await this._ws("keep_files", { key, keep });
      await this._loadOverview();
      this._showToast(this.t(keep ? "hog_keep_toast" : "hog_unkeep_toast", { what: this.t(`hog_${key}`) }));
    } catch (err) {
      this._showToast(this._errorText(err));
    }
  }

  _confirmHog(h) {
    const t = this.t;
    // the scan this dialog shows: a file changed after it is not deleted
    const seenAt = this._overview?.data?.files?.scanned_at;
    const what = t(`hog_${h.key}`);
    const corrupt = h.key === "corrupt_databases";
    this._yes = false;
    this._dialog = {
      title: t("hog_title", { what }),
      body: () => html`${corrupt ? html`<p class="warn-text">${t("hog_corrupt_hint")}</p>`
          : html`<p class="muted copy-intro">${t("hog_intro")}${h.safety === "safe" ? ` ${t("del_regrown")}` : ""}</p>`}
        ${this._tiles({ gone: h.size_bytes })}
        ${this._gonePart(t("copy_later_title"), html`${h.paths.slice(0, PATHS_SHOWN).map((path) => this._line("mdi:folder-outline", html`<code>${path}</code>`))}
          ${h.paths.length > PATHS_SHOWN || (h.path_count || 0) > h.paths.length
            ? this._line("mdi:dots-horizontal", t("apply_more", { n: number(Math.max(h.path_count || 0, h.paths.length) - PATHS_SHOWN, this.lang) }), "",
                h.paths.slice(PATHS_SHOWN), Math.max(h.path_count || 0, h.paths.length) - PATHS_SHOWN)
            : nothing}`)}`,
      confirm: t("del_go"),
      disabled: true,
      wait: t("copy_yes_wait"),
      danger: true,
      action: () => this._clean(["files"], seenAt ? { hog_keys: [h.key], seen_at: seenAt } : { hog_keys: [h.key] }),
    };
  }

  // ---------------------------------------------------------------- dialog

}

if (!customElements.get("storage-manager-panel")) {
  customElements.define("storage-manager-panel", StorageManagerPanel);
}
