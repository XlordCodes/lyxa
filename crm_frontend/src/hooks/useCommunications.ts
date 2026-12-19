import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import api from '@/lib/api';
import { refreshAfterRefusedSend, refreshAfterSend } from '@/lib/afterSend';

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
      refreshAfterSend(queryClient, {
        conversationId: variables.conversationId,
        toNumber: variables.to_number,
      });
    },
    onError: (_, variables) => {
      // A refusal can still be a fact about the number - a 131026 writes
      // not_on on the customer - so the state the screen shows is refreshed
      // even though nothing was sent.
      refreshAfterRefusedSend(queryClient, {
        conversationId: variables.conversationId,
        toNumber: variables.to_number,
      });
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
