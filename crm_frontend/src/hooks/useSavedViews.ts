import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'

import api from '@/lib/api'
import { errorMessage } from '@/lib/pagination'
import { isUnauthorized } from '@/lib/failure'

/**
 * Saved views: the filters a person uses more than once, named.
 *
 * The screen sends the same filters it is already applying to the list, and the
 * server refuses anything the list endpoint on that screen does not take. So a
 * view can never show a list the screen could not show - which is the only
 * reason saving one is safe.
 */
export type SavedViewEntity = 'leads' | 'deals' | 'contacts'

export interface SavedView {
    id: number
    entity: SavedViewEntity
    name: string
    filters: Record<string, unknown>
    created_at?: string | null
}

export function useSavedViews(entity: SavedViewEntity) {
    const queryClient = useQueryClient()
    const key = ['saved-views', entity]

    const views = useQuery({
        queryKey: key,
        queryFn: async () =>
            (await api.get<SavedView[]>(`/saved-views?entity=${entity}`)).data,
    })

    const refresh = () => queryClient.invalidateQueries({ queryKey: key })
    const failed = (error: unknown) => {
        if (isUnauthorized(error)) return
        toast.error(errorMessage(error))
    }

    const create = useMutation({
        mutationFn: async ({ name, filters }: { name: string; filters: Record<string, unknown> }) =>
            (await api.post<SavedView>('/saved-views', { entity, name, filters })).data,
        onSuccess: (view) => {
            toast.success(`Saved as ${view.name}`)
            refresh()
        },
        onError: failed,
    })

    const update = useMutation({
        mutationFn: async ({
            id,
            name,
            filters,
        }: {
            id: number
            name?: string
            filters?: Record<string, unknown>
        }) => (await api.patch<SavedView>(`/saved-views/${id}`, { name, filters })).data,
        onSuccess: (view) => {
            toast.success(`${view.name} updated`)
            refresh()
        },
        onError: failed,
    })

    const remove = useMutation({
        mutationFn: async (id: number) => (await api.delete(`/saved-views/${id}`)).data,
        onSuccess: () => {
            toast.success('View deleted. The records it pointed at are untouched.')
            refresh()
        },
        onError: failed,
    })

    return { views, create, update, remove }
}
