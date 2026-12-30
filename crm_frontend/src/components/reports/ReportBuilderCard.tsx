// src/components/reports/ReportBuilderCard.tsx
/**
 * The report builder: pick a dataset, the columns, a filter, a grouping, and run it.
 *
 * What this replaces: five hand-written reports. A workspace that wanted "deals
 * won by seller this month" had no way to ask.
 *
 * The choices on this screen come from the server's registry, not from a list
 * written here: a column the API does not declare cannot be picked, so the screen
 * and the builder cannot drift apart. What the builder refuses - an unknown
 * column, a filter the column does not offer - comes back as the server's own
 * sentence, which is what this shows.
 */
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import api from '@/lib/api'
import { errorMessage } from '@/lib/pagination'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { ListState } from '@/components/ui/list-state'

interface ColumnMeta {
  key: string
  label: string
  kind: string
  ops: string[]
}

interface Dataset {
  key: string
  label: string
  columns: ColumnMeta[]
}

interface SavedReport {
  id: number
  name: string
  dataset: string
  columns: string[]
  group_by: string[]
}

interface RunResult {
  header: string[]
  rows: (string | number | null)[][]
  truncated: boolean
}

export function ReportBuilderCard() {
  const queryClient = useQueryClient()
  const [name, setName] = useState('')
  const [datasetKey, setDatasetKey] = useState('deals')
  const [picked, setPicked] = useState<string[]>([])
  const [groupBy, setGroupBy] = useState<string>('')
  const [error, setError] = useState<string | null>(null)
  const [result, setResult] = useState<RunResult | null>(null)

  const datasets = useQuery({
    queryKey: ['report-datasets'],
    queryFn: async () => (await api.get<Dataset[]>('/reports/datasets')).data ?? [],
  })

  const saved = useQuery({
    queryKey: ['reports'],
    queryFn: async () => (await api.get<SavedReport[]>('/reports')).data ?? [],
  })

  const dataset = (datasets.data ?? []).find((row) => row.key === datasetKey)

  const create = useMutation({
    mutationFn: async () =>
      (
        await api.post<SavedReport>('/reports', {
          name: name.trim(),
          dataset: datasetKey,
          columns: picked,
          filters: [],
          group_by: groupBy ? [groupBy] : [],
        })
      ).data,
    onSuccess: () => {
      setName('')
      setPicked([])
      setGroupBy('')
      setError(null)
      queryClient.invalidateQueries({ queryKey: ['reports'] })
    },
    onError: (err) => setError(errorMessage(err) || 'The report was refused.'),
  })

  const run = useMutation({
    mutationFn: async (reportId: number) =>
      (await api.get<RunResult>(`/reports/${reportId}/rows`)).data,
    onSuccess: (data) => {
      setResult(data)
      setError(null)
    },
    onError: (err) => setError(errorMessage(err) || 'The report could not be run.'),
  })

  const rows = saved.data ?? []

  return (
    <Card>
      <CardHeader>
        <CardTitle>Reports</CardTitle>
        <CardDescription>
          Pick what to report on, then the columns and how to group them
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-6">
        <div className="space-y-3">
          <div className="grid gap-2 sm:grid-cols-2">
            <div className="space-y-1">
              <Label htmlFor="report-name">Report name</Label>
              <Input
                id="report-name"
                value={name}
                onChange={(event) => setName(event.target.value)}
                placeholder="Deals won by seller"
                className="h-9"
              />
            </div>
            <div className="space-y-1">
              <Label htmlFor="report-dataset">Report on</Label>
              <select
                id="report-dataset"
                value={datasetKey}
                onChange={(event) => {
                  setDatasetKey(event.target.value)
                  setPicked([])
                  setGroupBy('')
                }}
                className="h-9 w-full rounded-sm border border-line bg-panel px-2 text-body"
              >
                {(datasets.data ?? []).map((row) => (
                  <option key={row.key} value={row.key}>
                    {row.label}
                  </option>
                ))}
              </select>
            </div>
          </div>

          {dataset ? (
            <fieldset className="space-y-1">
              <legend className="text-micro text-ink-3">Columns</legend>
              <div className="flex flex-wrap gap-3">
                {dataset.columns.map((column) => (
                  <label key={column.key} className="flex items-center gap-1.5 text-micro text-ink-2">
                    <input
                      type="checkbox"
                      checked={picked.includes(column.key)}
                      onChange={(event) =>
                        setPicked(
                          event.target.checked
                            ? [...picked, column.key]
                            : picked.filter((key) => key !== column.key),
                        )
                      }
                    />
                    {column.label}
                  </label>
                ))}
              </div>
            </fieldset>
          ) : null}

          {dataset ? (
            <div className="space-y-1">
              <Label htmlFor="report-group">Group by</Label>
              <select
                id="report-group"
                value={groupBy}
                onChange={(event) => setGroupBy(event.target.value)}
                className="h-9 w-full rounded-sm border border-line bg-panel px-2 text-body"
              >
                <option value="">No grouping</option>
                {dataset.columns
                  .filter((column) => picked.includes(column.key))
                  .map((column) => (
                    <option key={column.key} value={column.key}>
                      {column.label}
                    </option>
                  ))}
              </select>
            </div>
          ) : null}

          <Button
            size="sm"
            className="h-8"
            disabled={create.isPending || !name.trim() || picked.length === 0}
            onClick={() => create.mutate()}
          >
            {create.isPending ? 'Saving…' : 'Save report'}
          </Button>
          {error ? (
            <p role="alert" className="text-micro text-risk">
              {error}
            </p>
          ) : null}
        </div>

        <ListState
          status={saved.isLoading ? 'loading' : saved.isError ? 'error' : rows.length === 0 ? 'empty' : 'ready'}
          error={saved.error}
          noun="reports"
          emptyTitle="No saved reports yet"
          emptyBody="A saved report runs again whenever you open it."
        >
          <ul className="space-y-2">
            {rows.map((report) => (
              <li key={report.id} className="flex items-center justify-between gap-3 border-b border-line pb-2">
                <div>
                  <p className="text-body text-ink">{report.name}</p>
                  <p className="text-micro text-ink-3">
                    {report.dataset} · {report.columns.join(', ')}
                    {report.group_by.length ? ` · grouped by ${report.group_by.join(', ')}` : ''}
                  </p>
                </div>
                <Button
                  size="sm"
                  variant="ghost"
                  className="h-8"
                  disabled={run.isPending}
                  onClick={() => run.mutate(report.id)}
                >
                  Run
                </Button>
              </li>
            ))}
          </ul>
        </ListState>

        {result ? (
          <div className="overflow-x-auto">
            <table className="w-full text-micro">
              <thead>
                <tr>
                  {result.header.map((heading) => (
                    <th key={heading} className="text-left font-medium text-ink-3 py-1 pr-3">
                      {heading}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {result.rows.map((row, index) => (
                  <tr key={index}>
                    {row.map((cell, cellIndex) => (
                      <td key={cellIndex} className="py-1 pr-3 text-ink">
                        {cell === null ? '' : String(cell)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
            {result.truncated ? (
              <p className="mt-2 text-micro text-ink-3">Showing the first rows only.</p>
            ) : null}
          </div>
        ) : null}
      </CardContent>
    </Card>
  )
}
