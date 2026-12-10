import { useEffect, useState, useMemo } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import api from '@/lib/api';
import { ExportButton } from '@/components/export/ExportButton';
import { useLeads } from '@/hooks/useLeads';
import { DEFAULT_PAGE_SIZE } from '@/lib/pagination';
import { ListState } from '@/components/ui/list-state';
import { Pagination } from '@/components/ui/pagination';
import { useCreateLead } from '@/hooks/useCreateLead';
import { LeadOut } from '@/types/crm';
import { KanbanView } from '@/components/pipeline/KanbanView';
import { ListView } from '@/components/pipeline/ListView';
import { LeadDrawer } from '@/components/pipeline/LeadDrawer';
import { CsvImportWizard } from '@/components/pipeline/CsvImportWizard';
import { ContactPicker, PickedContact } from '@/components/contacts/ContactPicker';
import { LayoutGrid, List, Plus } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Sheet, SheetContent, SheetHeader, SheetTitle, SheetTrigger, SheetDescription } from "@/components/ui/sheet";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";

export default function Pipeline() {
    const [view, setView] = useState<'kanban' | 'list'>('kanban');
    const [selectedLead, setSelectedLead] = useState<LeadOut | null>(null);
    const [isDrawerOpen, setIsDrawerOpen] = useState(false);

    // ?lead=<id> opens that lead, so a link to one record is shareable and the
    // back button returns to the pipeline.
    const [searchParams, setSearchParams] = useSearchParams();
    const focusParam = searchParams.get('lead');
    const focusId = focusParam && /^\d+$/.test(focusParam) ? Number(focusParam) : null;
    const setLeadParam = (id: number | null, replace = false) => {
        const next = new URLSearchParams(searchParams);
        if (id === null) next.delete('lead');
        else next.set('lead', String(id));
        setSearchParams(next, { replace });
    };
    useEffect(() => {
        if (focusParam && focusId === null) setLeadParam(null, true);
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [focusParam]);

    // The id in the URL is untrusted: it can be stale, or belong to another
    // workspace. A 404 is reported, never an empty drawer.
    const focusLead = useQuery({
        queryKey: ['lead', focusId],
        queryFn: async () => (await api.get(`/leads/${focusId}`)).data as LeadOut,
        enabled: focusId !== null,
        retry: false,
    });
    const focusMissing =
        focusId !== null &&
        focusLead.isError &&
        (focusLead.error as { response?: { status?: number } })?.response?.status === 404;
    useEffect(() => {
        if (focusLead.data) {
            setSelectedLead(focusLead.data);
            setIsDrawerOpen(true);
        }
    }, [focusLead.data]);

    const [statusFilter, setStatusFilter] = useState<string>('all');
    const [dateFilter, setDateFilter] = useState<string>('all');

    const statuses = statusFilter === 'all' ? undefined : [statusFilter];
    const changeFilter = (setter: (v: string) => void) => (value: string) => {
        setter(value);
        setPage(1);
    };

    const createdAfter = useMemo(() => {
        if (dateFilter === '7days') return new Date(Date.now() - 7 * 24 * 60 * 60 * 1000).toISOString();
        if (dateFilter === '30days') return new Date(Date.now() - 30 * 24 * 60 * 60 * 1000).toISOString();
        return undefined;
    }, [dateFilter]);

    const [page, setPage] = useState(1);
    const [pageSize, setPageSize] = useState(DEFAULT_PAGE_SIZE);
    const { data, isLoading, isError, error, isFetching, refetch } = useLeads(
        page,
        pageSize,
        statuses,
        undefined,
        createdAfter
    );
    const leads = data?.items ?? [];
    const total = data?.total ?? 0;
    const status = isLoading ? 'loading' : isError ? 'error' : leads.length === 0 ? 'empty' : 'ready';
    const hasFilters = statusFilter !== 'all' || dateFilter !== 'all';
    const createLead = useCreateLead();

    const [sheetOpen, setSheetOpen] = useState(false);
    const [name, setName] = useState('');
    const [email, setEmail] = useState('');
    const [phone, setPhone] = useState('');
    // Optional on purpose: a lead with no contact is a normal lead, and the
    // form says so rather than demanding a link nobody has.
    const [contact, setContact] = useState<PickedContact | null>(null);

    const handleLeadClick = (lead: LeadOut) => {
        setSelectedLead(lead);
        setIsDrawerOpen(true);
        setLeadParam(lead.id);
    };

    const closeDrawer = () => {
        setIsDrawerOpen(false);
        setLeadParam(null, true);
        setTimeout(() => setSelectedLead(null), 300);
    };

    const handleSubmit = async () => {
        if (!name.trim()) return;

        try {
            await createLead.mutateAsync({
                name: name.trim(),
                email: email.trim() || undefined,
                phone: phone.trim() || undefined,
                contact_id: contact?.id,
            });
            setName('');
            setEmail('');
            setPhone('');
            setContact(null);
            setSheetOpen(false);
        } catch {
            // Handled globally
        }
    };

    return (
        <div className="flex flex-col h-[calc(100vh-64px)] overflow-hidden px-8 pt-8 animate-in fade-in duration-500">

            {/* A link that points at a lead this workspace does not have says so,
                instead of opening a drawer with nothing in it. */}
            {focusMissing && (
                <div role="alert" className="mx-1 mb-3 flex items-center gap-2 rounded-sm border border-risk/40 bg-risk-quiet px-3 py-2">
                    <span className="text-body text-ink">That lead is not in this workspace. The link may be out of date.</span>
                    <Button variant="outline" size="sm" className="ml-auto" onClick={() => setLeadParam(null, true)}>
                        Dismiss
                    </Button>
                </div>
            )}

            {/* Header */}
            <div className="flex items-center justify-between shrink-0 mb-8">
                <h1 className="text-2xl font-semibold text-ink tracking-tight">Sales Pipeline</h1>

                <div className="flex items-center gap-4">
                    <div className="flex items-center gap-2">
                        <Select value={statusFilter} onValueChange={changeFilter(setStatusFilter)}>
                            <SelectTrigger className="h-8 w-[130px] bg-panel border-line text-ink-2 text-xs shadow-e1">
                                <SelectValue placeholder="All Statuses" />
                            </SelectTrigger>
                            <SelectContent>
                                <SelectItem value="all">All Statuses</SelectItem>
                                <SelectItem value="new">New</SelectItem>
                                <SelectItem value="contacted">Contacted</SelectItem>
                                <SelectItem value="qualified">Qualified</SelectItem>
                                <SelectItem value="converted">Converted</SelectItem>
                            </SelectContent>
                        </Select>
                        <Select value={dateFilter} onValueChange={changeFilter(setDateFilter)}>
                            <SelectTrigger className="h-8 w-[120px] bg-panel border-line text-ink-2 text-xs shadow-e1">
                                <SelectValue placeholder="Any Time" />
                            </SelectTrigger>
                            <SelectContent>
                                <SelectItem value="all">Any Time</SelectItem>
                                <SelectItem value="7days">Last 7 Days</SelectItem>
                                <SelectItem value="30days">Last 30 Days</SelectItem>
                            </SelectContent>
                        </Select>
                    </div>

                    <div className="flex items-center bg-panel rounded-sm p-1 shadow-e1 border border-line">
                        <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => setView('kanban')}
                            className={`h-8 px-3 rounded-md transition-all shadow-none ${view === 'kanban' ? 'bg-sunken text-ink' : 'text-ink-3 hover:text-ink-2'}`}
                        >
                            <LayoutGrid className="w-4 h-4 mr-2" />
                            Board
                        </Button>
                        <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => setView('list')}
                            className={`h-8 px-3 rounded-md transition-all shadow-none ${view === 'list' ? 'bg-sunken text-ink' : 'text-ink-3 hover:text-ink-2'}`}
                        >
                            <List className="w-4 h-4 mr-2" />
                            List
                        </Button>
                    </div>
                    <ExportButton
                        path="/leads/export"
                        params={{
                            statuses: statusFilter === 'all' ? undefined : statusFilter,
                            created_after: createdAfter,
                        }}
                    />
                    <CsvImportWizard />
                    <Sheet open={sheetOpen} onOpenChange={setSheetOpen}>
                        <SheetTrigger asChild>
                            <Button className="bg-ink text-white hover:bg-slate-800 rounded-sm shadow-none cursor-pointer">
                                <Plus className="w-4 h-4 mr-2" /> New Lead
                            </Button>
                        </SheetTrigger>
                        <SheetContent side="right" className="w-[400px] sm:max-w-md bg-panel border-l border-line p-8">
                            <SheetHeader className="mb-8">
                                <SheetTitle className="text-xl font-bold tracking-tight text-ink">New Lead</SheetTitle>
                                <SheetDescription className="hidden">Form details</SheetDescription>
                            </SheetHeader>
                            <div className="space-y-6 mt-4">
                                <div className="space-y-2">
                                    <Label htmlFor="lead-name" className="text-[10px] font-bold text-ink-3 block">Full Name *</Label>
                                    <Input
                                        id="lead-name"
                                        placeholder="John Doe"
                                        value={name}
                                        onChange={(e) => setName(e.target.value)}
                                        className="w-full bg-[#f3f3f3] border-none border-b-2 border-transparent focus-visible:border-zinc-900 focus-visible:ring-0 transition-all px-4 py-6 text-sm font-medium rounded-none shadow-none text-ink"
                                    />
                                </div>
                                <div className="space-y-2">
                                    <Label htmlFor="lead-email" className="text-[10px] font-bold text-ink-3 block">Email Address</Label>
                                    <Input
                                        id="lead-email"
                                        placeholder="john@example.com"
                                        type="email"
                                        value={email}
                                        onChange={(e) => setEmail(e.target.value)}
                                        className="w-full bg-[#f3f3f3] border-none border-b-2 border-transparent focus-visible:border-zinc-900 focus-visible:ring-0 transition-all px-4 py-6 text-sm font-medium rounded-none shadow-none text-ink"
                                    />
                                </div>
                                <div className="space-y-2">
                                    <Label htmlFor="lead-phone" className="text-[10px] font-bold text-ink-3 block">Phone Number (Optional)</Label>
                                    <Input
                                        id="lead-phone"
                                        placeholder="+14155552671"
                                        type="tel"
                                        value={phone}
                                        onChange={(e) => setPhone(e.target.value)}
                                        className="w-full bg-[#f3f3f3] border-none border-b-2 border-transparent focus-visible:border-zinc-900 focus-visible:ring-0 transition-all px-4 py-6 text-sm font-medium rounded-none shadow-none text-ink"
                                    />
                                </div>
                                <div className="space-y-2">
                                    <Label className="text-[10px] font-bold text-ink-3 block">Customer Contact (Optional)</Label>
                                    <ContactPicker
                                        value={contact}
                                        onChange={setContact}
                                        hint="Links this lead to an existing contact, so the deal can name the customer."
                                    />
                                </div>
                                <div className="pt-8">
                                    <Button
                                        onClick={handleSubmit}
                                        disabled={createLead.isPending || !name.trim()}
                                        className="w-full py-6 bg-ink hover:bg-ink/90 text-white text-xs font-bold uppercase tracking-[0.2em] transition-all rounded-sm shadow-none cursor-pointer disabled:opacity-50"
                                    >
                                        {createLead.isPending ? 'Creating...' : 'Create Lead'}
                                    </Button>
                                </div>
                            </div>
                        </SheetContent>
                    </Sheet>
                </div>
            </div>

            {/* Content Area */}
            <div className="flex-1 overflow-hidden flex flex-col min-h-0">
                <ListState
                    status={status}
                    noun="leads"
                    error={error}
                    onRetry={() => refetch()}
                    retrying={isFetching}
                    rows={4}
                    className="m-1"
                    emptyTitle={hasFilters ? 'No leads match these filters' : 'No leads yet'}
                    emptyBody={
                        hasFilters
                            ? 'Widen the stage or date filter to see more of the pipeline.'
                            : 'Leads appear here when you add one, import a CSV, or a form fills.'
                    }
                    emptyAction={
                        hasFilters ? (
                            <Button
                                variant="outline"
                                size="sm"
                                onClick={() => {
                                    setStatusFilter('all');
                                    setDateFilter('all');
                                    setPage(1);
                                }}
                            >
                                Clear filters
                            </Button>
                        ) : (
                            <Button variant="outline" size="sm" onClick={() => setSheetOpen(true)}>
                                <Plus className="mr-1.5 w-3.5 h-3.5" /> Add your first lead
                            </Button>
                        )
                    }
                >
                    <div className="flex-1 overflow-y-auto">
                        {view === 'kanban' ? (
                            <KanbanView leads={leads} onLeadClick={handleLeadClick} />
                        ) : (
                            <ListView leads={leads} onLeadClick={handleLeadClick} />
                        )}
                    </div>
                </ListState>
                {!isError && total > 0 ? (
                    <Pagination
                        page={page}
                        pageSize={pageSize}
                        total={total}
                        noun="leads"
                        onPageChange={setPage}
                        onPageSizeChange={(size) => { setPageSize(size); setPage(1); }}
                        isLoading={isFetching}
                    />
                ) : null}
            </div>

            <LeadDrawer
                lead={selectedLead}
                isOpen={isDrawerOpen}
                onClose={closeDrawer}
                onLeadUpdate={(updatedLead) => setSelectedLead(updatedLead)}
            />
        </div>
    );
}
