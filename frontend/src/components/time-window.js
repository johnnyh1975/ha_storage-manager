// Time window: which entities and events wrote in a chosen period.
//
// A Lit reactive controller, not an element: the window is shown in three
// places of the Database tab (the chips under the effect chart, the
// selection in the chart and the result after the jump bar). The controller
// owns the state; the panel calls its render parts where they belong.
import { html, nothing } from "lit";
import { bytes, number, dateTime, wallClock, fromWallClock } from "../format.js";

export class TimeWindow {
  constructor(host) {
    this.host = host;
    // { start, end, loading } or the writers answer plus start/end
    this.value = undefined;
    // [from, to] while dragging in the chart
    this.drag = null;
    this.custom = false;
    host.addController(this);
  }

  hostConnected() {}

  _set(changes) {
    Object.assign(this, changes);
    this.host.requestUpdate();
  }

  async load(start, end) {
    this._set({ value: { start, end, loading: true } });
    try {
      this._set({ value: { ...(await this.host._ws("writers", { start, end })), loading: false } });
    } catch (err) {
      this._set({ value: undefined });
      this.host._showToast(this.host._errorText(err));
    }
  }

  close() {
    this._set({ value: undefined });
  }

  /** The chart's selection: the drag in progress or the loaded window. */
  selection() {
    return this.drag || (this.value ? [this.value.start, this.value.end] : null);
  }

  /** Pointer handlers for the chart; toTime maps an event to a time. */
  pointer(toTime) {
    return {
      down: (ev) => {
        ev.currentTarget.setPointerCapture?.(ev.pointerId);
        const a = toTime(ev);
        this._set({ drag: [a, a] });
      },
      move: (ev) => {
        if (this.drag) this._set({ drag: [this.drag[0], toTime(ev)] });
      },
      up: () => {
        const d = this.drag;
        this._set({ drag: null });
        if (d && Math.abs(d[1] - d[0]) > 60) this.load(Math.min(...d), Math.max(...d));
      },
    };
  }

  renderBar() {
    const t = this.host.t;
    const now = Date.now() / 1000;
    /** @type {[string, number][]} */
    const quick = [["24h", 86400], ["7d", 7 * 86400]];
    return html`<div class="window-bar">
        <span class="muted small">${t("window_hint")}</span>
        <span class="spacer"></span>
        ${quick.map(([k, s]) => html`<button class="chip" @click=${() => this.load(now - s, now)}>${t(`window_${k}`)}</button>`)}
        <button class="chip" aria-expanded=${this.custom ? "true" : "false"}
          @click=${() => this._set({ custom: !this.custom })}>${t("window_custom")}</button>
      </div>
      ${this.custom ? this._renderForm(now) : nothing}`;
  }

  _renderForm(now) {
    // the same as dragging in the chart, for the keyboard and exact times
    const t = this.host.t;
    // in the time zone the panel shows times in (the server's, if the
    // profile says so), like the title of the result
    const local = wallClock;
    const submit = (ev) => {
      ev.preventDefault();
      const form = new FormData(ev.target);
      const start = fromWallClock(form.get("from"));
      const end = fromWallClock(form.get("to"));
      if (!(start < end)) {
        this.host._showToast(t("window_order"));
        return;
      }
      this.load(start, end);
    };
    return html`<form class="window-form" @submit=${submit}>
      <label>${t("window_from")}<input type="datetime-local" name="from" required .value=${local(this.value?.start ?? now - 86400)} /></label>
      <label>${t("window_to")}<input type="datetime-local" name="to" required .value=${local(this.value?.end ?? now)} /></label>
      <button class="btn" type="submit">${t("window_show")}</button>
    </form>`;
  }

  renderResult() {
    const { t, lang } = this.host;
    const w = this.value;
    if (!w) return nothing;
    const row = (label, sub, rows, size) => html`<div class="list-row">
        <div>${label}${sub ? html`<div class="muted small">${sub}</div>` : nothing}</div>
        <div class="num small">${t("window_rows", { n: number(rows, lang) })}</div>
        <div class="num"><b>${size ? bytes(size, lang) : "–"}</b></div></div>`;
    return html`<div class="card window-result" id="sec-window" tabindex="-1">
      <div class="row">
        <h2 style="margin:0">${t("window_title", { from: dateTime(w.start, lang), to: dateTime(w.end, lang) })}</h2>
        <span class="spacer"></span>
        <button class="btn" @click=${() => this.close()}>${t("window_close")}</button>
      </div>
      ${w.loading
        ? html`<div class="center"><span class="spinner"></span></div>`
        : html`
          ${w.complete_from && w.start < w.complete_from ? html`<p class="muted small">${t("window_partial", { date: dateTime(w.complete_from, lang) })}</p>` : nothing}
          ${w.states.length === 0 && w.events.length === 0 ? html`<p class="muted">${t("window_none")}</p>` : nothing}
          ${w.states.length ? html`<h3 class="sub">${t("window_entities")}</h3>` : nothing}
          ${w.states.map((x) => row(html`<button class="linklike" @click=${() => this.host._openDetail(x.entity_id)}>${x.name}</button>`, x.entity_id, x.rows, x.bytes))}
          ${w.events.length ? html`<h3 class="sub">${t("window_events")}</h3>` : nothing}
          ${w.events.map((x) => row(html`<code>${x.event_type}</code>`, null, x.rows, x.bytes))}`}
    </div>`;
  }
}
