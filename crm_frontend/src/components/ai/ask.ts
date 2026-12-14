export interface AskContext {
    type: 'contact' | 'lead' | 'deal'
    id: number
}

export const ASK_EVENT = 'northstar:ask'

/** Open the panel with a record in view, from anywhere in the app. */
export function askAbout(context: AskContext) {
    window.dispatchEvent(new CustomEvent<AskContext>(ASK_EVENT, { detail: context }))
}

/** The record the current URL is showing, if it is showing one. */
export function contextFromSearch(search: string): AskContext | null {
    const params = new URLSearchParams(search)
    const contact = params.get('contact')
    if (contact && /^\d+$/.test(contact)) return { type: 'contact', id: Number(contact) }
    const lead = params.get('lead')
    if (lead && /^\d+$/.test(lead)) return { type: 'lead', id: Number(lead) }
    return null
}
