import { formatDate } from "@/lib/dates";
import React, { useState, useEffect, useCallback, useMemo } from 'react';
import { useQueryClient, useMutation } from '@tanstack/react-query';
import api from '@/lib/api';
import { toast } from 'sonner';
import { DragDropContext, Droppable, Draggable, DropResult } from '@hello-pangea/dnd';

import { LeadOut, LeadStatus } from '@/types/crm';
import { Card, CardContent } from '@/components/ui/card';
import { ConvertLeadDialog } from "./ConvertLeadDialog";

interface KanbanViewProps {
    leads: LeadOut[];
    onLeadClick: (lead: LeadOut) => void;
}

const COLUMNS: { id: LeadStatus; label: string; rule: string }[] = [
    { id: 'new', label: 'New', rule: 'bg-data-2' },
    { id: 'contacted', label: 'Contacted', rule: 'bg-data-4' },
    { id: 'qualified', label: 'Qualified', rule: 'bg-data-1' },
    { id: 'converted', label: 'Converted', rule: 'bg-data-3' },
];

const MAX_LEADS_PER_COLUMN = 50;

// ── Memoized KanbanCard ──────────────────────────────────────────────────────
interface KanbanCardProps {
    lead: LeadOut;
    onLeadClick: (lead: LeadOut) => void;
    onConvert: (lead: LeadOut) => void;
    isDragging: boolean;
}

const KanbanCard = React.memo(function KanbanCard({ lead, onLeadClick, onConvert, isDragging }: KanbanCardProps) {
    return (
        <Card
            onClick={() => onLeadClick(lead)}
            className={`cursor-pointer gap-0 border-line bg-panel py-0 transition-shadow duration-2 ease-standard ${isDragging ? 'shadow-e2' : 'shadow-e1 hover:shadow-e2'
                }`}
        >
            <CardContent className="flex flex-col gap-0.5 p-3">
                <div className="text-body font-medium text-ink line-clamp-1">{lead.name}</div>
                <div className="truncate text-micro font-normal text-ink-3">
                    {lead.email || 'No email provided'}
                </div>
                <div className="mt-1.5 flex items-center justify-between">
                    <span className="text-micro font-normal text-ink-4">
                        Added {formatDate(lead.created_at)}
                    </span>
                    {/* Dragging a card onto Converted was the only way to
                        convert. This is the same action for a pointer, a
                        keyboard and anyone who cannot drag. */}
                    {lead.status !== 'converted' && (
                        <button
                            type="button"
                            aria-label={`Convert ${lead.name} to a deal`}
                            onClick={(e) => {
                                e.stopPropagation();
                                onConvert(lead);
                            }}
                            className="rounded-sm px-1.5 py-0.5 text-micro font-medium text-ink-3 hover:bg-sunken hover:text-ink focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-1"
                        >
                            Convert
                        </button>
                    )}
                </div>
            </CardContent>
        </Card>
    );
});

// ── Main KanbanView Component ────────────────────────────────────────────────
export function KanbanView({ leads, onLeadClick }: KanbanViewProps) {
    const queryClient = useQueryClient();

    // Dialog state
    const [pendingConvertLead, setPendingConvertLead] = useState<LeadOut | null>(null);
    const [localLeads, setLocalLeads] = useState<LeadOut[]>(leads);

    useEffect(() => {
        setLocalLeads(leads);
    }, [leads]);

    // Update Status Mutation
    const updateStatusMutation = useMutation<
        LeadOut,
        Error,
        { id: number; newStatus: LeadStatus },
        { previousLeads?: LeadOut[] }
    >({
        mutationFn: async ({ id, newStatus }) => {
            const payload = { status: newStatus };
            const response = await api.patch(`/leads/${id}`, payload);
            return response.data;
        },
        onMutate: async ({ id, newStatus }) => {
            await queryClient.cancelQueries({ queryKey: ['leads'] });
            const previousLeads = queryClient.getQueryData<LeadOut[]>(['leads']);

            if (previousLeads) {
                queryClient.setQueryData<LeadOut[]>(['leads'], (old) => {
                    if (!old) return old;
                    return old.map(lead =>
                        lead.id === id ? { ...lead, status: newStatus } : lead
                    );
                });
            }

            return { previousLeads };
        },
        onError: (_err, _newLead, context) => {
            toast.error('Failed to update lead status');
            if (context?.previousLeads) {
                queryClient.setQueryData(['leads'], context.previousLeads);
            }
        },
        onSettled: () => {
            queryClient.invalidateQueries({ queryKey: ['leads'] });
        }
    });

    const onDragEnd = useCallback((result: DropResult) => {
        const { destination, source, draggableId } = result;

        if (!destination) return;
        if (destination.droppableId === source.droppableId) return;

        // User dragged to the explicitly guarded 'converted' lane
        if (destination.droppableId === 'converted') {
            const leadToConvert = localLeads.find((l) => l.id.toString() === draggableId);
            if (leadToConvert) {
                setPendingConvertLead(leadToConvert);
            }
            return;
        }
        setLocalLeads((prev) =>
            prev.map((lead) =>
                lead.id.toString() === draggableId
                    ? { ...lead, status: destination.droppableId as LeadStatus }
                    : lead
            )
        );
        // Standard status movement update
        updateStatusMutation.mutate({
            id: parseInt(draggableId),
            newStatus: destination.droppableId as LeadStatus,
        });
    }, [localLeads, updateStatusMutation]);

    // Memoized column leads computation
    const columnLeadsMap = useMemo(() => {
        const map: Record<LeadStatus, LeadOut[]> = { new: [], contacted: [], qualified: [], converted: [] };
        for (const lead of localLeads) {
            if (map[lead.status]) {
                map[lead.status].push(lead);
            }
        }
        // Enforce per-column cap
        for (const key of Object.keys(map) as LeadStatus[]) {
            if (map[key].length > MAX_LEADS_PER_COLUMN) {
                map[key] = map[key].slice(0, MAX_LEADS_PER_COLUMN);
            }
        }
        return map;
    }, [localLeads]);

    return (
        <>
            <DragDropContext onDragEnd={onDragEnd}>
                <div className="flex gap-6 h-full overflow-x-auto pb-4">
                    {COLUMNS.map((col) => {
                        const columnLeads = columnLeadsMap[col.id];
                        return (
                            <Droppable key={col.id} droppableId={col.id}>
                                {(provided, snapshot) => (
                                    <div
                                        ref={provided.innerRef}
                                        {...provided.droppableProps}
                                        className={`flex min-w-[280px] max-w-[320px] flex-1 flex-col gap-2 rounded-md transition-colors duration-2 ease-standard ${snapshot.isDraggingOver ? 'bg-sunken/60' : ''
                                            }`}
                                    >
                                        <div className={`h-0.5 w-full rounded-full ${col.rule}`} />
                                        <div className="flex items-center justify-between px-0.5 pt-1.5">
                                            <h3 className="text-body font-medium text-ink">{col.label}</h3>
                                            <span className="text-micro font-normal text-ink-3">
                                                {columnLeads.length}
                                            </span>
                                        </div>

                                        <div className="flex flex-col gap-3 flex-1">
                                            {columnLeads.length === 0 ? (
                                                <div className="flex h-20 items-center justify-center rounded-md border border-dashed border-line">
                                                    <span className="text-micro font-normal text-ink-3">Drop a lead here</span>
                                                </div>
                                            ) : (
                                                columnLeads.map((lead, index) => (
                                                    <Draggable
                                                        key={lead.id.toString()}
                                                        draggableId={lead.id.toString()}
                                                        index={index}
                                                    >
                                                        {(provided, snapshot) => (
                                                            <div
                                                                ref={provided.innerRef}
                                                                {...provided.draggableProps}
                                                                {...provided.dragHandleProps}
                                                                style={provided.draggableProps.style}
                                                            >
                                                                <KanbanCard
                                                                    lead={lead}
                                                                    onLeadClick={onLeadClick}
                                                                    onConvert={setPendingConvertLead}
                                                                    isDragging={snapshot.isDragging}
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
                        );
                    })}
                </div>
            </DragDropContext>

            <ConvertLeadDialog
                lead={pendingConvertLead}
                onClose={() => setPendingConvertLead(null)}
            />
        </>
    );
}
