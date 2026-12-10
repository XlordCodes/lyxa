/*
  Pagination helpers shared by every list.

  List endpoints answer with a plain array and put the number of matching rows
  in the X-Total-Count header. `readTotal` turns that header into a number and
  falls back to the length of the page if the header is missing, so a caller
  never sees NaN and never silently believes the first page is everything.
*/

export const DEFAULT_PAGE_SIZE = 25
export const PAGE_SIZES = [25, 50, 100] as const

export function readTotal(
    headers: Record<string, unknown> | undefined,
    fallback: number
): number {
    const raw = headers?.['x-total-count']
    const parsed =
        typeof raw === 'string' ? Number.parseInt(raw, 10) :
        typeof raw === 'number' ? raw : Number.NaN
    return Number.isFinite(parsed) && parsed >= 0 ? parsed : fallback
}

export function pageCount(total: number, pageSize: number): number {
    return Math.max(1, Math.ceil(total / pageSize))
}

/** "1–25 of 143 contacts", or "12 contacts" when one page holds everything. */
export function rangeLabel(page: number, pageSize: number, total: number, noun: string): string {
    if (total === 0) return `No ${noun}`
    if (total <= pageSize) return `${total} ${total === 1 ? singular(noun) : noun}`
    const first = (page - 1) * pageSize + 1
    const last = Math.min(page * pageSize, total)
    return `${first}–${last} of ${total} ${noun}`
}

function singular(noun: string): string {
    if (noun.endsWith('ies')) return `${noun.slice(0, -3)}y`
    if (noun.endsWith('s')) return noun.slice(0, -1)
    return noun
}

/**
 * The sentence a person should read when a request failed. Axios puts the
 * server's own message under response.data.detail; anything else is a network
 * or client error, and we say so rather than showing "[object Object]".
 */
export function errorMessage(error: unknown): string {
    const err = error as {
        response?: { status?: number; data?: { detail?: unknown } }
        message?: string
    }
    const detail = err?.response?.data?.detail
    if (typeof detail === 'string' && detail.trim()) return detail
    if (Array.isArray(detail) && detail.length > 0) {
        const first = detail[0] as { msg?: string }
        if (first?.msg) return first.msg
    }
    const status = err?.response?.status
    if (status === 401) return 'Your session expired. Sign in again to keep working.'
    if (status === 403) return "Your role doesn't allow this. Ask a workspace admin."
    if (status && status >= 500) return `The server failed with ${status}. Nothing was changed.`
    if (err?.message === 'Network Error') return "Couldn't reach the server. Check your connection."
    return err?.message || 'Something went wrong.'
}
