import { formatDateTime } from "@/lib/dates";
import { useQuery } from '@tanstack/react-query'
import api from '@/lib/api'
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet'
import { ListState } from '@/components/ui/list-state'
import { Link } from 'react-router-dom'
import { Button } from '@/components/ui/button'
import { askAbout } from '@/components/ai/ask';
import { Sparkles } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'
import { askForPassword, passwordHeaders } from '@/lib/confirm-password'
import { errorMessage } from '@/lib/pagination'
import {
    Dialog,
    DialogContent,
    DialogDescription,
    DialogFooter,
    DialogHeader,
    DialogTitle,
} from '@/components/ui/dialog'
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
                        {contact ? <EraseMessages contact={contact} /> : null}
                        {contact ? <DeleteCustomer contact={contact} onDeleted={onClose} /> : null}
                    </ListState>
                    )}
                </div>
            </SheetContent>
        </Sheet>
    )
}


/**
 * Deleting a customer, with what survives said out loud.
 *
 * The behaviour is decided rather than accidental: their tasks and quotes stay
 * in the workspace with nobody attached, and their consent history is kept,
 * because neither belongs to the contact record. Somebody clicking delete should
 * read that in the same place they read that it cannot be undone, not discover a
 * quote with no customer a week later.
 */
/**
 * Erasing a customer's messages, from the customer's own screen.
 *
 * This is a legal obligation rather than a feature: the DPDP Act gives a person
 * the right to have their data erased, and until this existed the product could
 * only honour it through curl. It erases messages, conversations and the notes
 * built from them; it does not erase the customer record or their invoices,
 * because an invoice is a tax record - and the dialog says both, in that order,
 * because the second half is the part people are surprised by.
 */
function EraseMessages({ contact }: { contact: ContactDetail }) {
    const [open, setOpen] = useState(false)
    const [error, setError] = useState<string | null>(null)
    const [pending, setPending] = useState(false)
    const [done, setDone] = useState<string | null>(null)
    // A call that removed nothing is not a success and not a failure: there is
    // simply nothing on that number. It is said plainly, and the action goes
    // away because pressing it again can only do the same thing.
    const [nothingOn, setNothingOn] = useState<string | null>(null)

    const erase = async () => {
        setError(null)
        const password = await askForPassword(`Erase ${contact.name}'s messages`)
        if (!password) return
        setPending(true)
        try {
            const response = await api.delete(`/privacy/customers/${contact.id}`, {
                headers: passwordHeaders(password),
            })
            // Named, not summed. "12 rows erased" cannot be checked against
            // anything; "8 messages, 1 conversation, 3 tasks" can, and the tasks
            // are the part somebody would not expect to lose.
            const counts = response.data?.removed || {}
            const named = (count: unknown, one: string, many: string) =>
                typeof count === 'number' && count > 0 ? `${count} ${count === 1 ? one : many}` : null
            const parts = [
                named(counts.messages, 'message', 'messages'),
                // The files they sent, counted with the messages: a photo is the
                // part of "my data" a person is most likely to have meant.
                named(counts.files, 'file', 'files'),
                named(counts.conversations, 'conversation', 'conversations'),
                named(counts.tasks, 'task', 'tasks'),
                named(counts.suggestions, 'drafted reply', 'drafted replies'),
                // The questions they were asked about, cleared in the assistant's
                // own record: the answer the assistant gave stays, the words that
                // named the customer do not.
                named(counts.ai_calls, 'assistant question', 'assistant questions'),
                named(counts.bulk_messages, 'campaign message', 'campaign messages'),
                named(counts.legacy_messages, 'older message', 'older messages'),
            ].filter((part): part is string => Boolean(part))
            if (parts.length === 0) {
                // Neutral register, and the action is taken away: this is the
                // answer to "did it work", not a warning.
                setNothingOn(response.data?.phone || contact.phone || null)
                setDone(null)
                setOpen(false)
                return
            }
            const sentence = parts.join(', ')
            setDone(sentence)
            setNothingOn(null)
            toast.success(`Erased for ${contact.name}: ${sentence}.`)
            setOpen(false)
        } catch (caught) {
            setError(errorMessage(caught) || 'Could not erase this customer\'s messages.')
        } finally {
            setPending(false)
        }
    }

    return (
        <div className="mt-6 border-t border-line pt-4">
            <h4 className="text-micro font-medium text-ink-3">Erase this customer&apos;s messages</h4>
            <p className="mt-2 text-micro text-ink-2">
                Their invoices stay: a tax record, kept with the name they were issued under.
            </p>
            {nothingOn === null ? (
                <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    className="mt-2"
                    onClick={() => {
                        setError(null)
                        setOpen(true)
                    }}
                >
                    Erase messages
                </Button>
            ) : null}
            {done !== null ? (
                <p role="status" className="mt-2 text-micro text-ink-2">
                    Erased: {done}.
                </p>
            ) : null}
            {nothingOn !== null ? (
                <p role="status" className="mt-2 text-micro text-ink-2">
                    Nothing was erased: this workspace holds no messages, conversations, files
                    or tasks for {nothingOn}.
                </p>
            ) : null}

            <Dialog open={open} onOpenChange={(isOpen) => (isOpen ? undefined : setOpen(false))}>
                <DialogContent className="sm:max-w-[460px]">
                    <DialogHeader>
                        <DialogTitle>Erase {contact.name}&apos;s messages?</DialogTitle>
                        <DialogDescription>This cannot be undone.</DialogDescription>
                    </DialogHeader>
                    <div className="space-y-2 py-3 text-body text-ink-2">
                        <p>
                            What this erases: every message this workspace holds for them - the conversations, the
                            message text, the photos and voice notes they sent, and the summaries and notes built
                            from them.
                        </p>
                        <p>
                            Tasks written from those conversations go with them. A task to call somebody back about a
                            conversation that no longer exists has nothing left to open, so it is deleted rather than
                            left pointing at nothing.
                        </p>
                        <p>
                            What it keeps: the customer record, their deals and leads, and their invoices and payments.
                            An invoice is a tax record, and it keeps the name it was issued under, so the money side
                            still reads correctly after the messages are gone.
                        </p>
                        {error ? (
                            <p role="alert" className="rounded-sm border border-risk/30 bg-risk-quiet px-2.5 py-2 text-body text-ink">
                                {error}
                            </p>
                        ) : null}
                    </div>
                    <DialogFooter className="gap-2">
                        <Button type="button" variant="ghost" onClick={() => setOpen(false)}>
                            Keep the messages
                        </Button>
                        <Button type="button" onClick={erase} disabled={pending}>
                            {pending ? 'Erasing…' : 'Erase messages'}
                        </Button>
                    </DialogFooter>
                </DialogContent>
            </Dialog>
        </div>
    )
}

function DeleteCustomer({ contact, onDeleted }: { contact: ContactDetail; onDeleted: () => void }) {
    const [open, setOpen] = useState(false)
    const [error, setError] = useState<string | null>(null)
    const [pending, setPending] = useState(false)

    const remove = async () => {
        setError(null)
        const password = await askForPassword(`Delete ${contact.name}`)
        if (!password) return
        setPending(true)
        try {
            await api.delete(`/contacts/${contact.id}`, { headers: passwordHeaders(password) })
            toast.success(`${contact.name} deleted.`)
            setOpen(false)
            onDeleted()
        } catch (caught) {
            // The server's refusal is the sentence worth showing: it names the
            // invoices in the customer's name, or the invoice schedule still
            // running for them.
            setError(errorMessage(caught) || 'Could not delete this customer.')
        } finally {
            setPending(false)
        }
    }

    return (
        <div className="mt-6 border-t border-line pt-4">
            <h4 className="text-micro font-medium text-ink-3">Delete this customer</h4>
            {/* One line here, the whole decision in the dialog: the short
                sentence is the one somebody reads before deciding to click. */}
            <p className="mt-2 text-micro text-ink-2">This cannot be undone.</p>
            <Button
                type="button"
                variant="outline"
                size="sm"
                className="mt-2"
                onClick={() => {
                    setError(null)
                    setOpen(true)
                }}
            >
                Delete customer
            </Button>

            <Dialog open={open} onOpenChange={(isOpen) => (isOpen ? undefined : setOpen(false))}>
                <DialogContent className="sm:max-w-[460px]">
                    <DialogHeader>
                        <DialogTitle>Delete {contact.name}?</DialogTitle>
                        <DialogDescription>This cannot be undone.</DialogDescription>
                    </DialogHeader>
                    {/* The dialog is where the decision happens, so it carries
                        the whole of it: what survives, and what would stop the
                        delete. The panel above keeps one line. */}
                    <div className="space-y-2 py-3 text-body text-ink-2">
                        <p>
                            What stays: their invoices, kept with the name they were issued under, and their tasks,
                            quotes and consent history.
                        </p>
                        <p>What stops you: an active invoice schedule. Stop or reassign that first.</p>
                        {error ? (
                            <p role="alert" className="rounded-sm border border-risk/30 bg-risk-quiet px-2.5 py-2 text-body text-ink">
                                {error}
                            </p>
                        ) : null}
                    </div>
                    <DialogFooter className="gap-2">
                        <Button type="button" variant="ghost" onClick={() => setOpen(false)}>
                            Keep the customer
                        </Button>
                        <Button type="button" onClick={remove} disabled={pending}>
                            {pending ? 'Deleting…' : 'Delete customer'}
                        </Button>
                    </DialogFooter>
                </DialogContent>
            </Dialog>
        </div>
    )
}
