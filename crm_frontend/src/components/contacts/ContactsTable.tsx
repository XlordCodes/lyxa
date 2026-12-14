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
import { Search, ArrowUpDown } from 'lucide-react';
import { format } from 'date-fns';
import { EmptyState } from '@/components/ui/empty-state';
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
}

/*
  Contacts table, per DESIGN.md section 7.
  44px rows, hairline dividers, no vertical rules, no zebra, header at label
  size in ink-3 with no fill, numbers and dates tabular.
*/
export function ContactsTable({
    contacts,
    onRowClick,
    search,
    onSearchChange,
    sorting: controlledSorting,
    onSortingChange,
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
            header: ({ column }) => (
                <button
                    className="tap-24 flex cursor-pointer items-center gap-1 transition-colors duration-1 ease-standard hover:text-ink"
                    onClick={() => column.toggleSorting(column.getIsSorted() === 'asc')}
                >
                    Name
                    <ArrowUpDown className="size-3" strokeWidth={1.5} />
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
            header: ({ column }) => (
                <button
                    className="tap-24 flex cursor-pointer items-center gap-1 transition-colors duration-1 ease-standard hover:text-ink"
                    onClick={() => column.toggleSorting(column.getIsSorted() === 'asc')}
                >
                    Created
                    <ArrowUpDown className="size-3" strokeWidth={1.5} />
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

    return (
        <div className="flex w-full flex-col">
            {/* Table controls */}
            <div className="flex items-center justify-between border-b border-line px-3.5 py-2.5">
                <div className="relative w-[272px]">
                    <Search className="absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-ink-3" strokeWidth={1.5} />
                    <Input
                        placeholder="Search contacts"
                        value={globalFilter}
                        onChange={(e) => setGlobalFilter(e.target.value)}
                        className="h-8 pl-8"
                    />
                </div>
            </div>

            {/* Table */}
            <Table>
                <TableHeader>
                    {table.getHeaderGroups().map((headerGroup) => (
                        <TableRow key={headerGroup.id} className="hover:bg-transparent">
                            {headerGroup.headers.map((header) => (
                                <TableHead key={header.id} className="px-3.5">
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
                                {row.getVisibleCells().map((cell) => (
                                    <TableCell key={cell.id} className="px-3.5">
                                        {flexRender(cell.column.columnDef.cell, cell.getContext())}
                                    </TableCell>
                                ))}
                            </TableRow>
                        ))
                    ) : (
                        <TableRow className="hover:bg-transparent">
                            <TableCell colSpan={columns.length} className="h-auto p-0">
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
        </div>
    );
}
