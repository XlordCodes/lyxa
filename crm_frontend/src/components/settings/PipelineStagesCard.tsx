// src/components/settings/PipelineStagesCard.tsx
/**
 * The board's columns: the stages a deal moves through.
 *
 * The route has existed since stages stopped being a hardcoded list, and nothing
 * showed it, so a workspace that wanted "Awaiting PO" between proposal and won
 * had no way to add it. This is the screen.
 *
 * Who may change it comes from the API and nowhere else: `GET /stages` answers
 * any role, `POST`, `PATCH` and `DELETE` answer an admin. So everybody sees the
 * board as it is, and only an admin sees the controls that change it - a button
 * that answers 403 is worse than no button.
 */
import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'

import api from '@/lib/api'
import { useAuth } from '@/hooks/useAuth'
import { useDealStages } from '@/hooks/useDealStages'
import { ADMINS, roleAllows } from '@/lib/roles'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'

export function PipelineStagesCard() {
  const { user } = useAuth()
  const queryClient = useQueryClient()
  const { data: stages, isLoading, isError } = useDealStages()
  const [newStage, setNewStage] = useState('')
  const [renaming, setRenaming] = useState<number | null>(null)
  const [renameTo, setRenameTo] = useState('')

  const canChange = roleAllows(user?.role_name, ADMINS)
  const refresh = () => queryClient.invalidateQueries({ queryKey: ['deal-stages'] })

  const add = useMutation({
    mutationFn: async (name: string) => (await api.post('/stages', { name })).data,
    onSuccess: () => {
      setNewStage('')
      refresh()
    },
  })

  const rename = useMutation({
    mutationFn: async ({ id, name }: { id: number; name: string }) =>
      (await api.patch(`/stages/${id}`, { name })).data,
    onSuccess: () => {
      setRenaming(null)
      setRenameTo('')
      refresh()
    },
  })

  const remove = useMutation({
    mutationFn: async (id: number) => (await api.delete(`/stages/${id}`)).data,
    onSuccess: () => refresh(),
  })

  const rows = Array.isArray(stages) ? stages : []

  return (
    <section className="rounded-md border border-line bg-panel" aria-label="Pipeline stages">
      <div className="flex items-baseline justify-between border-b border-line px-4 py-2.5">
        <h2 className="text-body font-semibold text-ink">Pipeline stages</h2>
        <span className="text-micro text-ink-3">
          {isLoading
            ? 'reading the board…'
            : isError
              ? 'could not be read'
              : `${rows.length} stage${rows.length === 1 ? '' : 's'}, left to right`}
        </span>
      </div>

      <ol className="divide-y divide-line">
        {rows.map((stage) => (
          <li key={stage.id} className="flex flex-wrap items-center gap-2 px-4 py-2.5">
            {renaming === stage.id ? (
              <>
                <Input
                  aria-label={`Rename ${stage.name}`}
                  value={renameTo}
                  onChange={(event) => setRenameTo(event.target.value)}
                  className="h-8 w-48"
                />
                <Button
                  size="sm"
                  className="h-8"
                  disabled={!renameTo.trim() || rename.isPending}
                  onClick={() => rename.mutate({ id: stage.id, name: renameTo.trim() })}
                >
                  Save name
                </Button>
                <Button size="sm" variant="ghost" className="h-8" onClick={() => setRenaming(null)}>
                  Cancel
                </Button>
              </>
            ) : (
              <>
                <span className="text-label font-medium text-ink">{stage.name}</span>
                {stage.probability !== null ? (
                  <span className="text-micro text-ink-3">{stage.probability}% likely</span>
                ) : null}
                {stage.is_won ? (
                  <span className="rounded-sm border border-line bg-sunken px-1.5 py-0.5 text-[10px] text-ink-2">won</span>
                ) : null}
                {stage.is_closed && !stage.is_won ? (
                  <span className="rounded-sm border border-line bg-sunken px-1.5 py-0.5 text-[10px] text-ink-2">closed</span>
                ) : null}
                {canChange ? (
                  <span className="ml-auto flex items-center gap-1">
                    <Button
                      size="sm"
                      variant="outline"
                      className="h-7"
                      onClick={() => {
                        setRenaming(stage.id)
                        setRenameTo(stage.name)
                      }}
                    >
                      Rename
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      className="h-7 text-risk"
                      disabled={remove.isPending}
                      onClick={() => remove.mutate(stage.id)}
                    >
                      Remove
                    </Button>
                  </span>
                ) : null}
              </>
            )}
          </li>
        ))}
      </ol>

      {canChange ? (
        <div className="flex flex-wrap items-center gap-2 border-t border-line px-4 py-3">
          <Input
            aria-label="New stage name"
            placeholder="Add a stage, for example Awaiting PO"
            value={newStage}
            onChange={(event) => setNewStage(event.target.value)}
            className="h-8 w-64"
          />
          <Button
            size="sm"
            className="h-8"
            disabled={!newStage.trim() || add.isPending}
            onClick={() => add.mutate(newStage.trim())}
          >
            Add stage
          </Button>
        </div>
      ) : null}
    </section>
  )
}
