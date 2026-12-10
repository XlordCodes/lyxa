/*
  Money on screen.

  Two rules, both of them learned from bugs in this app:

  - A currency is a fact, not a guess. When a code is missing or unusable,
    print the amount with no symbol: a dollar sign on rupees is worse than no
    sign at all.

  - Decimals arrive as strings from the API ("1200.00"), so coerce before any
    arithmetic. "1200.00".toFixed is not a function, and that threw a whole
    screen once.

  Amounts come in two shapes in this codebase: currency units (invoices,
  payments, product prices) and integer cents (deals, the dashboard totals).
  They have separate helpers so nothing has to remember which is which.
*/

const plainNumber = new Intl.NumberFormat('en-US', {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

function usableCode(currency?: string | null): string {
  const code = typeof currency === 'string' ? currency.trim().toUpperCase() : '';
  return code.length === 3 ? code : '';
}

/** Format an amount already in currency units, e.g. 1200.5 with "INR". */
export function formatMoney(amount: number | string | null | undefined, currency?: string | null): string {
  const value = Number(amount ?? 0);
  const safe = Number.isFinite(value) ? value : 0;
  const code = usableCode(currency);
  const plain = plainNumber.format(safe);
  if (!code) return plain;
  try {
    return new Intl.NumberFormat('en-US', { style: 'currency', currency: code }).format(safe);
  } catch {
    return `${plain} ${code}`;
  }
}

/** Format an integer cents amount, e.g. 120050 with "INR". */
export function formatMoneyFromCents(cents: number | string | null | undefined, currency?: string | null): string {
  const value = Number(cents ?? 0);
  return formatMoney((Number.isFinite(value) ? value : 0) / 100, currency);
}
