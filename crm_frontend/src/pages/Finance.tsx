import { formatDate } from "@/lib/dates";
import { useState } from "react"
import { InvoiceHistorySheet } from '@/components/InvoiceHistory'
import { useInvoices } from "@/hooks/useInvoices"
import { useContacts } from "@/hooks/useContacts"
import { DEFAULT_PAGE_SIZE } from "@/lib/pagination"
import { ListState } from "@/components/ui/list-state"
import { Pagination } from "@/components/ui/pagination"
import { useCreateInvoice } from "@/hooks/useCreateInvoice"
import { useRecordPayment } from "@/hooks/useRecordPayment"
import { useVoidInvoice } from "@/hooks/useVoidInvoice"
import { useReassignInvoice } from "@/hooks/useReassignInvoice"
import { useIssueDraftInvoice } from "@/hooks/useIssueDraftInvoice"
import { useDiscardDraftInvoice } from "@/hooks/useDiscardDraftInvoice"
import { askForPassword } from "@/lib/confirm-password"
import { errorMessage } from "@/lib/pagination"
import api from "@/lib/api"
import { toast } from "sonner"
import { useAttachInvoiceDocument, useSendInvoiceDocument } from "@/hooks/useInvoiceDocument"
import { useWorkspaceCurrency } from "@/hooks/useWorkspaceCurrency"
import { useCreditInvoice } from "@/hooks/useCreditInvoice"
import { CreditNoteDialog } from "@/components/finance/CreditNoteDialog"
import { FilePicker } from "@/components/ui/file-picker"
import { InvoiceCreate, InvoiceResponse } from "@/types/finance"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Plus, X, MoreHorizontal, Mail, Wallet, FileText, Send, History, Ban, Link2, Link2Off, FileCheck, FileMinus, Trash2, Users } from "lucide-react"
import { RoleGuard } from "@/components/auth/RoleGuard"
import { ReceivablesBoard } from "@/components/finance/ReceivablesBoard"
import { GstSummaryCard } from "@/components/finance/GstSummaryCard"
import { DunningCard } from "@/components/finance/DunningCard"
import { RecurringCard } from "@/components/finance/RecurringCard"
import { useInvoicePayLink, usePaymentsProvider, useRevokePayLink } from '@/hooks/usePaymentsProvider'
import { ExportButton } from "@/components/export/ExportButton"
import { invoiceExportFilters } from "@/lib/exportFilters"
import {
    Sheet,
    SheetContent,
    SheetDescription,
    SheetHeader,
    SheetTitle,
    SheetTrigger,
} from "@/components/ui/sheet"
import {
    DropdownMenu,
    DropdownMenuContent,
    DropdownMenuItem,
    DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import {
    Dialog,
    DialogContent,
    DialogDescription,
    DialogHeader,
    DialogTitle,
    DialogFooter,
} from "@/components/ui/dialog"
import { ScrollableTable } from "@/components/ui/scrollable-table"
import { WRITERS } from '@/lib/roles';

export function Finance() {
    const [page, setPage] = useState(1);
    const [pageSize, setPageSize] = useState(DEFAULT_PAGE_SIZE);
    const { data, isLoading, isError, error, isFetching, refetch } = useInvoices(page, pageSize);
    const invoices = data?.items ?? [];
    const total = data?.total ?? 0;
    const status = isLoading ? 'loading' : isError ? 'error' : invoices.length === 0 ? 'empty' : 'ready';
    const createInvoice = useCreateInvoice()
    const recordPayment = useRecordPayment()
    // The invoice whose payment dialog is open, and what happened when it was used.
    const [payingInvoice, setPayingInvoice] = useState<InvoiceResponse | null>(null)
    const [paymentAmount, setPaymentAmount] = useState("")
    const [paymentError, setPaymentError] = useState<string | null>(null)
    const voidInvoice = useVoidInvoice()
    const creditInvoice = useCreditInvoice()
    // The pay link is only offered when the workspace can take payment: an action
    // that answers 409 is an action that should not have been on the menu.
    const paymentsProvider = usePaymentsProvider()
    const payLink = useInvoicePayLink()
    const revokePayLink = useRevokePayLink()
    const canTakePayment = paymentsProvider.data?.connected === true
    // The invoice whose live pay link is being called back, and what went wrong.
    const [revokingInvoice, setRevokingInvoice] = useState<InvoiceResponse | null>(null)
    const [revokeError, setRevokeError] = useState<string | null>(null)

    const copyPayLink = async (invoiceId: number) => {
        try {
            const url = await payLink.mutateAsync(invoiceId)
            try {
                await navigator.clipboard.writeText(url)
                toast.success('Pay link copied.')
            } catch {
                // A browser that refuses the clipboard still gets the link.
                window.prompt('Copy this pay link', url)
            }
        } catch (caught) {
            toast.error(errorMessage(caught) || 'Could not build that pay link.')
        }
    }
    // Cancelling a link and handing back the replacement in the same breath: the
    // usual reason is that the link went to the wrong address, so the next thing
    // wanted is the link for the right one.
    const confirmRevokePayLink = async () => {
        if (!revokingInvoice || revokePayLink.isPending) return
        try {
            const url = await revokePayLink.mutateAsync(revokingInvoice.id)
            try {
                await navigator.clipboard.writeText(url)
                toast.success('Old pay link cancelled, and the new one is copied')
            } catch {
                window.prompt('Copy the new pay link', url)
            }
            setRevokingInvoice(null)
            setRevokeError(null)
        } catch (caught) {
            setRevokeError(errorMessage(caught) || 'Could not cancel that pay link.')
        }
    }

    // The invoice being voided and the sentence that goes on the row. A void
    // without a reason is a number that vanishes with no explanation, so the
    // reason is required here exactly as the server requires it.
    const [voidingInvoice, setVoidingInvoice] = useState<InvoiceResponse | null>(null)
    // The invoice a credit note is being written against, and the sentence the
    // server sent back when it refused one.
    const [creditingInvoice, setCreditingInvoice] = useState<InvoiceResponse | null>(null)
    const [creditAmount, setCreditAmount] = useState("")
    const [creditReason, setCreditReason] = useState("")
    const [creditError, setCreditError] = useState<string | null>(null)
    // Moving an invoice to another customer. This is the control the customer
    // delete's refusal assumes exists: "Void or reassign them".
    const [movingInvoice, setMovingInvoice] = useState<InvoiceResponse | null>(null)
    const [moveQuery, setMoveQuery] = useState("")
    const [moveTarget, setMoveTarget] = useState<{ id: number; name: string } | null>(null)
    const [moveError, setMoveError] = useState<string | null>(null)
    const reassignInvoice = useReassignInvoice()
    const moveSearch = useContacts(1, 6, moveQuery)
    const moveMatches = moveSearch.data?.items ?? []
    const [voidReason, setVoidReason] = useState("")
    const [voidError, setVoidError] = useState<string | null>(null)

    // The draft being thrown away. A draft was never issued, so there is nothing
    // to void and nothing to keep: it can be removed, once, and the dialog says
    // so plainly. An issued invoice never reaches this dialog.
    const discardDraft = useDiscardDraftInvoice()
    const [discardingInvoice, setDiscardingInvoice] = useState<InvoiceResponse | null>(null)
    const [discardError, setDiscardError] = useState<string | null>(null)

    // The invoice whose document is being attached, and what the document says.
    // Issuer and number are read off the document itself: this product carries
    // an invoice, it does not issue one, so nothing here mints a number.
    const attachDocument = useAttachInvoiceDocument()
    const sendDocument = useSendInvoiceDocument()
    const [documentInvoice, setDocumentInvoice] = useState<InvoiceResponse | null>(null)
    const [documentFile, setDocumentFile] = useState<File | null>(null)
    const [documentIssuer, setDocumentIssuer] = useState("")
    const [documentNumber, setDocumentNumber] = useState("")
    const [documentDate, setDocumentDate] = useState("")
    const [documentError, setDocumentError] = useState<string | null>(null)

    // The invoice whose document is being sent, and who to.
    const [sendingInvoice, setSendingInvoice] = useState<InvoiceResponse | null>(null)
    const [sendToNumber, setSendToNumber] = useState("")
    const [sendCaption, setSendCaption] = useState("")
    const [sendError, setSendError] = useState<string | null>(null)

    const closeVoidDialog = () => {
        setVoidingInvoice(null)
        setVoidReason("")
        setVoidError(null)
    }

    // The draft being issued. A draft has no serial and no tax document, so it
    // can take no payment and nothing can be chased against it: without this
    // action a draft is a document that exists only to be abandoned. The form
    // asks for what a draft does not carry - an HSN or SAC code, a unit and a
    // tax rate per line - and the server computes the tax and takes the serial.
    const issueDraft = useIssueDraftInvoice()
    const [issuingInvoice, setIssuingInvoice] = useState<InvoiceResponse | null>(null)
    const [issueLines, setIssueLines] = useState<Record<number, { hsn_sac: string; unit: string; rate: string }>>({})
    const [issueDueDate, setIssueDueDate] = useState("")
    const [issueError, setIssueError] = useState<string | null>(null)

    const openIssueDialog = (invoice: InvoiceResponse) => {
        const lines: Record<number, { hsn_sac: string; unit: string; rate: string }> = {}
        for (const item of invoice.items) {
            lines[item.id] = { hsn_sac: "", unit: "NOS", rate: "18" }
        }
        setIssueLines(lines)
        setIssueDueDate(invoice.due_date ? invoice.due_date.slice(0, 10) : "")
        setIssueError(null)
        setIssuingInvoice(invoice)
    }

    const closeIssueDialog = () => {
        setIssuingInvoice(null)
        setIssueLines({})
        setIssueDueDate("")
        setIssueError(null)
    }

    const submitIssue = () => {
        if (!issuingInvoice || issueDraft.isPending) return
        const items = issuingInvoice.items.map((item) => {
            const line = issueLines[item.id]
            return {
                item_id: item.id,
                hsn_sac: (line?.hsn_sac ?? "").trim(),
                unit: (line?.unit ?? "").trim(),
                tax_rate_bp: Math.round(Number(line?.rate ?? "0") * 100),
            }
        })
        const short = items.find((line) => line.hsn_sac.length < 4 || !line.unit)
        if (short) {
            setIssueError("Every line needs an HSN or SAC code of at least four characters and a unit.")
            return
        }
        issueDraft.mutate(
            {
                invoice_id: issuingInvoice.id,
                items,
                due_date: issueDueDate ? `${issueDueDate}T00:00:00` : null,
            },
            {
                onSuccess: () => {
                    toast.success(`Invoice #${issuingInvoice.id} is issued.`)
                    closeIssueDialog()
                },
                onError: (error: unknown) => setIssueError(errorMessage(error) || "Not issued. The server refused it."),
            },
        )
    }

    const submitVoid = () => {
        if (!voidingInvoice || voidInvoice.isPending) return
        voidInvoice.mutate(
            { invoice_id: voidingInvoice.id, reason: voidReason.trim() },
            {
                onSuccess: () => {
                    toast.success(`Invoice ${voidingInvoice.invoice_number ?? voidingInvoice.id} is voided.`)
                    closeVoidDialog()
                },
                onError: (error: unknown) => setVoidError(errorMessage(error) || "Not voided. The server refused it."),
            },
        )
    }

    const closeDiscardDialog = () => {
        setDiscardingInvoice(null)
        setDiscardError(null)
    }

    const submitDiscard = async () => {
        if (!discardingInvoice || discardDraft.isPending) return
        setDiscardError(null)
        const password = await askForPassword(`Discard draft invoice #${discardingInvoice.id}`)
        if (!password) return
        discardDraft.mutate(
            { invoice_id: discardingInvoice.id, password },
            {
                onSuccess: () => {
                    toast.success(`Draft #${discardingInvoice.id} is gone.`)
                    closeDiscardDialog()
                },
                // The server's sentence is the useful one: it names the serial,
                // the document or the payment that makes this row worth keeping.
                onError: (error: unknown) => setDiscardError(errorMessage(error) || "Not discarded. The server refused it."),
            },
        )
    }

    const closePaymentDialog = () => {
        setPayingInvoice(null)
        setPaymentAmount("")
        setPaymentError(null)
    }

    const submitPayment = () => {
        if (!payingInvoice || recordPayment.isPending) return
        const amount = Number(paymentAmount)
        if (!Number.isFinite(amount) || amount <= 0) {
            setPaymentError("Enter an amount greater than zero.")
            return
        }
        setPaymentError(null)
        recordPayment.mutate(
            { invoice_id: payingInvoice.id, amount },
            {
                onSuccess: closePaymentDialog,
                // The server refuses an overpayment and says by how much; that
                // sentence belongs next to the field, not in a toast.
                onError: (error) => setPaymentError(errorMessage(error)),
            }
        )
    }
    // A new invoice is issued in the workspace currency unless someone types
    // another code. The invoice keeps whatever code it was issued with.
    const workspaceCurrency = useWorkspaceCurrency()

    const [isSheetOpen, setIsSheetOpen] = useState(false)
    // Which invoice's money history is open, if any. Read on the invoice, where
    // somebody asking "who changed this amount" is already looking.
    const [historyInvoice, setHistoryInvoice] = useState<InvoiceResponse | null>(null)
    // The invoice form used to ask for a raw "Contact ID": a number nobody can
    // know, and on a workspace with no contacts a box that cannot be filled.
    // It searches the workspace instead, the same way the palette does.
    const [contactQuery, setContactQuery] = useState("")
    const [selectedContact, setSelectedContact] = useState<{ id: number; name: string } | null>(null)
    const contactSearch = useContacts(1, 6, contactQuery)
    const contactMatches = contactSearch.data?.items ?? []
    const workspaceHasNoContacts =
        contactQuery.trim() === "" && !contactSearch.isLoading && (contactSearch.data?.total ?? 0) === 0
    const [currency, setCurrency] = useState(workspaceCurrency)
    const [dueDate, setDueDate] = useState("")
    
    // Line items state
    const [items, setItems] = useState([{ description: "", quantity: 1, unit_price: 0 }])

    // Email dialog state
    const [emailDialogOpen, setEmailDialogOpen] = useState(false)
    const [emailRecipient, setEmailRecipient] = useState("")
    const [pendingInvoice, setPendingInvoice] = useState<InvoiceResponse | null>(null)
    // What the queue has actually done with this email. "Queued" is not an
    // outcome; the worker's answer is.
    const [emailOutcome, setEmailOutcome] = useState<
        { state: "sending" | "sent" | "failed"; message?: string } | null
    >(null)
    const pendingInvoiceId = pendingInvoice?.id ?? null

    const handleAddItem = () => {
        setItems([...items, { description: "", quantity: 1, unit_price: 0 }])
    }

    const handleRemoveItem = (index: number) => {
        setItems(items.filter((_, i) => i !== index))
    }

    const handleItemChange = (index: number, field: keyof typeof items[0], value: string | number) => {
        const newItems = [...items]
        newItems[index] = { ...newItems[index], [field]: value }
        setItems(newItems)
    }

    const handleSubmit = async (e: React.FormEvent) => {
        e.preventDefault()
        
        if (items.length === 0) return;

        const data: InvoiceCreate = {
            contact_id: selectedContact?.id ?? 0,
            currency,
            due_date: dueDate ? new Date(dueDate).toISOString() : undefined,
            items: items.filter(i => i.description.trim() !== "")
        }

        try {
            await createInvoice.mutateAsync(data)
            setIsSheetOpen(false)
            setSelectedContact(null)
            setContactQuery("")
            setDueDate("")
            setItems([{ description: "", quantity: 1, unit_price: 0 }])
        } catch {
            // Handled globally by the hook's onError
        }
    }

    const handleSendEmailClick = (invoice: InvoiceResponse) => {
        setPendingInvoice(invoice)
        setEmailRecipient("")
        setEmailOutcome(null)
        setEmailDialogOpen(true)
    }

    const handleConfirmSendEmail = async () => {
        if (!emailRecipient.trim() || !pendingInvoice) return
        setEmailOutcome({ state: "sending" })

        try {
            // The invoice's own route, because it sends the invoice: the PDF is
            // rendered from the row at send time and attached, the subject
            // names the document, and a voided or unissued invoice is refused
            // in words. The generic queue route sends a template with no
            // attachment, which is a customer receiving "here is your invoice"
            // and no invoice.
            const response = await api.post<{ sent_to?: string }>(
                `/finance/invoices/${pendingInvoice.id}/send-email`,
                { to_email: emailRecipient.trim() },
            )
            const sentTo = response.data?.sent_to || emailRecipient.trim()
            setEmailOutcome({ state: "sent", message: `Sent to ${sentTo}` })
            toast.success(`Invoice emailed to ${sentTo}`)
            setEmailDialogOpen(false)
            setPendingInvoice(null)
            setEmailRecipient("")
            refetch()
        } catch (error) {
            // The dialog stays open so the sentence is next to the field, not in
            // a toast that disappears.
            const message = errorMessage(error)
            setEmailOutcome({ state: "failed", message })
            toast.error(`Email not sent: ${message}`)
        }
    }

    const closeDocumentDialog = () => {
        setDocumentInvoice(null)
        setDocumentFile(null)
        setDocumentIssuer("")
        setDocumentNumber("")
        setDocumentDate("")
        setDocumentError(null)
    }

    const submitDocument = async () => {
        if (!documentInvoice) return
        setDocumentError(null)
        if (!documentFile) {
            setDocumentError("Choose the PDF your accounting tool issued.")
            return
        }
        if (!documentIssuer.trim() || !documentNumber.trim() || !documentDate) {
            setDocumentError("Issuer, number and date are read off the document. All three are needed.")
            return
        }
        try {
            await attachDocument.mutateAsync({
                invoiceId: documentInvoice.id,
                file: documentFile,
                issuer: documentIssuer.trim(),
                number: documentNumber.trim(),
                documentDate,
            })
            closeDocumentDialog()
            refetch()
        } catch {
            // The hook has already shown the server's own sentence.
            setDocumentError(null)
        }
    }

    const closeSendDialog = () => {
        setSendingInvoice(null)
        setSendToNumber("")
        setSendCaption("")
        setSendError(null)
    }

    const submitSendDocument = async () => {
        if (!sendingInvoice) return
        setSendError(null)
        try {
            const sent = await sendDocument.mutateAsync({
                invoiceId: sendingInvoice.id,
                toNumber: sendToNumber,
                caption: sendCaption,
            })
            toast.success(`Sent to ${sent.to_number}`)
            closeSendDialog()
            refetch()
        } catch (error) {
            // A refusal is the answer here: no document, no number, no consent,
            // the window is closed, or the number is not on WhatsApp. Show the
            // server's sentence. error.message here was axios's own words -
            // "Request failed with status code 400" - which told the person
            // nothing and hid the sentence the server had written for them.
            setSendError(errorMessage(error))
        }
    }

    const submitCreditNote = () => {
        if (!creditingInvoice || creditInvoice.isPending) return
        creditInvoice.mutate(
            {
                invoice_id: creditingInvoice.id,
                amount: creditAmount,
                reason: creditReason,
            },
            {
                onSuccess: (invoice) => {
                    setCreditingInvoice(null)
                    setCreditError(null)
                    toast.success(
                        `Credited ${formatCurrency(Number(invoice.amount_credited ?? 0), invoice.currency)} against invoice ${
                            invoice.invoice_number ?? invoice.id
                        }.`,
                    )
                },
                // The server decides whether the amount is too large, so its
                // sentence is the one the person reads.
                onError: (error: unknown) => setCreditError(errorMessage(error) || "Not credited. The server refused it."),
            },
        )
    }

    const formatCurrency = (amount: number, curr: string) => {
        // A currency is a fact about the invoice, not something to guess. When it
        // is missing or unusable, print the amount with no symbol: a dollar sign
        // on rupees is worse than no sign at all.
        const code = typeof curr === 'string' ? curr.trim().toUpperCase() : ''
        // Decimals arrive as strings from the API, so coerce before any
        // arithmetic: "1200.00".toFixed is not a function, and that threw the
        // whole Finance screen when a currency was missing.
        const value = Number(amount)
        // No usable code: keep the number formatting identical to the symbol
        // path, thousands separators and all, and just drop the symbol.
        const plain = new Intl.NumberFormat('en-US', {
            minimumFractionDigits: 2,
            maximumFractionDigits: 2,
        }).format(value)
        if (code.length !== 3) {
            return code ? `${plain} ${code}` : plain
        }
        try {
            return new Intl.NumberFormat('en-US', { style: 'currency', currency: code }).format(value)
        } catch {
            return code ? `${plain} ${code}` : plain
        }
    }

    return (
        <div className="p-8 max-w-7xl mx-auto w-full">
            {/* Same rule as the shared PageHeader: below md the actions go under
                the title instead of squeezing it into a column. */}
            <div className="mb-8 flex flex-col gap-3 md:flex-row md:items-end md:justify-between">
                <div>
                    <h1 className="text-2xl font-bold text-ink tracking-tight mb-2">Finance</h1>
                    <p className="text-ink-3 text-[13px] font-medium tracking-tight">Manage invoices and payments.</p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                    <ExportButton kind="invoices" filters={invoiceExportFilters()} />
                <RoleGuard allowedRoles={WRITERS}>
                    <Sheet open={isSheetOpen} onOpenChange={setIsSheetOpen}>
                        <SheetTrigger asChild>
                            <Button className="bg-ink hover:bg-ink/90 text-white rounded-md shadow-e1 h-9 px-4 text-[13px] font-medium tracking-tight">
                                <Plus className="w-4 h-4" />
                                Create Invoice
                            </Button>
                        </SheetTrigger>
                    <SheetContent className="p-6 overflow-y-auto sm:max-w-md">
                        <SheetHeader>
                            <SheetTitle className="text-ink font-semibold tracking-tight">Create Invoice</SheetTitle>
                            <SheetDescription className="text-ink-3 text-[13px] tracking-tight">
                                Create a new multi-item invoice.
                            </SheetDescription>
                        </SheetHeader>
                        <form onSubmit={handleSubmit} className="mt-6 space-y-6">
                            <div className="space-y-4">
                                <div className="space-y-2">
                                    <Label className="text-[13px] font-medium text-ink">Contact *</Label>
                                    {selectedContact ? (
                                        <div className="flex items-center justify-between rounded-md border border-line-strong px-3 py-2">
                                            <span className="text-[13px] text-ink">{selectedContact.name}</span>
                                            <button
                                                type="button"
                                                onClick={() => setSelectedContact(null)}
                                                className="text-[12px] text-ink-3 hover:text-ink"
                                            >
                                                Change
                                            </button>
                                        </div>
                                    ) : (
                                        <>
                                            <Input
                                                placeholder="Search contacts by name, email or phone"
                                                value={contactQuery}
                                                onChange={e => setContactQuery(e.target.value)}
                                                className="h-9 border-line-strong focus-visible:ring-zinc-900 text-[13px]"
                                            />
                                            {workspaceHasNoContacts ? (
                                                <p className="text-[12px] text-ink-3">
                                                    No customers yet{" "}
                                                    <a href="/contacts" className="underline hover:text-ink">
                                                        Add one first
                                                    </a>
                                                    , then it will appear here.
                                                </p>
                                            ) : contactMatches.length > 0 ? (
                                                <ul className="max-h-44 overflow-y-auto rounded-md border border-line">
                                                    {contactMatches.map(c => (
                                                        <li key={c.id}>
                                                            <button
                                                                type="button"
                                                                onClick={() => {
                                                                    setSelectedContact({ id: c.id, name: c.name })
                                                                    setContactQuery("")
                                                                }}
                                                                className="w-full px-3 py-2 text-left text-[13px] text-ink hover:bg-panel-alt"
                                                            >
                                                                {c.name}
                                                                {c.email ? <span className="ml-2 text-ink-3">{c.email}</span> : null}
                                                            </button>
                                                        </li>
                                                    ))}
                                                </ul>
                                            ) : contactQuery.trim() !== "" && !contactSearch.isLoading ? (
                                                <p className="text-[12px] text-ink-3">No contact matches "{contactQuery}".</p>
                                            ) : null}
                                        
</>
                                    )}
                                    <p className="text-[12px] text-ink-3">                                    Required, because an invoice goes to one customer</p>
                                </div>
                                <div className="grid grid-cols-2 gap-4">
                                    <div className="space-y-2">
                                        <Label className="text-[13px] font-medium text-ink">Currency</Label>
                                        <Input id="invoice-currency" aria-label="Currency" value={currency} onChange={e => setCurrency(e.target.value)} className="h-9 border-line-strong focus-visible:ring-zinc-900 text-[13px]" />
                                    </div>
                                    <div className="space-y-2">
                                        <Label htmlFor="invoice-due-date" className="text-[13px] font-medium text-ink">Due Date</Label>
                                        <Input id="invoice-due-date" type="date" value={dueDate} onChange={e => setDueDate(e.target.value)} className="h-9 border-line-strong focus-visible:ring-zinc-900 text-[13px]" />
                                    </div>
                                </div>
                            </div>
                            
                            <div className="space-y-4">
                                <div className="flex justify-between items-center">
                                    <h3 className="text-[13px] font-semibold text-ink tracking-tight">Line Items</h3>
                                    <Button type="button" variant="outline" size="sm" onClick={handleAddItem} className="h-7 px-2 text-[11px] border-line-strong text-ink-2">
                                        <Plus className="w-3 h-3" /> Add
                                    </Button>
                                </div>
                                
                                {items.map((item, index) => (
                                    <div key={index} className="p-3 bg-panel-alt rounded-md border border-line relative group">
                                        {items.length > 1 && (
                                            <button type="button" onClick={() => handleRemoveItem(index)} className="absolute -top-2 -right-2 bg-red-100 text-risk rounded-full p-1 opacity-0 group-hover:opacity-100 transition-opacity">
                                                <X className="w-3 h-3" />
                                            </button>
                                        )}
                                        <div className="space-y-3">
                                            <div className="space-y-1">
                                                <Label htmlFor={`item-description-${index}`} className="text-[11px] text-ink-3">Description</Label>
                                                <Input id={`item-description-${index}`} required value={item.description} onChange={e => handleItemChange(index, 'description', e.target.value)} className="h-8 text-[12px] border-line-strong" />
                                            </div>
                                            <div className="grid grid-cols-2 gap-3">
                                                <div className="space-y-1">
                                                    <Label htmlFor={`item-quantity-${index}`} className="text-[11px] text-ink-3">Qty</Label>
                                                    <Input id={`item-quantity-${index}`} required type="number" min="1" value={item.quantity} onChange={e => handleItemChange(index, 'quantity', Number(e.target.value))} className="h-8 text-[12px] border-line-strong" />
                                                </div>
                                                <div className="space-y-1">
                                                    <Label htmlFor={`item-unit-price-${index}`} className="text-[11px] text-ink-3">Unit Price</Label>
                                                    <Input id={`item-unit-price-${index}`} required type="number" step="0.01" min="0" value={item.unit_price} onChange={e => handleItemChange(index, 'unit_price', Number(e.target.value))} className="h-8 text-[12px] border-line-strong" />
                                                </div>
                                            </div>
                                        </div>
                                    </div>
                                ))}
                                
                                <div className="pt-2 border-t border-line flex justify-between items-center text-[13px]">
                                    <span className="text-ink-3 font-medium">Total:</span>
                                    <span className="text-ink font-semibold tracking-tight">
                                        {formatCurrency(items.reduce((acc, item) => acc + (item.quantity * item.unit_price), 0), currency)}
                                    </span>
                                </div>
                            </div>
                            
                            <Button disabled={createInvoice.isPending || !selectedContact} type="submit" className="w-full bg-ink hover:bg-ink/90 text-white shadow-e1 font-medium tracking-tight">
                                {createInvoice.isPending ? "Creating..." : "Save Invoice"}
                            </Button>
                        </form>
                    </SheetContent>
                </Sheet>
                </RoleGuard>
                </div>
            </div>

            {/* The reminders card sits outside the invoice list on purpose: the
                switch decides whether anything is sent at all, and a workspace
                with no invoices yet is exactly the one that has not thought
                about reminders. Inside the list's ready state it was invisible
                until the first invoice existed. */}
            <div className="mb-6">
                <DunningCard />
            </div>

            <div className="mb-6">
                <RecurringCard />
            </div>

            <div className="flex flex-col overflow-hidden rounded-md border border-line bg-panel shadow-e1">
                <ListState
                    status={status}
                    noun="invoices"
                    error={error}
                    onRetry={() => refetch()}
                    retrying={isFetching}
                    rows={6}
                    className="flex-1 justify-center"
                    emptyTitle="No invoices yet"
                    emptyBody="An invoice appears here when you bill a contact from this workspace."
                    emptyAction={
                        <Button
                            variant="outline"
                            size="sm"
                            onClick={() => {
                                // Start from the workspace currency each time the
                                // sheet opens, so a code typed for one invoice
                                // does not quietly become the next one's default.
                                setCurrency(workspaceCurrency)
                                setIsSheetOpen(true)
                            }}
                        >
                            Create your first invoice
                        </Button>
                    }
                >
                <div className="mb-6">
                    <GstSummaryCard />
                    <ReceivablesBoard />
                </div>
                {/* Eight columns do not fit a 1280 screen without squeezing the
                    document, so the table scrolls inside its card rather than
                    clipping the last column. */}
                {/* Focusable so the table can be scrolled by keyboard at 200
                    percent zoom, where six columns do not fit in 640 pixels.
                    Without a tab stop the columns past the right edge were
                    unreachable unless one of them happened to hold a button;
                    the reader had to reach them by tabbing to a control that
                    did not exist. tabIndex makes the scroller itself a stop,
                    and the ring says so when it is. */}
                <ScrollableTable label="Invoice table, scrollable" className="rounded-sm">
                <table className="w-full text-left border-collapse">
                    <thead>
                        <tr className="bg-panel-alt border-b border-line">
                            <th scope="col" className="px-4 py-4 text-[12px] font-semibold text-ink tracking-tight">INVOICE ID</th>
                            <th scope="col" className="px-4 py-4 text-[12px] font-semibold text-ink tracking-tight">CONTACT</th>
                            <th scope="col" className="px-4 py-4 text-[12px] font-semibold text-ink tracking-tight">AMOUNT</th>
                            <th scope="col" className="px-4 py-4 text-[12px] font-semibold text-ink tracking-tight">PAID</th>
                            <th scope="col" className="px-4 py-4 text-[12px] font-semibold text-ink tracking-tight">OUTSTANDING</th>
                            <th scope="col" className="px-4 py-4 text-[12px] font-semibold text-ink tracking-tight">STATUS</th>
                            <th scope="col" className="px-4 py-4 text-[12px] font-semibold text-ink tracking-tight">ISSUED DOCUMENT</th>
                            <th scope="col" className="px-4 py-4 text-[12px] font-semibold text-ink tracking-tight text-right">DUE DATE</th>
                            <th scope="col" className="sticky right-0 w-16 bg-panel-alt px-4 py-4 text-right text-[12px] font-semibold tracking-tight text-ink">ACTIONS</th>
                        </tr>
                    </thead>
                    <tbody className="divide-y divide-zinc-100">
                        {invoices.map((inv) => (
                                <tr key={inv.id} className="hover:bg-panel-alt transition-colors">
                                    {/* The serial is what the buyer quotes back, so it is what the
                                        row leads with once the invoice has one. Before that the row
                                        has only its id, which is a handle, not a document number. */}
                                    <td className="px-4 py-4 text-[13px] font-medium text-ink">
                                        {inv.invoice_number ?? `#${(inv.id > 0) ? inv.id : '---'}`}
                                    </td>
                                    <td className="px-4 py-4 text-[13px] text-ink-3">{inv.contact_name || `Contact #${inv.contact_id}`}</td>
                                    <td className="px-4 py-4 text-[13px] font-semibold text-ink">
                                        {formatCurrency(inv.total_amount, inv.currency)}
                                        {inv.last_email_status === "failed" ? (
                                            <span
                                                title={inv.last_email_error || "The last email for this invoice was not sent."}
                                                className="ml-2 inline-flex items-center rounded-sm border border-risk/30 bg-risk-quiet px-1.5 py-0.5 text-[10px] font-medium text-risk"
                                            >
                                                Email failed
                                            </span>
                                        ) : null}
                                    </td>
                                    <td className="px-4 py-4 text-[13px] text-ink-2">{formatCurrency(inv.amount_paid ?? 0, inv.currency)}</td>
                                    <td className={`px-4 py-4 text-[13px] ${Number(inv.balance ?? 0) > 0 ? 'font-medium text-ink' : 'text-ink-3'}`}>
                                        {formatCurrency(inv.balance ?? 0, inv.currency)}
                                        {Number(inv.amount_credited ?? 0) > 0 ? (
                                            <span className="ml-1 text-micro text-ink-3">
                                                {formatCurrency(Number(inv.amount_credited), inv.currency)} credited
                                            </span>
                                        ) : null}
                                    </td>
                                    <td className="px-4 py-4">
                                        <span className={`inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-medium
                                            ${inv.status === 'draft' ? 'bg-sunken text-ink-2' :
                                              inv.status === 'sent' ? 'bg-accent-quiet text-accent-ink' :
                                              inv.status === 'paid' ? 'bg-positive-quiet text-positive' :
                                              'bg-risk-quiet text-risk'}`}>
                                            {inv.status}
                                        </span>
                                    </td>
                                    <td className="px-4 py-4 text-[13px]">
                                        {inv.document_issuer ? (
                                            <div className="leading-tight">
                                                <div className="whitespace-nowrap text-ink">{inv.document_number}</div>
                                                <div className="text-[11px] text-ink-3">
                                                    {inv.document_issuer}
                                                    {inv.document_date ? ` / ${formatDate(inv.document_date)}` : ''}
                                                </div>
                                            </div>
                                        ) : (
                                            <span className="text-[12px] text-ink-3">Not attached</span>
                                        )}
                                    </td>
                                    <td className="px-4 py-4 text-[13px] text-ink-3 text-right">{formatDate(inv.due_date) || 'N/A'}</td>
                                    {/* The one control on the row, held against the
                                        right edge: at 640 the columns scroll under it
                                        instead of the menu being past the edge. */}
                                    <td className="sticky right-0 bg-panel px-4 py-4 text-right">
                                        <DropdownMenu>
                                            <DropdownMenuTrigger asChild>
                                                <Button
                                                    variant="ghost"
                                                    size="sm"
                                                    className="h-7 w-7 p-0 text-ink-3 hover:text-ink"
                                                    aria-label={`Actions for invoice ${inv.invoice_number ?? inv.id}`}
                                                >
                                                    <MoreHorizontal className="w-4 h-4" aria-hidden="true" />
                                                </Button>
                                            </DropdownMenuTrigger>
                                            <DropdownMenuContent align="end" className="w-56">
                                                <DropdownMenuItem
                                                    onClick={() => setHistoryInvoice(inv)}
                                                    className="text-[13px] cursor-pointer"
                                                >
                                                    <History className="w-3.5 h-3.5" />
                                                    Money history
                                                </DropdownMenuItem>
                                                {canTakePayment ? (
                                                    <DropdownMenuItem
                                                        onClick={() => copyPayLink(inv.id)}
                                                        className="text-[13px] cursor-pointer"
                                                    >
                                                        <Link2 className="w-3.5 h-3.5" />
                                                        Copy pay link
                                                    </DropdownMenuItem>
                                                ) : null}
                                                {canTakePayment && inv.status !== 'paid' && inv.status !== 'cancelled' ? (
                                                    <DropdownMenuItem
                                                        onClick={() => {
                                                            setRevokingInvoice(inv)
                                                            setRevokeError(null)
                                                        }}
                                                        className="text-[13px] cursor-pointer"
                                                    >
                                                        <Link2Off className="w-3.5 h-3.5" />
                                                        Cancel pay link
                                                    </DropdownMenuItem>
                                                ) : null}
                                                <RoleGuard allowedRoles={WRITERS}>
                                                    <DropdownMenuItem
                                                        onClick={() => {
                                                            setPayingInvoice(inv)
                                                            setPaymentAmount(String(inv.balance ?? ""))
                                                            setPaymentError(null)
                                                        }}
                                                        className="text-[13px] cursor-pointer"
                                                    >
                                                        <Wallet className="w-3.5 h-3.5" />
                                                        Record payment
                                                    </DropdownMenuItem>
                                                    <DropdownMenuItem
                                                        onClick={() => handleSendEmailClick(inv)}
                                                        className="text-[13px] cursor-pointer"
                                                    >
                                                        <Mail className="w-3.5 h-3.5" />
                                                        Send via Email
                                                    </DropdownMenuItem>
                                                    {inv.status === 'draft' ? (
                                                        <DropdownMenuItem
                                                            onClick={() => openIssueDialog(inv)}
                                                            className="text-[13px] cursor-pointer"
                                                        >
                                                            <FileCheck className="w-3.5 h-3.5" />
                                                            Issue this invoice
                                                        </DropdownMenuItem>
                                                    ) : null}
                                                    {inv.status === 'draft' && !inv.invoice_number ? (
                                                        <DropdownMenuItem
                                                            onClick={() => {
                                                                setDiscardingInvoice(inv)
                                                                setDiscardError(null)
                                                            }}
                                                            className="text-[13px] cursor-pointer text-risk"
                                                        >
                                                            <Trash2 className="w-3.5 h-3.5" />
                                                            Discard draft
                                                        </DropdownMenuItem>
                                                    ) : null}
                                                    {inv.invoice_number && inv.status !== 'void' ? (
                                                        <DropdownMenuItem
                                                            onClick={() => {
                                                                setVoidingInvoice(inv)
                                                                setVoidReason("")
                                                                setVoidError(null)
                                                            }}
                                                            className="text-[13px] cursor-pointer"
                                                        >
                                                            <Ban className="w-3.5 h-3.5" />
                                                            Void invoice
                                                        </DropdownMenuItem>
                                                    ) : null}
                                                    {inv.invoice_number && inv.status !== 'void' && Number(inv.balance ?? 0) > 0 ? (
                                                        <DropdownMenuItem
                                                            onClick={() => {
                                                                setCreditingInvoice(inv)
                                                                setCreditAmount("")
                                                                setCreditReason("")
                                                                setCreditError(null)
                                                            }}
                                                            className="text-[13px] cursor-pointer"
                                                        >
                                                            <FileMinus className="w-3.5 h-3.5" />
                                                            Credit note
                                                        </DropdownMenuItem>
                                                    ) : null}
                                                    {inv.status !== 'void' ? (
                                                        <DropdownMenuItem
                                                            onClick={() => {
                                                                setMovingInvoice(inv)
                                                                setMoveTarget(null)
                                                                setMoveQuery("")
                                                                setMoveError(null)
                                                            }}
                                                            className="text-[13px] cursor-pointer"
                                                        >
                                                            <Users className="w-3.5 h-3.5" />
                                                            Move to another customer
                                                        </DropdownMenuItem>
                                                    ) : null}
                                                    {inv.invoice_number ? (
                                                        <DropdownMenuItem
                                                            onClick={() => {
                                                                // A print view, not a generated file: what
                                                                // the buyer gets is what this page shows.
                                                                window.open(`/finance/invoices/${inv.id}/print`, '_blank')
                                                            }}
                                                            className="text-[13px] cursor-pointer"
                                                        >
                                                            <FileText className="w-3.5 h-3.5" />
                                                            Print invoice
                                                        </DropdownMenuItem>
                                                    ) : null}
                                                    <DropdownMenuItem
                                                        onClick={() => {
                                                            setDocumentInvoice(inv)
                                                            setDocumentError(null)
                                                        }}
                                                        className="text-[13px] cursor-pointer"
                                                    >
                                                        <FileText className="w-3.5 h-3.5" />
                                                        {inv.document_file_id ? 'Replace document' : 'Attach document'}
                                                    </DropdownMenuItem>
                                                    <DropdownMenuItem
                                                        disabled={!inv.document_file_id}
                                                        title={inv.document_file_id
                                                            ? undefined
                                                            : 'Attach the invoice your accounting tool issued first.'}
                                                        onClick={() => {
                                                            // The item is disabled without a document;
                                                            // the handler refuses too, because a
                                                            // disabled menu item is a hint and the
                                                            // server is the rule.
                                                            if (!inv.document_file_id) {
                                                                toast.error("Attach the invoice your accounting tool issued first.")
                                                                return
                                                            }
                                                            setSendingInvoice(inv)
                                                            setSendError(null)
                                                        }}
                                                        className="text-[13px] cursor-pointer"
                                                    >
                                                        <Send className="w-3.5 h-3.5" />
                                                        Send on WhatsApp
                                                    </DropdownMenuItem>
                                                </RoleGuard>
                                            </DropdownMenuContent>
                                        </DropdownMenu>
                                    </td>
                                </tr>
                            ))}
                    </tbody>
                </table>
                </ScrollableTable>
                </ListState>
                {!isError && total > 0 ? (
                    <Pagination
                        page={page}
                        pageSize={pageSize}
                        total={total}
                        noun="invoices"
                        onPageChange={setPage}
                        onPageSizeChange={(size) => { setPageSize(size); setPage(1); }}
                        isLoading={isFetching}
                    />
                ) : null}
            </div>

            {/* Email Recipient Dialog */}
            {/* Record a payment: the backend could always do this; no screen could
                reach it, so a partial invoice was a state nobody could create. */}
            <Dialog open={!!payingInvoice} onOpenChange={(open) => (open ? null : closePaymentDialog())}>
                <DialogContent className="sm:max-w-[420px]">
                    <DialogHeader>
                        <DialogTitle>Record a payment</DialogTitle>
                        <DialogDescription>
                            {payingInvoice
                                ? `Invoice #${payingInvoice.id}, ${formatCurrency(payingInvoice.balance ?? 0, payingInvoice.currency)} outstanding.`
                                : null}
                        </DialogDescription>
                    </DialogHeader>
                    <form
                        onSubmit={(e) => {
                            e.preventDefault()
                            submitPayment()
                        }}
                    >
                        <div className="space-y-2 py-4">
                            <Label htmlFor="payment-amount">Amount</Label>
                            <Input
                                id="payment-amount"
                                type="number"
                                min="0"
                                step="0.01"
                                value={paymentAmount}
                                onChange={(e) => setPaymentAmount(e.target.value)}
                                className="h-9"
                            />
                            {paymentError ? (
                                <p role="alert" className="rounded-sm border border-risk/30 bg-risk-quiet px-2.5 py-2 text-body text-ink">
                                    {paymentError}
                                </p>
                            ) : null}
                        </div>
                        <DialogFooter className="gap-2">
                            <Button type="button" variant="ghost" onClick={closePaymentDialog}>
                                Cancel
                            </Button>
                            <Button type="submit" disabled={recordPayment.isPending || !paymentAmount.trim()}>
                                {recordPayment.isPending ? "Recording..." : "Record payment"}
                            </Button>
                        </DialogFooter>
                    </form>
                </DialogContent>
            </Dialog>

            {/* Issue a draft: the other half of the draft route. The description,
                quantity and price are the draft's own - they are what the customer
                agreed to - and only the Rule 46 details are asked for here. */}
            <Dialog open={!!issuingInvoice} onOpenChange={(open) => (open ? null : closeIssueDialog())}>
                <DialogContent className="sm:max-w-[520px]">
                    <DialogHeader>
                        <DialogTitle>Issue this invoice</DialogTitle>
                        <DialogDescription>
                            {issuingInvoice
                                ? `Invoice #${issuingInvoice.id} becomes a real bill: it takes a number, the tax is computed and it can then be paid.`
                                : null}
                        </DialogDescription>
                    </DialogHeader>
                    <form
                        onSubmit={(e) => {
                            e.preventDefault()
                            submitIssue()
                        }}
                    >
                        <div className="space-y-3 py-4">
                            {(issuingInvoice?.items ?? []).map((item) => (
                                <div key={item.id} className="rounded-sm border border-line px-3 py-2.5 space-y-2">
                                    <div className="flex items-baseline justify-between gap-2">
                                        <p className="text-body text-ink truncate">{item.description}</p>
                                        <p className="text-micro text-ink-3 shrink-0">
                                            {item.quantity} × {formatCurrency(Number(item.unit_price), issuingInvoice?.currency ?? "INR")}
                                        </p>
                                    </div>
                                    <div className="grid grid-cols-3 gap-2">
                                        <div className="space-y-1">
                                            <Label htmlFor={`hsn-${item.id}`} className="text-micro text-ink-3">HSN / SAC</Label>
                                            <Input
                                                id={`hsn-${item.id}`}
                                                value={issueLines[item.id]?.hsn_sac ?? ""}
                                                onChange={(e) => setIssueLines((prev) => ({ ...prev, [item.id]: { ...prev[item.id], hsn_sac: e.target.value } }))}
                                                placeholder="998311"
                                                className="h-8"
                                                maxLength={8}
                                            />
                                        </div>
                                        <div className="space-y-1">
                                            <Label htmlFor={`unit-${item.id}`} className="text-micro text-ink-3">Unit</Label>
                                            <Input
                                                id={`unit-${item.id}`}
                                                value={issueLines[item.id]?.unit ?? ""}
                                                onChange={(e) => setIssueLines((prev) => ({ ...prev, [item.id]: { ...prev[item.id], unit: e.target.value } }))}
                                                placeholder="NOS"
                                                className="h-8"
                                                maxLength={16}
                                            />
                                        </div>
                                        <div className="space-y-1">
                                            <Label htmlFor={`rate-${item.id}`} className="text-micro text-ink-3">Tax %</Label>
                                            <Input
                                                id={`rate-${item.id}`}
                                                type="number"
                                                min="0"
                                                max="28"
                                                step="0.01"
                                                value={issueLines[item.id]?.rate ?? ""}
                                                onChange={(e) => setIssueLines((prev) => ({ ...prev, [item.id]: { ...prev[item.id], rate: e.target.value } }))}
                                                className="h-8"
                                            />
                                        </div>
                                    </div>
                                </div>
                            ))}
                            <div className="space-y-1">
                                <Label htmlFor="issue-due-date" className="text-micro text-ink-3">Due date</Label>
                                <Input
                                    id="issue-due-date"
                                    type="date"
                                    value={issueDueDate}
                                    onChange={(e) => setIssueDueDate(e.target.value)}
                                    className="h-8"
                                />
                            </div>
                            {issueError ? (
                                <p role="alert" className="rounded-sm border border-risk/30 bg-risk-quiet px-2.5 py-2 text-body text-ink">
                                    {issueError}
                                </p>
                            ) : null}
                        </div>
                        <DialogFooter className="gap-2">
                            <Button type="button" variant="ghost" onClick={closeIssueDialog}>
                                Cancel
                            </Button>
                            <Button type="submit" disabled={issueDraft.isPending}>
                                {issueDraft.isPending ? "Issuing..." : "Issue invoice"}
                            </Button>
                        </DialogFooter>
                    </form>
                </DialogContent>
            </Dialog>

            {/* Discard a draft. Nothing was issued, nothing was numbered, nobody
                was billed: the row is a form somebody abandoned, and throwing it
                away is the only exit it has. The dialog says it is gone for good,
                because "remove" would read like it could be recovered. */}
            <Dialog open={!!discardingInvoice} onOpenChange={(open) => (open ? null : closeDiscardDialog())}>
                <DialogContent className="sm:max-w-[440px]">
                    <DialogHeader>
                        <DialogTitle>Throw this draft away?</DialogTitle>
                        <DialogDescription>
                            {discardingInvoice
                                ? `Draft #${discardingInvoice.id} for ${discardingInvoice.contact_name ?? "a customer"} is deleted and cannot be recovered.`
                                : null}
                        </DialogDescription>
                    </DialogHeader>
                    <div className="space-y-2 py-3 text-body text-ink-2">
                        <p>                        Never issued, so no customer has seen it and it counts in no total</p>
                        <p>The customer, their other invoices and every report figure stay exactly as they are.</p>
                        {discardError ? (
                            <p role="alert" className="rounded-sm border border-risk/30 bg-risk-quiet px-2.5 py-2 text-body text-ink">
                                {discardError}
                            </p>
                        ) : null}
                    </div>
                    <DialogFooter className="gap-2">
                        <Button type="button" variant="ghost" onClick={closeDiscardDialog}>
                            Keep the draft
                        </Button>
                        <Button type="button" variant="destructive" onClick={() => void submitDiscard()} disabled={discardDraft.isPending}>
                            {discardDraft.isPending ? "Discarding..." : "Throw it away"}
                        </Button>
                    </DialogFooter>
                </DialogContent>
            </Dialog>

            {/* Void an invoice: the server could always do this and the only way
                in was the API, so correcting a wrong invoice was a hand job. The
                reason is required because the row keeps its serial and says why. */}
            <Dialog
                open={!!revokingInvoice}
                onOpenChange={(open) => {
                    if (!open) {
                        setRevokingInvoice(null)
                        setRevokeError(null)
                    }
                }}
            >
                <DialogContent className="sm:max-w-[440px]">
                    <DialogHeader>
                        <DialogTitle>Cancel this pay link</DialogTitle>
                        <DialogDescription>
                            {revokingInvoice
                                ? `Every pay link already sent for ${revokingInvoice.invoice_number ?? `#${revokingInvoice.id}`} stops working, including one a customer may already have open. You get a new link for the same invoice to send instead.`
                                : null}
                        </DialogDescription>
                    </DialogHeader>
                    <div className="space-y-2 py-4">
                        <p className="text-body text-ink-2">
                            The invoice itself is unchanged: same amount, same customer, same number.
                        </p>
                        {revokeError ? (
                            <p role="alert" className="rounded-sm border border-risk/30 bg-risk-quiet px-2.5 py-2 text-body text-ink">
                                {revokeError}
                            </p>
                        ) : null}
                    </div>
                    <DialogFooter className="gap-2">
                        <Button
                            type="button"
                            variant="ghost"
                            onClick={() => {
                                setRevokingInvoice(null)
                                setRevokeError(null)
                            }}
                        >
                            Keep the link
                        </Button>
                        <Button type="button" onClick={confirmRevokePayLink} disabled={revokePayLink.isPending}>
                            {revokePayLink.isPending ? 'Cancelling...' : 'Cancel link and copy a new one'}
                        </Button>
                    </DialogFooter>
                </DialogContent>
            </Dialog>

            <Dialog open={!!voidingInvoice} onOpenChange={(open) => (open ? null : closeVoidDialog())}>
                <DialogContent className="sm:max-w-[420px]">
                    <DialogHeader>
                        <DialogTitle>Void invoice</DialogTitle>
                        <DialogDescription>
                            {voidingInvoice
                                ? `${voidingInvoice.invoice_number ?? `#${voidingInvoice.id}`} keeps its number and is marked cancelled. Nothing is deleted.`
                                : null}
                        </DialogDescription>
                    </DialogHeader>
                    <form
                        onSubmit={(e) => {
                            e.preventDefault()
                            submitVoid()
                        }}
                    >
                        <div className="space-y-2 py-4">
                            <Label htmlFor="void-reason">Why</Label>
                            <Input
                                id="void-reason"
                                value={voidReason}
                                onChange={(e) => setVoidReason(e.target.value)}
                                placeholder="Wrong buyer, duplicate issue, cancelled order"
                                className="h-9"
                                maxLength={200}
                            />
                            <p className="text-micro text-ink-3">
                                Written on the invoice and kept in its money history.
                            </p>
                            {voidError ? (
                                <p role="alert" className="rounded-sm border border-risk/30 bg-risk-quiet px-2.5 py-2 text-body text-ink">
                                    {voidError}
                                </p>
                            ) : null}
                        </div>
                        <DialogFooter className="gap-2">
                            <Button type="button" variant="ghost" onClick={closeVoidDialog}>
                                Cancel
                            </Button>
                            <Button type="submit" disabled={voidInvoice.isPending || voidReason.trim().length < 3}>
                                {voidInvoice.isPending ? "Voiding..." : "Void invoice"}
                            </Button>
                        </DialogFooter>
                    </form>
                </DialogContent>
            </Dialog>

            <Dialog open={!!movingInvoice} onOpenChange={(open) => (open ? null : setMovingInvoice(null))}>
                <DialogContent className="sm:max-w-[460px]">
                    <DialogHeader>
                        <DialogTitle>Move to another customer</DialogTitle>
                        <DialogDescription>
                            {movingInvoice
                                ? `${movingInvoice.invoice_number ?? `#${movingInvoice.id}`} moves to the customer you pick. The amount, the payments and the books stay with the invoice; the trail records who it belonged to.`
                                : null}
                        </DialogDescription>
                    </DialogHeader>
                    <form
                        onSubmit={(e) => {
                            e.preventDefault()
                            if (!movingInvoice || !moveTarget) return
                            setMoveError(null)
                            reassignInvoice.mutate(
                                { invoice_id: movingInvoice.id, contact_id: moveTarget.id },
                                {
                                    onSuccess: () => {
                                        toast.success(`Invoice ${movingInvoice.invoice_number ?? movingInvoice.id} moved to ${moveTarget.name}.`)
                                        setMovingInvoice(null)
                                    },
                                    onError: (error: unknown) => setMoveError(errorMessage(error) || "The invoice was not moved"),
                                },
                            )
                        }}
                    >
                        <div className="space-y-2 py-4">
                            {moveTarget ? (
                                <div className="flex items-center justify-between rounded-md border border-line px-3 py-2">
                                    <span className="text-[13px] text-ink">{moveTarget.name}</span>
                                    <button
                                        type="button"
                                        onClick={() => setMoveTarget(null)}
                                        className="text-[12px] text-ink-3 hover:text-ink"
                                    >
                                        Change
                                    </button>
                                </div>
                            ) : (
                                <>
                                    <Input
                                        id="move-customer-search"
                                        placeholder="Search contacts by name, email or phone"
                                        value={moveQuery}
                                        onChange={(e) => setMoveQuery(e.target.value)}
                                        className="h-9 border-line-strong focus-visible:ring-zinc-900 text-[13px]"
                                    />
                                    {moveMatches.length > 0 ? (
                                        <ul className="max-h-44 overflow-y-auto rounded-md border border-line">
                                            {moveMatches
                                                .filter((c) => c.id !== movingInvoice?.contact_id)
                                                .map((c) => (
                                                    <li key={c.id}>
                                                        <button
                                                            type="button"
                                                            onClick={() => {
                                                                setMoveTarget({ id: c.id, name: c.name })
                                                                setMoveQuery("")
                                                            }}
                                                            className="w-full px-3 py-2 text-left text-[13px] text-ink hover:bg-panel-alt"
                                                        >
                                                            {c.name}
                                                            {c.email ? <span className="ml-2 text-ink-3">{c.email}</span> : null}
                                                        </button>
                                                    </li>
                                                ))}
                                        </ul>
                                    ) : (
                                        <p className="text-[12px] text-ink-3">
                                            No other customer matches, so add one on Contacts first
                                        </p>
                                    )}
                                </>
                            )}
                            {moveError ? (
                                <p role="alert" className="rounded-sm border border-risk/30 bg-risk-quiet px-2.5 py-2 text-body text-ink">
                                    {moveError}
                                </p>
                            ) : null}
                        </div>
                        <DialogFooter className="gap-2">
                            <Button type="button" variant="ghost" onClick={() => setMovingInvoice(null)}>
                                Cancel
                            </Button>
                            <Button type="submit" disabled={!moveTarget || reassignInvoice.isPending}>
                                {reassignInvoice.isPending ? "Moving..." : "Move invoice"}
                            </Button>
                        </DialogFooter>
                    </form>
                </DialogContent>
            </Dialog>

            <Dialog open={emailDialogOpen} onOpenChange={(open) => {
                setEmailDialogOpen(open)
                if (!open) { setPendingInvoice(null) }
            }}>
                <DialogContent className="bg-panel border-none shadow-e2 sm:max-w-md rounded-md">
                    <form onSubmit={(e) => { e.preventDefault(); handleConfirmSendEmail() }}>
                        <DialogHeader className="space-y-3">
                            <DialogTitle className="text-xl font-semibold text-ink">Send Invoice via Email</DialogTitle>
                            <DialogDescription className="text-ink-3 text-sm">
                                Enter the recipient's email address for Invoice #{pendingInvoiceId}.
                            </DialogDescription>
                        </DialogHeader>
                        <div className="py-6">
                            <Label htmlFor="email-recipient" className="text-ink-2 text-sm font-medium mb-2 block">
                                Recipient Email
                            </Label>
                            <Input
                                id="email-recipient"
                                type="email"
                                value={emailRecipient}
                                onChange={(e) => setEmailRecipient(e.target.value)}
                                placeholder="customer@example.com"
                                required
                                className="bg-panel border-line h-11 rounded-md shadow-none px-4 focus-visible:ring-1 focus-visible:ring-slate-900"
                            />
                        </div>
                        {emailOutcome && emailOutcome.state !== "sent" ? (
                            <p
                                role="status"
                                className={`rounded-sm border px-3 py-2 text-body ${
                                    emailOutcome.state === "failed"
                                        ? "border-risk/30 bg-risk-quiet text-ink"
                                        : "border-line bg-sunken text-ink-2"
                                }`}
                            >
                                {emailOutcome.state === "failed"
                                    ? `Not sent. ${emailOutcome.message}`
                                    : emailOutcome.message ?? "Queued."}
                            </p>
                        ) : null}
                        <DialogFooter className="gap-2 sm:gap-0">
                            <Button
                                type="button"
                                variant="ghost"
                                onClick={() => setEmailDialogOpen(false)}
                                className="rounded-md h-10"
                            >
                                Cancel
                            </Button>
                            <Button
                                type="submit"
                                disabled={emailOutcome?.state === "sending" || !emailRecipient.trim()}
                                className="bg-ink hover:bg-slate-800 text-white rounded-md shadow-none h-10"
                            >
                                {emailOutcome?.state === "sending" ? "Sending…" : "Send"}
                            </Button>
                        </DialogFooter>
                    </form>
                </DialogContent>
            </Dialog>

            {/* A credit note takes money off an invoice that has already been
                issued. Keyed by invoice so the amount and reason start empty for
                each one rather than carrying the last dialog's typing over. */}
            <CreditNoteDialog
                key={creditingInvoice?.id ?? 'none'}
                invoice={creditingInvoice}
                pending={creditInvoice.isPending}
                error={creditError}
                onCancel={() => {
                    setCreditingInvoice(null)
                    setCreditError(null)
                }}
                onCredit={(amount, reason) => {
                    setCreditAmount(amount)
                    setCreditReason(reason)
                    submitCreditNote()
                }}
            />

            {/* The invoice the accounting tool issued. This product carries it
                and sends it; it never issues one, so there is no number here
                that we made up. */}
            <Dialog open={!!documentInvoice} onOpenChange={(open) => (open ? null : closeDocumentDialog())}>
                <DialogContent className="sm:max-w-[440px]">
                    <DialogHeader>
                        <DialogTitle>Attach the issued invoice</DialogTitle>
                        <DialogDescription>
                            {documentInvoice
                                ? `Invoice #${documentInvoice.id}. Upload the PDF your accounting tool issued, and enter what it says.`
                                : null}
                        </DialogDescription>
                    </DialogHeader>
                    <form
                        onSubmit={(e) => {
                            e.preventDefault()
                            submitDocument()
                        }}
                    >
                        <div className="space-y-3 py-4">
                            <div className="space-y-2">
                                <Label htmlFor="document-file">Document (PDF)</Label>
                                <FilePicker
                                    id="document-file"
                                    label="Choose a PDF"
                                    accept="application/pdf,image/png,image/jpeg"
                                    chosen={documentFile?.name ?? null}
                                    onFile={setDocumentFile}
                                    hint="PDF, PNG or JPEG, up to 10 MB."
                                />
                                {/* Said plainly, because a workspace that assumes a
                                    scan would hand its own customer a file nobody
                                    checked. The type comes from the bytes and the size
                                    is capped; nothing looks inside. */}
                                <p className="text-[11px] text-ink-3">
                                    Stored as uploaded, and not scanned for malware
                                </p>
                            </div>
                            <div className="space-y-2">
                                <Label htmlFor="document-issuer">Issued by</Label>
                                <Input
                                    id="document-issuer"
                                    value={documentIssuer}
                                    onChange={(e) => setDocumentIssuer(e.target.value)}
                                    placeholder="The accounting tool, as printed on it"
                                    className="h-9 text-[13px]"
                                />
                            </div>
                            <div className="space-y-2">
                                <Label htmlFor="document-number">Number on the document</Label>
                                <Input
                                    id="document-number"
                                    value={documentNumber}
                                    onChange={(e) => setDocumentNumber(e.target.value)}
                                    placeholder="Copied from the document"
                                    className="h-9 text-[13px]"
                                />
                            </div>
                            <div className="space-y-2">
                                <Label htmlFor="document-date">Date on the document</Label>
                                <Input
                                    id="document-date"
                                    type="date"
                                    value={documentDate}
                                    onChange={(e) => setDocumentDate(e.target.value)}
                                    className="h-9 text-[13px]"
                                />
                                <p className="text-[11px] text-ink-3">
                                    Shown elsewhere on this screen as {formatDate(documentDate) || '1 Dec 2026'}.
                                </p>
                            </div>
                            {documentError ? (
                                <p role="alert" className="rounded-sm border border-risk/30 bg-risk-quiet px-2.5 py-2 text-body text-ink">
                                    {documentError}
                                </p>
                            ) : null}
                        </div>
                        <DialogFooter className="gap-2">
                            <Button type="button" variant="ghost" onClick={closeDocumentDialog}>
                                Cancel
                            </Button>
                            <Button type="submit" disabled={attachDocument.isPending}>
                                {attachDocument.isPending ? "Attaching..." : "Attach"}
                            </Button>
                        </DialogFooter>
                    </form>
                </DialogContent>
            </Dialog>

            {/* Sending the document to the customer. WhatsApp allows a
                free-form message only inside the 24-hour window, and the server
                refuses outside it; that refusal is shown here rather than being
                turned into a generic failure. */}
            <Dialog open={!!sendingInvoice} onOpenChange={(open) => (open ? null : closeSendDialog())}>
                <DialogContent className="sm:max-w-[440px]">
                    <DialogHeader>
                        <DialogTitle>Send the document on WhatsApp</DialogTitle>
                        <DialogDescription>
                            {sendingInvoice
                                ? `Invoice #${sendingInvoice.id}${sendingInvoice.document_number ? `, document ${sendingInvoice.document_number}` : ''}. WhatsApp allows a free-form message only within 24 hours of the customer's last message; outside that window, send a template instead.`
                                : null}
                        </DialogDescription>
                    </DialogHeader>
                    <form
                        onSubmit={(e) => {
                            e.preventDefault()
                            submitSendDocument()
                        }}
                    >
                        <div className="space-y-3 py-4">
                            <div className="space-y-2">
                                <Label htmlFor="send-to">Send to</Label>
                                <Input
                                    id="send-to"
                                    value={sendToNumber}
                                    onChange={(e) => setSendToNumber(e.target.value)}
                                    placeholder="Leave empty for this invoice's customer"
                                    className="h-9 text-[13px]"
                                />
                                {/* The customer record carries what WhatsApp last
                                    said about the number. A number known not to be
                                    on WhatsApp is the one case where this document
                                    cannot arrive, so it is said here, before the
                                    button. A warning rather than a block: the fact
                                    was learned at some past moment, and sending to a
                                    number that has since been fixed is allowed. */}
                                {sendingInvoice?.contact_whatsapp_state === 'not_on' &&
                                !sendToNumber.trim() ? (
                                    <p role="status" className="text-micro text-risk" data-not-on-whatsapp>
                                        {sendingInvoice.contact_phone ?? 'This customer'}{' '}
                                        is not on WhatsApp, so check the number or send it by email
                                    </p>
                                ) : null}
                            </div>
                            <div className="space-y-2">
                                <Label htmlFor="send-caption">Message (optional)</Label>
                                <Input
                                    id="send-caption"
                                    value={sendCaption}
                                    onChange={(e) => setSendCaption(e.target.value)}
                                    placeholder="Here is your invoice."
                                    className="h-9 text-[13px]"
                                />
                            </div>
                            {sendError ? (
                                <p role="alert" className="rounded-sm border border-risk/30 bg-risk-quiet px-2.5 py-2 text-body text-ink">
                                    {sendError}
                                </p>
                            ) : null}
                        </div>
                        <DialogFooter className="gap-2">
                            <Button type="button" variant="ghost" onClick={closeSendDialog}>
                                Cancel
                            </Button>
                            <Button type="submit" disabled={sendDocument.isPending}>
                                {sendDocument.isPending ? "Sending..." : "Send"}
                            </Button>
                        </DialogFooter>
                    </form>
                </DialogContent>
            </Dialog>

            <InvoiceHistorySheet
                invoiceId={historyInvoice?.id ?? null}
                invoiceLabel={historyInvoice?.invoice_number ? `invoice ${historyInvoice.invoice_number}` : 'this invoice'}
                open={historyInvoice !== null}
                onOpenChange={(open) => { if (!open) setHistoryInvoice(null) }}
            />
        </div>
    )
}
