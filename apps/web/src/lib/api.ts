/** Sent with every API request: the server refuses unsafe requests without it, which a page on
 *  another site cannot add (CSRF protection, docs/PLAN.md 7.11). */
export const REQUEST_HEADERS = { 'X-Echolot-Request': '1' } as const

/** Paths whose 401 is an answer, not a lost session. */
const NO_REDIRECT = ['/api/me', '/api/auth/login']

/** Send the browser to the sign-in page, coming back here afterwards. */
export function redirectToLogin() {
  if (window.location.pathname === '/login') return
  const next = window.location.pathname + window.location.search
  window.location.assign(`/login?next=${encodeURIComponent(next)}`)
}

/** Where to go after signing in: only a path on this site (no open redirect). */
export function safeNext(raw: string | null | undefined): string {
  if (!raw || !raw.startsWith('/') || raw.startsWith('//') || raw.startsWith('/\\')) return '/'
  if (raw.startsWith('/login')) return '/'
  return raw
}

/** The chat transport reports a refused turn with the response body: show its detail. */
export function chatErrorMessage(error: Error): string {
  try {
    const parsed = JSON.parse(error.message) as { detail?: unknown }
    if (typeof parsed.detail === 'string') return parsed.detail
  } catch {
    /* not JSON */
  }
  return error.message
}

export class ApiError extends Error {
  status: number
  detail: string

  constructor(status: number, detail: string) {
    super(detail)
    this.status = status
    this.detail = detail
  }
}

async function detailOf(response: Response): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: unknown }
    if (typeof body.detail === 'string') return body.detail
    if (body.detail) return JSON.stringify(body.detail)
  } catch {
    /* not JSON */
  }
  return response.statusText || `HTTP ${response.status}`
}

export interface ApiOptions extends Omit<RequestInit, 'body'> {
  json?: unknown
  body?: BodyInit | null
  /** Return the body as text whatever its content type (file contents: a .json artifact must
   *  not be parsed into an object). */
  asText?: boolean
}

export async function api<T>(path: string, options: ApiOptions = {}): Promise<T> {
  const { json, asText, headers, ...rest } = options
  const method = (rest.method ?? 'GET').toUpperCase()
  const init: RequestInit = {
    credentials: 'same-origin',
    ...rest,
    method,
    headers: {
      Accept: asText ? '*/*' : 'application/json',
      ...REQUEST_HEADERS,
      ...(json !== undefined ? { 'Content-Type': 'application/json' } : {}),
      ...(headers as Record<string, string> | undefined),
    },
    body: json !== undefined ? JSON.stringify(json) : rest.body,
  }
  const response = await fetch(path, init)
  if (response.status === 401 && !NO_REDIRECT.includes(path)) redirectToLogin()
  if (!response.ok) {
    throw new ApiError(response.status, await detailOf(response))
  }
  if (response.status === 204) return undefined as T
  if (asText) return (await response.text()) as unknown as T
  const contentType = response.headers.get('content-type') ?? ''
  if (contentType.includes('application/json')) return (await response.json()) as T
  return (await response.text()) as unknown as T
}

export interface UploadHandle {
  promise: Promise<unknown>
  abort: () => void
}

/** Raw-body upload with progress (XHR, because fetch has no upload progress). */
export function uploadFile(
  workspaceId: string,
  file: File,
  onProgress: (fraction: number) => void,
): UploadHandle {
  const xhr = new XMLHttpRequest()
  const url = `/api/workspaces/${workspaceId}/files?name=${encodeURIComponent(file.name)}`
  const promise = new Promise<unknown>((resolve, reject) => {
    xhr.open('POST', url)
    xhr.setRequestHeader('X-File-Name', encodeURIComponent(file.name))
    for (const [name, value] of Object.entries(REQUEST_HEADERS)) xhr.setRequestHeader(name, value)
    xhr.setRequestHeader('Content-Type', file.type || 'application/octet-stream')
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable) onProgress(event.loaded / event.total)
    }
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        onProgress(1)
        resolve(JSON.parse(xhr.responseText))
      } else {
        if (xhr.status === 401) redirectToLogin()
        let detail = xhr.statusText
        try {
          detail = (JSON.parse(xhr.responseText) as { detail?: string }).detail ?? detail
        } catch {
          /* ignore */
        }
        reject(new ApiError(xhr.status, detail))
      }
    }
    xhr.onerror = () => reject(new ApiError(0, 'Network error during upload'))
    xhr.onabort = () => reject(new ApiError(0, 'Upload cancelled'))
    xhr.send(file)
  })
  return { promise, abort: () => xhr.abort() }
}

export function fileDownloadUrl(workspaceId: string, fileId: string, inline = false): string {
  return `/api/workspaces/${workspaceId}/files/${fileId}/download${inline ? '?inline=true' : ''}`
}

export function filePageUrl(
  workspaceId: string,
  fileId: string,
  page: number,
  width: number,
): string {
  return `/api/workspaces/${workspaceId}/files/${fileId}/pages/${page}?width=${width}`
}

export function fileContentUrl(workspaceId: string, fileId: string): string {
  return `/api/workspaces/${workspaceId}/files/${fileId}/content`
}
