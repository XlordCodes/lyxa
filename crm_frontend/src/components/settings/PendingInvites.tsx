/**
 * The invitations nobody has accepted yet, with a way to send them again.
 *
 * A resend route existed and needed an invite id, and nothing in the product
 * listed an invitation - so an admin whose invitation was filtered as spam could
 * see the seat was taken and do nothing about it. This is the list that gives
 * the route something to act on, and it says when each one expires, because a
 * resend of a link that has already died is not the answer.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';

import api from '@/lib/api';
import { errorMessage } from '@/lib/pagination';
import { formatDate } from '@/lib/dates';
import { Button } from '@/components/ui/button';

interface OpenInvite {
    id: number;
    email: string;
    role_name: string | null;
    expires_at: string;
    created_at: string;
}

export function PendingInvites() {
    const queryClient = useQueryClient();
    const invites = useQuery({
        queryKey: ['open-invites'],
        queryFn: async (): Promise<OpenInvite[]> => {
            const { data } = await api.get<OpenInvite[]>('/auth/users/invites');
            return data;
        },
    });

    const resend = useMutation({
        mutationFn: async (invite: OpenInvite) => {
            await api.post(`/auth/users/invite/${invite.id}/resend`);
            return invite.email;
        },
        onSuccess: (email) => {
            toast.success(`Invitation sent again to ${email}. The old link no longer works.`);
            queryClient.invalidateQueries({ queryKey: ['open-invites'] });
        },
        onError: (error) => {
            toast.error(errorMessage(error) || 'Could not resend that invitation');
        },
    });

    const rows = invites.data ?? [];
    // Nothing pending is the normal state, and an empty box with a heading would
    // read like something failed to load.
    if (!rows.length) return null;

    return (
        <div className="mt-6 border-t border-line pt-4">
            <h4 className="text-micro font-medium text-ink-3">Invitations not accepted yet</h4>
            <ul className="mt-2 space-y-1">
                {rows.map((invite) => (
                    <li key={invite.id} className="flex items-center justify-between gap-3 text-micro text-ink-2">
                        <span className="truncate">
                            {invite.email}
                            {invite.role_name ? ` · ${invite.role_name}` : ''} · expires {formatDate(invite.expires_at)}
                        </span>
                        <Button
                            type="button"
                            variant="outline"
                            size="sm"
                            onClick={() => resend.mutate(invite)}
                            disabled={resend.isPending}
                        >
                            Resend
                        </Button>
                    </li>
                ))}
            </ul>
        </div>
    );
}
