import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import api from '@/lib/api';
import { NotificationList } from '@/types/notifications';

/*
  The bell. One query for the list and the unread count together, because the
  count is asked for at the same time as the list and a second request would
  only be a second way for the two to disagree.

  Polled every 60 seconds: a notification is news about work that already
  finished, so a minute late is a minute late, and a tighter interval would cost
  every open tab a request per second for nothing.
*/
export function useNotifications() {
    return useQuery({
        queryKey: ['notifications'],
        queryFn: async (): Promise<NotificationList> => {
            const response = await api.get('/notifications');
            return response.data;
        },
        staleTime: 1000 * 30,
        refetchInterval: 1000 * 60,
    });
}

export function useMarkNotificationRead() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (id: number) => {
            await api.post(`/notifications/${id}/read`);
        },
        onSuccess: () => queryClient.invalidateQueries({ queryKey: ['notifications'] }),
    });
}

export function useMarkAllNotificationsRead() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async () => {
            await api.post('/notifications/read-all');
        },
        onSuccess: () => queryClient.invalidateQueries({ queryKey: ['notifications'] }),
    });
}
