/**
 * What is due on this record, and the box to add one.
 *
 * A task is a promise with a date on it, so the list says both: what the promise
 * is and when it is due, with an overdue one marked rather than sorted to the
 * bottom. Closed tasks stay visible under a line of their own for a week's worth
 * of context - a record whose last task was done yesterday reads differently from
 * one nobody has touched.
 */
import { useState } from 'react'
import { format } from 'date-fns'
import { Check, Plus, X } from 'lucide-react'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { errorMessage } from '@/lib/pagination'
import {
  useCloseTask,
  useCreateTask,
  useRecordTasks,
  type Task,
  type TaskRecord,
} from '@/hooks/useTasks'
import { TaskReschedule } from '@/components/tasks/TaskReschedule'

interface Props {
  record: TaskRecord
  recordId: number | null
  /** Whose task it will be. Omitted means the person writing it down. */
  ownerId?: number
}

const ID_FIELD: Record<TaskRecord, 'contact_id' | 'deal_id' | 'lead_id' | 'conversation_id'> = {
  contact: 'contact_id',
  deal: 'deal_id',
  lead: 'lead_id',
  conversation: 'conversation_id',
}

function dueLabel(task: Task): string {
  if (!task.due_at) return 'No date'
  const due = new Date(task.due_at)
  const today = new Date()
  const sameDay = due.toDateString() === today.toDateString()
  return sameDay ? 'Due today' : `Due ${format(due, 'd MMM')}`
}

function isOverdue(task: Task): boolean {
  if (!task.due_at || task.status !== 'open') return false
  return new Date(task.due_at).getTime() < Date.now()
}

export function RecordTasks({ record, recordId, ownerId }: Props) {
  const { data: tasks = [], isLoading, isError, error, refetch } = useRecordTasks(record, recordId)
  const createTask = useCreateTask()
  const closeTask = useCloseTask()
  const [adding, setAdding] = useState(false)
  const [title, setTitle] = useState('')
  const [dueAt, setDueAt] = useState('')
  const [formError, setFormError] = useState<string | null>(null)

  const open = tasks.filter(task => task.status === 'open')
  const closed = tasks.filter(task => task.status !== 'open')

  const submit = () => {
    if (recordId === null) return
    const trimmed = title.trim()
    if (!trimmed) {
      setFormError('Give the task a title.')
      return
    }
    createTask.mutate(
      {
        title: trimmed,
        [ID_FIELD[record]]: recordId,
        due_at: dueAt ? new Date(dueAt).toISOString() : null,
        owner_id: ownerId ?? null,
      },
      {
        onSuccess: () => {
          setTitle('')
          setDueAt('')
          setFormError(null)
          setAdding(false)
          toast.success('Task added.')
        },
        onError: (error: unknown) => setFormError(errorMessage(error) || 'Not saved. The server refused it.'),
      },
    )
  }

  return (
    <section aria-label="Tasks" className="space-y-2">
      <div className="flex items-center justify-between">
        <h3 className="text-micro font-semibold uppercase tracking-wide text-ink-3">Tasks</h3>
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="h-7 px-2 text-micro text-ink-3 hover:text-ink"
          onClick={() => setAdding(open => !open)}
        >
          <Plus className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
          Add task
        </Button>
      </div>

      {adding ? (
        <form
          className="space-y-2 rounded-sm border border-line p-2"
          onSubmit={event => {
            event.preventDefault()
            submit()
          }}
        >
          <div className="space-y-1">
            <Label htmlFor="task-title" className="text-micro text-ink-2">
              What needs doing
            </Label>
            <Input
              id="task-title"
              value={title}
              onChange={event => setTitle(event.target.value)}
              placeholder="Call back about the quote"
              className="h-8"
              maxLength={200}
            />
          </div>
          <div className="space-y-1">
            <Label htmlFor="task-due" className="text-micro text-ink-2">
              Due
            </Label>
            <Input
              id="task-due"
              type="date"
              value={dueAt}
              onChange={event => setDueAt(event.target.value)}
              className="h-8"
            />
          </div>
          {formError ? (
            <p role="alert" className="rounded-sm border border-risk/30 bg-risk-quiet px-2 py-1.5 text-micro text-ink">
              {formError}
            </p>
          ) : null}
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" size="sm" onClick={() => setAdding(false)}>
              Cancel
            </Button>
            <Button type="submit" size="sm" disabled={createTask.isPending}>
              {createTask.isPending ? 'Saving…' : 'Save task'}
            </Button>
          </div>
        </form>
      ) : null}

      {isLoading ? (
        <p className="text-micro text-ink-3">Reading tasks…</p>
      ) : isError ? (
        <p className="text-micro text-ink-3">
          Could not read the tasks. {errorMessage(error)}{' '}
          <button type="button" className="underline" onClick={() => refetch()}>
            Try again
          </button>
        </p>
      ) : open.length === 0 && closed.length === 0 ? (
        <p className="text-micro text-ink-3">Nothing to do on this record yet.</p>
      ) : (
        <ul className="space-y-1">
          {open.map(task => (
            <li key={task.id} className="flex flex-wrap items-start gap-2">
              <button
                type="button"
                className="mt-0.5 shrink-0 rounded-sm border border-line p-0.5 text-ink-3 hover:text-ink"
                aria-label={`Mark done: ${task.title}`}
                disabled={closeTask.isPending}
                onClick={() =>
                  closeTask.mutate(
                    { id: task.id },
                    {
                      onSuccess: () => toast.success('Task closed.'),
                      onError: (error: unknown) =>
                        toast.error(errorMessage(error) || 'Could not close that task.'),
                    },
                  )
                }
              >
                <Check className="h-3 w-3" aria-hidden="true" />
              </button>
              <div className="min-w-0 flex-1">
                <p className="truncate text-body text-ink">{task.title}</p>
                <p className={`text-micro ${isOverdue(task) ? 'text-risk' : 'text-ink-3'}`}>
                  {dueLabel(task)}
                  {isOverdue(task) ? ' · overdue' : ''}
                </p>
              </div>
              <TaskReschedule task={task} />
              <button
                type="button"
                className="shrink-0 text-micro text-ink-3 underline hover:text-ink"
                aria-label={`Cancel task: ${task.title}`}
                disabled={closeTask.isPending}
                onClick={() => closeTask.mutate({ id: task.id, cancel: true })}
              >
                <X className="h-3 w-3" aria-hidden="true" />
              </button>
            </li>
          ))}
        </ul>
      )}

      {closed.length > 0 ? (
        <details className="pt-1">
          <summary className="cursor-pointer text-micro text-ink-3">
            {closed.length} closed
          </summary>
          <ul className="mt-1 space-y-1">
            {closed.map(task => (
              <li key={task.id} className="flex items-baseline justify-between gap-2">
                <span className="truncate text-micro text-ink-3 line-through">{task.title}</span>
                <span className="shrink-0 text-micro text-ink-3">
                  {task.status === 'cancelled' ? 'cancelled' : 'done'}
                </span>
              </li>
            ))}
          </ul>
        </details>
      ) : null}
    </section>
  )
}
