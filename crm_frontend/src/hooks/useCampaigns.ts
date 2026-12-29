// src/hooks/useCampaigns.ts
/**
 * Campaigns and segments: the builder's data.
 *
 * A preview is a first-class call, not a guess made in the browser: the server
 * decides who matches and who may be messaged, and the screen shows both
 * numbers before anything is queued. That is the only way the "eligible" figure
 * on the button can be trusted.
 */

import { errorMessage } from '@/lib/pagination'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import api from '@/lib/api';

export interface SegmentField {
  name: string;
  label: string;
  ops: string[];
  type: 'text' | 'date' | 'boolean';
}

export interface SegmentRule {
  field: string;
  op: string;
  value: string | boolean | null;
}

export interface SegmentDefinition {
  match: 'all' | 'any';
  rules: SegmentRule[];
}

export interface Segment {
  id: number;
  name: string;
  definition: SegmentDefinition;
  described: string;
  created_at: string;
}

export interface PlanSample {
  contact_id: number;
  name: string;
  values: string[];
  missing: string | null;
  text: string | null;
}

export interface CampaignPlan {
  matched: number;
  eligible: number;
  skipped: { contact_id: number; name: string; reason: string }[];
  sample: PlanSample[];
}

export interface CampaignSummary {
  id: number;
  name: string;
  channel: string;
  template_name: string;
  language_code: string;
  status: string;
  scheduled_at: string | null;
  created_at: string;
  completed_at: string | null;
  counts: Record<string, number>;
}

export interface CampaignRecipient {
  to: string;
  name: string | null;
  status: string;
  reason: string | null;
  rendered: string | null;
}

export interface CampaignDetail extends CampaignSummary {
  language_code: string;
  personalisation: string[];
  segment: { id: number; name: string; definition: SegmentDefinition } | null;
  recipients: number;
  reasons: { reason: string; count: number }[];
  delivered: CampaignRecipient[];
  delivered_total: number;
  not_sent: CampaignRecipient[];
  not_sent_total: number;
}

export interface ResendHeldResult {
  requeued: number;
  campaign: CampaignDetail;
}

export function campaignErrorMessage(error: unknown): string {
  return errorMessage(error) || 'Unexpected error';
}

export function useSegmentFields() {
  return useQuery({
    queryKey: ['segment-fields'],
    queryFn: async () => {
      const response = await api.get<{ fields: SegmentField[]; matches: string[] }>(
        '/segments/fields',
      );
      return response.data;
    },
    staleTime: Infinity,
  });
}

export function useSegments() {
  return useQuery({
    queryKey: ['segments'],
    queryFn: async (): Promise<Segment[]> => {
      const response = await api.get<Segment[]>('/segments');
      return response.data ?? [];
    },
  });
}

export function useCreateSegment() {
  const queryClient = useQueryClient();
  return useMutation<Segment, Error, { name: string; definition: SegmentDefinition }>({
    mutationFn: async (payload) => {
      const response = await api.post<Segment>('/segments', payload);
      return response.data;
    },
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: ['segments'] });
    },
  });
}

export function usePreviewSegment() {
  return useMutation<
    CampaignPlan,
    Error,
    {
      segment_id?: number;
      definition?: SegmentDefinition;
      channel: string;
      template_name: string;
      language_code?: string;
      personalisation: string[];
    }
  >({
    mutationFn: async (payload) => {
      const response = await api.post<CampaignPlan>('/segments/preview', payload);
      return response.data;
    },
  });
}

export function useCreateCampaign() {
  const queryClient = useQueryClient();
  return useMutation<
    CampaignDetail,
    Error,
    {
      name: string;
      channel: string;
      segment_id: number;
      template_name: string;
      language_code?: string;
      personalisation: string[];
      email_subject?: string;
      email_body?: string;
    }
  >({
    mutationFn: async (payload) => {
      const response = await api.post<CampaignDetail>('/campaigns', payload);
      return response.data;
    },
    onSuccess: (campaign) => {
      const eligible = campaign.counts.pending ?? 0;
      toast.success(`"${campaign.name}" queued for ${eligible} ${eligible === 1 ? 'person' : 'people'}`);
    },
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: ['campaigns'] });
    },
  });
}

/**
 * Send again the messages the per-minute limit stopped.
 *
 * The rows, their numbers and what they would say are already written, so this
 * is one call about one campaign rather than a campaign built a second time.
 * The day's allowance is taken again by the server, and a day with no room comes
 * back as the same sentence the send screen shows.
 */
export function useResendHeld() {
  const queryClient = useQueryClient();
  return useMutation<ResendHeldResult, Error, number>({
    mutationFn: async (campaignId) => {
      const response = await api.post<ResendHeldResult>(
        `/campaigns/${campaignId}/resend-held`,
      );
      return response.data;
    },
    onSuccess: (result) => {
      const n = result.requeued;
      toast.success(`${n} ${n === 1 ? 'message' : 'messages'} queued again`);
    },
    onSettled: (_data, _error, campaignId) => {
      queryClient.invalidateQueries({ queryKey: ['campaigns'] });
      queryClient.invalidateQueries({ queryKey: ['campaign', campaignId] });
      // The second attempt takes part of the day again, so the bar on this
      // screen has to read the counter rather than the number it drew before.
      queryClient.invalidateQueries({ queryKey: ['send-allowance'] });
    },
  });
}

export function useCampaigns() {
  return useQuery({
    queryKey: ['campaigns'],
    queryFn: async (): Promise<CampaignSummary[]> => {
      const response = await api.get<CampaignSummary[]>('/campaigns');
      return response.data ?? [];
    },
    refetchInterval: 15000,
  });
}

export function useCampaignDetail(id: number | null) {
  return useQuery({
    queryKey: ['campaign', id],
    enabled: id !== null,
    queryFn: async (): Promise<CampaignDetail> => {
      const response = await api.get<CampaignDetail>(`/campaigns/${id}`);
      return response.data;
    },
    refetchInterval: 10000,
  });
}
