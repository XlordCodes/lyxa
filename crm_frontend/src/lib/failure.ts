/*
  Where a failure appears. One rule, applied everywhere.

  - Inline, next to the thing that failed, when the failure blocks that panel:
    a list that could not load, a form that could not save, a reply that could
    not send. The message stays until the user acts on it, so it cannot be
    missed by looking away for two seconds.
  - A toast, only for a side effect: something that changed outside the panel
    the user is looking at, or a confirmation that something already worked.

  Never both for one failure. A toast that repeats an inline message says the
  same thing twice and then removes one of the two, which reads as two problems.

  A 401 reports nothing itself. The session gate opens over the screen and owns
  that message; an inline line or a toast on top of it would be a third copy.
*/

export function isUnauthorized(error: unknown): boolean {
  const status = (error as { response?: { status?: number } })?.response?.status
  return status === 401
}
