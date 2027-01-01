// The activity: what Storage Manager did, day by day, with Undo where rows
// can come back. The overview and the status line name entries the same way.
import { html, nothing } from "lit";
import { UNDO_DAYS } from "./util.js";
import { bytes, clock, dateTime, dayKey, dayTitle, list, number } from "./format.js";

const HISTORY_ICONS = {
  cleanup: "mdi:broom",
  undo: "mdi:undo",
  lean_template: "mdi:content-copy",
  rename_followed: "mdi:rename-outline",
  rename_leftover: "mdi:rename-outline",
  retention: "mdi:calendar-clock",
  retention_run: "mdi:calendar-clock",
  retention_hourly: "mdi:calendar-clock",
  standard_run: "mdi:calendar-clock",
  event_retention: "mdi:calendar-clock",
  event_retention_run: "mdi:calendar-clock",
  statistics_retention: "mdi:calendar-clock",
  influx_keep: "mdi:database-clock-outline",
  influx_keep_run: "mdi:database-clock-outline",
  influx_attribute_out: "mdi:tag-off-outline",
  influx_attribute_in: "mdi:tag-outline",
  influx_archive: "mdi:archive-arrow-down-outline",
  influx_archive_on: "mdi:archive-arrow-down-outline",
  influx_archive_off: "mdi:archive-arrow-down-outline",
  influx_archive_run: "mdi:archive-arrow-down-outline",
  group_rule: "mdi:shape-outline",
  auto_rules: "mdi:shape-outline",
  recorder_changes: "mdi:database-cog-outline",
  settings_loaded: "mdi:content-save-cog-outline",
  small_backups: "mdi:backup-restore",
  backup_series: "mdi:backup-restore",
  disable_dead: "mdi:power-plug-off-outline",
  enable_dead: "mdi:power-plug-outline",
  statistic_moved: "mdi:chart-line",
  statistics_rescued: "mdi:chart-line",
  meter_jump_corrected: "mdi:counter",
  statistics_on: "mdi:chart-line",
  statistics_age: "mdi:chart-line",
  statistics_age_run: "mdi:chart-line",
  statistics_off_run: "mdi:chart-line",
  statistics_forever: "mdi:chart-line",
  purge_entities: "mdi:trash-can-outline",
  interrupted: "mdi:alert-outline",
};
// a cleanup shows what it deleted
const TARGET_ICONS = {
  backups: "mdi:backup-restore",
  files: "mdi:file-outline",
  docker: "mdi:docker",
  orphans: "mdi:database-remove-outline",
  purge: "mdi:database-remove-outline",
  unused_attributes: "mdi:tag-off-outline",
  statistics: "mdi:chart-line-variant",
  unused_statistics: "mdi:chart-line-variant",
  statistics_age: "mdi:chart-line-variant",
  events: "mdi:lightning-bolt-outline",
  dead: "mdi:ghost-outline",
  repack: "mdi:arrow-collapse-vertical",
};

/** Entries without those an undone entry already tells: its Undo, and the
 * entities that Undo enabled again. An Undo that failed or left something
 * out stays a line of its own. */
export function foldUndone(history) {
  const undone = new Map(history.filter((h) => h.details?.undone && h.details.undo?.id).map((h) => [h.details.undo.id, h]));
  const told = history.filter((h) => h.action === "undo" && undone.has(h.details?.undo_id)
    && !h.details.failed && !h.details.recreated?.length && !h.details.changed);
  const enabledBy = (h) => told.some((u) => {
    const dead = undone.get(u.details.undo_id).details.deleted?.dead || [];
    const gap = Date.parse(u.time) - Date.parse(h.time);
    return gap >= 0 && gap < 60000 && h.details?.entities?.length && h.details.entities.every((e) => dead.includes(e));
  });
  return history.filter((h) => !told.includes(h) && !(h.action === "enable_dead" && enabledBy(h)));
}

// runs that start by the clock
const RUNS = new Set(["retention_hourly", "retention_run", "event_retention_run", "standard_run",
  "statistics_age_run", "statistics_off_run", "influx_keep_run", "influx_archive_run"]);

/** What the overview and the status line call the latest: what a person did, and a run
 * that broke off. The others would stand there every morning, one of them all day; they
 * are shown when there is nothing else. */
export function latest(history) {
  const all = foldUndone(history);
  const chosen = all.filter((h) => h.details?.failed || !RUNS.has(h.action));
  return chosen.length ? chosen : all;
}

// deleted in the database: Undo brings these back when a copy was saved
const DB_ROWS = new Set(["orphans", "purge", "statistics", "unused_statistics", "statistics_age", "events", "dead"]);
// their Undo takes back what was written: once done, there is nothing to bring back again
const TAKEN_BACK = new Set(["statistics_rescued", "meter_jump_corrected", "statistic_moved"]);
const OUTSIDE = new Set(["files", "backups", "docker"]);
// the counts a cleanup writes down: none of them, and the step deleted nothing
const COUNTS = {
  backups: (gone) => gone.backups_count,
  orphans: (gone) => gone.entities?.length,
  events: (gone) => gone.event_rows ?? 0,
  statistics: (gone) => gone.statistics?.length,
  unused_statistics: (gone) => gone.unused_statistics?.length,
  dead: (gone) => gone.dead?.length,
  unused_attributes: (gone) => gone.unused_attribute_rows,
  statistics_age: (gone) => gone.statistics_age?.rows,
};

/** The steps of a cleanup that did something, as far as its entry tells. */
export function stepsDone({ targets = [], results, deleted = {} }) {
  // an entry of an early version holds no results: its steps are taken as done
  if (!results) return targets;
  return targets.filter((x) => {
    if (results[x] == null) return false;
    const n = COUNTS[x]?.(deleted);
    // without a count the freed space tells it for what lies on the disk
    return n != null ? n > 0 : !["files", "backups"].includes(x) || results[x] > 0;
  });
}

/** @param {typeof import("./panel.js").PanelBase} Base */
export const ActivitySection = (Base) =>
  class extends Base {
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
      const done = h.action === "cleanup" ? stepsDone(h.details || {}) : [];
      const { backups_count: thinned, backups_skipped: skipped } = h.details?.deleted || {};
      if (h.action === "cleanup" && skipped && (!h.details.results || !done.length))
        return t("action_backups_skipped", { place: skipped.map((a) => this._agentName(a)).join(", ") });
      if (h.action === "cleanup" && h.details?.automatic && (h.details.targets || []).includes("backups"))
        return thinned ? t("action_backups_thinned_n", { n: number(thinned, this.lang) }) : t("action_backups_thinned");
      // an Undo that stopped half way: rows already back stay, trying again is safe
      if (h.action === "undo" && h.details?.failed) return t("action_undo_failed");
      if (h.action === "undo" && (h.details?.recreated?.length || h.details?.changed)) return t("action_undo_partly");
      if (h.action === "rename_followed") {
        return t("action_rename_followed", { old: h.details?.from ?? "", new: h.details?.to ?? "" });
      }
      if (h.action === "rename_leftover") {
        const vars = { new: h.details?.to ?? "" };
        const said = (h.details?.still || []).map((key) => t(`action_rename_still_${key}`, vars));
        return [...(h.details?.dropped ? [t("action_rename_dropped", vars)] : []), ...(h.details?.influx ? [t("action_rename_influx", vars)] : []), ...said].join(" · ")
          || t("action_rename_leftover", vars);
      }
      // what was deleted, not just "Cleanup"; a run that stopped says so instead
      if (h.action === "cleanup" && !h.details?.failed && !h.details?.blocked) {
        const gone = done.filter((x) => x !== "repack");
        const one = gone.length === 1 ? gone[0] : !gone.length && done.length ? "repack" : null;
        if (one && TARGET_ICONS[one]) return t(`done_${one}`);
        if (gone.length) return t("done_several", { what: list(gone.map((x) => t(`target_${x}`)), this.lang) });
        if ((h.details?.targets || []).length) return t("act_nothing");
      }
      if (h.action === "influx_keep_run" && h.details?.failed) return t("action_influx_keep_failed");
      if (h.action === "influx_archive_run") {
        const { entities = 0, kept = 0 } = h.details || {};
        return t(!entities && kept ? "action_influx_archive_kept" : "action_influx_archive_run", { n: number(entities || kept, this.lang) });
      }
      if (h.action === "influx_keep") return this._influxKeepSaid(h.details || {});
      if (["influx_keep_run", "influx_filled", "influx_left_out", "influx_sent_again", "influx_archive_on", "influx_archive_off"].includes(h.action))
        return t(`action_${h.action}`, { n: number(h.details?.count || 0, this.lang) });
      if (["influx_attribute_out", "influx_attribute_in"].includes(h.action)) return t(`action_${h.action}`, { name: h.details?.attribute || "" });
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

    /** An entry as a line: its icon, what happened, and to what. */
    _historyParts(h) {
      const label = this._historyLabel(h);
      // "what happened: to what" reads as a line and its detail; a count stays in the line
      const [, title, what] = label.match(/^(.+?)\s?: (?!\d+$)(.+)$/) || [null, label, ""];
      const targets = h.action === "cleanup" ? stepsDone(h.details || {}) : [];
      const icon = h.details?.failed || h.details?.blocked || h.details?.errors?.length
        ? "mdi:alert-outline"
        : TARGET_ICONS[targets[0]] || HISTORY_ICONS[h.action] || "mdi:history";
      return { title, what, icon };
    }

    /** Today's actions with their time, older ones with the date. */
    _historyWhen(h) {
      return dayKey(h.time) === dayKey(Date.now()) ? clock(Date.parse(h.time) / 1000, this.lang) : dateTime(h.time, this.lang);
    }

    _undoAvailable(h) {
      const id = h.details?.undo?.id;
      return !!id && (this._history?.undo_available || this._overview?.undo_available || []).includes(id);
    }

    /** Whether what a cleanup deleted can come back, when there is no Undo. */
    _goneNote(h, done) {
      const d = h.details || {};
      if (["influx_keep", "influx_keep_run"].includes(h.action)) return (d.points || d.count) && !d.undo && !d.failed ? this.t("act_for_good") : "";
      // one that failed says so; without results it is not known how far it came
      if (h.action !== "cleanup" || d.undo || !done.length || (d.failed && !d.results)) return "";
      // a full backup made before holds the rows
      if (done.some((x) => DB_ROWS.has(x))) return d.backup ? "" : this.t("act_no_copy");
      return done.some((x) => OUTSIDE.has(x)) ? this.t("act_for_good") : "";
    }

    _undoButton(h, label = "undo_button") {
      return html`<button class="btn" ?disabled=${!!this._working}
        aria-label=${this.t("action_for", { action: this.t(label), what: `${this._historyLabel(h)}, ${dateTime(h.time, this.lang)}` })}
        @click=${() => this._previewUndo(h.details.undo.id)}>${this.t(label)}</button>`;
    }

    /**
     * That a run did not get through, in words.
     * @param {{ details?: any }} entry
     */
    _historyStopped({ details: d = {} }) {
      return [d?.blocked && this.t("history_blocked"), d?.failed && this.t("history_failed")].filter(Boolean).join(" · ");
    }

    _historyRow(h) {
      const t = this.t;
      const d = h.details || {};
      const { title, what, icon } = this._historyParts(h);
      const stopped = d.failed || d.blocked;
      const targets = d.targets || [];
      const done = h.action === "cleanup" ? stepsDone(d) : [];
      const errors = h.action === "cleanup" ? (d.errors || []).filter((e) => !(d.deleted?.backups_skipped && !done.length && String(e).startsWith("backup rotation skipped"))) : [];
      const available = this._undoAvailable(h);
      const undone = !!d.undone && !!d.undo;
      const open = undone && this._undoneOpen === d.undo.id;
      // rows a cleanup deleted can be gone again and come back once more; nothing else can
      const again = available && !TAKEN_BACK.has(h.action);
      const sub = [
        clock(Date.parse(h.time) / 1000, this.lang),
        h.freed_bytes > 0 ? bytes(h.freed_bytes, this.lang) : "",
        what,
        d.interrupted_action ? t(`action_${d.interrupted_action}`) : "",
        d.interrupted_action === "cleanup" ? list(targets.map((x) => t(`target_${x}`)), this.lang) : "",
        d.settings_back ? t("history_settings_back", { n: number(d.settings_back, this.lang) }) : "",
        h.action === "cleanup" && stopped ? list(targets.map((x) => t(`target_${x}`)), this.lang) : "",
        !stopped && done.length > 1 && done.includes("repack") ? t("done_repack") : "",
        this._goneNote(h, done),
        this._historyStopped(h),
        d.undo && !undone && !available ? t("undo_expired") : "",
      ].filter(Boolean);
      const names = d.deleted?.backups || [];
      return html`<li class="history-row ${stopped || errors.length ? "warn" : ""}">
        <ha-icon icon=${icon}></ha-icon>
        <div class="txt"><div class="t">${title}${this._postDisableTag(h)}</div>
          <div class="muted small">${sub.join(" · ")}</div>
          ${errors.map((e) => html`<div class="small">${this._cleanErrorText(e)}</div>`)}
          ${names.length
            ? html`<details class="small muted"><summary>${t("backup_names")}</summary>${names.map((name) => html`<div>${name}</div>`)}</details>`
            : nothing}</div>
        ${undone
          ? html`<button class="undone small" aria-expanded=${open ? "true" : "false"} @click=${() => (this._undoneOpen = open ? undefined : d.undo.id)}>
              <ha-icon icon="mdi:check"></ha-icon>${t("undo_done_at")} <span aria-hidden="true">${open ? "▴" : "▾"}</span></button>`
          : available
          ? this._undoButton(h)
          : nothing}
        ${open
          ? html`<div class="again"><p class="muted small">${t(again ? "act_undone" : "act_undone_only", { date: dateTime(d.undone, this.lang) })}</p>
              ${again ? this._undoButton(h, "act_again") : nothing}</div>`
          : nothing}
      </li>`;
    }

    _renderActivity() {
      const t = this.t;
      const { data, options } = this._overview;
      const history = foldUndone(this._history?.history || this._overview.history);
      const days = [];
      for (const h of history) {
        const key = dayKey(h.time);
        if (days.at(-1)?.key !== key) days.push({ key, time: h.time, entries: [] });
        days.at(-1).entries.push(h);
      }
      return html`<div class="card activity">
        <button class="linklike small" @click=${() => this._setTab("overview")}>‹ ${t("tab_overview")}</button>
        <h1 class="page-title">${t("activity_title")}</h1>
        <p class="muted">${options?.targeted_backup ? t("act_about", { days: UNDO_DAYS }) : t("act_about_plain")}</p>
        ${data.freed_total
          ? html`<div class="act-total"><ha-icon icon="mdi:harddisk"></ha-icon>
              <div><b>${bytes(data.freed_total, this.lang)}</b><span class="small muted">${t("act_total")}</span></div></div>`
          : nothing}
        ${history.length ? nothing : html`<p class="muted">${t("history_empty")}</p>`}
        ${days.map((day) => html`<h2 class="act-day">${dayTitle(day.time, this.lang)}</h2>
          <ul class="act-list">${day.entries.map((h) => this._historyRow(h))}</ul>`)}
      </div>`;
    }
  };
