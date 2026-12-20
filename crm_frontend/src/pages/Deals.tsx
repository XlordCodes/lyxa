import { errorMessage } from '@/lib/pagination'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { useQueryClient, useMutation } from '@tanstack/react-query';
import { DragDropContext, Droppable, Draggable, DropResult } from '@hello-pangea/dnd';
import { toast } from 'sonner';

import api from '@/lib/api';
import { DealOut, DealStage } from '@/types/crm';
import { useDeals } from '@/hooks/useDeals';
import { useWorkspaceCurrency } from '@/hooks/useWorkspaceCurrency';
import { formatMoneyFromCents } from '@/lib/money';
import { formatDate } from '@/lib/dates';
import { RecordTasks } from '@/components/tasks/RecordTasks';
import { DealNotesAndFiles } from '@/components/deals/DealNotesAndFiles';
import { ListState } from '@/components/ui/list-state';
import { Card, CardContent } from '@/components/ui/card';
import { LayoutGrid, List, Trash2, ListChecks, Paperclip } from 'lucide-react';
import { Button } from '@/components/ui/button';
import {
    Dialog,
    DialogContent,
    DialogDescription,
    DialogFooter,
    DialogHeader,
    DialogTitle,
} from '@/components/ui/dialog';
import {
    Select,
    SelectContent,
    SelectItem,
    SelectTrigger,
    SelectValue,
} from '@/components/ui/select';
import { askForPassword, passwordHeaders } from "@/lib/confirm-password";
import { ScrollableTable } from '@/components/ui/scrollable-table'
import { useContacts } from '@/hooks/useContacts';
import { useLeads } from '@/hooks/useLeads';
import { Input } from '@/components/ui/input';

const COLUMNS: { id: DealStage; label: string; rule: string }[] = [
    { id: 'new', label: 'New', rule: 'bg-data-2' },
    { id: 'qualified', label: 'Qualified', rule: 'bg-data-4' },
    { id: 'proposal', label: 'Proposal', rule: 'bg-data-1' },
    { id: 'negotiation', label: 'Negotiation', rule: 'bg-data-3' },
    { id: 'won', label: 'Won', rule: 'bg-data-2' },
    { id: 'lost', label: 'Lost', rule: 'bg-data-4' },
];

/**
 * The server's own sentence for a failed request, when it sent one.
 *
 * Every mutation on this page reports what happened: the stage a deal is in is
 * the one the server stored, so a failure that says only "something went wrong"
 * leaves the board lying about it.
 */
function apiErrorMessage(error: unknown, fallback: string): string {
    return errorMessage(error) || fallback;
}

export default function Deals() {
    const [view, setView] = useState<'board' | 'list'>('board');
    const { data, isLoading, isError, error, refetch, isFetching } = useDeals(1, 200);
    // A fresh array every render would make the effect below fire forever, so the
    // list is memoised on the response it came from.
    const deals = useMemo(() => data?.items ?? [], [data]);
    const currency = useWorkspaceCurrency();
    const queryClient = useQueryClient();
    const [localDeals, setLocalDeals] = useState<DealOut[]>(deals);
    // Deleting a deal is irreversible, so it asks first. A trash icon that
    // removes a record on one click is a mistake waiting for a mis-click.
    const [pendingDelete, setPendingDelete] = useState<DealOut | null>(null);
    // Closing a deal ends it: the value is frozen and only an audited reopen
    // undoes it. A drag into Won is a gesture, not a decision, so it asks - and
    // the question names the deal and the amount, so the answer is informed.
    const [pendingClose, setPendingClose] = useState<{ deal: DealOut; outcome: DealStage } | null>(null);
    // Why it was lost, typed once in the dialog that asks. The route refuses a
    // loss with no reason, so the confirm stays disabled until there is one.
    const [lostReason, setLostReason] = useState('');
    const [newDealOpen, setNewDealOpen] = useState(false);
    // Which deal's tasks are open. A deal has no detail screen yet, so the row
    // carries the way in rather than the row being the way in.
    const [tasksDeal, setTasksDeal] = useState<DealOut | null>(null);
    //: The deal whose notes and files dialog is open. A record a rep can fill
    //: in needs somewhere to write what was said and somewhere to keep the
    //: document it was about.
    const [notesDeal, setNotesDeal] = useState<DealOut | null>(null);
    // Six stages do not fit at this width, so the board scrolls. A stage nobody
    // can see is a stage that does not exist for the person using it, so the
    // right edge carries a fade and a way to get there.
    const boardRef = useRef<HTMLDivElement | null>(null);

    useEffect(() => {
        setLocalDeals(deals);
    }, [deals]);

    const moveStage = useMutation({
        mutationFn: async ({ id, stage }: { id: number; stage: DealStage }) => {
            const response = await api.patch(`/deals/${id}`, { stage });
            return response.data as DealOut;
        },
        onMutate: async ({ id, stage }) => {
            await queryClient.cancelQueries({ queryKey: ['deals'] });
            // Keep what the board looked like, so a refused move can put the
            // card back. Waiting for a refetch left it sitting in a column the
            // server had rejected, which is the board telling a lie.
            const previous = localDeals;
            setLocalDeals((prev) => prev.map((deal) => (deal.id === id ? { ...deal, stage } : deal)));
            return { previous };
        },
        onSuccess: (updated, { stage }) => {
            // The server's answer is the state: if it stored a different stage
            // than the one asked for, the card shows what is stored.
            if (updated?.stage && updated.stage !== stage) {
                toast.warning(`Deal ${updated.id} is in ${updated.stage}, not ${stage}`);
            }
        },
        onError: (err, _vars, context) => {
            if (context?.previous) setLocalDeals(context.previous);
            toast.error(apiErrorMessage(err, 'Could not move the deal'));
        },
        onSettled: () => {
            queryClient.invalidateQueries({ queryKey: ['deals'] });
        },
    });

    const removeDeal = useMutation({
        mutationFn: async ({ id, password }: { id: number; password: string }) => {
            await api.delete(`/deals/${id}`, { headers: passwordHeaders(password) });
            return id;
        },
        onSuccess: (id) => {
            setLocalDeals((prev) => prev.filter((deal) => deal.id !== id));
            toast.success(`Deal ${id} deleted`);
        },
        onError: (err) => {
            toast.error(apiErrorMessage(err, 'Could not delete the deal'));
        },
        onSettled: () => {
            queryClient.invalidateQueries({ queryKey: ['deals'] });
        },
    });

    const closeDeal = useMutation({
        mutationFn: async ({ id, outcome, lostReason }: { id: number; outcome: DealStage; lostReason?: string }) => {
            const response = await api.post(`/deals/${id}/close`, {
                outcome,
                ...(outcome === 'lost' ? { lost_reason: lostReason } : {}),
            });
            return response.data as DealOut;
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['deals'] });
            toast.success('Deal closed');
        },
        onError: (error: unknown) => {
            toast.error(apiErrorMessage(error, 'The deal was not closed'));
        },
    });

    const reopenDeal = useMutation({
        mutationFn: async (id: number) => {
            // No stage named: the server reads back the stage the close wrote
            // down, so a deal closed by mistake returns to the column it was in.
            const response = await api.post(`/deals/${id}/reopen`, {});
            return response.data as DealOut;
        },
        onSuccess: (updated) => {
            queryClient.invalidateQueries({ queryKey: ['deals'] });
            toast.success(`Deal ${updated.id} reopened in ${updated.stage}`);
        },
        onError: (error: unknown) => {
            toast.error(apiErrorMessage(error, 'The deal was not reopened'));
        },
    });

    const createDeal = useMutation({
        mutationFn: async (payload: Record<string, unknown>) => {
            const response = await api.post('/deals/', payload);
            return response.data as DealOut;
        },
        onSuccess: (deal) => {
            queryClient.invalidateQueries({ queryKey: ['deals'] });
            toast.success(`Deal #${deal.id} opened`);
            setNewDealOpen(false);
        },
        onError: (error: unknown) => {
            toast.error(apiErrorMessage(error, 'The deal was not opened'));
        },
    });

    const onDragEnd = useCallback((result: DropResult) => {
        const { destination, source, draggableId } = result;
        if (!destination) return;
        if (destination.droppableId === source.droppableId) return;
        const id = Number(draggableId);
        if (!Number.isFinite(id)) return;
        const stage = destination.droppableId as DealStage;
        const deal = localDeals.find((row) => row.id === id);
        if ((stage === 'won' || stage === 'lost') && deal) {
            // A closed deal cannot be closed again, and the server says so with a
            // 409. Asking first and then failing would be the board offering an
            // action it knows is refused, so it says the truth instead.
            if (deal.stage === 'won' || deal.stage === 'lost') {
                toast.error(`This deal is already ${deal.stage}. Reopen it first.`);
                return;
            }
            setPendingClose({ deal, outcome: stage });
            return;
        }
        moveStage.mutate({ id, stage });
    }, [localDeals, moveStage]);

    const byStage = useMemo(() => {
        const map: Record<string, DealOut[]> = {};
        for (const col of COLUMNS) map[col.id] = [];
        for (const deal of localDeals) {
            const stage = deal.stage ?? 'new';
            if (map[stage]) map[stage].push(deal);
        }
        return map;
    }, [localDeals]);

    // The pipeline's value comes from the server, which summed every deal the
    // list's filters match. Summing localDeals answers a different question -
    // what is on this page - and the difference is invisible until a pipeline
    // has more deals than one page: then the header quietly reports less money
    // than the business holds. The loaded rows are only a fallback for a server
    // that did not answer the total, and when that happens the line says so.
    const serverTotal = data?.totalValueCents ?? null;
    const loadedTotal = useMemo(
        () => localDeals.reduce((sum, deal) => sum + (deal.value_cents ?? 0), 0),
        [localDeals],
    );
    const total = serverTotal ?? loadedTotal;
    const matching = data?.total ?? localDeals.length;
    const partial = matching > localDeals.length;
    const counting = partial
        ? `${localDeals.length} of ${matching} deals`
        : `${matching} ${matching === 1 ? 'deal' : 'deals'}`;
    const worth = serverTotal === null ? ' worth what is loaded, ' : ' worth ';

    const status = isLoading ? 'loading' : isError ? 'error' : localDeals.length === 0 ? 'empty' : 'ready';

    return (
        <div className="flex flex-col h-[calc(100vh-64px)] overflow-hidden px-8 pt-8 animate-in fade-in duration-500">
            {/* Same rule as the shared PageHeader: actions under the title below md. */}
            <div className="mb-8 flex flex-col gap-3 md:flex-row md:items-center md:justify-between">
                <div>
                    <h1 className="text-2xl font-bold text-ink tracking-tight mb-2">Deals</h1>
                    <p className="text-ink-3 text-[13px] font-medium tracking-tight">
                        {counting}
                        {worth}
                        {formatMoneyFromCents(total, currency)}
                    </p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                    {/* The route existed and no screen called it, so a repeat
                        order from an existing customer had nowhere to go: a
                        deal could only appear by converting a lead. */}
                    <Button size="sm" className="h-8" onClick={() => setNewDealOpen(true)}>
                        New deal
                    </Button>
                    {view === 'board' && (
                        <button
                            type="button"
                            onClick={() => {
                                const el = boardRef.current;
                                if (el) el.scrollTo({ left: el.scrollWidth, behavior: 'smooth' });
                            }}
                            className="tap-24 rounded-md border border-line bg-panel px-2.5 py-1 text-micro font-medium text-ink-3 hover:text-ink"
                            aria-label="Scroll the board to the last stage, Lost"
                        >
                            Lost →
                        </button>
                    )}
                    <div className="flex items-center rounded-md border border-line bg-panel p-0.5">
                        <button
                            type="button"
                            onClick={() => setView('board')}
                            aria-pressed={view === 'board'}
                            className={`tap-24 flex items-center gap-1.5 rounded-sm px-2.5 py-1 text-micro font-medium transition-colors ${view === 'board' ? 'bg-sunken text-ink' : 'text-ink-3 hover:text-ink'}`}
                        >
                            <LayoutGrid className="size-3.5" strokeWidth={1.5} />
                            Board
                        </button>
                        <button
                            type="button"
                            onClick={() => setView('list')}
                            aria-pressed={view === 'list'}
                            className={`tap-24 flex items-center gap-1.5 rounded-sm px-2.5 py-1 text-micro font-medium transition-colors ${view === 'list' ? 'bg-sunken text-ink' : 'text-ink-3 hover:text-ink'}`}
                        >
                            <List className="size-3.5" strokeWidth={1.5} />
                            List
                        </button>
                    </div>
                </div>
            </div>

            {status !== 'ready' ? (
                <ListState
                    status={status}
                    noun="deals"
                    error={error}
                    onRetry={() => refetch()}
                    retrying={isFetching}
                    emptyTitle="No deals yet"
                    emptyBody="A deal exists because a lead was converted. That is the only way one is created."
                    emptyAction={
                        <Link
                            to="/pipeline"
                            className="inline-flex items-center rounded-sm bg-ink px-3 py-1.5 text-micro font-medium text-white hover:bg-ink/90"
                        >
                            Go to Pipeline
                        </Link>
                    }
                />
            ) : view === 'board' ? (
                <DragDropContext onDragEnd={onDragEnd}>
                    <div className="relative min-h-0 flex-1">
                    <div ref={boardRef} className="flex gap-6 h-full overflow-x-auto pb-4 pr-16">
                        <div className="pointer-events-none absolute inset-y-0 right-0 z-10 w-10 bg-gradient-to-l from-canvas to-transparent" />
                        {COLUMNS.map((col) => (
                            <Droppable key={col.id} droppableId={col.id}>
                                {(provided, snapshot) => (
                                    <div
                                        ref={provided.innerRef}
                                        {...provided.droppableProps}
                                        className={`flex min-w-[240px] max-w-[280px] flex-1 flex-col gap-2 rounded-md transition-colors ${snapshot.isDraggingOver ? 'bg-sunken/60' : ''}`}
                                    >
                                        <div className={`h-0.5 w-full rounded-full ${col.rule}`} />
                                        <div className="flex items-center justify-between px-0.5 pt-1.5">
                                            <h2 className="text-body font-medium text-ink">{col.label}</h2>
                                            <span className="text-micro font-normal text-ink-3">
                                                {partial
                                                    ? `${byStage[col.id].length}+`
                                                    : byStage[col.id].length}
                                            </span>
                                        </div>
                                        <div className="flex flex-col gap-3 flex-1">
                                            {byStage[col.id].length === 0 ? (
                                                <div className="flex h-20 items-center justify-center rounded-md border border-dashed border-line">
                                                    <span className="text-micro font-normal text-ink-3">
                                                        {partial ? 'None on this page' : 'Drop a deal here'}
                                                    </span>
                                                </div>
                                            ) : (
                                                byStage[col.id].map((deal, index) => (
                                                    <Draggable key={deal.id} draggableId={String(deal.id)} index={index}>
                                                        {(dragProvided, dragSnapshot) => (
                                                            <div
                                                                ref={dragProvided.innerRef}
                                                                {...dragProvided.draggableProps}
                                                                {...dragProvided.dragHandleProps}
                                                            >
                                                                <DealCard
                                                                    deal={deal}
                                                                    currency={currency}
                                                                    isDragging={dragSnapshot.isDragging}
                                                                    onReopen={() => reopenDeal.mutate(deal.id)}
                                                                    reopening={reopenDeal.isPending}
                                                                />
                                                            </div>
                                                        )}
                                                    </Draggable>
                                                ))
                                            )}
                                            {provided.placeholder}
                                        </div>
                                    </div>
                                )}
                            </Droppable>
                        ))}
                    </div>
                    </div>
                </DragDropContext>
            ) : (
                <ScrollableTable label="Deals table, scrollable" className="rounded-md border border-line bg-panel">
                    <table className="w-full text-sm">
                        <thead className="bg-canvas">
                            <tr className="border-b border-line">
                                {['Deal', 'Lead', 'Contact', 'Stage', 'Value', 'Closes', 'Chance', ''].map((heading) => (
                                    <th scope="col" key={heading} className={`px-6 py-3 text-left text-[11px] font-medium uppercase tracking-wide text-ink-3 ${heading === '' ? 'sticky right-0 bg-canvas' : ''}`}>
                                        {heading}
                                    </th>
                                ))}
                            </tr>
                        </thead>
                        <tbody>
                            {localDeals.map((deal) => (
                                <tr key={deal.id} className="border-b border-line last:border-0 hover:bg-canvas">
                                    <td className="px-6 py-3 font-medium text-ink">#{deal.id}</td>
                                    <td className="px-6 py-3 text-ink">{deal.lead_name || `Lead #${deal.lead_id}`}</td>
                                    <td className="px-6 py-3">
                                        {deal.contact_name ? (
                                            <span className="text-ink">{deal.contact_name}</span>
                                        ) : deal.lead_id ? (
                                            // The deal came from a lead whose person is
                                            // not linked yet. Saying "No contact linked"
                                            // next to a named lead reads as a gap; the
                                            // honest cell is empty.
                                            <span className="text-ink-4">-</span>
                                        ) : (
                                            <span className="text-ink-3">No contact linked</span>
                                        )}
                                    </td>
                                    <td className="px-6 py-3">
                                        {deal.stage === 'won' || deal.stage === 'lost' ? (
                                            // A closed deal is not moved by a dropdown: every
                                            // pick would be refused. It says where it is and
                                            // offers the one action that can succeed.
                                            <div className="flex items-center gap-2">
                                                <span className="text-[11px] font-semibold uppercase text-ink-2">
                                                    {deal.stage}
                                                </span>
                                                <button
                                                    type="button"
                                                    onClick={() => reopenDeal.mutate(deal.id)}
                                                    disabled={reopenDeal.isPending}
                                                    className="rounded-sm border border-line px-2 py-0.5 text-[11px] font-medium text-ink-2 hover:bg-sunken hover:text-ink disabled:opacity-50"
                                                >
                                                    Reopen
                                                </button>
                                            </div>
                                        ) : (
                                            <StageSelect
                                                value={(deal.stage ?? 'new') as DealStage}
                                                onChange={(stage) => {
                                                    if (stage === 'won' || stage === 'lost') {
                                                        setPendingClose({ deal, outcome: stage });
                                                        return;
                                                    }
                                                    moveStage.mutate({ id: deal.id, stage });
                                                }}
                                            />
                                        )}
                                    </td>
                                    <td className="px-6 py-3 text-ink">{formatMoneyFromCents(deal.value_cents, currency)}</td>
                                    {/* The stored percentage, not a guess from the
                                        stage: this is the figure the forecast reads. */}
                                    <td className="px-6 py-3 text-ink-3">
                                        {deal.expected_close_date ? formatDate(deal.expected_close_date) : '-'}
                                    </td>
                                    <td className="px-6 py-3 text-ink-3">
                                        {deal.probability === null || deal.probability === undefined
                                            ? '-'
                                            : `${deal.probability}%`}
                                    </td>
                                    {/* The row's controls, held against the right
                                        edge so the columns scroll under them rather
                                        than past them at 640. */}
                                    <td className="sticky right-0 bg-panel px-6 py-3 text-right">
                                        <button
                                            type="button"
                                            aria-label={`Notes and files for deal ${deal.id}`}
                                            onClick={() => setNotesDeal(deal)}
                                            className="mr-1 rounded-sm p-1 text-ink-3 hover:bg-sunken hover:text-ink"
                                        >
                                            <Paperclip className="size-3.5" strokeWidth={1.5} />
                                        </button>
                                        <button
                                            type="button"
                                            aria-label={`Tasks for deal ${deal.id}`}
                                            onClick={() => setTasksDeal(deal)}
                                            className="mr-1 rounded-sm p-1 text-ink-3 hover:bg-sunken hover:text-ink"
                                        >
                                            <ListChecks className="size-3.5" strokeWidth={1.5} />
                                        </button>
                                        <button
                                            type="button"
                                            aria-label={`Delete deal ${deal.id}`}
                                            onClick={() => setPendingDelete(deal)}
                                            disabled={removeDeal.isPending}
                                            className="rounded-sm p-1 text-ink-3 hover:bg-sunken hover:text-ink disabled:opacity-50"
                                        >
                                            <Trash2 className="size-3.5" strokeWidth={1.5} />
                                        </button>
                                    </td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </ScrollableTable>
            )}

            <Dialog open={notesDeal !== null} onOpenChange={(open) => !open && setNotesDeal(null)}>
                <DialogContent className="border-none bg-panel shadow-e2 sm:max-w-lg">
                    <DialogHeader>
                        <DialogTitle className="text-ink">Notes and files</DialogTitle>
                        <DialogDescription className="text-ink-3">
                            {notesDeal
                                ? `Deal #${notesDeal.id}, ${formatMoneyFromCents(notesDeal.value_cents, currency)}. A note is kept on the deal and on the customer behind it.`
                                : ''}
                        </DialogDescription>
                    </DialogHeader>
                    {notesDeal ? <DealNotesAndFiles dealId={notesDeal.id} /> : null}
                    <DialogFooter className="gap-2">
                        <Button variant="ghost" onClick={() => setNotesDeal(null)} className="h-9">
                            Close
                        </Button>
                    </DialogFooter>
                </DialogContent>
            </Dialog>

            <Dialog open={tasksDeal !== null} onOpenChange={(open) => !open && setTasksDeal(null)}>
                <DialogContent className="border-none bg-panel shadow-e2 sm:max-w-md">
                    <DialogHeader>
                        <DialogTitle className="text-ink">Tasks for this deal</DialogTitle>
                        <DialogDescription className="text-ink-3">
                            {tasksDeal ? `Deal #${tasksDeal.id}, ${formatMoneyFromCents(tasksDeal.value_cents, currency)}.` : ''}
                        </DialogDescription>
                    </DialogHeader>
                    {tasksDeal ? <RecordTasks record="deal" recordId={tasksDeal.id} /> : null}
                    <DialogFooter className="gap-2">
                        <Button variant="ghost" onClick={() => setTasksDeal(null)} className="h-9">
                            Close
                        </Button>
                    </DialogFooter>
                </DialogContent>
            </Dialog>

            <NewDealDialog
                open={newDealOpen}
                onClose={() => setNewDealOpen(false)}
                pending={createDeal.isPending}
                onSubmit={(payload) => createDeal.mutate(payload)}
            />

            <Dialog open={pendingClose !== null} onOpenChange={(open) => !open && setPendingClose(null)}>
                <DialogContent className="border-none bg-panel shadow-e2 sm:max-w-md">
                    <DialogHeader>
                        <DialogTitle className="text-ink">
                            {pendingClose?.outcome === 'lost' ? 'Mark this deal lost?' : 'Mark this deal won?'}
                        </DialogTitle>
                        <DialogDescription className="text-ink-3">
                            {pendingClose
                                ? `${pendingClose.deal.lead_name || `Lead #${pendingClose.deal.lead_id}`} closes at ${formatMoneyFromCents(pendingClose.deal.value_cents, currency)}. A closed deal cannot be edited; reopening it is its own action, and both are written to the trail.`
                                : ''}
                        </DialogDescription>
                    </DialogHeader>
                    {pendingClose?.outcome === 'lost' ? (
                        <label className="block text-micro text-ink-3">
                            Why was it lost?
                            <Input
                                aria-label="Why was it lost?"
                                className="mt-1 h-9"
                                value={lostReason}
                                onChange={(event) => setLostReason(event.target.value)}
                                placeholder="Bought from a competitor"
                            />
                            {/* The route refuses a loss with no reason, so the
                                button waits rather than sending one and showing
                                an error the person cannot act on. */}
                            <span className="mt-1 block text-micro text-ink-4">
                                One line. A lost deal with no reason teaches nobody anything.
                            </span>
                        </label>
                    ) : null}
                    <DialogFooter className="gap-2">
                        <Button variant="ghost" onClick={() => setPendingClose(null)} className="h-9">
                            Keep it open
                        </Button>
                        <Button
                            onClick={() => {
                                if (!pendingClose) return;
                                closeDeal.mutate({
                                    id: pendingClose.deal.id,
                                    outcome: pendingClose.outcome,
                                    lostReason,
                                });
                                setPendingClose(null);
                                setLostReason('');
                            }}
                            disabled={
                                closeDeal.isPending ||
                                (pendingClose?.outcome === 'lost' && lostReason.trim() === '')
                            }
                            className="h-9"
                        >
                            {pendingClose?.outcome === 'lost' ? 'Mark lost' : 'Mark won'}
                        </Button>
                    </DialogFooter>
                </DialogContent>
            </Dialog>

            <Dialog open={pendingDelete !== null} onOpenChange={(open) => !open && setPendingDelete(null)}>
                <DialogContent className="border-none bg-panel shadow-e2 sm:max-w-md">
                    <DialogHeader>
                        <DialogTitle className="text-ink">Delete this deal?</DialogTitle>
                        <DialogDescription className="text-ink-3">
                            {pendingDelete
                                ? `Deal #${pendingDelete.id} for ${pendingDelete.lead_name || `lead #${pendingDelete.lead_id}`} will be removed. This cannot be undone.`
                                : ''}
                        </DialogDescription>
                    </DialogHeader>
                    <DialogFooter className="gap-2">
                        <Button variant="ghost" onClick={() => setPendingDelete(null)} className="h-9">
                            Cancel
                        </Button>
                        <Button
                            onClick={async () => {
                                if (!pendingDelete) return;
                                // A deal is gone once deleted, so the person proves
                                // it is them before the request goes out.
                                const password = await askForPassword(`Delete deal ${pendingDelete.id}`);
                                if (!password) return;
                                removeDeal.mutate({ id: pendingDelete.id, password });
                                setPendingDelete(null);
                            }}
                            disabled={removeDeal.isPending}
                            className="h-9 bg-ink text-white hover:bg-ink/90"
                        >
                            {removeDeal.isPending ? 'Deleting...' : 'Delete deal'}
                        </Button>
                    </DialogFooter>
                </DialogContent>
            </Dialog>
        </div>
    );
}

function DealCard({
    deal,
    currency,
    isDragging,
    onReopen,
    reopening,
}: {
    deal: DealOut;
    currency: string;
    isDragging: boolean;
    onReopen: () => void;
    reopening: boolean;
}) {
    const closed = deal.stage === 'won' || deal.stage === 'lost';
    return (
        <Card className={`gap-0 border-line bg-panel py-0 ${isDragging ? 'shadow-e2' : 'shadow-e1'}`}>
            <CardContent className="flex flex-col gap-0.5 p-3">
                <div className="text-body font-medium text-ink line-clamp-1">
                    {deal.lead_name || `Lead #${deal.lead_id}`}
                </div>
                {/* A deal with no contact says so. A blank reads like a bug. */}
                <div className="truncate text-micro font-normal text-ink-3">
                    {deal.contact_name || 'No contact linked'}
                </div>
                <div className="mt-1.5 flex items-center justify-between">
                    <span className="text-micro font-medium text-ink-2">
                        {formatMoneyFromCents(deal.value_cents, currency)}
                    </span>
                    <span className="text-micro font-normal text-ink-4">#{deal.id}</span>
                </div>
                {closed ? (
                    // Dragging a closed card is refused, so the card offers the
                    // action that works instead of a gesture that cannot.
                    <button
                        type="button"
                        onClick={onReopen}
                        disabled={reopening}
                        className="mt-1.5 self-start rounded-sm border border-line px-2 py-0.5 text-[11px] font-medium text-ink-2 hover:bg-sunken hover:text-ink disabled:opacity-50"
                    >
                        Reopen
                    </button>
                ) : null}
            </CardContent>
        </Card>
    );
}

/**
 * Moving a deal by keyboard, and on the list view where there is nothing to
 * drag. The board also accepts a drag; both call the same endpoint.
 */
function StageSelect({ value, onChange }: { value: DealStage; onChange: (stage: DealStage) => void }) {
    return (
        <Select value={value} onValueChange={(next) => onChange(next as DealStage)}>
            <SelectTrigger className="h-7 w-[130px] border-none bg-sunken text-[11px] font-semibold uppercase text-ink-2 shadow-none focus:ring-0">
                <SelectValue />
            </SelectTrigger>
            <SelectContent className="border-none py-1 shadow-e2">
                {COLUMNS.map((col) => (
                    <SelectItem key={col.id} value={col.id} className="cursor-pointer text-xs capitalize">
                        {col.label}
                    </SelectItem>
                ))}
            </SelectContent>
        </Select>
    );
}

/**
 * Opening a deal by hand.
 *
 * Two table-stakes rows in one dialog. A deal used to appear only by converting
 * a lead, so a repeat order from a customer who is already in the CRM had
 * nowhere to go: it now belongs to a lead OR to a customer, exactly one, which
 * is the rule the API and the table both enforce.
 *
 * The probability is the other half. Left blank, the stage suggests one on the
 * server and that figure is stored; typed, the rep's own is stored. Either way
 * the row and the forecast read the stored value - the dialog does not carry its
 * own copy of the stage-to-percentage table, because a second copy is a second
 * answer.
 */
function NewDealDialog({
    open,
    onClose,
    pending,
    onSubmit,
}: {
    open: boolean;
    onClose: () => void;
    pending: boolean;
    onSubmit: (payload: Record<string, unknown>) => void;
}) {
    const [owner, setOwner] = useState<'customer' | 'lead'>('customer');
    const [contactId, setContactId] = useState('');
    const [leadId, setLeadId] = useState('');
    const [value, setValue] = useState('');
    const [stage, setStage] = useState<DealStage>('new');
    const [closeDate, setCloseDate] = useState('');
    const [probability, setProbability] = useState('');

    const contacts = useContacts(1, 100);
    const leads = useLeads(1, 100);
    const contactRows = contacts.data?.items ?? [];
    const leadRows = leads.data?.items ?? [];

    const ownerChosen = owner === 'customer' ? contactId !== '' : leadId !== '';

    return (
        <Dialog open={open} onOpenChange={(next) => !next && onClose()}>
            <DialogContent className="border-none bg-panel shadow-e2 sm:max-w-md">
                <DialogHeader>
                    <DialogTitle className="text-ink">New deal</DialogTitle>
                    <DialogDescription className="text-ink-3">
                        A deal belongs to a customer or to a lead, not both. A repeat order from
                        somebody already in the CRM needs no lead.
                    </DialogDescription>
                </DialogHeader>

                <div className="space-y-3">
                    <div className="flex items-center gap-2">
                        <Button
                            type="button"
                            size="sm"
                            variant={owner === 'customer' ? 'default' : 'outline'}
                            aria-pressed={owner === 'customer'}
                            onClick={() => setOwner('customer')}
                        >
                            Customer
                        </Button>
                        <Button
                            type="button"
                            size="sm"
                            variant={owner === 'lead' ? 'default' : 'outline'}
                            aria-pressed={owner === 'lead'}
                            onClick={() => setOwner('lead')}
                        >
                            Lead
                        </Button>
                    </div>

                    {owner === 'customer' ? (
                        <label className="block text-micro text-ink-3">
                            Customer
                            <Select value={contactId} onValueChange={setContactId}>
                                <SelectTrigger aria-label="Customer" className="mt-1 h-9">
                                    <SelectValue placeholder="Pick a customer" />
                                </SelectTrigger>
                                <SelectContent>
                                    {contactRows.map((row) => (
                                        <SelectItem key={row.id} value={String(row.id)}>
                                            {row.name || row.phone || `#${row.id}`}
                                        </SelectItem>
                                    ))}
                                </SelectContent>
                            </Select>
                        </label>
                    ) : (
                        <label className="block text-micro text-ink-3">
                            Lead
                            <Select value={leadId} onValueChange={setLeadId}>
                                <SelectTrigger aria-label="Lead" className="mt-1 h-9">
                                    <SelectValue placeholder="Pick a lead" />
                                </SelectTrigger>
                                <SelectContent>
                                    {leadRows.map((row) => (
                                        <SelectItem key={row.id} value={String(row.id)}>
                                            {row.name || `#${row.id}`}
                                        </SelectItem>
                                    ))}
                                </SelectContent>
                            </Select>
                        </label>
                    )}

                    <label className="block text-micro text-ink-3">
                        Value
                        <Input
                            aria-label="Value"
                            className="mt-1 h-9"
                            inputMode="decimal"
                            value={value}
                            onChange={(event) => setValue(event.target.value)}
                            placeholder="0"
                        />
                    </label>

                    <div className="flex gap-2">
                        <label className="block flex-1 text-micro text-ink-3">
                            Stage
                            <Select value={stage} onValueChange={(next) => setStage(next as DealStage)}>
                                <SelectTrigger aria-label="Stage" className="mt-1 h-9">
                                    <SelectValue />
                                </SelectTrigger>
                                <SelectContent>
                                    {(['new', 'qualified', 'proposal', 'negotiation'] as DealStage[]).map((option) => (
                                        <SelectItem key={option} value={option}>
                                            {option}
                                        </SelectItem>
                                    ))}
                                </SelectContent>
                            </Select>
                        </label>
                        <label className="block flex-1 text-micro text-ink-3">
                            Expected close
                            <Input
                                aria-label="Expected close"
                                type="date"
                                className="mt-1 h-9"
                                value={closeDate}
                                onChange={(event) => setCloseDate(event.target.value)}
                            />
                        </label>
                    </div>

                    <label className="block text-micro text-ink-3">
                        Chance of winning
                        <Input
                            aria-label="Chance of winning"
                            className="mt-1 h-9"
                            inputMode="numeric"
                            value={probability}
                            onChange={(event) => setProbability(event.target.value)}
                            placeholder="Leave blank and the stage decides"
                        />
                        <span className="mt-1 block text-micro text-ink-4">
                            Stored on the deal. The forecast reads this number, not the stage.
                        </span>
                    </label>
                </div>

                <DialogFooter className="gap-2">
                    <Button variant="ghost" onClick={onClose} className="h-9">
                        Cancel
                    </Button>
                    <Button
                        className="h-9"
                        disabled={!ownerChosen || pending}
                        onClick={() =>
                            onSubmit({
                                ...(owner === 'customer'
                                    ? { contact_id: Number(contactId) }
                                    : { lead_id: Number(leadId) }),
                                value_cents: Math.round(Number(value || '0') * 100),
                                stage,
                                ...(closeDate ? { expected_close_date: closeDate } : {}),
                                ...(probability.trim() ? { probability: Number(probability) } : {}),
                            })
                        }
                    >
                        Open the deal
                    </Button>
                </DialogFooter>
            </DialogContent>
        </Dialog>
    );
}
