// What all pages of the panel share: the overview, the entities, the health checks, what
// runs now and the open dialog. The panel reads them as `_overview`, `_entities`, `_health`,
// `_working` and `_dialog`; only the methods here change them, so each change has one name to
// look for. The type check refuses an assignment anywhere else (panel.d.ts: readonly).

/**
 * @typedef {import("./api.js").Commands} Commands
 * @typedef {import("./panel.js").Dialog} Dialog
 */

export class PanelState {
  /** @type {{ requestUpdate: (name: string, old: unknown) => void }} */
  #panel;

  /** @type {Commands["overview"]} */
  #overview;

  /** @type {Commands["entities"]} */
  #entities;

  /** @type {Commands["health"]} */
  #health;

  /** @type {string | null} */
  #working = null;

  /** @type {Dialog} */
  #dialog;

  constructor(panel) {
    this.#panel = panel;
  }

  get overview() {
    return this.#overview;
  }

  get entities() {
    return this.#entities;
  }

  get health() {
    return this.#health;
  }

  get working() {
    return this.#working;
  }

  get dialog() {
    return this.#dialog;
  }

  /** The backend answered. */
  setOverview(answer) {
    const old = this.#overview;
    this.#overview = answer;
    this.#panel.requestUpdate("_overview", old);
  }

  setEntities(answer) {
    const old = this.#entities;
    this.#entities = answer;
    this.#panel.requestUpdate("_entities", old);
  }

  setHealth(answer) {
    const old = this.#health;
    this.#health = answer;
    this.#panel.requestUpdate("_health", old);
  }

  /**
   * An action starts: the buttons wait, and the one it began with shows it.
   * @param {string} what
   */
  begin(what) {
    const old = this.#working;
    this.#working = what;
    this.#panel.requestUpdate("_working", old);
  }

  /** It is over, whether it went well or not. */
  end() {
    const old = this.#working;
    this.#working = null;
    this.#panel.requestUpdate("_working", old);
  }

  /**
   * Open a dialog, or put another one in its place.
   * @param {Dialog} dialog
   */
  ask(dialog) {
    const old = this.#dialog;
    this.#dialog = dialog;
    this.#panel.requestUpdate("_dialog", old);
  }

  /**
   * The open dialog stays, with something else about it: its button waits, for example.
   * @param {Partial<Dialog>} part
   */
  change(part) {
    this.ask({ ...this.#dialog, ...part });
  }

  close() {
    this.ask(undefined);
  }
}
