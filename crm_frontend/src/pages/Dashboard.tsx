import { useState } from 'react';
import { KPIRow } from '@/components/dashboard/KPIRow';
import { CommandChat } from '@/components/dashboard/CommandChat';
import { ErrorBoundary } from '@/components/ui/error-boundary';
import { AuditTimeline } from '@/components/dashboard/AuditTimeline';

/*
  Dashboard, per DESIGN.md section 6.
  18px gutter, 12px between panels, 6/4 split between the assistant and the
  activity feed. The screen keeps the composition it already had; only the
  system under it changed.
*/
export default function Dashboard() {
    // While the assistant is only a greeting bar, the activity feed takes the height.
    const [chatExpanded, setChatExpanded] = useState(false);

    return (
        <div className="flex h-[calc(100vh-52px)] flex-col gap-3 overflow-hidden p-[18px]">
            <div className="mx-auto w-full max-w-[1600px] shrink-0">
                <KPIRow />
            </div>

            <div
                className={
                    chatExpanded
                        ? 'mx-auto grid min-h-0 w-full max-w-[1600px] flex-1 grid-cols-10 gap-3'
                        : 'mx-auto flex min-h-0 w-full max-w-[1600px] flex-1 flex-col gap-3'
                }
            >
                <div className={chatExpanded ? 'col-span-12 flex min-h-0 flex-col lg:col-span-6' : 'shrink-0'}>
                    {/* One panel failing must not take the dashboard with it. */}
                    <ErrorBoundary variant="panel" noun="The assistant">
                        <CommandChat onExpandedChange={setChatExpanded} />
                    </ErrorBoundary>
                </div>
                <div
                    className={
                        chatExpanded
                            ? 'col-span-12 flex min-h-0 flex-col lg:col-span-4'
                            : 'flex min-h-0 flex-1 flex-col'
                    }
                >
                    <AuditTimeline />
                </div>
            </div>
        </div>
    );
}
