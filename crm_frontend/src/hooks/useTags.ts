import { useQuery } from '@tanstack/react-query';
import api from '@/lib/api';

export interface WorkspaceTag {
    id: number;
    name: string;
    count: number;
}

/**
 * Every label the workspace uses, with how many records carry each.
 *
 * The count is what makes the list usable as a filter: a label nobody uses is one
 * somebody meant to remove, and a filter menu full of those is noise.
 */
export function useWorkspaceTags() {
    return useQuery({
        queryKey: ['tags'],
        queryFn: async (): Promise<WorkspaceTag[]> => {
            const response = await api.get<WorkspaceTag[]>('/tags');
            return response.data ?? [];
        },
        staleTime: 30_000,
    });
}
