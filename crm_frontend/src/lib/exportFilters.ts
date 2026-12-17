/*
  What each list screen hands its export button.

  The button's filters are required, which stops a screen forgetting them, but
  not a screen passing the wrong value: Contacts once passed nothing at all while
  its table showed one search result, and the file held the whole directory. The
  mapping lives here so it can be tested for what it produces, and each screen
  calls its own function rather than writing an object inline.
*/

export type ExportFilters = Record<string, string | number | undefined | null>

/** The search the contacts list is showing. Empty means the whole directory. */
export function contactExportFilters(search: string): ExportFilters {
  return { q: search.trim() || undefined }
}

/** The lead filters the pipeline is showing: status and the created-after window. */
export function leadExportFilters(
  statusFilter: string,
  createdAfter?: string,
): ExportFilters {
  return {
    statuses: statusFilter === 'all' ? undefined : statusFilter,
    created_after: createdAfter,
  }
}

/** The finance list has no filters of its own. */
export function invoiceExportFilters(): ExportFilters {
  return {}
}
