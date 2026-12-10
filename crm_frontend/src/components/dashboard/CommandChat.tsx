import { useState, useRef, useEffect } from 'react';
import { useMutation } from '@tanstack/react-query';
import api from '@/lib/api';
import { errorMessage } from '@/lib/pagination';
import { isUnauthorized } from '@/lib/failure';

import { ScrollArea } from '@/components/ui/scroll-area';
import { Input } from '@/components/ui/input';
import { Button } from '@/components/ui/button';
import { AiTag } from '@/components/ui/ai-tag';
import { SendHorizontal } from 'lucide-react';

interface ChatMessage {
    id: string;
    role: 'user' | 'assistant';
    content: string;
}

/*
  Assistant panel, per DESIGN.md section 8.
  Answers are text, not bubbles: a micro speaker label above each turn.
  Nothing here auto-sends anything to a customer, and the failure copy names
  what did not happen.

  The copy says what this is: POST /generate is a plain model call with no
  retrieval behind it. It cannot query the CRM, summarise leads from records, or
  draft from them, so the panel must not claim it can. Honest now, capable later.
*/
interface CommandChatProps {
    /** Told when the panel goes from a greeting to a conversation, and back. */
    onExpandedChange?: (expanded: boolean) => void;
}

export function CommandChat({ onExpandedChange }: CommandChatProps) {
    const [messages, setMessages] = useState<ChatMessage[]>([
        {
            id: 'init-msg',
            role: 'assistant',
            content:
                "Hello. I am the Northstar AI, and I want to be straight about what I am: a general assistant, not a CRM one. I cannot read your contacts, deals or revenue, and I cannot send anything. Ask me something else and I will answer from what I know.",
        }
    ]);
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
            const response = await api.post('/generate', { prompt: messageText }, { timeout: 45000 });
            return response.data;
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
            // Append assistant response
            const aiMsg: ChatMessage = {
                id: (Date.now() + 1).toString(),
                role: 'assistant',
                content: data.text || "I processed your request, but received an empty response."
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
                        General model · no CRM access
                    </span>
                </div>
                <div className="px-3.5 pb-2.5 pt-1">
                    <p className="text-micro text-ink-3">
                        Answers come from a general model, not from your records. It cannot read your CRM or
                        send anything yet.
                    </p>
                    <form onSubmit={handleSend} className="mt-2 flex items-center gap-2">
                        <Input
                            value={inputVal}
                            onChange={(e) => setInputVal(e.target.value)}
                            placeholder="Ask anything. It has no CRM access yet"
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
        <div className="mx-auto flex h-full min-h-0 w-full flex-col overflow-hidden rounded-md border border-line bg-panel shadow-e1">
            {/* Header: the model's plain name, its tag, and what it can read */}
            <div className="flex h-[42px] shrink-0 items-center gap-2 border-b border-line px-3.5">
                <h3 className="text-body font-semibold text-ink">Northstar AI</h3>
                <AiTag />
                <span className="ml-auto text-micro font-normal text-ink-3">
                    General model · no CRM access
                </span>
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
                        placeholder="Ask anything. It has no CRM access yet"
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
