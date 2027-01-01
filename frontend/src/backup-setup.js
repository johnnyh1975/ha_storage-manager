// Setting up Home Assistant's own backups from a finding: a place off this
// device, the daily schedule, the database. Storage Manager changes the same
// settings as Home Assistant's backup page, with the same commands, after a
// dialog that says what changes. A new place is set up in Home Assistant's own
// dialog: addresses and passwords never pass through here.
import { html, nothing } from "lit";

// place -> where Home Assistant sets it up. `needs`: only with that component
// (network storage belongs to the Supervisor). `steps`: something to read first.
const add = (domain) => `/config/integrations/dashboard/add?domain=${domain}`;
const PLACES = [
  { key: "nextcloud", name: "Nextcloud", icon: "mdi:cloud-outline", path: add("webdav"), steps: true },
  { key: "nas", icon: "mdi:nas", path: "/config/storage", needs: "hassio", steps: true },
  { key: "synology", name: "Synology NAS", icon: "mdi:nas", path: add("synology_dsm") },
  { key: "google", name: "Google Drive", icon: "mdi:google-drive", path: add("google_drive") },
  { key: "onedrive", name: "OneDrive", icon: "mdi:microsoft-onedrive", path: add("onedrive") },
  { key: "dropbox", name: "Dropbox", icon: "mdi:dropbox", path: add("dropbox") },
  { key: "link", name: "Home Assistant Link", icon: "mdi:home-assistant", path: "/config/cloud", needs: "cloud" },
  { key: "webdav", icon: "mdi:server-network", path: add("webdav") },
  { key: "sftp", name: "SFTP", icon: "mdi:console-network-outline", path: add("sftp_storage") },
  { key: "other", icon: "mdi:dots-horizontal", path: "/config/backup/settings" },
];
const LOCAL = new Set(["hassio.local", "backup.local"]);
const FIXED_HERE = new Set(["schedule", "offsite", "database_included"]);

/** @param {typeof import("./panel.js").PanelBase} Base */
export const BackupSetup = (Base) =>
  class extends Base {
    /** What Home Assistant's backup page is set to; null when it cannot be read. */
    async _readBackupSetup() {
      try {
        const [{ config }, { agents }] = await Promise.all([
          this.hass.callWS({ type: "backup/config/info" }),
          this.hass.callWS({ type: "backup/agents/info" }),
        ]);
        // the answer also holds the encryption key: it is not kept
        return {
          configured: config.automatic_backups_configured === true,
          recurrence: config.schedule.recurrence,
          used: [...config.create_backup.agent_ids],
          database: config.create_backup.include_database === true,
          allApps: config.create_backup.include_all_addons === true,
          apps: config.create_backup.include_addons || [],
          folders: config.create_backup.include_folders || [],
          agents: agents.map((a) => ({ id: a.agent_id, name: a.name })),
          retention: config.retention || null,
          own: Object.fromEntries(Object.entries(config.agents || {}).map(([id, a]) => [id, a.retention || null])),
        };
      } catch {
        // an older or newer Home Assistant: the buttons open its page instead
        return null;
      }
    }

    /** Read only when a finding could be settled with it. */
    async _loadBackupSetup() {
      const checks = this._health?.backups?.checks || [];
      const wanted = checks.some((c) => (FIXED_HERE.has(c.key) && c.status === "warning" && !c.hidden) || c.values?.places); // the names of the places
      this._backupSetup = wanted ? await this._readBackupSetup() : null;
    }

    _setupAgentName(agent) {
      const kind = this._agentName(agent.id);
      return LOCAL.has(agent.id) || !agent.name || agent.name.toLowerCase() === kind.toLowerCase() ? kind : `${kind} (${agent.name})`;
    }

    /** The button that settles a finding here, or null for the link to Home Assistant's page. */
    _setupAction(check) {
      const t = this.t;
      const s = this._backupSetup;
      const button = (key, action) => html`<button class="btn" ?disabled=${!!this._working} @click=${action}>${t(key)}</button>`;
      if (check.status !== "warning") return null;
      if (check.key === "offsite") {
        // copies no longer arrive at a place in use: its settings, not one more place
        const locations = () => button("backup_open_locations", () => this._navigate("/config/backup/settings"));
        if (check.values?.stale) return locations();
        const away = (s?.agents || []).filter((a) => !LOCAL.has(a.id));
        const free = away.filter((a) => !s.used.includes(a.id));
        if (s?.configured && free.length) return button("setup_use_place", () => this._askUsePlace(free));
        // a place is in use: what is missing is a backup there ("Back up now" is at the top)
        if (s?.configured && s.recurrence !== "never" && away.length) return locations();
        if (s && !s.configured && away.length) return button("setup_first", () => this._askFirstSetup(away));
        return button("setup_place", () => this._showPlaces());
      }
      // without Home Assistant's own first setup there is no encryption key and
      // no emergency kit yet: that belongs to its page
      if (!s?.configured) return null;
      if (check.key === "schedule") return button("setup_daily", () => this._askDaily());
      if (check.key === "database_included") return check.values?.elsewhere ? null : button("setup_database", () => this._askDatabase(check.values?.addon));
      return null;
    }

    async _applyBackupSetup(changes, done, { thenBackup = false } = {}) {
      this._working = "backup_setup";
      try {
        await this.hass.callWS({ type: "backup/config/update", ...changes });
        this._showToast(this.t(done));
      } catch (err) {
        this._showToast(this._errorText(err));
        return;
      } finally {
        this._working = null;
      }
      await Promise.all([this._loadHealth(true), this._loadRetention()]);
      if (thenBackup) this._confirmBackupNow();
    }

    _askDaily() {
      const t = this.t;
      const s = this._backupSetup || this._retention;
      const { database_possible: possible, database_addon: addon } = this._small || {};
      const has = possible === false || (addon ? s.allApps || s.apps.includes(addon) : s.database);
      const names = s.used.map((id) => this._setupAgentName(s.agents.find((a) => a.id === id) || { id })).join(", ");
      this._dialog = {
        title: t("setup_daily"),
        body: html`<p>${t("setup_daily_text")}</p>
          <p>${names ? t("setup_daily_places", { places: names }) : html`<span class="warn-text">${t("setup_daily_no_place")}</span>`}</p>
          ${has ? nothing : html`<p>${t("setup_daily_database")}</p>`}`,
        confirm: t("setup_daily_confirm"),
        disabled: !names,
        action: async () => {
          const create = has ? undefined : await this._databaseChange(addon);
          if (create !== null) await this._applyBackupSetup({ schedule: { recurrence: "daily" }, ...(create ? { create_backup: create } : {}) }, "setup_daily_done");
        },
      };
    }

    /** A place is there, but Home Assistant's own first setup (key, emergency kit) is not done. */
    _askFirstSetup(away) {
      const t = this.t;
      this._dialog = {
        title: t("setup_first"),
        body: html`<p>${t("setup_first_text", { place: away.map((a) => this._setupAgentName(a)).join(", ") })}</p>`,
        confirm: t("setup_open"),
        action: () => this._navigate("/config/backup"),
      };
    }

    /** Home Assistant's switch for its own database file; a database app is in as an app. */
    async _databaseChange(addon) {
      if (!addon) return { include_database: true };
      // the apps as they are now: one chosen elsewhere meanwhile must stay
      const now = await this._readBackupSetup();
      if (!now) {
        this._showToast(this.t("plan_daily_unknown"));
        return null;
      }
      return { include_addons: [...new Set([...now.apps, addon])] };
    }

    _askDatabase(addon) {
      const t = this.t;
      this._dialog = {
        title: t("setup_database"),
        body: html`<p>${t("setup_database_text")}</p>`,
        confirm: t("setup_database"),
        action: async () => {
          const create = await this._databaseChange(addon);
          if (create) await this._applyBackupSetup({ create_backup: create }, "setup_database_done");
        },
      };
    }

    _askUsePlace(free) {
      const t = this.t;
      const off = (this._backupSetup || this._retention).recurrence === "never";
      this._setupPick = free[0].id;
      // daily backups by default only when nothing else makes backups
      this._setupDaily = off && (this._health?.backups?.checks || []).some((c) => c.key === "schedule" && c.status === "warning");
      this._dialog = {
        title: t("setup_use_place"),
        body: () => html`<p>${t("setup_use_text")}</p>
          <fieldset class="move-pick">
            <legend class="small">${t("setup_use_pick")}</legend>
            ${free.map((a) => html`<label>
              <input type="radio" name="setup-place" .checked=${this._setupPick === a.id} @change=${() => (this._setupPick = a.id)} />
              <span>${this._setupAgentName(a)}</span></label>`)}
          </fieldset>
          ${off
            ? html`<label class="setup-daily"><input type="checkbox" .checked=${this._setupDaily} @change=${(e) => (this._setupDaily = e.target.checked)} />
                <span>${t("setup_use_daily")}</span></label>`
            : nothing}
          <p class="muted small">${t("setup_use_key")}</p>
          <button class="linklike small" @click=${() => this._showPlaces()}>${t("setup_other_place")}</button>`,
        confirm: t("setup_use_confirm"),
        action: async () => {
          // as it is now, not as it was when the page was opened: nobody
          // else's place may get lost
          const now = await this._readBackupSetup();
          if (!now) {
            this._showToast(t("setup_failed"));
            return;
          }
          await this._applyBackupSetup(
            {
              create_backup: { agent_ids: [...new Set([...now.used, this._setupPick])] },
              ...(this._setupDaily && now.recurrence === "never" ? { schedule: { recurrence: "daily" } } : {}),
            },
            "setup_use_done",
            { thenBackup: true }
          );
        },
      };
    }

    async _loadRetention() {
      this._retention = await this._readBackupSetup();
    }

    /** "the last 3", "7 days", "all": a retention of Home Assistant in words. */
    _retentionText(rule) {
      if (rule?.copies) return this.t("ret_copies", { n: rule.copies });
      if (rule?.days) return this.t("ret_days", { n: rule.days });
      return this.t("ret_all");
    }

    _askRetention(id, name) {
      const t = this.t;
      const s = this._retention;
      const own = s.own[id];
      // with one location there are no others to be like: the common rule is its rule
      const alone = s.used.length === 1 && !own;
      const rule = own || (alone ? s.retention : null);
      this._retentionPick = { kind: !rule && !alone ? "same" : rule?.copies || rule?.days ? "number" : "all", copies: rule?.copies || s.retention?.copies || 7 };
      // what the chosen number would delete here: Home Assistant's own list, with every location
      this._retentionList = null;
      this.hass.callWS({ type: "backup/info" }).then(
        ({ backups }) => (this._retentionList = backups.filter((b) => b.with_automatic_settings && b.agents?.[id]).map((b) => Date.parse(b.date)).sort((a, b) => b - a)),
        () => (this._retentionList = null) // no preview then; the text below still says what happens
      );
      const goes = () => {
        const { kind, copies } = this._retentionPick;
        const list = this._retentionList;
        const r = kind === "same" ? s.retention : kind === "number" ? { copies } : null;
        if (!list || !r) return 0;
        if (r.copies) return Math.max(0, list.length + 1 - r.copies);
        return r.days ? list.filter((at) => at < Date.now() - r.days * 86400000).length : 0;
      };
      const set = (change) => {
        this._retentionPick = { ...this._retentionPick, ...change };
        const { kind, copies } = this._retentionPick;
        this._dialog = { ...this._dialog, disabled: kind === "number" && !(Number.isInteger(copies) && copies >= 1 && copies <= 999) };
      };
      const option = (kind, text) => html`<label>
        <input type="radio" name="retention" .checked=${this._retentionPick.kind === kind} @change=${() => set({ kind })} /><span>${text}</span></label>`;
      const rotates = LOCAL.has(id) && this._overview?.options?.backup_rotation;
      this._dialog = {
        title: name,
        body: () => html`<fieldset class="move-pick">
            <legend class="small">${t("ret_title")}</legend>
            ${alone ? nothing : option("same", t("ret_same", { rule: this._retentionText(s.retention) }))}
            ${option("number", t("ret_number"))}
            ${option("all", t("ret_keep_all"))}
          </fieldset>
          ${this._retentionPick.kind === "number"
            ? html`<label class="small-field"><span>${t("ret_number_label")}</span>
                <input type="number" inputmode="numeric" min="1" max="999" .value=${String(this._retentionPick.copies)}
                  @input=${(e) => set({ copies: Number(e.target.value) })} /></label>`
            : nothing}
          <div aria-live="polite">${goes() ? html`<p class="small"><b>${t("ret_goes", { n: goes() })}</b></p>` : nothing}</div>
          ${this._retentionPick.kind === "all" ? nothing : html`<p class="small">${t("ret_consent")}</p>`}
          ${rotates ? html`<p class="muted small">${t("ret_rotation")}</p>` : nothing}`,
        confirm: t("settings_save"),
        action: async () => {
          const { kind, copies } = this._retentionPick;
          const retention = kind === "same" ? null : { copies: kind === "number" ? copies : null, days: null };
          await this._applyBackupSetup(alone ? { retention } : { agents: { [id]: { retention } } }, "ret_done");
        },
      };
    }

    /** Which place: opens Home Assistant's own setup for it. */
    _showPlaces() {
      const t = this.t;
      const loaded = this.hass?.config?.components || [];
      const places = PLACES.filter((p) => !p.needs || loaded.includes(p.needs));
      const open = (path) => {
        this._dialog = undefined;
        this._navigate(path);
      };
      const name = (p) => p.name || t(`setup_place_${p.key}`);
      const steps = (p) => {
        this._dialog = {
          title: name(p),
          body: html`<ol class="setup-steps">${[1, 2, 3].map((n) => html`<li>${t(`setup_${p.key}_${n}`)}</li>`)}</ol>
            <p class="muted small">${t("setup_back")}</p>`,
          confirm: t("setup_open"),
          action: () => open(p.path),
        };
      };
      this._dialog = {
        title: t("setup_place"),
        body: html`<p>${t("setup_place_text")}</p>
          <ul class="setup-places">${places.map((p) => html`<li><button class="btn" @click=${() => (p.steps ? steps(p) : open(p.path))}>
            <ha-icon icon=${p.icon} aria-hidden="true"></ha-icon>${name(p)}</button></li>`)}</ul>
          <p class="muted small">${t("setup_back")}</p>`,
        info: true,
        close: t("cancel"),
      };
    }
  };
