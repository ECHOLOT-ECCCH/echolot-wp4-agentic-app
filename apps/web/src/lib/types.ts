/** Shapes of the API's responses (apps/server/src/echolot_app/schemas.py). */

export interface Workspace {
  id: string
  name: string
  description: string | null
  created_at: string
  updated_at: string
}

export type FileKind = 'input' | 'result' | 'export'

export interface FileMeta {
  format?: 'csv' | 'tsv' | 'json' | 'jsonl' | null
  record_count?: number
  columns?: string[]
  encoding?: string
  dialect?: { delimiter: string; quotechar: string }
  json_path?: string
  ragged_rows?: number
  invalid_count?: number
  error?: string
  /** Records that hold records (docs/PLAN.md M7.10): their values' paths, and the fields the
   *  list of records shows after the label (the first few until chosen). */
  nested?: boolean
  paths?: string[]
  list_columns?: string[]
  /** A scan or PDF (docs/PLAN.md M10.2): its pages and their sizes in pixels, which the
   *  annotations drawn over a page use. */
  pages?: PagesMeta
  /** Set on a file imported from NeoWiki (docs/PLAN.md M7.4). */
  neowiki?: NeoWikiOrigin
  [key: string]: unknown
}

export interface PagesMeta {
  kind: 'image' | 'pdf'
  count: number
  sizes: [number, number][]
}

/** A region of a page as the reading model gave it (docs/PLAN.md M10.3); box in page pixels. */
export interface ReadRegion {
  kind: string
  writing: 'typed' | 'handwritten' | 'none'
  box?: { x: number; y: number; w: number; h: number }
  text?: string
  rows?: string[][]
  description?: string
}

export interface ReadName {
  kind: string
  text: string
  normal: string
  region: number | null
}

/** What was read on a page: with the setup's latest version (current) or an earlier one. */
export interface PageAnnotations {
  status: 'not read' | 'read' | 'skipped' | 'left' | 'failed'
  reason?: string | null
  model?: string
  current?: boolean
  page_type?: string
  unclear?: string
  regions: ReadRegion[]
  names: ReadName[]
}

/** Where reading the workspace's pages stands, for the approval cards. */
/** One row of the setup: a topic, what was chosen, and how it was settled (PLAN M10.4). */
export interface SetupRow {
  topic?: string
  what: string
  choice: string
  state?: 'chosen' | 'asking' | 'to ask' | 'not needed' | 'usual'
  why?: string
}

/** Where the setup's questions stand. */
export interface SetupQuestions {
  rows: SetupRow[]
  questions: number
  answered: number
  next: string | null
  next_what: string | null
  number: number | null
}

export interface AnnotationState {
  pages: number
  counts: Record<string, number>
  model: string
  setup: {
    version: number
    agreed: boolean
    table: SetupRow[]
    questions?: SetupQuestions
  } | null
}

export interface FileRecord {
  id: string
  workspace_id: string
  kind: FileKind
  name: string
  size: number
  sha256: string | null
  mime: string | null
  meta: FileMeta
  created_at: string
}

export interface RecordRow {
  row: number
  record: Record<string, unknown>
}

export interface RecordsPage {
  total: number
  offset: number
  columns: string[]
  records: RecordRow[]
}

export interface TaskNotes {
  markdown: string
  updated_at: string
}

export interface Conversation {
  id: string
  workspace_id: string
  title: string
  created_at: string
  updated_at: string
}

export type UiActionType = 'open_file' | 'open_task' | 'open_script' | 'open_run' | 'open_mapping'

export interface UiAction {
  type: UiActionType
  file_id?: string
  script_version?: number
  run_id?: string
  row?: number
  mapping_version?: number
  /** open_file on a scan or PDF: the page to show, from 1 (docs/PLAN.md M10.2). */
  page?: number
}

export interface ToolResultPayload {
  summary?: string
  data?: Record<string, unknown>
  artifacts?: { file_id: string; name: string; kind: string }[]
  cost?: Record<string, unknown>
}

export function isPagesFile(file: FileRecord): file is FileRecord & { meta: { pages: PagesMeta } } {
  return typeof file.meta.pages?.count === 'number'
}

export function isRecordsFile(file: FileRecord): boolean {
  return Boolean(file.meta.format) && typeof file.meta.record_count === 'number'
}

export interface ScriptSummary {
  id: string
  version: number
  note: string | null
  author: 'agent' | 'user'
  services: string[]
  sha256: string
  created_at: string
}

export interface ScriptRecord extends ScriptSummary {
  workspace_id: string
  code: string
}

export type RunStatus = 'queued' | 'running' | 'done' | 'failed' | 'cancelled'

export interface RunRecord {
  id: string
  workspace_id: string
  script_version: number | null
  services: string[]
  input_file_id: string
  input_file_name: string | null
  parent_run_id: string | null
  record_limit: number | null
  selected_rows: number | null
  concurrency: number
  script_params: Record<string, unknown>
  purpose: string | null
  status: RunStatus
  executor: string
  progress: { done?: number; total?: number; ok?: number; error?: number }
  counts: { total?: number; ok?: number; error?: number }
  result_file_id: string | null
  error: string | null
  submitted_by: 'agent' | 'user'
  created_at: string
  started_at: string | null
  finished_at: string | null
}

export interface RunRow {
  row: number
  status: 'ok' | 'error' | null
  error: string | null
  ms: number | null
  input: Record<string, unknown>
  output: Record<string, unknown>
}

export interface RunRowsPage {
  total: number
  offset: number
  run_status: RunStatus
  input_columns: string[]
  output_columns: string[]
  rows: RunRow[]
}

export function isTerminal(status: RunStatus): boolean {
  return status === 'done' || status === 'failed' || status === 'cancelled'
}

// --- accounts and models (docs/PLAN.md 7.11) ---------------------------------------------------

export interface User {
  id: string
  email: string
  name: string
  is_admin: boolean
  is_active: boolean
  created_at: string
  last_login_at: string | null
  /** A request for an account stays "unconfirmed", then "pending", until approved (PLAN 7.12). */
  status: 'unconfirmed' | 'pending' | 'approved'
  organisation: string
  purpose: string
  email_confirmed_at: string | null
  approved_at: string | null
}

/** Whether people can ask for an account here, and who reviews the requests (PLAN 7.12). */
export interface RegistrationInfo {
  enabled: boolean
  reviewer: string
}

export interface RegisterForm {
  email: string
  name: string
  organisation: string
  purpose: string
  /** A field people never see: robots fill it in. */
  website: string
}

/** A new account or a reset: the temporary password is shown once. */
export interface UserWithPassword {
  user: User
  password: string | null
}

export interface Vendor {
  name: string
  label: string
  needs_key: boolean
  needs_base_url: boolean
  key_url: string
  suggested: { id: string; label: string }[]
  has_key: boolean
  key_hint: string
  base_url: string | null
  key_updated_at: string | null
  key_last_used_at: string | null
}

/** A key for an outside service that ECHOLOT calls for the user, e.g. Wikifier (PLAN 7.11). */
export interface ServiceKey {
  name: string
  label: string
  used_for: string
  key_url: string
  has_key: boolean
  key_hint: string
  key_updated_at: string | null
  key_last_used_at: string | null
}

export interface ModelInfo {
  id: string
  label: string
  suggested: boolean
}

export interface ModelListing {
  models: ModelInfo[]
  error: string | null
}

export interface ModelChoice {
  provider: string
  model_id: string
  source: 'server' | 'own'
  server_model: { provider: string; model_id: string } | null
  ready: boolean
  problem: string | null
}

export interface ProbeResult {
  ok: boolean
  model_id: string
  latency_ms: number
  message: string
}

// --- NeoWiki (docs/PLAN.md 12h) ----------------------------------------------------------------

export interface NeoWikiAccount {
  /** The bot password's user name (Name@bot); the password never comes back. */
  username: string
  updated_at: string
  last_used_at: string | null
}

/** Whether this server has a NeoWiki, and the user's account there. */
export interface NeoWikiStatus {
  enabled: boolean
  url: string | null
  account: NeoWikiAccount | null
}

/** A property of a Schema as NeoWiki defines it; constraints are `{value, severity}`. */
export interface NeoWikiPropertyDefinition {
  type: string
  description?: string
  required?: { value: unknown; severity?: string }
  multiple?: { value: unknown; severity?: string }
  [key: string]: unknown
}

export interface NeoWikiViolationCount {
  property: string
  code: string
  severity: string
  records: number
}

/** `meta.neowiki` of an imported file: where it came from and what the check found. */
export interface NeoWikiOrigin {
  wiki: string
  schema: string
  account: string
  imported_at: string
  count: number
  complete: boolean
  /** "tree" for records as trees (M7.10); missing on files imported before, with flat records. */
  records?: string
  /** Where NeoWiki shows a Subject, with `{id}` for its ID. */
  subject_url?: string
  /** The linked records read in full, by column path: "*" is every link one step away, []
   *  none. Missing on files imported before imports read them (their labels only). */
  follow?: string[]
  linked?: { read: number; unreadable: number; unused_paths: string[] }
  schema_definition?: {
    propertyDefinitions?: Record<string, NeoWikiPropertyDefinition>
    [key: string]: unknown
  }
  check?: { records_wanting: number; violations: NeoWikiViolationCount[] }
}

/** What a change to one field would do (a preview), or did (a write-back), in this order. */
export type NeoWikiOutcome =
  | 'write'
  | 'replace'
  | 'add'
  | 'remove'
  | 'create'
  | 'written'
  | 'replaced'
  | 'added'
  | 'removed'
  | 'created'
  | 'same'
  | 'different'
  | 'no_value'
  | 'missing'
  | 'not_found'
  | 'conflict'
  | 'refused'
  | 'failed'

/** An import from NeoWiki; without ``follow`` it reads every link one step away. */
export interface NeoWikiImportRequest {
  schema_name: string
  limit: number
  follow?: string[]
}

/** One property in a Schema's shape (`GET /api/neowiki/schemas/{name}`). */
export interface NeoWikiShapeProperty {
  name: string
  type: string
  /** The path an import gives it, where that differs from its name. */
  column?: string
  required?: boolean
  multiple?: boolean
  description?: string
  part_of_the_record?: string[]
  fields?: NeoWikiShapeProperty[]
  links_to?: string[]
}

/** A Schema's whole shape: its properties, its parts with their fields, its links. */
export interface NeoWikiSchemaShape {
  schema_name: string
  description: string | null
  dependent: boolean
  properties: NeoWikiShapeProperty[]
  links: Record<string, string[]>
  linked_records: Record<string, string[]>
}

/** One row of the mapping (docs/PLAN.md M7.11): a field of the record, by its path, and where
 *  its value comes from. */
export interface MappingRow {
  field: string
  /** A template over the run's output columns and the record's fields, or fixed text. */
  value: string
  if_set: 'keep' | 'replace' | 'add'
  if_empty: 'skip' | 'remove'
  /** A link (M7.12): the Schema of the records it points to, when it can point to several. */
  target?: string | null
  /** A link: how its record is found, "Label" (by name) or one of the record's fields. */
  find_by?: string
  /** A link: when no record is found, leave the field alone or create the record. */
  if_none?: 'skip' | 'create'
  /** A link that creates its record: the new record's values by field ("Label" its name). */
  create?: Record<string, string>
  /** A part (M7.13): its fields' values; a field linking to a record names it by its name. */
  fields?: Record<string, string>
  /** A part: the fields that pick the part the record has; none matching, one is added. */
  match?: string[]
}

/** A version of the workspace's mapping: where a write-back puts values in NeoWiki. */
export interface NeoWikiMapping {
  id: string
  version: number
  schema_name: string
  rows: MappingRow[]
  note: string | null
  author: 'agent' | 'user'
  created_at: string
}

/** One field of one record in a write-back: what it would do (preview) or did (report). */
export interface NeoWikiChange {
  row: number
  rule: number
  field: string
  title: string | null
  record_url: string | null
  page_id: number | null
  subject: string | null
  schema_name: string | null
  property: string | null
  before: string[]
  after: string[]
  outcome: string
  reason: string
  violations: string[]
  diff_url: string | null
}

/** A record in a preview: its changes, and the record as a tree to show them on. */
export interface NeoWikiExample {
  row: number
  title: string | null
  record_url: string | null
  changes: NeoWikiChange[]
  record: Record<string, unknown>
}

export interface NeoWikiPreview {
  wiki: string | null
  schema_name: string
  mapping_version: number
  rows: MappingRow[]
  records: number
  changes: number
  counts: Record<string, number>
  rules: { field: string; counts: Record<string, number> }[]
  examples: NeoWikiExample[]
}

export interface NeoWikiWriteback {
  id: string
  run_id: string
  status: 'running' | 'done' | 'failed'
  total: number
  done: number
  counts: Record<string, number>
  /** The version of the mapping it followed, as it was. */
  mapping: { version: number; schema_name: string; rows: MappingRow[] }
  report_file_id: string | null
  error: string | null
  created_at: string
  finished_at: string | null
}
