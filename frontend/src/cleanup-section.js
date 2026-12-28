// The Cleanup page: what can go, grouped by whether it comes back, with
// checkboxes, a running sum, before and after, and what is backed up first.
import { html, nothing } from "lit";
import { bytes, number, percent } from "./format.js";

// overview recommendations that open a part of the panel, prepared
export const REC_JUMPS = {
  retention: { key: "inbox" },
  top_entities: { key: "entities", opts: { view: "top", orphans: false } },
  orphans: { key: "entities", opts: { view: "all", orphans: true } },
  unused_statistics: { key: "unused" },
  dead_entities: { key: "dead" },
  switched_off: { key: "switched_off" },
  system_log_events: { key: "events" },
  system_log_rows: { key: "events" },
  // statistics of deleted entities: the statistics check lists them, each with "move to its successor"
  statistics: { key: "health" },
};

// steps not ticked until the person ticks them: deleting may lose what moving would keep
const OFF_BY_DEFAULT = new Set(["statistics"]);

// targets whose rows the targeted backup exports, so the activity can bring them back
const COMES_BACK = new Set(["orphans", "statistics", "unused_statistics", "events", "dead", "statistics_age"]);
const FOR_GOOD = new Set(["files", "backups", "docker"]);
// rows of the database no history hangs on: nothing to bring back
const LEFTOVER = new Set(["unused_attributes"]);
// how long an undo file is kept (undo.KEEP_DAYS)
const UNDO_DAYS = 14;

// the steps of a cleanup run, in the order the backend runs them, with the busy keys of each
const RUN_STEPS = [
  { key: "outside", targets: ["files", "backups", "docker"], busy: ["files", "backups", "docker"] },
  { key: "safety", targets: [...COMES_BACK, ...LEFTOVER, "purge"], busy: ["safety_", "undo_export"] },
  { key: "delete", targets: [...COMES_BACK, ...LEFTOVER, "purge"], busy: ["orphans", "statistics", "purge", "unused_statistics", "dead", "events", "statistics_age", "unused_attributes"] },
  { key: "repack", targets: ["repack"], busy: ["repack"] },
];
const stepOf = (busy) => {
  const key = String(busy || "").split(":")[0];
  return RUN_STEPS.findIndex((s) => s.busy.some((b) => (b.endsWith("_") ? key.startsWith(b) : key === b)));
};

export const CleanupSection = (Base) =>
  class extends Base {
    /** A cleanup starts: its steps are shown while it runs. */
    _runStart(targets) {
      this._run = { targets, reached: -1, state: "running" };
    }

    /** The busy step the backend reports moved on: earlier steps are done. */
    _runSeen(busy) {
      if (!this._run || this._run.state !== "running") return;
      const i = stepOf(busy);
      if (i > this._run.reached) this._run = { ...this._run, reached: i };
    }

    /** A cleanup that runs without this page having started it (loaded again, another window). */
    _runAdopt(ov) {
      const now = ov?.cleaning;
      if (now && !this._run && !this._working) this._run = { targets: now.targets, since: now.since, reached: -1, state: "running", adopted: true };
      if (now || !this._run?.adopted || this._run.state !== "running") return;
      // over: the activity says how it went
      const entry = (ov?.history || []).find((h) => h.time >= this._run.since && (h.action === "cleanup" || h.details?.interrupted_action === "cleanup"));
      const d = entry?.details || {};
      if (!entry || entry.action !== "cleanup") this._runEnd(null, this.t(entry ? "run_interrupted" : "run_no_entry"), entry ? undefined : "no_entry");
      else if (d.failed) this._run = { ...this._run, state: "failed", details: d };
      else this._runEnd({ ...d, freed: entry.freed_bytes, blocked: d.blocked ? { reason: d.blocked } : null });
    }

    _runEnd(result, error, code, details) {
      if (!this._run) return;
      if (error) this._run = { ...this._run, state: "failed", error, code, details };
      else if (result?.blocked) this._run = { ...this._run, state: "blocked", result };
      else this._run = { ...this._run, state: "done", result };
    }

    _renderRun() {
      const run = this._run;
      if (!run) return nothing;
      const t = this.t;
      const steps = RUN_STEPS.filter((s) => s.targets.some((x) => run.targets.includes(x)));
      const busy = this._overview?.data?.busy;
      const now = run.state === "running" ? stepOf(busy) : -1;
      const at = Math.max(now, run.reached);
      // files and backups go before the database's safety step, also when it stops
      const outsideDone = (s) => s.key === "outside" && ["files", "backups", "docker"].some((x) => run.result?.results?.[x] != null);
      // a safety step stopped before the panel saw a step (a quick stop): the
      // first step not done; the backend deleted nothing from the database then
      const firstOpen = steps.find((s) => !outsideDone(s));
      const refused = run.code === "busy" || run.code === "not_loaded";
      const refusedTitle = run.state === "failed" && refused;
      const stopAt = at >= 0 ? at : firstOpen ? RUN_STEPS.indexOf(firstOpen) : -1;
      const state = (s) => {
        const i = RUN_STEPS.indexOf(s);
        if (run.state === "done") return cut && s.key === "delete" ? "stopped" : "done";
        if (run.state === "running") return i < at ? "done" : i === at ? "now" : "wait";
        if (outsideDone(s)) return "done";
        // refused before it began (another change runs, a reload): nothing ran
        if (run.state === "failed" && refused) return "not";
        // failed (or the answer lost): where it got to is not known here, the
        // activity says it; no step is claimed as not run
        if (run.state === "failed") return i < at ? "done" : "unknown";
        // blocked: what ran before is done, the step it stopped in did not finish
        return i < stopAt ? "done" : i === stopAt ? "stopped" : "not";
      };
      const r = run.result;
      // "done" with a step that stopped (too little space on the emergency path): not all done
      const cut = run.state === "done" && (r?.errors || []).some((e) => String(e).startsWith("stopped"));
      // nothing saved first (the emergency path, "continue without a backup", the options off)
      const unsaved = run.state !== "running" && r && !r.undo && !r.backup;
      const title = run.state === "running"
        ? t("run_title")
        : cut
        ? t("run_cut", { bytes: bytes(r?.freed || 0, this.lang) })
        : run.state === "done"
        ? (r?.freed > 0 ? t("done_freed", { bytes: bytes(r.freed, this.lang) }) : t("done"))
        : run.state === "blocked"
        ? t("run_blocked")
        : run.code === "no_entry"
        ? t("run_ended")
        : refusedTitle
        ? t("run_not_started")
        : run.code === "lost_ran" && run.details?.blocked
        ? t("run_blocked")
        : run.code === "lost_ran" && !run.details?.failed
        ? t("run_lost_ran")
        : t("run_failed");
      return html`<section class="card run ${cut ? "blocked" : run.state}" aria-labelledby="run-title">
        <div class="row">
          ${run.state === "running" ? html`<span class="spinner"></span>` : nothing}
          <h2 id="run-title" tabindex="-1" style="margin:0">${title}</h2>
          <span class="spacer"></span>
          ${run.state === "running"
            ? nothing
            : html`${refusedTitle || run.code === "no_entry" ? nothing : html`<button class="btn" @click=${() => this._setTab("activity")}>${t("run_activity")}</button>`}
                <button class="btn" @click=${() => (this._run = undefined)}>${t("run_close")}</button>`}
        </div>
        <div role="status">
        <ol class="run-steps">
          ${steps.map((s) => {
            const st = state(s);
            return html`<li class=${st}><span class="mark" aria-hidden="true">${st === "done" ? "✓" : st === "now" ? "●" : st === "stopped" ? "✕" : st === "unknown" ? "?" : "○"}</span>
              <span>${t(s.key === "safety" && unsaved ? "run_step_checks" : `run_step_${s.key}`)}${st === "now" && busy ? html` <span class="muted small">· ${this._busyText(busy)}</span>` : nothing}<span class="sr-only"> (${st === "unknown" && run.code === "no_entry" ? t("value_unavailable") : t(`run_state_${st}`)})</span></span></li>`;
          })}
        </ol>
        </div>
        ${run.state === "running" ? html`<p class="muted small" style="margin:0">${t("run_leave")}</p>` : nothing}
        ${run.state === "failed" && run.error ? html`<p class="small warn-text" style="margin:0">${run.error}</p>` : nothing}
        ${run.state === "done" && r?.errors?.length
          ? html`<p class="small warn-text" style="margin:0">${r.errors.map((e) => this._cleanErrorText(e)).join(" ")}</p>`
          : nothing}
      </section>`;
    }

    /** Title and description of a recommendation. */
    _recText(r) {
      const t = this.t;
      const vars = {
        count: r.count != null ? number(r.count, this.lang) : "",
        share: r.share ? percent(r.share, this.lang) : "",
        sources: (r.sources || []).map((s) => (s === "default" ? t("debug_default") : this._integrationName(s))).join(", "),
      };
      // with "only delete if stored elsewhere" off, some may be the only copy
      const key = r.id === "backups" && this._overview?.options?.require_offsite === false ? "rec_backups_any_desc" : `rec_${r.id}_desc`;
      return { title: t(`rec_${r.id}`, vars), desc: t(key, vars) };
    }

    /** Whether the database's last integrity check found errors: then nothing goes from it, and no backup. */
    _dbDamaged() {
      return this._overview?.data?.database?.integrity?.result === "corrupt";
    }

    /** The warning about a damaged database, with the way to its repair. */
    _renderDamaged() {
      if (!this._dbDamaged()) return nothing;
      const t = this.t;
      return html`<div class="banner error" role="alert"><div class="txt"><b>${t("cl_damaged_title")}</b> ${t("cl_damaged")}</div>
        <button class="btn" @click=${() => this._goTo("health")}>${t("cl_damaged_go")}</button></div>`;
    }

    /** Why a step cannot be chosen now, or null. */
    _cleanLock(r) {
      // without space for the backup first only the database steps wait:
      // files, caches and backups need no backup and free space at once
      if (this._emergency?.active && r.targets.some((x) => !FOR_GOOD.has(x))) return "emergency";
      if (this._dbDamaged() && r.targets.some((x) => COMES_BACK.has(x) || LEFTOVER.has(x) || x === "backups" || x === "repack")) return "damaged";
      return null;
    }

    _cleanGroups() {
      const recs = this._overview.recommendations || [];
      const clean = recs.filter((r) => r.action === "clean" && r.targets?.length);
      return {
        back: clean.filter((r) => r.targets.every((x) => COMES_BACK.has(x))),
        good: clean.filter((r) => r.targets.some((x) => FOR_GOOD.has(x))),
        left: clean.filter((r) => r.targets.every((x) => LEFTOVER.has(x))),
        repack: clean.filter((r) => r.targets.includes("repack")),
        decide: recs.filter((r) => r.action !== "clean"),
      };
    }

    /** The chosen steps: all that can go, except those the person unticked. */
    _cleanChosen() {
      const { back, left, good, repack } = this._cleanGroups();
      const off = this._cleanOff || new Set();
      const on = this._cleanOn || new Set();
      return [...back, ...left, ...good, ...repack].filter(
        (r) => !this._cleanLock(r) && !off.has(r.id) && (!OFF_BY_DEFAULT.has(r.id) || on.has(r.id))
      );
    }

    _toggleClean(r, checked) {
      const off = new Set(this._cleanOff || []);
      const on = new Set(this._cleanOn || []);
      if (checked) {
        off.delete(r.id);
        on.add(r.id);
      } else {
        off.add(r.id);
        on.delete(r.id);
      }
      this._cleanOff = off;
      this._cleanOn = on;
    }

    _renderCleanup() {
      const t = this.t;
      const { data } = this._overview;
      const ent = this._entities;
      const { back, left, good, repack, decide } = this._cleanGroups();
      const nothingToDo = !back.length && !left.length && !good.length && !repack.length;
      const unknownParts = data.reclaimable.unknown || [];
      return html`
        <h1 class="page-title">${t("tab_cleanup")}</h1>
        ${this._renderDamaged()}
        ${this._emergency?.active
          ? html`<div class="banner error" role="alert"><div class="txt"><b>${t("cl_emergency_title")}</b> ${t("cl_emergency")}</div>
              <button class="btn" @click=${() => this._setTab("overview")}>${t("cl_emergency_go")}</button></div>`
          : nothing}
        ${this._renderPostDisable()}
        <div class="cl-layout">
          <div class="cl-main">
            ${nothingToDo
              ? html`<div class="card"><p class="muted" style="margin:0">${t(unknownParts.length ? "reclaim_pending" : "reclaim_none")}</p></div>`
              : nothing}
            ${back.length ? this._renderCleanGroup("back", back) : nothing}
            ${left.length ? this._renderCleanGroup("left", left) : nothing}
            ${good.length ? this._renderCleanGroup("good", good) : nothing}
            ${repack.length ? this._renderCleanGroup("repack", repack) : nothing}
            ${decide.length
              ? html`<section class="card cl-group" aria-labelledby="cl-decide">
                  <h2 id="cl-decide">${t("cl_decide_title")}</h2>
                  <p class="muted small">${t("cl_decide_hint")}</p>
                  ${decide.map((r) => this._renderRec(r))}
                </section>`
              : nothing}
          </div>
          ${nothingToDo ? nothing : this._renderCleanSummary(data)}
        </div>
        ${nothingToDo || !this.narrow ? nothing : this._renderCleanBar()}
        <h2 class="cl-more">${t("cl_more_title")}</h2>
        ${data.usage_unknown
          ? html`<div class="banner info"><ha-icon icon="mdi:eye-off-outline"></ha-icon><div class="txt">${t("cl_usage_unknown")}</div></div>`
          : nothing}
        ${this._renderUnseen()}
        ${this._renderDead()} ${this._renderSwitchedOff()} ${this._renderUnused()} ${this._renderEvents(ent)}
        ${this._renderFiles()}
      `;
    }

    _renderCleanGroup(kind, recs) {
      const t = this.t;
      const chosen = new Set(this._cleanChosen().map((r) => r.id));
      const targeted = !!this._overview.options.targeted_backup;
      const title = kind === "back" ? t(targeted ? "cl_back_title" : "cl_db_title", { days: UNDO_DAYS }) : t(`cl_${kind}_title`);
      const hint = kind === "back" ? t(targeted ? "cl_back_hint" : "cl_db_hint") : t(`cl_${kind}_hint`);
      return html`<section class="card cl-group ${kind}" aria-labelledby="cl-${kind}">
        <h2 id="cl-${kind}">${title}</h2>
        <p class="muted small">${hint}</p>
        <ul>${recs.map((r) => {
          const { title: name, desc } = this._recText(r);
          const lock = this._cleanLock(r);
          const jump = REC_JUMPS[r.id];
          const id = `cl-${r.id}`;
          return html`<li class="rec cl-item ${lock ? "locked" : ""}">
            <input type="checkbox" id=${id} .checked=${chosen.has(r.id)} ?disabled=${!!lock || !!this._working}
              @change=${(e) => this._toggleClean(r, e.target.checked)}>
            <label for=${id}><span class="t">${name}</span><span class="muted small">${desc}</span>
              ${lock ? html`<span class="small lock">${t(`cl_lock_${lock}`)}</span>` : nothing}</label>
            <div class="act row">
              ${r.bytes ? html`<span class="amount">${bytes(r.bytes, this.lang)}</span>` : nothing}
              ${jump ? html`<button class="btn" aria-label=${t("action_for", { action: t("rec_show_list"), what: name })} @click=${() => this._goTo(jump.key, jump.opts)}>${t("rec_show_list")}</button>` : nothing}
            </div>
          </li>`;
        })}</ul>
      </section>`;
    }

    /** On a phone the sum and the button stay in reach while the list scrolls. */
    _renderCleanBar() {
      const t = this.t;
      const chosen = this._cleanChosen();
      const total = chosen.reduce((a, r) => a + (r.bytes || 0), 0);
      const targets = [...new Set(chosen.flatMap((r) => r.targets))];
      return html`<div class="cl-bar-fixed" role="region" aria-label=${t("cl_sum_title")}>
        <div class="txt">${t("cl_sum_title")}: <b>${bytes(total, this.lang)}</b></div>
        <button class="btn primary wrap" ?disabled=${!targets.length || !!this._working}
          @click=${() => this._previewAndClean(targets)}>${t("cl_go")}</button>
      </div>`;
    }

    _renderCleanSummary(data) {
      const t = this.t;
      const chosen = this._cleanChosen();
      const sum = (pred) => chosen.filter(pred).reduce((a, r) => a + (r.bytes || 0), 0);
      const good = sum((r) => r.targets.some((x) => FOR_GOOD.has(x)));
      const back = sum((r) => r.targets.every((x) => COMES_BACK.has(x)));
      const left = sum((r) => r.targets.every((x) => LEFTOVER.has(x)));
      const repack = sum((r) => r.targets.includes("repack"));
      const total = good + back + left + repack;
      // what reaches the disk now: files and backups, and the database's share once the file is made smaller
      const withRepack = chosen.some((r) => r.targets.includes("repack"));
      const free = data.disk.free;
      const after = free + good + repack + (withRepack ? back + left : 0);
      const disk = { total: Math.max(data.disk.total || 1, after) };
      const o = this._overview.options;
      const targeted = !!o.targeted_backup;
      const backups = this._health?.backups?.status;
      const safety = !back
        ? null
        : targeted
        ? t("cl_safety_targeted", { days: UNDO_DAYS })
        : o.backup_before_delete
        ? t("cl_safety_full")
        : t("cl_safety_none");
      const targets = [...new Set(chosen.flatMap((r) => r.targets))];
      return html`<aside class="card cl-summary" aria-labelledby="cl-sum">
        <h2 id="cl-sum">${t("cl_sum_title")}</h2>
        <dl>
          <div><dt>${t("cl_sum_good")}</dt><dd>${bytes(good, this.lang)}</dd></div>
          <div><dt>${t(targeted ? "cl_sum_back" : "cl_sum_db")}</dt><dd>${bytes(back, this.lang)}</dd></div>
          ${left ? html`<div><dt>${t("cl_sum_left")}</dt><dd>${bytes(left, this.lang)}</dd></div>` : nothing}
          ${repack ? html`<div><dt>${t("cl_sum_repack")}</dt><dd>${bytes(repack, this.lang)}</dd></div>` : nothing}
          <div class="total" aria-live="polite"><dt>${t("cl_sum_total", { n: chosen.length })}</dt><dd>${bytes(total, this.lang)}</dd></div>
        </dl>
        <div class="cl-disk" role="img" aria-label=${t("cl_bars_label", { before: bytes(free, this.lang), after: bytes(after, this.lang) })}>
          <div class="cl-diskbar" aria-hidden="true">
            <div class="used" style="width:${Math.max(((disk.total - after) / disk.total) * 100, 0)}%"></div>
            ${after > free ? html`<div class="gain" style="width:${Math.max(((after - free) / disk.total) * 100, 1.5)}%"></div>` : nothing}
            <div class="free" style="width:${(free / disk.total) * 100}%"></div>
          </div>
          <div class="cl-disk-legend small" aria-hidden="true">
            <span><i class="key used"></i>${t("cl_used")}</span>
            <span><i class="key gain"></i>${t("cl_gain", { bytes: bytes(after - free, this.lang) })}</span>
            <span><i class="key free"></i>${t("cl_free_now", { before: bytes(free, this.lang), after: bytes(after, this.lang) })}</span>
          </div>
        </div>
        ${(back || left) && !withRepack ? html`<p class="muted small">${t("cl_after_note")}</p>` : nothing}
        ${safety || backups === "warning" || backups === "error"
          ? html`<div class="cl-safety ${(safety && !targeted && !o.backup_before_delete) || backups === "warning" || backups === "error" ? "warn" : ""}">
              ${safety ? html`<div>${safety}</div>` : nothing}
              ${backups === "warning" || backups === "error"
                ? html`<button class="linklike small" @click=${() => this._setTab("backups")}>${t("cl_backups_look")} <span aria-hidden="true">›</span></button>`
                : nothing}
            </div>`
          : nothing}
        <button class="btn primary wrap" ?disabled=${!targets.length || !!this._working}
          @click=${() => this._previewAndClean(targets)}>${t("cl_go")}</button>
        <p class="muted small" style="margin:0">${t("cl_go_hint")}</p>
      </aside>`;
    }
  };
