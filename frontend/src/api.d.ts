// Made by scripts/generate_panel_types.py from the types in Python. Do not edit.

/** What each command (`storage_manager/…`) answers. */
export interface Commands {
  ack_writers: PanelTypesAcknowledged;
  analyze: PanelTypesAnalyzed;
  apply: PanelTypesDraftApplied;
  apply_preview: PanelTypesDraftShown;
  attest: HealthHealth;
  attribute_template: EntityListTemplate;
  backups: PanelTypesBackupsShown;
  check_integrity: SafetyChecked;
  clean: CleanupCleaned;
  db_storage_preview: DbStorageImportPreview;
  dead_entities: DeadListed;
  disable_dead: DeadDisableResult;
  dismiss: PanelTypesDismissed;
  emergency_plan: EmergencyPlan;
  enable_dead: DeadEnableResult;
  entities: EntityListListing;
  entity_detail: EntityListDetail;
  event_retention: EventRetentionEventRule;
  folder_browse: ExplorerFolder;
  folder_roots: FolderExplorerRoots;
  folder_scan: ExplorerFolder;
  folder_scan_cancel: FolderExplorerCancelled;
  grafana_probe: NetworkSearchNear;
  grafana_remove: GrafanaStatus;
  grafana_setup: GrafanaStatus;
  grafana_status: GrafanaStatus;
  group_rule: GroupRulesRulePreview;
  gui_recorder_preview: GuiRecorderImportGuiRecorder;
  health: HealthHealth;
  hide_check: HealthHealth;
  hide_unseen: EntityListHidden;
  history: PanelTypesHistory;
  import_db_storage: DbStorageImportImported;
  import_gui_recorder: GuiRecorderImportImported;
  include_plan: IncludeAssistantPlan;
  influx_along: InfluxPickListed;
  influx_archive: InfluxArchiveListed;
  influx_archive_shorten: InfluxArchivePreview | InfluxArchiveStatus;
  influx_archive_switch: InfluxArchiveStatus;
  influx_check: InfluxTypesStatus;
  influx_choose: InfluxTypesChoiceCount | InfluxTypesStatus;
  influx_copy: InfluxTypesStatus;
  influx_entities: InfluxPickListed;
  influx_keep: InfluxKeepKeepPreview | InfluxTypesStatus;
  influx_probe: InfluxSetupProbe;
  influx_refused: InfluxTypesStatus;
  influx_setup: InfluxTypesStatus;
  influx_sparse: InfluxTypesStatus;
  influx_status: InfluxTypesStatus;
  influx_switch: InfluxPickListed;
  keep_backup: PanelTypesBackupsShown;
  keep_files: CleanupKeptFiles;
  keep_lapsed: PanelTypesOk;
  kind_rules: PanelTypesKindRules;
  lean_template_remove: LeanTemplatesRemoved;
  lean_template_setup: LeanTemplatesSetUp;
  meter_jump: MeterJumpsPreview;
  meter_jump_correct: MeterJumpsCorrected;
  meter_jump_hide: HealthHealth;
  migration_seen: PanelTypesOk;
  move_statistic: StatisticMovePreview;
  network_search: NetworkSearchSearch;
  orphans: FindingsOrphans;
  outlook: PanelTypesOutlookAnswer;
  overview: PanelTypesPage;
  preview: CleanupPreview;
  raw_rows: EntityListPage;
  refresh: PanelTypesOk;
  remove_exclusion_orphans: RecorderSettingsOrphansRemoved;
  rescue_assign: RescuePreview;
  rescue_preview: RescuePreview;
  rescue_sources: RescueSourcesSources;
  rescue_statistics: RescueBrought;
  rescue_status: RescueWaiting;
  rescue_stop: RescueWaiting;
  rescue_successors: PanelTypesSuccessors;
  retention_whatif: PanelTypesWhatIfs;
  settings: RecorderSettingsSettingsApplied;
  settings_export: SettingsCopyExport;
  settings_load: SettingsCopyLoaded;
  settings_preview: SettingsCopyPreview;
  settings_states: SettingsCopyStates;
  small_backups: SmallBackupsCountedStatus;
  small_backups_run: SmallBackupsCountedStatus;
  small_backups_set: SmallBackupsCountedStatus;
  statistic_forever: StatisticsAgeStatus;
  statistic_successors: StatisticMoveSuccessors;
  statistics_age_plan: StatisticsAgeSummary;
  statistics_on: UnusedStatisticsSwitchedOn;
  statistics_retention: StatisticsAgeStatus;
  stop_analysis: PanelTypesStopping;
  switched_off: SwitchedOffListed;
  thinning_preview: ThinningPreview;
  thinning_set: ThinningPreview;
  undo: UndoServiceUndone;
  undo_preview: UndoServicePreview;
  unused_statistics: UnusedStatisticsListed;
  watch_dismiss: PanelTypesWatchDismissed;
  watch_enable: DeadEnableResult;
  write_heatmap: WriteHeatmapHeatmap;
  writers: EntityListPeriod;
}

export interface ActivityHours {
  hourly: Array<number>;
  busiest_hour: number | null;
  busiest_share: number | null;
  busiest_none: string | null;
}

export interface AddonsInstalled {
  slug: string;
  name: string;
  state: string;
  version: string | null;
  update_available: boolean;
}

export interface AddonsLeftover {
  slug: string;
  data: number;
  config: number;
  total: number;
}

export interface AddonsSized extends AddonsInstalled {
  data: number;
  config: number;
  total: number;
}

export interface AddonsSizes {
  measured: boolean;
  items: Array<AddonsSized>;
  leftovers: Array<AddonsLeftover>;
  total: number;
  leftover_bytes: number;
  stopped_bytes: number;
}

export interface AdviceEntityAdvice extends AdvisorAdvised {
  kind: string | null;
  facts: AdviceFacts;
  used: AdviceUsed | null;
}

export interface AdviceFacts {
  state_class: string | null;
  device_class: string | null;
  entity_category: string | null;
  attr_share: number;
  attr_only_share: number;
}

export interface AdviceInboxGroup {
  entity_id: string;
  name: string;
  group: string;
  integration: string;
  reason: string | null;
  action: string | null;
  hint: string | null;
  notes: Array<string>;
  entity_ids: Array<string>;
  count: number;
  saving: number;
  facts: AdviceFacts;
  used: null;
}

export interface AdviceInboxItem extends AdviceEntityAdvice {
  entity_id: string;
  name: string;
}

export interface AdviceRecommendation {
  id: string;
  bytes: number;
  count?: number;
  action: string;
  targets?: Array<string>;
  view?: string;
  url?: string;
  share?: number;
  sources?: Array<string>;
}

export interface AdviceUsed {
  automations: number;
  scripts: number;
  helpers: number;
  dashboards: number;
  energy: boolean;
  min_days: number;
  yaml: number;
  statistics_cards: number;
  dynamic: number;
  outside: number;
  history: boolean;
}

export interface AdvisorAdvised {
  action: string | null;
  reason: string | null;
  saving: number;
  protected: string | null;
  notes: Array<string>;
  dismissed?: boolean;
  conflict?: boolean;
  group?: string;
  group_member?: boolean;
  hint?: string;
}

export interface AdvisorKind {
  kind: string;
  default: string;
  value: string | null;
  statistics_only: boolean;
  entities: number;
  bytes: number;
  saving: number;
  auto?: string | null;
}

export interface AdvisorWhatIf {
  days: number;
  bytes: number;
  rows: number;
}

export interface AnalysisTypesAmount {
  count: number;
  bytes: number;
}

export interface AnalysisTypesEntityInfo {
  rows?: number;
  rows_24h?: number;
  state_len?: number;
  attr_len?: number;
  attr_only?: number;
  oldest?: number | null;
  newest?: number | null;
  cut_from?: number;
  stat_rows?: number;
  est_attr_bytes?: number;
  est_state_bytes?: number;
  est_bytes?: number;
}

export interface AnalysisTypesEventInfo {
  event_type?: string;
  rows?: number;
  est_bytes?: number;
}

export interface AnalysisTypesObsolete {
  states?: number;
  events?: number;
  bytes?: number;
  keep_days?: number;
  oldest?: number | null;
}

export interface AnalysisTypesProgress {
  phase: string;
  share: number;
}

export interface AppSetupAbout {
  before?: Array<string>;
  after?: Array<string>;
}

export interface AppSetupSetupState extends AppSetupAbout {
  steps: Array<string>;
  step: string;
  error: string | null;
}

export interface BackupsBackup {
  backup_id: string;
  name: string;
  date: string;
  automatic: boolean;
  app_update: boolean;
  small: boolean;
  chosen: string | null;
  before_cleanup: boolean;
  apps: boolean;
  history: boolean;
  local_agents: Array<string>;
  remote_agents: Array<string>;
  local_size: number;
  size: number;
  full: boolean;
}

export interface BackupsPlanned extends BackupsBackup {
  action: string;
  reason: string;
  goes_unkept?: boolean;
}

export interface CleanupAttributesPart {
  bytes: number;
  rows: number;
}

export interface CleanupBackupCopy {
  name: string;
  date: string;
  bytes: number;
  only_here: boolean;
}

export interface CleanupBackupsPart {
  bytes: number;
  items: Array<CleanupBackupCopy>;
}

export interface CleanupCleaned {
  freed: number;
  measured: number;
  results: Record<string, number>;
  errors: Array<string>;
  blocked: SafetyBlocked | null;
  backup: SafetyCopy | null;
  undo: UndoSaved | null;
}

export interface CleanupDeadPart {
  bytes: number;
  items: Array<DeadDead>;
}

export interface CleanupDockerPart {
  bytes: null;
  possible: boolean;
}

export interface CleanupEventsPart {
  bytes: number;
  rows: number;
  items: Array<FindingsEventType>;
}

export interface CleanupFileItem {
  name: string;
  bytes: number;
  paths: Array<string>;
}

export interface CleanupFilesPart {
  bytes: number;
  items: Array<CleanupFileItem>;
}

export interface CleanupIdsPart {
  bytes: number;
  items: Array<string>;
}

export interface CleanupKeptFiles {
  kept: Array<string>;
}

export interface CleanupPreview {
  orphans?: CleanupIdsPart;
  statistics?: CleanupIdsPart;
  unused_statistics?: CleanupUnusedPart;
  events?: CleanupEventsPart;
  dead?: CleanupDeadPart;
  statistics_age?: StatisticsAgeSummary;
  backups?: CleanupBackupsPart;
  files?: CleanupFilesPart;
  purge?: CleanupPurgePart;
  unused_attributes?: CleanupAttributesPart;
  repack?: CleanupRepackPart;
  docker?: CleanupDockerPart;
  total?: number;
  safety?: SafetyChainPlan;
  plan_id?: string;
}

export interface CleanupPurgePart {
  bytes: number;
  rows: number;
  archived: InfluxArchiveUnproven | null;
}

export interface CleanupRepackPart {
  bytes: number;
  possible: boolean;
  plan: RepackPlan | null;
}

export interface CleanupShown {
  targets: Array<string>;
  since: string;
}

export interface CleanupUnusedPart {
  bytes: number;
  items: Array<UnusedStatisticsUnused>;
  switch_off: number;
}

export interface DatabaseAttribute {
  name: string;
  bytes: number;
}

export interface DatabaseDriver extends DatabaseAttribute {
  share: number;
  change_rate: number;
  driver: boolean;
}

export interface DatabaseEngine {
  name: string;
  version: string | null;
}

export interface DatabaseEntityDetail extends ActivityHours {
  entity_id: string;
  daily: Array<number>;
  days: number;
  attribute_variants: number;
  attributes: Array<DatabaseAttribute>;
  drivers: Array<DatabaseDriver>;
  sample_rows: number;
  sample_attr_only: number;
}

export interface DatabaseSchema {
  ok: boolean;
  missing: Array<string>;
  version: number | null;
  checked_at?: number;
  error?: string;
}

export interface DatabaseStateRow {
  ts: number;
  state: string | null;
  changed: number | null;
  attributes: string | null;
}

export interface DatabaseStatisticRow {
  ts: number;
  mean: number | null;
  min: number | null;
  max: number | null;
  state: number | null;
  sum: number | null;
}

export interface DbStorageImportImported {
  retention: Record<string, string>;
  imported: number;
  statistics: boolean;
}

export interface DbStorageImportLimits {
  stats_months: number | null;
  energy_months: number | null;
  own: boolean;
}

export interface DbStorageImportPreview {
  items: Array<DbStorageImportRule>;
  statistics: DbStorageImportLimits;
  keep_days: number;
}

export interface DbStorageImportRule {
  entity_id: string;
  days: number;
  tier: string | null;
  group: string;
  reasons: Array<string>;
}

export interface DeadDead extends Dead_Candidate {
  since: number;
  no_value_recorded?: boolean;
  bytes: number;
  used: UsageUses | null;
  dynamic: boolean;
  inactive: Array<UsageSwitchedOffUser>;
  kept: boolean;
  selectable: boolean;
}

export interface DeadDisableResult {
  disabled: Array<string>;
  skipped: Array<string>;
}

export interface DeadDisabled {
  entity_id: string;
  name: string;
  at: string;
}

export interface DeadEnableResult {
  enabled: Array<string>;
}

export interface DeadListed {
  items: Array<DeadDead>;
  bytes: number;
  disabled: Array<DeadDisabled>;
}

export interface Dead_Candidate {
  entity_id: string;
  name: string;
  kind: string;
  platform: string | null;
}

export interface DiskAfterCleanup {
  freed: number;
  days_full_min: number;
  days_full_max: number | null;
}

export interface DiskForecast {
  growth_per_day: number | null;
  growth_low: number | null;
  growth_high: number | null;
  days_until_full: number | null;
  days_full_min: number | null;
  days_full_max: number | null;
  span_days: number | null;
  after: DiskAfterCleanup | null;
}

export interface DiskNode {
  id: string;
  label: string;
  used_bytes: number;
  total_bytes: number | null;
  children: Array<DiskNode>;
}

export interface DiskUsage {
  total: number;
  used: number;
  free: number;
}

export interface EmergencyEventSize {
  event_type: string;
  rows: number;
  bytes: number;
}

export interface EmergencyOrphanSize {
  entity_id: string;
  bytes: number;
}

export interface EmergencyPlan {
  active: boolean;
  free: number;
  total: number;
  below: number;
  step_floor: number;
  files: number;
  backups: number;
  backups_if_on: number;
  rotation: boolean;
  docker: boolean;
  orphans: Array<EmergencyOrphanSize>;
  orphan_bytes: number;
  events: Array<EmergencyEventSize>;
  event_bytes: number;
  repack: RepackPlan | null;
  repack_possible: boolean;
  server: boolean;
}

export interface EntityListDetail extends DatabaseEntityDetail {
  usage: UsageUses | null;
  advice: AdviceEntityAdvice | null;
  info: AnalysisTypesEntityInfo;
  analysis_at: number | null;
  keep_days: number;
}

export interface EntityListGroup extends RetentionRulesNamedBy {
  protected: boolean;
  unknown: boolean;
}

export interface EntityListHidden {
  hidden: Array<string>;
}

export interface EntityListListing {
  rows: Array<EntityListRow>;
  disabled_used: number;
  analysis_at: number | null;
  calibrated: boolean;
  estimated_sizes: boolean;
  scaled_to_file: boolean;
  sizes_from_recorder: boolean;
  dialect: string | null;
  loose_attribute_bytes: number;
  events: Array<AnalysisTypesEventInfo>;
  table_sizes: Record<string, number>;
  keep_days: number;
  keep_longer: KeepLongerStatus;
  packages_available: boolean;
  yaml_filters: RecorderConfigYamlFilters;
  group_rules: Record<string, string>;
  size_source: string | null;
  event_retention: Record<string, number>;
  total_bytes: number;
  top_count: number;
  rest_count: number;
  rest_bytes: number;
  inbox: Array<AdviceInboxItem | AdviceInboxGroup>;
  inbox_saving: number;
  kinds: Array<AdvisorKind>;
  event_types: Array<FindingsEventType>;
  dismissed_count: number;
  size_history: Array<Array<number>>;
  changes: Array<string>;
  integration_names: Record<string, string>;
}

export interface EntityListPage {
  kind: string;
  rows: Array<DatabaseStateRow> | Array<DatabaseStatisticRow>;
  next: number | null;
}

export interface EntityListPeriod {
  start: number;
  end: number;
  states: Array<EntityListWritingEntity>;
  events: Array<EntityListWrittenEvents>;
  complete_from: number;
}

export interface EntityListRow {
  entity_id: string;
  name: string;
  domain: string;
  integration: string | null;
  area: string | null;
  area_id: string | null;
  sensor_class: string | null;
  device: string | null;
  device_id: string | null;
  rows: number;
  rows_24h: number;
  stat_rows: number;
  attr_only: number;
  est_bytes: number;
  est_state_bytes: number;
  frees: Record<string, number>;
  oldest: number | null;
  newest: number | null;
  tier: string;
  group: EntityListGroup | null;
  rule: string | null;
  overridden: Array<RetentionRulesNamedBy>;
  auto: boolean;
  excluded: boolean;
  rule_excluded: boolean;
  recorded: boolean;
  excluded_by_yaml: boolean;
  orphan: boolean;
  top: boolean;
  advice: AdviceEntityAdvice | null;
  used: string | null;
  disabled: boolean;
  unavailable: boolean;
  defined_in: string;
}

export interface EntityListSwitch {
  type: string;
  dashboard?: string;
  card?: string;
  days?: number;
  domain?: string;
  title?: string;
  app?: string;
  where?: string;
  reads?: string;
}

export interface EntityListTemplate extends TemplateBuilderBuilt {
  switch: Array<EntityListSwitch>;
  taken: Array<string>;
  packages: boolean;
}

export interface EntityListWritingEntity {
  entity_id: string;
  name: string;
  rows: number;
  bytes: number;
}

export interface EntityListWrittenEvents {
  event_type: string;
  rows: number;
  bytes: number;
}

export interface EventRetentionEventRule {
  event_type: string;
  days: number | null;
  rows: number;
  bytes: number;
  safety: SafetyChainPlan | null;
  blocked?: SafetyBlocked | null;
  undo?: UndoSaved | null;
  event_retention?: Record<string, number>;
}

export interface ExplorerChild {
  name: string;
  path: string;
  size: number;
  files: number;
}

export interface ExplorerCrumb {
  name: string;
  path: string;
}

export interface ExplorerFolder {
  root: string;
  path: string;
  size: number;
  files: number;
  own: number;
  children: Array<ExplorerChild>;
  rest: ExplorerHidden;
  largest: Array<ExplorerLargeFile>;
  crumbs: Array<ExplorerCrumb>;
  scanned_at: number;
  partial: boolean;
  cancelled: boolean;
  warnings: number;
  items: number;
}

export interface ExplorerHidden {
  count: number;
  size: number;
}

export interface ExplorerLargeFile {
  path: string;
  size: number;
}

export interface ExternalBackupsCountedBy {
  slug: string | null;
  read: boolean;
}

export interface FilesHog {
  key: string;
  safety: string;
  size_bytes: number;
  count: number;
  oldest: number | null;
  paths: Array<string>;
  path_count: number;
  kept?: boolean;
}

export interface FilesLargeFile {
  path: string;
  size_bytes: number;
}

export interface FilesScan {
  scanned_at: number;
  hogs: Array<FilesHog>;
  large_files: Array<FilesLargeFile>;
  reclaimable_safe: number;
  config_dir_bytes: number;
}

export interface FindingsEventType extends AnalysisTypesEventInfo {
  excluded: boolean;
  logbook: boolean;
  deletable: boolean;
}

export interface FindingsOrphans {
  entities: Array<string>;
  entity_bytes: number;
  statistics: Array<string>;
  statistic_bytes: number;
}

export interface FindingsSystemLog {
  fire_event: boolean;
  rows: number;
  bytes: number;
}

export interface FolderExplorerCancelled {
  cancelled: boolean;
}

export interface FolderExplorerProgress {
  root: string;
  items: number;
  started: number;
}

export interface FolderExplorerRoot {
  path: string;
  config: boolean;
  custom: boolean;
  scanned_at: number | null;
  size: number | null;
}

export interface FolderExplorerRoots {
  roots: Array<FolderExplorerRoot>;
  scanning: string | null;
  progress: FolderExplorerProgress | null;
}

export interface GrafanaApp {
  slug: string;
  name: string;
  version: string | null;
  started: boolean;
  url: string;
}

export interface GrafanaDiscovered {
  app: GrafanaApp | null;
  can_install: boolean;
  free: number | null;
  other: NetworkSearchNear | null;
}

export interface GrafanaLoses {
  entities: number;
  dashboards: Array<string>;
  count: number;
  unknown: boolean;
}

export interface GrafanaReady {
  url: string | null;
  app: string | null;
  source: string | null;
  source_made: boolean;
  read_only: boolean;
  entity: string | null;
  empty: boolean;
  access: string | null;
  link: string | null;
  version: string | null;
  dashboards: number | null;
  moved: boolean;
  error: string | null;
}

export interface GrafanaStatus {
  influx: boolean;
  supervised: boolean;
  job: AppSetupSetupState | null;
  running: boolean;
  ready: GrafanaReady | null;
  found: GrafanaDiscovered | null;
  copy: boolean;
  read_only: boolean;
  left?: boolean;
}

export interface GroupRulesOtherRule {
  rule: string;
  tier: string;
  entities: number;
}

export interface GroupRulesRulePreview {
  key: string;
  tier: string | null;
  forecast: Record<string, number> | null;
  entities: number;
  deletes: number;
  own: Array<string>;
  longer: Array<GroupRulesOtherRule>;
  shorter: Array<GroupRulesOtherRule>;
  restart: boolean;
  protected: Array<string>;
  waiting: Array<string>;
  bytes: number;
  by_tier?: Record<string, Array<string>>;
  archived: InfluxArchiveLater | null;
  safety: SafetyChainPlan | null;
  blocked?: SafetyBlocked | null;
  undo?: UndoSaved | null;
  rules?: Record<string, string>;
}

export interface GuiRecorderImportGuiRecorder {
  items: Array<GuiRecorderImportJudged>;
}

export interface GuiRecorderImportImported extends RetentionApplied {
  imported: number;
}

export interface GuiRecorderImportJudged {
  entity_id: string;
  group: string;
  reasons: Array<string>;
}

export interface HealthCheck {
  key: string;
  status: string;
  values: HealthValues;
  hidden?: boolean;
}

export interface HealthCopyPlace {
  agent?: string;
  tool?: string;
  date: string | null;
  old?: boolean;
  unused?: boolean;
  unreachable?: boolean;
}

export interface HealthHealth {
  database: HealthPart;
  backups: HealthPart;
  checked_at: string;
}

export interface HealthPart {
  status: string;
  checks: Array<HealthCheck>;
}

export interface HealthValues {
  bytes?: number;
  share?: number;
  typical?: number;
  ratio?: number;
  need?: number;
  free?: number;
  per_day?: number;
  before_per_day?: number | null;
  stuck?: boolean;
  state?: string;
  cause?: string | null;
  keep_days?: number;
  rows?: number;
  result?: string | null;
  at?: number | null;
  details?: Array<string>;
  types?: Record<string, number>;
  items?: Array<StatisticsCheckIssue>;
  more?: number;
  gaps?: StatisticsCheckGaps | null;
  jumps?: MeterJumpsJumps | null;
  duplicates?: number | null;
  writers?: Array<StoreWriter>;
  count?: number;
  days?: number;
  hours?: number;
  date?: string | null;
  attempted?: string | null;
  completed?: string | null;
  recurrence?: string;
  unscheduled?: boolean;
  scheduled?: boolean;
  regular?: boolean;
  tool?: string;
  failed?: boolean;
  error?: string | null;
  elsewhere?: boolean;
  addon?: string;
  partial?: boolean;
  newest?: boolean;
  apps?: Array<string>;
  folders?: Array<string>;
  agents?: Array<string>;
  stale?: Array<string>;
  places?: Array<HealthCopyPlace>;
  every?: number;
  reason?: string;
  detail?: string | null;
  slug?: string | null;
  read?: boolean;
}

export interface IncludeAssistantDropped {
  entity_id: string;
  name: string;
  rows_24h: number;
  est_bytes: number;
}

export interface IncludeAssistantPlan extends IncludeAssistantSplit {
  uses_include: boolean;
  conflicts: Record<string, Array<string>>;
  analysis_at: number | null;
}

export interface IncludeAssistantSplit {
  recorded: number;
  include: number;
  by_reason: Record<string, number>;
  dropped: number;
  dropped_rows_24h: number;
  dropped_share: number;
  dropped_bytes: number;
  biggest: Array<IncludeAssistantDropped>;
  keep_statistics: boolean;
  yaml: string;
}

export interface InfluxArchiveEntity {
  on?: boolean;
  bytes?: number;
  frees?: number;
  days?: number | null;
  why?: string;
  worth?: boolean;
  longer?: number;
  locked?: string;
  checked?: number | null;
  values?: number | null;
  without?: number | null;
  missing?: number | null;
  problem?: string | null;
  short?: boolean;
  before?: number;
  ends?: number;
  loses?: InfluxArchiveGoes;
}

export interface InfluxArchiveGoes {
  days: number;
  bytes: number;
}

export interface InfluxArchiveLater {
  entities: number;
  bytes: number;
  names: Array<string>;
}

export interface InfluxArchiveListed {
  state: string;
  rows: Record<string, InfluxArchiveEntity>;
  status: InfluxArchiveStatus;
}

export interface InfluxArchivePreview {
  days: number;
  standard: number;
  entities: number;
  entity_ids: Array<string>;
  plan: Record<string, number>;
  longer: Record<string, number>;
  were_longer: Record<string, number>;
  bytes: number;
  before: number;
  values: number;
  without: number;
  stays: Record<string, string>;
  no_statistics: Array<string>;
  dashboards: number;
  keep: number | null;
  safety: SafetyChainPlan | null;
}

export interface InfluxArchiveStatus extends InfluxArchive_From {
  on: number;
  short: number;
  days: number;
  options: Array<number>;
  standard: number;
  keep: number | null;
  freed: number;
  problems: number;
  unchecked: number;
  running: InfluxArchiveStep | null;
  error: string | null;
  last: StoreArchiveLast | null;
  deadline: number | null;
}

export interface InfluxArchiveStep {
  step: string;
  done: number;
  of: number;
}

export interface InfluxArchiveUnproven {
  entities: number;
  names: Array<string>;
}

export interface InfluxArchive_From {
  from: number | null;
}

export interface InfluxKeepKeepPreview {
  points: number;
  entities: number;
  names: Array<string>;
  shorter: boolean;
  all: boolean;
  archived: number;
  foreign: Array<string>;
  size: number | null;
  bytes: number | null;
  uncovered: number;
  uncovered_names: Array<string>;
  copied: boolean;
  no_undo: string | null;
  grafana?: GrafanaLoses | null;
}

export interface InfluxKeepKeepStatus {
  possible: boolean;
  away: boolean;
  options: Array<number>;
  default: number | null;
  own: Record<string, number>;
  archive: number | null;
  archive_options: Array<number>;
  archived: number;
  paused: boolean;
  running: string | null;
  open: boolean;
  last: StoreKeepLast | null;
}

export interface InfluxPickAuto {
  kind: string;
  yaml: Array<string>;
  area_ids: Array<string>;
  label_ids: Array<string>;
  areas: Array<string>;
  labels: Array<string>;
}

export interface InfluxPickListed {
  state: string;
  rows: Array<InfluxPickRow>;
  patterns: Array<InfluxPickPattern>;
  sent: number | null;
  total: number;
  pending: boolean;
  error: string | null;
  analysed: boolean;
  own_filter: boolean;
  auto: InfluxPickAuto | null;
}

export interface InfluxPickPattern {
  id: string;
  example: string;
  count: number;
  share: number | null;
  sent: boolean;
}

export interface InfluxPickRow {
  id: string;
  sent: boolean;
  why: string;
  by?: string;
  locked?: boolean;
  changed?: boolean;
  pending?: boolean;
  device?: string;
  device_id?: string;
  new?: number;
  hint?: string;
  share?: number;
  gone?: boolean;
}

export interface InfluxRefusedRow {
  id: string;
  reason: string;
  name: string;
  sent: string | null;
  held: string | null;
  detail: string;
  since: number | null;
  never: boolean;
}

export interface InfluxRefusedStatus {
  at: number | null;
  running: boolean;
  error: string | null;
  rows: Array<InfluxRefusedRow>;
  ignored: Array<string>;
  healed: Record<string, StoreHealed>;
}

export interface InfluxSetupProbe {
  url: string;
  version: string;
  major: number;
  needs: string;
}

export interface InfluxSetupSuggestion {
  slug: string;
  name: string;
  version: string | null;
  started: boolean;
  alone: boolean;
  url: string;
  auth?: boolean;
}

export interface InfluxTypesChoiceCount {
  entities: number;
  statistics: number;
}

export interface InfluxTypesChoiceStatus {
  mode: string;
  entities: Array<string>;
  areas: Array<string>;
  labels: Array<string>;
  state: string;
  own_filter: boolean;
  count: number | null;
  yaml: string | null;
  all_areas: Array<InfluxTypesNamed>;
  all_labels: Array<InfluxTypesNamed>;
}

export interface InfluxTypesCopyStatus {
  on: boolean;
  running: boolean;
  progress: InfluxTypesProgress | null;
  copied_to: number | null;
  checked_at: number | null;
  hours: number;
  statistics: number;
  error: string | null;
  first: number | null;
  since: number | null;
  failed_since: number | null;
}

export interface InfluxTypesCounted {
  count: number;
  total: number;
}

export interface InfluxTypesLines extends InfluxYamlMeaning {
  readable: boolean;
  connection: string | null;
}

export interface InfluxTypesNamed {
  id: string;
  name: string;
}

export interface InfluxTypesOffered {
  near: NetworkSearchNear | null;
  apps: Array<InfluxSetupSuggestion>;
  can_install: boolean;
  free: number | null;
}

export interface InfluxTypesProgress {
  done: number;
  of: number;
  from: number;
  at: number;
}

export interface InfluxTypesSaving {
  on: boolean;
  state: string;
  attributes: Array<string>;
  expected: number | null;
  before: number | null;
  now: number | null;
  year: number | null;
  year_less: number | null;
  measured_at: number | null;
  yaml: string;
}

export interface InfluxTypesServer {
  url: string;
  database: string;
  version: string | null;
  keeps: number | null;
  keeps_known: boolean;
  error: string | null;
}

export interface InfluxTypesSize {
  bytes: number;
  at: number;
  per_day: number | null;
  per_year: number | null;
}

export interface InfluxTypesStatus extends InfluxTypesOffered {
  connected: boolean;
  sending: boolean | null;
  yaml: InfluxTypesLines | InfluxTypesUnreadable | null;
  server: InfluxTypesServer | null;
  sent: InfluxTypesCounted | null;
  size: InfluxTypesSize | null;
  sparse: InfluxTypesSaving | null;
  keep: InfluxKeepKeepStatus | null;
  archive: InfluxArchiveStatus;
  refused: InfluxRefusedStatus;
  away_since: number | null;
  filling: boolean;
  filled: StoreFilled | null;
  setup: AppSetupSetupState | null;
  setup_running: boolean;
  lines: string | null;
  copy: InfluxTypesCopyStatus;
  choice: InfluxTypesChoiceStatus;
  restart: boolean;
}

export interface InfluxTypesUnreadable {
  readable: boolean;
}

export interface InfluxYamlMeaning {
  filter: InfluxYamlSides | null;
  total: number;
  sent: number | null;
  gone: Array<string>;
  table: string;
  table_name: string | null;
  table_else: string | null;
  precision: string | null;
  exceptions: number;
  tags: number;
  ignored_attributes: number;
  retries: number;
}

export interface InfluxYamlNames {
  domains: Array<string>;
  entity_globs: Array<string>;
  entities: Array<string>;
}

export interface InfluxYamlSides {
  include: InfluxYamlNames;
  exclude: InfluxYamlNames;
}

export interface KeepLongerDropped {
  wanted: number;
  running: number;
}

export interface KeepLongerLapsed {
  name: string;
  rule: string;
  days: number;
  now: number;
  until: number;
  entity_ids: Array<string>;
  bytes: number;
  let: boolean;
}

export interface KeepLongerStatus {
  unavailable: string | null;
  raised: boolean;
  recorder: number;
  by_hand: boolean;
  line: number | null;
  longest: number;
  asked: Array<number>;
  step: KeepLongerStep | null;
  lapsed: Array<KeepLongerLapsed>;
}

export interface KeepLongerStep {
  now: number | null;
  standard: number;
  do: string;
  set: number | null;
}

export interface LeanTemplatesCopy {
  entity_ids: Array<string>;
  attributes: Array<string>;
  created: string | null;
  excluded_by_us: boolean;
}

export interface LeanTemplatesRemoved {
  entity_ids: Array<string>;
  reloaded: boolean;
  restart_required: boolean;
  packages_missing: boolean;
}

export interface LeanTemplatesSetUp {
  entity_ids: Array<string>;
  reloaded: boolean;
  restart_required: boolean;
  switch: Array<EntityListSwitch>;
}

export interface MeterJumpsBar {
  start: number;
  now: number;
  then: number;
}

export interface MeterJumpsCorrected {
  blocked?: string;
  detail?: string | null;
  undo?: UndoSaved;
}

export interface MeterJumpsCost {
  statistic_id: string;
  unit: string | null;
  now: number;
  then: number | null;
}

export interface MeterJumpsJump {
  statistic_id: string;
  metadata_id: number;
  unit: string | null;
  at: number;
  use: number;
  hidden: boolean;
}

export interface MeterJumpsJumps {
  items: Array<MeterJumpsJump>;
  count: number;
  hidden: number;
}

export interface MeterJumpsPreview extends MeterJumpsJump {
  hours: Array<MeterJumpsBar>;
  day_now: number;
  day_then: number;
  cost: MeterJumpsCost | null;
}

export interface NetworkSearchAnswer {
  version: string;
}

export interface NetworkSearchFound extends NetworkSearchNear {
  name: string | null;
}

export interface NetworkSearchNear extends NetworkSearchAnswer {
  url: string;
}

export interface NetworkSearchSearch {
  from: string;
  to: string;
  ports: Array<number>;
  found: Array<NetworkSearchFound>;
}

export interface OutlookInAYear {
  now: number;
  year: number;
  year_advised: number;
  statistics: number;
}

export interface OutsideUsageReader {
  app: string;
  where: string;
  reads: string;
}

export interface OverviewTypesBackups {
  available: boolean;
  count: number;
  local_count: number;
  local_total: number;
  small: Record<string, number>;
  rotation_enabled: boolean;
  thinning_paused: boolean;
  deletable_bytes: number;
  deletable_count: number;
  only_local_count: number;
}

export interface OverviewTypesDatabase {
  size: number | null;
  dialect: string | null;
  engine: DatabaseEngine;
  schema: DatabaseSchema | null;
  keep_days: number;
  analysis_at: number | null;
  analysis_running: boolean;
  analysis_progress: AnalysisTypesProgress | null;
  freelist_bytes: number;
  orphan_entities: number | null;
  orphan_entity_bytes: number | null;
  orphan_statistics: number | null;
  orphan_statistic_bytes: number | null;
  obsolete: AnalysisTypesObsolete | null;
  unused_attribute_rows: number | null;
  repack: RepackPlan | null;
  integrity: StoreIntegrity | null;
}

export interface OverviewTypesDisk extends DiskUsage {
  percent_used: number;
}

export interface OverviewTypesFreeNow {
  backups: number;
  files: number;
  orphans: number;
  unused_attributes: number;
  repack: number;
  total: number;
}

export interface OverviewTypesLogging {
  debug: Array<string>;
  log_bytes: number | null;
}

export interface OverviewTypesOverview {
  updated_at: string;
  is_hassio: boolean;
  disk: OverviewTypesDisk;
  breakdown: DiskNode | null;
  addon_names: Record<string, string>;
  addons: AddonsSizes | null;
  lean_templates: Record<string, LeanTemplatesCopy>;
  forecast: DiskForecast;
  database: OverviewTypesDatabase;
  backups: OverviewTypesBackups;
  files: FilesScan | null;
  reclaimable: OverviewTypesReclaimable;
  free_now: OverviewTypesFreeNow;
  recorder: RecorderSettingsRecorderStatus;
  emergency: boolean;
  retention_potential: AnalysisTypesAmount | null;
  logging: OverviewTypesLogging;
  heavy_writers: Array<StoreWriter> | null;
  nightly_purge: PurgeWatchPurgeStatus | null;
  unused_statistics: AnalysisTypesAmount | null;
  dead_entities: AnalysisTypesAmount | null;
  switched_off: AnalysisTypesAmount | null;
  post_disable: Array<WatchHint>;
  problems: Array<string>;
  problems_unknown: Array<string>;
  usage_unknown: boolean;
  usage_unseen: Array<string>;
  system_log: FindingsSystemLog | null;
  freed_total: number;
  busy: string | null;
  open_recommendations: Array<string>;
}

export interface OverviewTypesReclaimable {
  backups: number;
  files: number;
  orphans: number;
  unused_attributes: number;
  repack: number;
  total: number;
  unknown: Array<string>;
}

export interface PanelTypesAcknowledged {
  acknowledged: number;
}

export interface PanelTypesAnalyzed {
  cancelled: boolean;
  generated_at?: number;
  duration_s?: number;
}

export interface PanelTypesBackupsShown {
  plan: Array<BackupsPlanned>;
  summary: OverviewTypesBackups;
}

export interface PanelTypesDismissed {
  dismissed: number;
}

export interface PanelTypesDraftApplied extends RetentionApplied {
  not_accepted: Array<string>;
}

export interface PanelTypesDraftShown extends RetentionDraftPreview {
  not_accepted: Array<string>;
}

export interface PanelTypesHistory {
  history: Array<StoreLogEntry>;
  undo_available: Array<string>;
}

export interface PanelTypesKindRules {
  kind_rules: Record<string, string>;
  kind_auto: Record<string, string>;
}

export interface PanelTypesOk {
  ok: boolean;
}

export interface PanelTypesOutlookAnswer {
  outlook: OutlookInAYear | null;
}

export interface PanelTypesPage extends PanelTypesHistory {
  data: OverviewTypesOverview;
  cleaning: CleanupShown | null;
  recommendations: Array<AdviceRecommendation>;
  options: Record<string, any>;
  rescue: RescueWaiting;
  gui_recorder: boolean;
  gui_recorder_imported: boolean;
  db_storage_manager: boolean;
  db_storage_imported: boolean;
  rs_db_hygiene: boolean;
  rs_db_hygiene_seen: boolean;
}

export interface PanelTypesStopping {
  stopping: boolean;
}

export interface PanelTypesSuccessors {
  items: Array<RescueSuccessorsSuccessor>;
}

export interface PanelTypesWatchDismissed {
  dismissed: boolean;
}

export interface PanelTypesWhatIfs {
  results: Array<AdvisorWhatIf>;
}

export interface PurgeWatchPurgeStatus {
  state: string;
  cause?: string | null;
  days?: number;
  keep_days?: number;
  rows?: number;
}

export interface RecorderConfigPackagesStatus {
  available: boolean;
  mode: string | null;
  directory: string | null;
  file: string | null;
}

export interface RecorderConfigYamlFilters {
  include?: Record<string, Array<string>>;
  exclude?: Record<string, Array<string>>;
  purge_keep_days?: number | null;
  uses_include?: boolean;
}

export interface RecorderSettingsExclusionOrphans {
  entities: Array<string>;
  domains: Array<string>;
  entity_globs: Array<string>;
}

export interface RecorderSettingsInForce {
  purge_keep_days: number;
  commit_interval: number;
  auto_purge: boolean;
  auto_repack: boolean;
}

export interface RecorderSettingsNotTakenOver {
  days?: KeepLongerDropped;
  entities?: number;
}

export interface RecorderSettingsOrphansRemoved {
  removed: number;
  packages_missing: boolean;
}

export interface RecorderSettingsRecorderStatus {
  packages: RecorderConfigPackagesStatus;
  excluded_count: number;
  rule_excluded_count: number;
  core_entity_options: string | null;
  retention_count: number;
  restart_required: boolean;
  not_taken_over: RecorderSettingsNotTakenOver | null;
  pending_restart: Array<string>;
  unwritten: Array<string>;
  file_edited: boolean;
  yaml_filters: RecorderConfigYamlFilters;
  keep_days: number;
  tiers: Record<string, number>;
  filters: Record<string, Array<string>>;
  exclusion_orphans: RecorderSettingsExclusionOrphans;
  settings: Record<string, any>;
  locked_settings: Record<string, any>;
  keep_longer: KeepLongerStatus;
  effective_settings: RecorderSettingsInForce;
}

export interface RecorderSettingsSettingsApplied {
  packages_missing: boolean;
  restart_required: boolean;
  status: RecorderSettingsRecorderStatus;
}

export interface RepackOption {
  need: number;
  need_ram?: number;
  possible: boolean;
}

export interface RepackPlan {
  method: string | null;
  missing_bytes: number;
  reduce_bytes: number;
  live_bytes: number;
  free_pages_bytes: number;
  file_bytes: number;
  disk_free: number;
  ram_free: number | null;
  incremental_ready: boolean;
  can_convert: boolean;
  need: number;
  options: Record<string, RepackOption>;
}

export interface RescueBrings {
  statistics: number;
  hours: number;
  meters: number;
  energy: number;
  first: number | null;
  last: number | null;
  items: Array<RescueShownItem>;
  timeline: Array<RescueSegment>;
  missing_days: number;
  converted: number;
  need: number;
  free: number;
}

export interface RescueBrought {
  blocked?: string;
  detail?: string | null;
  done?: boolean;
  statistics?: number;
  hours?: number;
  changed?: number;
  undo?: UndoSaved;
}

export interface RescueLeft {
  count: number;
  names: Array<string>;
}

export interface RescuePreview extends RescueSourcesSource, RescueBrings {
  id: string;
  left: Record<string, RescueLeft>;
  olds: Array<RescueSuccessorsShown>;
  lost: number;
  open_end: boolean;
  bad: number;
  whole: boolean;
}

export interface RescueSegment {
  kind: string;
  start: number;
  end: number;
}

export interface RescueShownItem {
  statistic_id: string;
  rows: number;
  first: number;
  last: number;
  meter: boolean;
  energy: boolean;
  converted: boolean;
}

export interface RescueWaiting {
  reading: string | null;
  read: string | null;
  step: string;
  share: number | null;
}

export interface RescueSourcesSource {
  kind: string;
  name: string;
  size: number;
  at: number;
  until: number | null;
  short: number | null;
  need: number;
  place?: string;
  locked?: boolean;
}

export interface RescueSourcesSources {
  sources: Array<RescueSourcesSource>;
  begins: number | null;
  free: number;
  influx_away: boolean;
}

export interface RescueSuccessorsShown {
  statistic_id: string;
  unit: string | null;
  meter: boolean;
  energy: boolean;
  hours: number;
  first: number;
  last: number;
  cost: string | null;
  target: string | null;
  brought: number;
  until: number | null;
  next: string | null;
  next_start: number | null;
  empty_days: number;
  both_days: number;
  aged: boolean;
  then: number | null;
  now: number | null;
  unit_now: string | null;
  far: boolean;
  role: string | null;
  role_now: string | null;
}

export interface RescueSuccessorsSuccessor {
  entity_id: string;
  name: string;
}

export interface RetentionApplied {
  restart_required: boolean;
  packages_missing: boolean;
  blocked: SafetyBlocked | null;
  backup: SafetyCopy | null;
  undo: UndoSaved | null;
  rows_left?: number;
  status?: RecorderSettingsRecorderStatus;
}

export interface RetentionDraftPreview {
  overrides: Array<string>;
  entities: number;
  entity_ids: Array<string>;
  bytes: number;
  archived: InfluxArchiveLater | null;
  grows: number;
  safety: SafetyChainPlan | null;
}

export interface RetentionRulesNamedBy {
  rule: string;
  tier: string;
}

export interface SafetyBlocked {
  reason: string;
  detail: string;
}

export interface SafetyChainPlan {
  space: SafetySpace;
  integrity: string;
  backup: SafetyPlannedBackup;
}

export interface SafetyChecked extends StoreIntegrity {
  cached?: boolean;
}

export interface SafetyCopy {
  backup_id: string;
  name: string;
  date: string;
  agents: Array<string>;
  created: boolean;
}

export interface SafetyPlannedBackup {
  action: string;
  name?: string;
  date?: string;
  agents?: Array<string>;
  fallback?: boolean;
}

export interface SafetySpace {
  need: number;
  free: number;
  ok: boolean;
  work: number;
  backup: number;
  backup_source: string | null;
  server: boolean;
  undo?: number;
}

export interface SettingsCopyChanged {
  key: string;
  n: number;
}

export interface SettingsCopyContent {
  type: string;
  format: number;
  version: string;
  saved_at: string;
  settings: SettingsCopyState;
}

export interface SettingsCopyDevice {
  name: string | null;
  manufacturer: string | null;
  model: string | null;
}

export interface SettingsCopyEarlier {
  id: string;
  at: number;
  until: number;
  changes: Array<SettingsCopyChanged>;
}

export interface SettingsCopyEventsBlocked {
  event_type: string;
  reason: string;
}

export interface SettingsCopyEventsGone {
  event_type: string;
  days: number | null;
  rows: number;
  bytes: number;
}

export interface SettingsCopyExport {
  filename: string;
  content: SettingsCopyContent;
}

export interface SettingsCopyKeepFewer {
  keep: number;
}

export interface SettingsCopyLeftOut {
  reason: string;
  n: number;
  names: Array<string>;
}

export interface SettingsCopyLoaded {
  changed?: boolean;
  preview?: SettingsCopyPreview;
  blocked?: SafetyBlocked | null;
  undo?: UndoSaved | null;
  rows_left?: number;
  events_blocked?: Array<SettingsCopyEventsBlocked>;
  packages_missing?: boolean;
  restart_required?: boolean;
}

export interface SettingsCopyNamedChange extends SettingsCopyChanged {
  names: Array<string>;
}

export interface SettingsCopyPreview {
  source: SettingsCopySource;
  changes: Array<SettingsCopyNamedChange>;
  left_out: Array<SettingsCopyLeftOut>;
  entities: number;
  entity_ids: Array<string>;
  events: Array<SettingsCopyEventsGone>;
  bytes: number;
  safety: SafetyChainPlan | null;
  standard: SettingsCopyStandard | null;
  backups: SettingsCopyThinned | null;
  small: SettingsCopyKeepFewer | null;
  nightly_on: boolean;
  archived: InfluxArchiveLater | null;
  statistics_wait: boolean;
  token: string;
}

export interface SettingsCopySource {
  kind: string;
  at: number | null;
}

export interface SettingsCopyStandard {
  from: number;
  to: number;
  purge_on: boolean;
  bytes: number;
}

export interface SettingsCopyState {
  retention: Record<string, string>;
  standard_kept: Array<string>;
  excluded: Array<string>;
  filters: Record<string, Array<string>>;
  recorder: Record<string, any>;
  group_rules: Record<string, string>;
  event_retention: Record<string, number>;
  kind_rules: Record<string, string>;
  kind_auto: Array<string>;
  statistics_limits: Record<string, number | null>;
  statistics_forever: Array<string>;
  statistics_off: Array<string>;
  kept_files: Array<string>;
  options: Record<string, any>;
  small_backups: SmallBackupsSettings;
  devices: Record<string, SettingsCopyDevice>;
  areas: Record<string, string>;
}

export interface SettingsCopyStates {
  states: Array<SettingsCopyEarlier>;
  loading: boolean;
}

export interface SettingsCopyThinned {
  count: number | null;
  bytes: number;
  only_here: number;
  names: Array<string>;
}

export interface SmallBackupsCountedStatus extends SmallBackupsStatus {
  counted_by: ExternalBackupsCountedBy | null;
}

export interface SmallBackupsPlace {
  id: string;
  name: string;
  local: boolean;
}

export interface SmallBackupsSettings {
  on: boolean;
  every: number;
  keep: number;
  database: boolean;
  agents: Array<string>;
  addons: Array<string>;
}

export interface SmallBackupsStatus extends SmallBackupsSettings {
  available: boolean;
  places: Array<SmallBackupsPlace>;
  database_possible: boolean;
  database_addon: string | null;
  encrypted: boolean;
  last: string | null;
  size: number | null;
  error: string | null;
  detail: string | null;
  failed_at: string | null;
  gone_addons: Array<string> | null;
}

export interface StatisticMoveContinuity {
  start: number;
  sum: number;
  state: number | null;
  last_reset_ts: number | null;
}

export interface StatisticMoveKind {
  unit: string | null;
  has_sum: boolean;
}

export interface StatisticMovePlan {
  statistic_id: string;
  target: string;
  blocked: string | null;
  carry: [number, number | null] | null;
  old?: StatisticMoveSide;
  new?: StatisticMoveSide | null;
  mode?: string;
  adjustment?: number;
  split?: Record<string, number>;
  continuity?: StatisticMoveContinuity | null;
}

export interface StatisticMovePreview extends StatisticMovePlan {
  energy: boolean;
  detail?: string | null;
  done?: boolean;
  undo?: UndoSaved | null;
}

export interface StatisticMoveSide extends StatisticMoveKind {
  mean_type: number | null;
  source: string | null;
  rows: number;
  short_rows: number;
  first: number | null;
  last: number | null;
  written: number | null;
  spans: Record<string, StatisticMoveSpan>;
}

export interface StatisticMoveSpan {
  rows: number;
  first: number | null;
  last: number | null;
}

export interface StatisticMoveSuccessor {
  entity_id: string;
  name: string;
  score: number;
}

export interface StatisticMoveSuccessors {
  statistic_id: string;
  unit: string | null;
  items: Array<StatisticMoveSuccessor>;
}

export interface StatisticsAgeGroup {
  months: number | null;
  statistics: number;
  rows: number;
  bytes: number;
  cutoff?: number;
  oldest?: number | null;
}

export interface StatisticsAgeStatus {
  stats_months: number | null;
  energy_months: number | null;
  options: Array<number>;
  active: boolean;
  applied: Array<number | null> | null;
  forever: Array<string>;
  waiting: Array<string>;
}

export interface StatisticsAgeSummary {
  groups: Record<string, StatisticsAgeGroup>;
  rows: number;
  bytes: number;
}

export interface StatisticsCheckGaps {
  hours: number;
  spans: Array<StatisticsCheckSpan>;
  days: number;
}

export interface StatisticsCheckIssue {
  statistic_id: string;
  type: string;
  data: Record<string, any>;
  orphan?: boolean;
}

export interface StatisticsCheckSpan {
  start: number;
  end: number;
  hours: number;
}

export interface StoreArchiveLast {
  at: number;
  entities: number;
  bytes: number;
  error: string | null;
  left_out?: number;
  undo?: boolean;
  rows_left?: number | null;
  reason?: string;
  detail?: string | null;
}

export interface StoreFilled {
  from: number;
  to: number;
  points: number;
}

export interface StoreHealed {
  at: number;
  points: number;
  attribute: string | null;
}

export interface StoreIntegrity {
  result: string;
  details: Array<string>;
  quick?: boolean;
  at?: number;
}

export interface StoreKeepLast {
  at: number;
  points: number | null;
  error: string | null;
  undo?: boolean | null;
  too_large?: Array<number> | null;
}

export interface StoreLogEntry {
  time: string;
  action: string;
  freed_bytes: number;
  details: Record<string, any>;
  request_id?: string;
}

export interface StoreWriter {
  entity_id: string;
  per_day: number;
  before: number | null;
}

export interface SwitchedOffLeftOver extends SwitchedOff_Found {
  inactive: Array<UsageSwitchedOffUser>;
  bytes: number;
}

export interface SwitchedOffListed {
  items: Array<SwitchedOffLeftOver>;
  bytes: number;
}

export interface SwitchedOff_Found {
  entity_id: string;
  name: string;
  kind: string;
  disabled: boolean;
  left_over: boolean;
  since: number;
  path: string;
}

export interface TemplateBuilderBuilt {
  yaml: string;
  entity_ids: Array<string>;
  blocks: Array<Record<string, any>>;
}

export interface ThinningGone {
  name: string;
  date: string;
}

export interface ThinningPreview {
  count: number;
  bytes: number;
  only_here: number;
  backups: Array<ThinningGone>;
  held: boolean;
}

export interface UndoCorrected {
  statistic_id: string;
  metadata_id: number;
  unit: string | null;
  hours: Array<Array<number>>;
  short: Array<Array<number>>;
  start: number;
  later: number;
  by: number;
  step: number;
}

export interface UndoRescuedHours {
  statistic_id: string;
  metadata_id: number;
  unit: string | null;
  rows: number;
  first: number;
  last: number;
  before: number;
  shift: number;
  carry?: [number, number | null] | null;
  gap?: boolean;
}

export interface UndoRows {
  states?: number;
  statistics?: number;
  events?: number;
  statistics_short_term?: number;
  influx?: number;
}

export interface UndoSaved {
  id: string;
  bytes: number;
  rows: UndoRows;
}

export interface UndoSpecNote {
  entities?: Array<string>;
  statistics?: Array<string>;
  event_types?: Array<string>;
  old_statistics?: Array<string>;
  rescued?: Array<UndoRescuedHours>;
  corrected?: Array<UndoCorrected>;
  influx?: Array<string>;
}

export interface UndoServiceCorrectedJump {
  statistic_id: string;
  at: number | null;
}

export interface UndoServiceMoved {
  statistic_id: string | null;
  target: string | null;
  mode: string | null;
}

export interface UndoServiceOfInflux {
  entities: number;
  times: boolean;
}

export interface UndoServicePreview {
  created: number;
  bytes: number;
  rows: UndoRows;
  spec: UndoSpecNote;
  undone: string | null;
  schema?: number;
  schema_ok: boolean;
  schema_changed: boolean;
  missing: Array<string>;
  enable: Array<string>;
  statistics_on: Array<string>;
  retention: Record<string, string>;
  need: number;
  free: number;
  kept_shorter?: number;
  go_again?: number;
  group_rules?: Record<string, string | null>;
  event_retention?: Record<string, number | null>;
  include?: Array<string>;
  statistics_limits?: boolean;
  events_go_again?: Array<string>;
  moved?: UndoServiceMoved;
  rescued?: UndoServiceRescued;
  corrected?: UndoServiceCorrectedJump;
  influx?: UndoServiceOfInflux;
}

export interface UndoServiceRescued {
  statistics: number;
  copy: string | null;
  hours: number | null;
}

export interface UndoServiceUndone {
  added?: UndoRows;
  skipped?: UndoRows;
  recreated?: Array<string>;
  removed?: number;
  changed?: number;
  corrected?: number;
  enabled?: Array<string>;
  statistics_on?: Array<string>;
  retention?: Record<string, string>;
  include?: Array<string>;
  group_rules?: Record<string, string | null>;
  event_retention?: Record<string, number | null>;
  statistics_limits?: boolean;
}

export interface UnusedStatisticsListed {
  items: Array<UnusedStatisticsUnused>;
  bytes: number;
  off: Array<string>;
  packages: boolean;
}

export interface UnusedStatisticsSwitchedOn {
  stats_off: Array<string>;
  packages_missing: boolean;
  restart_required: boolean;
}

export interface UnusedStatisticsUnused {
  statistic_id: string;
  bytes: number;
  rows: number;
  last: number | null;
  kind: string;
  name?: string;
  source?: string | null;
}

export interface UsageHelper {
  domain: string;
  title: string;
}

export interface UsageLine {
  file: string;
  line: number;
}

export interface UsageNeed {
  dashboard: string;
  card: string;
  days: number;
}

export interface UsageSwitchedOffUser {
  type: string;
  id?: string;
  domain?: string;
  title?: string;
}

export interface UsageUses {
  automations: Array<string>;
  scripts: Array<string>;
  helpers: Array<UsageHelper>;
  dashboards: Array<UsageNeed>;
  energy: boolean;
  history_readers: Array<UsageHelper>;
  min_days: number;
  statistics_cards: Array<string>;
  yaml: Array<UsageLine>;
  dynamic: Array<string>;
  dashboard_cards: Array<string>;
  inactive: Array<UsageSwitchedOffUser>;
  unknown: boolean;
  outside: Array<OutsideUsageReader>;
  unseen: Array<string>;
}

export interface WatchFailed extends WatchNeighbour {
  since: number | null;
}

export interface WatchHint {
  id: string;
  at: number;
  title: string;
  disabled: Array<WatchNeighbour>;
  failed: Array<WatchFailed>;
}

export interface WatchNeighbour {
  entity_id: string;
  name: string;
}

export interface WriteHeatmapDay {
  date: string;
  hours: Array<number | null>;
  starts: Array<number | null>;
  spans: Array<number>;
}

export interface WriteHeatmapGrid {
  days: Array<WriteHeatmapDay>;
  total: number;
  peak: WriteHeatmapPeak | null;
  max: number;
}

export interface WriteHeatmapHeatmap extends WriteHeatmapGrid {
  keep_days: number;
}

export interface WriteHeatmapPeak {
  date: string;
  hour: number;
  rows: number;
  start: number;
}
