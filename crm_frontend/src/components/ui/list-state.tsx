import type { ReactNode } from "react"
import { AlertTriangle, RefreshCw } from "lucide-react"
import { cn } from "@/lib/utils"
import { Button } from "@/components/ui/button"
import { SkeletonRow } from "@/components/ui/skeleton"
import { EmptyState } from "@/components/ui/empty-state"
import { errorMessage } from "@/lib/pagination"

/*
  One component for the three states a list can be in.

  The rule this exists to enforce: a failed request and an empty workspace must
  never look the same. So the three states differ in words, colour, icon and
  structure, not just in text:

  - loading: skeleton rows, aria-busy, no words at all
  - empty:   neutral panel, "Nothing here yet" language, an action that fills it
  - error:   risk-tinted panel, role="alert", an alert triangle, the server's
             own message, and a Retry button
  - ready:   renders the children

  Callers pass exactly one status. `ready` with no children is a programming
  error and renders the error state rather than a blank box.
*/

export type ListStatus = "loading" | "empty" | "error" | "ready"

interface ListStateProps {
  status: ListStatus
  /** Loading: how many skeleton rows to draw. */
  rows?: number
  /** Loading: row height in px, to match the table underneath. */
  rowHeight?: number
  /** Empty: what this list holds, in the list's own words. */
  emptyTitle?: string
  emptyBody?: string
  emptyAction?: ReactNode
  /** Error: what failed, in the list's own words ("contacts"). */
  noun?: string
  error?: unknown
  onRetry?: () => void
  retrying?: boolean
  className?: string
  children?: ReactNode
}

export function ListState({
  status,
  rows = 5,
  rowHeight = 44,
  emptyTitle,
  emptyBody,
  emptyAction,
  noun = "this list",
  error,
  onRetry,
  retrying = false,
  className,
  children,
}: ListStateProps) {
  if (status === "ready") {
    if (!children) {
      return (
        <ListState
          status="error"
          noun={noun}
          error={new Error("Nothing was rendered for a ready list.")}
          onRetry={onRetry}
          className={className}
        />
      )
    }
    return <>{children}</>
  }

  if (status === "loading") {
    return (
      <div
        data-state="loading"
        aria-busy="true"
        aria-live="polite"
        className={cn("divide-y divide-line", className)}
      >
        {Array.from({ length: rows }).map((_, i) => (
          <div key={i} style={{ minHeight: rowHeight }} className="flex items-center">
            <SkeletonRow lines={1} className="w-full" />
          </div>
        ))}
      </div>
    )
  }

  if (status === "error") {
    /*
      A 401 is not this panel's to report. SessionExpiredGate already answers it
      with one sign-in dialog over the page; drawing "Couldn't load contacts /
      Could not validate credentials" underneath it says the same thing twice and
      blames the list for an expired session.
    */
    if ((error as { response?: { status?: number } } | undefined)?.response?.status === 401) {
      return null
    }
    return (
      <div
        data-state="error"
        role="alert"
        className={cn(
          "flex flex-col items-center justify-center gap-1 px-5 py-10 text-center",
          "rounded-md border border-risk/30 bg-risk-quiet",
          className
        )}
      >
        <AlertTriangle className="mb-1 size-5 text-risk" strokeWidth={1.5} />
        <p className="text-body font-medium text-ink">
          Couldn't load {noun}
        </p>
        <p className="max-w-[420px] text-body text-ink-2">{errorMessage(error)}</p>
        {onRetry ? (
          <Button
            size="sm"
            className="mt-3 bg-ink text-white hover:bg-ink/90"
            onClick={onRetry}
            disabled={retrying}
          >
            <RefreshCw className={cn("mr-1.5 size-3.5", retrying && "animate-spin")} strokeWidth={1.5} />
            {retrying ? "Retrying" : "Retry"}
          </Button>
        ) : null}
        <p className="mt-2 text-micro text-ink-3">
          This is a loading failure, not an empty list. Nothing was deleted.
        </p>
      </div>
    )
  }

  // empty
  return (
    <div data-state="empty" className={cn("py-4", className)}>
      <EmptyState
        title={emptyTitle ?? `No ${noun} yet`}
        body={emptyBody}
        action={emptyAction}
      />
    </div>
  )
}
