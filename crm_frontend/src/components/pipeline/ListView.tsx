import { formatDate } from "@/lib/dates";
import { useState, useMemo } from 'react';
import {
    useReactTable,
    getCoreRowModel,
    getSortedRowModel,
    type ColumnDef,
    type RowSelectionState,
    flexRender,
} from '@tanstack/react-table';
import { useQueryClient, useMutation } from '@tanstack/react-query';
import api from '@/lib/api';
import { toast } from 'sonner';

import { LeadOut, LeadStatus } from '@/types/crm';
import { Checkbox } from '@/components/ui/checkbox';
import {
    Dialog,
    DialogContent,
    DialogDescription,
    DialogFooter,
    DialogHeader,
    DialogTitle,
} from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { askForPassword } from "@/lib/confirm-password"
import { ConvertLeadDialog } from './ConvertLeadDialog';
import {
    Select,
    SelectContent,
    SelectItem,
    SelectTrigger,
    SelectValue,
} from "@/components/ui/select";
import {
    Table,
    TableBody,
    TableCell,
    TableHead,
    TableHeader,
    TableRow,
} from '@/components/ui/table';
import { useBulkDeleteLeads, useBulkUpdateLeads } from '@/hooks/useLeads';
import { Trash2 } from 'lucide-react';

interface ListViewProps {
    leads: LeadOut[];
    onLeadClick: (lead: LeadOut) => void;
}

export function ListView({ leads, onLeadClick }: ListViewProps) {
    const queryClient = useQueryClient();
    const bulkDelete = useBulkDeleteLeads();
    const bulkUpdate = useBulkUpdateLeads();
    
    const [rowSelection, setRowSelection] = useState<RowSelectionState>({});

    const updateStatusMutation = useMutation<LeadOut, Error, { id: number; newStatus: LeadStatus }, { previousLeads?: LeadOut[] }>({
        mutationFn: async ({ id, newStatus }) => {
            const response = await api.patch(`/leads/${id}`, { status: newStatus });
            return response.data;
        },
        onMutate: async ({ id, newStatus }) => {
            await queryClient.cancelQueries({ queryKey: ['leads'] });
            const previousLeads = queryClient.getQueryData<LeadOut[]>(['leads']);
            if (previousLeads) {
                queryClient.setQueryData<LeadOut[]>(['leads'], (old) => {
                    if (!old) return old;
                    return old.map(lead => lead.id === id ? { ...lead, status: newStatus } : lead);
                });
            }
            return { previousLeads };
        },
        onError: (_err, _variables, context) => {
            toast.error('Failed to update lead status');
            if (context?.previousLeads) {
                queryClient.setQueryData(['leads'], context.previousLeads);
            }
        },
        onSettled: () => {
            queryClient.invalidateQueries({ queryKey: ['leads'] });
        }
    });

    const columns = useMemo<ColumnDef<LeadOut>[]>(() => [
        {
            id: 'select',
            header: ({ table }) => (
                <Checkbox
                    checked={table.getIsAllPageRowsSelected() || (table.getIsSomePageRowsSelected() && "indeterminate")}
                    onCheckedChange={(value: boolean | "indeterminate") => table.toggleAllPageRowsSelected(!!value)}
                    aria-label="Select all"
                    className="translate-y-[2px]"
                />
            ),
            cell: ({ row }) => (
                <div onClick={(e) => e.stopPropagation()}>
                    <Checkbox
                        checked={row.getIsSelected()}
                        onCheckedChange={(value: boolean | "indeterminate") => row.toggleSelected(!!value)}
                        aria-label="Select row"
                        className="translate-y-[2px]"
                    />
                </div>
            ),
            enableSorting: false,
        },
        {
            accessorKey: 'name',
            header: 'Name',
            cell: ({ row }) => <span className="font-medium text-ink">{row.original.name}</span>,
        },
        {
            accessorKey: 'email',
            header: 'Email',
            cell: ({ row }) => <span className="text-ink-3">{row.original.email || '-'}</span>,
        },
        {
            accessorKey: 'status',
            header: 'Status',
            cell: ({ row }) => {
                const lead = row.original;
                return lead.status === 'converted' ? (
                    <span className="inline-flex items-center px-2 py-1 rounded-md text-[10px] font-semibold bg-sunken text-ink-2">
                        CONVERTED
                    </span>
                ) : (
                    <div onClick={(e) => e.stopPropagation()}>
                        <Select
                            value={lead.status}
                            onValueChange={(val: LeadStatus) => updateStatusMutation.mutate({ id: lead.id, newStatus: val })}
                            disabled={updateStatusMutation.isPending}
                        >
                            <SelectTrigger className="w-[120px] h-7 text-[10px] font-semibold bg-sunken text-ink-2 border-none shadow-none focus:ring-0 cursor-pointer">
                                <SelectValue placeholder="Status" />
                            </SelectTrigger>
                            <SelectContent className="border-none shadow-e2 py-1">
                                <SelectItem value="new" className="text-xs cursor-pointer">NEW</SelectItem>
                                <SelectItem value="contacted" className="text-xs cursor-pointer">CONTACTED</SelectItem>
                                <SelectItem value="qualified" className="text-xs cursor-pointer">QUALIFIED</SelectItem>
                            </SelectContent>
                        </Select>
                    </div>
                );
            },
        },
        {
            accessorKey: 'created_at',
            header: () => <div className="text-right">Date Added</div>,
            cell: ({ row }) => (
                <div className="text-right text-ink-3 tabular-nums">
                    {formatDate(row.original.created_at)}
                </div>
            ),
        },
        {
            id: 'actions',
            header: () => <span className="sr-only">Actions</span>,
            cell: ({ row }) => (
                row.original.status === 'converted' ? null : (
                    <div className="text-right">
                        <Button
                            variant="ghost"
                            size="sm"
                            aria-label={`Convert ${row.original.name} to a deal`}
                            onClick={(e) => {
                                e.stopPropagation();
                                setConvertLead(row.original);
                            }}
                            className="h-7 px-2 text-[11px] text-ink-3 hover:text-ink"
                        >
                            Convert
                        </Button>
                    </div>
                )
            ),
        },
    ], [updateStatusMutation]);

    const table = useReactTable({
        data: leads,
        columns,
        state: { rowSelection },
        onRowSelectionChange: setRowSelection,
        getCoreRowModel: getCoreRowModel(),
        getSortedRowModel: getSortedRowModel(),
    });

    const selectedRows = table.getFilteredSelectedRowModel().rows;
    const isSelected = selectedRows.length > 0;

    // Deleting leads used to happen on one click with no question asked, while
    // removing a single team member asks first. Same class of control, so the
    // same guard: the destructive one is the one that needs it.
    // The same dialog the board opens, so converting does not depend on dragging.
    const [convertLead, setConvertLead] = useState<LeadOut | null>(null);
    const [deleteConfirmOpen, setDeleteConfirmOpen] = useState(false);

    const handleBulkDelete = async () => {
        const ids = selectedRows.map(r => r.original.id);
        // One request can remove a whole list, so the person proves it is them.
        const password = await askForPassword(
            `Delete ${ids.length} ${ids.length === 1 ? 'lead' : 'leads'}`,
        )
        if (!password) return;
        try {
            await bulkDelete.mutateAsync({ leadIds: ids, password });
            setDeleteConfirmOpen(false);
            table.resetRowSelection();
        } catch {
            // The hook already reports the failure; the dialog stays open so the
            // selection is not lost with it.
        }
    };

    const handleBulkStatusChange = async (newStatus: LeadStatus) => {
        const ids = selectedRows.map(r => r.original.id);
        await bulkUpdate.mutateAsync({ leadIds: ids, updates: { status: newStatus } });
        table.resetRowSelection();
    };

    return (
        <div className="bg-panel rounded-md shadow-e1 overflow-hidden border border-line flex flex-col relative">
            <ConvertLeadDialog lead={convertLead} onClose={() => setConvertLead(null)} />
            
            {/* Bulk Action Bar */}
            {isSelected && (
                <div className="absolute top-0 left-0 right-0 z-10 bg-accent-quiet border-b border-accent/25 px-4 py-3 flex items-center justify-between animate-in slide-in-from-top-4 fade-in duration-200">
                    <span className="text-sm font-medium text-indigo-900">
                        {selectedRows.length} lead{selectedRows.length > 1 ? 's' : ''} selected
                    </span>
                    <div className="flex items-center gap-2">
                        <Select onValueChange={(val: LeadStatus) => handleBulkStatusChange(val)}>
                            <SelectTrigger className="h-8 w-[140px] bg-panel border-indigo-200 text-accent-ink text-xs shadow-e1">
                                <SelectValue placeholder="Update Status" />
                            </SelectTrigger>
                            <SelectContent>
                                <SelectItem value="new">New</SelectItem>
                                <SelectItem value="contacted">Contacted</SelectItem>
                                <SelectItem value="qualified">Qualified</SelectItem>
                            </SelectContent>
                        </Select>
                        
                        <Button
                            variant="destructive"
                            size="sm"
                            className="h-8 bg-risk-quiet text-risk hover:bg-red-100 border border-red-200 shadow-none px-3"
                            onClick={() => setDeleteConfirmOpen(true)}
                            disabled={bulkDelete.isPending}
                        >
                            <Trash2 className="w-3.5 h-3.5" />
                            Delete
                        </Button>
                    </div>
                </div>
            )}

            <Dialog open={deleteConfirmOpen} onOpenChange={setDeleteConfirmOpen}>
                <DialogContent>
                    <DialogHeader>
                        <DialogTitle>Delete {selectedRows.length === 1 ? 'this lead' : `these ${selectedRows.length} leads`}?</DialogTitle>
                        <DialogDescription>
                            {selectedRows.length === 1
                                ? 'The lead and its history are removed from this workspace.'
                                : 'The selected leads and their history are removed from this workspace.'}{' '}
                            This cannot be undone.
                        </DialogDescription>
                    </DialogHeader>
                    <DialogFooter className="gap-2 sm:justify-end">
                        <Button variant="outline" onClick={() => setDeleteConfirmOpen(false)}>
                            Cancel
                        </Button>
                        <Button
                            variant="destructive"
                            onClick={handleBulkDelete}
                            disabled={bulkDelete.isPending}
                        >
                            {bulkDelete.isPending ? 'Deleting…' : 'Delete leads'}
                        </Button>
                    </DialogFooter>
                </DialogContent>
            </Dialog>

            <div className="overflow-x-auto">
                <Table>
                    <TableHeader>
                        {table.getHeaderGroups().map((headerGroup) => (
                            <TableRow key={headerGroup.id} className="bg-canvas border-b border-line hover:bg-canvas">
                                {headerGroup.headers.map((header) => (
                                    <TableHead key={header.id} className="px-6 py-4 font-medium text-ink-3 tracking-tight">
                                        {header.isPlaceholder ? null : flexRender(header.column.columnDef.header, header.getContext())}
                                    </TableHead>
                                ))}
                            </TableRow>
                        ))}
                    </TableHeader>
                    <TableBody>
                        {table.getRowModel().rows.map((row) => (
                            <TableRow
                                key={row.id}
                                onClick={() => onLeadClick(row.original)}
                                className={`transition-colors group cursor-pointer border-b border-line/80 last:border-0 ${row.getIsSelected() ? 'bg-accent-quiet/30 hover:bg-accent-quiet/50' : 'bg-panel hover:bg-canvas'}`}
                            >
                                {row.getVisibleCells().map((cell) => (
                                    <TableCell key={cell.id} className="px-6 py-4">
                                        {flexRender(cell.column.columnDef.cell, cell.getContext())}
                                    </TableCell>
                                ))}
                            </TableRow>
                        ))}
                    </TableBody>
                </Table>
            </div>
        </div>
    );
}
