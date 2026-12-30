import { useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { ContactDrawer } from '@/components/contacts/ContactDrawer';
import { useContacts, type ContactSort } from '@/hooks/useContacts';
import { useWorkspaceTags } from '@/hooks/useTags';
import { ContactsBulkBar } from '@/components/contacts/ContactsBulkBar';
import { useAuth } from '@/hooks/useAuth';
import type { SortingState } from '@tanstack/react-table';
import { DEFAULT_PAGE_SIZE } from '@/lib/pagination';
import { ListState } from '@/components/ui/list-state';
import { Pagination } from '@/components/ui/pagination';
import { useCreateContact } from '@/hooks/useCreateContact';
import { ContactsTable } from '@/components/contacts/ContactsTable';
import { Plus } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { ExportButton } from '@/components/export/ExportButton';
import { PageHeader } from '@/components/layout/PageHeader';
import { SavedViewsBar } from '@/components/ui/saved-views-bar';
import { contactExportFilters } from '@/lib/exportFilters';
import { Sheet, SheetContent, SheetHeader, SheetTitle, SheetTrigger, SheetDescription } from "@/components/ui/sheet";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { RoleGuard } from "@/components/auth/RoleGuard";
import { WRITERS } from '@/lib/roles';

export function Contacts() {
    // ?contact=<id> opens that contact, so a link to one record is shareable
    // and the back button returns to the list.
    const [searchParams, setSearchParams] = useSearchParams();
    const focusParam = searchParams.get('contact');
    const focusId = focusParam && /^\d+$/.test(focusParam) ? Number(focusParam) : null;
    const openContact = (id: number) => {
        const next = new URLSearchParams(searchParams);
        next.set('contact', String(id));
        setSearchParams(next);
    };
    const closeContact = () => {
        const next = new URLSearchParams(searchParams);
        next.delete('contact');
        setSearchParams(next, { replace: true });
    };
    useEffect(() => {
        // A malformed parameter is not a contact; drop it rather than leaving a
        // URL that claims to point at something.
        if (focusParam && focusId === null) closeContact();
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [focusParam]);

    const [page, setPage] = useState(1);
    const [pageSize, setPageSize] = useState(DEFAULT_PAGE_SIZE);
    const [search, setSearch] = useState('');
    // What the server is actually asked for. Typing updates `search`; this
    // follows 250ms after the last keystroke, so a five letter name is one
    // request instead of five - the same rule CommandSearch already used.
    const [debouncedSearch, setDebouncedSearch] = useState('');
    useEffect(() => {
        const timer = setTimeout(() => setDebouncedSearch(search.trim()), 250);
        return () => clearTimeout(timer);
    }, [search]);
    // The order is the workspace's, not the page's: it goes to the server with
    // the query. Default is newest first, which is what the list has always
    // shown before anyone touches a header.
    const [sorting, setSorting] = useState<SortingState>([{ id: 'created_at', desc: true }]);
    const sort = {
        id: (sorting[0]?.id ?? 'created_at') as ContactSort['id'],
        desc: sorting[0]?.desc ?? true,
    };
    // The label the list is narrowed to, if any. Part of the server query for the
    // same reason the search is: filtering the loaded page answers a different
    // question than the one the header asks.
    const [tagId, setTagId] = useState<number | null>(null);
    // Which rows the person has ticked. Cleared when the list changes underneath
    // them, because a selection of ids that are no longer on the page is a bar
    // that acts on rows nobody can see.
    const [selectedIds, setSelectedIds] = useState<number[]>([]);
    const { user } = useAuth();
    const { data: workspaceTags = [] } = useWorkspaceTags();
    const { data, isLoading, isError, error, isFetching, refetch } = useContacts(
        page,
        pageSize,
        debouncedSearch,
        sort,
        tagId,
    );
    const createContact = useCreateContact();

    const contacts = data?.items ?? [];
    const total = data?.total ?? 0;
    const status = isLoading ? 'loading' : isError ? 'error' : contacts.length === 0 ? 'empty' : 'ready';

    const [sheetOpen, setSheetOpen] = useState(false);
    const [name, setName] = useState('');
    const [email, setEmail] = useState('');
    const [phone, setPhone] = useState('');

    // ?phone= comes from a thread whose number nobody has saved: the inbox
    // offers to add them, and this is where that offer lands with the number
    // already typed. The parameter is consumed once and then dropped, so a
    // reload does not reopen a form somebody closed.
    const phoneParam = searchParams.get('phone');
    useEffect(() => {
        if (!phoneParam) return;
        setPhone(phoneParam);
        setSheetOpen(true);
        const next = new URLSearchParams(searchParams);
        next.delete('phone');
        setSearchParams(next, { replace: true });
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [phoneParam]);

    const handleSubmit = async () => {
        if (!name.trim()) return;

        try {
            await createContact.mutateAsync({
                name: name.trim(),
                email: email.trim() || undefined,
                phone: phone.trim() || undefined,
            });
            setName('');
            setEmail('');
            setPhone('');
            setSheetOpen(false);
        } catch {
            // Handled globally
        }
    };

    return (
        <div className="flex-1 space-y-8 max-w-7xl mx-auto w-full px-8 py-8">
            <PageHeader
              title="Contacts Directory"
              description="Manage all your external customers and partners."
              actions={
                <>
                    <ExportButton kind="contacts" filters={contactExportFilters(debouncedSearch)} />
                <RoleGuard allowedRoles={WRITERS}>
                    <Sheet open={sheetOpen} onOpenChange={setSheetOpen}>
                        <SheetTrigger asChild>
                            <Button className="bg-ink text-white hover:bg-slate-800 rounded-sm shadow-none cursor-pointer">
                                <Plus className="w-4 h-4" /> New Contact
                            </Button>
                        </SheetTrigger>
                    <SheetContent side="right" className="w-[400px] sm:max-w-md bg-panel border-l border-line p-8">
                        <SheetHeader className="mb-8">
                            <SheetTitle className="text-xl font-bold tracking-tight text-ink">New Contact</SheetTitle>
                            <SheetDescription className="hidden">Form details</SheetDescription>
                        </SheetHeader>
                        <div className="space-y-6 mt-4">
                            <div className="space-y-2">
                                <Label htmlFor="contact-name" className="text-[10px] font-bold text-ink-3 block">Full Name *</Label>
                                <Input
                                    id="contact-name"
                                    placeholder="John Doe"
                                    value={name}
                                    onChange={(e) => setName(e.target.value)}
                                    className="w-full bg-[#f3f3f3] border-none border-b-2 border-transparent focus-visible:border-zinc-900 focus-visible:ring-0 transition-all px-4 py-6 text-sm font-medium rounded-none shadow-none text-ink"
                                />
                            </div>
                            <div className="space-y-2">
                                <Label htmlFor="contact-email" className="text-[10px] font-bold text-ink-3 block">Email Address</Label>
                                <Input
                                    id="contact-email"
                                    placeholder="john@example.com"
                                    type="email"
                                    value={email}
                                    onChange={(e) => setEmail(e.target.value)}
                                    className="w-full bg-[#f3f3f3] border-none border-b-2 border-transparent focus-visible:border-zinc-900 focus-visible:ring-0 transition-all px-4 py-6 text-sm font-medium rounded-none shadow-none text-ink"
                                />
                            </div>
                            <div className="space-y-2">
                                <Label htmlFor="contact-phone" className="text-[10px] font-bold text-ink-3 block">Phone Number</Label>
                                <Input
                                    id="contact-phone"
                                    placeholder="+14155552671"
                                    type="tel"
                                    value={phone}
                                    onChange={(e) => setPhone(e.target.value)}
                                    className="w-full bg-[#f3f3f3] border-none border-b-2 border-transparent focus-visible:border-zinc-900 focus-visible:ring-0 transition-all px-4 py-6 text-sm font-medium rounded-none shadow-none text-ink"
                                />
                            </div>
                            <div className="pt-8">
                                <Button
                                    onClick={handleSubmit}
                                    disabled={createContact.isPending || !name.trim()}
                                    className="w-full py-6 bg-ink hover:bg-ink/90 text-white text-xs font-bold uppercase tracking-[0.2em] transition-all rounded-sm shadow-none cursor-pointer disabled:opacity-50"
                                >
                                    {createContact.isPending ? 'Creating...' : 'Create Contact'}
                                </Button>
                            </div>
                        </div>
                    </SheetContent>
                </Sheet>
                </RoleGuard>
                </>
              }
            />

            <SavedViewsBar
                entity="contacts"
                filters={{
                    ...(debouncedSearch ? { q: debouncedSearch } : {}),
                    sort,
                    order: sort.desc ? 'desc' : 'asc',
                }}
                onApply={(filters) => {
                    setSearch(typeof filters.q === 'string' ? filters.q : '');
                    const sortId = typeof filters.sort === 'string' ? filters.sort : 'created_at';
                    const desc = filters.order !== 'asc';
                    setSorting([{ id: sortId, desc }]);
                    setPage(1);
                }}
            />

            <div className="flex min-h-[500px] flex-col overflow-hidden rounded-md border border-line bg-panel shadow-e1">
                <ListState
                    status={status}
                    noun="contacts"
                    error={error}
                    onRetry={() => refetch()}
                    retrying={isFetching}
                    rows={6}
                    className="flex-1 justify-center"
                    emptyTitle={total > 0 ? 'No contacts on this page' : 'No contacts yet'}
                    emptyBody={
                        total > 0
                            ? 'This page is past the end of the list. Go back to the first page to see them.'
                            : 'Contacts appear here when you add one, import a list, or a message arrives from someone new.'
                    }
                    emptyAction={
                        total > 0 ? (
                            <Button variant="outline" size="sm" onClick={() => setPage(1)}>
                                Back to first page
                            </Button>
                        ) : (
                            <Button variant="outline" size="sm" onClick={() => setSheetOpen(true)}>
                                <Plus className="w-3.5 h-3.5" /> Add your first contact
                            </Button>
                        )
                    }
                >
                    {selectedIds.length > 0 ? (
                        <ContactsBulkBar
                            contactIds={selectedIds}
                            userId={user?.id ?? 0}
                            onDone={() => setSelectedIds([])}
                        />
                    ) : null}
                    <ContactsTable
                        contacts={contacts}
                        selectedIds={selectedIds}
                        onSelectedChange={setSelectedIds}
                        onRowClick={(contact) => openContact(contact.id)}
                        search={search}
                        onSearchChange={(value) => {
                            setSearch(value);
                            // A new search starts at the first page of its own results.
                            setPage(1);
                        }}
                        tags={workspaceTags}
                        tagId={tagId}
                        onTagChange={(next) => {
                            setTagId(next);
                            setPage(1);
                        }}
                        sorting={sorting}
                        onSortingChange={(updater) => {
                            // Sorting reorders the whole workspace, so page 3 of
                            // the old order is not page 3 of the new one.
                            setSorting((previous) =>
                                typeof updater === 'function' ? updater(previous) : updater,
                            );
                            setPage(1);
                        }}
                    />
                </ListState>
                {!isError && total > 0 ? (
                    <Pagination
                        page={page}
                        pageSize={pageSize}
                        total={total}
                        noun="contacts"
                        onPageChange={setPage}
                        onPageSizeChange={(size) => { setPageSize(size); setPage(1); }}
                        isLoading={isFetching}
                    />
                ) : null}
            </div>
            <ContactDrawer contactId={focusId} onClose={closeContact} />
        </div>
    );
}
