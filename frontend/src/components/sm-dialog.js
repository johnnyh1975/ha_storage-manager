// The confirmation dialog: title, body, optional typed confirmation, actions.
//
// `dialog` is { title, body (template or function), confirm, action,
// danger?, disabled?, wait? (why it is disabled), typed?, info?, close?, cancel?, back?, wide?, also? }. `info`: only explains, one button to close (`close`: its label for a button that is not the main action, else OK). Closing sends a `close` event; the panel
// keeps the dialog object, so Escape and the focus handling stay with it.
// `cancel`: another word for Cancel. `back`: what that button (or the one that closes) does, for a dialog that came from another one.
// `wide`: uses more of a wide screen. `also` ({ label, action }): one more button, which leaves the dialog open.
import { html, nothing } from "lit";
import { LightElement } from "./light-element.js";

export class SmDialog extends LightElement {
  static properties = {
    dialog: { attribute: false },
    _typed: { state: true },
  };

  willUpdate(changed) {
    // a new dialog starts with an empty typed confirmation; a tick in the same one keeps what is typed
    const old = changed.get("dialog");
    if (changed.has("dialog") && !(old && this.dialog && old.typed === this.dialog.typed && old.title === this.dialog.title)) this._typed = "";
  }

  /** The button that leaves: to the dialog before this one, else out. */
  _leave() {
    const { back } = this.dialog;
    this._close();
    back?.();
  }

  _close() {
    this.dispatchEvent(new CustomEvent("close"));
  }

  render() {
    const d = this.dialog;
    if (!d) return nothing;
    const t = this.t;
    // one step at a time: the tick, then the number below it
    const wait = d.disabled && d.wait ? d.wait : d.typed && this._typed !== String(d.typed) ? t("typed_wait", { n: d.typed }) : "";
    return html`<div class="scrim" @click=${(e) => e.target === e.currentTarget && this._close()}>
      <div class=${d.wide ? "dialog wide" : "dialog"} role="dialog" tabindex="-1" aria-modal="true" aria-labelledby="dialog-title">
        <h2 id="dialog-title">${d.title}</h2>
        ${typeof d.body === "function" ? d.body() : d.body}
        ${d.typed
          ? html`<label class="typed">${t(d.typedText || "typed_confirm", { n: d.typed })}
              <input type="text" inputmode="numeric" .value=${this._typed || ""}
                @input=${(e) => (this._typed = e.target.value.trim())} /></label>`
          : nothing}
        <div class="actions">
          ${wait ? html`<p class="muted small typed-wait" id="typed-wait" role="status">${wait}</p>` : nothing}
          ${d.also ? html`<button class="btn" @click=${() => d.also.action()}>${d.also.label}</button>` : nothing}
          ${d.info
            ? html`<button class=${d.close ? "btn" : "btn primary"} @click=${() => this._leave()}>${d.close || t("ok")}</button>`
            : html`<button class="btn" @click=${() => this._leave()}>${d.cancel || t("cancel")}</button>
          <button class=${d.danger ? "btn primary danger" : "btn primary"}
            ?disabled=${!!d.disabled || (d.typed && this._typed !== String(d.typed))}
            aria-describedby=${wait ? "typed-wait" : nothing}
            @click=${() => { this._close(); d.action(); }}>${d.confirm}</button>`}
        </div>
      </div>
    </div>`;
  }
}

if (!customElements.get("sm-dialog")) customElements.define("sm-dialog", SmDialog);
