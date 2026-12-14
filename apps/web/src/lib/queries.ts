import {
  keepPreviousData,
  type QueryClient,
  useMutation,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query'

import { api } from '@/lib/api'
import { isTerminal } from '@/lib/types'
import type {
  AnnotationState,
  Conversation,
  FileRecord,
  ModelChoice,
  ModelListing,
  NeoWikiAccount,
  NeoWikiImportRequest,
  MappingRow,
  NeoWikiMapping,
  NeoWikiPreview,
  NeoWikiSchemaShape,
  NeoWikiStatus,
  NeoWikiWriteback,
  PageAnnotations,
  ProbeResult,
  RegisterForm,
  RegistrationInfo,
  User,
  UserWithPassword,
  ServiceKey,
  Vendor,
  RecordsPage,
  RunRecord,
  RunRowsPage,
  ScriptRecord,
  ScriptSummary,
  TaskNotes,
  UiAction,
  Workspace,
} from '@/lib/types'

export const keys = {
  me: ['me'] as const,
  registration: ['registration'] as const,
  users: ['admin', 'users'] as const,
  vendors: ['vendors'] as const,
  vendorModels: (provider: string) => ['vendors', provider, 'models'] as const,
  serviceKeys: ['service-keys'] as const,
  modelChoice: ['me', 'model'] as const,
  workspaces: ['workspaces'] as const,
  workspace: (id: string) => ['workspaces', id] as const,
  files: (workspaceId: string) => ['workspaces', workspaceId, 'files'] as const,
  records: (workspaceId: string, fileId: string, offset: number, limit: number) =>
    ['workspaces', workspaceId, 'files', fileId, 'records', { offset, limit }] as const,
  task: (workspaceId: string) => ['workspaces', workspaceId, 'task'] as const,
  scripts: (workspaceId: string) => ['workspaces', workspaceId, 'scripts'] as const,
  script: (workspaceId: string, version: number | 'latest') =>
    ['workspaces', workspaceId, 'scripts', version] as const,
  runs: (workspaceId: string) => ['workspaces', workspaceId, 'runs'] as const,
  run: (workspaceId: string, runId: string) => ['workspaces', workspaceId, 'runs', runId] as const,
  runRows: (workspaceId: string, runId: string, params: { params: string; runStatus: string }) =>
    ['workspaces', workspaceId, 'runs', runId, 'rows', params] as const,
  conversations: (workspaceId: string) => ['workspaces', workspaceId, 'conversations'] as const,
  messages: (workspaceId: string, conversationId: string) =>
    ['workspaces', workspaceId, 'conversations', conversationId, 'messages'] as const,
  pageAnnotations: (workspaceId: string, fileId: string, page: number, revision: number) =>
    ['workspaces', workspaceId, 'files', fileId, 'pages', page, 'annotations', revision] as const,
  annotation: (workspaceId: string, version: number | null) =>
    ['workspaces', workspaceId, 'annotation', version] as const,
  neowiki: ['neowiki'] as const,
  neowikiSchemas: ['neowiki', 'schemas'] as const,
  neowikiWrites: (workspaceId: string, runId: string) =>
    ['workspaces', workspaceId, 'runs', runId, 'neowiki-writes'] as const,
  neowikiWrite: (workspaceId: string, runId: string, writeId: string) =>
    ['workspaces', workspaceId, 'runs', runId, 'neowiki-writes', writeId] as const,
  neowikiPreview: (workspaceId: string, runId: string, version: number | null) =>
    ['workspaces', workspaceId, 'runs', runId, 'neowiki-preview', version] as const,
  neowikiSchema: (name: string) => ['neowiki', 'schemas', name] as const,
  mappings: (workspaceId: string) => ['workspaces', workspaceId, 'mappings'] as const,
  mapping: (workspaceId: string, version: number) =>
    ['workspaces', workspaceId, 'mappings', version] as const,
}

const base = (workspaceId: string) => `/api/workspaces/${workspaceId}`

export function useWorkspaces() {
  return useQuery({ queryKey: keys.workspaces, queryFn: () => api<Workspace[]>('/api/workspaces') })
}

export function useWorkspace(workspaceId: string) {
  return useQuery({
    queryKey: keys.workspace(workspaceId),
    queryFn: () => api<Workspace>(base(workspaceId)),
  })
}

export function useCreateWorkspace() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: { name: string; description?: string }) =>
      api<Workspace>('/api/workspaces', { method: 'POST', json: body }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: keys.workspaces }),
  })
}

export function useDeleteWorkspace() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (workspaceId: string) => api<void>(base(workspaceId), { method: 'DELETE' }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: keys.workspaces }),
  })
}

export function useFiles(workspaceId: string) {
  return useQuery({
    queryKey: keys.files(workspaceId),
    queryFn: () => api<FileRecord[]>(`${base(workspaceId)}/files`),
  })
}

export function useDeleteFile(workspaceId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (fileId: string) =>
      api<void>(`${base(workspaceId)}/files/${fileId}`, { method: 'DELETE' }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: keys.files(workspaceId) }),
  })
}

/** The fields a list of nested records shows after the label (docs/PLAN.md M7.10). */
export function useSetListColumns(workspaceId: string, fileId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (columns: string[]) =>
      api<FileRecord>(`${base(workspaceId)}/files/${fileId}/list-columns`, {
        method: 'PUT',
        json: { columns },
      }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: keys.files(workspaceId) }),
  })
}

export function useRecords(workspaceId: string, fileId: string, offset: number, limit: number) {
  return useQuery({
    queryKey: keys.records(workspaceId, fileId, offset, limit),
    queryFn: () =>
      api<RecordsPage>(
        `${base(workspaceId)}/files/${fileId}/records?offset=${offset}&limit=${limit}`,
      ),
    placeholderData: keepPreviousData,
    staleTime: 60_000,
  })
}

export function useTask(workspaceId: string) {
  return useQuery({
    queryKey: keys.task(workspaceId),
    queryFn: () => api<TaskNotes>(`${base(workspaceId)}/task`),
  })
}

export function useSaveTask(workspaceId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (markdown: string) =>
      api<TaskNotes>(`${base(workspaceId)}/task`, { method: 'PUT', json: { markdown } }),
    onSuccess: (task) => queryClient.setQueryData(keys.task(workspaceId), task),
  })
}

export function useScripts(workspaceId: string) {
  return useQuery({
    queryKey: keys.scripts(workspaceId),
    queryFn: () => api<ScriptSummary[]>(`${base(workspaceId)}/scripts`),
  })
}

export function useScript(workspaceId: string, version: number | null) {
  return useQuery({
    queryKey: keys.script(workspaceId, version ?? 0),
    queryFn: () => api<ScriptRecord>(`${base(workspaceId)}/scripts/${version}`),
    enabled: version !== null,
    staleTime: Infinity, // a version never changes
  })
}

export function useSaveScript(workspaceId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: { code: string; note?: string }) =>
      api<ScriptRecord>(`${base(workspaceId)}/scripts`, { method: 'POST', json: body }),
    onSuccess: (script) => {
      queryClient.setQueryData(keys.script(workspaceId, script.version), script)
      void queryClient.invalidateQueries({ queryKey: keys.scripts(workspaceId), exact: true })
    },
  })
}

const RUN_REFRESH_MS = 2000

/** A run that finished stored its result file; the file list should show it. */
function refreshFilesWhenFinished(
  queryClient: QueryClient,
  workspaceId: string,
  before: RunRecord[],
  after: RunRecord[],
) {
  const wasRunning = new Set(before.filter((r) => !isTerminal(r.status)).map((r) => r.id))
  if (after.some((r) => wasRunning.has(r.id) && isTerminal(r.status))) {
    void queryClient.invalidateQueries({ queryKey: keys.files(workspaceId), exact: true })
  }
}

export function useRuns(workspaceId: string) {
  const queryClient = useQueryClient()
  return useQuery({
    queryKey: keys.runs(workspaceId),
    queryFn: async () => {
      const runs = await api<RunRecord[]>(`${base(workspaceId)}/runs`)
      const before = queryClient.getQueryData<RunRecord[]>(keys.runs(workspaceId)) ?? []
      refreshFilesWhenFinished(queryClient, workspaceId, before, runs)
      return runs
    },
    // follow unfinished runs; nothing to poll once all are finished
    refetchInterval: (query) =>
      query.state.data?.some((r) => !isTerminal(r.status)) ? RUN_REFRESH_MS : false,
  })
}

export function useRun(workspaceId: string, runId: string) {
  const queryClient = useQueryClient()
  return useQuery({
    queryKey: keys.run(workspaceId, runId),
    queryFn: async () => {
      const run = await api<RunRecord>(`${base(workspaceId)}/runs/${runId}`)
      const before = queryClient.getQueryData<RunRecord>(keys.run(workspaceId, runId))
      refreshFilesWhenFinished(queryClient, workspaceId, before ? [before] : [], [run])
      return run
    },
    refetchInterval: (query) =>
      query.state.data && isTerminal(query.state.data.status) ? false : RUN_REFRESH_MS,
  })
}

export interface RowsFilter {
  status?: 'ok' | 'error'
  field?: string
  equals?: string
}

export function useRunRows(
  workspaceId: string,
  run: RunRecord | undefined,
  offset: number,
  limit: number,
  filter: RowsFilter = {},
) {
  const runId = run?.id ?? ''
  const runStatus = run?.status ?? 'queued'
  const query = new URLSearchParams({ offset: String(offset), limit: String(limit) })
  if (filter.status) query.set('status', filter.status)
  if (filter.field) query.set('field', filter.field)
  if (filter.equals !== undefined) query.set('equals', filter.equals)
  const params = query.toString()
  return useQuery({
    // the run's status is in the key: the rows appear when the run is done
    queryKey: keys.runRows(workspaceId, runId, { params, runStatus }),
    queryFn: () => api<RunRowsPage>(`${base(workspaceId)}/runs/${runId}/rows?${params}`),
    enabled: Boolean(run?.result_file_id),
    placeholderData: keepPreviousData,
  })
}

export interface RunStart {
  file_id: string
  script_version?: number
  limit?: number
  purpose?: string
}

function useRunMutation<T>(workspaceId: string, request: (arg: T) => Promise<RunRecord>) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: request,
    onSuccess: (run) => {
      queryClient.setQueryData(keys.run(workspaceId, run.id), run)
      void queryClient.invalidateQueries({ queryKey: keys.runs(workspaceId), exact: true })
      void queryClient.invalidateQueries({ queryKey: keys.files(workspaceId), exact: true })
    },
  })
}

export function useStartRun(workspaceId: string) {
  return useRunMutation(workspaceId, (body: RunStart) =>
    api<RunRecord>(`${base(workspaceId)}/runs`, { method: 'POST', json: body }),
  )
}

export function useCancelRun(workspaceId: string) {
  return useRunMutation(workspaceId, (runId: string) =>
    api<RunRecord>(`${base(workspaceId)}/runs/${runId}/cancel`, { method: 'POST' }),
  )
}

export function useRetryFailed(workspaceId: string) {
  return useRunMutation(workspaceId, (runId: string) =>
    api<RunRecord>(`${base(workspaceId)}/runs/${runId}/retry-failed`, { method: 'POST' }),
  )
}

export function runExportUrl(workspaceId: string, runId: string, format: 'csv' | 'jsonl') {
  return `${base(workspaceId)}/runs/${runId}/export?format=${format}`
}

export function useConversations(workspaceId: string) {
  return useQuery({
    queryKey: keys.conversations(workspaceId),
    queryFn: () => api<Conversation[]>(`${base(workspaceId)}/conversations`),
  })
}

export function useCreateConversation(workspaceId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: () =>
      api<Conversation>(`${base(workspaceId)}/conversations`, { method: 'POST', json: {} }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: keys.conversations(workspaceId) }),
  })
}

/** Refetch what a tool's ui-action points at: the tool may just have written it. */
export function refreshAfterAction(
  queryClient: QueryClient,
  workspaceId: string,
  action: UiAction,
) {
  if (action.type === 'open_task') {
    void queryClient.invalidateQueries({ queryKey: keys.task(workspaceId) })
  } else if (action.type === 'open_file') {
    void queryClient.invalidateQueries({ queryKey: keys.files(workspaceId) })
  } else if (action.type === 'open_script') {
    void queryClient.invalidateQueries({ queryKey: keys.scripts(workspaceId), exact: true })
  } else if (action.type === 'open_run') {
    void queryClient.invalidateQueries({ queryKey: keys.runs(workspaceId) })
  } else if (action.type === 'open_mapping') {
    void queryClient.invalidateQueries({ queryKey: keys.mappings(workspaceId), exact: true })
  }
}

/** Refetch what an agent turn can change: files, task notes, script versions, runs, mappings,
 *  the setup for reading pages. */
export function refreshAfterTurn(queryClient: QueryClient, workspaceId: string) {
  void queryClient.invalidateQueries({ queryKey: keys.files(workspaceId), exact: true })
  void queryClient.invalidateQueries({ queryKey: keys.task(workspaceId) })
  void queryClient.invalidateQueries({ queryKey: keys.scripts(workspaceId), exact: true })
  void queryClient.invalidateQueries({ queryKey: keys.runs(workspaceId), exact: true })
  void queryClient.invalidateQueries({ queryKey: keys.mappings(workspaceId), exact: true })
  void queryClient.invalidateQueries({ queryKey: ['workspaces', workspaceId, 'annotation'] })
}

// --- accounts (docs/PLAN.md 7.11) --------------------------------------------------------------

export function useMe() {
  return useQuery({
    queryKey: keys.me,
    queryFn: () => api<User>('/api/me'),
    retry: false,
    staleTime: 5 * 60_000,
  })
}

export function useLogin() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: { email: string; password: string }) =>
      api<User>('/api/auth/login', { method: 'POST', json: body }),
    onSuccess: (user) => {
      // whatever was cached belonged to the session before
      queryClient.clear()
      queryClient.setQueryData(keys.me, user)
    },
  })
}

export function useLogout() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: () => api<void>('/api/auth/logout', { method: 'POST' }),
    onSettled: () => queryClient.clear(),
  })
}

export function useChangePassword() {
  return useMutation({
    mutationFn: (body: { current_password: string; new_password: string }) =>
      api<void>('/api/me/password', { method: 'POST', json: body }),
  })
}

export function useUsers(enabled: boolean) {
  return useQuery({
    queryKey: keys.users,
    queryFn: () => api<User[]>('/api/admin/users'),
    enabled,
  })
}

export function useCreateUser() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: { email: string; name: string; is_admin: boolean }) =>
      api<UserWithPassword>('/api/admin/users', { method: 'POST', json: body }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: keys.users }),
  })
}

export function useUpdateUser() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ id, ...body }: { id: string; is_admin?: boolean; is_active?: boolean }) =>
      api<User>(`/api/admin/users/${id}`, { method: 'PATCH', json: body }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: keys.users }),
  })
}

export function useResetPassword() {
  return useMutation({
    mutationFn: (userId: string) =>
      api<UserWithPassword>(`/api/admin/users/${userId}/reset-password`, { method: 'POST' }),
  })
}

// --- requests for an account (docs/PLAN.md 7.12) ----------------------------------------------

export function useRegistrationInfo() {
  return useQuery({
    queryKey: keys.registration,
    queryFn: () => api<RegistrationInfo>('/api/auth/registration'),
    retry: false,
    staleTime: 5 * 60_000,
  })
}

export function useRegister() {
  return useMutation({
    mutationFn: (body: RegisterForm) =>
      api<{ status: 'check_email' }>('/api/auth/register', { method: 'POST', json: body }),
  })
}

export function useConfirmEmail() {
  return useMutation({
    mutationFn: (body: { token: string; password: string }) =>
      api<{ status: 'pending' }>('/api/auth/confirm-email', { method: 'POST', json: body }),
  })
}

export function useApproveRequest() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (userId: string) =>
      api<User>(`/api/admin/users/${userId}/approve`, { method: 'POST' }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: keys.users }),
  })
}

export function useRejectRequest() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (userId: string) =>
      api<void>(`/api/admin/users/${userId}/reject`, { method: 'POST' }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: keys.users }),
  })
}

// --- model vendors, keys and the model choice (docs/PLAN.md 7.11) ------------------------------

export function useVendors() {
  return useQuery({ queryKey: keys.vendors, queryFn: () => api<Vendor[]>('/api/vendors') })
}

function afterKeyChange(queryClient: QueryClient, provider: string) {
  void queryClient.invalidateQueries({ queryKey: keys.vendors })
  void queryClient.invalidateQueries({ queryKey: keys.modelChoice })
  queryClient.removeQueries({ queryKey: keys.vendorModels(provider) })
}

export function useSaveKey() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({
      provider,
      ...body
    }: {
      provider: string
      api_key?: string
      base_url?: string
    }) => api<Vendor>(`/api/me/keys/${provider}`, { method: 'PUT', json: body }),
    onSuccess: (_vendor, { provider }) => afterKeyChange(queryClient, provider),
  })
}

export function useDeleteKey() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (provider: string) => api<void>(`/api/me/keys/${provider}`, { method: 'DELETE' }),
    onSuccess: (_void, provider) => afterKeyChange(queryClient, provider),
  })
}

export function useTestKey() {
  return useMutation({
    mutationFn: ({ provider, model_id }: { provider: string; model_id?: string }) =>
      api<ProbeResult>(`/api/me/keys/${provider}/test`, { method: 'POST', json: { model_id } }),
  })
}

export function useVendorModels(provider: string | null) {
  return useQuery({
    queryKey: keys.vendorModels(provider ?? ''),
    queryFn: () => api<ModelListing>(`/api/vendors/${provider}/models`),
    enabled: Boolean(provider),
    staleTime: 10 * 60_000,
  })
}

export function useModelChoice() {
  return useQuery({ queryKey: keys.modelChoice, queryFn: () => api<ModelChoice>('/api/me/model') })
}

export function useSetModelChoice() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: { provider: string | null; model_id?: string }) =>
      api<ModelChoice>('/api/me/model', { method: 'PUT', json: body }),
    onSuccess: (choice) => queryClient.setQueryData(keys.modelChoice, choice),
  })
}

// --- the user's keys for outside services (docs/PLAN.md 7.11) ---------------------------------

export function useServiceKeys() {
  return useQuery({
    queryKey: keys.serviceKeys,
    queryFn: () => api<ServiceKey[]>('/api/me/service-keys'),
  })
}

export function useSaveServiceKey() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ name, api_key }: { name: string; api_key: string }) =>
      api<ServiceKey>(`/api/me/service-keys/${name}`, { method: 'PUT', json: { api_key } }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: keys.serviceKeys }),
  })
}

export function useDeleteServiceKey() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (name: string) => api<void>(`/api/me/service-keys/${name}`, { method: 'DELETE' }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: keys.serviceKeys }),
  })
}

// --- NeoWiki: the user's account, import and write-back (docs/PLAN.md 12h) --------------------

export function useNeoWiki() {
  return useQuery({
    queryKey: keys.neowiki,
    queryFn: () => api<NeoWikiStatus>('/api/neowiki'),
    staleTime: 60_000,
  })
}

/** The account in the cached status: the answers carry it. A new or removed account also
 *  drops the Schemas, which were read (or refused) with the account before. */
function cacheNeoWikiAccount(
  queryClient: QueryClient,
  account: NeoWikiAccount | null,
  { changed }: { changed: boolean },
) {
  queryClient.setQueryData<NeoWikiStatus>(keys.neowiki, (status) =>
    status ? { ...status, account } : status,
  )
  if (changed) queryClient.removeQueries({ queryKey: keys.neowikiSchemas })
}

/** Signs in with the bot password first: stored only when NeoWiki accepts it. */
export function useSaveNeoWikiAccount() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: { username: string; password: string }) =>
      api<NeoWikiAccount>('/api/me/neowiki-account', { method: 'PUT', json: body }),
    onSuccess: (account) => cacheNeoWikiAccount(queryClient, account, { changed: true }),
  })
}

export function useTestNeoWikiAccount() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: () => api<NeoWikiAccount>('/api/me/neowiki-account/test', { method: 'POST' }),
    onSuccess: (account) => cacheNeoWikiAccount(queryClient, account, { changed: false }),
  })
}

export function useDeleteNeoWikiAccount() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: () => api<void>('/api/me/neowiki-account', { method: 'DELETE' }),
    onSuccess: () => cacheNeoWikiAccount(queryClient, null, { changed: true }),
  })
}

export function useNeoWikiSchemas() {
  return useQuery({
    queryKey: keys.neowikiSchemas,
    queryFn: () => api<string[]>('/api/neowiki/schemas'),
    staleTime: 5 * 60_000,
  })
}

/** One request to the wiki per record: it can take a while. */
export function useImportFromNeoWiki(workspaceId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: NeoWikiImportRequest) =>
      api<FileRecord>(`${base(workspaceId)}/files/neowiki`, { method: 'POST', json: body }),
    // the file list has the new file before anyone opens it
    onSuccess: () =>
      queryClient.invalidateQueries({ queryKey: keys.files(workspaceId), exact: true }),
  })
}

/** A Schema's whole shape: its fields by path, its parts and links (for the mapping's editor). */
export function useNeoWikiSchema(name: string | null) {
  return useQuery({
    queryKey: keys.neowikiSchema(name ?? ''),
    queryFn: () =>
      api<NeoWikiSchemaShape>(`/api/neowiki/schemas/${encodeURIComponent(name ?? '')}`),
    enabled: Boolean(name),
    staleTime: 5 * 60_000,
    retry: false,
  })
}

/** The mapping's versions, newest first (docs/PLAN.md M7.11). */
export function useMappings(workspaceId: string) {
  return useQuery({
    queryKey: keys.mappings(workspaceId),
    queryFn: () => api<NeoWikiMapping[]>(`${base(workspaceId)}/neowiki/mappings`),
  })
}

/** A new version of the mapping, checked against the Schema in NeoWiki. */
export function useSaveMapping(workspaceId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: { schema_name: string; rows: MappingRow[]; note?: string }) =>
      api<NeoWikiMapping>(`${base(workspaceId)}/neowiki/mappings`, { method: 'POST', json: body }),
    onSuccess: () =>
      void queryClient.invalidateQueries({ queryKey: keys.mappings(workspaceId), exact: true }),
  })
}

/** What a write-back by a version of the mapping (the latest without one) would do, as of the
 *  import: nothing is written. */
export function useNeoWikiPreview(workspaceId: string, runId: string) {
  return useMutation({
    mutationFn: (version: number | null) =>
      api<NeoWikiPreview>(`${base(workspaceId)}/runs/${runId}/neowiki/preview`, {
        method: 'POST',
        json: { mapping_version: version },
      }),
  })
}

/** The same preview for a write-back the agent asks to make, on its approval card. */
export function useNeoWikiPreviewOf(workspaceId: string, runId: string, version: number | null) {
  return useQuery({
    queryKey: keys.neowikiPreview(workspaceId, runId, version),
    queryFn: () =>
      api<NeoWikiPreview>(`${base(workspaceId)}/runs/${runId}/neowiki/preview`, {
        method: 'POST',
        json: { mapping_version: version },
      }),
    retry: false, // a refusal is an answer: not a NeoWiki run, no mapping, a field it lacks
  })
}

export function useStartNeoWikiWrite(workspaceId: string, runId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (version: number | null) =>
      api<NeoWikiWriteback>(`${base(workspaceId)}/runs/${runId}/neowiki/writes`, {
        method: 'POST',
        json: { mapping_version: version },
      }),
    onSuccess: (write) => {
      queryClient.setQueryData(keys.neowikiWrite(workspaceId, runId, write.id), write)
      void queryClient.invalidateQueries({
        queryKey: keys.neowikiWrites(workspaceId, runId),
        exact: true,
      })
    },
  })
}

/** The run's write-backs, newest first. */
export function useNeoWikiWrites(workspaceId: string, runId: string) {
  return useQuery({
    queryKey: keys.neowikiWrites(workspaceId, runId),
    queryFn: () => api<NeoWikiWriteback[]>(`${base(workspaceId)}/runs/${runId}/neowiki/writes`),
  })
}

const WRITE_REFRESH_MS = 2000

/** One write-back, followed while it runs. When it ends, its report joins the file list. */
export function useNeoWikiWrite(workspaceId: string, runId: string, writeId: string | null) {
  const queryClient = useQueryClient()
  return useQuery({
    queryKey: keys.neowikiWrite(workspaceId, runId, writeId ?? ''),
    queryFn: async () => {
      const write = await api<NeoWikiWriteback>(
        `${base(workspaceId)}/runs/${runId}/neowiki/writes/${writeId}`,
      )
      const before = queryClient.getQueryData<NeoWikiWriteback>(
        keys.neowikiWrite(workspaceId, runId, write.id),
      )
      if (before?.status === 'running' && write.status !== 'running') {
        void queryClient.invalidateQueries({
          queryKey: keys.neowikiWrites(workspaceId, runId),
          exact: true,
        })
        void queryClient.invalidateQueries({ queryKey: keys.files(workspaceId), exact: true })
      }
      return write
    },
    enabled: Boolean(writeId),
    refetchInterval: (query) => (query.state.data?.status === 'running' ? WRITE_REFRESH_MS : false),
  })
}

/** What was read on a page (docs/PLAN.md M10.3). ``revision`` is the preview's: every page the
 *  agent opens is fetched again, so a preview that just ended is drawn. */
export function usePageAnnotations(
  workspaceId: string,
  fileId: string,
  page: number,
  revision: number,
) {
  return useQuery({
    queryKey: keys.pageAnnotations(workspaceId, fileId, page, revision),
    queryFn: () =>
      api<PageAnnotations>(`${base(workspaceId)}/files/${fileId}/pages/${page}/annotations`),
    placeholderData: keepPreviousData,
  })
}

/** A version of the setup and the pages per outcome with it, for the approval cards. */
export function useAnnotationState(workspaceId: string, version: number | null) {
  return useQuery({
    queryKey: keys.annotation(workspaceId, version),
    queryFn: () =>
      api<AnnotationState>(
        `${base(workspaceId)}/annotation${version ? `?version=${version}` : ''}`,
      ),
    retry: false,
  })
}
