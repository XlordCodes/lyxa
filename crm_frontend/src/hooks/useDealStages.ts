import { useQuery } from '@tanstack/react-query';
import api from '@/lib/api';
import { DealStageRow } from '@/types/crm';

/**
 * The columns on this workspace's board, left to right.
 *
 * The board used to hardcode six stages. They are rows the business owns now, so
 * the screen asks which ones it has: a workspace that renamed "proposal" to "Site
 * visit" sees its own word, and one that added "Awaiting PO" sees seven columns.
 */
export function useDealStages() {
    return useQuery({
        queryKey: ['deal-stages'],
        queryFn: async () => (await api.get('/stages')).data as DealStageRow[],
        // A board's stages change when somebody changes them, not between two
        // renders of one screen.
        staleTime: 5 * 60 * 1000,
    });
}

/** The stage a deal stands in, from the board it came with. */
export function stageOf(stages: DealStageRow[], deal: { stage_id?: number | null }) {
    return stages.find((stage) => stage.id === deal.stage_id) ?? null;
}
