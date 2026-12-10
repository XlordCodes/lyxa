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


def set_total(response: Response, total: int) -> None:
    response.headers[TOTAL_HEADER] = str(total)
