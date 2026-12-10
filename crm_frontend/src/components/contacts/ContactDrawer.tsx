import { useQuery } from '@tanstack/react-query'
import api from '@/lib/api'
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet'
import { ListState } from '@/components/ui/list-state'

/*
  One contact, opened from a URL (?contact=<id>) or from a row.

  The id in the URL is untrusted: it can be stale, or belong to another
  workspace. Either way the API answers 404 and the drawer says so, rather than
  opening empty and looking like a contact with nothing in it.
*/

export interface ContactDetail {
    id: number
    name: string
    email?: string | null
    phone?: string | null
    created_at?: string
    custom_fields?: Record<string, unknown> | null
}

interface ContactDrawerProps {
    contactId: number | null
    onClose: () => void
}

export function ContactDrawer({ contactId, onClose }: ContactDrawerProps) {
    const query = useQuery({
        queryKey: ['contact', contactId],
        queryFn: async (): Promise<ContactDetail> => {
            const { data } = await api.get(`/contacts/${contactId}`)
            return data
        },
        enabled: contactId !== null,
        retry: false,
    })

    const contact = query.data
    const company = (contact?.custom_fields?.company as string | undefined) || null
    const status = (query.error as { response?: { status?: number } } | null)?.response?.status
    const notFound = query.isError && status === 404

    return (
        <Sheet open={contactId !== null} onOpenChange={(open) => { if (!open) onClose() }}>
            <SheetContent side="right" className="w-[420px] border-l border-line bg-panel p-6 sm:max-w-md">
                <SheetHeader>
                    <SheetTitle className="text-title font-semibold text-ink">
                        {contact?.name || 'Contact'}
                    </SheetTitle>
                    <SheetDescription className="text-micro text-ink-3">
                        {contact?.email || contact?.phone || ' '}
                    </SheetDescription>
                </SheetHeader>

                <div className="mt-4">
                    {notFound ? (
                        <div className="rounded-sm border border-line bg-panel-alt p-4">
                            <p className="text-body font-medium text-ink">Contact not found</p>
                            <p className="mt-1 text-micro text-ink-2">
                                This contact is not in this workspace. The link may be out of date, or it may
                                belong to another workspace.
                            </p>
                            <button
                                onClick={onClose}
                                className="mt-3 rounded-sm border border-line bg-panel px-2 py-1 text-micro text-ink-2 hover:text-ink"
                            >
                                Close
                            </button>
                        </div>
                    ) : (
                    <ListState
                        status={query.isLoading ? 'loading' : query.isError ? 'error' : 'ready'}
                        noun="this contact"
                        error={query.error}
                        onRetry={() => query.refetch()}
                        retrying={query.isFetching}
                        rows={3}
                    >
                        {contact && (
                            <dl className="space-y-3">
                                <div>
                                    <dt className="text-micro font-medium text-ink-3">Email</dt>
                                    <dd className="text-body text-ink">{contact.email || '—'}</dd>
                                </div>
                                <div>
                                    <dt className="text-micro font-medium text-ink-3">Phone</dt>
                                    <dd className="text-body text-ink">{contact.phone || '—'}</dd>
                                </div>
                                <div>
                                    <dt className="text-micro font-medium text-ink-3">Company</dt>
                                    <dd className="text-body text-ink">{company || '—'}</dd>
                                </div>
                                <div>
                                    <dt className="text-micro font-medium text-ink-3">Added</dt>
                                    <dd className="text-body text-ink">
                                        {contact.created_at ? new Date(contact.created_at).toLocaleString() : '—'}
                                    </dd>
                                </div>
                            </dl>
                        )}
                    </ListState>
                    )}
                </div>
            </SheetContent>
        </Sheet>
    )
}
