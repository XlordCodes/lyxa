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

#: How many rows a list could not show because they would not serialize. A list
#: that quietly leaves a row out is worse than one that fails: nobody knows to
#: look. The count goes in a header so the array shape stays what it was, and the
#: screen says the number out loud above the table.
UNREADABLE_HEADER = "X-Unreadable-Count"


def set_total(response: Response, total: int) -> None:
    response.headers[TOTAL_HEADER] = str(total)


def set_unreadable(response: Response, count: int) -> None:
    """Report rows the list could not serialize, so the screen can say so."""
    if count:
        response.headers[UNREADABLE_HEADER] = str(count)
