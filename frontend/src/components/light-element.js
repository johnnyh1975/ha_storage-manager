// Base for the panel's components.
//
// The components render into the panel's own shadow root (no shadow root of
// their own): the panel's styles apply to them, and the panel finds their
// elements with its querySelector for focus handling. `host` is the panel:
// texts, the WebSocket and shared state (busy, toast) come from it.
import { LitElement } from "lit";

const Base = /** @type {typeof import("../panel.js").ComponentBase} */ (/** @type {unknown} */ (LitElement));

export class LightElement extends Base {
  /** @type {Record<string, object>} */
  static properties = { host: { attribute: false } };

  createRenderRoot() {
    return this;
  }

  get t() {
    return this.host.t;
  }

  get lang() {
    return this.host.lang;
  }
}
