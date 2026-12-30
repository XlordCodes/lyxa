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
import { useQuery } from '@tanstack/react-query'
import { ShieldCheck } from 'lucide-react'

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
}

export function PlatformConsole() {
  const query = useQuery({
    queryKey: ['platform', 'workspaces'],
    queryFn: async () => (await api.get<ConsoleWorkspace[]>('/platform/workspaces')).data,
    retry: false,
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
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.id} className="border-b border-line last:border-b-0">
                  <td className="px-4 py-2.5 text-label text-ink">
                    {row.name}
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
