"""
Pagination helpers.

Every list endpoint answers with a plain JSON array and the total number of rows
that match the same filters in the ``X-Total-Count`` header. The array shape is
unchanged, so callers that only want the rows keep working; a caller that wants
to page reads the header. Totals are computed with the same filters as the page
so ``skip + len(rows) < total`` always means "there is another page".
"""
from fastapi import Response

TOTAL_HEADER = "X-Total-Count"
# The same filters, summed instead of counted. A screen that shows a total for a
# list it only partly loaded needs this: adding up the rows it happens to have is
# a smaller number than the truth, printed where nothing says it is partial.
TOTAL_VALUE_HEADER = "X-Total-Value-Cents"

def set_total(response: Response, total: int) -> None:
    """Put the count before the page on the response, so a client can say "26-50 of 143"."""
    response.headers[TOTAL_HEADER] = str(total)

def set_total_value(response: Response, cents: int) -> None:
    """The same header for money, in the minor unit the lists count in."""
    response.headers[TOTAL_VALUE_HEADER] = str(int(cents))
