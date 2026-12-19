/*
  Pagination helpers shared by every list.

  List endpoints answer with a plain array and put the number of matching rows
  in the X-Total-Count header. `readTotal` turns that header into a number and
  falls back to the length of the page if the header is missing, so a caller
  never sees NaN and never silently believes the first page is everything.
*/

import { REQUEST_TIMEOUT_MS } from './api'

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

/**
 * The value of everything the same filters match, from X-Total-Value-Cents.
 *
 * Null when the header is absent, and that is deliberate: a caller with no
 * server total has to decide what to say, and falling back to the sum of the
 * loaded rows is exactly the wrong answer this exists to prevent.
 */
export function readTotalValue(headers: Record<string, unknown> | undefined): number | null {
    const raw = headers?.['x-total-value-cents']
    const parsed =
        typeof raw === 'string' ? Number.parseInt(raw, 10) :
        typeof raw === 'number' ? raw : Number.NaN
    return Number.isFinite(parsed) && parsed >= 0 ? parsed : null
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
// This is the one function allowed to read the transport's own words: it is
// what every other module calls instead of doing it themselves. The disables
// below are per-line on purpose - a file-level exemption would let a second
// reader grow here and be called from everywhere, which is how the eight
// readers happened.
/**
 * A field's name as a person would say it: "due_date" is "Due date".
 *
 * The API's field names are snake_case identifiers. Printing one unchanged in a
 * sentence is the same mistake as printing a status code - it is the server's
 * vocabulary, not the reader's.
 */
export function humanField(field: string): string {
    const words = field.replace(/[._]/g, ' ').trim()
    if (!words) return 'A field'
    return words.charAt(0).toUpperCase() + words.slice(1)
}

type FieldEntry = { field?: unknown; message?: unknown; type?: unknown; limit?: unknown }

/**
 * What is wrong with one field, in the product's words.
 *
 * The constraint types below are the ones this API actually sends. Anything else
 * falls back to a sentence that names no type and still tells the person what to
 * do - never Pydantic's own text, which is written for whoever wrote the model.
 */
/**
 * The server's own sentence for a field, when it wrote one.
 *
 * Pydantic prefixes a validator's ValueError with "Value error, "; the rest is
 * the sentence our code raised. Anything that still reads like the model's
 * vocabulary rather than a person's is not used.
 */
function serverProse(entry: FieldEntry): string {
    const raw = typeof entry?.message === 'string' ? entry.message.trim() : ''
    let prose = raw.replace(/^Value error,\s*/i, '')
    if (!prose) return 'needs a different value'
    if (/^(string|input|field|value) should\b/i.test(prose)) return 'needs a different value'
    // Pydantic's own sentence is "Value is not a valid email address: An email
    // address must have an @-sign." - the first clause is the model talking and
    // the second is a sentence somebody wrote. Two colons in a row read like a
    // typo, so keep the half a person can act on.
    const afterColon = prose.split(': ').pop() ?? ''
    if (prose.includes(': ') && afterColon.split(' ').length >= 3) prose = afterColon
    return prose.charAt(0).toLowerCase() + prose.slice(1)
}

export function constraintInWords(entry: FieldEntry): string {
    const type = typeof entry?.type === 'string' ? entry.type : ''
    const limit = typeof entry?.limit === 'number' ? entry.limit : null
    switch (type) {
        case 'string_too_long':
            return limit ? `use ${limit} characters or fewer` : 'this is too long'
        case 'string_too_short':
            return limit ? `use at least ${limit} characters` : 'this is too short'
        case 'greater_than':
            return limit !== null ? `must be more than ${limit}` : 'this is too small'
        case 'greater_than_equal':
            return limit !== null ? `must be ${limit} or more` : 'this is too small'
        case 'less_than':
            return limit !== null ? `must be less than ${limit}` : 'this is too large'
        case 'less_than_equal':
            return limit !== null ? `must be ${limit} or less` : 'this is too large'
        case 'missing':
            return 'is required'
        case 'string_type':
            return 'must be text'
        case 'int_parsing':
        case 'int_type':
        case 'float_parsing':
        case 'float_type':
        case 'decimal_parsing':
            return 'must be a number'
        case 'bool_parsing':
        case 'bool_type':
            return 'must be yes or no'
        case 'date_parsing':
        case 'date_from_datetime_parsing':
        case 'datetime_parsing':
        case 'datetime_from_date_parsing':
            return 'pick a date'
        case 'enum':
            return 'choose one of the listed values'
        // A value_error is the one place the server's own message is prose a
        // person wrote on purpose - our validators raise Refusal with a sentence
        // ("A phone number is digits, spaces, dashes, brackets and one leading
        // plus."). Replacing that with "needs a different value" is the same
        // failure as showing a status code: the useful words were right there.
        case 'value_error':
            return serverProse(entry)
        case 'too_short':
            return limit ? `use at least ${limit} ${limit === 1 ? 'item' : 'items'}` : 'add at least one'
        case 'too_long':
            return limit ? `use at most ${limit} ${limit === 1 ? 'item' : 'items'}` : 'remove some'
        case 'json_invalid':
            return 'is not valid'
        default:
            return 'needs a different value'
    }
}

export function errorMessage(error: unknown): string {
    const err = error as {
        response?: { status?: number; data?: { detail?: unknown } }
        code?: string
        message?: string
    }
    // A request that ran out of time is not the same thing as a server that
    // refused. Say which one it was, so the retry is a decision rather than a
    // reflex.
    const timedOut =
        err?.code === 'ECONNABORTED' ||
        err?.code === 'ETIMEDOUT' ||
        (typeof err?.message === 'string' && /timeout/i.test(err.message))
    if (timedOut && !err?.response) {
        return `This took too long. The server did not answer within ${Math.round(
            REQUEST_TIMEOUT_MS / 1000
        )} seconds, so the request was stopped. Nothing was changed.`
    }
    if (err?.code === 'ERR_NETWORK' || err?.message === 'Network Error') {
        return "Couldn't reach the server. Check the connection, then try again."
    }
    const status = err?.response?.status
    // A 500 body can carry a stack trace or a query. The status is the honest
    // part; the detail is the server's insides and stays in the server's logs.
    // 503 is the server saying, on purpose, which capability is missing. That
    // sentence is written for a person and is safe to show; a 500 is not.
    const envelope = (err?.response?.data as {
        error?: {
            message?: unknown
            // Which field failed and why, in words. A 422 carries this, and its
            // envelope message ("Some fields need fixing.") is a sentence that
            // names nothing - the person still cannot tell which field to fix.
            fields?: Array<{ field?: unknown; message?: unknown }>
        }
    } | undefined)?.error
    const envelopeMessage = envelope?.message
    if (status === 503 && typeof envelopeMessage === 'string' && envelopeMessage.trim()) {
        return envelopeMessage
    }
    if (status && status >= 500) {
        return `The server failed with ${status}. Nothing was changed. Try again in a moment.`
    }
    const fieldList = Array.isArray(envelope?.fields) ? envelope.fields : []
    if (fieldList.length > 0) {
        // Name every field, and say what is wrong with it in words a person
        // uses. Pydantic's own sentence ("String should have at most 40
        // characters") names a type the person is not looking at: a shopkeeper
        // editing an SKU does not know "string" means the text they typed.
        const parts = fieldList.map((entry) => {
            const name =
                typeof entry?.field === 'string' && entry.field.trim()
                    ? humanField(entry.field.trim())
                    : 'A field'
            // One period at the end of the sentence, not one per part.
            const why = constraintInWords(entry).replace(/\.+$/, '')
            return `${name}: ${why}`
        })
        return `Some fields need fixing. ${parts.join('. ')}.`
    }
    // The app's error envelope carries {error: {code, message}}; older routes
    // carry {detail}. Read both so a real message is never replaced by
    // "Request failed with status code 500".
    if (typeof envelopeMessage === 'string' && envelopeMessage.trim()) return envelopeMessage
    // Some routes answer with a top-level message rather than the envelope. It
    // is the server's own sentence and it belongs on the screen; falling through
    // to err.message would answer "Request failed with status code 400", which is
    // the swallow this reader exists to prevent.
    const topLevel = (err?.response?.data as { message?: unknown } | undefined)?.message
    if (typeof topLevel === 'string' && topLevel.trim()) return topLevel
    const detail = err?.response?.data?.detail
    if (typeof detail === 'string' && detail.trim()) return detail
    if (Array.isArray(detail) && detail.length > 0) {
        const first = detail[0] as { msg?: string }
        if (first?.msg) return first.msg
    }
    if (status === 401) return 'Your session expired. Sign in again to keep working.'
    if (status === 403) return "Your role doesn't allow this. Ask a workspace admin."
    return err?.message || 'Something went wrong.'
}
