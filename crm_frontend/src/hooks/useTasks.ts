import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import api from '@/lib/api'

export type TaskStatus = 'open' | 'done' | 'cancelled'

export interface Task {
  id: number
  owner_id: number
  created_by: number | null
  title: string
  notes: string | null
  due_at: string | null
  status: TaskStatus
  completed_at: string | null
  contact_id: number | null
  deal_id: number | null
  lead_id: number | null
  conversation_id: number | null
  created_at: string | null
  updated_at: string | null
}

export type TaskRecord = 'contact' | 'deal' | 'lead' | 'conversation'

export interface TaskDraft {
  title: string
  due_at?: string | null
  notes?: string | null
  owner_id?: number | null
  contact_id?: number
  deal_id?: number
  lead_id?: number
  conversation_id?: number
}

/** The tasks for one record, oldest due first. */
export function useRecordTasks(record: TaskRecord, recordId: number | null) {
  return useQuery({
    queryKey: ['tasks', record, recordId],
    enabled: recordId !== null,
    queryFn: async (): Promise<Task[]> => {
      const response = await api.get<Task[]>('/tasks', {
        params: { record, record_id: recordId },
      })
      return response.data
    },
  })
}

/** Everything the caller may see, for a page that shows all of it. */
export function useTasks(params: { owner_id?: number; status?: TaskStatus } = {}) {
  return useQuery({
    queryKey: ['tasks', 'list', params],
    queryFn: async (): Promise<Task[]> => {
      const response = await api.get<Task[]>('/tasks', { params })
      return response.data
    },
  })
}

export function useCreateTask() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (draft: TaskDraft): Promise<Task> => {
      const response = await api.post<Task>('/tasks', draft)
      return response.data
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['tasks'] }),
  })
}

/** Move a task to another day, or take the date off it. */
export function useUpdateTask() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async ({ id, due_at }: { id: number; due_at: string | null }): Promise<Task> => {
      const response = await api.patch<Task>(`/tasks/${id}`, { due_at })
      return response.data
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['tasks'] }),
  })
}

export function useCloseTask() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async ({ id, cancel }: { id: number; cancel?: boolean }): Promise<Task> => {
      // Two calls, not one template with a word chosen inside it: the route
      // guard reads the path the frontend calls, and a path it cannot read is a
      // 404 it cannot catch.
      if (cancel) {
        const cancelled = await api.post<Task>(`/tasks/${id}/cancel`)
        return cancelled.data
      }
      const response = await api.post<Task>(`/tasks/${id}/complete`)
      return response.data
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['tasks'] }),
  })
}
