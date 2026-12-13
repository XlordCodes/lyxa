import { useInfiniteQuery } from '@tanstack/react-query';
import api from '@/lib/api';
import { ChatMessage } from '@/types/chat';

export interface ChatPage {
    items: ChatMessage[];
    next_before: number | null;
}

/*
  A thread, one page at a time, newest page first.

  The route used to answer with the newest fifty and nothing else, so a longer
  conversation simply stopped - the older messages were not hidden behind a
  button, they were never sent. The cursor is the id of the oldest message in
  hand, and the pages are joined newest-first so the thread reads in order once
  it is reversed for display.
*/
export function useMessages(conversationId: number | null, limit = 50) {
    const query = useInfiniteQuery({
        queryKey: ['messages', conversationId, limit],
        initialPageParam: null as number | null,
        queryFn: async ({ pageParam }): Promise<ChatPage> => {
            const params = new URLSearchParams({ limit: String(limit) });
            if (pageParam) params.set('before', String(pageParam));
            const response = await api.get(
                `/chat/conversations/${conversationId}?${params.toString()}`
            );
            return { items: response.data?.items ?? [], next_before: response.data?.next_before ?? null };
        },
        getNextPageParam: (last: ChatPage) => last.next_before ?? undefined,
        enabled: !!conversationId,
        staleTime: 1000 * 30,
    });

    const messages = (query.data?.pages ?? []).flatMap((page) => page.items);

    return { ...query, messages };
}
