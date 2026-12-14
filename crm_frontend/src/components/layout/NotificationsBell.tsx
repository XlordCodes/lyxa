import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Bell, CheckCheck } from 'lucide-react';
import { ListState } from '@/components/ui/list-state';
import {
    Sheet,
    SheetContent,
    SheetDescription,
    SheetHeader,
    SheetTitle,
    SheetTrigger,
} from '@/components/ui/sheet';
import { Button } from '@/components/ui/button';
import {
    useMarkAllNotificationsRead,
    useMarkNotificationRead,
    useNotifications,
} from '@/hooks/useNotifications';
import { AppNotification } from '@/types/notifications';

interface NotificationsBellProps {
    children?: React.ReactNode;
}

/* "3 minutes ago" is the useful precision for something that already happened. */
function relativeTime(iso: string): string {
    const then = new Date(iso).getTime();
    if (Number.isNaN(then)) return '';
    const minutes = Math.max(0, Math.round((Date.now() - then) / 60000));
    if (minutes < 1) return 'just now';
    if (minutes < 60) return `${minutes}m ago`;
    const hours = Math.round(minutes / 60);
    if (hours < 24) return `${hours}h ago`;
    return `${Math.round(hours / 24)}d ago`;
}

export function NotificationsBell({ children }: NotificationsBellProps) {
    const navigate = useNavigate();
    // The sheet is controlled so a click can close it. Following a notification
    // used to leave the panel over the conversation it had just opened, which
    // reads as the click having done nothing.
    const [open, setOpen] = useState(false);
    const { data, isLoading, isError, error, refetch, isFetching } = useNotifications();
    const markRead = useMarkNotificationRead();
    const markAllRead = useMarkAllNotificationsRead();

    const items = data?.items ?? [];
    const unread = data?.unread_count ?? 0;

    const follow = (notification: AppNotification) => {
        if (!notification.read_at) markRead.mutate(notification.id);
        if (notification.link) navigate(notification.link);
        setOpen(false);
    };

    return (
        <Sheet open={open} onOpenChange={setOpen}>
            <SheetTrigger asChild>
                {children ?? (
                    <button
                        type="button"
                        aria-label={unread > 0 ? `Notifications, ${unread} unread` : 'Notifications'}
                        className="relative flex size-7 items-center justify-center rounded-sm text-ink-2 transition-colors duration-1 ease-standard hover:bg-sunken hover:text-ink"
                    >
                        <Bell className="size-4" strokeWidth={1.5} />
                        {unread > 0 && (
                            <span className="absolute -right-0.5 -top-0.5 flex min-w-[14px] items-center justify-center rounded-full bg-ink px-1 text-[9px] font-semibold leading-[14px] text-panel">
                                {unread > 9 ? '9+' : unread}
                            </span>
                        )}
                    </button>
                )}
            </SheetTrigger>
            <SheetContent side="right" className="w-[380px] sm:max-w-sm bg-panel border-l border-line p-6">
                <SheetHeader className="mb-5">
                    <div className="flex items-center justify-between">
                        <SheetTitle className="text-lg font-bold tracking-tight text-ink">Notifications</SheetTitle>
                        {unread > 0 && (
                            <Button
                                variant="ghost"
                                size="sm"
                                onClick={() => markAllRead.mutate()}
                                disabled={markAllRead.isPending}
                                className="h-7 gap-1.5 px-2 text-[11px] text-ink-3 hover:text-ink"
                            >
                                <CheckCheck className="size-3.5" />
                                Mark all read
                            </Button>
                        )}
                    </div>
                    <SheetDescription className="text-ink-3 text-[13px]">
                        What happened in this workspace, newest first.
                    </SheetDescription>
                </SheetHeader>

                <div className="space-y-2">
                    {isLoading || isError ? (
                        <ListState
                            status={isLoading ? 'loading' : 'error'}
                            noun="notifications"
                            error={error}
                            onRetry={() => refetch()}
                            retrying={isFetching}
                            rows={3}
                        />
                    ) : items.length === 0 ? (
                        <div className="py-10 text-center">
                            <Bell className="mx-auto mb-3 size-7 text-ink-4" strokeWidth={1.5} />
                            <p className="text-[13px] font-medium text-ink">Nothing yet</p>
                            <p className="text-[11px] text-ink-3">
                                Campaigns, imports and failed sends show up here.
                            </p>
                        </div>
                    ) : (
                        items.map((notification) => (
                            <button
                                key={notification.id}
                                type="button"
                                onClick={() => follow(notification)}
                                className="flex w-full items-start gap-2.5 rounded-sm border border-line bg-panel-alt p-3 text-left transition-colors duration-1 ease-standard hover:bg-sunken/60"
                            >
                                <span
                                    className={`mt-1.5 size-1.5 shrink-0 rounded-full ${
                                        notification.read_at ? 'bg-line' : 'bg-ink'
                                    }`}
                                />
                                <span className="min-w-0 flex-1">
                                    <span className="block text-[13px] font-medium text-ink">
                                        {notification.title}
                                    </span>
                                    {notification.body && (
                                        <span className="mt-0.5 block text-[11px] text-ink-3">
                                            {notification.body}
                                        </span>
                                    )}
                                    <span className="mt-1 block text-[10px] text-ink-4">
                                        {relativeTime(notification.created_at)}
                                    </span>
                                </span>
                            </button>
                        ))
                    )}
                </div>
            </SheetContent>
        </Sheet>
    );
}
