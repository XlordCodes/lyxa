import { KPIRow } from '@/components/dashboard/KPIRow';
import { CommandChat } from '@/components/dashboard/CommandChat';
import { AuditTimeline } from '@/components/dashboard/AuditTimeline';

/*
  Dashboard, per DESIGN.md section 6.
  18px gutter, 12px between panels, 6/4 split between the assistant and the
  activity feed. The screen keeps the composition it already had; only the
  system under it changed.
*/
export default function Dashboard() {
    return (
        <div className="flex h-[calc(100vh-52px)] flex-col gap-3 overflow-hidden p-[18px]">
            <div className="mx-auto w-full max-w-[1600px] shrink-0">
                <KPIRow />
            </div>

            <div className="mx-auto grid min-h-0 w-full max-w-[1600px] flex-1 grid-cols-10 gap-3">
                <div className="col-span-12 flex min-h-0 flex-col lg:col-span-6">
                    <CommandChat />
                </div>
                <div className="col-span-12 flex min-h-0 flex-col lg:col-span-4">
                    <AuditTimeline />
                </div>
            </div>
        </div>
    );
}
