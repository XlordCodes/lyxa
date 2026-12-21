
import { RecordTasks } from '@/components/tasks/RecordTasks'
import { errorMessage } from '@/lib/pagination'
import { useState } from 'react';
import { useQuery, useQueryClient, useMutation } from '@tanstack/react-query';
import api from '@/lib/api';
import { toast } from 'sonner';

import { LeadOut, LeadStatus, LeadUpdate } from '@/types/crm';

import { Sheet, SheetContent, SheetHeader, SheetTitle } from '@/components/ui/sheet';
import { askAbout } from '@/components/ai/ask';
import { Sparkles } from 'lucide-react';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { Button } from '@/components/ui/button';
import { format, formatDistanceToNow } from 'date-fns';
import { useLeadTimeline } from '@/hooks/useLeadTimeline';
import { ListState } from '@/components/ui/list-state';
import { AuditLogOut } from '@/types/audit';
import {
    Select,
    SelectContent,
    SelectItem,
    SelectTrigger,
    SelectValue,
} from "@/components/ui/select";
import {
    Dialog,
    DialogContent,
    DialogDescription,
    DialogHeader,
    DialogTitle,
    DialogTrigger,
    DialogFooter,
    DialogClose
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { CommunicationTabs } from './CommunicationTabs';
import { ContactPicker, PickedContact } from '@/components/contacts/ContactPicker';
import { Link } from 'react-router-dom';
import { useDeals } from '@/hooks/useDeals';

interface LeadDrawerProps {
    lead: LeadOut | null;
    isOpen: boolean;
    onClose: () => void;
    onLeadUpdate: (lead: LeadOut) => void;
}

export function LeadDrawer({ lead, isOpen, onClose, onLeadUpdate }: LeadDrawerProps) {
    const queryClient = useQueryClient();
    const [dealValue, setDealValue] = useState<string>('');
    const [isDialogOpen, setIsDialogOpen] = useState(false);
    const [isPickingContact, setIsPickingContact] = useState(false);
    // A converted lead has a deal. Reading the deals list to find it keeps the
    // lead payload unchanged; the row below either links to it or says plainly
    // that there is none, rather than hiding the section.
    const { data: dealsPage } = useDeals(
        1,
        5,
        { leadId: lead?.id },
        typeof lead?.id === 'number',
    );
    const dealForLead = dealsPage?.items?.[0] ?? null;

    // Phase 11: Fetch dynamic timeline data
    const {
        data: timeline,
        isLoading: isTimelineLoading,
        isError: isTimelineError,
        error: timelineError,
        isFetching: isTimelineFetching,
        refetch: refetchTimeline,
    } = useLeadTimeline(lead?.id ?? null);

    // Update Status Mutation
    const updateStatusMutation = useMutation({
        mutationFn: async (newStatus: LeadStatus) => {
            if (!lead) throw new Error("No lead selected");
            const payload: LeadUpdate = { status: newStatus };
            const response = await api.patch(`/leads/${lead.id}`, payload);
            return response.data;
        },
        onSuccess: (data) => {
            queryClient.invalidateQueries({ queryKey: ['leads'] });
            toast.success('Lead status updated successfully');
            if (data) onLeadUpdate(data);
        },
        onError: () => {
            toast.error('Failed to update lead status');
        }
    });

    // Link this lead to a contact, or clear the link. The server refuses a
    // contact from another workspace and says which id it refused, so that
    // message is what the person sees rather than a generic failure.
    const linkContactMutation = useMutation({
        mutationFn: async (contact: PickedContact | null) => {
            if (!lead) throw new Error("No lead selected");
            const response = await api.patch(`/leads/${lead.id}`, {
                contact_id: contact ? contact.id : null,
            });
            return response.data as LeadOut;
        },
        onSuccess: (data) => {
            queryClient.invalidateQueries({ queryKey: ['leads'] });
            toast.success(data.contact_name ? `Linked to ${data.contact_name}` : 'Contact link cleared');
            setIsPickingContact(false);
            if (data) onLeadUpdate(data);
        },
        onError: (error: unknown) => {
            toast.error(apiErrorMessage(error, 'Could not change the contact link'));
        },
    });

    // Convert Deal Mutation
    const convertDealMutation = useMutation({
        mutationFn: async (valueCents: number) => {
            if (!lead) throw new Error("No lead selected");
            const response = await api.post(`/leads/${lead.id}/convert?value_cents=${valueCents}`);
            return response.data;
        },
        onSuccess: (data) => {
            queryClient.invalidateQueries({ queryKey: ['leads'] });
            toast.success('Lead converted to deal successfully');
            setIsDialogOpen(false);
            if (data) onLeadUpdate(data);
            onClose();
        },
        onError: () => {
            toast.error('Failed to convert lead');
        }
    });

    const handleConvert = (e: React.FormEvent) => {
        e.preventDefault();
        if (!dealValue) return;

        const valueCents = Math.round(parseFloat(dealValue) * 100);
        convertDealMutation.mutate(valueCents);
    };

    if (!lead) return null;

    return (
        <Sheet open={isOpen} onOpenChange={(open) => !open && onClose()}>
            <SheetContent className="bg-panel border-l-0 shadow-[-10px_0_40px_rgba(0,0,0,0.06)] sm:max-w-[450px] w-full p-0 flex flex-col">
                {/* Header Section */}
                <div className="p-6 border-b border-line flex-none">
                    <SheetHeader className="text-left space-y-4">
                        <div className="flex items-start justify-between pr-8">
                            <div>
                                <SheetTitle className="text-2xl font-semibold tracking-tight text-ink">
                                    {lead.name}
                                </SheetTitle>
                                <div className="text-sm text-ink-3 mt-1">
                                    {lead.email || 'No email provided'}
                                </div>
                                <Button
                                    type="button"
                                    variant="outline"
                                    size="sm"
                                    className="mt-3"
                                    onClick={() => askAbout({ type: 'lead', id: lead.id })}
                                >
                                    <Sparkles className="size-3" /> Ask about this lead
                                </Button>
                                <LeadPages leadId={lead.id} />
                            </div>

                            <div className="mt-6 border-t border-line pt-4">
                                <RecordTasks record="lead" recordId={lead.id} />
                            </div>

                            {lead.status === 'converted' ? (
                                <div className="inline-flex items-center px-2 py-1 h-7 rounded-md text-[10px] font-semibold bg-sunken text-ink-2">
                                    CONVERTED
                                </div>
                            ) : (
                                <Select
                                    value={lead.status}
                                    onValueChange={(val: LeadStatus) => updateStatusMutation.mutate(val)}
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
                            )}
                        </div>

                        {lead.status !== 'converted' && (
                            <Dialog open={isDialogOpen} onOpenChange={setIsDialogOpen}>
                                <DialogTrigger asChild>
                                    <Button
                                        className="w-full bg-ink hover:bg-slate-800 text-white rounded-md h-11 shadow-none transition-all active:scale-[0.98]"
                                    >
                                        Convert to Deal
                                    </Button>
                                </DialogTrigger>
                                <DialogContent className="bg-panel border-none shadow-e2 sm:max-w-md rounded-md">
                                    <form onSubmit={handleConvert}>
                                        <DialogHeader className="space-y-3">
                                            <DialogTitle className="text-xl font-semibold text-ink">Convert Lead</DialogTitle>
                                            <DialogDescription className="text-ink-3 text-sm">
                                                Convert <span className="font-medium text-ink">{lead.name}</span> into an active deal. Please enter the expected deal value.
                                            </DialogDescription>
                                        </DialogHeader>
                                        <div className="py-6">
                                            <Label htmlFor="deal-value" className="text-ink-2 text-sm font-medium mb-2 block">
                                                Deal Value ($)
                                            </Label>
                                            <Input
                                                id="deal-value"
                                                type="number"
                                                step="0.01"
                                                min="0"
                                                value={dealValue}
                                                onChange={(e) => setDealValue(e.target.value)}
                                                placeholder="e.g. 5000"
                                                required
                                                className="bg-panel border-line h-11 rounded-md shadow-none px-4 focus-visible:ring-1 focus-visible:ring-slate-900"
                                            />
                                        </div>
                                        <DialogFooter className="gap-2 sm:gap-0">
                                            <DialogClose asChild>
                                                <Button type="button" variant="ghost" className="rounded-md h-10">Cancel</Button>
                                            </DialogClose>
                                            <Button
                                                type="submit"
                                                disabled={convertDealMutation.isPending || !dealValue}
                                                className="bg-ink hover:bg-slate-800 text-white rounded-md shadow-none h-10"
                                            >
                                                {convertDealMutation.isPending ? "Saving..." : "Convert"}
                                            </Button>
                                        </DialogFooter>
                                    </form>
                                </DialogContent>
                            </Dialog>
                        )}

                    </SheetHeader>
                </div>

                {/* Body Section (Tabs) */}
                <div className="flex-1 overflow-hidden flex flex-col">
                    <Tabs defaultValue="details" className="flex-1 flex flex-col">
                        <div className="px-6 pt-4 border-b border-line">
                            <TabsList className="bg-transparent h-auto p-0 gap-6">
                                <TabsTrigger
                                    value="details"
                                    className="data-[state=active]:bg-transparent data-[state=active]:shadow-none data-[state=active]:border-b-2 data-[state=active]:border-slate-900 data-[state=active]:text-ink rounded-none border-b-2 border-transparent px-0 pb-3 pt-2 text-ink-3 hover:text-ink-2 focus-visible:ring-0 focus-visible:ring-offset-0"
                                >
                                    Details
                                </TabsTrigger>
                                <TabsTrigger
                                    value="timeline"
                                    className="data-[state=active]:bg-transparent data-[state=active]:shadow-none data-[state=active]:border-b-2 data-[state=active]:border-slate-900 data-[state=active]:text-ink rounded-none border-b-2 border-transparent px-0 pb-3 pt-2 text-ink-3 hover:text-ink-2 focus-visible:ring-0 focus-visible:ring-offset-0"
                                >
                                    Timeline
                                </TabsTrigger>
                                <TabsTrigger
                                    value="chat"
                                    className="data-[state=active]:bg-transparent data-[state=active]:shadow-none data-[state=active]:border-b-2 data-[state=active]:border-slate-900 data-[state=active]:text-ink rounded-none border-b-2 border-transparent px-0 pb-3 pt-2 text-ink-3 hover:text-ink-2 focus-visible:ring-0 focus-visible:ring-offset-0"
                                >
                                    Chat / Email
                                </TabsTrigger>
                            </TabsList>
                        </div>

                        <div className="flex-1 overflow-y-auto p-6">
                            <TabsContent value="details" className="m-0 space-y-6 outline-none">
                                <div className="space-y-4">
                                    <h4 className="text-sm font-semibold text-ink tracking-tight">Lead Information</h4>
                                    <div className="grid grid-cols-[128px_1fr] gap-y-4 gap-x-4 text-sm">
                                        <div className="text-ink-3">Pipeline Stage</div>
                                        <div className="text-ink capitalize font-medium">{lead.status}</div>

                                        <div className="text-ink-3">Customer Contact</div>
                                        <div>
                                            {isPickingContact ? (
                                                <div className="space-y-2">
                                                    <ContactPicker
                                                        value={null}
                                                        onChange={(picked) => linkContactMutation.mutate(picked)}
                                                        disabled={linkContactMutation.isPending}
                                                        hint="                                                        Optional, if you know which customer this is"
                                                    />
                                                    <button
                                                        type="button"
                                                        onClick={() => setIsPickingContact(false)}
                                                        className="text-[12px] text-ink-3 hover:text-ink"
                                                    >
                                                        Cancel
                                                    </button>
                                                </div>
                                            ) : lead.contact_name ? (
                                                <div className="flex items-center gap-3">
                                                    <span className="text-ink font-medium">{lead.contact_name}</span>
                                                    {lead.status !== 'converted' && (
                                                        <>
                                                            <button
                                                                type="button"
                                                                onClick={() => setIsPickingContact(true)}
                                                                className="text-[12px] text-ink-3 hover:text-ink"
                                                            >
                                                                Change
                                                            </button>
                                                            <button
                                                                type="button"
                                                                onClick={() => linkContactMutation.mutate(null)}
                                                                disabled={linkContactMutation.isPending}
                                                                className="text-[12px] text-ink-3 hover:text-ink disabled:opacity-50"
                                                            >
                                                                Remove
                                                            </button>
                                                        </>
                                                    )}
                                                </div>
                                            ) : (
                                                <div className="flex items-center gap-3">
                                                    <span className="text-ink-3">No contact linked</span>
                                                    {lead.status !== 'converted' && (
                                                        <button
                                                            type="button"
                                                            onClick={() => setIsPickingContact(true)}
                                                            className="text-[12px] text-ink-3 hover:text-ink"
                                                        >
                                                            Link a contact
                                                        </button>
                                                    )}
                                                </div>
                                            )}
                                        </div>

                                        {lead.status === 'converted' && (
                                            <>
                                                <div className="text-ink-3">Deal</div>
                                                <div className="text-ink font-medium">
                                                    {dealForLead ? (
                                                        <Link to="/deals" className="underline decoration-line-strong underline-offset-2 hover:text-ink-2">
                                                            Open deal #{dealForLead.id}
                                                        </Link>
                                                    ) : (
                                                        <span className="text-ink-3">No deal on record for this lead</span>
                                                    )}
                                                </div>
                                            </>
                                        )}

                                        <div className="text-ink-3">Created At</div>
                                        <div className="text-ink font-medium">
                                            {format(new Date(lead.created_at), 'MMM d, yyyy h:mm a')}
                                        </div>
                                    </div>
                                </div>
                            </TabsContent>

                            <TabsContent value="timeline" className="m-0 outline-none">
                                {isTimelineLoading || isTimelineError || !timeline || timeline.length === 0 ? (
                                    <ListState
                                        status={isTimelineLoading ? 'loading' : isTimelineError ? 'error' : 'empty'}
                                        noun="this lead's activity"
                                        error={timelineError}
                                        onRetry={() => refetchTimeline()}
                                        retrying={isTimelineFetching}
                                        rows={4}
                                        emptyTitle="No activity recorded yet"
                                        emptyBody="Stage changes, edits and conversions on this lead land here."
                                    />
                                ) : (
                                    <div className="relative pl-4 border-l-2 border-line space-y-6">
                                        {timeline.map((log: AuditLogOut) => (
                                            <div key={log.id} className="relative">
                                                <div className="absolute -left-[21px] top-1.5 h-2 w-2 rounded-full bg-slate-300 ring-4 ring-white" />
                                                <p className="text-sm font-medium text-ink">
                                                    {getTimelineLabel(log)}
                                                </p>
                                                <p className="text-xs text-ink-3 mt-1">
                                                    {formatDistanceToNow(new Date(log.created_at), { addSuffix: true })}
                                                    {log.actor?.email && (
                                                        <span className="text-ink-3"> · {log.actor.email}</span>
                                                    )}
                                                </p>
                                            </div>
                                        ))}
                                    </div>
                                )}
                            </TabsContent>

                            <TabsContent value="chat" className="m-0 outline-none h-full">
                                <CommunicationTabs lead={lead} />
                            </TabsContent>
                        </div>
                    </Tabs>
                </div>
            </SheetContent>
        </Sheet>
    );
}

/**
 * What this person looked at on the shop's own site.
 *
 * Evidence, not a verdict: the pages they opened and when, most recent first,
 * with no score attached. It renders nothing at all when there is nothing to
 * show - a lead nobody has watched is the normal case, not an empty state that
 * needs explaining.
 */
function LeadPages({ leadId }: { leadId: number }) {
    const pages = useQuery({
        queryKey: ['lead-pages', leadId],
        queryFn: async () =>
            (await api.get<{ path: string; at: string }[]>(`/evidence/leads/${leadId}/pages`, {
                params: { days: 30 },
            })).data,
        retry: false,
    })

    const rows = pages.data ?? []
    if (rows.length === 0) return null

    const counts = rows.reduce<Record<string, number>>((acc, row) => {
        acc[row.path] = (acc[row.path] ?? 0) + 1
        return acc
    }, {})

    return (
        <div className="mt-4 rounded-md border border-line bg-sunken/40 p-3">
            <p className="text-micro font-medium uppercase tracking-wide text-ink-3">Pages they opened</p>
            <ul className="mt-1 space-y-0.5">
                {Object.entries(counts)
                    .sort((a, b) => b[1] - a[1])
                    .slice(0, 5)
                    .map(([path, count]) => (
                        <li key={path} className="flex justify-between gap-2 text-sm">
                            <span className="truncate text-ink-2">{path}</span>
                            <span className="tabular-nums text-ink-3">
                                {count === 1 ? 'once' : `${count} times`}
                            </span>
                        </li>
                    ))}
            </ul>
            <p className="mt-1 text-micro text-ink-4">
                In the last 30 days
            </p>
        </div>
    )
}

/**
 * The server's own sentence for a failed request, when it sent one.
 *
 * A toast that only says "something went wrong" hides the one thing the person
 * needs: which field was refused and why.
 */
function apiErrorMessage(error: unknown, fallback: string): string {
    // One reader for every failure, so a 422 shows the field and the reason
    // instead of a sentence someone wrote at the call site.
    return errorMessage(error) || fallback;
}

/**
 * Converts a raw AuditLogOut entry into a human-readable timeline label.
 */
function getTimelineLabel(log: AuditLogOut): string {
    if (log.action === 'create') return 'Lead created';

    if (log.action === 'update') {
        const changes = log.changes;
        const status = changes?.status;
        if (status && typeof status === 'object' && 'new' in status) {
            const next = status.new;
            return `Status changed to "${next === null || next === undefined ? 'nothing' : String(next)}"`;
        }
        const fields = changes ? Object.keys(changes) : [];
        if (fields.length > 0) {
            return `Updated ${fields.join(', ')}`;
        }
        return 'Lead updated';
    }

    if (log.action === 'convert') return 'Lead converted to deal';

    return log.action;
}
