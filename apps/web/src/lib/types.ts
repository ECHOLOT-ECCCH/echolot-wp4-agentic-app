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
  /** Set on a file imported from NeoWiki (docs/PLAN.md M7.4). */
  neowiki?: NeoWikiOrigin
  [key: string]: unknown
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

export type UiActionType = 'open_file' | 'open_task' | 'open_script' | 'open_run'

export interface UiAction {
  type: UiActionType
  file_id?: string
  script_version?: number
  run_id?: string
  row?: number
}

export interface ToolResultPayload {
  summary?: string
  data?: Record<string, unknown>
  artifacts?: { file_id: string; name: string; kind: string }[]
  cost?: Record<string, unknown>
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

export type NeoWikiOutcome =
  | 'write'
  | 'written'
  | 'same'
  | 'different'
  | 'conflict'
  | 'refused'
  | 'no_value'
  | 'missing'
  | 'failed'

/** An import from NeoWiki; without ``follow`` it reads every link one step away. */
export interface NeoWikiImportRequest {
  schema_name: string
  limit: number
  follow?: string[]
}

/** Which property gets which value: an output column of the run, put into a template. */
export interface NeoWikiMapping {
  property: string
  column: string
  template: string
  replace: boolean
}

/** One result row in a write-back: what it would do (preview) or did (report). */
export interface NeoWikiRowPlan {
  row: number
  subject: string | null
  page_id: number | null
  title: string | null
  value: string | null
  imported: unknown
  outcome: string
  reason: string
  violations: Record<string, unknown>[]
  /** the record's Special:Subject page in NeoWiki */
  record_url?: string | null
  diff_url: string | null
}

export interface NeoWikiPreview {
  wiki: string | null
  schema_name: string | null
  property: string
  property_type: string
  total: number
  counts: Record<string, number>
  examples: NeoWikiRowPlan[]
}

export interface NeoWikiWriteback {
  id: string
  run_id: string
  status: 'running' | 'done' | 'failed'
  total: number
  done: number
  counts: Record<string, number>
  mapping: NeoWikiMapping
  report_file_id: string | null
  error: string | null
  created_at: string
  finished_at: string | null
}
