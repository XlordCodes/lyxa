import { useState } from "react"
import { useConversations } from "@/hooks/useConversations"
import { useMessages } from "@/hooks/useMessages"
import { useAISuggestions } from "@/hooks/useAISuggestions"
import { useAiSummary } from "@/hooks/useAiSummary"
import { useSentiment } from "@/hooks/useSentiment"
import { formatDistanceToNow } from "date-fns"
import { Button } from "@/components/ui/button"
import { Loader2, SendHorizontal } from "lucide-react"
import { AiTag } from "@/components/ui/ai-tag"
import { StatusPill } from "@/components/ui/status-pill"
import { EmptyState } from "@/components/ui/empty-state"
import { ListState } from "@/components/ui/list-state"
import { toast } from "sonner"

export function InboxPage() {
    const {
        data: conversations = [],
        isLoading: isLoadingConvos,
        isError: convosError,
        error: convosErrorObj,
        isFetching: convosFetching,
        refetch: refetchConvos,
    } = useConversations()
    const [selectedConvoId, setSelectedConvoId] = useState<number | null>(null)
    
    // Auto-select latest if None selected and loaded
    if (!selectedConvoId && conversations.length > 0) {
        setSelectedConvoId(conversations[0].id)
    }

    const {
        data: messages = [],
        isLoading: isLoadingMessages,
        isError: messagesError,
        error: messagesErrorObj,
        isFetching: messagesFetching,
        refetch: refetchMessages,
    } = useMessages(selectedConvoId)
    const aiSuggestions = useAISuggestions()
    const summarize = useAiSummary()
    const sentimentMut = useSentiment()
    
    // Message input state
    const [messageInput, setMessageInput] = useState("")

    const handleSendMessage = () => {
        if (!messageInput.trim() || !selectedConvoId) return
        toast.info("Message sent (API endpoint pending)")
        setMessageInput("")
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

    // Reset UI state when switching chats
    const handleSelectThread = (id: number) => {
        setSelectedConvoId(id)
        aiSuggestions.reset()
        setThreadSummary(null)
    }

    const handleGenerateSuggestions = () => {
        if (!selectedConvoId) return
        aiSuggestions.mutate(selectedConvoId)
    }

    const activeConvo = conversations.find(c => c.id === selectedConvoId)

    return (
        <div className="flex h-full w-full overflow-hidden bg-panel">
            {/* Left pane: conversation list */}
            <div className="flex w-[300px] flex-col border-r border-line bg-panel-alt">
                <div className="flex h-[42px] items-center border-b border-line px-3.5">
                    <h2 className="text-body font-semibold text-ink">Active threads</h2>
                </div>
                
                <div className="flex-1 overflow-y-auto">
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
                    ) : (
                        conversations.map((convo) => (
                            <button
                                key={convo.id}
                                onClick={() => handleSelectThread(convo.id)}
                                className={`w-full border-b border-line px-3.5 py-2.5 text-left transition-colors duration-1 ease-standard hover:bg-sunken/70 ${
                                    selectedConvoId === convo.id ? 'bg-sunken' : ''
                                }`}
                            >
                                <div className="mb-0.5 flex items-baseline justify-between gap-2">
                                    <h3 className="truncate font-mono text-[12px] text-ink">{convo.customer_number}</h3>
                                    <span className="shrink-0 text-micro font-normal text-ink-3">
                                        {formatDistanceToNow(new Date(convo.last_message_at), { addSuffix: true })}
                                    </span>
                                </div>
                            </button>
                        ))
                    )}
                </div>
            </div>

            {/* Right Pane: Chat Thread */}
            <div className="flex flex-1 flex-col bg-panel">
                {selectedConvoId && activeConvo ? (
                    <>
                        <div className="z-10 flex h-[42px] items-center justify-between border-b border-line bg-panel px-3.5">
                            <div className="flex items-baseline gap-2">
                                <h2 className="font-mono text-[12px] text-ink">{activeConvo.customer_number}</h2>
                                <p className="text-micro font-normal text-ink-3">WhatsApp</p>
                            </div>
                            <Button 
                                onClick={() => summarize.mutate(selectedConvoId, { onSuccess: (data) => setThreadSummary(data.summary)})} 
                                disabled={summarize.isPending || messages.length === 0}
                                variant="secondary" 
                                size="sm"
                            >
                                {summarize.isPending ? "Summarising" : "Summarise"}
                            </Button>
                        </div>

                        {/* Messages Area */}
                        <div className="flex-1 space-y-3 overflow-y-auto p-3.5">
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
                                messages.slice().reverse().map((msg) => {
                                    // Temporary heuristic for UI testing without true inbound/outbound flag:
                                    const isCustomer = msg.from_number === activeConvo.customer_number;
                                    
                                    return (
                                        <div key={msg.id} className={`group flex ${isCustomer ? 'justify-start' : 'justify-end'}`}>
                                            <div className={`relative max-w-[70%] rounded-md px-3 py-2 text-body leading-5 ${
                                                isCustomer 
                                                    ? 'bg-sunken text-ink' 
                                                    : 'bg-ink text-ink-inverse'
                                            }`}>
                                                <p className="whitespace-pre-wrap">{msg.text}</p>
                                                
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
                                                {isCustomer && !msg.sentiment && (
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
                                })
                            )}
                        </div>

                        {/* AI Suggestion Bar / Input Area */}
                        <div className="flex flex-col gap-2.5 border-t border-line bg-panel-alt p-3.5">
                            {/* Suggested replies: drafts, waiting for review */}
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
                                                className="rounded-sm border border-line bg-panel px-2.5 py-1.5 text-left text-body text-ink-2 shadow-e1 transition-colors duration-1 ease-standard hover:border-line-strong hover:text-ink"
                                            >
                                                {suggestion.suggestion}
                                            </button>
                                        ))}
                                    </div>
                                </div>
                            )}

                            <div className="flex items-center gap-2">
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
                                
                                <div className="relative flex-1">
                                    <input 
                                        type="text" 
                                        value={messageInput}
                                        onChange={(e) => setMessageInput(e.target.value)}
                                        onKeyDown={handleKeyDown}
                                        placeholder="Type a message"
                                        className="h-8 w-full rounded-sm border border-line-strong bg-panel px-2.5 pr-10 text-body text-ink placeholder:text-ink-3 focus-visible:border-accent focus-visible:outline-none focus-visible:ring-[3px] focus-visible:ring-accent/15"
                                    />
                                    <Button 
                                        size="icon" 
                                        aria-label="Send message"
                                        onClick={handleSendMessage}
                                        disabled={!messageInput.trim()}
                                        className="absolute right-0.5 top-1/2 size-7 -translate-y-1/2"
                                    >
                                        <SendHorizontal className="size-4" strokeWidth={1.5} />
                                    </Button>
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
        </div>
    )
}
