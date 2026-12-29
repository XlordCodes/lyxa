import { useState, useMemo } from 'react';
import {
    useReactTable,
    getCoreRowModel,
    getSortedRowModel,
    getFilteredRowModel,
    type ColumnDef,
    type OnChangeFn,
    type SortingState,
    flexRender,
} from '@tanstack/react-table';
import { ContactOut } from '@/types/crm';
import { Input } from '@/components/ui/input';
import { Search, ArrowUpDown, ArrowUp, ArrowDown } from 'lucide-react';
import { format } from 'date-fns';
import { EmptyState } from '@/components/ui/empty-state';
import { Checkbox } from '@/components/ui/checkbox';
import {
    Table,
    TableBody,
    TableCell,
    TableHead,
    TableHeader,
    TableRow,
} from '@/components/ui/table';

interface ContactsTableProps {
    contacts: ContactOut[];
    onRowClick?: (contact: ContactOut) => void;
    /** When the page owns the search, it queries the server instead of filtering a page. */
    search?: string;
    onSearchChange?: (value: string) => void;
    /**
     * When the page owns the rows, it also owns the order: the header asks the
     * server to sort the workspace, because sorting the loaded page answers a
     * workspace question with a page answer.
     */
    sorting?: SortingState;
    onSortingChange?: OnChangeFn<SortingState>;
    /**
     * The workspace's labels, and the one the list is narrowed to. Passed down
     * only by the page that owns the query: a table showing a fixed set of rows
     * has nothing to filter on the server.
     */
    tags?: { id: number; name: string; count: number }[];
    tagId?: number | null;
    onTagChange?: (tagId: number | null) => void;
    /**
     * Row selection, when the page owns a bulk action. The table draws the boxes
     * and reports the ids; what happens to them is the page's business.
     */
    selectedIds?: number[];
    onSelectedChange?: (ids: number[]) => void;
}

/*
  Contacts table, per DESIGN.md section 7.
  44px rows, hairline dividers, no vertical rules, no zebra, header at label
  size in ink-3 with no fill, numbers and dates tabular.
*/
/**
 * The arrow on a sortable column.
 *
 * Two arrows mean "sortable but not sorted", one arrow means which way it is
 * sorted. Drawn at 14px, the size the deals table already uses: at 12px the pair
 * is indistinguishable from two characters in a screenshot, which is how this
 * was first reported.
 */
/**
 * What a column header should announce about sorting.
 *
 * aria-sort is only valid on a column header, so it belongs on the th and not on
 * the button inside it. "none" says sortable and unsorted, which is the state a
 * screen reader needs to hear before anyone has clicked.
 */
function sortStateOf(column: {
    getCanSort: () => boolean;
    getIsSorted: () => 'asc' | 'desc' | false;
    columnDef: { meta?: { sortable?: boolean } };
}) {
    // Only the columns whose header is a sort button. TanStack can sort any
    // column with an accessor, so asking getCanSort() alone would put
    // aria-sort="none" on Email, which has no control to click.
    if (!column.columnDef.meta?.sortable) return undefined;
    if (!column.getCanSort()) return undefined;
    const state = column.getIsSorted();
    if (state === 'asc') return 'ascending' as const;
    if (state === 'desc') return 'descending' as const;
    return 'none' as const;
}

function SortIcon({ state }: { state: 'asc' | 'desc' | false }) {
    const className = "size-3.5 shrink-0";
    if (state === 'asc') return <ArrowUp className={className} strokeWidth={1.5} aria-hidden="true" />;
    if (state === 'desc') return <ArrowDown className={className} strokeWidth={1.5} aria-hidden="true" />;
    return <ArrowUpDown className={className} strokeWidth={1.5} aria-hidden="true" />;
}

export function ContactsTable({
    contacts,
    onRowClick,
    search,
    onSearchChange,
    sorting: controlledSorting,
    onSortingChange,
    tags = [],
    tagId = null,
    onTagChange,
    selectedIds,
    onSelectedChange,
}: ContactsTableProps) {
    const [localSorting, setLocalSorting] = useState<SortingState>([]);
    const serverSorted = onSortingChange !== undefined;
    const sorting = controlledSorting ?? localSorting;
    const setSorting = onSortingChange ?? setLocalSorting;
    const [localFilter, setLocalFilter] = useState('');
    // Server search wins when the page passes one down: the rows here are
    // already the matches, so filtering them again would hide results.
    const controlled = onSearchChange !== undefined;
    const globalFilter = controlled ? (search ?? '') : localFilter;
    const setGlobalFilter = controlled ? onSearchChange : setLocalFilter;

    const columns = useMemo<ColumnDef<ContactOut>[]>(() => [
        {
            accessorKey: 'name',
            meta: { sortable: true },
            header: ({ column }) => (
                <button
                    className="tap-24 flex cursor-pointer items-center gap-1 transition-colors duration-1 ease-standard hover:text-ink"
                    onClick={() => column.toggleSorting(column.getIsSorted() === 'asc')}
                >
                    Name
                    <SortIcon state={column.getIsSorted()} />
                </button>
            ),
            cell: ({ row }) => (
                <span className="text-body font-medium text-ink">{row.original.name}</span>
            ),
        },
        {
            accessorKey: 'email',
            header: 'Email',
            cell: ({ row }) => (
                <span className="text-body text-ink-2">{row.original.email || '—'}</span>
            ),
        },
        {
            accessorKey: 'phone',
            header: 'Phone',
            cell: ({ row }) => (
                <span className="font-mono text-[12px] text-ink-2">{row.original.phone || '—'}</span>
            ),
        },
        {
            accessorKey: 'created_at',
            meta: { sortable: true },
            header: ({ column }) => (
                <button
                    className="tap-24 flex cursor-pointer items-center gap-1 transition-colors duration-1 ease-standard hover:text-ink"
                    onClick={() => column.toggleSorting(column.getIsSorted() === 'asc')}
                >
                    Created
                    <SortIcon state={column.getIsSorted()} />
                </button>
            ),
            cell: ({ row }) => (
                <span className="text-body text-ink-2">{format(new Date(row.original.created_at), 'd MMM yyyy')}</span>
            ),
        },
    ], []);

    const table = useReactTable({
        data: contacts,
        columns,
        // With a server search the rows are already the matches, so the client
        // filter stays out of the way rather than filtering them twice.
        state: { sorting, globalFilter: controlled ? '' : globalFilter },
        onSortingChange: setSorting,
        onGlobalFilterChange: setGlobalFilter,
        // With a server sort the rows arrive in the right order and sorting
        // them again here would only reorder the page the server chose.
        manualSorting: serverSorted,
        getCoreRowModel: getCoreRowModel(),
        getSortedRowModel: getSortedRowModel(),
        getFilteredRowModel: getFilteredRowModel(),
    });

    const hasRows = table.getRowModel().rows.length > 0;
    const isFiltered = globalFilter.trim().length > 0;

    // Selection, when the page asked for it. The boxes are the table's; what
    // happens to the ids is the page's.
    const selectable = onSelectedChange !== undefined;
    const selected = new Set(selectedIds ?? []);
    const pageIds = table.getRowModel().rows.map((row) => (row.original as ContactOut).id);
    const allOnPage = pageIds.length > 0 && pageIds.every((id) => selected.has(id));
    const toggle = (id: number) => {
        if (!onSelectedChange) return;
        const next = new Set(selected);
        if (next.has(id)) next.delete(id);
        else next.add(id);
        onSelectedChange([...next]);
    };
    const toggleAll = () => {
        if (!onSelectedChange) return;
        onSelectedChange(allOnPage ? [] : [...new Set([...selected, ...pageIds])]);
    };

    return (
        <div className="flex w-full flex-col">
            {/* Table controls */}
            <div className="flex items-center justify-between border-b border-line px-3.5 py-2.5">
                <div className="flex items-center gap-2">
                    <div className="relative w-[272px]">
                        <Search className="absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-ink-3" strokeWidth={1.5} />
                        <Input
                            placeholder="Search contacts"
                            value={globalFilter}
                            onChange={(e) => setGlobalFilter(e.target.value)}
                            className="h-8 pl-8"
                        />
                    </div>
                    {onTagChange ? (
                        <div>
                            <label htmlFor="contact-tag-filter" className="sr-only">
                                Only contacts with this tag
                            </label>
                            <select
                                id="contact-tag-filter"
                                className="h-8 rounded-sm border border-line bg-panel px-2 text-[13px] text-ink"
                                value={tagId ?? ''}
                                onChange={(e) => onTagChange(e.target.value ? Number(e.target.value) : null)}
                            >
                                <option value="">Every tag</option>
                                {tags.map((tag) => (
                                    <option key={tag.id} value={tag.id}>
                                        {tag.name} ({tag.count})
                                    </option>
                                ))}
                            </select>
                        </div>
                    ) : null}
                </div>
            </div>

            {/* Table on md and up; stacked blocks below, where the table cut its
                Created column off the right edge. */}
            <Table className="hidden md:table">
                <TableHeader>
                    {table.getHeaderGroups().map((headerGroup) => (
                        <TableRow key={headerGroup.id} className="hover:bg-transparent">
                            {selectable ? (
                                <TableHead className="w-8 px-3.5">
                                    <Checkbox
                                        className="tap-24"
                                        aria-label="Select every contact on this page"
                                        checked={allOnPage}
                                        onCheckedChange={toggleAll}
                                    />
                                </TableHead>
                            ) : null}
                            {headerGroup.headers.map((header) => (
                                <TableHead
                                    key={header.id}
                                    className="px-3.5"
                                    aria-sort={sortStateOf(header.column)}
                                >
                                    {header.isPlaceholder
                                        ? null
                                        : flexRender(header.column.columnDef.header, header.getContext())}
                                </TableHead>
                            ))}
                        </TableRow>
                    ))}
                </TableHeader>
                <TableBody>
                    {hasRows ? (
                        table.getRowModel().rows.map((row) => (
                            <TableRow
                                key={row.id}
                                onClick={onRowClick ? () => onRowClick(row.original) : undefined}
                                className={onRowClick ? 'cursor-pointer' : undefined}
                            >
                                {selectable ? (
                                    <TableCell className="w-8 px-3.5">
                                        <Checkbox
                                            className="tap-24"
                                            aria-label={`Select ${row.original.name}`}
                                            checked={selected.has(row.original.id)}
                                            onCheckedChange={() => toggle(row.original.id)}
                                        />
                                    </TableCell>
                                ) : null}
                                {row.getVisibleCells().map((cell) => (
                                    <TableCell key={cell.id} className="px-3.5">
                                        {flexRender(cell.column.columnDef.cell, cell.getContext())}
                                    </TableCell>
                                ))}
                            </TableRow>
                        ))
                    ) : (
                        <TableRow className="hover:bg-transparent">
                            <TableCell colSpan={columns.length + (selectable ? 1 : 0)} className="h-auto p-0">
                                {isFiltered ? (
                                    <EmptyState
                                        title={`Nothing matches “${globalFilter}”`}
                                        body="Check the spelling, or search messages instead of contacts."
                                        action={
                                            <button
                                                type="button"
                                                onClick={() => setGlobalFilter('')}
                                                className="text-label font-medium text-accent transition-colors duration-1 ease-standard hover:text-accent-ink"
                                            >
                                                Clear search
                                            </button>
                                        }
                                    />
                                ) : (
                                    <EmptyState
                                        title="No contacts on this page"
                                        body="Nothing matched here. Clear the search to see the whole list."
                                    />
                                )}
                            </TableCell>
                        </TableRow>
                    )}
                </TableBody>
            </Table>

            <ul className="divide-y divide-line md:hidden">
                {hasRows ? (
                    table.getRowModel().rows.map((row) => {
                        const contact = row.original as ContactOut;
                        return (
                            <li
                                key={`stacked-${row.id}`}
                                onClick={onRowClick ? () => onRowClick(contact) : undefined}
                                className={`px-3.5 py-3 ${onRowClick ? 'cursor-pointer' : ''}`}
                            >
                                {selectable ? (
                                    <div className="mb-1">
                                        <Checkbox
                                            className="tap-24"
                                            aria-label={`Select ${contact.name}`}
                                            checked={selected.has(contact.id)}
                                            onCheckedChange={() => toggle(contact.id)}
                                        />
                                    </div>
                                ) : null}
                                <div className="flex items-baseline justify-between gap-2">
                                    <span className="text-body font-medium text-ink">{contact.name}</span>
                                    <span className="text-micro text-ink-3">
                                        {format(new Date(contact.created_at), 'd MMM yyyy')}
                                    </span>
                                </div>
                                <div className="break-all text-micro text-ink-2">{contact.email || '—'}</div>
                                <div className="font-mono text-micro text-ink-3">{contact.phone || '—'}</div>
                            </li>
                        );
                    })
                ) : (
                    <li className="p-0">
                        {isFiltered ? (
                            <EmptyState
                                title={`Nothing matches “${globalFilter}”`}
                                body="Check the spelling, or search messages instead of contacts."
                            />
                        ) : (
                            <EmptyState
                                title="No contacts on this page"
                                body="Nothing matched here. Clear the search to see the whole list."
                            />
                        )}
                    </li>
                )}
            </ul>
        </div>
    );
}
