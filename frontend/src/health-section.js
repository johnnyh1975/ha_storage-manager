// Health cards, safety steps in the preview, blocked deletions, progress.
import { html, nothing } from "lit";
import { bytes, number, dateTime } from "./format.js";

const STATUS_ICONS = {
  ok: "mdi:check-circle",
  warning: "mdi:alert",
  error: "mdi:alert-circle",
  info: "mdi:information-outline",
  unknown: "mdi:help-circle-outline",
};
// a step that protects the rows failed: going ahead without it is the person's choice
const BACKUP_REASONS = [
  "backup_unavailable", "backup_no_location", "backup_failed", "backup_not_verified", "undo_failed", "backup_without_database",
];
// problems first: a warning between ten OK lines is easy to miss
const STATUS_ORDER = { error: 0, warning: 1, info: 2, unknown: 3, ok: 4 };
const NEEDS_LOOK = new Set(["error", "warning"]);
// why Home Assistant's nightly purge is stuck (purge_watch.py), as far as it can be told
const PURGE_CAUSES = new Set(["damaged", "space", "offline"]);
// where Home Assistant sets up what a backup check misses
// apps that make backups past Home Assistant and report them (external_backups.py)
const BACKUP_TOOLS = {
  google_drive_backup: "Google Drive Backup",
  samba_backup: "Samba Backup",
  onedrive_backup: "OneDrive Backup",
  auto_backup: "Auto Backup",
};
// a warning a person may have good reasons for (health.HIDEABLE)
const HIDEABLE = new Set(["schedule", "offsite", "encryption", "database_included", "apps_included", "restore_test", "cleaners", "small_counted"]);
// the Supervisor's folders, by the names of the backup plan
const PART_FOLDERS = {
  media: "plan_folder_media",
  share: "plan_folder_share",
  ssl: "plan_folder_ssl",
  "addons/local": "plan_folder_local_addons",
};
const BACKUP_PLACES = {
  schedule: ["backup_set_schedule", "/config/backup/settings"],
  database_included: ["backup_open_settings", "/config/backup/settings"],
  apps_included: ["backup_open_settings", "/config/backup/settings"],
  offsite: ["backup_add_location", "/config/backup/settings"],
  encryption: ["backup_open_locations", "/config/backup/settings"],
  agents: ["backup_open_locations", "/config/backup/settings"],
};

export const HealthSection = (Base) =>
  class extends Base {
    // ------------------------------------------------------------ loading

    async _loadHealth(force = false) {
      try {
        this._health = await this._ws("health", { force });
        await this._loadBackupSetup?.();
      } catch (err) {
        this._showToast(this._errorText(err));
      }
    }

    async _attest(key, done) {
      try {
        this._health = await this._ws("attest", { key, done });
      } catch (err) {
        this._showToast(this._errorText(err));
      }
    }

    async _hideCheck(key, hidden) {
      try {
        this._health = await this._ws("hide_check", { key, hidden });
        if (hidden) this._showToast(this.t("check_hidden_toast"));
        else if (!this._health.backups.checks.some((c) => c.hidden)) this._hiddenOpen = false;
      } catch (err) {
        this._showToast(this._errorText(err));
      }
    }

    async _checkIntegrity() {
      this._working = "safety_integrity";
      try {
        const res = await this._ws("check_integrity");
        this._showToast(this.t(`integrity_${res.result}`));
        await Promise.all([this._loadOverview(), this._loadHealth(true)]);
      } catch (err) {
        this._showToast(this._errorText(err));
      } finally {
        this._working = null;
      }
    }

    async _stopAnalysis() {
      try {
        await this._ws("stop_analysis");
      } catch (err) {
        this._showToast(this._errorText(err));
      }
    }

    // ------------------------------------------------------------ helpers

    _busyText(busy) {
      if (!busy) return "";
      const [key, share] = String(busy).split(":");
      const known = this.t(`busy_${key}`);
      // a step without a text of its own never shows its internal name
      const label = known === `busy_${key}` ? this.t("busy_other") : known;
      return share !== undefined ? `${label} ${share} %` : label;
    }

    _renderAnalysisProgress(db) {
      const p = db.analysis_progress;
      if (!db.analysis_running || !p) return nothing;
      const t = this.t;
      const share = Math.round((p.share || 0) * 100);
      return html`<div class="progress-row">
        <div class="progress" role="progressbar" aria-label=${t("db_analysis_running")} aria-valuemin="0" aria-valuemax="100" aria-valuenow=${share}>
          <div style="width:${share}%"></div>
        </div>
        <span class="muted small">${t(`phase_${p.phase}`)} · ${share} %</span>
        <button class="btn" @click=${this._stopAnalysis}>${t("stop")}</button>
      </div>`;
    }

    _repackPlanText(plan) {
      const t = this.t;
      if (!plan) return t("repack_desc");
      const vars = {
        need: bytes(plan.need, this.lang),
        free: bytes(plan.disk_free, this.lang),
        ram: bytes(plan.options?.memory?.need_ram, this.lang),
        ram_free: plan.ram_free === null || plan.ram_free === undefined ? "?" : bytes(plan.ram_free, this.lang),
        mem_need: bytes(plan.options?.memory?.need, this.lang),
        gain: bytes(plan.free_pages_bytes, this.lang),
        live: bytes(plan.live_bytes, this.lang),
        missing: bytes(plan.missing_bytes, this.lang),
        reduce: bytes(plan.reduce_bytes, this.lang),
      };
      if (!plan.free_pages_bytes) return t(plan.can_convert ? "repack_convert_only" : "repack_nothing");
      if (!plan.method) return t("repack_plan_none", vars);
      return t(`repack_plan_${plan.method}`, vars);
    }

    _safetyItems(safety, targets = []) {
      if (!safety) return nothing;
      const t = this.t;
      const items = [];
      const space = safety.space;
      const spaceVars = {
        need: bytes(space.need, this.lang),
        free: bytes(space.free, this.lang),
        work: bytes(space.work, this.lang),
        backup: bytes(space.backup, this.lang),
      };
      const split = space.backup
        ? ` ${t(space.backup_source === "previous" ? "safety_space_split_previous" : "safety_space_split_file", spaceVars)}`
        : "";
      if (space.server) {
        // MariaDB / PostgreSQL: the deletion needs room on the database server
        items.push(html`<li class=${space.ok ? "" : "bad"}>${t(space.need ? (space.ok ? "safety_space_ok" : "safety_space_low") : "safety_space_server_only", spaceVars)}${space.need ? html` ${t("safety_space_server")}` : nothing}</li>`);
      } else {
        items.push(html`<li class=${space.ok ? "" : "bad"}>${t(space.ok ? "safety_space_ok" : "safety_space_low", spaceVars)}${split}</li>`);
      }
      if (safety.integrity !== "unsupported") items.push(html`<li>${t(`safety_integrity_${safety.integrity}`)}</li>`);
      const b = safety.backup;
      const leftovers = b.action === "not_needed" && targets.includes("unused_attributes");
      if (leftovers) items.push(html`<li>${t("safety_backup_not_needed_left")}</li>`);
      if (!leftovers || targets.includes("purge")) items.push(html`<li class=${b.action === "unavailable" || b.action === "without_database" || b.action === "stop_no_copy" ? "bad" : ""}>${t(`safety_backup_${b.action}`, {
        name: b.name || "",
        date: b.date ? dateTime(b.date, this.lang) : "",
        agents: (b.agents || []).map((a) => this._agentName(a)).join(", "),
        undo: bytes(space.undo || 0, this.lang),
      })}${b.action === "undo" ? t(b.fallback ? "safety_backup_undo_fallback" : "safety_backup_undo_stop") : ""}</li>`);
      return html`<h3 class="sub">${t("safety_title")}</h3><ul class="safety">${items}</ul>`;
    }

    _handleBlocked(blocked, retry) {
      const t = this.t;
      // without a retry (rules), the dialog only explains why nothing happened
      const backupProblem = !!retry && BACKUP_REASONS.includes(blocked.reason);
      const nocopy = blocked.reason === "undo_failed" && blocked.detail === "purge";
      this._dialog = {
        title: t("blocked_title"),
        // outdated rows with no copy chosen: the designed stop, said as such
        body: html`<p>${t(nocopy ? "blocked_undo_failed_purge" : `blocked_${blocked.reason}`, {
            detail: blocked.detail || "",
            need: bytes(Number(blocked.detail) || 0, this.lang),
          })}</p>
          ${blocked.detail && blocked.reason !== "no_space" && !nocopy
            ? html`<details class="muted small"><summary>${t("tech_detail")}</summary><code>${blocked.detail}</code></details>`
            : nothing}
          ${backupProblem && !nocopy ? html`<p class="muted small">${t("blocked_without_backup_hint")}</p>` : nothing}`,
        confirm: t("continue_without_backup"),
        danger: true,
        // nothing to choose: only OK
        info: !backupProblem,
        action: () => retry(),
      };
    }

    // -------------------------------------------------------------- cards

    _toolName(tool) {
      return BACKUP_TOOLS[tool] || tool;
    }

    _checkRow(check, extra = nothing) {
      const t = this.t;
      const v = { ...(check.values || {}) };
      for (const key of ["bytes", "need", "free", "typical", "per_day", "before_per_day"]) {
        if (typeof v[key] === "number") v[key] = bytes(v[key], this.lang);
      }
      if (v.at) v.at = dateTime(v.at, this.lang);
      if (check.key === "parts") v.parts = this._partNames(v);
      if (check.key === "apps_included" && Array.isArray(v.apps)) v.apps = this._appNames(v.apps);
      if (Array.isArray(v.stale)) v.stale = v.stale.map((a) => this._copyPlaceName(a)).join(", ");
      if (v.date) v.date = dateTime(v.date, this.lang);
      if (Array.isArray(v.agents)) v.agents = v.agents.map((a) => this._agentName(a)).join(", ");
      if (typeof v.share === "number") v.share = `${Math.round(v.share * 100)} %`;
      if (typeof v.count === "number") v.count = number(v.count, this.lang);
      for (const [key, value] of Object.entries(v)) if (value === null || value === undefined) v[key] = t("value_unavailable");
      // who made the backup when it was not Home Assistant's own schedule
      const by = v.failed ? "_failed"
        : check.key === "small_counted" && !v.read ? "_unread"
        // fresh at one place, outdated at another
        : v.stale ? "_stale" : v.tool ? "_tool" : v.regular ? "_regular" : v.unscheduled ? "_unscheduled"
        : v.partial ? "_partial"
        : check.key === "apps_included" && v.newest ? "_newest"
        // the database runs elsewhere (in no backup here), or as an app
        : v.elsewhere && check.status !== "ok" && !(check.key === "newest" && check.status === "warning") ? "_elsewhere"
        : v.addon && check.status === "warning" ? "_addon"
        // the nightly purge: how far it is, or why it does not get through
        : check.key === "purge" && check.status === "info" && v.state === "shrinks" ? "_shrinks"
        : check.key === "purge" && check.status === "warning" && PURGE_CAUSES.has(v.cause) ? `_${v.cause}`
        : check.key === "growth" && check.status === "warning" && v.stuck ? "_stuck" : "";
      if (v.tool) v.tool = this._toolName(v.tool);
      return html`<div class="check ${check.hidden ? "hidden-note" : check.status}">
        <ha-icon icon=${STATUS_ICONS[check.status] || STATUS_ICONS.unknown}></ha-icon>
        <div class="txt">
          <div>${t(check.key === "newest" && v.elsewhere ? "check_newest_elsewhere" : `check_${check.key}`)}</div>
          <div class="muted small">${check.key === "statistics" && check.status === "warning" && !check.values?.count
            ? t("stat_duplicates", { count: number(check.values?.duplicates || 0, this.lang) })
            : check.key === "small" && check.values?.reason
              ? this._smallReason(check.values.reason, check.values.detail)
              : t(`check_${check.key}_${check.status}${by}`, v)}</div>
          ${/* the statistics list can be long: its action stays at the top, by its summary */ ""}
          ${check.key === "statistics" && extra !== nothing ? html`<div class="check-act">${extra}</div>` : nothing}
          ${check.key === "statistics" ? this._statisticsDetail(check.values || {}) : nothing}
          ${check.key === "offsite" ? this._placesDetail(check.values?.places) : nothing}
          ${check.key === "writers" && Array.isArray(check.values?.writers)
            ? html`<ul class="group-members writers">${check.values.writers.map(
                (w) => html`<li><span>${this._rowById?.(w.entity_id)?.name || w.entity_id}
                  <span class="muted small">${w.before === null || w.before === undefined
                    ? t("writer_new", { now: number(w.per_day, this.lang) })
                    : t("writer_rate", { before: number(w.before, this.lang), now: number(w.per_day, this.lang) })}</span></span>
                  <button class="btn" aria-label=${t("action_for", { action: t("writer_handle"), what: this._rowById?.(w.entity_id)?.name || w.entity_id })}
                    @click=${() => this._openDetail?.(w.entity_id)}>${t("writer_handle")}</button></li>`
              )}</ul>`
            : nothing}
        </div>
        ${check.key === "statistics" ? nothing : extra}
      </div>`;
    }

    /** The apps and folders a backup lost, by name. */
    _partNames({ apps, folders }) {
      const names = apps?.length ? [this._appNames(apps)] : [];
      return [...names, ...(folders || []).map((f) => (PART_FOLDERS[f] ? this.t(PART_FOLDERS[f]) : `/${f}`))].join(", ");
    }

    /** A backup location with its own name: two of one kind can be told apart. */
    _copyPlaceName(id) {
      const agent = this._backupSetup?.agents?.find((a) => a.id === id);
      return this._setupAgentName(agent || { id });
    }

    /** With copies at more than one place: how old the newest is at each. */
    _placesDetail(places) {
      if (!Array.isArray(places) || !places.length) return nothing;
      const t = this.t;
      return html`<ul class="group-members copy-places">${places.map((p) => html`<li class=${p.old ? "old" : ""}>${[
        t("place_copy", {
          place: p.tool ? this._toolName(p.tool) : this._copyPlaceName(p.agent),
          when: p.date ? dateTime(p.date, this.lang) : t(p.unreachable ? "place_unreachable" : "place_no_copy"),
        }),
        p.old ? t("place_old") : null,
        p.unused ? t("place_unused") : null,
      ].filter(Boolean).join(" · ")}</li>`)}</ul>`;
    }

    /** What the statistics check found, in plain words: per statistic, hours missing, hours twice. */
    _statisticsDetail(values) {
      const t = this.t;
      const items = Array.isArray(values.items) ? values.items : [];
      const gaps = values.gaps;
      const span = gaps?.spans?.[0];
      const lines = [];
      if (values.count && values.duplicates)
        lines.push(html`<p class="muted small">${t("stat_duplicates", { count: number(values.duplicates, this.lang) })}</p>`);
      if (gaps?.hours && span)
        lines.push(html`<p class="muted small stat-gaps">${t("stat_gaps", {
          hours: number(gaps.hours, this.lang),
          days: number(gaps.days || 30, this.lang),
          start: dateTime(span.start, this.lang),
          end: dateTime(span.end, this.lang),
        })}</p>`);
      if (!items.length && !lines.length) return nothing;
      return html`${items.length
        ? html`<ul class="group-members stat-issues">${items.map((item) => html`<li><span>${this._rowById?.(item.statistic_id)?.name || item.statistic_id}
              <span class="muted small">${this._statIssueText(item)}${item.type === "no_state" && item.orphan ? ` ${t("move_orphan")}` : ""}</span></span>
              ${item.type === "no_state" && item.orphan
                ? html`<button class="btn" aria-label=${t("action_for", { action: t("stat_move"), what: item.statistic_id })}
                    @click=${() => this._askMoveStatistic(item.statistic_id)}>${t("stat_move")}</button>`
                : nothing}</li>`)}</ul>
            ${values.more ? html`<p class="muted small">${t("stat_more", { count: number(values.more, this.lang) })}</p>` : nothing}`
        : nothing}${lines}`;
    }

    // ------------------------------------------------------------ statistic to a successor

    /** Pick the successor, see what happens, confirm: one dialog. */
    async _askMoveStatistic(statisticId) {
      const t = this.t;
      let found;
      try {
        found = await this._ws("statistic_successors", { statistic_id: statisticId });
      } catch (err) {
        this._showToast(this._errorText(err));
        return;
      }
      this._movePick = null;
      this._movePreview = null;
      const host = this;
      this._dialog = {
        title: t("move_title", { name: statisticId }),
        body: () => this._moveBody(found),
        confirm: t("move_confirm"),
        get disabled() {
          return !host._movePreview || !!host._movePreview.blocked || !!host._working;
        },
        action: () => this._moveStatistic(statisticId, host._movePick, host._movePreview),
      };
    }

    _moveBody(found) {
      const t = this.t;
      const unit = found.unit || "–";
      if (!found.items.length) return html`<p>${t("move_none", { unit })}</p>`;
      return html`<p>${t("move_intro")}</p>
        <fieldset class="move-pick">
          <legend class="small">${t("move_pick", { unit })}</legend>
          ${found.items.map((i) => html`<label>
            <input type="radio" name="move-target" .checked=${this._movePick === i.entity_id}
              @change=${() => this._pickMove(found.statistic_id, i.entity_id)} />
            <span>${i.name} <span class="muted small">${i.entity_id}</span></span>
          </label>`)}
        </fieldset>
        ${this._moveText(unit)}`;
    }

    async _pickMove(statisticId, target) {
      this._movePick = target;
      this._movePreview = null;
      let preview;
      try {
        preview = await this._ws("move_statistic", { statistic_id: statisticId, target, dry_run: true });
      } catch (err) {
        preview = { blocked: "error", detail: this._errorText(err) };
      }
      // an answer for a sensor picked before the current one is dropped
      if (this._movePick === target) this._movePreview = preview;
    }

    _moveText(unit) {
      const t = this.t;
      const p = this._movePreview;
      if (!this._movePick) return nothing;
      if (!p) return html`<p class="muted small">${t("move_checking")}</p>`;
      const n = (v) => number(v, this.lang);
      if (p.blocked) {
        const key = `move_blocked_${p.blocked}`;
        const text = t(key);
        return html`<p class="warn-text small move-result">${text !== key ? text : p.detail || t("move_blocked", { reason: p.blocked })}</p>`;
      }
      return html`<p class="move-result">${p.mode === "rename"
          ? t("move_rename", { hours: n(p.old.rows), target: p.target })
          : t("move_merge", { old: n(p.old.rows), new: n(p.new.rows), target: p.target })}</p>
        ${p.adjustment || p.continuity ? html`<p class="small">${t("move_adjust", { adj: n(p.adjustment || p.continuity?.sum || 0), unit })}</p>` : nothing}
        ${p.energy ? html`<p class="small warn-text">${t("move_energy", { old: p.statistic_id })}</p>` : nothing}
        <p class="muted small">${t("move_undo_note")}</p>`;
    }

    async _moveStatistic(statisticId, target, shown) {
      const t = this.t;
      this._working = "move_statistic";
      try {
        // what the preview showed: the backend refuses when the move would now do something else
        const expect = shown ? { mode: shown.mode, adjustment: shown.adjustment || 0 } : undefined;
        const res = await this._ws("move_statistic", { statistic_id: statisticId, target, expect });
        if (res.blocked) {
          const own = `move_blocked_${res.blocked}`;
          const key = t(own) !== own ? own : `blocked_${res.blocked}`;
          const vars = { need: bytes(Number(res.detail) || 0, this.lang), detail: res.detail || "" };
          this._showToast(t(key, vars) !== key ? t(key, vars) : t("move_blocked", { reason: res.blocked }));
        } else {
          this._showToast(`${t("move_done", { target })}${res.undo ? ` ${t("undo_saved")}` : ""}`);
        }
        await Promise.all([this._loadHealth(true), this._loadOverview()]);
      } catch (err) {
        this._showToast(this._errorText(err));
      } finally {
        this._working = null;
      }
    }

    _statIssueText(item) {
      const t = this.t;
      const data = item.data || {};
      const key = `stat_issue_${item.type}`;
      const text = t(key, { from: data.metadata_unit ?? "–", to: data.state_unit ?? "–" });
      return text === key ? item.type : text;
    }

    /** Checks with a problem first; the others behind one line that opens them. */
    _sortedChecks(kind, checks) {
      const hidden = checks.filter((c) => c.hidden);
      const sorted = checks.filter((c) => !c.hidden).sort((a, b) => (STATUS_ORDER[a.status] ?? 3) - (STATUS_ORDER[b.status] ?? 3));
      // on the Backups page the plan comes next: with nothing wrong only what is
      // left to do stays open, not a screen full of green ticks
      const left = kind === "backups" && !sorted.some((c) => NEEDS_LOOK.has(c.status));
      const shown = (c) => NEEDS_LOOK.has(c.status) || c.status === "info";
      const look = sorted.filter(shown);
      const rest = sorted.filter((c) => !shown(c));
      if ((!look.length && !left) || !rest.length)
        return html`${sorted.map((c) => this._checkRow(c, this._checkAction(c)))}${this._hiddenChecks(hidden)}`;
      const open = this._okOpen === kind;
      // a check nobody could answer is no check without findings
      const more = rest.every((c) => c.status === "ok") ? "checks_more" : "checks_more_unknown";
      return html`${look.map((c) => this._checkRow(c, this._checkAction(c)))}
        <button class="linklike small checks-more" aria-expanded=${open ? "true" : "false"}
          @click=${() => (this._okOpen = open ? null : kind)}>
          <span class="chev" aria-hidden="true">${open ? "▾" : "▸"}</span>${this.t(more, { n: rest.length })}</button>
        ${open ? rest.map((c) => this._checkRow(c, this._checkAction(c))) : nothing}
        ${this._hiddenChecks(hidden)}`;
    }

    /** Warnings the user hid: one line, which opens them with a way back. */
    _hiddenChecks(hidden) {
      if (!hidden.length) return nothing;
      const t = this.t;
      return html`<button class="linklike small checks-more checks-hidden" aria-expanded=${this._hiddenOpen ? "true" : "false"}
          @click=${() => (this._hiddenOpen = !this._hiddenOpen)}>
          <span class="chev" aria-hidden="true">${this._hiddenOpen ? "▾" : "▸"}</span>${t("checks_hidden", { n: hidden.length })}</button>
        ${this._hiddenOpen
          ? hidden.map((c) => this._checkRow(c, html`<button class="btn" aria-label=${t("action_for", { action: t("check_show"), what: t(`check_${c.key}`) })}
              @click=${() => this._hideCheck(c.key, false)}>${t("check_show")}</button>`))
          : nothing}`;
    }

    _confirmBackupNow() {
      const t = this.t;
      this._dialog = {
        title: t("backup_now"),
        body: html`<p>${t("backup_now_body")}</p>${this._dailyDeletes?.() === false ? nothing : html`<p>${t("backup_now_deletes")}</p>`}`,
        confirm: t("backup_now"),
        action: async () => {
          try {
            await this.hass.callService("backup", "create_automatic", {});
            this._showToast(t("backup_now_started"));
          } catch (err) {
            // Home Assistant's automatic backups have no location yet: its
            // English message would leave a beginner stuck; its settings help
            if (/backup agent/i.test(String(err?.message || ""))) {
              this._showToast(t("backup_now_no_location"));
              this._navigate("/config/backup/settings");
              return;
            }
            this._showToast(this._errorText(err));
          }
        },
      };
    }

    _healthCard(kind) {
      const t = this.t;
      const h = this._health?.[kind];
      if (!h) return html`<div class="card"><h2>${t(`health_${kind}`)}</h2><div class="center"><span class="spinner"></span></div></div>`;
      return html`<div class="card">
        <div class="row">
          <h2 style="margin:0">${t(`health_${kind}`)}</h2>
          <span class="tag ${h.status === "ok" ? "ok" : h.status === "error" ? "bad" : "warn"}">${t(`status_${h.status}`)}</span>
          <span class="spacer"></span>
          ${kind === "backups"
            ? html`<button class="btn" @click=${() => this._navigate("/config/backup/settings")}>${t("backup_settings")}</button>`
            : nothing}
          <button class="btn" ?disabled=${!!this._working} @click=${() => this._loadHealth(true)}>${t("check_again")}</button>
        </div>
        ${this._sortedChecks(kind, h.checks)}
      </div>`;
    }

    /** The database checks in the Database tab: folded unless something needs a look. */
    _renderDbHealth() {
      const t = this.t;
      const h = this._health?.database;
      if (!h) return nothing;
      const hint = this._rescueHint();
      return this._section(
        "health",
        {
          title: t("health_database"),
          badge: html`<span class="tag ${h.status === "ok" ? "ok" : h.status === "error" ? "bad" : "warn"}">${t(`status_${h.status}`)}</span>`,
          actions: html`<button class="btn" ?disabled=${!!this._working} @click=${() => this._loadHealth(true)}>${t("check_again")}</button>`,
          fold: true,
          open: h.status !== "ok" || hint !== nothing,
          // folded with one warning, it opens again when another check needs a look
          state: this._healthNotes().map((c) => `${c.key}=${c.status}`).sort().join(","),
        },
        () => html`${hint}${[...h.checks].sort((a, b) => (STATUS_ORDER[a.status] ?? 3) - (STATUS_ORDER[b.status] ?? 3)).map((c) => this._checkRow(c, this._checkAction(c)))}`
      );
    }

    async _ackWriters() {
      try {
        await this._ws("ack_writers");
        this._showToast(this.t("writers_acked"));
        await this._loadHealth(true);
      } catch (err) {
        this._showToast(this._errorText(err));
      }
    }

    _errorButton(check, path) {
      const t = this.t;
      return html`<button class="btn" aria-label=${t("action_for", { action: t("check_see_error"), what: t(`check_${check.key}`) })}
        @click=${() => this._navigate(path)}>${t("check_see_error")}</button>`;
    }

    _checkAction(check) {
      const t = this.t;
      if (check.key === "integrity")
        return html`${check.status === "error"
            ? html`<button class="btn" @click=${() => this._navigate("/config/repairs")}>${t("integrity_repairs")}</button>
              <button class="btn" @click=${() => this._navigate("/config/backup")}>${t("integrity_restore")}</button>`
            : nothing}
          <button class="btn" ?disabled=${!!this._working} @click=${this._checkIntegrity}>${t("integrity_run")}</button>`;
      if (check.key === "emergency_kit" || check.key === "restore_test") {
        const done = check.status === "ok";
        return html`<button class="btn" aria-label=${t("action_for", { action: t(done ? "attest_undo" : `attest_${check.key}`), what: t(`check_${check.key}`) })}
          @click=${() => this._attest(check.key, !done)}>${t(done ? "attest_undo" : `attest_${check.key}`)}</button>${check.status === "warning"
            ? html`<button class="linklike small hide-check" aria-label=${t("action_for", { action: t("check_hide"), what: t(`check_${check.key}`) })}
                @click=${() => this._hideCheck(check.key, true)}>${t("check_hide")}</button>`
            : nothing}`;
      }
      if (check.key === "writers" && check.status === "warning")
        return html`<button class="btn" ?disabled=${!!this._working} @click=${this._ackWriters}>${t("writers_ack")}</button>`;
      if (check.key === "statistics" && check.status === "warning")
        return html`<button class="btn" aria-label=${t("action_for", { action: t("open"), what: t(`check_${check.key}`) })}
          @click=${() => this._navigate("/developer-tools/statistics")}>${t("open")}</button>`;
      if (check.key === "purge" && check.status === "warning") {
        const cause = check.values?.cause;
        // on a damaged database or a full disk deleting does not work either
        if (cause === "damaged" || cause === "space") return nothing;
        return html`<button class="btn" ?disabled=${!!this._working} @click=${() => this._previewAndClean(["purge"])}>${t("obsolete_purge")}</button>
          ${cause ? nothing : html`<button class="btn" @click=${() => this._navigate("/config/logs")}>${t("purge_logs")}</button>`}`;
      }
      // more rows than before are not the reason then
      if (check.key === "growth" && check.values?.stuck) return nothing;
      if (check.key === "growth" && check.status === "warning")
        return html`<button class="btn" @click=${() => this._showWriters()}>${t("growth_causes")}</button>`;
      // the hint names a restart as the remedy
      if (check.key === "wal" && check.status === "warning")
        return html`<button class="btn" @click=${() => this._confirmRestart()}>${t("restart")}</button>`;
      if (!NEEDS_LOOK.has(check.status)) return nothing;
      // "Back up now" is the page's main action, at the top: a row leads to its own cause
      if (check.key === "newest") return nothing;
      if (check.key === "last_attempt") {
        // an app that uploads past Home Assistant shows the reason itself
        if (check.values?.tool && !check.values.failed) return nothing;
        return this._errorButton(check, "/config/logs");
      }
      if (check.key === "parts") return this._errorButton(check, "/config/logs?provider=supervisor");
      if (check.key === "small_counted")
        return html`<button class="btn" @click=${() => this._navigate(`/config/app/${check.values.slug}/config`)}>${t("app_open_settings")}</button>
          <button class="linklike small hide-check" aria-label=${t("action_for", { action: t("check_hide"), what: t("check_small_counted") })}
            @click=${() => this._hideCheck(check.key, true)}>${t("check_hide")}</button>`;
      if (check.key === "small")
        return html`<button class="btn" ?disabled=${!!this._working} @click=${() => this._runSmall()}>${t("small_run")}</button>`;
      // a database elsewhere: nothing to set here
      const place = check.values?.elsewhere ? null : BACKUP_PLACES[check.key];
      const fix = check.key === "cleaners"
        ? html`<button class="btn" ?disabled=${!!this._working} @click=${() => this._editThin()}>${t("plan_thin_open")}</button>`
        : this._setupAction?.(check);
      const go = fix ? fix : place ? html`<button class="btn" @click=${() => this._navigate(place[1])}>${t(place[0])}</button>` : nothing;
      const hide = HIDEABLE.has(check.key)
        ? html`<button class="linklike small hide-check" aria-label=${t("action_for", { action: t("check_hide"), what: t(`check_${check.key}`) })}
            @click=${() => this._hideCheck(check.key, true)}>${t("check_hide")}</button>`
        : nothing;
      return html`${go}${hide}`;
    }
  };
