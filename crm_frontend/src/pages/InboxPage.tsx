import { useEffect, useRef, useState } from "react"
import { useCanWrite } from "@/hooks/useCanWrite"
import { Link, useSearchParams } from "react-router-dom"
import { useAssignedConversations, useAssignConversation, useAssignees, type AssignFilter } from "@/hooks/useAssignment"
import { defaultCaption, useSendInvoice, useThreadInvoices, type SendableInvoice } from "@/hooks/useSendInvoice"
import { useSavedReplies, useSaveReply } from "@/hooks/useSavedReplies"
import { FOLLOWUP_LABELS, useDismissFollowup, useFollowupQueue, type FollowupKind } from "@/hooks/useFollowupQueue"
import { useMessages } from "@/hooks/useMessages"
import { useAISuggestions } from "@/hooks/useAISuggestions"
import { useAiSummary } from "@/hooks/useAiSummary"
import { useSentiment } from "@/hooks/useSentiment"
import { useSendWhatsApp } from "@/hooks/useCommunications"
import { SendTemplateDialog } from '@/components/inbox/SendTemplateDialog'
import { useWhatsAppStatus } from "@/hooks/useWhatsAppStatus"
import { RecordTasks } from "@/components/tasks/RecordTasks"
import { MessageMediaBlock } from "@/components/inbox/MessageMedia"
import { formatDistanceToNow } from "date-fns"
import { Button } from "@/components/ui/button"
import {
    Dialog,
    DialogContent,
    DialogDescription,
    DialogFooter,
    DialogHeader,
    DialogTitle,
} from "@/components/ui/dialog"
import { CheckSquare, Filter, Info, Loader2, SendHorizontal } from "lucide-react"
import { AiTag } from "@/components/ui/ai-tag"
import { StatusPill } from "@/components/ui/status-pill"
import { EmptyState } from "@/components/ui/empty-state"
import { ListState } from "@/components/ui/list-state"
import { toast } from "sonner"
import { errorMessage } from "@/lib/pagination"

/** What the server said, in the words the person at the keyboard needs. */
function describeSendFailure(error: unknown): string {
    const detail = errorMessage(error)
    if (detail) return `Not sent. ${detail}`
    return "Not sent. WhatsApp refused the message, so nothing left this workspace."
}

export function InboxPage() {
    const [assignFilter, setAssignFilter] = useState<AssignFilter>('all')
    /**
     * The follow-up queue is not a second surface any more: its three questions
     * are filters on this list, so there is one heading and one list rather than
     * a block stacked above another block.
     */
    const [kindFilter, setKindFilter] = useState<'all' | FollowupKind>('all')
    const [sortOrder, setSortOrder] = useState<'action' | 'newest' | 'oldest'>('action')
    /**
     * The follow-up questions and the order are one dropdown behind a filter
     * button. Everyone, Unassigned and Mine are the tabs, because those are the
     * three ways a person splits their own work; "which of these needs a reply"
     * is a refinement of whatever is already on screen, so it lives one level in.
     */
    const [filtersOpen, setFiltersOpen] = useState(false)
    // The thread's tasks, in a dialog rather than in the message column: what is
    // due on this customer is a fact about the customer, not a message.
    const [tasksOpen, setTasksOpen] = useState(false)
    const filtersRef = useRef<HTMLDivElement | null>(null)
    const { data: followups } = useFollowupQueue()
    const dismissFollowup = useDismissFollowup()
    const {
        data: conversations = [],
        isLoading: isLoadingConvos,
        isError: convosError,
        error: convosErrorObj,
        isFetching: convosFetching,
        refetch: refetchConvos,
    } = useAssignedConversations(assignFilter)
    const { data: assignees = [] } = useAssignees()
    const assignConversation = useAssignConversation()
    const [selectedConvoId, setSelectedConvoId] = useState<number | null>(null)
    const [searchParams] = useSearchParams()
    const wantedThread = Number(searchParams.get('thread'))
    const wantedMessage = Number(searchParams.get('message'))
    const [flashMessageId, setFlashMessageId] = useState<number | null>(null)
    const { data: threadInvoices = [] } = useThreadInvoices(selectedConvoId, true)
    const sendInvoice = useSendInvoice(selectedConvoId)
    // The invoice being sent, and the line the customer will read. Choosing one
    // opens the caption so it can be changed before anything leaves the app.
    const [pendingInvoice, setPendingInvoice] = useState<SendableInvoice | null>(null)
    const [invoiceCaption, setInvoiceCaption] = useState("")
    
    // Auto-select latest if None selected and loaded
    if (!selectedConvoId && conversations.length > 0) {
        setSelectedConvoId(conversations[0].id)
    }

    // A notification names the conversation it is about, so a click opens that
    // thread instead of whatever the list happens to put first. The id is
    // checked against the list this person can actually see: a thread that was
    // deleted, or one in another workspace, leaves the inbox as it was rather
    // than showing an empty pane or an error. It runs on every change of the
    // parameter, which is the case a notification click hits when the inbox is
    // already open.
    useEffect(() => {
        if (!Number.isInteger(wantedThread) || wantedThread <= 0) return
        if (conversations.length === 0) return
        if (conversations.some((convo) => convo.id === wantedThread)) {
            setSelectedConvoId(wantedThread)
        }
    }, [wantedThread, conversations])

    const {
        messages,
        isLoading: isLoadingMessages,
        isError: messagesError,
        error: messagesErrorObj,
        isFetching: messagesFetching,
        refetch: refetchMessages,
        hasNextPage: hasOlderMessages,
        fetchNextPage: loadOlderMessages,
        isFetchingNextPage: isLoadingOlder,
        whatsappState,
    } = useMessages(selectedConvoId)

    // A search result names the message that matched, not just the thread, so
    // the person lands on the sentence they were looking for instead of the top
    // of a long conversation. It runs once the messages are on screen, because
    // an element that does not exist yet cannot be scrolled to, and the mark
    // fades: it is a pointer, not a permanent highlight.
    useEffect(() => {
        if (!Number.isInteger(wantedMessage) || wantedMessage <= 0) return
        if (selectedConvoId !== wantedThread) return
        const target = document.getElementById(`message-${wantedMessage}`)
        if (!target) return
        target.scrollIntoView({ block: 'center' })
        setFlashMessageId(wantedMessage)
        const clear = setTimeout(() => setFlashMessageId(null), 2500)
        return () => clearTimeout(clear)
    }, [wantedMessage, wantedThread, selectedConvoId, messages.length])

    /*
      Loading older messages inserts them above what is on screen, so the reader
      would be thrown to the oldest message. Record the height before asking for
      the page, and move the scroll by the difference once it has been painted.
      The inbox scrolls with the document rather than inside a pane, so the
      height that matters is the document's.
    */
    const heightBeforeOlder = useRef<number | null>(null)
    const loadOlder = () => {
        heightBeforeOlder.current = document.scrollingElement?.scrollHeight ?? null
        loadOlderMessages()
    }
    useEffect(() => {
        if (heightBeforeOlder.current === null) return
        const scroller = document.scrollingElement
        if (!scroller) return
        const delta = scroller.scrollHeight - heightBeforeOlder.current
        heightBeforeOlder.current = null
        if (delta <= 0) return
        // After paint, so the new page is part of the height being measured.
        requestAnimationFrame(() => window.scrollBy(0, delta))
    }, [messages.length])

    const aiSuggestions = useAISuggestions()
    const summarize = useAiSummary()
    const sentimentMut = useSentiment()
    const whatsapp = useWhatsAppStatus()
    const sendMessage = useSendWhatsApp()
    // A workspace with no number of its own cannot send. Until that answer is
    // in, the box stays closed rather than taking a reply it may not be able to
    // deliver; an empty box with a reason beats a message that vanishes.
    const canSend = whatsapp.data?.configured === true
    // Reading a thread is a viewer's job; changing it, or spending a paid call on
    // it, is a member's. The API refuses these anyway, so a viewer shown one is
    // being offered a 403.
    const canWrite = useCanWrite()
    
    // Message input state
    const [messageInput, setMessageInput] = useState("")
    const [templateOpen, setTemplateOpen] = useState(false)
    const { data: savedReplies = [] } = useSavedReplies()
    const saveReply = useSaveReply()
    // Saving the box as a canned answer: the title is asked for inline, because a
    // picker full of untitled answers is a picker nobody uses.
    const [savingReply, setSavingReply] = useState(false)
    const [replyTitle, setReplyTitle] = useState("")
    const inputRef = useRef<HTMLInputElement>(null)

    // A suggestion is a draft, not a send. It goes into the box where it can be
    // edited, and the person decides whether it leaves.
    // Named for what it does, not for a hook: the "use" prefix made the lint
    // read a plain click handler as a hook called inside a callback.
    const applySuggestion = (text: string) => {
        setMessageInput(text)
        inputRef.current?.focus()
    }

    const handleSendMessage = () => {
        const text = messageInput.trim()
        const convo = conversations.find(c => c.id === selectedConvoId)
        // A thread with no customer number cannot be replied to: there is no
        // number to send to, and the composer stays inert rather than sending
        // a message into nothing.
        if (!text || !convo || !convo.customer_number || !canSend || sendMessage.isPending) return
        sendMessage.mutate(
            { to_number: convo.customer_number, message: text, conversationId: convo.id },
            {
                onSuccess: () => setMessageInput(""),
                // A failed send keeps the text where it is: losing the reply
                // would be worse than the failure.
                onError: (error) => toast.error(describeSendFailure(error)),
            }
        )
    }

    const handleKeyDown = (e: React.KeyboardEvent) => {
        if (e.key === 'Enter' && !e.shiftKey) {
            e.preventDefault()
            handleSendMessage()
        }
    }

    // Conversation level summary state; resets on convo change
    // Using local state for UI demonstration; could be persisted to DB or Cache
    const [threadSummary, setThreadSummary] = useState<string | null>(null)
    const [summaryError, setSummaryError] = useState<string | null>(null)
    const [suggestionsNote, setSuggestionsNote] = useState<string | null>(null)

    // Reset UI state when switching chats
    const handleSelectThread = (id: number) => {
        setSelectedConvoId(id)
        aiSuggestions.reset()
        setThreadSummary(null)
        setSummaryError(null)
    }

    const handleGenerateSuggestions = () => {
        if (!selectedConvoId) return
        setSuggestionsNote(null)
        aiSuggestions.mutate(selectedConvoId, {
            onSuccess: (data) => {
                // An empty list is not a success worth announcing: nothing was
                // produced, and the screen should say that rather than nothing.
                if (!data || data.length === 0) {
                    setSuggestionsNote(
                        "Nothing came back from the AI service, so there are no drafts to offer. The thread is unaffected."
                    )
                }
            },
            onError: (error) => setSuggestionsNote(errorMessage(error)),
        })
    }

    /**
     * The rows the list draws, in the order it draws them.
     *
     * With a follow-up filter on, the list is that queue's own rows in the order
     * the server ranked them, and the reason travels with each row: "owes money"
     * without the amount is a puzzle rather than a fact. Without a filter the
     * order is whatever the sort control says, and "needs action first" puts the
     * three queues ahead of everything else.
     */
    const followupReasons = new Map<number, { kind: FollowupKind; reason: string }>()
    if (followups) {
        for (const kind of Object.keys(followups.lists) as FollowupKind[]) {
            for (const row of followups.lists[kind] ?? []) {
                if (!followupReasons.has(row.conversation_id)) {
                    followupReasons.set(row.conversation_id, { kind, reason: row.reason })
                }
            }
        }
    }

    const visibleConversations = (() => {
        if (kindFilter !== 'all') {
            const ranked = (followups?.lists?.[kindFilter] ?? []).map(row => row.conversation_id)
            const byId = new Map(conversations.map(c => [c.id, c]))
            return ranked.map(id => byId.get(id)).filter(Boolean) as typeof conversations
        }
        const time = (c: typeof conversations[number]) => (c.last_message_at ? new Date(c.last_message_at).getTime() : 0)
        if (sortOrder === 'newest') return [...conversations].sort((a, b) => time(b) - time(a))
        if (sortOrder === 'oldest') return [...conversations].sort((a, b) => time(a) - time(b))
        // Needs action first: the three queues in their own order, then the rest
        // newest first. A thread in two queues appears once, under the first.
        const ranked: number[] = []
        for (const kind of ['needs_reply', 'owes_money', 'waiting'] as FollowupKind[]) {
            for (const row of followups?.lists?.[kind] ?? []) {
                if (!ranked.includes(row.conversation_id)) ranked.push(row.conversation_id)
            }
        }
        const byId = new Map(conversations.map(c => [c.id, c]))
        const first = ranked.map(id => byId.get(id)).filter(Boolean) as typeof conversations
        const seen = new Set(first.map(c => c.id))
        return [...first, ...conversations.filter(c => !seen.has(c.id)).sort((a, b) => time(b) - time(a))]
    })()

    const followupEmptyLine = (kind: FollowupKind) =>
        kind === 'needs_reply'
            ? 'Every customer message has been answered.'
            : kind === 'owes_money'
                ? 'No invoice is past its due date.'
                : 'Nobody is sitting on a reply from us.'

    // A dropdown that stays open behind a click somewhere else covers the list
    // it was filtering. Escape closes it too, which is what a keyboard user
    // reaches for first.
    useEffect(() => {
        if (!filtersOpen) return
        const onPointerDown = (event: MouseEvent | TouchEvent) => {
            if (filtersRef.current && !filtersRef.current.contains(event.target as Node)) setFiltersOpen(false)
        }
        const onKeyDown = (event: KeyboardEvent) => {
            if (event.key === 'Escape') setFiltersOpen(false)
        }
        document.addEventListener('mousedown', onPointerDown)
        document.addEventListener('touchstart', onPointerDown)
        document.addEventListener('keydown', onKeyDown)
        return () => {
            document.removeEventListener('mousedown', onPointerDown)
            document.removeEventListener('touchstart', onPointerDown)
            document.removeEventListener('keydown', onKeyDown)
        }
    }, [filtersOpen])

    const activeConvo = conversations.find(c => c.id === selectedConvoId)

    return (
        /*
          The inbox owns the height of the screen below the top bar, so the
          thread is the only thing that scrolls. Left as h-full it inherited an
          auto height from the page shell, grew with the conversation, and took
          the composer and the assistant bar off the screen with it.
        */
        <div className="flex w-full flex-col bg-panel lg:h-[calc(100vh-52px)] lg:flex-row lg:overflow-hidden">
            {/* Left pane: conversation list.

                Stacked above the thread on a narrow screen rather than beside it:
                at 200 percent zoom the viewport is 640 CSS pixels wide, and two
                panes side by side there leave the thread in a clipped box with
                no way to reach the right-hand side of a message. Stacked, the
                page itself scrolls and the thread gets the full width. */}
            <div className="flex w-full flex-col border-b border-line bg-panel-alt lg:h-full lg:w-[300px] lg:shrink-0 lg:border-b-0 lg:border-r">
                <h1 className="sr-only">Inbox</h1>

                {/*
                  The queue first, with its own heading and surface, then the
                  threads. It used to sit between the "Active threads" heading and
                  the list that heading named, so the heading appeared to label the
                  queue and the queue appeared to be the top of the list - one
                  confusing block. Two blocks, each heading directly above what it
                  labels.
                */}
                <div className="flex h-[42px] items-center justify-between border-b border-line px-3.5">
                    <h2 className="text-body font-semibold text-ink">Inbox</h2>
                    <span className="text-micro text-ink-3">
                        {isLoadingConvos ? 'reading…' : `${conversations.length} ${conversations.length === 1 ? 'thread' : 'threads'}`}
                    </span>
                </div>

                {/*
                  One control row, one list. The three follow-up questions are
                  filters here rather than a block above the list: stacked above,
                  the queue and the threads read as two competing lists, which is
                  exactly how it was described back to us.
                */}
                <div className="border-b border-line px-2.5 py-1.5">
                    {/*
                      One row. Everyone, Unassigned and Mine are the tabs because
                      they are the three ways someone splits the inbox up. The
                      follow-up questions and the sort order sit behind the filter
                      button to their right: they refine the list that is already
                      on screen rather than replacing it, and four tabs plus a
                      sort control in one 300px pane wrapped onto two lines.
                    */}
                    <div className="flex items-center justify-between gap-1">
                        <div className="flex items-center gap-0.5" role="tablist" aria-label="Whose threads">
                            {(['all', 'unassigned', 'me'] as AssignFilter[]).map(kind => (
                                <button
                                    key={kind}
                                    role="tab"
                                    aria-selected={assignFilter === kind}
                                    onClick={() => {
                                        setAssignFilter(kind)
                                        setSelectedConvoId(null)
                                    }}
                                    className={`tap-24 whitespace-nowrap rounded-sm px-1.5 py-1 text-micro font-medium transition-colors duration-1 ease-standard ${
                                        assignFilter === kind ? 'bg-sunken text-ink' : 'text-ink-3 hover:bg-sunken/60'
                                    }`}
                                >
                                    {kind === 'all' ? 'Everyone' : kind === 'unassigned' ? 'Unassigned' : 'Mine'}
                                </button>
                            ))}
                        </div>

                        <div className="relative shrink-0" ref={filtersRef}>
                            {/* The button says what it is doing: the active
                                question and its count, so the state is readable
                                without opening it. The name a screen reader reads
                                is the visible text, which is why there is no
                                separate aria-label saying something else. */}
                            <button
                                aria-expanded={filtersOpen}
                                aria-controls="inbox-filters"
                                onClick={() => setFiltersOpen(open => !open)}
                                className={`tap-24 flex items-center gap-1 rounded-sm px-1.5 py-1 text-micro font-medium transition-colors duration-1 ease-standard ${
                                    kindFilter === 'all' ? 'text-ink-3 hover:bg-sunken/60' : 'bg-sunken text-ink'
                                }`}
                            >
                                <Filter className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                                <span>Filter</span>
                                {kindFilter !== 'all' && (
                                    <>
                                        <span className="font-mono text-[11px]">{FOLLOWUP_LABELS[kindFilter]}</span>
                                        <span className="min-w-[16px] rounded-sm bg-line px-1 text-center font-mono text-[11px] leading-[16px]">
                                            {followups?.counts?.[kindFilter] ?? 0}
                                        </span>
                                    </>
                                )}
                            </button>

                            {filtersOpen && (
                                <div
                                    id="inbox-filters"
                                    className="absolute right-0 z-20 mt-1 w-[196px] rounded-sm border border-line bg-panel p-1 shadow-lg"
                                >
                                    <p className="px-1.5 py-0.5 text-micro font-semibold text-ink-3">Show</p>
                                    {(['all', 'needs_reply', 'owes_money', 'waiting'] as const).map(choice => {
                                        const count = choice === 'all' ? conversations.length : (followups?.counts?.[choice] ?? 0)
                                        return (
                                            <button
                                                key={choice}
                                                aria-pressed={kindFilter === choice}
                                                onClick={() => {
                                                    setKindFilter(choice)
                                                    setSelectedConvoId(null)
                                                    setFiltersOpen(false)
                                                }}
                                                className={`tap-24 flex w-full items-center justify-between gap-2 rounded-sm px-1.5 py-1 text-left text-micro transition-colors duration-1 ease-standard ${
                                                    kindFilter === choice ? 'bg-sunken text-ink' : 'text-ink-3 hover:bg-sunken/60'
                                                }`}
                                            >
                                                <span>{choice === 'all' ? 'All threads' : FOLLOWUP_LABELS[choice]}</span>
                                                <span className="min-w-[16px] rounded-sm bg-sunken px-1 text-center font-mono text-[11px] leading-[16px] text-ink-3">
                                                    {count}
                                                </span>
                                            </button>
                                        )
                                    })}

                                    <p className="mt-1 border-t border-line px-1.5 pb-0.5 pt-1.5 text-micro font-semibold text-ink-3">Sort</p>
                                    {([['action', 'Action first'], ['newest', 'Newest'], ['oldest', 'Oldest']] as const).map(([value, label]) => (
                                        <button
                                            key={value}
                                            aria-pressed={sortOrder === value}
                                            onClick={() => {
                                                setSortOrder(value)
                                                setFiltersOpen(false)
                                            }}
                                            className={`tap-24 flex w-full items-center rounded-sm px-1.5 py-1 text-left text-micro transition-colors duration-1 ease-standard ${
                                                sortOrder === value ? 'bg-sunken text-ink' : 'text-ink-3 hover:bg-sunken/60'
                                            }`}
                                        >
                                            {label}
                                        </button>
                                    ))}
                                </div>
                            )}
                        </div>
                    </div>
                </div>

                <div className="min-h-0 flex-1 overflow-y-auto">
                    {isLoadingConvos || convosError || conversations.length === 0 ? (
                        <ListState
                            status={isLoadingConvos ? 'loading' : convosError ? 'error' : 'empty'}
                            noun="threads"
                            error={convosErrorObj}
                            onRetry={() => refetchConvos()}
                            retrying={convosFetching}
                            rows={5}
                            emptyTitle="No conversations yet"
                            emptyBody="Messages from WhatsApp appear here once a contact writes in."
                        />
                    ) : visibleConversations.length === 0 ? (
                        // A filter that matches nothing says what it looked for
                        // rather than showing an empty box.
                        <p className="px-3.5 py-3 text-micro text-ink-3">
                            {kindFilter === 'all' ? 'No threads here.' : followupEmptyLine(kindFilter)}
                        </p>
                    ) : (
                        visibleConversations.map((convo) => {
                            const followup = followupReasons.get(convo.id)
                            return (
                                <div
                                    key={convo.id}
                                    className={`flex items-start gap-2 border-b border-line transition-colors duration-1 ease-standard hover:bg-sunken/70 ${
                                        selectedConvoId === convo.id ? 'bg-sunken' : ''
                                    }`}
                                >
                                    <button
                                        onClick={() => handleSelectThread(convo.id)}
                                        className="min-w-0 flex-1 px-3.5 py-2.5 text-left"
                                    >
                                        <div className="mb-0.5 flex items-baseline justify-between gap-2">
                                            {convo.contact_name ? (
                                                <span className="min-w-0 truncate">
                                                    <h3 className="truncate text-[13px] font-medium text-ink">{convo.contact_name}</h3>
                                                    <span className="truncate font-mono text-[11px] text-ink-3">{convo.customer_number}</span>
                                                </span>
                                            ) : (
                                                <span className="min-w-0 truncate">
                                                    {/* The same words as the header. A bare
                                                        number here read as a name the product
                                                        had, and the row beside it said
                                                        "Unknown number" for the same thread. */}
                                                    <h3 className="truncate text-[13px] font-medium text-ink">Unknown number</h3>
                                                    <span className="truncate font-mono text-[11px] text-ink-3">{convo.customer_number}</span>
                                                </span>
                                            )}
                                            <span className="shrink-0 text-micro font-normal text-ink-3">
                                                {convo.last_message_at
                                                    ? formatDistanceToNow(new Date(convo.last_message_at), { addSuffix: true })
                                                    : 'no messages'}
                                            </span>
                                        </div>
                                        {/* Why this thread is in the queue it is in.
                                            The reason is the queue's whole value, so it
                                            travels with the row rather than living in a
                                            separate panel. */}
                                        {/* Two lines, not one: the amount is the whole
                                            reason this line exists, and a single line cut
                                            it off at the invoice number. Clamped so a long
                                            reason cannot push the list out of rhythm. */}
                                        {followup && (
                                            <p className="line-clamp-2 text-micro text-ink-3">{followup.reason}</p>
                                        )}
                                    </button>
                                    {followup && canWrite && (
                                        <button
                                            className="shrink-0 py-2.5 pr-3.5 text-micro text-ink-3 underline disabled:opacity-50"
                                            aria-label={`Dismiss ${convo.customer_number || 'this thread'} for a week`}
                                            disabled={dismissFollowup.isPending}
                                            onClick={() => dismissFollowup.mutate(
                                                { kind: followup.kind, conversation_id: convo.id },
                                                {
                                                    onSuccess: () => toast.success('Hidden for a week, and the conversation is untouched'),
                                                    onError: () => toast.error('Could not dismiss that row.'),
                                                },
                                            )}
                                        >
                                            Dismiss
                                        </button>
                                    )}
                                </div>
                            )
                        })
                    )}
                </div>
            </div>

            {/* Right Pane: Chat Thread */}
            <div className="flex w-full flex-1 flex-col bg-panel lg:min-h-0 lg:min-w-0">
                {selectedConvoId && activeConvo ? (
                    <>
                        {/* At 640 the three controls in this row are wider than the
                            pane, so the row wraps instead of pushing the page sideways:
                            measured document scrollWidth 892 against a 640 viewport
                            before this. From lg it is one 42px row again. */}
                        <div className="z-10 flex min-h-[42px] flex-wrap items-center justify-between gap-y-1 border-b border-line bg-panel px-3.5 py-1 lg:h-[42px] lg:flex-nowrap lg:py-0">
                            <div className="flex flex-wrap items-baseline gap-2">
                                {/* Who this is, from the canonical phone rather than the
                                    spelling the thread happens to carry. A number nobody
                                    has saved is not a blank: it is a stranger, and the
                                    way to turn one into a customer belongs here. */}
                                {activeConvo.contact_name ? (
                                    <Link
                                        to={`/contacts?contact=${activeConvo.contact_id}`}
                                        className="text-[13px] font-medium text-ink underline-offset-2 hover:underline"
                                    >
                                        {activeConvo.contact_name}
                                    </Link>
                                ) : (
                                    <span className="text-[13px] font-medium text-ink-2">Unknown number</span>
                                )}
                                <h2 className="font-mono text-[11px] text-ink-3">{activeConvo.customer_number}</h2>
                                {!activeConvo.contact_id && activeConvo.customer_number ? (
                                    <Link
                                        to={`/contacts?phone=${encodeURIComponent(activeConvo.customer_number)}`}
                                        className="text-micro font-medium text-accent-ink underline-offset-2 hover:underline"
                                    >
                                        Add as contact
                                    </Link>
                                ) : null}
                                {/* What the provider last said about this number. "Not on
                                    WhatsApp" is a fact somebody can act on before they type,
                                    not a surprise after a send fails. */}
                                {whatsappState === 'not_on' ? (
                                    <StatusPill tone="risk">Not on WhatsApp</StatusPill>
                                ) : (
                                    <p className="text-micro font-normal text-ink-3">WhatsApp</p>
                                )}
                            </div>
                            <div className="flex flex-wrap items-center gap-2">
                            {threadInvoices.length > 0 && canWrite && (
                                <select
                                    aria-label="Send an invoice into this chat"
                                    title={
                                        whatsappState === 'not_on'
                                            ? 'This number is not on WhatsApp, so a message sent here will not arrive.'
                                            : undefined
                                    }
                                    value=""
                                    disabled={sendInvoice.isPending}
                                    onChange={(event) => {
                                        const chosen = threadInvoices.find(inv => inv.id === Number(event.target.value))
                                        if (!chosen) return
                                        setPendingInvoice(chosen)
                                        setInvoiceCaption(defaultCaption(chosen))
                                    }}
                                    className="tap-24 max-w-[150px] rounded border border-line bg-panel px-1.5 py-0.5 text-micro text-ink"
                                >
                                    <option value="">
                                        {sendInvoice.isPending ? 'Sending…' : 'Send invoice'}
                                    </option>
                                    {threadInvoices.map(invoice => (
                                        <option key={invoice.id} value={invoice.id}>
                                            {invoice.invoice_number}{invoice.total_amount ? ` · ${invoice.total_amount}` : ''}
                                        </option>
                                    ))}
                                </select>
                            )}
                            <div className="flex items-center gap-2">
                                <label htmlFor="thread-owner" className="text-micro text-ink-3">
                                    Owner
                                </label>
                                <select
                                    id="thread-owner"
                                    value={activeConvo.assigned_user_id ?? ''}
                                    disabled={assignConversation.isPending || !canWrite}
                                    onChange={(event) => {
                                        const raw = event.target.value
                                        assignConversation.mutate(
                                            {
                                                conversationId: activeConvo.id,
                                                userId: raw === '' ? null : Number(raw),
                                            },
                                            {
                                                onError: () => toast.error('Not reassigned, because the server refused it'),
                                            },
                                        )
                                    }}
                                    className="tap-24 rounded border border-line bg-panel px-1.5 py-0.5 text-micro text-ink"
                                >
                                    <option value="">Unassigned</option>
                                    {assignees.map(person => (
                                        <option key={person.id} value={person.id}>
                                            {person.name || person.email}
                                        </option>
                                    ))}
                                </select>
                            </div>
                            <Button
                                variant="secondary"
                                size="sm"
                                onClick={() => setTasksOpen(true)}
                                aria-label="Tasks for this thread"
                            >
                                <CheckSquare className="mr-1 size-3" aria-hidden="true" />
                                Tasks
                            </Button>
                            {canWrite ? (
                            <Button
                                onClick={() => {
                                    setSummaryError(null)
                                    summarize.mutate(selectedConvoId, {
                                        onSuccess: (data) => setThreadSummary(data.summary),
                                        onError: (error) => setSummaryError(errorMessage(error)),
                                    })
                                }}
                                disabled={summarize.isPending || messages.length === 0}
                                variant="secondary" 
                                size="sm"
                            >
                                {summarize.isPending ? "Summarising" : "Summarise"}
                            </Button>
                            ) : null}
                            </div>
                        </div>

                        <Dialog open={tasksOpen} onOpenChange={setTasksOpen}>
                            <DialogContent className="sm:max-w-[440px]">
                                <DialogHeader>
                                    <DialogTitle>Tasks for this thread</DialogTitle>
                                    <DialogDescription>
                                        {activeConvo
                                            ? `What is due on ${activeConvo.customer_number || "this thread"}.`
                                            : null}
                                    </DialogDescription>
                                </DialogHeader>
                                {selectedConvoId ? (
                                    <RecordTasks record="conversation" recordId={selectedConvoId} />
                                ) : null}
                                <DialogFooter>
                                    <Button variant="ghost" onClick={() => setTasksOpen(false)}>
                                        Close
                                    </Button>
                                </DialogFooter>
                            </DialogContent>
                        </Dialog>

                        {pendingInvoice && (
                            <div className="border-b border-line bg-sunken/40 px-3.5 py-2">
                                <label htmlFor="invoice-caption" className="text-micro text-ink-3">
                                    What the customer reads with {pendingInvoice.invoice_number}
                                </label>
                                {/* The invoice send is a second way a message leaves this
                                    thread, so it says the same thing the composer does: a
                                    number known not to be on WhatsApp will not receive this.
                                    A warning rather than a block, because the fact was
                                    learned at some past moment and this attempt is what
                                    refreshes it. */}
                                {whatsappState === 'not_on' ? (
                                    <p className="mt-1 text-micro text-risk" data-not-on-whatsapp>
                                        This number is not on WhatsApp, so check it or send by email
                                    </p>
                                ) : null}
                                <div className="mt-1 flex items-center gap-2">
                                    <input
                                        id="invoice-caption"
                                        value={invoiceCaption}
                                        onChange={(event) => setInvoiceCaption(event.target.value)}
                                        className="min-w-0 flex-1 rounded border border-line bg-panel px-2 py-1 text-body text-ink"
                                    />
                                    <Button
                                        size="sm"
                                        disabled={sendInvoice.isPending}
                                        onClick={() => {
                                            sendInvoice.mutate(
                                                { invoiceId: pendingInvoice.id, caption: invoiceCaption },
                                                {
                                                    onSuccess: () => {
                                                        toast.success('Invoice sent into the chat.')
                                                        setPendingInvoice(null)
                                                        setInvoiceCaption("")
                                                    },
                                                    onError: (error) =>
                                                        toast.error(`Not sent. ${errorMessage(error) || 'The server refused it.'}`),
                                                },
                                            )
                                        }}
                                    >
                                        {sendInvoice.isPending ? 'Sending…' : 'Send'}
                                    </Button>
                                    <Button
                                        size="sm"
                                        variant="secondary"
                                        onClick={() => {
                                            setPendingInvoice(null)
                                            setInvoiceCaption("")
                                        }}
                                    >
                                        Cancel
                                    </Button>
                                </div>
                            </div>
                        )}

                        {/* Messages Area */}
                        <div className="min-h-0 flex-1 space-y-3 overflow-y-auto p-3.5">
                            {/* Summary block: machine output, tagged */}
                            {threadSummary && (
                                <div className="mb-4 flex flex-col gap-1.5 rounded-md border border-line bg-sunken/50 p-3">
                                    <div className="flex items-center gap-1.5 text-body font-semibold text-ink">
                                        <AiTag>SUMMARY</AiTag>
                                        <span>AI summary</span>
                                    </div>
                                    <p className="max-w-2xl text-body leading-5 text-ink-2">{threadSummary}</p>
                                </div>
                            )}

                            {summaryError && (
                                <div role="alert" className="mb-4 flex flex-col gap-1 rounded-md border border-risk/30 bg-risk-quiet p-3">
                                    <p className="flex items-center gap-1.5 text-body font-semibold text-ink">
                                        <Info className="size-4 text-risk" strokeWidth={1.5} />
                                        No summary was produced
                                    </p>
                                    <p className="text-body text-ink-2">{summaryError}</p>
                                </div>
                            )}

                            {isLoadingMessages || messagesError || messages.length === 0 ? (
                                <ListState
                                    status={isLoadingMessages ? 'loading' : messagesError ? 'error' : 'empty'}
                                    noun="messages"
                                    error={messagesErrorObj}
                                    onRetry={() => refetchMessages()}
                                    retrying={messagesFetching}
                                    rows={4}
                                    emptyTitle="No messages in this thread yet"
                                    emptyBody="The first message from this contact will land here."
                                />
                            ) : (
                                <>
                                {/* The thread is read from the bottom, so older
                                    messages load upwards from here. Without this
                                    a conversation past fifty messages simply
                                    stopped, with nothing saying so. */}
                                {hasOlderMessages && (
                                    <div className="flex justify-center pb-1">
                                        <Button
                                            variant="ghost"
                                            size="sm"
                                            onClick={() => loadOlder()}
                                            disabled={isLoadingOlder}
                                            className="h-7 text-[11px] text-ink-3 hover:text-ink"
                                        >
                                            {isLoadingOlder ? 'Loading earlier messages…' : 'Load earlier messages'}
                                        </Button>
                                    </div>
                                )}
                                {messages.slice().reverse().map((msg) => {
                                    // Temporary heuristic for UI testing without true inbound/outbound flag:
                                    const isCustomer = msg.from_number === activeConvo.customer_number;
                                    
                                    return (
                                        <div
                                            key={msg.id}
                                            id={`message-${msg.id}`}
                                            className={`group flex rounded-sm transition-shadow duration-2 ${isCustomer ? 'justify-start' : 'justify-end'} ${
                                                flashMessageId === msg.id ? 'ring-2 ring-accent/40' : ''
                                            }`}
                                        >
                                            <div className={`relative max-w-[70%] rounded-md px-3 py-2 text-body leading-5 ${
                                                isCustomer 
                                                    ? 'bg-sunken text-ink' 
                                                    : 'bg-ink text-ink-inverse'
                                            }`}>
                                                {/* The file the customer sent, before the
                                                    words they sent with it: a photo with a
                                                    caption reads picture first. A file this
                                                    workspace does not have says why, in the
                                                    sentence the API sent. */}
                                                {msg.media ? <MessageMediaBlock media={msg.media} /> : null}

                                                {msg.text ? (
                                                    <p className="whitespace-pre-wrap" data-message-body>{msg.text}</p>
                                                ) : null}

                                                {/* A message the provider did not confirm is not a
                                                    delivered one. It looked exactly like a sent bubble
                                                    until somebody read the JSON, which is the defect this
                                                    whole program is about - the API said "unconfirmed"
                                                    and the screen said nothing. */}
                                                {!isCustomer && !msg.message_id && (
                                                    <div className="mt-1.5 flex flex-wrap items-center gap-2 border-t border-white/25 pt-1.5 text-micro">
                                                        <span className="text-white/90">
                                                            Not confirmed: WhatsApp did not confirm this was sent.
                                                        </span>
                                                        <button
                                                            type="button"
                                                            onClick={() => {
                                                                setMessageInput(msg.text)

                                                            }}
                                                            className="rounded-sm border border-white/40 px-1.5 py-0.5 font-medium text-white hover:bg-white/10 focus:outline-none focus-visible:ring-2 focus-visible:ring-white/60"
                                                        >
                                                            Send again
                                                        </button>
                                                    </div>
                                                )}
                                                
                                                {/* Sentiment: tint plus word, never colour alone */}
                                                {isCustomer && msg.sentiment && (
                                                    <div className="mt-1.5">
                                                        <StatusPill
                                                            tone={msg.sentiment === 'positive' ? 'positive' : msg.sentiment === 'negative' ? 'risk' : 'neutral'}
                                                            className="capitalize"
                                                        >
                                                            {msg.sentiment}
                                                        </StatusPill>
                                                    </div>
                                                )}

                                                {/* Hover action for missing sentiment */}
                                                {isCustomer && !msg.sentiment && canWrite && (
                                                    <button
                                                        onClick={() => sentimentMut.mutate({ messageId: msg.id, convoId: selectedConvoId! })}
                                                        disabled={sentimentMut.isPending}
                                                        className="absolute -right-16 top-1/2 -translate-y-1/2 rounded-sm border border-line bg-panel px-1.5 py-1 text-micro font-medium text-ink-2 opacity-0 shadow-e1 transition-opacity duration-2 ease-standard hover:text-ink focus:outline-none focus-visible:opacity-100 group-hover:opacity-100"
                                                        title="Detect sentiment"
                                                    >
                                                        Detect mood
                                                    </button>
                                                )}
                                            </div>
                                        </div>
                                    )
                                })}
                                </>
                            )}
                        </div>

                        {/* AI Suggestion Bar / Input Area */}
                        <div className="flex flex-col gap-2.5 border-t border-line bg-panel-alt p-3.5">
                            {/* Suggested replies: drafts, waiting for review */}
                            {suggestionsNote && (
                                <p role="alert" className="mb-1 flex items-start gap-1.5 text-micro text-ink-3">
                                    <Info className="mt-px size-3.5 shrink-0" strokeWidth={1.5} />
                                    <span>{suggestionsNote}</span>
                                </p>
                            )}
                            {aiSuggestions.data && aiSuggestions.data.length > 0 && (
                                <div className="mb-1 flex flex-col gap-2">
                                    <p className="flex items-center gap-1.5 text-micro font-medium text-ink-3">
                                        <AiTag>SUGGESTED</AiTag>
                                        Suggested replies
                                    </p>
                                    <div className="flex flex-wrap gap-1.5">
                                        {aiSuggestions.data.map(suggestion => (
                                            <button 
                                                key={suggestion.id}
                                                onClick={() => applySuggestion(suggestion.suggestion)}
                                                title="Put this draft in the reply box"
                                                aria-label="Use this suggested reply as a draft"
                                                className="rounded-sm border border-line bg-panel px-2.5 py-1.5 text-left text-body text-ink-2 shadow-e1 transition-colors duration-1 ease-standard hover:border-line-strong hover:text-ink"
                                            >
                                                {suggestion.suggestion}
                                            </button>
                                        ))}
                                    </div>
                                </div>
                            )}

                            {/* Why the box is closed, when it is */}
                            {whatsapp.data && !whatsapp.data.configured && (
                                <p className="flex items-start gap-1.5 text-micro text-ink-3">
                                    <Info className="mt-px size-3.5 shrink-0" strokeWidth={1.5} />
                                    <span>
                                        Replies are off, because no WhatsApp number is connected
                                    </span>
                                </p>
                            )}
                            {whatsapp.isError && (
                                <p className="flex items-start gap-1.5 text-micro text-ink-3">
                                    <Info className="mt-px size-3.5 shrink-0" strokeWidth={1.5} />
                                    <span>
                                        Replies are off, because the WhatsApp connection could not be checked
                                    </span>
                                </p>
                            )}

                            <div className="flex items-center gap-2">
                                {canWrite ? (
                                <Button 
                                    onClick={handleGenerateSuggestions}
                                    disabled={aiSuggestions.isPending || isLoadingMessages || messages.length === 0}
                                    variant="secondary" 
                                >
                                    {aiSuggestions.isPending ? (
                                        <Loader2 className="size-3.5 animate-spin text-ink-3" strokeWidth={1.5} />
                                    ) : null}
                                    <span>Suggest replies</span>
                                </Button>
                                ) : null}
                                
                                {savedReplies.length > 0 && (
                                    <select
                                        aria-label="Insert a saved reply"
                                        value=""
                                        onChange={(event) => {
                                            const chosen = savedReplies.find(reply => reply.id === Number(event.target.value))
                                            if (!chosen) return
                                            // Insert, never send: the text lands in the box and can be edited.
                                            setMessageInput(current => (current.trim() ? `${current.trim()}\n${chosen.body}` : chosen.body))
                                            inputRef.current?.focus()
                                        }}
                                        className="rounded-sm border border-line-strong bg-panel px-1.5 py-1 text-micro text-ink"
                                    >
                                        <option value="">Saved replies</option>
                                        {savedReplies.map(reply => (
                                            <option key={reply.id} value={reply.id}>{reply.title}</option>
                                        ))}
                                    </select>
                                )}

                                {savingReply ? (
                                    <div className="flex items-center gap-1">
                                        <input
                                            value={replyTitle}
                                            onChange={(event) => setReplyTitle(event.target.value)}
                                            placeholder="Name this reply"
                                            aria-label="Name this saved reply"
                                            className="h-8 w-36 rounded-sm border border-line-strong bg-panel px-2 text-micro text-ink"
                                        />
                                        <Button
                                            size="sm"
                                            disabled={!replyTitle.trim() || !messageInput.trim() || saveReply.isPending}
                                            onClick={() => {
                                                saveReply.mutate(
                                                    { title: replyTitle.trim(), body: messageInput.trim() },
                                                    {
                                                        onSuccess: () => {
                                                            toast.success('Saved, and it is in the picker now')
                                                            setSavingReply(false)
                                                            setReplyTitle("")
                                                        },
                                                        onError: (error) => toast.error(`Not saved. ${errorMessage(error) || 'The server refused it.'}`),
                                                    },
                                                )
                                            }}
                                        >
                                            Save
                                        </Button>
                                        <Button size="sm" variant="secondary" onClick={() => { setSavingReply(false); setReplyTitle("") }}>
                                            Cancel
                                        </Button>
                                    </div>
                                ) : (
                                    canWrite &&
                                    messageInput.trim() && (
                                        <Button size="sm" variant="secondary" onClick={() => setSavingReply(true)}>
                                            Save as reply
                                        </Button>
                                    )
                                )}
                                {/* A template is the only thing WhatsApp delivers outside
                                    the 24-hour window, so the control sits with the reply
                                    box rather than in a settings screen. */}
                                {canWrite ? (
                                <Button
                                    size="sm"
                                    variant="secondary"
                                    aria-label="Send a template into this chat"
                                    onClick={() => setTemplateOpen(true)}
                                    disabled={!canSend}
                                >
                                    Template
                                </Button>
                                ) : null}

                                <div className="relative flex-1">
                                    <input 
                                        ref={inputRef}
                                        type="text" 
                                        value={messageInput}
                                        onChange={(e) => setMessageInput(e.target.value)}
                                        onKeyDown={handleKeyDown}
                                        disabled={!canSend || sendMessage.isPending || !canWrite}
                                        placeholder={
                                            !canWrite
                                                ? 'An admin or member can reply in this thread'
                                                : whatsappState === 'not_on'
                                                  ? 'This number is not on WhatsApp'
                                                  : canSend ? "Type a message" : "Replies are off for this workspace"
                                        }
                                        aria-label="Reply to this contact"
                                        className="h-8 w-full rounded-sm border border-line-strong bg-panel px-2.5 pr-10 text-body text-ink placeholder:text-ink-3 focus-visible:border-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed disabled:bg-sunken disabled:text-ink-3"
                                    />
                                    {canWrite ? (
                                    <Button 
                                        size="icon" 
                                        aria-label="Send message"
                                        onClick={handleSendMessage}
                                        disabled={!messageInput.trim() || !canSend || sendMessage.isPending}
                                        title={canSend ? "Send on WhatsApp" : "This workspace has no WhatsApp number connected"}
                                        className="absolute right-0.5 top-1/2 size-7 -translate-y-1/2"
                                    >
                                        {sendMessage.isPending ? (
                                            <Loader2 className="size-4 animate-spin" strokeWidth={1.5} />
                                        ) : (
                                            <SendHorizontal className="size-4" strokeWidth={1.5} />
                                        )}
                                    </Button>
                                    ) : null}
                                </div>
                            </div>
                        </div>
                    </>
                ) : (
                    <EmptyState
                        className="flex-1 justify-center"
                        title="Pick a conversation"
                        body="Threads from WhatsApp and email sit on the left. Choose one to read it, summarise it, or draft a reply."
                    />
                )}
            </div>
        {conversations.find((c) => c.id === selectedConvoId)?.customer_number ? (
                    <SendTemplateDialog
                        to={String(conversations.find((c) => c.id === selectedConvoId)?.customer_number)}
                        open={templateOpen}
                        onOpenChange={setTemplateOpen}
                    />
                ) : null}
            </div>
    )
}
