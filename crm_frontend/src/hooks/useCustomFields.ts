import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import api from '@/lib/api';

/** One field a workspace defined for its contacts or its companies. */
export interface FieldDefinition {
    id: number;
    entity: 'contact' | 'company';
    key: string;
    label: string;
    field_type: 'text' | 'number' | 'date' | 'boolean' | 'select';
    options?: string[] | null;
    required: boolean;
    position: number;
}

export interface FieldDraft {
    entity: 'contact' | 'company';
    key: string;
    label: string;
    field_type: FieldDefinition['field_type'];
    options?: string[] | null;
    required?: boolean;
}

/** The fields this workspace defined for one record type, in form order. */
export function useFieldDefinitions(entity: 'contact' | 'company') {
    return useQuery({
        queryKey: ['custom-fields', entity],
        queryFn: async () =>
            (await api.get('/custom-fields', { params: { entity } })).data as FieldDefinition[],
    });
}

/** Define a field. The key is the identifier; the label is what a person reads. */
export function useCreateField() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (draft: FieldDraft) => {
            const response = await api.post('/custom-fields', draft);
            return response.data as FieldDefinition;
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['custom-fields'] });
        },
    });
}

/**
 * Set some of a record's values, checked against the definitions.
 *
 * The API refuses the whole payload when one value does not fit, and names the
 * field, so a form can show which one to fix instead of saving half of it.
 */
export function useSetFieldValues(entity: 'contact' | 'company', recordId: number) {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (values: Record<string, unknown>) => {
            // Two literal calls rather than one path held in a variable: the
            // action inventory reads this file against the API's routes, and a
            // path it cannot see is a control it reports as reaching nothing.
            if (entity === 'contact') {
                const response = await api.put(`/custom-fields/values/contact/${recordId}`, { values });
                return response.data as { id: number; custom_fields: Record<string, unknown> };
            }
            const response = await api.put(`/custom-fields/values/company/${recordId}`, { values });
            return response.data as { id: number; custom_fields: Record<string, unknown> };
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: [entity, recordId] });
        },
    });
}

/** Stop offering a field. The values already recorded under it stay recorded. */
export function useDeleteField() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (id: number) => {
            const response = await api.delete(`/custom-fields/${id}`);
            return response.data as { status: string };
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['custom-fields'] });
        },
    });
}
