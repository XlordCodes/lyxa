import { useQuery } from '@tanstack/react-query';
import api from '@/lib/api';

export interface WhatsAppStatus {
  configured: boolean;
  reason: string | null;
}

/**
 * Can this workspace send a WhatsApp reply at all?
 *
 * The composer asks before someone types, so a workspace with no number shows
 * a disabled box and the reason instead of accepting a message the server will
 * refuse.
 */
export function useWhatsAppStatus() {
  return useQuery({
    queryKey: ['whatsapp-status'],
    queryFn: async (): Promise<WhatsAppStatus> => {
      const { data } = await api.get('/whatsapp/status');
      return data;
    },
    staleTime: 1000 * 60,
    retry: false,
  });
}
