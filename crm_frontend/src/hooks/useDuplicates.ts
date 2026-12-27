import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import api from '@/lib/api';

/** One side of a candidate pair. */
export interface DuplicateRecord {
    id: number;
    name: string;
    phone?: string | null;
    email?: string | null;
    domain?: string | null;
}

/** Two records that may be one, and the reason each pair is on the list. */
export interface DuplicatePair {
    keep: DuplicateRecord;
    other: DuplicateRecord;
    reasons: string[];
}

/**
 * The pairs of records in this workspace that may be one record.
 *
 * The reason travels with the pair because "these two look alike" is not something
 * a person can act on: the list has to say why it thinks so, or somebody has to
 * check every pair by hand.
 */
export function useDuplicateContacts() {
    return useQuery({
        queryKey: ['duplicates', 'contacts'],
        queryFn: async () => (await api.get('/contacts/duplicates')).data as DuplicatePair[],
    });
}

export function useDuplicateCompanies() {
    return useQuery({
        queryKey: ['duplicates', 'companies'],
        queryFn: async () => (await api.get('/companies/duplicates')).data as DuplicatePair[],
    });
}

/** Fold one record into the other. The caller says which one survives. */
export function useMergeRecords(kind: 'contacts' | 'companies') {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async ({ keepId, mergeId }: { keepId: number; mergeId: number }) => {
            // Two literal paths rather than one built from `kind`: the payload
            // check reads this file against the API's routes, and a template string
            // is a route it cannot resolve - it said so, and it was right to.
            const path = kind === 'contacts' ? '/contacts/merge' : '/companies/merge';
            const response = await api.post(path, {
                keep_id: keepId,
                merge_id: mergeId,
            });
            return response.data as { kept: number; merged: number; moved: Record<string, number> };
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['duplicates'] });
            queryClient.invalidateQueries({ queryKey: [kind] });
        },
    });
}
