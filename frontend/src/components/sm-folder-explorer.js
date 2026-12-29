// The folder explorer: roots, scans with progress and cancel, a treemap to click into.
//
// Read-only; the scans and the kept results live in the backend. While a
// scan runs, the roots are asked every second for its progress, also when it
// was started elsewhere. `busy` is the panel's running action: one at a time.
// `folder`, the folder on show, and `folders`, the roots, are kept by the
// panel (its `_folder`, `_folders`): they stay when the tab is left, so the
// list shows at once on the way back, and a scan that ends meanwhile still
// lands there. The panel calls `reload()` on every visit of the Files tab.
import { html, nothing, svg } from "lit";
import { LightElement } from "./light-element.js";
import { bytes, number, dateTime, percent } from "../format.js";
import { TM_COLORS, readableOn, squarify } from "../util.js";

export class SmFolderExplorer extends LightElement {
  static properties = {
    busy: { attribute: false },
    folders: { attribute: false },
    folder: { attribute: false },
  };

  reload() {
    return this._loadFolders();
  }

  firstUpdated() {
    // the panel's first visit asks before this element exists: ask here
    if (!this.folders) this._loadFolders();
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    clearInterval(this._scanPoll);
    this._scanPoll = undefined;
  }

  async _loadFolders() {
    try {
      this.host._folders = await this.host._ws("folder_roots");
    } catch (err) {
      this.host._folders = null;
    }
    // a scan started elsewhere (another tab, before a reload) is followed too
    // (not by a list that is no longer shown: it asks again when it is);
    // the answer is read from the panel, the property follows with its render
    const roots = this.host._folders;
    if (roots?.scanning && !this._scanPoll && this.isConnected) {
      this._scanPoll = setInterval(() => this._loadFolders(), 1000);
    } else if (!roots?.scanning && this._scanPoll && this.busy !== "folder_scan") {
      clearInterval(this._scanPoll);
      this._scanPoll = undefined;
    }
  }

  async _scanFolder(root) {
    this.host._working = "folder_scan";
    // the scan answers when it is done; meanwhile the roots carry its progress
    clearInterval(this._scanPoll);
    this._scanPoll = setInterval(() => this._loadFolders(), 1000);
    try {
      this.host._folder = await this.host._ws("folder_scan", { root });
    } catch (err) {
      this.host._showToast(this.host._errorText(err));
    } finally {
      clearInterval(this._scanPoll);
      this._scanPoll = undefined;
      this.host._working = null;
      await this._loadFolders();
    }
  }

  async _cancelScan() {
    try {
      await this.host._ws("folder_scan_cancel");
    } catch (err) {
      this.host._showToast(this.host._errorText(err));
    }
  }

  async _browseFolder(path) {
    try {
      this.host._folder = await this.host._ws("folder_browse", { root: this.folder.root, path });
    } catch (err) {
      this.host._showToast(this.host._errorText(err));
    }
  }

  render() {
    const t = this.t;
    const roots = this.folders?.roots || [];
    if (!roots.length) return nothing;
    const f = this.folder;
    const busy = !!this.busy;
    return html`<div class="card" id="explorer">
      <h2 class="wrap">${t("explorer_title")}</h2>
      <p class="muted small" style="margin-top:0">${t("explorer_hint")}</p>
      <div class="explorer-roots">${roots.map(
        (r) => html`<button class=${f?.root === r.path ? "btn primary" : "btn"} ?disabled=${busy}
          @click=${() => (r.scanned_at && f?.root !== r.path ? this.host._ws("folder_browse", { root: r.path, path: r.path }).then((x) => (this.host._folder = x)) : this._scanFolder(r.path))}>
          ${this._rootLabel(r.path)}${r.size != null ? html` · ${bytes(r.size, this.lang)}` : nothing}</button>`
      )}</div>
      ${this.busy === "folder_scan" || this.folders?.scanning
        ? html`<div class="row scan-progress">
            <span class="muted" role="status">${t("explorer_scanning")}</span>
            ${this.folders?.progress?.items
              ? html`<span class="muted" aria-hidden="true">${t("explorer_scanning_n", { n: number(this.folders.progress.items, this.lang), path: this._rootLabel(this.folders.progress.root) })}</span>`
              : nothing}
            <button class="btn" @click=${() => this._cancelScan()}>${t("explorer_cancel")}</button>
          </div>`
        : nothing}
      ${f ? html`${this._renderFolder(f)}<details class="small muted"><summary>${t("more_about")}</summary>${t("explorer_about")}</details>` : nothing}
    </div>`;
  }

  _rootLabel(path) {
    const root = (this.folders?.roots || []).find((r) => r.path === path);
    return root?.config ? this.t("explorer_config") : path;
  }

  _renderFolder(f) {
    const t = this.t;
    const total = f.size || 0;
    // subfolders to click into; the files right here and the rest as quiet tiles
    const big = f.children.filter((c) => c.size > 0 && c.size / (total || 1) >= 0.005).slice(0, 16);
    const parts = big.map((c) => ({ label: c.name, size: c.size, path: c.path }));
    if (f.own) parts.push({ label: t("explorer_own"), size: f.own, quiet: true });
    const other = total - parts.reduce((a, p) => a + p.size, 0);
    if (other > total * 0.005) parts.push({ label: t("explorer_rest"), size: other, quiet: true });
    return html`
      <div class="crumbs">${f.crumbs.map(
        (c, i) => {
          const name = i === 0 ? this._rootLabel(c.path) : c.name;
          return html`${i ? html`<span class="muted"> / </span>` : nothing}${i === f.crumbs.length - 1
            ? html`<b>${name}</b>`
            : html`<button class="linklike" @click=${() => this._browseFolder(c.path)}>${name}</button>`}`;
        }
      )}</div>
      <p class="muted small">${t("explorer_summary", { size: bytes(total, this.lang), files: number(f.files, this.lang), date: dateTime(f.scanned_at, this.lang) })}
        ${f.partial ? html` <span class="warn-text">${t(f.cancelled ? "explorer_cancelled" : "explorer_partial", { n: number(f.items, this.lang) })}</span>` : nothing}
        ${f.warnings ? html` · ${t("explorer_warnings", { n: f.warnings })}` : nothing}
        <button class="linklike" ?disabled=${!!this.busy} @click=${() => this._scanFolder(f.root)}>${t("explorer_rescan")}</button></p>
      ${this._treemap(parts, total)}
      <div class="explorer">
        <div class="explorer-list">
          ${f.children.length === 0 && !f.own ? html`<p class="muted">${t("explorer_empty")}</p>` : nothing}
          ${f.children.map((c, i) => html`<div class="explorer-row">
              <span class="dot" style=${`background:${i < big.length ? TM_COLORS[i % TM_COLORS.length] : "var(--divider-color)"}`}></span>
              <button class="linklike" @click=${() => this._browseFolder(c.path)}>${c.name}/</button>
              <span class="bar"><span style=${`width:${total ? Math.max((c.size / total) * 100, 0.5) : 0}%`}></span></span>
              <span class="num">${bytes(c.size, this.lang)}</span>
            </div>`)}
          ${f.rest.count ? html`<div class="muted small">${t("explorer_more", { n: f.rest.count, size: bytes(f.rest.size, this.lang) })}</div>` : nothing}
          ${f.own ? html`<div class="explorer-row"><span class="dot" style="background:var(--divider-color)"></span><span>${t("explorer_own")}</span><span></span><span class="num">${bytes(f.own, this.lang)}</span></div>` : nothing}
        </div>
      </div>
      ${f.largest.length
        ? html`<h3 class="sub">${t("explorer_largest")}</h3>${f.largest.map(
            (x) => html`<div class="list-row"><div style="overflow-wrap:anywhere"><code>${x.path}</code></div><div></div><div class="num">${bytes(x.size, this.lang)}</div></div>`
          )}`
        : nothing}`;
  }

  /** The folder as a map: the area is the share, a click opens a subfolder. */
  _treemap(parts, total) {
    if (!total || !parts.length) return nothing;
    const t = this.t;
    const W = this.host?.narrow ? 360 : 640;
    const H = this.host?.narrow ? 300 : 240;
    const rects = squarify(parts.map((p) => ({ p, v: p.size })), 0, 0, W, H);
    const clip = (text, w) => {
      const max = Math.max(3, Math.floor((w - 20) / 7.5));
      return text.length > max ? `${text.slice(0, max - 1)}…` : text;
    };
    return html`<svg class="treemap folder-map" viewBox="0 0 ${W} ${H}" role="group" aria-label=${t("explorer_map")}>
      ${rects.map((r, i) => {
        const color = r.p.quiet ? null : TM_COLORS[i % TM_COLORS.length];
        const label = `${r.p.label}: ${bytes(r.p.size, this.lang)} (${percent(r.p.size / total, this.lang)})`;
        const open = () => r.p.path && this._browseFolder(r.p.path);
        return svg`<g class=${r.p.quiet ? "tm quiet" : "tm"} tabindex=${r.p.path ? "0" : "-1"} role=${r.p.path ? "button" : "img"} aria-label=${label}
          @click=${open} @keydown=${(e) => (e.key === "Enter" || e.key === " ") && (e.preventDefault(), open())}>
          <rect x=${r.x + 2} y=${r.y + 2} width=${Math.max(r.w - 4, 0)} height=${Math.max(r.h - 4, 0)} rx="6" fill=${color || "var(--sm-free)"}><title>${label}</title></rect>
        </g>`;
      })}
      <g class="tm-text" aria-hidden="true">${rects.map((r, i) => {
        if (r.w < 60 || r.h < 30) return nothing;
        const color = r.p.quiet ? null : TM_COLORS[i % TM_COLORS.length];
        const fill = color ? readableOn(color) : "currentColor";
        return svg`<text x=${r.x + 10} y=${r.y + 22} class="tm-label" fill=${fill}>${clip(r.p.label + (r.p.path ? "/" : ""), r.w)}</text>
          ${r.h > 52 ? svg`<text x=${r.x + 10} y=${r.y + r.h - 10} class="tm-sub" fill=${fill}>${bytes(r.p.size, this.lang)}</text>` : nothing}`;
      })}</g>
    </svg>`;
  }

}

if (!customElements.get("sm-folder-explorer")) customElements.define("sm-folder-explorer", SmFolderExplorer);
