/**
 * Dates, written the way this product's readers read them.
 *
 * A date is a fact about a record, and 12/1/2026 is two different days depending
 * on who reads it. Everything a person sees goes through here, so a screen
 * cannot invent its own convention: day first, month by name, four-digit year -
 * "1 Dec 2026" - and a time only where a time is what matters.
 */

const DATE = new Intl.DateTimeFormat('en-IN', {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
})

const DATE_TIME = new Intl.DateTimeFormat('en-IN', {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
})

/**
 * A date-only value ("2026-12-01") is a calendar day, not an instant, so it is
 * built from its parts: passing it through Date would read it as UTC midnight
 * and print the day before for anyone west of Greenwich.
 */
function toDate(value: string | Date): Date | null {
    if (value instanceof Date) {
        return Number.isNaN(value.getTime()) ? null : value
    }
    const dateOnly = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value)
    if (dateOnly) {
        const [, year, month, day] = dateOnly
        const local = new Date(Number(year), Number(month) - 1, Number(day))
        return Number.isNaN(local.getTime()) ? null : local
    }
    const parsed = new Date(value)
    return Number.isNaN(parsed.getTime()) ? null : parsed
}

/** "1 Dec 2026", or "" when there is no usable date. */
export function formatDate(value?: string | Date | null): string {
    if (!value) return ''
    const date = toDate(value)
    return date ? DATE.format(date) : ''
}

/** "1 Dec 2026, 6:42 pm", or "" when there is no usable date. */
export function formatDateTime(value?: string | Date | null): string {
    if (!value) return ''
    const date = toDate(value)
    return date ? DATE_TIME.format(date) : ''
}
