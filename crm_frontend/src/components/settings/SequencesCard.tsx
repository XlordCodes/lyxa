// src/components/settings/SequencesCard.tsx
/**
 * Sequences: more than one message, with waits between them and a way to stop.
 *
 * What this replaces: a single-step automation with no exit, so "follow up three
 * times unless they answer" could not be written down anywhere in the product.
 *
 * Two things the card is careful about. A new sequence is saved off, and
 * switching it on is its own click, because nothing here should start messaging
 * customers because somebody typed a name and pressed enter. And the run list
 * shows why each row ended - replied, paid, switched off - because a drip that
 * keeps sending after a customer answered is the failure this feature exists to
 * avoid, and the only way to see it did not happen is to read the reasons.
 */
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Plus, Trash2 } from 'lucide-react'

import api from '@/lib/api'
import { errorMessage } from '@/lib/pagination'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { ListState } from '@/components/ui/list-state'
import { StatusPill } from '@/components/ui/status-pill'
import { useWhatsAppTemplates } from '@/hooks/useWhatsAppTemplates'

interface Step {
  position: number
  wait_minutes: number
  action: string
  channel: string | null
  template_id: number | null
  task_title: string | null
}

interface Sequence {
  id: number
  name: string
  trigger: string
  enabled: boolean
  steps: Step[]
}

interface Run {
  id: number
  step_position: number
  subject_type: string
  subject_id: number
  due_at: string
  state: string
  reason: string | null
}

/** One step as it is being written, before it is saved. */
interface DraftStep {
  wait_minutes: string
  action: 'create_task' | 'send_template'
  task_title: string
  channel: 'email' | 'whatsapp'
  template_id: string
}

const emptyStep = (): DraftStep => ({
  wait_minutes: '0',
  action: 'create_task',
  task_title: '',
  channel: 'email',
  template_id: '',
})

function describe(step: Step): string {
  const wait =
    step.wait_minutes === 0
      ? 'straight away'
      : step.wait_minutes < 60
        ? `after ${step.wait_minutes} minutes`
        : `after ${Math.round(step.wait_minutes / 60)} hours`
  if (step.action === 'create_task') return `${wait}: create the task "${step.task_title ?? ''}"`
  return `${wait}: send a template by ${step.channel ?? 'email'}`
}

export function SequencesCard() {
  const queryClient = useQueryClient()
  const { data: templates } = useWhatsAppTemplates()
  const [name, setName] = useState('')
  const [draft, setDraft] = useState<DraftStep[]>([emptyStep()])
  const [error, setError] = useState<string | null>(null)
  const [openRuns, setOpenRuns] = useState<number | null>(null)

  const sequences = useQuery({
    queryKey: ['sequences'],
    queryFn: async () => (await api.get<Sequence[]>('/sequences')).data ?? [],
  })

  const runs = useQuery({
    queryKey: ['sequence-runs', openRuns],
    enabled: openRuns !== null,
    queryFn: async () => (await api.get<Run[]>(`/sequences/${openRuns}/runs`)).data ?? [],
  })

  const create = useMutation({
    mutationFn: async () => {
      const created = await api.post<Sequence>('/sequences', { name: name.trim(), trigger: 'lead.created' })
      const steps = draft.map((step) => ({
        wait_minutes: Number(step.wait_minutes || 0),
        action: step.action,
        channel: step.action === 'send_template' ? step.channel : null,
        template_id: step.action === 'send_template' ? Number(step.template_id) : null,
        task_title: step.action === 'create_task' ? step.task_title.trim() : null,
      }))
      return (await api.put<Sequence>(`/sequences/${created.data.id}/steps`, { steps })).data
    },
    onSuccess: () => {
      setName('')
      setDraft([emptyStep()])
      setError(null)
      queryClient.invalidateQueries({ queryKey: ['sequences'] })
    },
    onError: (err) => setError(errorMessage(err) || 'The sequence was refused.'),
  })

  const toggle = useMutation({
    mutationFn: async (sequence: Sequence) =>
      (await api.post<Sequence>(`/sequences/${sequence.id}/enabled`, { enabled: !sequence.enabled })).data,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['sequences'] }),
  })

  const runNow = useMutation({
    mutationFn: async () => (await api.post('/sequences/run-due', {})).data,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['sequences'] })
      queryClient.invalidateQueries({ queryKey: ['sequence-runs'] })
    },
  })

  const rows = sequences.data ?? []

  return (
    <Card>
      <CardHeader>
        <CardTitle>Sequences</CardTitle>
        <CardDescription>
          Several steps with waits, stopping on a reply or a payment
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-6">
        <ListState
          status={
            sequences.isLoading
              ? 'loading'
              : sequences.isError
                ? 'error'
                : rows.length === 0
                  ? 'empty'
                  : 'ready'
          }
          error={sequences.error}
          noun="sequences"
          emptyTitle="No sequences yet"
          emptyBody="A sequence sends or schedules several steps, and stops on its own."
        >
          <ul className="space-y-3">
            {rows.map((sequence) => (
              <li key={sequence.id} className="rounded-sm border border-line p-3">
                <div className="flex items-center justify-between gap-3">
                  <div>
                    <p className="text-body font-medium text-ink">{sequence.name}</p>
                    <p className="text-micro text-ink-3">
                      Starts when {sequence.trigger.replace('.', ' ')}
                    </p>
                  </div>
                  <div className="flex items-center gap-2">
                    <StatusPill tone={sequence.enabled ? 'positive' : 'neutral'}>
                      {sequence.enabled ? 'On' : 'Off'}
                    </StatusPill>
                    <Button
                      size="sm"
                      variant="ghost"
                      className="h-8"
                      onClick={() => toggle.mutate(sequence)}
                    >
                      {sequence.enabled ? 'Switch off' : 'Switch on'}
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      className="h-8"
                      onClick={() => setOpenRuns(openRuns === sequence.id ? null : sequence.id)}
                    >
                      Runs
                    </Button>
                  </div>
                </div>
                <ol className="mt-2 space-y-1 text-micro text-ink-2">
                  {sequence.steps.map((step) => (
                    <li key={step.position}>
                      {step.position}. {describe(step)}
                    </li>
                  ))}
                </ol>
                {openRuns === sequence.id ? (
                  <div className="mt-3">
                    {runs.isLoading ? <p className="text-micro text-ink-3">Loading runs…</p> : null}
                    {(runs.data ?? []).length === 0 && !runs.isLoading ? (
                      <p className="text-micro text-ink-3">Nothing has run yet.</p>
                    ) : null}
                    <ul className="space-y-1 text-micro">
                      {(runs.data ?? []).map((run) => (
                        <li key={run.id}>
                          Step {run.step_position} · {run.state}
                          {run.reason ? ` · ${run.reason}` : ''}
                        </li>
                      ))}
                    </ul>
                  </div>
                ) : null}
              </li>
            ))}
          </ul>
        </ListState>

        <div className="space-y-3 border-t border-line pt-4">
          <div className="space-y-1">
            <Label htmlFor="sequence-name">New sequence</Label>
            <Input
              id="sequence-name"
              value={name}
              onChange={(event) => setName(event.target.value)}
              placeholder="Three follow-ups after a new lead"
              className="h-9"
            />
          </div>

          {draft.map((step, index) => (
            <div key={index} className="grid gap-2 sm:grid-cols-4">
              <Input
                aria-label={`Wait minutes for step ${index + 1}`}
                inputMode="numeric"
                value={step.wait_minutes}
                onChange={(event) =>
                  setDraft(draft.map((s, i) => (i === index ? { ...s, wait_minutes: event.target.value } : s)))
                }
                placeholder="Wait (minutes)"
                className="h-9"
              />
              <select
                aria-label={`What step ${index + 1} does`}
                value={step.action}
                onChange={(event) =>
                  setDraft(
                    draft.map((s, i) =>
                      i === index ? { ...s, action: event.target.value as DraftStep['action'] } : s,
                    ),
                  )
                }
                className="h-9 rounded-sm border border-line bg-panel px-2 text-body"
              >
                <option value="create_task">Create a task</option>
                <option value="send_template">Send a template</option>
              </select>
              {step.action === 'create_task' ? (
                <Input
                  aria-label={`Task title for step ${index + 1}`}
                  value={step.task_title}
                  onChange={(event) =>
                    setDraft(draft.map((s, i) => (i === index ? { ...s, task_title: event.target.value } : s)))
                  }
                  placeholder="Task title"
                  className="h-9 sm:col-span-2"
                />
              ) : (
                <>
                  <select
                    aria-label={`Channel for step ${index + 1}`}
                    value={step.channel}
                    onChange={(event) =>
                      setDraft(
                        draft.map((s, i) =>
                          i === index ? { ...s, channel: event.target.value as DraftStep['channel'] } : s,
                        ),
                      )
                    }
                    className="h-9 rounded-sm border border-line bg-panel px-2 text-body"
                  >
                    <option value="email">Email</option>
                    <option value="whatsapp">WhatsApp</option>
                  </select>
                  <select
                    aria-label={`Template for step ${index + 1}`}
                    value={step.template_id}
                    onChange={(event) =>
                      setDraft(draft.map((s, i) => (i === index ? { ...s, template_id: event.target.value } : s)))
                    }
                    className="h-9 rounded-sm border border-line bg-panel px-2 text-body"
                  >
                    <option value="">Pick a template</option>
                    {(templates ?? []).map((template) => (
                      <option key={template.id} value={String(template.id)}>
                        {template.name}
                      </option>
                    ))}
                  </select>
                </>
              )}
            </div>
          ))}

          <div className="flex flex-wrap items-center gap-2">
            <Button variant="ghost" size="sm" className="h-8" onClick={() => setDraft([...draft, emptyStep()])}>
              <Plus className="mr-1 size-3.5" />
              Add a step
            </Button>
            {draft.length > 1 ? (
              <Button
                variant="ghost"
                size="sm"
                className="h-8"
                onClick={() => setDraft(draft.slice(0, -1))}
              >
                <Trash2 className="mr-1 size-3.5" />
                Remove the last step
              </Button>
            ) : null}
            <Button
              size="sm"
              className="h-8"
              disabled={create.isPending || !name.trim()}
              onClick={() => create.mutate()}
            >
              {create.isPending ? 'Saving…' : 'Save sequence'}
            </Button>
            <Button
              size="sm"
              variant="ghost"
              className="h-8"
              disabled={runNow.isPending}
              onClick={() => runNow.mutate()}
            >
              Run what is due
            </Button>
          </div>
          {error ? (
            <p role="alert" className="text-micro text-risk">
              {error}
            </p>
          ) : null}
        </div>
      </CardContent>
    </Card>
  )
}
