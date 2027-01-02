import { errorMessage } from '@/lib/pagination'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { useQueryClient, useMutation } from '@tanstack/react-query';
import { DragDropContext, Droppable, Draggable, DropResult } from '@hello-pangea/dnd';
import { toast } from 'sonner';

import api from '@/lib/api';
import { DealOut, DealStageRow } from '@/types/crm';
import { useDeals } from '@/hooks/useDeals';
import { useCanWrite } from '@/hooks/useCanWrite';
import { useDealStages } from '@/hooks/useDealStages';
import { useWorkspaceCurrency } from '@/hooks/useWorkspaceCurrency';
import { formatMoneyFromCents } from '@/lib/money';
import { SalesTargetCard } from '@/components/finance/SalesTargetCard';
import { formatDate } from '@/lib/dates';
import { RecordTasks } from '@/components/tasks/RecordTasks';
import { DealNotesAndFiles } from '@/components/deals/DealNotesAndFiles';
import { RecordTags } from '@/components/tags/RecordTags';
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

/**
 * The colours the columns are ruled with, in order.
 *
 * A workspace names its own stages, so a colour cannot be attached to a word. It
 * is attached to a position: the first column is the first rule, and the list
 * repeats if a workspace has more stages than rules.
 */
const COLUMN_RULES = ['bg-data-2', 'bg-data-4', 'bg-data-1', 'bg-data-3'];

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

/**
 * What a deal's customer is called on a card, in a row, and in a dialog.
 *
 * A deal has a lead or a contact, never both and never neither (the constraint on
 * the table says so), and since a repeat order from an existing customer has no
 * lead, `lead_name` is absent on a perfectly ordinary deal. Printing the lead id
 * anyway put "Lead #null" on the board for every one of those, which is a number
 * at a person and a word that is not the customer's name. One resolver, so the
 * card and the list cannot disagree about who the deal belongs to.
 */
function dealCustomer(deal: {
    id: number;
    lead_name?: string | null;
    contact_name?: string | null;
}): string {
    return deal.lead_name || deal.contact_name || `Deal #${deal.id}`;
}

export default function Deals() {
    const [view, setView] = useState<'board' | 'list'>('board');
    const { data, isLoading, isError, error, refetch, isFetching } = useDeals(1, 200);
    const canWrite = useCanWrite();
    // A fresh array every render would make the effect below fire forever, so the
    // list is memoised on the response it came from.
    const deals = useMemo(() => data?.items ?? [], [data]);
    const currency = useWorkspaceCurrency();
    // The board is the workspace's: these are the columns it actually has.
    const stagesQuery = useDealStages();
    // Memoised on the response: a fresh [] every render would rebuild the columns,
    // the grouping and the drag handler on every render.
    const stages = useMemo(() => stagesQuery.data ?? [], [stagesQuery.data]);
    const columns = useMemo(
        () => stages.map((stage, index) => ({ ...stage, rule: COLUMN_RULES[index % COLUMN_RULES.length] })),
        [stages],
    );
    const closedIds = useMemo(
        () => new Set(stages.filter((stage) => stage.is_closed).map((stage) => stage.id)),
        [stages],
    );
    const queryClient = useQueryClient();
    const [localDeals, setLocalDeals] = useState<DealOut[]>(deals);
    // Deleting a deal is irreversible, so it asks first. A trash icon that
    // removes a record on one click is a mistake waiting for a mis-click.
    const [pendingDelete, setPendingDelete] = useState<DealOut | null>(null);
    // Closing a deal ends it: the value is frozen and only an audited reopen
    // undoes it. A drag into Won is a gesture, not a decision, so it asks - and
    // the question names the deal and the amount, so the answer is informed.
    const [pendingClose, setPendingClose] = useState<{ deal: DealOut; outcome: 'won' | 'lost' } | null>(null);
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
        mutationFn: async ({ id, stage }: { id: number; stage: DealStageRow }) => {
            const response = await api.patch(`/deals/${id}`, { stage_id: stage.id });
            return response.data as DealOut;
        },
        onMutate: async ({ id, stage }) => {
            await queryClient.cancelQueries({ queryKey: ['deals'] });
            // Keep what the board looked like, so a refused move can put the
            // card back. Waiting for a refetch left it sitting in a column the
            // server had rejected, which is the board telling a lie.
            const previous = localDeals;
            setLocalDeals((prev) =>
                prev.map((deal) =>
                    deal.id === id ? { ...deal, stage_id: stage.id, stage: stage.name } : deal,
                ),
            );
            return { previous };
        },
        onSuccess: (updated, { stage }) => {
            // The server's answer is the state: if it stored a different stage
            // than the one asked for, the card shows what is stored.
            if (updated?.stage_id != null && updated.stage_id !== stage.id) {
                toast.warning(`Deal ${updated.id} is in ${updated.stage}, not ${stage.name}`);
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
        mutationFn: async ({ id, outcome, lostReason }: { id: number; outcome: 'won' | 'lost'; lostReason?: string }) => {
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

    /** A stage pick: a closed stage asks first, an open one moves straight away. */
    const onStageChange = (deal: DealOut, stage: DealStageRow) => {
        if (stage.is_closed) {
            setPendingClose({ deal, outcome: stage.is_won ? 'won' : 'lost' });
            return;
        }
        moveStage.mutate({ id: deal.id, stage });
    };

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
        const stage = stages.find((row) => String(row.id) === destination.droppableId);
        const deal = localDeals.find((row) => row.id === id);
        if (!stage || !deal) return;
        if (stage.is_closed) {
            // A closed deal cannot be closed again, and the server says so with a
            // 409. Asking first and then failing would be the board offering an
            // action it knows is refused, so it says the truth instead.
            if (deal.stage_id != null && closedIds.has(deal.stage_id)) {
                toast.error(`This deal is already ${deal.stage}, so reopen it first.`);
                return;
            }
            setPendingClose({ deal, outcome: stage.is_won ? 'won' : 'lost' });
            return;
        }
        moveStage.mutate({ id, stage });
    }, [localDeals, moveStage, stages, closedIds]);

    const byStage = useMemo(() => {
        const map: Record<string, DealOut[]> = {};
        for (const col of columns) map[String(col.id)] = [];
        for (const deal of localDeals) {
            // A deal in no column is not shown rather than guessed into the first
            // one: the server refuses to store that, so seeing it would mean the
            // board is reading something the database would not hold.
            const key = deal.stage_id == null ? null : String(deal.stage_id);
            if (key && map[key]) map[key].push(deal);
        }
        return map;
    }, [localDeals, columns]);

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
            {/* The number the workspace is trying to sell, beside the pipeline
                it is measured from. A target used to be nowhere in the product. */}
            <SalesTargetCard />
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
                    {canWrite ? (
                    <Button size="sm" className="h-8" onClick={() => setNewDealOpen(true)}>
                        New deal
                    </Button>
                    ) : null}
                    {view === 'board' && (
                        <button
                            type="button"
                            onClick={() => {
                                const el = boardRef.current;
                                if (el) el.scrollTo({ left: el.scrollWidth, behavior: 'smooth' });
                            }}
                            className="tap-24 rounded-md border border-line bg-panel px-2.5 py-1 text-micro font-medium text-ink-3 hover:text-ink"
                            aria-label={`Scroll the board to the last stage, ${columns[columns.length - 1]?.name ?? ''}`}
                        >
                            {columns[columns.length - 1]?.name ?? 'Last'} →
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
                        {columns.map((col) => (
                            <Droppable key={col.id} droppableId={String(col.id)}>
                                {(provided, snapshot) => (
                                    <div
                                        ref={provided.innerRef}
                                        {...provided.droppableProps}
                                        className={`flex min-w-[240px] max-w-[280px] flex-1 flex-col gap-2 rounded-md transition-colors ${snapshot.isDraggingOver ? 'bg-sunken/60' : ''}`}
                                    >
                                        <div className={`h-0.5 w-full rounded-full ${col.rule}`} />
                                        <div className="flex items-center justify-between px-0.5 pt-1.5">
                                            <h2 className="text-body font-medium text-ink">{col.name}</h2>
                                            <span className="text-micro font-normal text-ink-3">
                                                {partial
                                                    ? `${byStage[String(col.id)].length}+`
                                                    : byStage[String(col.id)].length}
                                            </span>
                                        </div>
                                        <div className="flex flex-col gap-3 flex-1">
                                            {byStage[String(col.id)].length === 0 ? (
                                                <div className="flex h-20 items-center justify-center rounded-md border border-dashed border-line">
                                                    <span className="text-micro font-normal text-ink-3">
                                                        {partial ? 'None on this page' : 'Drop a deal here'}
                                                    </span>
                                                </div>
                                            ) : (
                                                byStage[String(col.id)].map((deal, index) => (
                                                    <Draggable key={deal.id} draggableId={String(deal.id)} index={index} isDragDisabled={!canWrite}>
                                                        {(dragProvided, dragSnapshot) => (
                                                            <div
                                                                ref={dragProvided.innerRef}
                                                                {...dragProvided.draggableProps}
                                                                {...dragProvided.dragHandleProps}
                                                            >
                                                                <DealCard
                                                                    deal={deal}
                                                                    currency={currency}
                                                                    closed={deal.stage_id != null && closedIds.has(deal.stage_id)}
                                                                    isDragging={dragSnapshot.isDragging}
                                                                    onReopen={() => reopenDeal.mutate(deal.id)}
                                                                    canWrite={canWrite}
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
                <>
                <ScrollableTable
                    label="Deals table, scrollable"
                    className="hidden rounded-md border border-line bg-panel md:block"
                >
                    {/* Who and how much, at every width. Closes and Chance are
                        what you read once you have opened a deal, not what you
                        scan a list for, so they drop out below md - the same
                        breakpoint the contacts table swaps to stacked blocks at.
                        Above it the table keeps a minimum width and scrolls
                        rather than crushing a column, which is how the value
                        column came to read "₹" on its own. */}
                    <table className="w-full text-sm md:min-w-[880px]">
                        <thead className="bg-canvas">
                            <tr className="border-b border-line">
                                {['Deal', 'Lead', 'Contact', 'Stage', 'Value', 'Closes', 'Chance', ''].map((heading) => (
                                    <th
                                        scope="col"
                                        key={heading}
                                        className={`whitespace-nowrap px-3 py-3 md:px-6 text-left text-[11px] font-medium uppercase tracking-wide text-ink-3 ${
                                            heading === '' ? 'sticky right-0 bg-canvas' : ''
                                        } ${heading === 'Closes' || heading === 'Chance' ? 'hidden md:table-cell' : ''}`}
                                    >
                                        {heading}
                                    </th>
                                ))}
                            </tr>
                        </thead>
                        <tbody>
                            {localDeals.map((deal) => (
                                <tr key={deal.id} className="border-b border-line last:border-0 hover:bg-canvas">
                                    <td className="px-3 py-3 md:px-6 font-medium text-ink">#{deal.id}</td>
                                    <td className="max-w-[220px] truncate px-3 py-3 md:px-6 text-ink" title={dealCustomer(deal)}>
                                        {dealCustomer(deal)}
                                    </td>
                                    <td className="px-3 py-3 md:px-6">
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
                                    <td className="px-3 py-3 md:px-6">
                                        {deal.stage_id != null && closedIds.has(deal.stage_id) ? (
                                            // A closed deal is not moved by a dropdown: every
                                            // pick would be refused. It says where it is and
                                            // offers the one action that can succeed.
                                            <div className="flex items-center gap-2">
                                                <span className="text-[11px] font-semibold uppercase text-ink-2">
                                                    {deal.stage}
                                                </span>
                                                {canWrite ? (
                                                <button
                                                    type="button"
                                                    onClick={() => reopenDeal.mutate(deal.id)}
                                                    disabled={reopenDeal.isPending}
                                                    className="rounded-sm border border-line px-2 py-0.5 text-[11px] font-medium text-ink-2 hover:bg-sunken hover:text-ink disabled:opacity-50"
                                                >
                                                    Reopen
                                                </button>
                                                ) : null}
                                            </div>
                                        ) : (
                                            <StageSelect
                                                value={deal.stage_id ?? null}
                                                stages={stages}
                                                onChange={(stage) => onStageChange(deal, stage)}
                                                canWrite={canWrite}
                                            />
                                        )}
                                    </td>
                                    <td className="whitespace-nowrap px-3 py-3 md:px-6 text-ink">
                                        {formatMoneyFromCents(deal.value_cents, currency)}
                                    </td>
                                    {/* The stored percentage, not a guess from the
                                        stage: this is the figure the forecast reads. */}
                                    <td className="hidden px-3 py-3 md:px-6 text-ink-3 md:table-cell">
                                        {deal.expected_close_date ? formatDate(deal.expected_close_date) : '-'}
                                    </td>
                                    <td className="hidden px-3 py-3 md:px-6 text-ink-3 md:table-cell">
                                        {deal.probability === null || deal.probability === undefined
                                            ? '-'
                                            : `${deal.probability}%`}
                                    </td>
                                    {/* The row's controls, held against the right
                                        edge so the columns scroll under them rather
                                        than past them at 640. */}
                                    <td className="sticky right-0 bg-panel px-3 py-3 md:px-6 text-right">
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
                                        {canWrite ? (
                                        <button
                                            type="button"
                                            aria-label={`Delete deal ${deal.id}`}
                                            onClick={() => setPendingDelete(deal)}
                                            disabled={removeDeal.isPending}
                                            className="rounded-sm p-1 text-ink-3 hover:bg-sunken hover:text-ink disabled:opacity-50"
                                        >
                                            <Trash2 className="size-3.5" strokeWidth={1.5} />
                                        </button>
                                        ) : null}
                                    </td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </ScrollableTable>
            {/* Below md the table has six columns in 576 pixels, and the value -
                what the list exists to answer - is the one that gave way: it read
                "₹95,00" under the sticky action column. The contacts table answers
                the same problem the same way, so this is a stacked list rather than
                a narrower table: the name, then the stage and the value under it,
                with the row's controls beside them. */}
            <ul className="divide-y divide-line rounded-md border border-line bg-panel md:hidden">
                {localDeals.map((deal) => (
                    <li key={`stacked-${deal.id}`} className="px-3 py-3">
                        <div className="flex items-start justify-between gap-2">
                            <div className="min-w-0">
                                <div className="truncate text-body font-medium text-ink">{dealCustomer(deal)}</div>
                                <div className="truncate text-micro text-ink-3">
                                    {deal.lead_name ? deal.contact_name || 'No contact linked' : 'No lead linked'}
                                </div>
                            </div>
                            <div className="flex shrink-0 items-center gap-1">
                                <button
                                    type="button"
                                    aria-label={`Notes and files for deal ${deal.id}`}
                                    onClick={() => setNotesDeal(deal)}
                                    className="rounded-sm p-1 text-ink-3 hover:bg-sunken hover:text-ink"
                                >
                                    <Paperclip className="size-3.5" strokeWidth={1.5} />
                                </button>
                                <button
                                    type="button"
                                    aria-label={`Tasks for deal ${deal.id}`}
                                    onClick={() => setTasksDeal(deal)}
                                    className="rounded-sm p-1 text-ink-3 hover:bg-sunken hover:text-ink"
                                >
                                    <ListChecks className="size-3.5" strokeWidth={1.5} />
                                </button>
                                {canWrite ? (
                                <button
                                    type="button"
                                    aria-label={`Delete deal ${deal.id}`}
                                    onClick={() => setPendingDelete(deal)}
                                    disabled={removeDeal.isPending}
                                    className="rounded-sm p-1 text-ink-3 hover:bg-sunken hover:text-ink disabled:opacity-50"
                                >
                                    <Trash2 className="size-3.5" strokeWidth={1.5} />
                                </button>
                                ) : null}
                            </div>
                        </div>
                        <div className="mt-2 flex items-center justify-between gap-2">
                            {deal.stage_id != null && closedIds.has(deal.stage_id) ? (
                                <div className="flex items-center gap-2">
                                    <span className="text-[11px] font-semibold uppercase text-ink-2">{deal.stage}</span>
                                    {canWrite ? (
                                    <button
                                        type="button"
                                        onClick={() => reopenDeal.mutate(deal.id)}
                                        disabled={reopenDeal.isPending}
                                        className="rounded-sm border border-line px-2 py-0.5 text-[11px] font-medium text-ink-2 hover:bg-sunken hover:text-ink disabled:opacity-50"
                                    >
                                        Reopen
                                    </button>
                                    ) : null}
                                </div>
                            ) : (
                                <StageSelect
                                    value={deal.stage_id ?? null}
                                    stages={stages}
                                    onChange={(stage) => onStageChange(deal, stage)}
                                    canWrite={canWrite}
                                />
                            )}
                            <span className="whitespace-nowrap text-body font-medium text-ink">
                                {formatMoneyFromCents(deal.value_cents, currency)}
                            </span>
                        </div>
                    </li>
                ))}
            </ul>
                </>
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
                    {notesDeal ? <RecordTags entity="deal" recordId={notesDeal.id} /> : null}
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
                stages={stages}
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
                                ? `${dealCustomer(pendingClose.deal)} closes at ${formatMoneyFromCents(pendingClose.deal.value_cents, currency)}. A closed deal cannot be edited; reopening it is its own action, and both are written to the trail.`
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
                                One line, because a lost deal needs a reason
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
                                ? `Deal #${pendingDelete.id} for ${pendingDelete.lead_name || pendingDelete.contact_name || 'its customer'} will be removed. This cannot be undone.`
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
    closed,
    isDragging,
    onReopen,
    reopening,
    canWrite,
}: {
    deal: DealOut;
    currency: string;
    /** Whether the workspace's own board marks this deal's stage as an ended one. */
    closed: boolean;
    isDragging: boolean;
    onReopen: () => void;
    reopening: boolean;
    canWrite: boolean;
}) {
    return (
        <Card className={`gap-0 border-line bg-panel py-0 ${isDragging ? 'shadow-e2' : 'shadow-e1'}`}>
            <CardContent className="flex flex-col gap-0.5 p-3">
                <div className="text-body font-medium text-ink line-clamp-1">{dealCustomer(deal)}</div>
                {/* Whichever side of the deal the title did not use, named; and
                    when there is none, said. A blank reads like a bug. */}
                <div className="truncate text-micro font-normal text-ink-3">
                    {deal.lead_name ? deal.contact_name || 'No contact linked' : 'No lead linked'}
                </div>
                <div className="mt-1.5 flex items-center justify-between">
                    <span className="text-micro font-medium text-ink-2">
                        {formatMoneyFromCents(deal.value_cents, currency)}
                    </span>
                    <span className="text-micro font-normal text-ink-4">#{deal.id}</span>
                </div>
                {closed && canWrite ? (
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
function StageSelect({
    value,
    stages,
    onChange,
    canWrite,
}: {
    value: number | null;
    stages: DealStageRow[];
    onChange: (stage: DealStageRow) => void;
    canWrite: boolean;
}) {
    // A dropdown whose every pick is refused is a control that lies. A viewer
    // reads the stage it is in and is offered nothing to change it with.
    if (!canWrite) {
        const current = stages.find((stage) => stage.id === value);
        return (
            <span className="text-[11px] font-semibold uppercase text-ink-2">
                {current?.name ?? 'No stage'}
            </span>
        );
    }
    return (
        <Select
            value={value == null ? undefined : String(value)}
            onValueChange={(next) => {
                const chosen = stages.find((stage) => String(stage.id) === next);
                if (chosen) onChange(chosen);
            }}
        >
            <SelectTrigger className="h-7 w-[130px] border-none bg-sunken text-[11px] font-semibold uppercase text-ink-2 shadow-none focus:ring-0">
                <SelectValue placeholder="No stage" />
            </SelectTrigger>
            <SelectContent className="border-none py-1 shadow-e2">
                {stages.map((stage) => (
                    <SelectItem key={stage.id} value={String(stage.id)} className="cursor-pointer text-xs">
                        {stage.name}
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
    stages,
    onSubmit,
}: {
    open: boolean;
    onClose: () => void;
    pending: boolean;
    stages: DealStageRow[];
    onSubmit: (payload: Record<string, unknown>) => void;
}) {
    const [owner, setOwner] = useState<'customer' | 'lead'>('customer');
    const [contactId, setContactId] = useState('');
    const [leadId, setLeadId] = useState('');
    const [value, setValue] = useState('');
    // The first open stage on this workspace's board: where a new deal starts,
    // which is what the server would pick if the dialog said nothing.
    const openStages = stages.filter((row) => !row.is_closed);
    const [stageId, setStageId] = useState<number | null>(openStages[0]?.id ?? null);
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
                        A deal belongs to a customer or a lead, and a repeat order needs no lead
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
                            <Select
                                value={stageId == null ? undefined : String(stageId)}
                                onValueChange={(next) => setStageId(Number(next))}
                            >
                                <SelectTrigger aria-label="Stage" className="mt-1 h-9">
                                    <SelectValue placeholder="Pick a stage" />
                                </SelectTrigger>
                                <SelectContent>
                                    {/* Open stages only: a deal does not start out
                                        already ended, and the server refuses a
                                        create that lands on a closed one. */}
                                    {openStages.map((option) => (
                                        <SelectItem key={option.id} value={String(option.id)}>
                                            {option.name}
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
                            Stored on the deal, and the forecast reads this number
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
                                ...(stageId == null ? {} : { stage_id: stageId }),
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
