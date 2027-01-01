// What the panel's sections share, for the type check only (tsconfig.json).
//
// Each section is a mixin: a part of one large class. Here stands what more than one of
// them uses, and everything that holds an answer of the backend. Anything else is known by
// its name only: scripts/check-fields.mjs refuses a field or method nobody sets.
import type { LitElement, TemplateResult } from "lit";
import type { Commands } from "./api.js";

type Maybe<T> = T | null | undefined;

/** A question or a note over the page. */
export interface Dialog {
  title: string;
  body: unknown;
  /** the text of the button that does it; an `info` has none */
  confirm?: string;
  action?: () => unknown;
  info?: boolean;
  [more: string]: any;
}

export class PanelBase extends LitElement {
  hass: any;
  get t(): (key: string, values?: object) => any;
  get lang(): string;

  /** Ask the backend. */
  _ws<K extends keyof Commands>(type: K, data?: object): Promise<Commands[K]>;

  /** `rescue` changes while old statistics are read; its commands have no types yet */
  _overview: Maybe<Omit<Commands["overview"], "rescue"> & { rescue: any }>;
  _entities: Maybe<Commands["entities"]>;
  _backups: Maybe<Commands["backups"]>;
  _health: Maybe<Commands["health"]>;
  _unused: Maybe<Commands["unused_statistics"]>;
  _dead: Maybe<Commands["dead_entities"]>;
  _switched: Maybe<Commands["switched_off"]>;
  _emergency: Maybe<Commands["emergency_plan"]>;
  _small: Maybe<Commands["small_backups"]>;
  _statsRet: Maybe<Commands["statistics_retention"]>;
  _statsPlan: Maybe<Commands["statistics_age_plan"]>;
  _outlook: Maybe<Commands["outlook"]["outlook"]>;
  _history: Maybe<Commands["history"]>;
  _heat: Maybe<Commands["write_heatmap"]>;
  _includePlan: Maybe<Commands["include_plan"]>;
  _influx: Maybe<Commands["influx_status"]>;
  _influxList: Maybe<Commands["influx_entities"]>;
  _archive: Maybe<Commands["influx_archive"]>;
  _grafana: Maybe<Commands["grafana_status"]>;
  _dialog: Maybe<Dialog>;

  /** the panel's shadow root: what a query finds there is known to the caller only */
  readonly renderRoot: any;

  [name: string]: any;
}

/** The panel's own elements (components/): they show what the panel hands them. */
export class ComponentBase extends LitElement {
  host: PanelBase;
  readonly renderRoot: any;
  [name: string]: any;
}

type Data = Commands["overview"]["data"];
/** Parts of an answer where `|| {}` stands in until it is there. */
export type Backups = Partial<Data["backups"]>;
export type Recorder = Partial<Data["recorder"]>;
export type KeepLonger = Partial<Data["recorder"]["keep_longer"]>;
export type GrafanaFound = Partial<Commands["grafana_status"]["found"]>;
/** A place of the small backups; `gone`: chosen, but not there any more. */
export type Place = Partial<Commands["small_backups"]["places"][number]> & { gone?: boolean };
/** What the preview of a moved statistic shows; `blocked`: why it cannot be moved. */
export type Move = Partial<Commands["move_statistic"]> & { blocked?: string; detail?: unknown };
/** An error with what the history says about the action. */
export type ActionError = Error & { action?: string; details?: any };
