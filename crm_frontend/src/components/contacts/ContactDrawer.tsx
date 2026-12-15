import { formatDateTime } from "@/lib/dates";
import { useQuery } from '@tanstack/react-query'
import api from '@/lib/api'
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet'
import { ListState } from '@/components/ui/list-state'
import { Link } from 'react-router-dom'
import { Button } from '@/components/ui/button'
import { askAbout } from '@/components/ai/ask';
import { Sparkles } from 'lucide-react'
import { useDeals } from '@/hooks/useDeals'
import { formatMoneyFromCents } from '@/lib/money'
import { useWorkspaceCurrency } from '@/hooks/useWorkspaceCurrency'
import { ConsentPanel } from '@/components/contacts/ConsentPanel'
import { ContactCompanies } from '@/components/contacts/ContactCompanies'
import { RecordTasks } from '@/components/tasks/RecordTasks'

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

    // The deals this contact is on. A deal names its contact through its lead,
    // so this is the list the API already resolves rather than a second match.
    const { data: dealsPage } = useDeals(1, 50, { contactId: contactId ?? undefined }, contactId !== null)
    const contactDeals = dealsPage?.items ?? []
    const currency = useWorkspaceCurrency()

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
                    {contactId !== null && !notFound && (
                        <Button
                            type="button"
                            variant="outline"
                            size="sm"
                            className="mt-3"
                            onClick={() => askAbout({ type: 'contact', id: contactId })}
                        >
                            <Sparkles className="size-3" /> Ask about this contact
                        </Button>
                    )}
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
                                    <dd className="text-body text-ink">
                                        <ContactCompanies contactId={contact.id} />
                                    </dd>
                                </div>
                                <div>
                                    <dt className="text-micro font-medium text-ink-3">Added</dt>
                                    <dd className="text-body text-ink">
                                        {formatDateTime(contact.created_at) || '—'}
                                    </dd>
                                </div>
                            </dl>
                        )}
                        {contact && <ConsentPanel contactId={contact.id} />}
                        {contact && (
                            <div className="mt-6 border-t border-line pt-4">
                                <RecordTasks record="contact" recordId={contact.id} />
                            </div>
                        )}
                        <div className="mt-6 border-t border-line pt-4">
                            <h4 className="text-micro font-medium text-ink-3">Deals</h4>
                            {contactDeals.length === 0 ? (
                                <p className="mt-2 text-micro text-ink-2">
                                    No deals for this contact yet. A deal appears here once a lead linked to this
                                    contact is converted.
                                </p>
                            ) : (
                                <ul className="mt-2 space-y-1.5">
                                    {contactDeals.map((deal) => (
                                        <li key={deal.id} className="flex items-center justify-between text-micro">
                                            <Link to="/deals" className="text-ink underline decoration-line-strong underline-offset-2 hover:text-ink-2">
                                                Deal #{deal.id}
                                            </Link>
                                            <span className="text-ink-2">
                                                {formatMoneyFromCents(deal.value_cents, currency)}
                                                <span className="ml-2 text-ink-3 capitalize">{deal.stage ?? 'new'}</span>
                                            </span>
                                        </li>
                                    ))}
                                </ul>
                            )}
                        </div>
                    </ListState>
                    )}
                </div>
            </SheetContent>
        </Sheet>
    )
}
