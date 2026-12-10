import { useAuditFeed } from "@/hooks/useAuditFeed"
import { formatDistanceToNow } from "date-fns"
import { EmptyState } from "@/components/ui/empty-state"
import { SkeletonRow } from "@/components/ui/skeleton"

/*
  Recent activity, per DESIGN.md section 7 and 10.
  Hairline rows, no zebra, no dot markers. The empty state names the place
  and says what would fill it.
*/
export function AuditTimeline() {
    const { data: activities = [], isLoading } = useAuditFeed(10)

    return (
        <div className="flex h-full min-h-0 flex-col overflow-hidden rounded-md border border-line bg-panel shadow-e1">
            <div className="flex h-[42px] shrink-0 items-center gap-2 border-b border-line px-3.5">
                <h3 className="text-body font-semibold text-ink">Recent activity</h3>
                <span className="ml-auto text-micro font-normal text-ink-3">Last 24 hours</span>
            </div>

            <div className="min-h-0 flex-1 overflow-y-auto">
                {isLoading ? (
                    <div className="divide-y divide-line">
                        {[...Array(5)].map((_, i) => (
                            <SkeletonRow key={i} lines={2} />
                        ))}
                    </div>
                ) : activities.length === 0 ? (
                    <EmptyState
                        title="Nothing has happened today"
                        body="Changes to contacts, deals and invoices land here."
                        action={<span className="text-label text-ink-3">View older activity</span>}
                    />
                ) : (
                    <div className="flex flex-col">
                        {activities.map((item, index) => (
                            <div
                                key={item.id}
                                className={`px-3.5 py-2.5 ${index !== activities.length - 1 ? 'border-b border-line' : ''}`}
                            >
                                <p className="text-body leading-[19px] text-ink">{item.message}</p>
                                <p className="mt-0.5 flex items-center gap-1.5 text-micro font-normal text-ink-3">
                                    <span>{formatDistanceToNow(new Date(item.created_at), { addSuffix: true })}</span>
                                    {item.user?.email && (
                                        <>
                                            <span aria-hidden className="text-ink-4">·</span>
                                            <span className="truncate">{item.user.email}</span>
                                        </>
                                    )}
                                </p>
                            </div>
                        ))}
                    </div>
                )}
            </div>
        </div>
    )
}
