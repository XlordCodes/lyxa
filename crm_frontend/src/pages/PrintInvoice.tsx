// src/pages/PrintInvoice.tsx
/**
 * One invoice as the buyer receives it.
 *
 * Rule 46 fixes what has to be on this page, so the layout follows the rule
 * rather than taste: the supplier's name, address and GSTIN, the serial and the
 * date, the recipient's name, address and GSTIN when registered, a line table
 * with HSN or SAC, quantity and unit, taxable value and rate, and CGST, SGST
 * and IGST in separate columns, then the place of supply, the reverse-charge
 * line and the signature.
 *
 * Printed from the browser rather than generated as a PDF: a print stylesheet
 * is one screen, and a PDF renderer is a dependency and a second layout to keep
 * in step with this one.
 */

import { useEffect } from 'react';
import { useParams } from 'react-router-dom';
import { useInvoice } from '@/hooks/useInvoice';
import { useGstSupplier } from '@/hooks/useGstSupplier';
import { formatDateTime } from '@/lib/dates';

//: A fallback for an invoice issued before the name was stored beside the code.
const STATE_NAMES: Record<string, string> = {
    "01": "Jammu and Kashmir", "02": "Himachal Pradesh", "03": "Punjab",
    "04": "Chandigarh", "05": "Uttarakhand", "06": "Haryana", "07": "Delhi",
    "08": "Rajasthan", "09": "Uttar Pradesh", "10": "Bihar", "11": "Sikkim",
    "12": "Arunachal Pradesh", "13": "Nagaland", "14": "Manipur",
    "15": "Mizoram", "16": "Tripura", "17": "Meghalaya", "18": "Assam",
    "19": "West Bengal", "20": "Jharkhand", "21": "Odisha",
    "22": "Chhattisgarh", "23": "Madhya Pradesh", "24": "Gujarat",
    "26": "Dadra and Nagar Haveli and Daman and Diu", "27": "Maharashtra",
    "29": "Karnataka", "30": "Goa", "31": "Lakshadweep", "32": "Kerala",
    "33": "Tamil Nadu", "34": "Puducherry", "35": "Andaman and Nicobar Islands",
    "36": "Telangana", "37": "Andhra Pradesh", "38": "Ladakh",
    "97": "Other Territory",
};

const money = (value: number | string | null | undefined) =>
    Number(value ?? 0).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });

const quantity = (value: number | string | null | undefined) => {
    const parsed = Number(value ?? 0);
    // Two and a half hours prints as 2.5, not 2.500.
    return parsed.toLocaleString('en-IN', { maximumFractionDigits: 3 });
};

export default function PrintInvoice() {
    const { invoiceId } = useParams();
    const id = invoiceId ? Number(invoiceId) : null;
    const invoice = useInvoice(id);
    const supplier = useGstSupplier();

    useEffect(() => {
        document.title = invoice.data?.invoice_number
            ? `${invoice.data.invoice_number} · Northstar`
            : 'Invoice · Northstar';
    }, [invoice.data?.invoice_number]);

    if (invoice.isLoading) {
        return <main className="mx-auto max-w-3xl p-10 text-[13px] text-ink-3">Loading the invoice…</main>;
    }
    if (invoice.isError || !invoice.data) {
        return (
            <main className="mx-auto max-w-3xl p-10">
                <p role="alert" className="rounded-md border border-risk/25 bg-risk-quiet px-3 py-2 text-[13px] text-risk">
                    That invoice could not be read. It may have been deleted, or belong to another workspace.
                </p>
            </main>
        );
    }

    const data = invoice.data;
    const issued = Boolean(data.invoice_number);
    const intra = data.tax_treatment === 'intra_state';
    const lines = data.items ?? [];

    return (
        <main className="mx-auto max-w-3xl bg-white p-10 text-ink print:p-0">
            <header className="flex items-start justify-between gap-6 border-b border-line pb-6">
                <div>
                    <p className="text-[15px] font-semibold tracking-tight">
                        {supplier.data?.legal_name || 'Northstar'}
                    </p>
                    {supplier.data?.address_line1 ? (
                        <p className="mt-1 text-[12px] text-ink-2">
                            {[supplier.data.address_line1, supplier.data.address_line2, supplier.data.city, supplier.data.postal_code]
                                .filter(Boolean)
                                .join(', ')}
                        </p>
                    ) : null}
                    {supplier.data?.gstin ? (
                        <p className="mt-1 text-[12px] text-ink-2">GSTIN {supplier.data.gstin}</p>
                    ) : null}
                </div>
                <div className="text-right">
                    <p className="text-[11px] uppercase tracking-wide text-ink-3">Tax invoice</p>
                    <p className="text-[15px] font-semibold tracking-tight">
                        {issued ? data.invoice_number : 'Not issued'}
                    </p>
                    {data.issued_at ? (
                        <p className="mt-1 text-[12px] text-ink-2">{formatDateTime(data.issued_at)}</p>
                    ) : null}
                </div>
            </header>

            <section className="mt-6 grid grid-cols-2 gap-6">
                <div>
                    <p className="text-[11px] uppercase tracking-wide text-ink-3">Billed to</p>
                    <p className="mt-1 text-[13px] font-medium">{data.recipient_name || data.contact_name || '—'}</p>
                    {data.recipient_address ? (
                        <p className="mt-1 text-[12px] text-ink-2">{data.recipient_address}</p>
                    ) : null}
                    <p className="mt-1 text-[12px] text-ink-2">
                        {data.recipient_gstin ? `GSTIN ${data.recipient_gstin}` : 'Unregistered'}
                    </p>
                </div>
                <div>
                    <p className="text-[11px] uppercase tracking-wide text-ink-3">Place of supply</p>
                    <p className="mt-1 text-[13px] font-medium">
                        {data.place_of_supply_state_name
                            || (data.place_of_supply_state_code
                                ? STATE_NAMES[data.place_of_supply_state_code] ?? data.place_of_supply_state_code
                                : '—')}
                    </p>
                    {data.delivery_address && data.delivery_address !== data.recipient_address ? (
                        <p className="mt-1 text-[12px] text-ink-2">Delivered to {data.delivery_address}</p>
                    ) : null}
                    <p className="mt-1 text-[12px] text-ink-2">
                        Reverse charge: {data.reverse_charge ? 'Yes' : 'No'}
                    </p>
                </div>
            </section>

            <table className="mt-8 w-full table-fixed border-collapse text-[12px]">
                <colgroup>
                    <col className="w-[34%]" />
                    <col className="w-[12%]" />
                    <col className="w-[10%]" />
                    <col className="w-[14%]" />
                    <col className="w-[15%]" />
                    {intra ? (
                        <>
                            <col className="w-[7.5%]" />
                            <col className="w-[7.5%]" />
                        </>
                    ) : (
                        <col className="w-[15%]" />
                    )}
                </colgroup>
                <thead>
                    <tr className="border-b border-line text-left text-ink-3">
                        <th className="py-2 font-medium">Description</th>
                        <th className="py-2 font-medium">HSN/SAC</th>
                        <th className="py-2 text-right font-medium">Qty</th>
                        <th className="py-2 text-right font-medium">Rate</th>
                        <th className="py-2 text-right font-medium">Taxable</th>
                        {intra ? (
                            <>
                                <th className="py-2 text-right font-medium">CGST</th>
                                <th className="py-2 text-right font-medium">SGST</th>
                            </>
                        ) : (
                            <th className="py-2 text-right font-medium">IGST</th>
                        )}
                    </tr>
                </thead>
                <tbody>
                    {lines.map((line) => (
                        <tr key={line.id} className="border-b border-line/60">
                            <td className="py-2">{line.description}</td>
                            <td className="py-2 text-ink-2">{line.hsn_sac ?? '—'}</td>
                            <td className="py-2 text-right text-ink-2">
                                {quantity(line.quantity)} {line.unit ?? ''}
                            </td>
                            <td className="py-2 text-right text-ink-2">
                                <div className="whitespace-nowrap">{money(line.unit_price)}</div>
                                {line.tax_rate_bp != null ? (
                                    <div className="whitespace-nowrap text-ink-3">
                                        @{(line.tax_rate_bp / 100).toFixed(line.tax_rate_bp % 100 === 0 ? 0 : 2)}%
                                    </div>
                                ) : null}
                            </td>
                            <td className="py-2 text-right">{money(line.taxable_value ?? Number(line.quantity) * Number(line.unit_price))}</td>
                            {intra ? (
                                <>
                                    <td className="py-2 text-right">{money(line.cgst_amount)}</td>
                                    <td className="py-2 text-right">{money(line.sgst_amount)}</td>
                                </>
                            ) : (
                                <td className="py-2 text-right">{money(line.igst_amount)}</td>
                            )}
                        </tr>
                    ))}
                </tbody>
            </table>

            {/* The totals use the same column widths as the lines, so a figure
                lands under the column it belongs to instead of near it. */}
            <table className="mt-4 w-full table-fixed border-collapse text-[12px]">
                <colgroup>
                    <col className="w-[34%]" />
                    <col className="w-[12%]" />
                    <col className="w-[10%]" />
                    <col className="w-[14%]" />
                    <col className="w-[15%]" />
                    {intra ? (
                        <>
                            <col className="w-[7.5%]" />
                            <col className="w-[7.5%]" />
                        </>
                    ) : (
                        <col className="w-[15%]" />
                    )}
                </colgroup>
                <tbody>
                    <tr>
                        <td />
                        <td />
                        <td />
                        <td colSpan={intra ? 2 : 1} className="py-1 text-right text-ink-3">
                            Taxable value
                        </td>
                        <td className="py-1 text-right">{money(data.subtotal ?? 0)}</td>
                    </tr>
                    {intra ? (
                        <>
                            <tr>
                                <td />
                                <td />
                                <td />
                                <td className="py-1 text-right text-ink-3">CGST</td>
                                <td className="py-1 text-right">
                                    {money(lines.reduce((sum, line) => sum + Number(line.cgst_amount ?? 0), 0))}
                                </td>
                                <td className="py-1 text-right">
                                    {money(lines.reduce((sum, line) => sum + Number(line.sgst_amount ?? 0), 0))}
                                </td>
                            </tr>
                            <tr>
                                <td />
                                <td />
                                <td />
                                <td className="py-1 text-right text-ink-3">SGST</td>
                                <td className="py-1 text-right" colSpan={2}>
                                    {money(lines.reduce((sum, line) => sum + Number(line.sgst_amount ?? 0), 0))}
                                </td>
                            </tr>
                        </>
                    ) : (
                        <tr>
                            <td />
                            <td />
                            <td />
                            <td className="py-1 text-right text-ink-3">IGST</td>
                            <td className="py-1 text-right" colSpan={2}>
                                {money(lines.reduce((sum, line) => sum + Number(line.igst_amount ?? 0), 0))}
                            </td>
                        </tr>
                    )}
                    <tr className="border-t border-line text-[13px] font-semibold">
                        <td />
                        <td />
                        <td />
                        <td colSpan={intra ? 2 : 1} className="py-2 text-right">
                            Total
                        </td>
                        <td className="py-2 text-right">{money(data.total_amount)}</td>
                    </tr>
                    <tr>
                        <td colSpan={6} className="pt-1 text-right text-[11px] text-ink-3">
                            All amounts in INR.
                        </td>
                    </tr>
                </tbody>
            </table>

            <footer className="mt-10 flex items-end justify-between border-t border-line pt-4 text-[11px] text-ink-3">
                <p>
                    {data.cancelled_at ? `Cancelled${data.void_reason ? `: ${data.void_reason}` : ''}.` : 'Payable on receipt.'}
                </p>
                <div className="text-right">
                    <p className="mb-6">For {supplier.data?.legal_name || 'Northstar'}</p>
                    <p>Authorised signatory</p>
                </div>
            </footer>

            <p className="mt-6 text-[10px] text-ink-3 print:hidden">
                Print this page to PDF with your browser. Nothing here is generated as a file by the
                product, so what you see is what the buyer gets.
            </p>
        </main>
    );
}
