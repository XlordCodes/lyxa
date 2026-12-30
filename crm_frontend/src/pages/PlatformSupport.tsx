// src/pages/PlatformSupport.tsx
/**
 * One business, seen as its own people see it, for a stated reason, for a while.
 *
 * The reason comes first because the server will not open the window without one.
 * Everything on this page is a read: there is no control here that changes
 * anything in the business, and the route behind it has none either. The window
 * shuts on its own after half an hour, and the button at the bottom shuts it
 * sooner - a look somebody forgot about should not stay a key.
 */
import { useMutation, useQuery } from '@tanstack/react-query'
import { ArrowLeft, Clock } from 'lucide-react'
import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'

import api from '@/lib/api'
import { formatDateTime } from '@/lib/dates'

interface SupportPerson {
  id: number
  name: string | null
  email: string
  role: string | null
}

interface SupportView {
  id: number
  name: string
  plan_name: string
  currency: string
  suspended_at: string | null
  suspended_reason: string | null
  last_activity: string | null
  people: SupportPerson[]
  counts: Record<string, number>
}

interface OpenedWindow {
  session_id: number
  reason: string
  expires_at: string
}

export function PlatformSupport() {
  const { id } = useParams()
  const tenantId = Number(id)
  const [reason, setReason] = useState('')
  const [window_, setWindow] = useState<OpenedWindow | null>(null)

  const open = useMutation({
    mutationFn: async () =>
      (
        await api.post<OpenedWindow>(`/platform/workspaces/${tenantId}/support`, {
          reason: reason.trim(),
        })
      ).data,
    onSuccess: (data) => setWindow(data),
  })

  const view = useQuery({
    queryKey: ['platform', 'support', tenantId, window_?.session_id],
    queryFn: async () =>
      (
        await api.get<SupportView>(
          `/platform/workspaces/${tenantId}/support/${window_?.session_id}`,
        )
      ).data,
    enabled: window_ !== null,
    retry: false,
  })

  const close = useMutation({
    mutationFn: async () =>
      api.post(`/platform/workspaces/${tenantId}/support/${window_?.session_id}/close`),
    onSuccess: () => setWindow(null),
  })

  return (
    <div className="mx-auto w-full max-w-5xl p-8">
      <Link to="/platform" className="mb-6 inline-flex items-center gap-1.5 text-micro text-ink-3">
        <ArrowLeft className="size-3.5" strokeWidth={1.5} />
        All businesses
      </Link>

      <h1 className="mb-2 text-2xl font-bold tracking-tight text-ink">Support view</h1>
      <p className="mb-6 text-[13px] font-medium tracking-tight text-ink-3">
        You are looking at one business as its own people see it. Reading only - nothing here
        changes anything for them.
      </p>

      {!window_ ? (
        <div className="max-w-xl rounded-md border border-line bg-panel p-4">
          <label htmlFor="reason" className="mb-1 block text-label font-medium text-ink">
            Why are you opening this?
          </label>
          <p className="mb-2 text-micro text-ink-4">
            The reason is written down with the look, and the window closes by itself in thirty
            minutes.
          </p>
          <textarea
            id="reason"
            value={reason}
            onChange={(event) => setReason(event.target.value)}
            rows={3}
            className="mb-3 w-full rounded border border-line bg-panel px-2 py-1.5 text-label text-ink"
          />
          <button
            type="button"
            className="min-h-6 rounded border border-line px-3 py-1 text-label font-medium text-ink-2 hover:bg-panel-alt disabled:opacity-50"
            disabled={reason.trim().length < 3 || open.isPending}
            onClick={() => open.mutate()}
          >
            Open the view
          </button>
          {open.isError ? (
            <p className="mt-2 text-micro text-ink-2">
              That did not open. The business may not exist, or your account may not have access.
            </p>
          ) : null}
        </div>
      ) : view.isError ? (
        <p className="rounded-md border border-line bg-panel px-4 py-3 text-label text-ink-2">
          This support view is closed. Open it again to look at the business.
        </p>
      ) : view.isLoading || !view.data ? (
        <p className="text-label text-ink-3">Reading the business…</p>
      ) : (
        <div className="space-y-6">
          <div className="rounded-md border border-line bg-panel p-4">
            <h2 className="text-lg font-semibold text-ink">{view.data.name}</h2>
            <p className="text-label text-ink-3">
              {view.data.plan_name} · {view.data.currency} ·{' '}
              {view.data.last_activity ? `last active ${formatDateTime(view.data.last_activity)}` : 'no activity yet'}
            </p>
            {view.data.suspended_at ? (
              <p className="mt-1 text-label text-ink-2">
                Closed {formatDateTime(view.data.suspended_at)}
                {view.data.suspended_reason ? ` — ${view.data.suspended_reason}` : ''}
              </p>
            ) : null}
          </div>

          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
            {Object.entries(view.data.counts).map(([name, value]) => (
              <div key={name} className="rounded-md border border-line bg-panel px-3 py-2">
                <div className="text-micro text-ink-4">{name}</div>
                <div className="text-lg font-semibold text-ink">{value}</div>
              </div>
            ))}
          </div>

          <div className="overflow-x-auto rounded-md border border-line">
            <table className="w-full border-collapse text-left">
              <caption className="sr-only">People in this business</caption>
              <thead>
                <tr className="border-b border-line bg-panel-alt">
                  <th scope="col" className="px-4 py-2 text-micro font-medium text-ink-3">Person</th>
                  <th scope="col" className="px-4 py-2 text-micro font-medium text-ink-3">Role</th>
                </tr>
              </thead>
              <tbody>
                {view.data.people.map((person) => (
                  <tr key={person.id} className="border-b border-line last:border-b-0">
                    <td className="px-4 py-2 text-label text-ink">
                      {person.name || person.email}
                      <span className="text-ink-4"> {person.email}</span>
                    </td>
                    <td className="px-4 py-2 text-label text-ink-2">{person.role || 'no role'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="flex items-center justify-between">
            <p className="flex items-center gap-1.5 text-micro text-ink-4">
              <Clock className="size-3.5" strokeWidth={1.5} />
              This window closes by itself at {formatDateTime(window_.expires_at)}
            </p>
            <button
              type="button"
              className="min-h-6 rounded border border-line px-3 py-1 text-label font-medium text-ink-2 hover:bg-panel-alt"
              onClick={() => close.mutate()}
            >
              Close the view
            </button>
          </div>
        </div>
      )}
    </div>
  )
}
