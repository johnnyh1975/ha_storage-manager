// The activity: what Storage Manager did, day by day, with Undo where rows
// can come back. The overview and the status line name entries the same way.
import { html, nothing } from "lit";
import { bytes, clock, dateTime, dayKey, dayTitle, list, number } from "./format.js";

const UNDO_DAYS = 14; // how long an undo file is kept (undo.KEEP_DAYS)
const HISTORY_ICONS = {
  cleanup: "mdi:broom",
  undo: "mdi:undo",
  lean_template: "mdi:content-copy",
  rename_followed: "mdi:rename-outline",
  rename_leftover: "mdi:rename-outline",
  retention: "mdi:calendar-clock",
  retention_run: "mdi:calendar-clock",
  event_retention: "mdi:calendar-clock",
  event_retention_run: "mdi:calendar-clock",
  statistics_retention: "mdi:calendar-clock",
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
  statistics_on: "mdi:chart-line",
  statistics_age: "mdi:chart-line",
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
    && !h.details.failed && !h.details.recreated?.length);
  const enabledBy = (h) => told.some((u) => {
    const dead = undone.get(u.details.undo_id).details.deleted?.dead || [];
    const gap = Date.parse(u.time) - Date.parse(h.time);
    return gap >= 0 && gap < 60000 && h.details?.entities?.length && h.details.entities.every((e) => dead.includes(e));
  });
  return history.filter((h) => !told.includes(h) && !(h.action === "enable_dead" && enabledBy(h)));
}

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
      // what was deleted, not just "Cleanup"; a run that stopped says so instead
      if (h.action === "cleanup" && !h.details?.failed && !h.details?.blocked) {
        const targets = h.details?.targets || [];
        const gone = targets.filter((x) => x !== "repack");
        const one = gone.length === 1 ? gone[0] : !gone.length && targets.length ? "repack" : null;
        if (one && TARGET_ICONS[one]) return t(`done_${one}`);
        if (gone.length) return t("done_several", { what: list(gone.map((x) => t(`target_${x}`)), this.lang) });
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

    /** An entry as a line: its icon, what happened, and to what. */
    _historyParts(h) {
      const label = this._historyLabel(h);
      // "what happened: to what" reads as a line and its detail; a count stays in the line
      const [, title, what] = label.match(/^(.+?)\s?: (?!\d+$)(.+)$/) || [null, label, ""];
      const targets = h.details?.targets || [];
      const icon = h.details?.failed || h.details?.blocked
        ? "mdi:alert-outline"
        : (h.action === "cleanup" && TARGET_ICONS[targets[0]]) || HISTORY_ICONS[h.action] || "mdi:history";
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

    _undoButton(h) {
      return html`<button class="btn" ?disabled=${!!this._working}
        aria-label=${this.t("action_for", { action: this.t("undo_button"), what: `${this._historyLabel(h)}, ${dateTime(h.time, this.lang)}` })}
        @click=${() => this._previewUndo(h.details.undo.id)}>${this.t("undo_button")}</button>`;
    }

    _historyRow(h) {
      const t = this.t;
      const d = h.details || {};
      const { title, what, icon } = this._historyParts(h);
      const stopped = d.failed || d.blocked;
      const targets = d.targets || [];
      const available = this._undoAvailable(h);
      const undone = !!d.undone && !!d.undo;
      const open = undone && this._undoneOpen === d.undo.id;
      const sub = [
        clock(Date.parse(h.time) / 1000, this.lang),
        h.freed_bytes > 0 ? bytes(h.freed_bytes, this.lang) : "",
        what,
        d.interrupted_action ? t(`action_${d.interrupted_action}`) : "",
        d.settings_back ? t("history_settings_back", { n: number(d.settings_back, this.lang) }) : "",
        h.action === "cleanup" && stopped ? list(targets.map((x) => t(`target_${x}`)), this.lang) : "",
        h.action === "cleanup" && !stopped && targets.length > 1 && targets.includes("repack") ? t("done_repack") : "",
        d.blocked ? t("history_blocked") : "",
        d.failed ? t("history_failed") : "",
        d.undo && !undone && !available ? t("undo_expired") : "",
      ].filter(Boolean);
      const names = d.deleted?.backups || [];
      return html`<li class="history-row ${stopped ? "warn" : ""}">
        <ha-icon icon=${icon}></ha-icon>
        <div class="txt"><div class="t">${title}${this._postDisableTag(h)}</div>
          <div class="muted small">${sub.join(" · ")}</div>
          ${names.length
            ? html`<details class="small muted"><summary>${t("backup_names")}</summary>${names.map((name) => html`<div>${name}</div>`)}</details>`
            : nothing}</div>
        ${undone
          ? html`<button class="undone small" aria-expanded=${open ? "true" : "false"} @click=${() => (this._undoneOpen = open ? undefined : d.undo.id)}>
              <ha-icon icon="mdi:check"></ha-icon>${t("undo_done_at")}</button>`
          : available
          ? this._undoButton(h)
          : nothing}
        ${open
          ? html`<div class="again"><p class="muted small">${t(available ? "act_undone" : "act_undone_only", { date: dateTime(d.undone, this.lang) })}</p>
              ${available ? this._undoButton(h) : nothing}</div>`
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
