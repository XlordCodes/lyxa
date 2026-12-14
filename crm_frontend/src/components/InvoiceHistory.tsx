import { formatDistanceToNow } from 'date-fns'
import { History } from 'lucide-react'
import {
    Sheet,
    SheetContent,
    SheetDescription,
    SheetHeader,
    SheetTitle,
} from '@/components/ui/sheet'
import { useInvoiceHistory, type InvoiceHistoryRow } from '@/hooks/useInvoiceHistory'

/*
  What changed on this invoice, on the invoice.

  Every row here was written by the database, not by the screen that made the
  change, so this is the whole story rather than the part a caller remembered to
  log. The sentence under each row is the diff: what the value was, and what it
  became.
*/

const MONEY_FIELDS = new Set([
    'total_amount', 'subtotal', 'tax_total', 'unit_price', 'taxable_value',
    'cgst_amount', 'sgst_amount', 'igst_amount', 'amount', 'quantity',
])

function label(field: string): string {
    return field.replace(/_/g, ' ')
}

function describe(row: InvoiceHistoryRow): string[] {
    const before = row.before ?? {}
    const after = row.after ?? {}
    if (row.action === 'created') {
        const fields = Object.entries(after).filter(([key, value]) => value !== null && MONEY_FIELDS.has(key))
        if (fields.length === 0) return ['Recorded']
        return fields.map(([key, value]) => `${label(key)} ${String(value)}`)
    }
    const lines: string[] = []
    const keys = new Set([...Object.keys(before), ...Object.keys(after)])
    for (const key of keys) {
        const from = before[key]
        const to = after[key]
        if (String(from ?? '') === String(to ?? '')) continue
        lines.push(`${label(key)}: ${from === null || from === undefined ? 'empty' : String(from)} → ${to === null || to === undefined ? 'empty' : String(to)}`)
    }
    return lines.length > 0 ? lines : ['Saved with no change to an amount']
}

function what(row: InvoiceHistoryRow): string {
    if (row.entity === 'payment') return row.action === 'created' ? 'Payment recorded' : `Payment ${row.action}`
    if (row.entity === 'invoice_item') return row.action === 'created' ? 'Line added' : row.action === 'deleted' ? 'Line removed' : 'Line changed'
    return row.action === 'created' ? 'Invoice created' : row.action === 'deleted' ? 'Invoice removed' : 'Invoice changed'
}

export function InvoiceHistorySheet({
    invoiceId,
    invoiceLabel,
    open,
    onOpenChange,
}: {
    invoiceId: number | null
    invoiceLabel: string
    open: boolean
    onOpenChange: (open: boolean) => void
}) {
    const { data: rows = [], isLoading, isError } = useInvoiceHistory(open ? invoiceId : null)

    return (
        <Sheet open={open} onOpenChange={onOpenChange}>
            <SheetContent side="right" className="w-[420px] sm:max-w-md bg-panel border-l border-line p-6">
                <SheetHeader className="mb-4">
                    <SheetTitle className="flex items-center gap-2 text-lg font-bold tracking-tight text-ink">
                        <History className="w-4 h-4" aria-hidden="true" />
                        Money history
                    </SheetTitle>
                    <SheetDescription className="text-ink-3 text-[13px]">
                        Every change to an amount, a line or a payment on {invoiceLabel}, with the value it replaced.
                    </SheetDescription>
                </SheetHeader>

                {isLoading ? (
                    <p className="text-[13px] text-ink-3">Reading the history…</p>
                ) : isError ? (
                    <p role="alert" className="text-[13px] text-ink-2">
                        The history could not be read. It is kept in the database; this is the screen failing, not the record.
                    </p>
                ) : rows.length === 0 ? (
                    <p className="text-[13px] text-ink-3">Nothing has changed on this invoice yet.</p>
                ) : (
                    <ol className="max-h-[calc(100vh-190px)] space-y-3 overflow-y-auto pr-1">
                        {rows.map((row) => (
                            <li key={row.id} className="border-b border-line pb-3 last:border-0">
                                <div className="flex items-baseline justify-between gap-2">
                                    <span className="text-[13px] font-medium text-ink">{what(row)}</span>
                                    <span className="shrink-0 text-[11px] text-ink-3">
                                        {formatDistanceToNow(new Date(row.changed_at), { addSuffix: true })}
                                    </span>
                                </div>
                                <div className="mt-0.5 text-[11px] text-ink-3">
                                    {row.changed_by_name || (row.changed_by ? `User ${row.changed_by}` : 'The system')}
                                </div>
                                <ul className="mt-1 space-y-0.5">
                                    {describe(row).map((line, index) => (
                                        <li key={index} className="font-mono text-[11px] text-ink-2">
                                            {line}
                                        </li>
                                    ))}
                                </ul>
                            </li>
                        ))}
                    </ol>
                )}
            </SheetContent>
        </Sheet>
    )
}
