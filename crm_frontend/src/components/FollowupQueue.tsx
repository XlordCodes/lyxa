import { useState } from 'react';
import { toast } from 'sonner';
import { FOLLOWUP_LABELS, useDismissFollowup, useFollowupQueue, type FollowupKind, type FollowupRow } from '@/hooks/useFollowupQueue';

interface Props {
    onOpenConversation: (conversationId: number) => void;
}

const ORDER: FollowupKind[] = ['needs_reply', 'owes_money', 'waiting'];

/**
 * The queue, beside the inbox rather than inside it.
 *
 * Every row is a computed statement with its reason written out, so a person can
 * disagree with the reason instead of with a score. Dismissing hides the row for
 * a week and touches nothing else: the thread, the invoice and the messages stay
 * exactly as they are.
 */
export function FollowupQueue({ onOpenConversation }: Props) {
    const { data, isLoading, isError, refetch, isFetching } = useFollowupQueue();
    const dismiss = useDismissFollowup();
    const [active, setActive] = useState<FollowupKind>('needs_reply');

    // A viewer gets no owes-money list at all, so the tabs follow whatever the
    // response carries rather than a fixed three.
    const kinds = data ? ORDER.filter(kind => kind in data.counts) : ORDER;
    const activeKind: FollowupKind = kinds.includes(active) ? active : kinds[0];
    const rows: FollowupRow[] = data?.lists?.[activeKind] ?? [];
    const total = data ? ORDER.reduce((sum, kind) => sum + (data.counts[kind] ?? 0), 0) : 0;

    return (
        <section className="border-b border-line bg-panel-alt pb-1" aria-label="Follow-up queue">
            <div className="flex h-[38px] items-center justify-between border-b border-line px-3.5">
                <h2 className="text-body font-semibold text-ink">Follow-up queue</h2>
                {/* The count is the queue's whole answer to "is there work?", so it
                    is announced when it changes rather than only redrawn: dismissing
                    a follow-up silently changes this number from 1 to 0. */}
                <span className="text-micro text-ink-3" role="status" aria-live="polite">
                    {isLoading
                        ? 'reading the inbox…'
                        : isError
                            ? 'could not be read'
                            : total === 0
                                ? 'nothing needs a person'
                                : `${total} to look at`}
                </span>
            </div>

            <div className="flex flex-wrap items-center gap-0.5 px-2 py-1.5" role="tablist">
                {kinds.map(kind => (
                    <button
                        key={kind}
                        role="tab"
                        aria-selected={activeKind === kind}
                        onClick={() => setActive(kind)}
                        className={`tap-24 flex items-center whitespace-nowrap rounded-sm px-1.5 py-1 text-micro transition-colors duration-1 ease-standard ${
                            activeKind === kind ? 'bg-sunken text-ink' : 'text-ink-3 hover:bg-sunken/60'
                        }`}
                    >
                        {FOLLOWUP_LABELS[kind]}
                        {/* The count is a badge, not a word glued to the label.
                            With only a space between them "Needs reply 0" read as
                            "Needs reply0" - a number inside the label rather than
                            a separate fact about it. */}
                        <span
                            className={`ml-1 min-w-[16px] rounded-sm px-1 text-center font-mono text-[11px] leading-[16px] ${
                                (data?.counts?.[kind] ?? 0) > 0 ? 'bg-line text-ink' : 'bg-sunken text-ink-3'
                            }`}
                        >
                            {data?.counts?.[kind] ?? 0}
                        </span>
                        {/* The unit, read out and not shown. A name built from the
                            content has to contain the visible text, so the label
                            cannot say "Needs a reply, 0 rows" when the button says
                            "Needs a reply 0". */}
                        <span className="sr-only"> rows</span>
                    </button>
                ))}
                {isError && (
                    <button
                        className="ml-auto shrink-0 whitespace-nowrap px-2 text-micro text-ink-3 underline"
                        onClick={() => refetch()}
                        disabled={isFetching}
                    >
                        Try again
                    </button>
                )}
            </div>

            {!isLoading && !isError && rows.length === 0 && (
                <p className="px-3.5 pb-2 text-micro text-ink-3">
                    {activeKind === 'needs_reply'
                        ? 'Every customer message has been answered.'
                        : activeKind === 'owes_money'
                            ? 'No invoice is past its due date.'
                            : 'Nobody is sitting on a reply from us.'}
                </p>
            )}

            {rows.length > 0 && (
                <ul className="max-h-[168px] overflow-y-auto">
                    {rows.map(row => (
                        <li key={`${row.kind}-${row.conversation_id}`} className="flex items-start gap-2 border-t border-line px-3.5 py-1.5">
                            <button className="min-w-0 flex-1 text-left" onClick={() => onOpenConversation(row.conversation_id)}>
                                <span className="block truncate text-[12px] font-medium text-ink">
                                    {row.contact_name || row.customer_number}
                                </span>
                                <span className="block text-micro text-ink-3">{row.reason}</span>
                            </button>
                            <button
                                className="shrink-0 text-micro text-ink-3 underline disabled:opacity-50"
                                aria-label={`Dismiss ${row.contact_name || row.customer_number} for a week`}
                                disabled={dismiss.isPending}
                                onClick={() => dismiss.mutate(
                                    { kind: row.kind, conversation_id: row.conversation_id },
                                    {
                                        onSuccess: () => toast.success('Hidden for a week, and the conversation is untouched'),
                                        onError: () => toast.error('Could not dismiss that row.'),
                                    },
                                )}
                            >
                                Dismiss
                            </button>
                        </li>
                    ))}
                </ul>
            )}
        </section>
    );
}
