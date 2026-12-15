import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import api from '@/lib/api';

export function useLeadMessages(phoneNumber: string | null) {
  return useQuery({
    queryKey: ['messages', phoneNumber],
    queryFn: async () => {
      if (!phoneNumber) return [];
      const { data } = await api.get(`/messages?from_number=${encodeURIComponent(phoneNumber)}`);
      return data;
    },
    enabled: !!phoneNumber,
  });
}

export function useSendWhatsApp() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async ({
      to_number,
      message,
    }: {
      to_number: string;
      message: string;
      /** The thread the message belongs to, so that thread refetches. */
      conversationId?: number;
    }) => {
      const { data } = await api.post('/whatsapp/send-text', {
        to_number,
        message,
      });
      return data;
    },
    onSuccess: (_, variables) => {
      // The send wrote a row, so the thread that shows it is now stale.
      queryClient.invalidateQueries({ queryKey: ['messages', variables.to_number] });
      if (variables.conversationId) {
        queryClient.invalidateQueries({ queryKey: ['messages', variables.conversationId] });
      }
      queryClient.invalidateQueries({ queryKey: ['conversations'] });
    },
  });
}

export function useSendEmail() {
  return useMutation({
    mutationFn: async ({ to_email, subject, body_html }: { to_email: string; subject: string; body_html: string }) => {
      // /email/send-email, not /send-email. The emailer router is mounted under
      // /email, so the short path answered 404 and sending a message from a lead
      // failed with a generic error while the server was fine all along.
      const { data } = await api.post('/email/send-email', {
        to_email,
        subject,
        template_name: 'custom',
        context: { body: body_html },
      });
      return data;
    },
  });
}
