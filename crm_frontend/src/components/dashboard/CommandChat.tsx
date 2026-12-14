import { useState, useRef, useEffect } from 'react';
import { useMutation } from '@tanstack/react-query';
import api from '@/lib/api';
import { errorMessage } from '@/lib/pagination';
import { isUnauthorized } from '@/lib/failure';
import { useModuleEnabled } from '@/hooks/useModules';

import { Link } from 'react-router-dom';
import { ScrollArea } from '@/components/ui/scroll-area';
import { Input } from '@/components/ui/input';
import { Button } from '@/components/ui/button';
import { AiTag } from '@/components/ui/ai-tag';
import { SendHorizontal } from 'lucide-react';

/*
  Assistant panel, per DESIGN.md section 8.
  Answers are text, not bubbles: a micro speaker label above each turn.
  Nothing here auto-sends anything to a customer, and the failure copy names
  what did not happen.

  What it is now: POST /ai/ask runs one of ten read-only functions over this
  workspace's records and answers from the rows it got back. The rows are shown
  under the answer, with the function that produced them, because a number a
  person cannot trace is a number they have to take on trust.

  The panel says which of the four things happened, in words that match the
  code: answered, nothing matched, no function fitted, or the call failed.

  It keeps a thread. The server mints a conversation id, hands it back with the
  first answer, and the panel sends it with the next question, so "and last
  month?" or "which of those is biggest?" has something to refer to. The id is
  all the panel holds: the turns behind it are read on the server, and what
  carried into an answer is shown under it, because a context a person cannot
  see is a context they cannot correct.
*/

/** One answer, as the backend reports it. */
interface AskAnswer {
    text: string;
    // 'truncated' and 'partial' are answers that did not finish: the sentence was
    // cut by the token cap, or the assistant ran out of lookups partway. The rows
    // are still shown, and the panel says which of the two happened instead of
    // printing a severed sentence as if it were complete.
    status: 'answered' | 'empty' | 'no_match' | 'bad_arguments' | 'error' | 'unavailable' | 'unverified' | 'truncated' | 'partial';
    function?: string | null;
    columns: string[];
    rows: string[][];
    row_count: number;
    truncated: boolean;
    note?: string | null;
    /** The thread this answer belongs to. Sent with the next question. */
    conversation_id?: string | null;
    /** What earlier turns left in play, in words, for the reader to check. */
    carried?: string[];
    /** What this question ruled out, so it is visibly not being reused. */
    dropped?: string[];
    /** What ran, in words a person uses: "your deals", "Priya's activity". */
    label?: string | null;
    /** Every function behind an advisory answer, in the same words. */
    tools?: string[];
    /** The context as a sentence about the customer. */
    context_note?: string | null;
    /** One per row: the page that opens that record, where the app has one. */
    links?: (string | null)[];
}

interface ChatMessage {
    id: string;
    role: 'user' | 'assistant';
    content: string;
    answer?: AskAnswer;
}

/** How many rows fit under an answer before the rest is a link, not a table. */
const ROWS_SHOWN = 4;

function AnswerRows({ answer }: { answer: AskAnswer }) {
    if (!answer.columns.length || !answer.rows.length) return null;
    const shown = answer.rows.slice(0, ROWS_SHOWN);
    const hidden = answer.rows.length - shown.length;

    return (
        <div className="mt-2 min-w-0 rounded-md border border-line">
            <div className="min-w-0 overflow-x-auto">
                <table className="w-full border-collapse text-micro">
                    <thead>
                        <tr className="border-b border-line text-left text-ink-3">
                            {answer.columns.map((column) => (
                                <th scope="col" key={column} className="whitespace-nowrap px-2 py-1.5 font-medium">
                                    {column}
                                </th>
                            ))}
                        </tr>
                    </thead>
                    <tbody>
                        {shown.map((row, index) => {
                            // A row that names a record opens it. The link comes from
                            // the server, which only builds one where the app has a
                            // page and the reader can already reach it.
                            const href = answer.links?.[index] ?? null;
                            return (
                                <tr key={index} className={index ? 'border-t border-line' : undefined}>
                                    {row.map((cell, cellIndex) => (
                                        <td key={cellIndex} className="px-2 py-1.5 align-top text-ink-2">
                                            {cellIndex === 0 && href ? (
                                                <Link to={href} className="text-accent underline-offset-4 hover:underline">
                                                    {cell}
                                                </Link>
                                            ) : (
                                                cell
                                            )}
                                        </td>
                                    ))}
                                </tr>
                            );
                        })}
                    </tbody>
                </table>
            </div>
            {(hidden > 0 || answer.truncated) && (
                <p className="border-t border-line px-2 py-1.5 text-micro text-ink-3">
                    {hidden > 0 ? `${hidden} more row${hidden === 1 ? '' : 's'} not shown. ` : ''}
                    {answer.truncated ? 'The list was capped, so this is not all of it.' : ''}
                </p>
            )}
        </div>
    );
}

function AnswerFooter({ answer }: { answer: AskAnswer }) {
    // Every function that produced a row, not just the one whose rows are shown:
    // an answer that advises from three lookups says so.
    const sources = answer.tools?.length ? answer.tools : answer.label ? [answer.label] : [];
    // The rows are shown for a cut or partial answer too, so naming where they
    // came from is right there as well.
    const showsRows = ['answered', 'truncated', 'partial'].includes(answer.status);
    if (!showsRows || !sources.length) return null;
    return (
        <p className="mt-1.5 text-micro text-ink-3">
            From <span className="font-medium text-ink-2">{sources.join(' and ')}</span> ·{' '}
            {answer.row_count} {answer.row_count === 1 ? 'entry' : 'entries'}
        </p>
    );
}

/** What the answer inherited from earlier in the conversation, and what it did not. */
function ContextLine({ answer }: { answer: AskAnswer }) {
    // The server writes this as a sentence about the customer. The panel does
    // not assemble it from keys: "contact_id 2" is our word, not the reader's.
    if (!answer.context_note) return null;
    return <p className="mt-1 text-micro text-ink-3">{answer.context_note}</p>;
}

interface CommandChatProps {
    /** Told when the panel goes from a greeting to a conversation, and back. */
    onExpandedChange?: (expanded: boolean) => void;
    /** The record the question is being asked from, if any. */
    context?: { type: 'contact' | 'lead' | 'deal'; id: number } | null;
    /**
     * In a narrow panel there is no room for three header items. The header
     * then carries the name, the tag and one control, and nothing else.
     */
    compact?: boolean;
}

/*
  What the assistant says it can answer is the workspace's own module list.

  A greeting that offers "deals and the pipeline" in a shop that has neither is
  the same lie as a nav row that 404s, and it is worse here: the placeholder and
  the greeting are the only things telling a person what to ask.
*/
function capabilities(deals: boolean, leads: boolean, finance: boolean, inbox: boolean): string[] {
    return [
        'contacts',
        ...(deals ? ['deals', 'the pipeline', 'revenue'] : []),
        ...(leads ? ['leads'] : []),
        ...(finance ? ['invoices', 'what is owed'] : []),
        ...(inbox ? ['captured messages'] : []),
        "one customer's history",
    ];
}

function greetingText(deals: boolean, leads: boolean, finance: boolean, inbox: boolean): string {
    return `Hello. I answer questions about your records: ${capabilities(deals, leads, finance, inbox).join(', ')}. Ask a follow-up and I keep the thread. I read only, so I cannot change anything or send anything.`;
}

function placeholderFor(deals: boolean, leads: boolean, finance: boolean, inbox: boolean): string {
    // The first two things this workspace actually has, then the customer every
    // workspace has.
    const named = capabilities(deals, leads, finance, inbox)
        .filter((c) => c !== "one customer's history")
        .slice(0, 2);
    return `Ask about ${named.join(', ')} or a customer`;
}

function greetingMessage(text: string): ChatMessage {
    return { id: 'init-msg', role: 'assistant', content: text };
}

export function CommandChat({ onExpandedChange, context = null, compact = false }: CommandChatProps) {
    const dealsOn = useModuleEnabled('deals');
    const leadsOn = useModuleEnabled('leads');
    const financeOn = useModuleEnabled('finance');
    const inboxOn = useModuleEnabled('inbox');
    const greeting = greetingText(dealsOn, leadsOn, financeOn, inboxOn);
    const placeholder = placeholderFor(dealsOn, leadsOn, financeOn, inboxOn);
    const [messages, setMessages] = useState<ChatMessage[]>([greetingMessage(greeting)]);
    // The thread the server handed back, or null before the first answer.
    const [conversationId, setConversationId] = useState<string | null>(null);
    const [inputVal, setInputVal] = useState('');
    const scrollRef = useRef<HTMLDivElement>(null);

    // One greeting line is not a conversation. Until the user sends something,
    // the panel stays a compact bar so the activity feed can use the height.
    const [hasSent, setHasSent] = useState(false);
    const expanded = hasSent || messages.length > 1;
    useEffect(() => {
        onExpandedChange?.(expanded);
    }, [expanded, onExpandedChange]);

    // Auto-scroll effect
    useEffect(() => {
        if (scrollRef.current) {
            scrollRef.current.scrollIntoView({ behavior: 'smooth' });
        }
    }, [messages]);

    const sendMessageMutation = useMutation({
        mutationFn: async (messageText: string) => {
            // A model answer takes longer than a page load; give it room, but
            // not forever.
            const body: Record<string, unknown> = { question: messageText };
            if (conversationId) body.conversation_id = conversationId;
            if (context) body.context = context;
            const response = await api.post('/ai/ask', body, { timeout: 45000 });
            return response.data as AskAnswer;
        },
        onMutate: async (messageText) => {
            // Optimistically add user message
            const userMsg: ChatMessage = {
                id: Date.now().toString(),
                role: 'user',
                content: messageText
            };
            setMessages((prev) => [...prev, userMsg]);
            setHasSent(true);
            setInputVal('');
        },
        onSuccess: (data) => {
            if (data.conversation_id) setConversationId(data.conversation_id);
            // Append assistant response, with the rows it came from.
            const aiMsg: ChatMessage = {
                id: (Date.now() + 1).toString(),
                role: 'assistant',
                content: data.text || 'The assistant returned an empty answer.',
                answer: data
            };
            setMessages((prev) => [...prev, aiMsg]);
        },
        // Inline only. This panel is where the request lived, so the failure
        // belongs here, in the conversation, where it stays until the next try.
        // A toast repeating it was a second copy of the same fact.
        onError: (error) => {
            if (isUnauthorized(error)) return;
            const errorMsg: ChatMessage = {
                id: (Date.now() + 1).toString(),
                role: 'assistant',
                content: `Nothing came back from the assistant, so no answer was produced. ${errorMessage(error)}`,
            };
            setMessages((prev) => [...prev, errorMsg]);
        }
    });

    // A new thread: the server has nothing to carry, so a question that names
    // nothing cannot inherit the last customer by accident.
    const startNewConversation = () => {
        setConversationId(null);
        setMessages([greetingMessage(greeting)]);
        setHasSent(false);
    };

    const handleSend = (e: React.FormEvent) => {
        e.preventDefault();
        if (!inputVal.trim() || sendMessageMutation.isPending) return;
        sendMessageMutation.mutate(inputVal.trim());
    };

    if (!expanded) {
        return (
            <div className="mx-auto w-full shrink-0 rounded-md border border-line bg-panel shadow-e1">
                <div className="flex items-center gap-2 px-3.5 pt-2.5">
                    <h3 className="text-body font-semibold text-ink">Northstar AI</h3>
                    <AiTag />
                    <span className="ml-auto text-micro font-normal text-ink-3">
                        Reads your records · read only
                    </span>
                </div>
                <div className="px-3.5 pb-2.5 pt-1">
                    <p className="text-micro text-ink-3">
                        Answers come from your records, and every answer shows the rows behind it.
                        It cannot change anything or send anything.
                    </p>
                    <form onSubmit={handleSend} className="mt-2 flex items-center gap-2">
                        <Input
                            value={inputVal}
                            onChange={(e) => setInputVal(e.target.value)}
                            placeholder={placeholder}
                            disabled={sendMessageMutation.isPending}
                            className="h-8 flex-1"
                        />
                        <Button
                            type="submit"
                            size="icon"
                            aria-label="Send"
                            disabled={!inputVal.trim() || sendMessageMutation.isPending}
                            className="size-8"
                        >
                            <SendHorizontal className="size-4" strokeWidth={1.5} />
                        </Button>
                    </form>
                </div>
            </div>
        );
    }

    return (
        <div className="mx-auto flex h-full min-h-0 w-full min-w-0 flex-col overflow-hidden rounded-md border border-line bg-panel shadow-e1">
            {/* Header: the model's plain name, its tag, and what it can read */}
            <div className="flex h-[42px] min-w-0 shrink-0 items-center gap-2 border-b border-line py-0 pl-3.5 pr-12">
                <h3 className="shrink-0 whitespace-nowrap text-body font-semibold text-ink">Northstar AI</h3>
                <AiTag />
                {!compact && (
                    <span className="ml-auto truncate text-micro font-normal text-ink-3">
                        Reads your records · read only
                    </span>
                )}
                {conversationId && (
                    <Button
                        type="button"
                        variant="ghost"
                        size="xs"
                        onClick={startNewConversation}
                        disabled={sendMessageMutation.isPending}
                    >
                        {compact ? 'New' : 'New conversation'}
                    </Button>
                )}
            </div>

            {/* Answers */}
            <ScrollArea className="min-h-0 flex-1">
                <div className="flex flex-col gap-3.5 px-3.5 py-3.5">
                    {messages.map((msg) => (
                        <div key={msg.id} className="flex flex-col gap-0.5">
                            <span className="text-micro font-medium text-ink-3">
                                {msg.role === 'user' ? 'You' : 'Northstar AI'}
                            </span>
                            <p className={`text-body leading-5 whitespace-pre-wrap ${msg.role === 'user' ? 'text-ink-2' : 'text-ink'}`}>
                                {msg.content}
                            </p>
                            {msg.answer && <AnswerRows answer={msg.answer} />}
                            {msg.answer && <AnswerFooter answer={msg.answer} />}
                            {msg.answer && <ContextLine answer={msg.answer} />}
                        </div>
                    ))}

                    {sendMessageMutation.isPending && (
                        <div className="flex flex-col gap-0.5">
                            <span className="text-micro font-medium text-ink-3">Northstar AI</span>
                            <span className="flex items-center gap-1.5 text-body text-ink-3">
                                Thinking
                                <span aria-hidden className="inline-flex gap-0.5">
                                    <span className="size-1 animate-pulse rounded-full bg-ink-4" />
                                    <span className="size-1 animate-pulse rounded-full bg-ink-4 [animation-delay:200ms]" />
                                    <span className="size-1 animate-pulse rounded-full bg-ink-4 [animation-delay:400ms]" />
                                </span>
                            </span>
                        </div>
                    )}

                    <div ref={scrollRef} />
                </div>
            </ScrollArea>

            {/* Composer */}
            <div className="shrink-0 border-t border-line px-3.5 py-2.5">
                <form onSubmit={handleSend} className="flex items-center gap-2">
                    <Input
                        value={inputVal}
                        onChange={(e) => setInputVal(e.target.value)}
                        placeholder={placeholder}
                        disabled={sendMessageMutation.isPending}
                        className="h-8 flex-1"
                    />
                    <Button
                        type="submit"
                        size="icon"
                        aria-label="Send"
                        disabled={!inputVal.trim() || sendMessageMutation.isPending}
                        className="size-8"
                    >
                        <SendHorizontal className="size-4" strokeWidth={1.5} />
                    </Button>
                </form>
            </div>
        </div>
    );
}
