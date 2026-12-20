import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { Eye } from 'lucide-react'

import api from '@/lib/api'
import { ListState } from '@/components/ui/list-state'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'

/*
  Evidence, not a score.

  The question is the one a shop actually asks: who has been looking at the
  price page, and how often. The answer is names, counts and dates. There is no
  score on this screen and there is not meant to be one - this product's
  position is that a person reads the pages a customer opened, in order, and
  decides what it means. A number invented here would be the product's opinion
  wearing a customer's name.

  A visit nobody has identified is not a person, so it does not appear. That is
  why a shop with plenty of traffic may see an empty list: the views exist and
  belong to nobody until somebody writes in through the form from the same
  browser.
*/

interface Visitor {
    lead_id: number
    name: string
    views: number
    first_seen: string
    last_seen: string
    path: string
}

const DAYS = [
    { value: 1, label: 'today' },
    { value: 7, label: 'this week' },
    { value: 30, label: 'this month' },
    { value: 90, label: 'three months' },
]

const when = (value: string) => new Date(value).toLocaleString()

export function Evidence() {
    const [path, setPath] = useState('/price')
    const [minViews, setMinViews] = useState(1)
    const [days, setDays] = useState(7)
    const [asked, setAsked] = useState({ path: '/price', minViews: 1, days: 7 })

    const visitors = useQuery({
        queryKey: ['evidence', asked],
        queryFn: async () =>
            (
                await api.get<Visitor[]>('/evidence/who-opened', {
                    params: { path: asked.path || undefined, min_views: asked.minViews, days: asked.days },
                })
            ).data,
    })

    const ask = () => setAsked({ path: path.trim(), minViews, days })

    return (
        <div className="container mx-auto max-w-4xl space-y-4 py-6">
            <header>
                <h1 className="text-2xl font-semibold">Who has been looking</h1>
                <p className="mt-1 text-sm text-ink-3">
                    The pages a customer opened on your own website, and how often. These are counts, not a score:
                    what it means is yours to decide.
                </p>
            </header>

            <section className="rounded-md border border-line bg-surface p-3">
                <div className="flex flex-wrap items-end gap-3">
                    <div className="space-y-1">
                        <Label htmlFor="evidence-path">Page</Label>
                        <Input
                            id="evidence-path"
                            className="w-48"
                            value={path}
                            placeholder="/price"
                            onChange={(event) => setPath(event.target.value)}
                        />
                    </div>
                    <div className="space-y-1">
                        <Label htmlFor="evidence-views">At least this many views</Label>
                        <Input
                            id="evidence-views"
                            className="w-24"
                            type="number"
                            min={1}
                            max={100}
                            value={minViews}
                            onChange={(event) => setMinViews(Math.max(1, Number(event.target.value) || 1))}
                        />
                    </div>
                    <div className="space-y-1">
                        <Label htmlFor="evidence-days">Within</Label>
                        <select
                            id="evidence-days"
                            className="h-9 rounded-md border bg-transparent px-2 text-sm"
                            value={days}
                            onChange={(event) => setDays(Number(event.target.value))}
                        >
                            {DAYS.map((option) => (
                                <option key={option.value} value={option.value}>
                                    {option.label}
                                </option>
                            ))}
                        </select>
                    </div>
                    <Button onClick={ask} disabled={visitors.isFetching}>
                        <Eye className="mr-1 h-4 w-4" /> Show me
                    </Button>
                </div>
            </section>

            <ListState
                status={
                    visitors.isLoading ? 'loading' : visitors.error ? 'error' : !visitors.data?.length ? 'empty' : 'ready'
                }
                error={visitors.error}
                onRetry={() => void visitors.refetch()}
                noun="page views"
                emptyTitle="Nobody by that description"
                emptyBody={
                    'A visit is only counted for a person once they write in through your form from the same browser. ' +
                    'Unnamed visits are kept but never guessed into somebody.'
                }
            >
                <div className="overflow-x-auto rounded-md border border-line">
                    <table className="w-full text-sm">
                        <thead>
                            <tr className="border-b border-line text-left text-micro uppercase tracking-wide text-ink-3">
                                <th className="px-3 py-2">Customer</th>
                                <th className="px-3 py-2">Views</th>
                                <th className="px-3 py-2">First seen</th>
                                <th className="px-3 py-2">Last seen</th>
                            </tr>
                        </thead>
                        <tbody>
                            {(visitors.data ?? []).map((row) => (
                                <tr key={row.lead_id} className="border-b border-line last:border-0">
                                    <td className="px-3 py-2">
                                        <Link className="underline underline-offset-2" to={`/leads?lead=${row.lead_id}`}>
                                            {row.name}
                                        </Link>
                                    </td>
                                    <td className="px-3 py-2 tabular-nums">{row.views}</td>
                                    <td className="px-3 py-2 text-ink-3">{when(row.first_seen)}</td>
                                    <td className="px-3 py-2 text-ink-3">{when(row.last_seen)}</td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </div>
            </ListState>
        </div>
    )
}

export default Evidence
