/**
 * Everything somebody has to do, in one place.
 *
 * The record panels answer "what is due on this customer". This answers "what do
 * I have to do today", which is the question people actually open a CRM with in
 * the morning. Grouped by when it is due rather than by which record it hangs
 * off, because the date is what makes a task late.
 */
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { format } from 'date-fns'
import { Check, X } from 'lucide-react'
import { toast } from 'sonner'

import { ListState } from '@/components/ui/list-state'
import { errorMessage } from '@/lib/pagination'
import { useCloseTask, useTasks, type Task, type TaskStatus } from '@/hooks/useTasks'
import { TaskReschedule } from '@/components/tasks/TaskReschedule'
import { useCanWrite } from '@/hooks/useCanWrite'

type Group = { label: string; tasks: Task[] }

const startOfDay = (date: Date) => new Date(date.getFullYear(), date.getMonth(), date.getDate())

/** Overdue, today, this week, later, undated - in the order they cost money. */
function groupTasks(tasks: Task[]): Group[] {
  const today = startOfDay(new Date())
  const week = new Date(today.getTime() + 7 * 24 * 60 * 60 * 1000)
  const groups: Group[] = [
    { label: 'Overdue', tasks: [] },
    { label: 'Today', tasks: [] },
    { label: 'This week', tasks: [] },
    { label: 'Later', tasks: [] },
    { label: 'No date', tasks: [] },
  ]

  for (const task of tasks) {
    if (!task.due_at) {
      groups[4].tasks.push(task)
      continue
    }
    const due = new Date(task.due_at)
    if (due < today) groups[0].tasks.push(task)
    else if (due < new Date(today.getTime() + 24 * 60 * 60 * 1000)) groups[1].tasks.push(task)
    else if (due < week) groups[2].tasks.push(task)
    else groups[3].tasks.push(task)
  }
  return groups.filter(group => group.tasks.length > 0)
}

function recordLink(task: Task): { to: string; label: string } | null {
  if (task.contact_id) return { to: `/contacts?contact=${task.contact_id}`, label: 'Contact' }
  if (task.deal_id) return { to: `/deals?deal=${task.deal_id}`, label: 'Deal' }
  if (task.lead_id) return { to: `/pipeline?lead=${task.lead_id}`, label: 'Lead' }
  if (task.conversation_id) return { to: `/inbox?thread=${task.conversation_id}`, label: 'Thread' }
  return null
}

export function Tasks() {
  const [status, setStatus] = useState<TaskStatus | 'all'>('open')
  const { data: tasks = [], isLoading, isError, error, isFetching, refetch } = useTasks(
    status === 'all' ? {} : { status },
  )
  const closeTask = useCloseTask()
  // A viewer reads the list and changes nothing, so the three controls that
  // change a task are not offered to them. The server refuses them anyway; this
  // stops the screen from offering what the server will not do.
  const canWrite = useCanWrite()

  const listState = isLoading ? 'loading' : isError ? 'error' : tasks.length === 0 ? 'empty' : 'ready'
  const groups = groupTasks(tasks)

  return (
    <div className="mx-auto w-full max-w-7xl p-8">
      <div className="mb-4 flex flex-col gap-2 md:flex-row md:items-center md:justify-between">
        <div>
          <h1 className="mb-2 text-2xl font-bold tracking-tight text-ink">Tasks</h1>
          <p className="text-micro text-ink-3">What is due, oldest first.</p>
        </div>
        <div className="flex items-center gap-1" role="tablist" aria-label="Which tasks">
          {(['open', 'done', 'all'] as const).map(choice => (
            <button
              key={choice}
              role="tab"
              aria-selected={status === choice}
              onClick={() => setStatus(choice)}
              className={`tap-24 rounded-sm px-2 py-1 text-micro font-medium transition-colors duration-1 ease-standard ${
                status === choice ? 'bg-sunken text-ink' : 'text-ink-3 hover:bg-sunken/60'
              }`}
            >
              {choice === 'open' ? 'Open' : choice === 'done' ? 'Done' : 'All'}
            </button>
          ))}
        </div>
      </div>

      <div className="rounded-md border border-line bg-panel">
        <ListState
          status={listState}
          noun="tasks"
          error={error}
          onRetry={() => refetch()}
          retrying={isFetching}
          rows={5}
          emptyTitle="Nothing to do"
          emptyBody="A task added on a contact, deal, lead or thread appears here with its date."
        >
          <div className="divide-y divide-line">
            {groups.map(group => (
              <section key={group.label} aria-label={group.label} className="px-4 py-3">
                <h2 className="mb-2 text-micro font-semibold uppercase tracking-wide text-ink-3">
                  {group.label}
                  <span className="ml-1 font-normal">({group.tasks.length})</span>
                </h2>
                <ul className="space-y-1.5">
                  {group.tasks.map(task => {
                    const link = recordLink(task)
                    return (
                      <li key={task.id} className="flex flex-wrap items-start gap-2">
                        {task.status === 'open' && canWrite ? (
                          <button
                            type="button"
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
                            className="mt-0.5 shrink-0 rounded-sm border border-line p-0.5 text-ink-3 hover:text-ink"
                          >
                            <Check className="h-3 w-3" aria-hidden="true" />
                          </button>
                        ) : (
                          <span className="mt-0.5 shrink-0 rounded-sm border border-line p-0.5 text-ink-3">
                            <X className="h-3 w-3" aria-hidden="true" />
                          </span>
                        )}
                        <div className="min-w-0 flex-1">
                          <p className={`truncate text-body ${task.status === 'open' ? 'text-ink' : 'text-ink-3 line-through'}`}>
                            {task.title}
                          </p>
                          <p className="text-micro text-ink-3">
                            {task.due_at ? format(new Date(task.due_at), 'd MMM, HH:mm') : 'No date'}
                            {task.status === 'cancelled' ? ' · cancelled' : ''}
                            {link ? (
                              <>
                                {' · '}
                                <Link to={link.to} className="underline underline-offset-2 hover:text-ink">
                                  {link.label}
                                </Link>
                              </>
                            ) : null}
                          </p>
                        </div>
                        {task.status === 'open' && canWrite ? (
                          <TaskReschedule task={task} />
                        ) : null}
                        {task.status === 'open' && canWrite ? (
                          <button
                            type="button"
                            aria-label={`Cancel task: ${task.title}`}
                            disabled={closeTask.isPending}
                            onClick={() => closeTask.mutate({ id: task.id, cancel: true })}
                            className="shrink-0 text-micro text-ink-3 underline hover:text-ink"
                          >
                            Cancel
                          </button>
                        ) : null}
                      </li>
                    )
                  })}
                </ul>
              </section>
            ))}
          </div>
        </ListState>
      </div>
    </div>
  )
}
