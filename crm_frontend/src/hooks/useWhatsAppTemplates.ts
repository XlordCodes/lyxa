// src/hooks/useWhatsAppTemplates.ts
/**
 * Templates: the list, and the three things a person can do to it.
 *
 * A failure here is inline on the page (the list did not load) or on the form
 * (the draft was refused), per lib/failure.ts. The one toast is the sync,
 * because it reports a side effect on rows the person is already looking at.
 */

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import api from '@/lib/api';
import {
  TemplateSyncResult,
  WhatsAppTemplate,
  WhatsAppTemplateCreate,
} from '@/types/whatsappTemplates';
import { errorMessage } from '@/lib/pagination';

export function templateErrorMessage(error: unknown): string {
  // The shared reader, so a template the server refused reads as the server's
  // sentence rather than axios's "Request failed with status code 400".
  return errorMessage(error);
}

export function useWhatsAppTemplates() {
  return useQuery({
    queryKey: ['whatsapp-templates'],
    queryFn: async (): Promise<WhatsAppTemplate[]> => {
      const response = await api.get<WhatsAppTemplate[]>('/whatsapp/templates');
      return response.data ?? [];
    },
    staleTime: 1000 * 30,
  });
}

export function useCreateWhatsAppTemplate() {
  const queryClient = useQueryClient();

  return useMutation<WhatsAppTemplate, Error, WhatsAppTemplateCreate>({
    mutationFn: async (draft) => {
      const response = await api.post<WhatsAppTemplate>('/whatsapp/templates', draft);
      return response.data;
    },
    onSuccess: (template) => {
      toast.success(`Draft '${template.name}' saved`);
    },
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: ['whatsapp-templates'] });
    },
  });
}

export function useSubmitWhatsAppTemplate() {
  const queryClient = useQueryClient();

  return useMutation<WhatsAppTemplate, Error, number>({
    mutationFn: async (id) => {
      const response = await api.post<WhatsAppTemplate>(`/whatsapp/templates/${id}/submit`);
      return response.data;
    },
    onSuccess: (template) => {
      toast.success(`'${template.name}' sent to Meta for review`);
    },
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: ['whatsapp-templates'] });
    },
  });
}

export function useSyncWhatsAppTemplates() {
  const queryClient = useQueryClient();

  return useMutation<TemplateSyncResult, Error>({
    mutationFn: async () => {
      const response = await api.post<TemplateSyncResult>('/whatsapp/templates/sync');
      return response.data;
    },
    onSuccess: (result) => {
      toast.success(
        result.updated === 0
          ? `Checked ${result.checked}; Meta had nothing new`
          : `Checked ${result.checked}; updated ${result.updated}`,
      );
    },
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: ['whatsapp-templates'] });
    },
  });
}
