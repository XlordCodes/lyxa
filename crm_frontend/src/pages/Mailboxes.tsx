import { toast } from 'sonner';

import {
    Mailbox,
    useDisconnectMailbox,
    useMailboxes,
    useStartSignIn,
    useSyncMailbox,
} from '@/hooks/useMailboxes';
import { errorMessage } from '@/lib/pagination';
import { useCanWrite } from '@/hooks/useCanWrite';
import { ListState } from '@/components/ui/list-state';
import { Button } from '@/components/ui/button';
import { Card, CardContent } from '@/components/ui/card';

/**
 * The mailboxes this workspace reads, and whether each one still works.
 *
 * A mailbox that stops syncing is the quiet failure this screen exists for: the
 * connection stays in the list, and it says what the provider said, so somebody
 * can sign in again instead of wondering why a customer's replies never arrived.
 */
export default function Mailboxes() {
    const mailboxes = useMailboxes();
    const start = useStartSignIn();
    const sync = useSyncMailbox();
    const disconnect = useDisconnectMailbox();
    const canWrite = useCanWrite();

    const rows = (mailboxes.data ?? []) as Mailbox[];
    const status = mailboxes.isLoading
        ? 'loading'
        : mailboxes.isError
          ? 'error'
          : rows.length === 0
            ? 'empty'
            : 'ready';

    const onSync = (id: number) => {
        sync.mutate(id, {
            onSuccess: (counts) => {
                toast.success(`${counts.created} new, ${counts.skipped} already here`);
            },
            onError: (error) => toast.error(errorMessage(error) || 'The mailbox was not read'),
        });
    };

    const onDisconnect = (id: number) => {
        disconnect.mutate(id, {
            onSuccess: () => toast.success('Disconnected, and the mail already filed stays'),
            onError: (error) => toast.error(errorMessage(error) || 'The mailbox was not disconnected'),
        });
    };

    return (
        <div className="px-8 pt-8 animate-in fade-in duration-500">
            <h1 className="mb-2 text-2xl font-bold tracking-tight text-ink">Mailboxes</h1>
            <p className="mb-6 text-[13px] font-medium text-ink-3">
                Connect the mailbox whose mail should reach a contact's timeline
            </p>

            {canWrite ? (
                <Button
                    className="mb-6 h-8"
                    disabled={start.isPending}
                    onClick={() => start.mutate()}
                    aria-label="Connect an Outlook mailbox"
                >
                    Connect Outlook
                </Button>
            ) : null}

            {status !== 'ready' ? (
                <ListState
                    status={status}
                    noun="mailboxes"
                    error={mailboxes.error}
                    onRetry={() => mailboxes.refetch()}
                    retrying={mailboxes.isFetching}
                    emptyTitle="No mailbox connected"
                    emptyBody={
                        canWrite
                            ? 'Connect one and its mail lands on the contacts it came from.'
                            : 'An admin or member can connect one.'
                    }
                />
            ) : (
                <ul className="flex flex-col gap-3">
                    {rows.map((mailbox) => (
                        <li key={mailbox.id}>
                            <Card className="border-line bg-panel py-0 shadow-e1">
                                <CardContent className="flex flex-col gap-3 p-4 sm:flex-row sm:items-center sm:justify-between">
                                    <div>
                                        <p className="text-body font-medium text-ink">{mailbox.address}</p>
                                        <p className="mt-0.5 text-micro text-ink-3">
                                            {mailbox.status === 'error'
                                                ? mailbox.last_error || 'This mailbox needs signing in again'
                                                : `Reading since ${new Date(mailbox.created_at ?? '').toLocaleDateString()}`}
                                        </p>
                                    </div>
                                    <div className="flex items-center gap-2">
                                        {canWrite ? (
                                        <>
                                        <Button
                                            size="sm"
                                            variant="outline"
                                            className="h-7"
                                            disabled={sync.isPending}
                                            onClick={() => onSync(mailbox.id)}
                                            aria-label={`Read ${mailbox.address} now`}
                                        >
                                            Sync now
                                        </Button>
                                        <Button
                                            size="sm"
                                            variant="ghost"
                                            className="h-7"
                                            disabled={disconnect.isPending}
                                            onClick={() => onDisconnect(mailbox.id)}
                                            aria-label={`Disconnect ${mailbox.address}`}
                                        >
                                            Disconnect
                                        </Button>
                                        </>
                                        ) : null}
                                    </div>
                                </CardContent>
                            </Card>
                        </li>
                    ))}
                </ul>
            )}
        </div>
    );
}
