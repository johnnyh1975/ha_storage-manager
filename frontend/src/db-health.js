// "Database health" in the Database tab: how many checks need a look, one
// framed part per finding with its picture and its action, the rest folded.
import { html, nothing } from "lit";
import { bytes, clock, dateOnly, dateTime, dayKey, number } from "./format.js";
import { STATUS_ORDER, NEEDS_LOOK, PURGE_CAUSES } from "./health-section.js";

const STATISTICS_SHOWN = 3;
const HOUR = 3600;
const DAY = 24 * HOUR;
// Home Assistant asks for a choice there, on its statistics page
const TO_SETTLE = { units_changed: "hs_unit_go", mean_type_changed: "hs_settle_go" };
const PART_ICONS = { error: "mdi:alert-circle", warning: "mdi:alert", info: "mdi:information-outline" };

/** @param {typeof import("./panel.js").PanelBase} Base */
export const DbHealth = (Base) =>
  class extends Base {
    /** The database checks as a line: what needs a look by name; a damaged database opens by itself. */
    _renderDbHealth() {
      const t = this.t;
      const h = this._health?.database;
      if (!h) return nothing;
      const look = this._healthNotes();
      const name = (c) => (c.key === "statistics" && c.values?.count ? t("hs_stat_title", { n: number(c.values.count, this.lang) }) : c.key === "meter_jumps" ? t("jump_title", { n: number(c.values.jumps.count, this.lang) }) : t(`check_${c.key}`));
      const { gaps } = h.checks.find((c) => c.key === "statistics")?.values || {};
      const gap = gaps?.hours ? [t("hs_gap_title", { n: number(gaps.hours, this.lang) })] : [];
      const warn = look.length > 0;
      const bad = h.status === "error";
      return this._section(
        "health",
        {
          title: t("health_database"),
          icon: "mdi:heart-pulse",
          sub: warn || gap.length ? (bad ? `${t("status_error")}: ` : "") + [...look.map(name), ...gap].join(" · ") : t(`status_${h.status}`),
          warn,
          bad,
          // on top of the page it stands in no card with a title
          level: warn ? 2 : 3,
          fold: true,
          open: bad,
          // folded before, it opens again for a new error; one settled does not shut it
          state: look.filter((c) => c.status === "error").map((c) => c.key).sort().join(","),
        },
        () => this._dbHealthBody(h.checks)
      );
    }

    _dbHealthBody(checks) {
      const t = this.t;
      const by = (a, b) => (STATUS_ORDER[a.status] ?? 3) - (STATUS_ORDER[b.status] ?? 3);
      const look = this._healthNotes();
      // the growth of a stuck cleanup is told with the cleanup
      const told = checks.filter((c) => NEEDS_LOOK.has(c.status) && !look.includes(c));
      const infos = checks.filter((c) => c.status === "info");
      const statistics = checks.find((c) => c.key === "statistics");
      const { jumps, gaps } = statistics?.values || {};
      // a gap has a card of its own beside worse findings in the statistics
      const notes = infos.length + (gaps?.hours && gaps.spans?.length && statistics.status !== "info" ? 1 : 0);
      const rest = checks.filter((c) => ![...look, ...told, ...infos].includes(c)).sort(by);
      const fine = rest.filter((c) => c.status === "ok").length;
      const growth = told.find((c) => c.key === "growth")?.values;
      const all = fine === checks.length;
      const open = this._okOpen === "database";
      const tile = (kind, icon, n, label) => (n ? this._tile(kind, icon, number(n, this.lang), t(label, { n })) : nothing);
      const bad = look.filter((c) => c.status === "error").length;
      return html`<p class="muted hs-intro">${t(bad ? "hs_intro_bad" : look.length ? "hs_intro_look" : "hs_intro_ok")}</p>
        <div class="copy-tiles hs-tiles">
          ${tile("bad", "mdi:alert-circle-outline", bad, "hs_problem")}
          ${tile("look", "mdi:alert-outline", look.length - bad, "hs_look")}
          ${tile("note", "mdi:information-outline", notes, "hs_info")}
          ${tile("note", "mdi:help-circle-outline", rest.length - fine, "hs_unknown")}
          ${tile("fine", "mdi:check-circle-outline", fine, all ? "hs_all_fine" : "hs_fine")}
        </div>
        ${[...look, ...infos].map((c) => this._dbHealthPart(c, growth))}
        ${this._gapPart(gaps)}
        ${jumps?.count ? nothing : this._jumpPart(jumps)}
        ${rest.length
          ? html`<button class="linklike small checks-more" aria-expanded=${open ? "true" : "false"}
                @click=${() => (this._okOpen = open ? null : "database")}>
                <span class="chev" aria-hidden="true">${open ? "▾" : "▸"}</span>${t(all ? "hs_show_all" : fine === rest.length ? "checks_more" : "checks_more_unknown", { n: rest.length })}</button>
              ${open ? rest.map((c) => this._checkRow(c, this._checkAction(c))) : nothing}`
          : nothing}
        <div class="hs-again"><button class="btn" ?disabled=${!!this._working} @click=${() => this._loadHealth(true)}>${t("check_again")}</button></div>`;
    }

    /**
     * @param {string} title
     * @param {unknown} text
     * @param {unknown} [action]
     */
    _hsRow(title, text, action = nothing) {
      return html`<li><div class="txt"><div>${title}</div><div class="muted small">${text}</div></div>${action}</li>`;
    }

    _dbHealthPart(check, growth) {
      if (check.key === "statistics") return this._statisticsPart(check);
      if (check.key === "meter_jumps") return this._jumpPart(check.values.jumps);
      if (check.key === "purge") return this._purgePart(check, growth);
      return html`<div class="hs-part ${check.status}">${this._checkRow(check, this._checkAction(check))}</div>`;
    }

    // ------------------------------------------------------------ statistics

    /**
     * What Home Assistant reports, per statistic; what can be done right here comes first.
     * @param {{ status: string, values?: any }} check
     */
    _statisticsPart({ status, values = {} }) {
      if (!NEEDS_LOOK.has(status)) return nothing;
      const t = this.t;
      const own = (item) => (item.type === "no_state" && item.orphan ? 0 : TO_SETTLE[item.type] ? 1 : 2);
      const items = [...(values.items || [])].sort((a, b) => own(a) - own(b));
      const shown = items.slice(0, STATISTICS_SHOWN);
      const folded = items.slice(STATISTICS_SHOWN);
      const twice = values.duplicates
        ? html`<p class="muted small">${t("stat_duplicates", { count: number(values.duplicates, this.lang) })}</p>`
        : nothing;
      if (!values.count) return this._hsPart(status, PART_ICONS[status], t("hs_stat_twice"), twice);
      return this._hsPart(status, PART_ICONS[status], t("hs_stat_title", { n: number(values.count, this.lang) }), html`
        <p class="muted small">${t("hs_stat_sub")}</p>${twice}
        <ul class="stat-issues">
          ${shown.map((item) => this._statisticRow(item))}
          ${folded.length
            ? html`<li><details class="copy-more"><summary class="linklike">${t("hs_more_here", { n: number(folded.length, this.lang) })}</summary>
                <ul class="stat-issues">${folded.map((item) => this._statisticRow(item))}</ul></details></li>`
            : nothing}
          ${this._hsRow(
            values.more ? t("hs_more", { n: number(values.more, this.lang) }) : t("hs_list"),
            t("hs_list_where"),
            html`<button class="btn" aria-label=${t("action_for", { action: t("hs_see_all"), what: t("check_statistics") })}
              @click=${() => this._navigate("/developer-tools/statistics")}>${t("hs_see_all")}</button>`
          )}
        </ul>`);
    }

    _statisticRow(item) {
      const t = this.t;
      const orphan = item.type === "no_state" && item.orphan;
      const button = (label, act) => html`<button class="btn" aria-label=${t("action_for", { action: t(label), what: item.statistic_id })} @click=${act}>${t(label)}</button>`;
      return this._hsRow(
        this._rowById?.(item.statistic_id)?.name || item.statistic_id,
        orphan ? t("hs_stat_orphan") : this._statIssueText(item),
        orphan
          ? button("stat_move", () => this._askMoveStatistic(item.statistic_id))
          : TO_SETTLE[item.type]
            ? button(TO_SETTLE[item.type], () => this._navigate("/developer-tools/statistics"))
            : nothing
      );
    }

    /** Hours without any statistics, on a strip of the days looked at. */
    _gapPart(gaps) {
      const span = gaps?.spans?.[0];
      if (!gaps?.hours || !span) return nothing;
      const t = this.t;
      const days = gaps.days || 30;
      const now = Date.now() / 1000;
      // by the calendar day, as the dates below name it
      const back = new Map(Array.from({ length: days }, (_, i) => [dayKey((now - i * DAY) * 1000), i]));
      const marked = new Set();
      for (const s of gaps.spans) for (let ts = s.start; ts < s.end; ts += HOUR) marked.add(back.get(dayKey(ts * 1000)) ?? days - 1);
      // only the newest gaps are named one by one: a strip without the others would look fine where it was not
      const known = gaps.spans.reduce((sum, s) => sum + s.hours, 0) >= gaps.hours;
      const sameDay = dayKey(span.start * 1000) === dayKey(span.end * 1000);
      return this._hsPart("info gap", "mdi:chart-timeline-variant", t("hs_gap_title", { n: number(gaps.hours, this.lang) }), html`
        ${known
          ? html`<div class="hs-days" role="img" aria-label=${t("hs_gap_strip", { n: days, gaps: marked.size })}>
                ${Array.from({ length: days }, (_, i) => html`<i class=${marked.has(days - 1 - i) ? "gap" : ""}></i>`)}</div>
              <div class="hs-axis small muted" aria-hidden="true"><span>${t("hs_days_ago", { n: days })}</span><span>${t("fc_now")}</span></div>`
          : nothing}
        <p class="small">${t(gaps.spans.length > 1 ? "hs_gap_last" : "hs_gap_when", {
          start: dateTime(span.start, this.lang),
          end: sameDay ? clock(span.end, this.lang) : dateTime(span.end, this.lang),
        })} ${t("hs_gap_nothing")}</p>
        ${this._rescueButton()}
        <details class="copy-more"><summary class="linklike small">${t("hs_gap_how")}</summary><p class="muted small">${t("hs_gap_why")}</p></details>`);
    }

    // ------------------------------------------------------------ the nightly cleanup

    /** How old the oldest history is against the setting, why, and what helps. */
    _purgePart(check, growth) {
      const t = this.t;
      const v = check.values || {};
      const stuck = check.status === "warning";
      const size = (n) => bytes(n, this.lang);
      const text = !stuck
        ? t(v.state === "shrinks" ? "hs_purge_shrinks" : "hs_purge_normal")
        : growth?.per_day && growth.before_per_day != null
          ? t("hs_purge_grows", { per_day: size(growth.per_day), before_per_day: size(growth.before_per_day) })
          : t("hs_purge_sub");
      const most = Math.max(v.days || 0, v.keep_days || 0, 1);
      const bar = (label, n, kind) => html`<span>${t(label)}</span>
        <div class="track" aria-hidden="true"><div class=${kind} style="width:${Math.max(3, (n / most) * 100)}%"></div></div><b>${t("days", { n })}</b>`;
      const cause = PURGE_CAUSES.has(v.cause) ? `hs_why_${v.cause}` : "hs_why";
      return this._hsPart(check.status, PART_ICONS[check.status], t(stuck ? "hs_purge_title" : "check_purge"), html`
        <p class="muted small">${text}</p>
        ${v.days != null && v.keep_days != null
          ? html`<div class="hs-bars small">${bar("hs_set", v.keep_days, "set")}${bar("hs_real", v.days, "real")}</div>`
          : nothing}
        ${stuck
          ? html`<ul class="hs-rows">
              ${this._hsRow(
                t(cause),
                t(`${cause}_hint`, { check: t("check_integrity"), cleanup: t("tab_cleanup") }),
                v.cause ? nothing : html`<button class="btn" @click=${() => this._navigate("/config/logs")}>${t("purge_logs")}</button>`
              )}
              ${/* on a damaged database or a full disk deleting does not work either */ ""}
              ${v.cause === "damaged" || v.cause === "space"
                ? nothing
                : this._hsRow(t("hs_catch_up"), t("hs_catch_hint"),
                    html`<button class="btn" ?disabled=${!!this._working} @click=${() => this._previewAndClean(["purge"])}>${t("obsolete_purge")}</button>`)}
            </ul>`
          : nothing}`);
    }
  };
