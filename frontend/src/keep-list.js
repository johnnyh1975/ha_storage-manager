// "Keep longer or shorter" on the Rules page: one list of rooms, devices, kinds
// of sensor, integrations and entities, each changed in place with a free number
// of days. What keeps more applies at once; what keeps less goes through the
// preview first. The same field stands in the detail sheet of an entity.
//
// `_keepEdit` holds what is being typed, per place ("list", "sheet"): the target,
// the chosen tier (null: the rule goes) and what the backend says it would do.
import { html, nothing } from "lit";
import { live } from "lit/directives/live.js";
import { TYPED_FROM, bytes, dateTime, number } from "./format.js";
import { KEEP_DAYS_MAX, LONG_DAYS, tierDays } from "./database-section.js";

const KINDS = ["set", "area", "device", "class", "integration", "entity"];
const SHOWN = 8;
const MORE = 50;
const SHORT = ["7", "3", "1", "drop", "excluded"];
const ONLY_LONGER = ["area", "class"];
const TYPING = 300; // ms after the last key before the preview is asked for
const ICONS = { area: "mdi:texture-box", device: "mdi:devices", class: "mdi:eye-outline", integration: "mdi:puzzle-outline", entity: "mdi:shape-outline" };
const CLASS_ICONS = {
  temperature: "mdi:thermometer", humidity: "mdi:water-percent", moisture: "mdi:water-percent", power: "mdi:flash", energy: "mdi:lightning-bolt",
  battery: "mdi:battery", door: "mdi:door", window: "mdi:window-closed", motion: "mdi:motion-sensor", occupancy: "mdi:home-outline",
  pressure: "mdi:gauge", illuminance: "mdi:brightness-5", carbon_dioxide: "mdi:molecule-co2", signal_strength: "mdi:wifi", voltage: "mdi:sine-wave",
  current: "mdi:current-ac", timestamp: "mdi:clock-outline", duration: "mdi:progress-clock", data_size: "mdi:database", data_rate: "mdi:transmission-tower",
};

/** @param {typeof import("./panel.js").PanelBase} Base */
export const KeepList = (Base) =>
  class extends Base {
    // ------------------------------------------------------------ what there is

    /** The name of what a rule names: "area:kitchen", "class:sensor.temperature", ... */
    _ruleName(key) {
      const at = key.indexOf(":");
      const [kind, ref] = [key.slice(0, at), key.slice(at + 1)];
      const rows = this._entities?.rows || [];
      if (kind === "area") return rows.find((r) => r.area_id === ref)?.area || this.hass?.areas?.[ref]?.name || ref;
      if (kind === "device") return rows.find((r) => r.device_id === ref)?.device || ref;
      if (kind === "integration") return this._integrationName(ref);
      const [domain, cls] = ref.split(".");
      const name = this.hass?.localize?.(`component.${domain}.entity_component.${cls}.name`);
      return name || cls.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());
    }

    /** What one entity keeps now, as a tier: its own, that of its rule, or the standard. */
    _nowTier(row) {
      const own = row.excluded_by_yaml ? "excluded" : this._original(row);
      if (own === "default") return row.group && !row.group.protected ? row.group.tier : "default";
      return own === "standard" ? "default" : own;
    }

    /** "400 days", "1 year", and the standard by its days. */
    _keepLabel(tier) {
      return tier === "default" || tier === "standard" ? this.t("days", { n: this._standardDays() }) : this._tierLabel(tier);
    }

    /** All targets by kind; a kind's group knows its members. */
    _keepTargets(ent) {
      if (this._keepCache?.ent === ent && this._keepCache.hass === this.hass?.language && this._keepCache.archive === this._archive) return this._keepCache.found;
      const rules = ent.group_rules || {};
      const groups = { area: new Map(), device: new Map(), class: new Map(), integration: new Map() };
      const found = { set: [], entity: [] };
      const into = (kind, ref, row) => {
        if (!ref) return;
        const key = `${kind}:${ref}`;
        if (!groups[kind].has(key)) groups[kind].set(key, { key, kind, own: rules[key] ?? null, members: [] });
        if (row) groups[kind].get(key).members.push(row);
      };
      for (const row of ent.rows) {
        if (row.orphan) continue;
        found.entity.push(this._entityTarget(row));
        into("area", row.area_id, row);
        into("device", row.device_id, row);
        into("class", row.sensor_class, row);
        into("integration", row.integration, row);
      }
      // a rule whose device has no entities left is listed too: it can go
      for (const key of Object.keys(rules)) into(key.slice(0, key.indexOf(":")), key.slice(key.indexOf(":") + 1));
      const order = (list) => list.sort((a, b) => a.name.localeCompare(b.name, this.lang));
      for (const [kind, map] of Object.entries(groups)) found[kind] = order([...map.values()].map((g) => ({ ...g, name: this._ruleName(g.key) })));
      order(found.entity);
      found.set = [
        ...["area", "device", "class", "integration"].flatMap((kind) => found[kind].filter((g) => g.own !== null)),
        ...this._archivedTarget(found.entity),
        ...found.entity.filter((g) => g.own !== null && !g.locked && !this._fromArchive(g.row)),
        ...found.entity.filter((g) => g.locked),
        ...this._lockedRules(),
      ];
      this._keepCache = { ent, hass: this.hass?.language, archive: this._archive, found };
      return found;
    }

    /** Whether the time it has is the one the archive gave it. */
    _fromArchive(row) {
      return !!this._archive?.rows[row.entity_id]?.before;
    }

    /** All that the archive shortened, as one line: they are changed where they are archived. */
    _archivedTarget(entities) {
      const members = entities.filter((g) => this._fromArchive(g.row));
      if (!members.length) return [];
      const tiers = [...new Set(members.map((g) => g.own))];
      return [{ key: "archive:all", kind: "archive", name: this.t("arch_title"), own: tiers.length > 1 ? null : tiers[0], members: members.map((g) => g.row), locked: null }];
    }

    _entityTarget(row) {
      return {
        key: `entity:${row.entity_id}`, kind: "entity", name: row.name || row.entity_id, own: this._ownTier(row), row, members: [row],
        locked: row.excluded_by_yaml ? this._lockedBy(row.entity_id) : null,
      };
    }

    /** An entity's own time; null while it follows a rule or the standard. */
    _ownTier(row) {
      const own = row.excluded_by_yaml ? "excluded" : this._original(row);
      return own === "default" ? null : own;
    }

    /** Whether an exclusion of the recorder settings reaches it: changed there, not in the file. */
    _lockedBy(id) {
      const own = this._overview?.data?.recorder?.filters || {};
      const globs = (own.entity_globs || []).map((g) => new RegExp(`^${g.replace(/[.+^${}()|[\]\\]/g, "\\$&").replace(/\*/g, ".*").replace(/\?/g, ".")}$`));
      const set = (own.entities || []).includes(id) || (own.domains || []).includes(id.split(".")[0]) || globs.some((g) => g.test(id));
      return set ? "settings" : "yaml";
    }

    /** Exclusions of a whole domain, a pattern or a kind of event, from the settings or the file. */
    _lockedRules() {
      const rec = /** @type {import("./panel.js").Recorder} */ (this._overview?.data?.recorder || {});
      const ex = rec.yaml_filters?.exclude || {};
      const gone = rec.exclusion_orphans || {};
      return [["domains", "domain"], ["entity_globs", "glob"], ["event_types", "event"]].flatMap(([key, kind]) =>
        (ex[key] || []).map((v) => ({
          key: `${kind}:${v}`, kind, name: v, own: "excluded", members: [],
          locked: (rec.filters?.[key] || []).includes(v) ? "settings" : "yaml", gone: (gone[key] || []).includes(v),
        })));
    }

    /** What a target keeps now: its own time, else what all of its entities keep; undefined: they differ. */
    _keepNow(target) {
      if (target.own !== null) return target.own === "standard" ? "default" : target.own;
      const tiers = new Set(target.members.map((r) => this._nowTier(r)));
      return tiers.size > 1 ? undefined : [...tiers][0] ?? "default";
    }

    // ------------------------------------------------------------ the card

    _renderKeepList(ent) {
      const t = this.t;
      const targets = this._keepTargets(ent);
      const kind = this._keepKind || (targets.area.length ? "area" : "device");
      const q = (this._keepQuery || "").trim().toLowerCase();
      const hit = (x) => !q || x.name.toLowerCase().includes(q) || x.key.toLowerCase().includes(q);
      const found = Object.fromEntries(KINDS.map((k) => [k, targets[k].filter(hit)]));
      const list = found[kind];
      const shown = list.slice(0, this._keepShown || SHOWN);
      const show = (k) => {
        this._keepKind = k;
        this._keepShown = 0;
        this._keepClose("list");
      };
      return this._section("keep", { title: t("hold_title") }, () => html`
        <p class="muted small keep-intro">${t("hold_intro", { tier: this._keepLabel("default") })}</p>
        ${this._renderLapsed()}
        ${this._renderKeepRestart()}
        <label class="keep-search"><ha-icon icon="mdi:magnify"></ha-icon>
          <input type="search" aria-label=${t("hold_search")} placeholder=${t("hold_search")} .value=${live(this._keepQuery || "")}
            @input=${(e) => { this._keepQuery = e.target.value; this._keepShown = 0; }} /></label>
        <div class="keep-kinds" role="group" aria-label=${t("hold_what")}>
          ${KINDS.map((k) => html`<button class="chip" aria-pressed=${k === kind ? "true" : "false"} @click=${() => show(k)}>
            ${t(`hold_kind_${k}`)} ${number(found[k].length, this.lang)}</button>`)}
        </div>
        ${!list.length
          ? html`<p class="muted" role="status">${t(q ? "hold_none_here" : kind === "set" ? "hold_none_set" : "hold_none_kind")}</p>`
          : html`<div class="keep-heads muted small" aria-hidden="true"><span>${t("hold_what")}</span><span>${t("hold_how_long")}</span></div>
            <ul class="keep-list">${shown.map((x) => this._keepRow(x, kind))}</ul>`}
        ${list.length > shown.length
          ? html`<button class="btn" @click=${() => (this._keepShown = shown.length + MORE)}>${t("hold_more", { n: number(Math.min(MORE, list.length - shown.length), this.lang) })}</button>`
          : nothing}
        <details class="keep-two"><summary>${t("hold_two")}</summary>
          <ol>${[1, 2, 3].map((n) => html`<li><div>${t(`hold_two_${n}`)}</div><div class="muted small">${t(`hold_two_${n}_sub`)}</div></li>`)}</ol></details>`);
    }

    _keepIcon(x) {
      if (x.locked) return "mdi:lock-outline";
      const ref = x.key.slice(x.key.indexOf(":") + 1);
      if (x.kind === "archive") return "mdi:archive-outline";
      if (x.kind === "area") return this.hass?.areas?.[ref]?.icon || ICONS.area;
      if (x.kind === "class") return CLASS_ICONS[ref.split(".")[1]] || ICONS.class;
      if (x.kind === "entity") return this.hass?.states?.[ref]?.attributes?.icon || ICONS.entity;
      return ICONS[x.kind];
    }

    _keepRow(x, shownKind) {
      const t = this.t;
      const now = this._keepNow(x);
      const value = now === undefined ? t("hold_mixed") : this._keepLabel(now);
      const count = t("hold_entities", { n: number(x.members.length, this.lang) });
      const what = x.kind === "archive" ? "" : x.kind in ICONS ? t(`hold_one_${x.kind}`) : t(`exc_kind_${x.kind}`);
      // a kind of sensor that is on or off has the name of the one that measures
      const onOff = x.kind === "class" && x.key.startsWith("class:binary_sensor.") ? t("hold_on_off") : "";
      const waits = x.own !== null && !x.locked && (tierDays(x.own) || 0) > (this._keepLonger().recorder ?? Infinity);
      const sub = [
        shownKind === "set" ? what : "",
        onOff,
        x.kind === "entity" ? (shownKind === "set" || !x.row.device ? "" : x.row.device) : x.members.length || !x.locked ? count : "",
        x.locked ? t(x.locked === "settings" ? "settings_title" : "hold_locked_yaml") : "",
        waits ? t("hold_from_restart") : "",
      ].filter(Boolean).join(" · ");
      const open = this._keepEdit?.list?.key === x.key;
      const body = html`<ha-icon icon=${this._keepIcon(x)}></ha-icon>
        <span class="txt"><span class="name">${x.name}</span><span class="muted small">${sub}</span>
          ${x.gone ? html`<span class="small warn-text"><ha-icon icon="mdi:alert"></ha-icon>${t("exc_gone")}</span>` : nothing}</span>
        ${open ? nothing : html`<span class="value ${x.own !== null ? "own" : "muted"}">${value}</span>`}`;
      if (x.locked === "yaml") return html`<li><div class="keep-row">${body}<span class="chev"></span></div></li>`;
      if (x.locked) return html`<li><button class="keep-row" @click=${() => this._goToFold("settings")}>${body}<span class="chev" aria-hidden="true">›</span></button></li>`;
      if (x.kind === "archive") return html`<li><button class="keep-row" @click=${() => this._goTo("influx-archive")}>${body}<span class="chev" aria-hidden="true">›</span></button></li>`;
      return html`<li class=${open ? "open" : ""}><button class="keep-row" aria-expanded=${open ? "true" : "false"} data-key=${x.key}
          @click=${() => (open ? this._keepClose("list") : this._keepOpen("list", x))}>${body}<span class="chev" aria-hidden="true">${open ? "▾" : "▸"}</span></button>
        ${open ? this._keepEditor("list", x) : nothing}</li>`;
    }

    async _goToFold(key) {
      this._setFold(key, true);
      await this.updateComplete;
      this.renderRoot.getElementById?.(`sec-${key}`)?.scrollIntoView({ block: "start", behavior: "smooth" });
    }

    /** Longer times wait for a restart; the step by hand stands at the top of the page instead. */
    _renderKeepRestart() {
      const k = this._keepLonger();
      if (k.by_hand || k.unavailable || !this._isLonger(String(k.longest || 0)) || k.longest <= k.recorder) return nothing;
      const t = this.t;
      return html`<div class="hs-part keep-note restart"><h3><ha-icon icon="mdi:restart"></ha-icon><span>${t("hold_restart_title")}</span></h3>
        <p class="muted small">${t("hold_restart_text")}</p>
        <button class="btn primary" @click=${this._confirmRestart}>${t("restart")}</button></div>`;
    }

    /** What a rule no longer keeps, without anybody having changed a setting: asked before it goes. */
    _renderLapsed() {
      const t = this.t;
      return (this._keepLonger().lapsed || []).map((x) => {
        const area = x.rule.startsWith("area:");
        const keep = this._keepLabel(String(x.days));
        const send = async (yes) => {
          this._state.begin("keep");
          try {
            await this._ws("keep_lapsed", { entity_ids: x.entity_ids, keep: yes });
            await Promise.all([this._loadEntities(), this._loadOverview()]);
            this._showToast(yes ? t("hold_saved", { name: x.name, tier: keep }) : t("hold_let_done", { name: x.name }));
          } catch (err) {
            this._showToast(this._errorText(err));
          } finally {
            this._state.end();
          }
        };
        return html`<div class="hs-part warning keep-note lapsed"><h3><ha-icon icon="mdi:alert-outline"></ha-icon>
            <span>${area ? t("hold_moved_area", { name: x.name, area: this._ruleName(x.rule) }) : t("hold_moved_other", { name: x.name })}</span></h3>
          <p class="muted small">${t("hold_moved_text", {
            before: keep, after: this._keepLabel(String(x.now)), date: dateTime(new Date(x.until * 1000).toISOString(), this.lang),
            count: number(x.entity_ids.length, this.lang), bytes: bytes(x.bytes, this.lang),
          })}</p>
          <div class="row"><button class="btn primary" ?disabled=${!!this._working} @click=${() => send(true)}>${t("hold_save", { tier: keep })}</button>
            ${x.let ? nothing : html`<button class="btn" ?disabled=${!!this._working} @click=${() => send(false)}>${t("hold_let")}</button>`}</div></div>`;
      });
    }

    // ------------------------------------------------------------ the field

    async _keepOpen(place, target) {
      this._keepEdit = { ...this._keepEdit, [place]: { key: target.key } };
      await this.updateComplete;
      this.renderRoot.querySelector(`.keep-edit.in-${place} input[type="number"]`)?.focus({ preventScroll: true });
    }

    async _keepClose(place) {
      const key = this._keepEdit?.[place]?.key;
      if (!key) return;
      clearTimeout(this._keepTimer);
      this._keepEdit = { ...this._keepEdit, [place]: undefined };
      await this.updateComplete;
      this.renderRoot.querySelector(`.keep-row[data-key="${key}"]`)?.focus({ preventScroll: true });
    }

    /** A tier chosen or typed (undefined: not a number that goes); asks what it would do. */
    _keepPick(place, target, tier, text) {
      clearTimeout(this._keepTimer);
      const edit = { key: target.key, tier, text, touched: true };
      this._keepEdit = { ...this._keepEdit, [place]: edit };
      if (this._keepProblem(target, tier) || tier === target.own) return;
      const ask = async () => {
        let preview;
        try {
          preview = target.kind === "entity" ? await this._ws("apply_preview", this._ownPayload([target.row], tier ?? "default")) : await this._ws("group_rule", { key: target.key, tier, dry_run: true });
        } catch (err) {
          preview = { error: this._errorText(err) };
        }
        // typed on meanwhile, or closed
        if (this._keepEdit?.[place] === edit) this._keepEdit = { ...this._keepEdit, [place]: { ...edit, preview } };
      };
      if (text === undefined) ask();
      else this._keepTimer = setTimeout(ask, TYPING);
    }

    /** Why this tier cannot be saved for the target; "" when it can. */
    _keepProblem(target, tier) {
      const t = this.t;
      if (tier === undefined) return t("hold_range", { max: number(KEEP_DAYS_MAX, this.lang) });
      if (tier === null) return "";
      if (ONLY_LONGER.includes(target.kind) && !this._isLonger(tier)) return t("hold_only_longer");
      const why = this._keepLonger().unavailable;
      if (why && this._isLonger(tier)) return t(`err_keep_longer_${why}`);
      if (target.row && this._tierLocked(target.row, tier)) return this._whyLines(target.row).filter((l) => l.kind === "floor").map((l) => l.text).join(" ");
      return "";
    }

    /** Whether something keeps less with it than now: then the preview comes first. */
    _keepsLess(target, tier, preview) {
      if (preview?.deletes || preview?.archived || preview?.entities && target.kind === "entity") return true;
      if (target.kind !== "entity" && tier === null) return this._isLonger(target.own);
      const spared = new Set([...(preview?.own || []), ...(preview?.protected || [])]);
      return target.members.some((r) => !spared.has(r.entity_id) && this._keepsMore(tier === null ? this._withoutOwn(r) : tier, this._nowTier(r)));
    }

    /** What an entity keeps without a time of its own. */
    _withoutOwn(row) {
      if (this._ownTier(row) !== null) return (row.overridden || [])[0]?.tier || "default";
      return row.group && !row.group.protected ? row.group.tier : "default";
    }

    /**
     * The number of days, the usual ones to tap, what they do and one button.
     * place: "list" (with Cancel, the row closes) or "sheet" (always there).
     */
    _keepEditor(place, target) {
      const t = this.t;
      const edit = this._keepEdit?.[place]?.key === target.key ? this._keepEdit[place] : {};
      const now = this._keepNow(target);
      const touched = !!edit.touched && edit.tier !== target.own;
      const tier = edit.touched ? edit.tier : target.own ?? now;
      const days = tier === null ? null : tierDays(tier);
      const problem = edit.touched ? this._keepProblem(target, edit.tier) : "";
      const entity = target.kind === "entity";
      const onlyLonger = ONLY_LONGER.includes(target.kind);
      const group = entity ? target.row.group : null;
      const said = now === undefined ? t("hold_mixed") : this._keepLabel(now);
      const from = touched ? t("hold_so_far", { tier: said })
        : target.own !== null ? (entity ? t(this._fromArchive(target.row) ? "arch_set_by" : "hold_own") : t("hold_so_far", { tier: said }))
        : group && !group.protected ? t(`hold_by_${group.rule.split(":")[0]}`, { name: this._ruleName(group.rule) })
        : now === undefined ? t("hold_so_far", { tier: said }) : t("hold_standard", { tier: said });
      const text = edit.text ?? (tier === "default" || tier === "standard" || tier === null ? String(this._standardDays()) : days && tier !== "drop" && tier !== "excluded" ? String(days) : "");
      const typed = (e) => {
        const v = e.target.value.trim();
        this._keepPick(place, target, tierDays(v) ? v : undefined, v);
      };
      const chip = (value, label) => {
        const off = value !== null && !!this._keepProblem(target, value) && value !== target.own;
        return html`<button class="chip" ?disabled=${off} aria-pressed=${(edit.touched ? edit.tier : target.own) === value ? "true" : "false"}
          @click=${() => this._keepPick(place, target, value)}>${label}</button>`;
      };
      const long = Object.keys(LONG_DAYS).filter((k) => this._isLonger(k));
      // the standard: without a rule, or on purpose against the rule that reaches the entity
      const against = entity && (target.row.rule || target.own === "standard");
      const short = SHORT.filter((k) => k !== "excluded" || this._entities?.packages_available !== false || target.own === "excluded");
      const p = edit.preview;
      const ready = touched && !problem && p && !p.error;
      const less = ready && this._keepsLess(target, edit.tier, p);
      const label = edit.tier === null && !entity ? t("group_rule_remove") : t("hold_save", { tier: this._keepLabel(edit.tier === null ? (this._withoutOwn(target.row)) : edit.tier || "default") });
      return html`<div class="keep-edit in-${place}">
        <div class="keep-left">
          <label class="keep-days"><input type="number" inputmode="numeric" min="1" max=${KEEP_DAYS_MAX} step="1" .value=${live(text)}
              aria-invalid=${problem ? "true" : "false"} aria-describedby=${problem ? `keep-problem-${place}` : nothing} @input=${typed} />
            <span><span class="unit">${text ? t("hold_days_label", { n: text }) : this._keepLabel(tier ?? "default")}</span><span class="muted small">${from}</span></span></label>
          <div class="keep-chips">${long.map((k) => chip(k, this._tierLabel(k)))}
            ${against ? chip(null, t("hold_as_rule", { tier: this._keepLabel(this._withoutOwn(target.row)) })) : nothing}
            ${against ? chip("standard", t("hold_standard", { tier: this._keepLabel("default") })) : chip(null, t("hold_standard", { tier: this._keepLabel("default") }))}</div>
          ${onlyLonger ? nothing
            : html`<details class="keep-short" ?open=${SHORT.includes(tier)}><summary>${t("tier_shorter")}</summary>
              <div class="keep-chips">${short.map((k) => chip(k, this._tierLabel(k)))}</div></details>`}
          ${problem ? html`<p class="small warn-text keep-problem" id=${`keep-problem-${place}`} role="status">${problem}</p>` : nothing}
          ${place === "list" && entity && !touched ? html`${this._whyLines(target.row).filter((l) => !l.strong).map((l) => html`<p class="muted small keep-why">${l.text}</p>`)}` : nothing}
        </div>
        ${touched && !problem ? html`<div class="keep-right" aria-live="polite">${!p ? html`<span class="spinner"></span>`
          : p.error ? html`<p class="small warn-text">${p.error}</p>` : this._keepWhat(target, edit.tier, p, less)}</div>` : nothing}
        <div class="keep-foot">
          <div class="keep-actions">
            ${touched || place === "list" ? html`<button class="btn primary keep-go" ?disabled=${!ready || !!this._working}
              @click=${() => this._keepSave(place, target, edit.tier, less)}>${less || (edit.tier === undefined && !onlyLonger) ? t("hold_preview") : edit.tier === undefined ? t("settings_save") : label}</button>` : nothing}
            ${place === "list" || touched ? html`<button class="btn" @click=${() => this._keepClose(place)}>${t("cancel")}</button>` : nothing}
            ${place === "list" && entity ? html`<button class="linklike small" @click=${() => this._openDetail(target.row.entity_id)}>${t("hold_details")}</button>` : nothing}
          </div>
          ${ready && !less && this._isLonger(edit.tier || "") ? html`<p class="muted small">${t("hold_note", { tier: said === t("hold_mixed") ? this._keepLabel("default") : said })}</p>` : nothing}
          ${ready && this._handStepFor(tierDays(edit.tier || "") || 0) ? html`<p class="small hand-next">${t("hand_next")}</p>` : nothing}
        </div>
      </div>`;
    }

    /** What the choice does, as sentences; then the size of the database. */
    _keepWhat(target, tier, p, less) {
      const t = this.t;
      const n = (v) => number(v, this.lang);
      const line = (icon, text, ...subs) => html`<li><ha-icon icon=${icon}></ha-icon><div><div>${text}</div>
        ${subs.filter(Boolean).map((s) => html`<div class="muted small">${s}</div>`)}</div></li>`;
      const grows = target.kind === "entity" ? p.grows || 0 : (p.forecast?.after ?? 0) - (p.forecast?.before ?? 0);
      const goes = (p.bytes || 0) + (p.archived?.bytes || 0);
      const lines = target.kind === "entity" ? nothing : html`
        ${tier === null || !p.entities ? nothing : line("mdi:check", t(tier === "excluded" || tier === "drop" ? `hold_stay_${tier}` : "hold_stay", { n: n(p.entities), tier: this._keepLabel(tier) }), t("hold_stay_later"),
          ...(p.shorter || []).map((x) => t("hold_shorter", { count: n(x.entities), name: this._ruleName(x.rule), tier: this._keepLabel(x.tier) })))}
        ${tier === null ? line("mdi:check", t("group_rule_remove_body")) : nothing}
        ${(p.longer || []).map((x) => line("mdi:arrow-right", t("hold_longer_there", { n: n(x.entities), name: this._ruleName(x.rule), tier: this._keepLabel(x.tier) })))}
        ${p.own?.length && tier !== null ? line("mdi:arrow-right", t("hold_own_times", { n: n(p.own.length) }), ...this._ownTimes(p.own)) : nothing}
        ${p.protected?.length ? line("mdi:shield-outline", t("group_rule_protected", { n: n(p.protected.length) })) : nothing}
        ${p.waiting?.length ? line("mdi:timer-sand", t("group_rule_waiting", { n: n(p.waiting.length) })) : nothing}`;
      return html`<ul class="keep-lines">${lines}${less && goes ? line("mdi:history", t("hold_frees", { bytes: bytes(goes, this.lang) })) : nothing}</ul>
        ${this._keepSize(grows)}`;
    }

    /** "Fridge (2): 90 days" for the entities that have a more exact time: at most four lines. */
    _ownTimes(ids) {
      const by = new Map();
      for (const id of ids) {
        const row = this._rowById(id);
        if (!row) continue;
        const own = this._ownTier(row);
        const device = own === null && row.group?.rule.startsWith("device:");
        const name = device ? row.device : row.name || id;
        const tier = own ?? row.group?.tier ?? "default";
        const key = device ? row.group.rule : id;
        const x = by.get(key) || { name, tier, n: 0, device };
        x.n += 1;
        by.set(key, x);
      }
      const all = [...by.values()].map((x) => `${x.name}${x.device ? ` (${x.n})` : ""}: ${this._keepLabel(x.tier)}`);
      return all.length > 4 ? [...all.slice(0, 3), this.t("apply_more", { n: number(all.length - 3, this.lang) })] : all;
    }

    /** The database today and with this in the long run; nothing where it hardly changes. */
    _keepSize(grows) {
      const now = this._outlook?.now ?? this._overview?.data?.database?.size ?? 0;
      if (!now || grows < 1024 * 1024) return nothing;
      const t = this.t;
      const size = (v) => bytes(v, this.lang);
      const most = (now + grows) * 1.1;
      return html`<div class="keep-size"><div class="bar" aria-hidden="true"><i style="width:${(now / most) * 100}%"></i><i class="more" style="width:${(grows / most) * 100}%"></i></div>
        <div class="small"><span>${t("hold_db_now")} <b>${size(now)}</b></span><span>${t("hold_db_then")} <b>${size(now + grows)}</b></span></div></div>`;
    }

    // ------------------------------------------------------------ saving

    async _keepSave(place, target, tier, less) {
      if (target.kind === "entity") await this._setOwn([target.row], tier ?? "default", { ask: less });
      else if (less) await this._askGroupRule(target.key, target.name, tier);
      else await this._saveGroupRule(target, tier);
      // the preview is open: the field stays until it is answered
      if (!this._dialog || this._dialog.info) this._keepClose(place);
    }

    /** A rule that keeps more: in force at once, with the way back in the message. */
    async _saveGroupRule(target, tier) {
      const before = target.own;
      const back = async () => {
        // some of it may have grown old meanwhile: then the preview asks
        const p = await this._ws("group_rule", { key: target.key, tier: before, dry_run: true }).catch(() => null);
        if (!p || p.deletes || p.archived) return this._askGroupRule(target.key, target.name, before);
        return this._saveRule("group_rule", { key: target.key, tier: before, expect: [] }, before);
      };
      await this._saveRule("group_rule", { key: target.key, tier, expect: [] }, tier, {
        text: tier === null ? this.t("group_rule_removed") : this.t("hold_saved", { name: target.name, tier: this._keepLabel(tier) }),
        undo: { label: this.t("undo_button"), run: back },
      });
    }

    /** What an own time means for the commands: a tier, or not recorded. */
    _ownPayload(rows, value) {
      const retention = {};
      const excluded = {};
      for (const row of rows) {
        if (value === "excluded") excluded[row.entity_id] = true;
        else {
          if (row.excluded) excluded[row.entity_id] = false;
          if (value !== row.tier) retention[row.entity_id] = value;
        }
      }
      return { retention, excluded };
    }

    /** A time of their own for these entities, everywhere the same: more at once, less after the preview. */
    async _setOwn(rows, value, { ask = false } = {}) {
      const changed = rows.filter((r) => !r.excluded_by_yaml && value !== this._original(r));
      // chosen by hand: what was planned for them is answered
      const planned = new Map(this._draft);
      for (const r of rows) planned.delete(r.entity_id);
      if (planned.size !== this._draft.size) this._draft = planned;
      if (!changed.length) return;
      const to = (r) => (value === "default" ? this._withoutOwn(r) : value);
      const less = ask || changed.some((r) => this._keepsMore(to(r), this._nowTier(r)));
      const before = new Map(changed.map((r) => [r.entity_id, this._original(r)]));
      const back = async () => {
        const rowsNow = [...before.keys()].map((id) => this._rowById(id)).filter(Boolean);
        await this._applyChanges(new Map(rowsNow.map((row) => [row.entity_id, { value: before.get(row.entity_id), row }])), { ask: false });
      };
      const name = changed.length === 1 ? changed[0].name || changed[0].entity_id : this.t("hold_entities", { n: number(changed.length, this.lang) });
      await this._applyChanges(new Map(changed.map((row) => [row.entity_id, { value, row }])), {
        ask: less || changed.length >= TYPED_FROM,
        // several without a time of their own: each follows its own rule, there is no one number to name
        text: value === "default" && changed.length > 1 ? this.t("hold_follow", { name })
          : this.t("hold_saved", { name, tier: this._keepLabel(value === "default" ? this._withoutOwn(changed[0]) : value) }),
        undo: { label: this.t("undo_button"), run: back },
      });
    }
  };
