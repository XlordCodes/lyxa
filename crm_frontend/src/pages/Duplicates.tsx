import { useState } from 'react';
import { toast } from 'sonner';

import {
    DuplicatePair,
    useDuplicateCompanies,
    useDuplicateContacts,
    useMergeRecords,
} from '@/hooks/useDuplicates';
import { errorMessage } from '@/lib/pagination';
import { useCanWrite } from '@/hooks/useCanWrite';
import { ListState } from '@/components/ui/list-state';
import { Button } from '@/components/ui/button';
import { Card, CardContent } from '@/components/ui/card';
import {
    Dialog,
    DialogContent,
    DialogDescription,
    DialogFooter,
    DialogHeader,
    DialogTitle,
} from '@/components/ui/dialog';

/**
 * Records that may be the same person or the same firm, and the merge.
 *
 * The list exists because a merge the product never offered is a duplicate the
 * business lives with: importing the same list twice is the ordinary way two of
 * everyone gets in, and the only other place the product noticed was the door.
 *
 * Each pair says why it is on the list. A pair with no reason is a pair somebody
 * has to check by hand, which is the work this page is supposed to remove. Each
 * reason arrives as a finished sentence from the API, so the page joins them with
 * a space and prints them as they come: the wording and its punctuation belong
 * with the rule that found the pair, not with the screen that happens to show it.
 *
 * The merge asks first. Two identical buttons sit side by side, the merge has no
 * undo, and the records differ by a phone number's formatting, so a misclick is
 * one of the likeliest mistakes on this screen and the one with the worst result:
 * the pair that was meant to survive becomes the pointer. The dialog names both
 * records and says which one stops being live, so the click that folds a record
 * is a click somebody made on purpose.
 */
export default function Duplicates() {
    const [tab, setTab] = useState<'contacts' | 'companies'>('contacts');
    const contacts = useDuplicateContacts();
    const companies = useDuplicateCompanies();
    const query = tab === 'contacts' ? contacts : companies;
    const merge = useMergeRecords(tab);
    const canWrite = useCanWrite();
    const [asked, setAsked] = useState<{ keep: DuplicatePair['keep']; other: DuplicatePair['keep'] } | null>(
        null,
    );

    const pairs = (query.data ?? []) as DuplicatePair[];
    const status = query.isLoading
        ? 'loading'
        : query.isError
          ? 'error'
          : pairs.length === 0
            ? 'empty'
            : 'ready';

    const onMerge = (keep: DuplicatePair['keep'], other: DuplicatePair['keep']) => {
        setAsked({ keep, other });
    };

    const onConfirm = () => {
        if (!asked) return;
        merge.mutate(
            { keepId: asked.keep.id, mergeId: asked.other.id },
            {
                onSuccess: (result) => {
                    setAsked(null);
                    const moved = Object.entries(result.moved ?? {});
                    const what = moved.length
                        ? moved.map(([table, count]) => `${count} ${table.replace('_', ' ')}`).join(', ')
                        : 'nothing else';
                    toast.success(`Merged, and moved ${what}`);
                },
                onError: (error) => {
                    setAsked(null);
                    toast.error(errorMessage(error) || 'The records were not merged');
                },
            },
        );
    };

    return (
        <div className="px-8 pt-8 animate-in fade-in duration-500">
            <h1 className="mb-2 text-2xl font-bold tracking-tight text-ink">Possible duplicates</h1>
            <p className="mb-6 text-[13px] font-medium text-ink-3">
                {canWrite
                    ? 'Pick the one to keep and the other is folded into it'
                    : 'An admin or member picks the one to keep, and the other is folded into it'}
            </p>

            <div className="mb-6 flex items-center gap-1 rounded-md border border-line bg-panel p-0.5 w-fit">
                {(['contacts', 'companies'] as const).map((kind) => (
                    <button
                        key={kind}
                        type="button"
                        aria-pressed={tab === kind}
                        onClick={() => setTab(kind)}
                        className={`tap-24 rounded-sm px-3 py-1 text-micro font-medium capitalize transition-colors ${
                            tab === kind ? 'bg-sunken text-ink' : 'text-ink-3 hover:text-ink'
                        }`}
                    >
                        {kind}
                    </button>
                ))}
            </div>

            {status !== 'ready' ? (
                <ListState
                    status={status}
                    noun={tab}
                    error={query.error}
                    onRetry={() => query.refetch()}
                    retrying={query.isFetching}
                    emptyTitle="No duplicates found"
                    emptyBody="Nothing in this workspace looks like the same record twice."
                />
            ) : (
                <ul className="flex flex-col gap-3">
                    {pairs.map((pair) => (
                        <li key={`${pair.keep.id}-${pair.other.id}`}>
                            <Card className="border-line bg-panel py-0 shadow-e1">
                                <CardContent className="flex flex-col gap-3 p-4">
                                    <p className="text-micro font-medium text-ink-2">
                                        {pair.reasons.join(' ')}
                                    </p>
                                    <div className="grid gap-3 sm:grid-cols-2">
                                        <Side
                                            record={pair.keep}
                                            other={pair.other}
                                            onKeep={() => onMerge(pair.keep, pair.other)}
                                            pending={merge.isPending}
                                            canWrite={canWrite}
                                        />
                                        <Side
                                            record={pair.other}
                                            other={pair.keep}
                                            onKeep={() => onMerge(pair.other, pair.keep)}
                                            pending={merge.isPending}
                                            canWrite={canWrite}
                                        />
                                    </div>
                                </CardContent>
                            </Card>
                        </li>
                    ))}
                </ul>
            )}

            <Dialog open={asked !== null} onOpenChange={(open) => (open ? null : setAsked(null))}>
                <DialogContent className="max-w-md">
                    <DialogHeader>
                        <DialogTitle>
                            {asked ? `Fold ${asked.other.name} into ${asked.keep.name}?` : 'Fold one record into the other?'}
                        </DialogTitle>
                        <DialogDescription>
                            {asked
                                ? `Everything that points at ${asked.other.name} moves onto ${asked.keep.name}.`
                                : ''}
                        </DialogDescription>
                        <DialogDescription>
                            {asked
                                ? `${asked.other.name} stops being a live record, and the merge cannot be undone from here.`
                                : ''}
                        </DialogDescription>
                    </DialogHeader>
                    <DialogFooter>
                        <Button variant="outline" onClick={() => setAsked(null)}>
                            Keep both for now
                        </Button>
                        <Button onClick={onConfirm} disabled={merge.isPending}>
                            {asked ? `Merge into ${asked.keep.name}` : 'Merge'}
                        </Button>
                    </DialogFooter>
                </DialogContent>
            </Dialog>
        </div>
    );
}

function Side({
    record,
    other,
    onKeep,
    pending,
    canWrite,
}: {
    record: DuplicatePair['keep'];
    other: DuplicatePair['keep'];
    onKeep: () => void;
    pending: boolean;
    canWrite: boolean;
}) {
    return (
        <div className="rounded-md border border-line bg-canvas p-3">
            <p className="text-body font-medium text-ink">{record.name}</p>
            <p className="mt-0.5 text-micro text-ink-3">
                {[record.phone, record.email, record.domain].filter(Boolean).join(' · ') || 'No number or address'}
            </p>
            {canWrite ? (
                <Button
                    size="sm"
                    variant="outline"
                    className="mt-2 h-7"
                    disabled={pending}
                    onClick={onKeep}
                    aria-label={`Keep ${record.name} and merge ${other.name} into it`}
                >
                    Keep this one
                </Button>
            ) : null}
        </div>
    );
}
