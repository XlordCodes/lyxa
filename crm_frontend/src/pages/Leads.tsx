import { useEffect, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Plus, ArrowRight, History } from 'lucide-react';

import { useLeads, useConvertLead, useLeadTimeline, type LeadTimelineRow } from '@/hooks/useLeads';
import type { LeadOut } from '@/types/crm';
import { useCreateLead } from '@/hooks/useCreateLead';
import { DEFAULT_PAGE_SIZE } from '@/lib/pagination';
import { ListState } from '@/components/ui/list-state';
import { Pagination } from '@/components/ui/pagination';
import { SavedViewsBar } from '@/components/ui/saved-views-bar';
import { useIsNarrow } from '@/hooks/useIsNarrow';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import {
    Sheet,
    SheetContent,
    SheetDescription,
    SheetHeader,
    SheetTitle,
    SheetTrigger,
} from '@/components/ui/sheet';
import {
    Dialog,
    DialogContent,
    DialogDescription,
    DialogFooter,
    DialogHeader,
    DialogTitle,
} from '@/components/ui/dialog';
import {
    Table,
    TableBody,
    TableCell,
    TableHead,
    TableHeader,
    TableRow,
} from '@/components/ui/table';

/*
  Leads: the front of the pipeline.

  A lead is someone who has not bought anything yet. The screen exists because
  the backend has had create, convert and an audit trail for a while and there
  was nowhere to do any of it - search already offered to open a lead, and the
  offer landed on a 404.

  Converting is the one action here that changes a record rather than reading
  it, so it asks before it does it and then shows what it wrote: the lead's own
  row and the deal's creation, read back from the trail.
*/

export function Leads() {
    const [page, setPage] = useState(1);
    const [pageSize] = useState(DEFAULT_PAGE_SIZE);
    const [search, setSearch] = useState('');
    // A lead's status is the filter people actually want to keep: "new leads,
    // nobody has called them yet" is a working list, and it is the one this
    // screen could not ask for before.
    const [status, setStatus] = useState<string>('all');
    // The other filter people ask for: "which leads has nobody picked up?" A
    // form submission in a workspace with the rotation off lands unowned on
    // purpose, so without this the list quietly hides work nobody has.
    const [owner, setOwner] = useState<string>('any');
    // One layout or the other, never both: two copies of a row means a click can
    // land on the one nobody can see.
    const narrow = useIsNarrow();
    const [debounced, setDebounced] = useState('');
    useEffect(() => {
        const timer = setTimeout(() => setDebounced(search.trim()), 250);
        return () => clearTimeout(timer);
    }, [search]);

    const statuses = status === 'all' ? undefined : [status];
    const unowned = owner === 'unowned';
    const { data, isLoading, isError, error, refetch } = useLeads(
        page,
        pageSize,
        statuses,
        undefined,
        undefined,
        debounced,
        unowned,
    );

    // What a saved view on this screen holds: the same two filters the server
    // is being asked with, and nothing else.
    const currentFilters: Record<string, unknown> = {
        ...(debounced ? { q: debounced } : {}),
        ...(statuses ? { statuses } : {}),
        ...(unowned ? { unowned } : {}),
    };
    const createLead = useCreateLead();
    const convertLead = useConvertLead();

    const leads = data?.items ?? [];
    const total = data?.total ?? 0;
    const state = isLoading ? 'loading' : isError ? 'error' : leads.length === 0 ? 'empty' : 'ready';

    const [sheetOpen, setSheetOpen] = useState(false);
    const [name, setName] = useState('');
    const [email, setEmail] = useState('');
    const [phone, setPhone] = useState('');

    // Converting is not undoable from the lead's side: the lead becomes
    // converted and a deal exists. So the row's button asks first, names the
    // lead, and says what will happen - one click opens the question, the
    // second does the thing.
    const [confirmFor, setConfirmFor] = useState<LeadOut | null>(null);
    // What the deal is worth, in whole currency units; the API takes paise.
    const [dealValue, setDealValue] = useState('');
    // ?lead=<id> opens that lead's trail, so a search hit or a shared link
    // lands on the lead itself rather than on a list the person has to search
    // again.
    const [searchParams, setSearchParams] = useSearchParams();
    const leadParam = searchParams.get('lead');
    const linkedLead = leadParam && /^\d+$/.test(leadParam) ? Number(leadParam) : null;
    const [trailFor, setTrailFor] = useState<number | null>(linkedLead);
    useEffect(() => {
        setTrailFor(linkedLead);
    }, [linkedLead]);
    const trail = useLeadTimeline(trailFor);

    const submit = async () => {
        if (!name.trim()) return;
        await createLead.mutateAsync({
            name: name.trim(),
            email: email.trim() || undefined,
            phone: phone.trim() || undefined,
        });
        setName('');
        setEmail('');
        setPhone('');
        setSheetOpen(false);
        setPage(1);
    };

    // A guard, not a fix: the database refuses the second deal. But a button
    // that fires two POSTs for one click is a defect of its own, and it is what
    // made the race reachable by a person double-clicking.
    const converting = useRef(false);
    const convert = async (lead: LeadOut) => {
        if (converting.current) return;
        converting.current = true;
        try {
            const value = Number(dealValue.replace(/[^0-9.]/g, '')) || 0;
            await convertLead.mutateAsync({ leadId: lead.id, valueCents: Math.round(value * 100) });
            setConfirmFor(null);
            setTrailFor(lead.id);
        } finally {
            converting.current = false;
        }
    };

    return (
        <div className="space-y-4">
            <div className="flex items-start justify-between gap-4">
                <div>
                    <h1 className="text-[22px] font-semibold tracking-tight text-ink">Leads</h1>
                    <p className="mt-0.5 text-body text-ink-3">
                        People who have not bought yet, and converting one opens a deal
                    </p>
                </div>
                <Sheet open={sheetOpen} onOpenChange={setSheetOpen}>
                    <SheetTrigger asChild>
                        <Button>
                            <Plus className="mr-1.5 size-4" strokeWidth={1.75} />
                            New lead
                        </Button>
                    </SheetTrigger>
                    <SheetContent>
                        <SheetHeader>
                            <SheetTitle>New lead</SheetTitle>
                            <SheetDescription>
                                A name is enough, with an email or phone if you have one
                            </SheetDescription>
                        </SheetHeader>
                        <div className="mt-4 space-y-3">
                            <div className="space-y-1.5">
                                <Label htmlFor="lead-name">Name</Label>
                                <Input
                                    id="lead-name"
                                    value={name}
                                    onChange={(event) => setName(event.target.value)}
                                    placeholder="Priya Raman"
                                />
                            </div>
                            <div className="space-y-1.5">
                                <Label htmlFor="lead-email">Email</Label>
                                <Input
                                    id="lead-email"
                                    type="email"
                                    value={email}
                                    onChange={(event) => setEmail(event.target.value)}
                                    placeholder="priya@example.com"
                                />
                            </div>
                            <div className="space-y-1.5">
                                <Label htmlFor="lead-phone">Phone</Label>
                                <Input
                                    id="lead-phone"
                                    value={phone}
                                    onChange={(event) => setPhone(event.target.value)}
                                    placeholder="+91 98400 00000"
                                />
                            </div>
                            <Button onClick={submit} disabled={!name.trim() || createLead.isPending}>
                                {createLead.isPending ? 'Saving…' : 'Save lead'}
                            </Button>
                        </div>
                    </SheetContent>
                </Sheet>
            </div>

            <div className="flex flex-wrap items-end gap-2">
                <Input
                    aria-label="Search leads"
                    placeholder="Search by name, email or phone"
                    value={search}
                    onChange={(event) => {
                        setSearch(event.target.value);
                        setPage(1);
                    }}
                    className="max-w-sm"
                />
                <div className="space-y-1.5">
                    <label className="text-[11px] text-ink-3" htmlFor="lead-status">
                        Status
                    </label>
                    <Select
                        value={status}
                        onValueChange={(value) => {
                            setStatus(value);
                            setPage(1);
                        }}
                    >
                        <SelectTrigger id="lead-status" className="h-8 w-40 text-[12px]">
                            <SelectValue />
                        </SelectTrigger>
                        <SelectContent>
                            <SelectItem value="all">Any status</SelectItem>
                            <SelectItem value="new">New</SelectItem>
                            <SelectItem value="contacted">Contacted</SelectItem>
                            <SelectItem value="qualified">Qualified</SelectItem>
                            <SelectItem value="converted">Converted</SelectItem>
                        </SelectContent>
                    </Select>
                </div>
                <div className="space-y-1.5">
                    <label className="text-[11px] text-ink-3" htmlFor="lead-owner">
                        Owner
                    </label>
                    <Select
                        value={owner}
                        onValueChange={(value) => {
                            setOwner(value);
                            setPage(1);
                        }}
                    >
                        <SelectTrigger id="lead-owner" className="h-8 w-40 text-[12px]">
                            <SelectValue />
                        </SelectTrigger>
                        <SelectContent>
                            <SelectItem value="any">Any owner</SelectItem>
                            <SelectItem value="unowned">Nobody yet</SelectItem>
                        </SelectContent>
                    </Select>
                </div>
                <SavedViewsBar
                    entity="leads"
                    filters={currentFilters}
                    onApply={(filters) => {
                        setSearch(typeof filters.q === 'string' ? filters.q : '');
                        const saved = Array.isArray(filters.statuses) ? filters.statuses : [];
                        setStatus(typeof saved[0] === 'string' ? saved[0] : 'all');
                        setOwner(filters.unowned === true ? 'unowned' : 'any');
                        setPage(1);
                    }}
                />
            </div>

            <ListState
                status={state}
                noun="leads"
                emptyTitle="No leads yet"
                emptyBody="A lead is someone who has not bought yet. Add one, and convert it when they are ready."
                error={error}
                onRetry={() => refetch()}
            >
                {/* At 640 the table's last column - the only action on a lead -
                    was past the right edge with nothing saying so, which showed
                    leads you could not act on. Below md the rows are cards with
                    the action beside the name; above it, the table as before. */}
                {narrow ? <ul className="divide-y divide-line" aria-label="Leads">
                    {leads.map((lead) => (
                        <li key={lead.id} className="flex items-start justify-between gap-3 px-4 py-3">
                            <div className="min-w-0">
                                <div className="truncate font-medium text-ink">{lead.name}</div>
                                <div className="truncate text-micro text-ink-3">
                                    {lead.phone ?? lead.email ?? 'No contact details'}
                                </div>
                                <div className="mt-0.5 text-micro capitalize text-ink-4">
                                    {lead.status}
                                    {lead.owner_id === null ? ' · unowned' : ''}
                                </div>
                            </div>
                            <div className="flex shrink-0 items-center gap-1.5">
                                <Button
                                    variant="ghost"
                                    size="sm"
                                    onClick={() => setTrailFor(lead.id)}
                                    aria-label={`Trail for ${lead.name}`}
                                >
                                    <History className="size-4" strokeWidth={1.75} />
                                </Button>
                                {lead.status === 'converted' ? (
                                    <span className="self-center text-caption text-ink-4">Converted</span>
                                ) : (
                                    <Button
                                        variant="outline"
                                        size="sm"
                                        onClick={() => setConfirmFor(lead)}
                                        disabled={convertLead.isPending}
                                    >
                                        Convert
                                        <ArrowRight className="ml-1 size-3.5" strokeWidth={1.75} />
                                    </Button>
                                )}
                            </div>
                        </li>
                    ))}
                </ul> : null}

                {narrow ? null : <Table>
                    <TableHeader>
                        <TableRow>
                            <TableHead>Name</TableHead>
                            <TableHead>Email</TableHead>
                            <TableHead>Phone</TableHead>
                            <TableHead>Status</TableHead>
                            <TableHead className="text-right">Actions</TableHead>
                        </TableRow>
                    </TableHeader>
                    <TableBody>
                        {leads.map((lead) => (
                            <TableRow key={lead.id} data-testid={`lead-row-${lead.id}`}>
                                <TableCell className="font-medium text-ink">{lead.name}</TableCell>
                                <TableCell className="text-ink-3">{lead.email ?? '—'}</TableCell>
                                <TableCell className="text-ink-3">{lead.phone ?? '—'}</TableCell>
                                <TableCell className="capitalize text-ink-2">
                                    {lead.status}
                                    {lead.owner_id === null ? (
                                        <span className="ml-1.5 rounded border border-line bg-surface px-1.5 py-0.5 text-micro normal-case text-ink-3">
                                            unowned
                                        </span>
                                    ) : null}
                                </TableCell>
                                <TableCell className="text-right">
                                    <div className="flex justify-end gap-1.5">
                                        <Button
                                            variant="ghost"
                                            size="sm"
                                            onClick={() => setTrailFor(lead.id)}
                                            aria-label={`Trail for ${lead.name}`}
                                        >
                                            <History className="size-4" strokeWidth={1.75} />
                                        </Button>
                                        {lead.status === 'converted' ? (
                                            <span className="self-center text-caption text-ink-4">Converted</span>
                                        ) : (
                                            <Button
                                                variant="outline"
                                                size="sm"
                                                onClick={() => setConfirmFor(lead)}
                                                disabled={convertLead.isPending}
                                            >
                                                Convert
                                                <ArrowRight className="ml-1 size-3.5" strokeWidth={1.75} />
                                            </Button>
                                        )}
                                    </div>
                                </TableCell>
                            </TableRow>
                        ))}
                    </TableBody>
                </Table>}
                <Pagination
                    page={page}
                    pageSize={pageSize}
                    total={total}
                    noun="leads"
                    onPageChange={setPage}
                    onPageSizeChange={() => setPage(1)}
                />
            </ListState>

            <Dialog
                open={confirmFor !== null}
                onOpenChange={(open) => {
                    if (!open) {
                        setConfirmFor(null);
                        setDealValue('');
                    }
                }}
            >
                <DialogContent>
                    <DialogHeader>
                        <DialogTitle>Convert {confirmFor?.name} to a deal?</DialogTitle>
                        <DialogDescription>
                            Marks it converted and opens a deal, and the lead keeps its history
                        </DialogDescription>
                    </DialogHeader>
                    <div className="space-y-1.5 py-2">
                        <Label htmlFor="deal-value">Deal value</Label>
                        <Input
                            id="deal-value"
                            inputMode="decimal"
                            placeholder="0.00"
                            value={dealValue}
                            onChange={(event) => setDealValue(event.target.value)}
                        />
                        <p className="text-caption text-ink-4">
                            An estimate is enough, and it is where the deal starts
                        </p>
                    </div>
                    <DialogFooter>
                        <Button variant="outline" onClick={() => setConfirmFor(null)}>
                            Keep as a lead
                        </Button>
                        <Button
                            onClick={() => confirmFor && convert(confirmFor)}
                            disabled={convertLead.isPending}
                        >
                            {convertLead.isPending ? 'Converting…' : 'Convert to deal'}
                        </Button>
                    </DialogFooter>
                </DialogContent>
            </Dialog>

            <Sheet
                open={trailFor !== null}
                onOpenChange={(open) => {
                    if (open) return;
                    setTrailFor(null);
                    // Closing the trail drops ?lead=, so the URL stops claiming
                    // to point at something that is no longer open.
                    if (searchParams.get('lead')) {
                        const next = new URLSearchParams(searchParams);
                        next.delete('lead');
                        setSearchParams(next, { replace: true });
                    }
                }}
            >
                <SheetContent>
                    <SheetHeader>
                        <SheetTitle>What happened to this lead</SheetTitle>
                        <SheetDescription>
                            Every row here was written by the change that caused it
                        </SheetDescription>
                    </SheetHeader>
                    <div className="mt-4 space-y-2">
                        {trail.isLoading ? <p className="text-body text-ink-3">Loading…</p> : null}
                        {(trail.data ?? []).length === 0 && !trail.isLoading ? (
                            <p className="text-body text-ink-3">Nothing has happened to this lead yet.</p>
                        ) : null}
                        {(trail.data ?? []).map((row) => (
                            <div key={row.id} className="rounded-sm border border-line p-2.5">
                                <p className="text-body text-ink">{describe(row)}</p>
                                <p className="text-caption text-ink-4">{new Date(row.created_at).toLocaleString()}</p>
                            </div>
                        ))}
                    </div>
                </SheetContent>
            </Sheet>
        </div>
    );
}

/*
  What happened, in words a person reads rather than a table.

  The trail used to print "Deal · delete", which is a row an engineer can read
  and a person cannot: it says nothing about why the conversion's deal is no
  longer there. The fallback keeps an unmapped action visible rather than blank.
*/
function describe(row: LeadTimelineRow): string {
  const deleted = (row.changes as { deleted?: { converted_from_lead?: boolean } } | null | undefined)?.deleted;
  switch (`${row.entity}:${row.action}`) {
    case 'Lead:create':
      return 'Lead added';
    case 'Lead:convert':
      return 'Converted to a deal';
    case 'Lead:converted_with_extra_deals':
      return 'More than one deal is linked to this lead';
    case 'Deal:create':
      return 'Deal opened';
    case 'Deal:update':
      return 'Deal changed';
    case 'Deal:reopen':
      return 'Deal reopened';
    case 'Deal:delete':
      return deleted?.converted_from_lead
        ? 'The deal this lead converted into was deleted'
        : 'A deal on this lead was deleted';
    default:
      return `${row.entity} ${row.action}`;
  }
}

export default Leads;
