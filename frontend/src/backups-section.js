// The Backups page, one question after the other: do they protect, what is the
// plan (backup-plan.js), which ones are there, and the room they take here.
import { html, svg, nothing } from "lit";
import { live } from "lit/directives/live.js";
import { bytes, number, dateTime } from "./format.js";

const SHOWN = 8; // backups listed before "show all"
const HELD = ["only_local", "db_damaged", "before_damage", "before_change"]; // reasons a copy is held against the schedule

// checks only the person can settle
const ONLY_YOU = new Set(["emergency_kit", "restore_test"]);

/** @param {typeof import("./panel.js").PanelBase} Base */
export const BackupsSection = (Base) =>
  class extends Base {
    _renderBackups() {
      const t = this.t;
      const summary = this._overview.data.backups;
      if (!summary.available) {
        return html`<h1 class="page-title">${t("tab_backups")}</h1>
          <div class="card"><p class="muted" style="margin:0">${t("bk_unavailable")}</p></div>`;
      }
      return html`
        <h1 class="page-title">${t("tab_backups")}</h1>
        ${this._renderProtection()}
        ${this._renderPlan(summary)}
        ${this._renderBackupTimeline()}
        ${this._renderBackupList()}
        ${this._renderBackupSpace(summary)}`;
    }

    /**
     * The rotation plan on a time axis: what stays (by daily, weekly, monthly) and
     * what goes. Filled = also kept off this device, hollow = only here. The axis
     * is a square root of the age, so last week's dailies do not pile up.
     */
    _renderBackupTimeline() {
      const t = this.t;
      const plan = (this._backups?.plan || []).filter((b) => b.date);
      if (plan.length < 2) return nothing;
      const now = Date.now();
      const ages = plan.map((b) => Math.max(now - Date.parse(b.date), 0) / 86400000);
      const span = Math.max(7, ...ages);
      // a wider box on a wide screen keeps the labels at their size instead of scaling them up
      const W = this.narrow ? 320 : 960;
      const L = this.narrow ? 84 : 110;
      const R = 16;
      const x = (age) => W - R - Math.sqrt(age / span) * (W - L - R);
      const lanes = { keep: 34, go: 84 };
      // with the rotation off nothing goes: the lane shows what it would do
      const off = !this._overview?.data?.backups?.rotation_enabled;
      const goKey = off ? "bk_reason_rotated_off" : "bk_reason_rotated";
      const maxSize = Math.max(...plan.map((b) => b.local_size || 0), 1);
      const color = (b) => {
        if (b.action === "delete_local") return "var(--error-color, #db4437)";
        if (b.reason === "small") return "var(--sm-c7)";
        if (b.reason === "kept") return "var(--sm-c2)";
        if (b.reason === "weekly") return "var(--sm-c3)";
        if (b.reason === "monthly") return "var(--sm-c5)";
        if (HELD.includes(b.reason)) return "var(--warning-color, #ffa600)";
        return "var(--sm-c1)";
      };
      // a label only where it has room: on the square-root axis the first weeks lie close together
      const room = this.narrow ? 56 : 64;
      // the first one ends at the edge, the others stand in the middle of their line
      const wide = (tick, i) => tick[1].length * 6 * (i ? 0.5 : 1);
      const ticks = [];
      for (const tick of [[0, t("bk_tl_now")], [7, t("bk_tl_week")], [30, t("bk_tl_month")], [91, t("bk_tl_quarter")], [182, t("bk_tl_half")], [365, t("bk_tl_year")]]) {
        if (tick[0] > span) break;
        const last = ticks.length - 1;
        if (last < 0 || x(ticks[last][0]) - x(tick[0]) >= Math.max(room, wide(ticks[last], last) + wide(tick, 1) + 6)) ticks.push(tick);
      }
      const goes = plan.filter((b) => b.action === "delete_local").length;
      const label = t(off ? "bk_tl_label_off" : "bk_tl_label", { n: plan.length, keep: plan.length - goes, go: goes });
      const radius = (b) => 4 + 5 * Math.sqrt((b.local_size || 0) / maxSize);
      const laneOf = (b) => (b.action === "delete_local" ? lanes.go : lanes.keep);
      const nearest = (ev) => {
        const at = new DOMPoint(ev.clientX, ev.clientY).matrixTransform(ev.currentTarget.ownerSVGElement.getScreenCTM().inverse());
        const away = plan.map((b, i) => Math.hypot(x(ages[i]) - at.x, laneOf(b) - at.y));
        this._showBackupRow(plan[away.indexOf(Math.min(...away))].backup_id);
      };
      return html`<section class="card bk-timeline" aria-labelledby="bk-tl">
        <h2 id="bk-tl">${t("bk_tl_title")}</h2>
        <svg viewBox="0 0 ${W} 132" role="group" aria-label=${label}>
          <text class="lane" x="0" y=${lanes.keep + 4}>${t("bk_tl_keep")}</text>
          <text class="lane" x="0" y=${lanes.go + 4}>${t(off ? "bk_tl_lane_off" : "bk_tl_go")}</text>
          <line class="axis" x1=${L} x2=${W - R} y1="108" y2="108"></line>
          ${ticks.map(([d, name], i) => svg`<line class="tick" x1=${x(d)} x2=${x(d)} y1="16" y2="112"></line>
            <text class="ax" x=${x(d)} y="128" text-anchor=${i === 0 ? "end" : "middle"}>${name}</text>`)}
          ${/* a larger area to hit under every dot; where areas and dots overlap, the nearest one counts */ ""}
          ${plan.map((b, i) => svg`<circle class="dot-area" cx=${x(ages[i])} cy=${laneOf(b)} r="13" aria-hidden="true" @click=${nearest}></circle>`)}
          ${plan.map((b, i) => {
            const r = radius(b);
            const offsite = (b.remote_agents || []).length > 0;
            const c = color(b);
            const y = laneOf(b);
            const text = `${b.name} · ${b.action === "delete_local" ? t(goKey) : t(`bk_reason_${b.reason}`)} · ${offsite ? t("bk_tl_offsite") : t("bk_tl_local_only")}`;
            const open = () => this._showBackupRow(b.backup_id);
            return svg`<circle class="dot" cx=${x(ages[i])} cy=${y} r=${r} fill=${offsite ? c : "var(--card-background-color, #fff)"}
              stroke=${c} stroke-width="2" tabindex="0" role="button" aria-label=${text} @click=${(ev) => (ev.detail ? nearest(ev) : open())}
              @keydown=${(ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); open(); } }}><title>${text}</title></circle>`;
          })}
          ${/* copies only here once more on top: their ring stays visible where dots overlap */ ""}
          ${plan.map((b, i) => ((b.remote_agents || []).length ? nothing : svg`<circle class="dot-top" cx=${x(ages[i])} cy=${laneOf(b)} r=${radius(b)}
            fill="var(--card-background-color, #fff)" stroke=${color(b)} stroke-width="2" aria-hidden="true" pointer-events="none"></circle>`))}
        </svg>
        <ul class="bk-legend small">
          <li><span class="key" style="background:var(--sm-c1)"></span>${t("bk_tl_leg_daily")}</li>
          <li><span class="key" style="background:var(--sm-c3)"></span>${t("bk_tl_leg_weekly")}</li>
          <li><span class="key" style="background:var(--sm-c5)"></span>${t("bk_tl_leg_monthly")}</li>
          ${plan.some((b) => b.reason === "small") ? html`<li><span class="key" style="background:var(--sm-c7)"></span>${t("plan_leg_small")}</li>` : nothing}
          ${plan.some((b) => b.reason === "kept") ? html`<li><span class="key" style="background:var(--sm-c2)"></span>${t("bk_tl_leg_kept")}</li>` : nothing}
          <li><span class="key" style="background:var(--warning-color, #ffa600)"></span>${t("bk_tl_leg_held")}</li>
          <li><span class="key" style="background:var(--error-color, #db4437)"></span>${t(off ? "bk_tl_go_off" : "bk_tl_go")}</li>
          <li><span class="key filled"></span>${t("bk_tl_leg_filled")}</li>
          <li><span class="key hollow"></span>${t("bk_tl_leg_hollow")}</li>
        </ul>
      </section>`;
    }

    async _showBackupRow(id) {
      this._bkPick = id;
      if (!this._foldOpen("backups:all", false)) this._setFold("backups:all", true);
      await this.updateComplete;
      this.renderRoot.getElementById?.(`bk-${id}`)?.scrollIntoView({ block: "center", behavior: "smooth" });
    }

    /** The newest backup is one Home Assistant does not list. */
    _backupsUnseen() {
      return (this._health?.backups?.checks || []).some((c) => c.key === "newest" && c.status === "info");
    }

    _renderProtection() {
      const t = this.t;
      const h = this._health?.backups;
      const status = h?.status || "unknown";
      const notes = (h?.checks || []).filter((c) => !c.hidden && (c.status === "warning" || c.status === "error")).length;
      const hidden = (h?.checks || []).filter((c) => c.hidden).length;
      // the two checks only the user can do (emergency kit, restore test) are not "passed" while open
      const open = (h?.checks || []).filter((c) => c.status === "info" && ONLY_YOU.has(c.key)).length;
      // made by a tool past Home Assistant: what is in it cannot be seen
      const unseen = status === "ok" && this._backupsUnseen();
      // nothing open because the user hid it: that is no protection
      const quiet = status === "ok" && hidden > 0;
      return html`<section class="card bk-protect ${quiet || unseen ? "quiet" : status}" aria-labelledby="bk-verdict">
        <div class="bk-head">
          <span class="bk-dot" aria-hidden="true"></span>
          <div class="txt">
            <h2 id="bk-verdict">${t(`bk_verdict_${quiet ? "quiet" : unseen ? "unseen" : status}`)}</h2>
            <div class="small">${h ? (notes ? t("bk_verdict_notes", { n: notes }) : quiet ? t("bk_verdict_hidden", { n: hidden }) : unseen ? t("bk_verdict_unseen_text") : open ? t("bk_verdict_clean_open", { n: open }) : t("bk_verdict_clean")) : t("bk_verdict_wait")}</div>
          </div>
          <div class="row">
            <button class="btn" @click=${() => this._navigate("/config/backup/settings")}>${t("backup_settings")}</button>
            <button class="btn" ?disabled=${!!this._working} @click=${() => this._loadHealth(true)}>${t("check_again")}</button>
            <button class="btn primary" @click=${() => this._confirmBackupNow()}>${t("backup_now")}</button>
          </div>
        </div>
        ${h ? html`<div class="bk-checks">${this._sortedChecks("backups", h.checks)}</div>` : html`<div class="center"><span class="spinner"></span></div>`}
      </section>`;
    }

    _renderBackupSpace(summary) {
      const t = this.t;
      return html`<section class="card bk-space" aria-labelledby="bk-space">
        <h2 id="bk-space">${t("bk_space_title")}</h2>
        <div class="kpis">
          <div class="kpi"><div class="v">${bytes(summary.local_total, this.lang)}</div><div class="l">${t("bk_kpi_local")}</div></div>
          <div class="kpi"><div class="v">${number(summary.local_count, this.lang)}</div><div class="l">${t("bk_kpi_count")}</div></div>
          <div class="kpi"><div class="v">${bytes(summary.deletable_bytes, this.lang)}</div><div class="l">${t("bk_kpi_deletable")}</div></div>
        </div>
        <p class="muted small">${t(
          summary.only_local_count
            ? (!this._overview?.options?.backup_rotation
              ? "bk_space_only_local_off"
              : this._overview?.options?.require_offsite === false ? "bk_space_only_local_any" : "bk_space_only_local")
            : "bk_space_text",
          { n: summary.only_local_count }
        )}</p>
        ${summary.deletable_count
          ? this._overview?.options?.backup_rotation
            ? html`<button class="btn" ?disabled=${!!this._working || this._dbDamaged()} title=${this._dbDamaged() ? t("bk_thin_held") : nothing}
                @click=${() => this._previewAndClean(["backups"])}>${t("bk_apply")}</button>`
            // the cleanup leaves the backups alone while the thinning is off: its dialog shows what would go
            : html`<button class="btn" @click=${() => this._editThin()}>${t("plan_thin_open")}</button>`
          : nothing}
      </section>`;
    }

    /** The last time the nightly run thinned the backups out, from the history. */
    _lastThinning() {
      const history = this._overview?.history || [];
      return history.find((h) => h.action === "cleanup" && h.details?.automatic && (h.details.targets || []).includes("backups") && !h.details.deleted?.backups_skipped);
    }

    /** An automatic one, or one before an app update, goes by Home Assistant's own number: keeping it here would promise too much. */
    _deletedByHa(b) {
      if (b.app_update) return true;
      if (!b.automatic) return false;
      const s = this._retention;
      if (!s) return true; // not known: rather no promise
      return [...b.local_agents, ...b.remote_agents].some((id) => {
        const rule = s.own[id] || s.retention;
        return !!(rule?.copies || rule?.days);
      });
    }

    async _keepBackup(b, keep) {
      this._keeping = { id: b.backup_id, keep }; // the box shows the click while it is saved
      this._state.begin("keep");
      try {
        this._backups = await this._ws("keep_backup", { backup_id: b.backup_id, keep });
        this._bkChanged = b.backup_id;
        await this._loadOverview();
        this._showToast(this.t(keep ? "bk_keep_toast" : "bk_unkeep_toast", { what: b.name }));
      } catch (err) {
        this._showToast(this._errorText(err));
      } finally {
        this._keeping = null;
        this._state.end();
      }
      // its box was disabled meanwhile, or a dialog was open over it
      await this.updateComplete;
      const box = this.renderRoot.getElementById?.(`bk-${b.backup_id}`)?.querySelector(".keep-backup");
      if (!this._dialog && !this.renderRoot.activeElement) box?.focus({ preventScroll: true });
    }

    /** Asks only when letting it go means that it is deleted. */
    _askUnkeep(b) {
      const small = b.small && this._small?.on;
      if (!b.goes_unkept || !(small || this._overview?.data?.backups?.rotation_enabled)) return this._keepBackup(b, false);
      const t = this.t;
      const names = (ids) => ids.map((a) => this._agentName(a)).join(", ");
      this._yes = false;
      this._state.ask({
        title: t("bk_unkeep_title"),
        body: () => html`<p class="muted copy-intro">${t(small ? "bk_unkeep_small" : "bk_unkeep_plan")} ${t("bk_unkeep_else")}</p>
          ${this._tiles({ gone: b.local_size, goneLabel: small ? undefined : "del_here",
            more: !small && b.remote_agents.length ? this._tile("undo", "mdi:cloud-check-outline", names(b.remote_agents), t("del_stays")) : nothing })}
          ${this._gonePart(t("copy_later_title"), html`
            ${this._line("mdi:backup-restore", b.name, bytes(b.local_size, this.lang))}
            <li class="muted small">${dateTime(b.date, this.lang)}</li>
            ${!small && !b.remote_agents.length ? this._warnLine(t("bk_unkeep_only")) : nothing}`)}`,
        confirm: t("hog_unkeep"),
        danger: true,
        disabled: true,
        wait: t("copy_yes_wait"),
        action: () => this._keepBackup(b, false),
      });
    }

    _renderBackupList() {
      const t = this.t;
      const every = this._backups?.plan;
      // a dozen small ones would push the full ones out of sight
      const small = (every || []).filter((b) => b.reason === "small");
      const withSmall = this._foldOpen("backups:small", false) || small.some((b) => b.backup_id === this._bkPick);
      const plan = every && !withSmall ? every.filter((b) => b.reason !== "small" || b.backup_id === this._bkChanged) : every;
      const rotation = !!this._overview?.data?.backups?.rotation_enabled;
      const counts = /** @type {import("./panel.js").Backups} */ (this._overview?.data?.backups || {});
      const elsewhere = Math.max(0, (counts.count || 0) - (counts.local_count || 0));
      const all = this._foldOpen("backups:all", false);
      // what the person keeps is never folded away, nor the row they just changed
      const shown = plan ? (all ? plan : plan.filter((b, i) => i < SHOWN || b.reason === "kept" || b.backup_id === this._bkChanged)) : [];
      const byHa = (every || []).filter((b) => this._deletedByHa(b));
      return html`<section class="card bk-list" aria-labelledby="bk-list">
        <h2 id="bk-list">${t("bk_list_title")}</h2>
        ${every?.length ? html`<p class="muted small bk-keep-hint">${t("bk_keep_hint")}${byHa.length ? html` ${t(byHa.every((b) => b.app_update) ? "bk_keep_hint_update" : "bk_keep_hint_ha")}
          <button class="linklike" @click=${() => this._navigate("/config/backup")}>${t("bk_keep_by_hand")}</button>` : nothing}</p>` : nothing}
        ${every && elsewhere ? html`<p class="muted small bk-elsewhere">${t("bk_elsewhere", { n: elsewhere })}</p>` : nothing}
        ${!plan
          ? html`<div class="center"><span class="spinner"></span></div>`
          : every.length === 0
          ? html`<p class="muted">${t("bk_none")}</p>`
          : html`<ul class=${shown.some((b) => b.reason === "kept" || !this._deletedByHa(b)) ? "acts" : ""}>${shown.map((b) => html`<li id=${`bk-${b.backup_id}`} class=${this._bkPick === b.backup_id ? "picked" : ""}>
                <div class="name"><div>${b.name}</div><div class="muted small">${dateTime(b.date, this.lang)}</div></div>
                <span class="num">${bytes(b.local_size, this.lang)}</span>
                <span class="where">${b.local_agents.map((a) => html`<span class="tag" title=${a}>${this._agentName(a)}</span>`)}${b.remote_agents.map((a) => html`<span class="tag ok" title=${a}>${this._agentName(a)}</span>`)}</span>
                <span class="plan">${b.action === "delete_local"
                  ? html`<span class=${rotation ? "tag bad" : "tag"}>${t(rotation ? "bk_reason_rotated" : "bk_reason_rotated_off")}</span>`
                  : b.reason === "kept" && this._deletedByHa(b)
                  ? html`<span class="tag warn">${t("bk_reason_kept_ha")}</span>`
                  : html`<span class=${HELD.includes(b.reason) ? "tag warn" : b.reason === "kept" ? "tag ok" : "tag"}>${t(`bk_reason_${b.reason}`)}</span>`}</span>
                <span class="act">${b.reason === "kept" || !this._deletedByHa(b)
                  ? html`<label class="check-line"><input type="checkbox" class="keep-backup" ?disabled=${!!this._working} aria-label=${t("action_for", { action: t("hog_keep"), what: b.name })}
                      .checked=${live(this._keeping?.id === b.backup_id ? this._keeping.keep : b.reason === "kept")}
                      @change=${(e) => (e.target.checked ? this._keepBackup(b, true) : this._askUnkeep(b))} /><span>${t("hog_keep")}</span></label>`
                  : nothing}</span>
              </li>`)}</ul>
              ${(all ? plan.length > SHOWN : plan.length > shown.length)
                ? html`<button class="linklike" @click=${() => this._setFold("backups:all", !all)}>${all ? t("exc_fewer") : t("exc_all", { n: plan.length })}</button>`
                : nothing}`}
        ${small.length
          ? html`<div><button class="linklike" @click=${() => { this._bkPick = null; this._setFold("backups:small", !withSmall); }}>${withSmall ? t("plan_small_hide") : t("plan_small_show", { n: small.length })}</button></div>`
          : nothing}
      </section>`;
    }
  };
