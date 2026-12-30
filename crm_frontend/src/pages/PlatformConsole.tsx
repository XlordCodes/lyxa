// src/pages/PlatformConsole.tsx
/**
 * The platform console: every workspace, at a glance.
 *
 * Its own page at its own path, behind the same login as everything else. The
 * list is the server's: plan, seats and last activity come from the console's
 * route, which reads across workspaces on its own connection and writes down that
 * this owner looked. Nothing here decides who may see it - a normal session gets
 * 403 from the route and this page says so plainly rather than pretending.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ShieldCheck } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'

import api from '@/lib/api'
import { formatDateTime } from '@/lib/dates'

interface ConsoleWorkspace {
  id: number
  name: string
  plan: string
  plan_name: string
  seats_people: number
  seats_pending: number
  seats_included: number
  created_at: string | null
  last_activity: string | null
  suspended_at: string | null
  suspended_reason: string | null
}

export function PlatformConsole() {
  const queryClient = useQueryClient()
  const [busyId, setBusyId] = useState<number | null>(null)
  const query = useQuery({
    queryKey: ['platform', 'workspaces'],
    queryFn: async () => (await api.get<ConsoleWorkspace[]>('/platform/workspaces')).data,
    retry: false,
  })

  // One action, two directions, and the list is reread afterwards: what this
  // page shows has to be what the server now says, not what the click hoped.
  const change = useMutation({
    mutationFn: async ({ row, reopen }: { row: ConsoleWorkspace; reopen: boolean }) => {
      setBusyId(row.id)
      const path = `/platform/workspaces/${row.id}/${reopen ? 'reinstate' : 'suspend'}`
      return reopen ? api.post(path) : api.post(path, { reason: null })
    },
    onSettled: async () => {
      setBusyId(null)
      await queryClient.invalidateQueries({ queryKey: ['platform', 'workspaces'] })
    },
  })

  const rows = Array.isArray(query.data) ? query.data : []

  return (
    <div className="mx-auto w-full max-w-7xl p-8">
      <div className="mb-8">
        <h1 className="mb-2 text-2xl font-bold tracking-tight text-ink">Platform console</h1>
        <p className="text-[13px] font-medium tracking-tight text-ink-3">
          Every business, what it is on and when it last did anything
        </p>
      </div>

      {query.isError ? (
        <p className="rounded-md border border-line bg-panel px-4 py-3 text-label text-ink-2">
          This account does not have access to the console.
        </p>
      ) : query.isLoading ? (
        <p className="text-label text-ink-3">Reading the businesses…</p>
      ) : rows.length === 0 ? (
        <p className="text-label text-ink-3">No businesses yet.</p>
      ) : (
        <div className="overflow-x-auto rounded-md border border-line">
          <table className="w-full border-collapse text-left">
            <caption className="sr-only">Businesses on this deployment</caption>
            <thead>
              <tr className="border-b border-line bg-panel-alt">
                <th scope="col" className="px-4 py-2 text-micro font-medium text-ink-3">Business</th>
                <th scope="col" className="px-4 py-2 text-micro font-medium text-ink-3">Plan</th>
                <th scope="col" className="px-4 py-2 text-micro font-medium text-ink-3">Seats</th>
                <th scope="col" className="px-4 py-2 text-micro font-medium text-ink-3">Last activity</th>
                <th scope="col" className="px-4 py-2 text-micro font-medium text-ink-3">State</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.id} className="border-b border-line last:border-b-0">
                  <td className="px-4 py-2.5 text-label text-ink">
                    <Link to={`/platform/businesses/${row.id}`} className="hover:underline">
                      {row.name}
                    </Link>
                    <span className="text-ink-4"> #{row.id}</span>
                  </td>
                  <td className="px-4 py-2.5 text-label text-ink-2">{row.plan_name}</td>
                  <td className="px-4 py-2.5 text-label text-ink-2">
                    {row.seats_people} of {row.seats_included}
                    {row.seats_pending > 0 ? ` · ${row.seats_pending} invited` : ''}
                  </td>
                  <td className="px-4 py-2.5 text-label text-ink-3">
                    {row.last_activity ? formatDateTime(row.last_activity) : 'nothing yet'}
                  </td>
                  <td className="px-4 py-2.5 text-label">
                    {row.suspended_at ? (
                      <span className="flex flex-wrap items-center gap-2">
                        <span className="rounded bg-panel-alt px-1.5 py-0.5 text-micro font-medium text-ink-2">
                          Closed {formatDateTime(row.suspended_at)}
                        </span>
                        {row.suspended_reason ? (
                          <span className="text-micro text-ink-4">{row.suspended_reason}</span>
                        ) : null}
                        <button
                          type="button"
                          className="min-h-6 rounded border border-line px-2 text-micro font-medium text-ink-2 hover:bg-panel-alt"
                          disabled={busyId === row.id}
                          onClick={() => change.mutate({ row, reopen: true })}
                        >
                          Reopen
                        </button>
                      </span>
                    ) : (
                      <button
                        type="button"
                        className="min-h-6 rounded border border-line px-2 text-micro font-medium text-ink-2 hover:bg-panel-alt"
                        disabled={busyId === row.id}
                        onClick={() => change.mutate({ row, reopen: false })}
                      >
                        Close this business
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <p className="mt-6 flex items-center gap-1.5 text-micro text-ink-4">
        <ShieldCheck className="size-3.5" strokeWidth={1.5} />
        Every business you open is written down
      </p>
    </div>
  )
}
