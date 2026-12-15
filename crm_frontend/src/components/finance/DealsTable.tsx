import { useMemo } from 'react';
import {
    useReactTable,
    getCoreRowModel,
    getSortedRowModel,
    type ColumnDef,
    type SortingState,
    flexRender,
} from '@tanstack/react-table';
import { useState } from 'react';
import { DealOut } from '@/types/crm';
import { format } from 'date-fns';
import {
    Table,
    TableBody,
    TableCell,
    TableHead,
    TableHeader,
    TableRow,
} from '@/components/ui/table';
import { ArrowUpDown, ArrowUp, ArrowDown } from 'lucide-react';
import { formatMoneyFromCents } from '@/lib/money';
import { useWorkspaceCurrency } from '@/hooks/useWorkspaceCurrency';

interface DealsTableProps {
    deals: DealOut[];
}

/** See ContactsTable's SortIcon: same shape, same reason. */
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

export function DealsTable({ deals }: DealsTableProps) {
    // Deals carry no currency of their own: their amounts are in the
    // workspace's currency.
    const currency = useWorkspaceCurrency();
    const [sorting, setSorting] = useState<SortingState>([]);

    const columns = useMemo<ColumnDef<DealOut>[]>(() => [
        {
            accessorKey: 'id',
            header: 'Deal ID',
            cell: ({ row }) => (
                <span className="font-medium text-ink">#{row.original.id}</span>
            ),
        },
        {
            accessorKey: 'value_cents',
            meta: { sortable: true },
            header: ({ column }) => (
                <button
                    className="tap-24 flex items-center gap-1 cursor-pointer hover:text-ink-2 transition-colors"
                    onClick={() => column.toggleSorting(column.getIsSorted() === 'asc')}
                >
                    Value
                    <SortIcon state={column.getIsSorted()} />
                </button>
            ),
            cell: ({ row }) => (
                <span className="font-medium text-ink">{formatMoneyFromCents(row.original.value_cents, currency)}</span>
            ),
        },
        {
            accessorKey: 'created_at',
            meta: { sortable: true },
            header: ({ column }) => (
                <button
                    className="tap-24 flex items-center gap-1 cursor-pointer hover:text-ink-2 transition-colors"
                    onClick={() => column.toggleSorting(column.getIsSorted() === 'asc')}
                >
                    Date Closed
                    <SortIcon state={column.getIsSorted()} />
                </button>
            ),
            cell: ({ row }) => (
                <span className="text-ink-3">{format(new Date(row.original.created_at), 'MMM d, yyyy')}</span>
            ),
        },
        {
            accessorKey: 'seller_id',
            header: 'Seller ID',
            cell: ({ row }) => (
                <span className="inline-flex items-center px-2 py-0.5 rounded-md bg-sunken text-ink-2 text-xs font-medium">
                    User {row.original.seller_id || row.original.tenant_id}
                </span>
            ),
        },
        {
            accessorKey: 'lead_id',
            header: 'Lead ID',
            cell: ({ row }) => (
                <span className="text-ink-3">#{row.original.lead_id}</span>
            ),
        },
    ], [currency]);

    const table = useReactTable({
        data: deals,
        columns,
        state: { sorting },
        onSortingChange: setSorting,
        getCoreRowModel: getCoreRowModel(),
        getSortedRowModel: getSortedRowModel(),
    });

    return (
        <div className="w-full bg-panel rounded-md shadow-e1 border border-line overflow-hidden">
            <Table>
                <TableHeader>
                    {table.getHeaderGroups().map((headerGroup) => (
                        <TableRow key={headerGroup.id} className="bg-canvas border-b border-line hover:bg-canvas">
                            {headerGroup.headers.map((header) => (
                                <TableHead key={header.id} className="px-6 py-4 text-xs text-ink-3 uppercase font-medium" aria-sort={sortStateOf(header.column)}>
                                    {header.isPlaceholder
                                        ? null
                                        : flexRender(header.column.columnDef.header, header.getContext())}
                                </TableHead>
                            ))}
                        </TableRow>
                    ))}
                </TableHeader>
                <TableBody>
                    {table.getRowModel().rows.length > 0 ? (
                        table.getRowModel().rows.map((row) => (
                            <TableRow
                                key={row.id}
                                className="border-b border-slate-50/80 last:border-0 hover:bg-canvas transition-colors"
                            >
                                {row.getVisibleCells().map((cell) => (
                                    <TableCell key={cell.id} className="px-6 py-4">
                                        {flexRender(cell.column.columnDef.cell, cell.getContext())}
                                    </TableCell>
                                ))}
                            </TableRow>
                        ))
                    ) : (
                        <TableRow>
                            <TableCell colSpan={columns.length} className="px-6 py-12 text-center text-ink-3">
                                No deals found. Start converting leads to build your pipeline!
                            </TableCell>
                        </TableRow>
                    )}
                </TableBody>
            </Table>
        </div>
    );
}
