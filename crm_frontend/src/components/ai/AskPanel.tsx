import { useCallback, useEffect, useState } from 'react'
import { useLocation } from 'react-router-dom'
import { Sheet, SheetContent, SheetTitle } from '@/components/ui/sheet'
import { CommandChat } from '@/components/dashboard/CommandChat'

/*
  The assistant, anywhere.

  It used to live on the Dashboard and nowhere else, so a question about the
  customer whose page you were reading meant leaving that page. This puts the
  same panel behind one shortcut from every page, and sends the page with the
  question: a contact, a lead or a deal, as a type and an id.

  The id is a claim about a record, not a fact. The server looks it up in the
  caller's workspace and ignores it when it does not resolve, so a stale URL
  cannot turn into context about somebody else's records.

  Two ways in:
    - Ctrl/Cmd + J anywhere (J for "just ask"; Cmd+K is the command palette)
    - askAbout(...) from a record's own screen
*/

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

export function AskPanel() {
    const { search } = useLocation()
    const [open, setOpen] = useState(false)
    // A record screen can hand over its own context, which beats the URL.
    const [override, setOverride] = useState<AskContext | null>(null)

    const openWith = useCallback((context: AskContext | null) => {
        setOverride(context)
        setOpen(true)
    }, [])

    useEffect(() => {
        const onKey = (event: KeyboardEvent) => {
            if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'j') {
                event.preventDefault()
                setOpen((value) => !value)
            }
        }
        const onAsk = (event: Event) => {
            const detail = (event as CustomEvent<AskContext>).detail
            openWith(detail && detail.id ? detail : null)
        }
        window.addEventListener('keydown', onKey)
        window.addEventListener(ASK_EVENT, onAsk as EventListener)
        return () => {
            window.removeEventListener('keydown', onKey)
            window.removeEventListener(ASK_EVENT, onAsk as EventListener)
        }
    }, [openWith])

    // Walking to another page means the handover is over.
    useEffect(() => {
        setOverride(null)
    }, [search])

    const context = override ?? contextFromSearch(search)

    return (
        <Sheet open={open} onOpenChange={setOpen}>
            <SheetContent
                side="right"
                className="flex w-full flex-col gap-0 border-l border-line bg-panel p-0 sm:w-[460px] sm:max-w-[460px]"
            >
                <SheetTitle className="sr-only">Ask about your records</SheetTitle>
                <CommandChat context={context} compact />
            </SheetContent>
        </Sheet>
    )
}
