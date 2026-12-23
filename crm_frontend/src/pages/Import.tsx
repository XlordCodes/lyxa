import { useMemo, useState } from 'react'
import { Upload } from 'lucide-react'
import api from '@/lib/api'
import { parseCsv } from '@/lib/csv'
import { Button } from '@/components/ui/button'
import { errorMessage } from '@/lib/pagination'
import { FilePicker } from '@/components/ui/file-picker'

/*
  Importing a list from a spreadsheet.

  Two steps, because an import that cannot be seen before it lands is a gamble:
  the preview says what would happen to every row, and the import does exactly
  that and shows the same list afterwards, with a reason on every row it did not
  take. Nothing is written until the person presses Import.
*/

type Entity = 'contacts' | 'companies' | 'deals'

interface RowDecision {
  row: number
  action: 'create' | 'duplicate' | 'invalid'
  reason?: string | null
  name: string
  matched_id?: number | null
  matched_row?: number | null
}

interface Preview {
  entity: string
  received: number
  would_create: number
  duplicates: number
  invalid: number
  rows: RowDecision[]
}

interface ImportResult {
  entity: string
  received: number
  created: number
  duplicates_skipped: number
  invalid_skipped: number
  linked_to_company: number
  rows: RowDecision[]
}

const FIELDS: Record<Entity, { key: string; label: string; required?: boolean }[]> = {
  contacts: [
    { key: 'name', label: 'Name', required: true },
    { key: 'email', label: 'Email' },
    { key: 'phone', label: 'Phone' },
    { key: 'company', label: 'Company' },
    { key: 'title', label: 'Job title' },
    { key: 'source', label: 'Source' },
  ],
  companies: [
    { key: 'name', label: 'Company name', required: true },
    { key: 'domain', label: 'Website' },
    { key: 'notes', label: 'Notes' },
  ],
  deals: [
    { key: 'customer', label: 'Customer (email or name)', required: true },
    { key: 'value', label: 'Value', required: true },
    { key: 'stage', label: 'Stage' },
  ],
}

const ACTION_STYLE: Record<RowDecision['action'], string> = {
  create: 'text-positive',
  duplicate: 'text-ink-3',
  invalid: 'text-risk',
}

// The Outcome column says what the counts above it say. create, duplicate and
// invalid are the code's names for the decisions, and a person reading a
// spreadsheet import has no use for them. Before the import the counts say
// "to add" and "refused"; after it they say "Added" and "Not usable", so the
// column follows the table's own state.
const ACTION_LABEL: Record<RowDecision['action'], { before: string; after: string }> = {
  create: { before: 'To add', after: 'Added' },
  duplicate: { before: 'Already here', after: 'Already here' },
  invalid: { before: 'Refused', after: 'Not usable' },
}

function guessMapping(entity: Entity, headers: string[]): Record<string, string> {
  const mapping: Record<string, string> = {}
  const slug = (value: string) => value.toLowerCase().replace(/[^a-z0-9]/g, '')
  for (const field of FIELDS[entity]) {
    const match = headers.find((header) => slug(header) === slug(field.key))
    if (match) mapping[field.key] = match
  }
  return mapping
}

export default function ImportPage() {
  const [entity, setEntity] = useState<Entity>('contacts')
  const [fileName, setFileName] = useState('')
  const [headers, setHeaders] = useState<string[]>([])
  const [rows, setRows] = useState<Record<string, string>[]>([])
  const [mapping, setMapping] = useState<Record<string, string>>({})
  const [preview, setPreview] = useState<Preview | null>(null)
  const [result, setResult] = useState<ImportResult | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const shown = result ?? preview
  const canImport = Boolean(preview && preview.would_create > 0 && !busy)

  const reset = () => {
    setPreview(null)
    setResult(null)
    setError(null)
  }

  const onFile = async (file: File | undefined) => {
    if (!file) return
    reset()
    setFileName(file.name)
    const parsed = parseCsv(await file.text())
    setHeaders(parsed.headers)
    setRows(parsed.rows)
    setMapping(guessMapping(entity, parsed.headers))
    if (parsed.headers.length === 0) setError('That file has no header row this screen can read.')
  }

  const onEntity = (next: Entity) => {
    setEntity(next)
    reset()
    setMapping(guessMapping(next, headers))
  }

  const body = useMemo(() => ({ entity, rows, mapping }), [entity, rows, mapping])

  const runPreview = async () => {
    setBusy(true)
    setError(null)
    setResult(null)
    try {
      const response = await api.post('/imports/preview', body)
      setPreview(response.data)
    } catch (caught) {
      setError(errorMessage(caught))
    } finally {
      setBusy(false)
    }
  }

  const runImport = async () => {
    setBusy(true)
    setError(null)
    try {
      const response = await api.post('/imports/commit', body)
      setResult(response.data)
      setPreview(null)
    } catch (caught) {
      setError(errorMessage(caught))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="flex h-full flex-col gap-3 overflow-auto p-[18px]">
      <div className="mx-auto flex w-full max-w-[1000px] flex-col gap-3">
        <header>
          <h1 className="text-[15px] font-medium text-ink">Import</h1>
          <p className="mt-0.5 text-[12px] text-ink-4">
            Bring in a spreadsheet, and every row not taken is reported with the reason
          </p>
        </header>

        <section className="rounded-md border border-line bg-surface p-3">
          <div className="flex flex-wrap items-end gap-3">
            <label className="flex flex-col gap-1">
              <span className="text-[11px] text-ink-3">What are you importing</span>
              <select
                value={entity}
                onChange={(event) => onEntity(event.target.value as Entity)}
                className="h-8 rounded-sm border border-line bg-surface px-2 text-[12px] text-ink"
              >
                <option value="contacts">Contacts</option>
                <option value="companies">Companies</option>
                <option value="deals">Deals</option>
              </select>
            </label>

            <div className="flex flex-col gap-1">
              <span className="text-[11px] text-ink-3">File (CSV, comma or tab separated)</span>
              <FilePicker
                label="Choose a CSV"
                accept=".csv,text/csv,text/plain"
                chosen={fileName}
                onFile={(file) => void onFile(file ?? undefined)}
                hint="The first row is the column names, and nothing is written until you press Import"
              />
            </div>
            {fileName ? (
              <span className="pb-1 text-[11px] text-ink-4">
                {fileName} · {rows.length} rows
              </span>
            ) : null}
          </div>

          {headers.length > 0 ? (
            <div className="mt-3">
              <div className="mb-1 text-[11px] text-ink-3">Which column is which</div>
              <div className="grid grid-cols-2 gap-2 md:grid-cols-3">
                {FIELDS[entity].map((field) => (
                  <label key={field.key} className="flex flex-col gap-1">
                    <span className="text-[11px] text-ink-4">
                      {field.label}
                      {field.required ? ' (required)' : ''}
                    </span>
                    <select
                      value={mapping[field.key] ?? ''}
                      onChange={(event) => {
                        reset()
                        setMapping((current) => ({ ...current, [field.key]: event.target.value }))
                      }}
                      className="h-8 rounded-sm border border-line bg-surface px-2 text-[12px] text-ink"
                    >
                      <option value="">Not in this file</option>
                      {headers.map((header) => (
                        <option key={header} value={header}>
                          {header}
                        </option>
                      ))}
                    </select>
                  </label>
                ))}
              </div>
            </div>
          ) : null}

          <div className="mt-3 flex items-center gap-2">
            <Button size="sm" variant="outline" disabled={rows.length === 0 || busy} onClick={() => void runPreview()}>
              Preview
            </Button>
            <Button size="sm" disabled={!canImport} onClick={() => void runImport()}>
              <Upload className="mr-1 size-3.5" strokeWidth={1.5} />
              Import {preview ? `${preview.would_create} ${preview.would_create === 1 ? 'row' : 'rows'}` : ''}
            </Button>
            {error ? (
              <span role="alert" className="text-[12px] text-risk">
                {error}
              </span>
            ) : null}
          </div>
        </section>

        {result ? (
          // What an import did is a set of counts, so it reads as a row of them
          // rather than a sentence. A sentence carrying four numbers is longer
          // than a person reads at a glance, and it drifts every time one of
          // them gets a longer name.
          <dl className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-[12px] text-ink-2">
            <div className="flex gap-1">
              <dt className="text-ink-3">Added</dt>
              <dd className="font-medium text-ink">{result.created}</dd>
            </div>
            <div className="flex gap-1">
              <dt className="text-ink-3">Out of</dt>
              <dd className="font-medium text-ink">{result.received}</dd>
            </div>
            <div className="flex gap-1">
              <dt className="text-ink-3">Already here</dt>
              <dd className="font-medium text-ink">{result.duplicates_skipped}</dd>
            </div>
            <div className="flex gap-1">
              <dt className="text-ink-3">Not usable</dt>
              <dd className="font-medium text-ink">{result.invalid_skipped}</dd>
            </div>
            {result.linked_to_company ? (
              <div className="flex gap-1">
                <dt className="text-ink-3">Linked to a business you already had</dt>
                <dd className="font-medium text-ink">{result.linked_to_company}</dd>
              </div>
            ) : null}
          </dl>
        ) : null}

        {shown ? (
          <section className="rounded-md border border-line bg-surface">
            <header className="flex items-center justify-between border-b border-line px-3 py-2">
              <h2 className="text-[13px] font-medium text-ink">{result ? 'What was done' : 'What will happen'}</h2>
              <span className="flex flex-wrap gap-x-3 text-[11px] text-ink-4">
                <span>{shown.received} rows</span>
                <span>{shown.rows.filter((row) => row.action === 'create').length} to add</span>
                <span>{shown.rows.filter((row) => row.action === 'duplicate').length} already here</span>
                <span>{shown.rows.filter((row) => row.action === 'invalid').length} refused</span>
              </span>
            </header>
            <div className="max-h-[420px] overflow-auto">
              <table className="w-full">
                <thead className="sticky top-0 bg-surface">
                  <tr className="text-left text-[11px] text-ink-4">
                    <th className="px-3 py-1.5 font-normal">Row</th>
                    <th className="px-3 py-1.5 font-normal">Name</th>
                    <th className="px-3 py-1.5 font-normal">Outcome</th>
                    <th className="px-3 py-1.5 font-normal">Why</th>
                  </tr>
                </thead>
                <tbody>
                  {shown.rows.map((row) => (
                    <tr key={row.row} className="border-t border-line">
                      <td className="px-3 py-1.5 text-[12px] text-ink-4 tabular-nums">{row.row}</td>
                      <td className="px-3 py-1.5 text-[12px] text-ink-2">{row.name || '—'}</td>
                      <td className={`px-3 py-1.5 text-[12px] ${ACTION_STYLE[row.action]}`}>
                        {result ? ACTION_LABEL[row.action].after : ACTION_LABEL[row.action].before}
                      </td>
                      <td className="px-3 py-1.5 text-[12px] text-ink-4">{row.reason ?? '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        ) : null}
      </div>
    </div>
  )
}
