import { getSession, signIn } from '@jpkell/auth-client'
import createClient from 'openapi-fetch'

import type { components, paths } from './schema'

export type Schemas = components['schemas']

const UNSAFE = new Set(['POST', 'PUT', 'PATCH', 'DELETE'])

let cachedCsrf: string | null = null

async function ensureCsrfToken(): Promise<string | null> {
  if (cachedCsrf) return cachedCsrf
  try {
    const info = await getSession()
    cachedCsrf = info?.csrf_token ?? null
  } catch {
    cachedCsrf = null
  }
  return cachedCsrf
}

/**
 * Same-origin fetch wrapper that attaches the session cookie and X-CSRF-Token
 * on mutating requests, and retries once if the CSRF token rotated.
 */
export async function fetchWithCsrf(
  input: RequestInfo | URL,
  init?: RequestInit,
  retried = false,
): Promise<Response> {
  const req = input instanceof Request ? input : new Request(input, init)
  const method = req.method.toUpperCase()
  const headers = new Headers(req.headers)

  if (UNSAFE.has(method) && !headers.has('x-csrf-token')) {
    const token = await ensureCsrfToken()
    if (token) headers.set('x-csrf-token', token)
  }

  const requestToSend = new Request(req, {
    headers,
    credentials: 'same-origin',
  })
  const response = await globalThis.fetch(requestToSend)

  if (response.status === 401 && import.meta.env.MODE !== 'test') {
    cachedCsrf = null
    signIn()
  }

  if (response.status === 403 && UNSAFE.has(method) && !retried) {
    try {
      const cloned = (await response.clone().json()) as {
        error?: { details?: { reason?: string } }
      }
      if (cloned?.error?.details?.reason === 'csrf') {
        cachedCsrf = null
        await ensureCsrfToken()
        return fetchWithCsrf(input, init, true)
      }
    } catch {
      /* ignore non-JSON 403 */
    }
  }

  return response
}

/** Typed client generated from the backend's OpenAPI schema (`npm run gen:api`). */
export const api = createClient<paths>({
  baseUrl: globalThis.location?.origin ?? '',
  fetch: (request) => fetchWithCsrf(request),
})

/** Error raised for non-2xx responses; mirrors the suite error envelope. */
export class ApiError extends Error {
  readonly status: number
  readonly code: string
  readonly details: Record<string, unknown>
  readonly requestId: string | null

  constructor(
    status: number,
    code: string,
    message: string,
    details: Record<string, unknown> = {},
    requestId: string | null = null,
  ) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.details = details
    this.requestId = requestId
  }
}

interface FetchResult<T> {
  data?: T
  error?: unknown
  response: Response
}

interface SuiteErrorEnvelope {
  error?: {
    code?: unknown
    message?: unknown
    details?: Record<string, unknown>
    request_id?: unknown
  }
  code?: unknown
  detail?: unknown
}

export function toApiError(status: number, statusText: string, raw: unknown): ApiError {
  const body = (raw ?? {}) as SuiteErrorEnvelope
  if (body.error && typeof body.error === 'object') {
    const code = typeof body.error.code === 'string' ? body.error.code : `http_${status}`
    const message = typeof body.error.message === 'string' ? body.error.message : statusText
    const details =
      body.error.details && typeof body.error.details === 'object' ? body.error.details : {}
    const requestId = typeof body.error.request_id === 'string' ? body.error.request_id : null
    return new ApiError(status, code, message, details, requestId)
  }
  return new ApiError(
    status,
    typeof body.code === 'string' ? body.code : `http_${status}`,
    typeof body.detail === 'string' ? body.detail : statusText,
  )
}

/** Await an openapi-fetch call, returning data or throwing ApiError. */
export async function unwrap<T>(call: Promise<FetchResult<T>>): Promise<T> {
  const { data, error, response } = await call
  if (error !== undefined || !response.ok) {
    throw toApiError(response.status, response.statusText, error)
  }
  return data as T
}
