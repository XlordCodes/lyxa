import { Link } from 'react-router-dom';
import { formatIndianAmount } from '@/hooks/useSendInvoice';
import { useReceivables } from '@/hooks/useReceivables';

/**
 * Who owes what, and for how long.
 *
 * Read-only on purpose: no reminders, no dunning, no state change. The numbers
 * come from the server, which sums the invoice rows on every read, so this
 * component never adds money up itself.
 */
export function ReceivablesBoard() {
    const { data, isLoading, isError } = useReceivables();

    const rows = data?.rows ?? [];
    const totals = data?.totals ?? [];

    return (
        <section className="mb-8 rounded-md border border-line bg-panel" aria-label="Receivables">
            <div className="flex items-baseline justify-between border-b border-line px-4 py-2.5">
                <h2 className="text-body font-semibold text-ink">Receivables</h2>
                <span className="text-micro text-ink-3">
                    {isLoading
                        ? 'reading the ledger…'
                        : isError
                            ? 'could not be read'
                            : rows.length === 0
                                ? 'nothing is owed'
                                : `${rows.length} customer${rows.length === 1 ? '' : 's'}`}
                </span>
            </div>

            {totals.length > 0 && (
                <div className="flex flex-wrap items-baseline gap-6 border-b border-line px-4 py-3">
                    {totals.map(total => (
                        <div key={total.currency}>
                            <p className="text-micro uppercase tracking-wide text-ink-3">Outstanding</p>
                            <p className="font-mono text-[15px] text-ink">
                                {total.currency} {formatIndianAmount(total.outstanding)}
                            </p>
                        </div>
                    ))}
                </div>
            )}

            {!isLoading && !isError && rows.length === 0 && (
                <p className="px-4 py-3 text-micro text-ink-3">
                    Nothing is owed, because every invoice is paid or cancelled
                </p>
            )}

            {/*
              The four columns need about 400px and the card is 342 at 640, so
              the last one - the invoice count, the reason the row is there at
              all - used to be drawn past the card edge and clipped with no way
              to reach it. The wrapper scrolls instead of the page, so the page
              itself never moves sideways.
            */}
            {/* The same rule as the invoice table below it: at 640 the four
                columns do not fit, so the board scrolls inside its card. A
                scroller that cannot be reached by keyboard is a column nobody
                without a mouse can read, so the region is a tab stop and says
                what it is. */}
            {rows.length > 0 && (
                <div
                    className="overflow-x-auto focus-visible:ring-2 focus-visible:ring-accent focus-visible:outline-none"
                    tabIndex={0}
                    role="region"
                    aria-label="Receivables board, scrollable"
                >
                <table className="w-full text-left">
                    <thead>
                        <tr className="border-b border-line text-micro uppercase tracking-wide text-ink-3">
                            <th scope="col" className="px-4 py-1.5 font-medium">Customer</th>
                            <th scope="col" className="px-4 py-1.5 font-medium">Owed</th>
                            <th scope="col" className="px-4 py-1.5 font-medium">Oldest</th>
                            <th scope="col" className="px-4 py-1.5 font-medium">Invoices</th>
                        </tr>
                    </thead>
                    <tbody>
                        {rows.map(row => (
                            <tr key={`${row.contact_id}-${row.currency}`} className="border-b border-line last:border-0 hover:bg-sunken/60">
                                <td className="px-4 py-2">
                                    <Link
                                        to={`/contacts?contact=${row.contact_id}`}
                                        className="tap-24 text-body text-ink underline-offset-2 hover:underline"
                                    >
                                        {row.contact_name || row.phone || `Contact ${row.contact_id}`}
                                    </Link>
                                </td>
                                <td className="px-4 py-2 font-mono text-[13px] text-ink">
                                    {row.currency} {formatIndianAmount(row.outstanding)}
                                </td>
                                <td className="px-4 py-2 text-body text-ink-2">
                                    {row.oldest_days === 0 ? 'today' : `${row.oldest_days} day${row.oldest_days === 1 ? '' : 's'}`}
                                </td>
                                <td className="px-4 py-2 text-body text-ink-2">{row.invoice_count}</td>
                            </tr>
                        ))}
                    </tbody>
                </table>
                </div>
            )}
        </section>
    );
}
