import { useEffect, useState } from 'react'

/** The width below which a table stops being a table and becomes a list. */
export const NARROW_QUERY = '(max-width: 767px)'

/**
 * Whether the screen is narrow enough that a table has to become a list.
 *
 * One layout or the other, not both with one hidden by CSS. Two copies of every
 * row is two places a name can be found, and a click on the hidden one does
 * nothing at all - which is exactly what happened to the harness driving the
 * Leads screen: it found the card that was hidden at that width and clicked it.
 *
 * No layout in jsdom, so the answer there is the wide one, which is what the
 * tests want.
 */
export function useIsNarrow(): boolean {
    const [narrow, setNarrow] = useState(() =>
        typeof window !== 'undefined' && typeof window.matchMedia === 'function'
            ? window.matchMedia(NARROW_QUERY).matches
            : false,
    )

    useEffect(() => {
        if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return
        const query = window.matchMedia(NARROW_QUERY)
        const update = () => setNarrow(query.matches)
        update()
        query.addEventListener?.('change', update)
        return () => query.removeEventListener?.('change', update)
    }, [])

    return narrow
}
