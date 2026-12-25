// The Backups page: whether the backups protect, the room they take here,
// the nightly thinning, and every backup with what the plan does with it.
import { html, svg, nothing } from "lit";
import { bytes, number, dateTime } from "./format.js";

const DOMAIN = "storage_manager";
const SHOWN = 8; // backups listed before "show all"
const HELD = ["only_local", "db_damaged", "before_change"]; // reasons a copy is held against the schedule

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
        <div class="ov-grid">
          ${this._renderBackupSpace(summary)}
          ${this._renderThinning(summary)}
          ${this._renderSmall()}
          ${this._renderRetention()}
        </div>
        ${this._renderBackupTimeline()}
        ${this._renderBackupList()}`;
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
        if (b.reason === "weekly") return "var(--sm-c3)";
        if (b.reason === "monthly") return "var(--sm-c5)";
        if (HELD.includes(b.reason)) return "var(--warning-color, #ffa600)";
        return "var(--sm-c1)";
      };
      // a label only where it has room: on the square-root axis the first weeks lie close together
      const room = this.narrow ? 56 : 64;
      const ticks = [];
      for (const tick of [[0, t("bk_tl_now")], [7, t("bk_tl_week")], [30, t("bk_tl_month")], [91, t("bk_tl_quarter")], [182, t("bk_tl_half")], [365, t("bk_tl_year")]]) {
        if (tick[0] > span) break;
        if (!ticks.length || x(ticks[ticks.length - 1][0]) - x(tick[0]) >= room) ticks.push(tick);
      }
      const goes = plan.filter((b) => b.action === "delete_local").length;
      const label = t(off ? "bk_tl_label_off" : "bk_tl_label", { n: plan.length, keep: plan.length - goes, go: goes });
      return html`<section class="card bk-timeline" aria-labelledby="bk-tl">
        <h2 id="bk-tl">${t("bk_tl_title")}</h2>
        <svg viewBox="0 0 ${W} 132" role="group" aria-label=${label}>
          <text class="lane" x="0" y=${lanes.keep + 4}>${t("bk_tl_keep")}</text>
          <text class="lane" x="0" y=${lanes.go + 4}>${t(off ? "bk_tl_lane_off" : "bk_tl_go")}</text>
          <line class="axis" x1=${L} x2=${W - R} y1="108" y2="108"></line>
          ${ticks.map(([d, name], i) => svg`<line class="tick" x1=${x(d)} x2=${x(d)} y1="16" y2="112"></line>
            <text class="ax" x=${x(d)} y="128" text-anchor=${i === 0 ? "end" : "middle"}>${name}</text>`)}
          ${/* copies only here are drawn last: their ring stays visible where dots overlap */ ""}
          ${plan.map((b, i) => [b, i]).sort(([a], [b]) => ((b.remote_agents || []).length > 0) - ((a.remote_agents || []).length > 0)).map(([b, i]) => {
            const r = 4 + 5 * Math.sqrt((b.local_size || 0) / maxSize);
            const offsite = (b.remote_agents || []).length > 0;
            const c = color(b);
            const y = b.action === "delete_local" ? lanes.go : lanes.keep;
            const text = `${b.name} · ${b.action === "delete_local" ? t(goKey) : t(`bk_reason_${b.reason}`)} · ${offsite ? t("bk_tl_offsite") : t("bk_tl_local_only")}`;
            const open = () => this._showBackupRow(b.backup_id);
            return svg`<circle class="dot" cx=${x(ages[i])} cy=${y} r=${r} fill=${offsite ? c : "var(--card-background-color, #fff)"}
              stroke=${c} stroke-width="2" tabindex="0" role="button" aria-label=${text} @click=${open}
              @keydown=${(ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); open(); } }}><title>${text}</title></circle>`;
          })}
        </svg>
        <ul class="bk-legend small">
          <li><span class="key" style="background:var(--sm-c1)"></span>${t("bk_tl_leg_daily")}</li>
          <li><span class="key" style="background:var(--sm-c3)"></span>${t("bk_tl_leg_weekly")}</li>
          <li><span class="key" style="background:var(--sm-c5)"></span>${t("bk_tl_leg_monthly")}</li>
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

    _renderProtection() {
      const t = this.t;
      const h = this._health?.backups;
      const status = h?.status || "unknown";
      const notes = (h?.checks || []).filter((c) => !c.hidden && (c.status === "warning" || c.status === "error")).length;
      const hidden = (h?.checks || []).filter((c) => c.hidden).length;
      // the two checks only the user can do (emergency kit, restore test) are not "passed" while open
      const open = (h?.checks || []).filter((c) => c.status === "info").length;
      return html`<section class="card bk-protect ${status}" aria-labelledby="bk-verdict">
        <div class="bk-head">
          <span class="bk-dot" aria-hidden="true"></span>
          <div class="txt">
            <h2 id="bk-verdict">${t(`bk_verdict_${status}`)}</h2>
            <div class="small">${h ? (notes ? t("bk_verdict_notes", { n: notes }) : open ? t("bk_verdict_clean_open", { n: open }) : hidden ? t("bk_verdict_hidden", { n: hidden }) : t("bk_verdict_clean")) : t("bk_verdict_wait")}</div>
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
          ? html`<button class="btn" @click=${() => this._setTab("cleanup")}>${t("bk_space_cleanup")}</button>`
          : nothing}
      </section>`;
    }

    /** The last time the nightly run thinned the backups out, from the history. */
    _lastThinning() {
      const history = this._overview?.history || [];
      return history.find((h) => h.action === "cleanup" && h.details?.automatic && (h.details.targets || []).includes("backups"));
    }

    _renderThinning(summary) {
      const t = this.t;
      const o = this._overview.options;
      const on = !!summary.rotation_enabled;
      const last = on ? this._lastThinning() : null;
      const damaged = this._dbDamaged?.();
      // one state: what actually happens tonight
      const state = !on ? "off" : summary.thinning_paused ? "paused" : damaged ? "held" : o.nightly_run === false ? "cleanup" : "on";
      return html`<section class="card bk-thin" aria-labelledby="bk-thin">
        <div class="row"><h2 id="bk-thin" style="margin:0">${t("bk_thin_title")}</h2><span class="spacer"></span>
          <span class="tag ${state === "on" ? "ok" : state === "off" ? "" : "warn"}">${t(`bk_thin_state_${state}`)}</span></div>
        <p>${on ? t("bk_thin_on", { d: o.keep_daily, w: o.keep_weekly, m: o.keep_monthly }) : t("bk_thin_off")}</p>
        ${on
          ? html`<p class="muted small">${t("bk_thin_note")}${o.require_offsite ? ` ${t("bk_thin_offsite")}` : ""}</p>
              ${o.nightly_run === false ? html`<p class="small warn-text">${t("bk_thin_no_nightly")}</p>` : nothing}
              ${damaged ? html`<p class="small warn-text">${t("bk_thin_held")}</p>` : nothing}
              ${summary.thinning_paused ? html`<p class="small warn-text">${t("bk_thin_paused")}</p>` : nothing}
              ${last
                ? html`<p class="small">${t("bk_thin_last", { date: dateTime(last.time, this.lang), bytes: bytes(last.freed_bytes, this.lang) })}</p>`
                : nothing}`
          : nothing}
        <div class="row">
          <button class="btn wrap" @click=${() => this._navigate(`/config/integrations/integration/${DOMAIN}`)}>${t(on ? "bk_thin_change" : "bk_rotation_enable")}</button>
          ${on && summary.deletable_count
            ? html`<button class="btn" ?disabled=${!!this._working || damaged} @click=${() => this._previewAndClean(["backups"])}>${t("bk_apply")}</button>`
            : nothing}
        </div>
      </section>`;
    }

    _renderBackupList() {
      const t = this.t;
      const plan = this._backups?.plan;
      const rotation = !!this._overview?.data?.backups?.rotation_enabled;
      const all = this._foldOpen("backups:all", false);
      const shown = plan ? (all ? plan : plan.slice(0, SHOWN)) : [];
      return html`<section class="card bk-list" aria-labelledby="bk-list">
        <h2 id="bk-list">${t("bk_list_title")}</h2>
        ${!plan
          ? html`<div class="center"><span class="spinner"></span></div>`
          : plan.length === 0
          ? html`<p class="muted">${t("bk_none")}</p>`
          : html`<ul>${shown.map((b) => html`<li id=${`bk-${b.backup_id}`} class=${this._bkPick === b.backup_id ? "picked" : ""}>
                <div class="name"><div>${b.name}</div><div class="muted small">${dateTime(b.date, this.lang)}</div></div>
                <span class="num">${bytes(b.local_size, this.lang)}</span>
                <span class="where">${b.local_agents.map((a) => html`<span class="tag" title=${a}>${this._agentName(a)}</span>`)}${b.remote_agents.map((a) => html`<span class="tag ok" title=${a}>${this._agentName(a)}</span>`)}</span>
                <span class="plan">${b.action === "delete_local"
                  ? html`<span class=${rotation ? "tag bad" : "tag"}>${t(rotation ? "bk_reason_rotated" : "bk_reason_rotated_off")}</span>`
                  : html`<span class=${HELD.includes(b.reason) ? "tag warn" : "tag"}>${t(`bk_reason_${b.reason}`)}</span>`}</span>
              </li>`)}</ul>
              ${plan.length > SHOWN
                ? html`<button class="linklike" @click=${() => this._setFold("backups:all", !all)}>${all ? t("exc_fewer") : t("exc_all", { n: plan.length })}</button>`
                : nothing}`}
      </section>`;
    }
  };
