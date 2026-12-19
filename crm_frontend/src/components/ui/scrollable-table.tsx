import * as React from "react"

import { cn } from "@/lib/utils"

/*
  A table wider than the screen it is on.

  Three screens put a control in their last column - the invoice register's
  actions menu, the deals list's open link, the audit trail's detail - and at
  640 pixels the column is past the right edge. Two of them had an overflow
  wrapper and one had `overflow-hidden`, which does not scroll at all: the
  control was simply cut off, with no way to reach it but the keyboard's focus
  order, and nothing said so.

  One wrapper rather than three fixes. It scrolls sideways, and it is a tab stop
  with a name, because a scroll region a keyboard cannot reach is the same
  clipping with a different cause: at 200 percent zoom the columns past the edge
  are unreachable unless one of them happens to hold a button.
*/
function ScrollableTable({
  label,
  className,
  children,
}: {
  /** What this table is, for a screen reader: "Invoice table, scrollable". */
  label: string
  className?: string
  children: React.ReactNode
}) {
  return (
    <div
      data-slot="scrollable-table"
      className={cn(
        "overflow-x-auto focus-visible:ring-2 focus-visible:ring-accent focus-visible:outline-none",
        className,
      )}
      tabIndex={0}
      role="region"
      aria-label={label}
    >
      {children}
    </div>
  )
}

export { ScrollableTable }
