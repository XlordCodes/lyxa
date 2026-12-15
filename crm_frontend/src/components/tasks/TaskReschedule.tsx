import { useState } from 'react'
import { format } from 'date-fns'
import { toast } from 'sonner'

import { errorMessage } from '@/lib/pagination'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { useUpdateTask } from '@/hooks/useTasks'
import type { Task } from '@/hooks/useTasks'

/** The input wants a local wall-clock string, the API wants UTC. */
function toInputValue(due: string | null): string {
  const date = due ? new Date(due) : new Date()
  if (!due) date.setHours(9, 0, 0, 0)
  return format(date, "yyyy-MM-dd'T'HH:mm")
}

/**
 * Move a task to another day, or take the date off it.
 *
 * A reminder you cannot reschedule is a reminder people stop writing: the call
 * slips to tomorrow and the only way out of today's list is to close the task
 * and write a new one, which loses the record it hangs off. So the row carries
 * the control, the current date is the starting point, and "No date" is a real
 * answer rather than a hidden one.
 */
export function TaskReschedule({ task, label }: { task: Task; label?: string }) {
  const update = useUpdateTask()
  const [open, setOpen] = useState(false)
  const [value, setValue] = useState(() => toInputValue(task.due_at))

  const save = (due_at: string | null) => {
    update.mutate(
      { id: task.id, due_at },
      {
        onSuccess: () => {
          toast.success(due_at ? 'Task moved.' : 'Date taken off the task.')
          setOpen(false)
        },
        onError: (error: unknown) =>
          toast.error(errorMessage(error) || 'Could not move that task.'),
      },
    )
  }

  if (!open) {
    return (
      <button
        type="button"
        aria-label={`Reschedule: ${task.title}`}
        className="shrink-0 text-micro text-ink-3 underline hover:text-ink"
        onClick={() => setOpen(true)}
      >
        {label ?? 'Move'}
      </button>
    )
  }

  return (
    <div className="mt-1 w-full basis-full space-y-2 rounded-sm border border-line p-2">
      <div>
        <Label htmlFor={`task-due-${task.id}`} className="text-micro text-ink-2">
          Move &ldquo;{task.title}&rdquo; to
        </Label>
        <Input
          id={`task-due-${task.id}`}
          type="datetime-local"
          value={value}
          onChange={(event) => setValue(event.target.value)}
          className="h-8"
        />
      </div>
      <div className="flex flex-wrap justify-end gap-2">
        <Button type="button" variant="ghost" size="sm" onClick={() => setOpen(false)}>
          Cancel
        </Button>
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={update.isPending}
          onClick={() => save(null)}
        >
          No date
        </Button>
        <Button
          type="button"
          size="sm"
          disabled={update.isPending || !value}
          onClick={() => save(new Date(value).toISOString())}
        >
          Save date
        </Button>
      </div>
    </div>
  )
}
