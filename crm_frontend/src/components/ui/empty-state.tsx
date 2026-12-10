import { cn } from "@/lib/utils"

/*
  Empty state, per DESIGN.md section 10.
  One sentence naming the place, one line of what would put something there,
  one action. No illustrations, no icons above 20px, no exclamation marks.
*/
interface EmptyStateProps {
  title: string
  body?: string
  action?: React.ReactNode
  meta?: string
  className?: string
  align?: "center" | "start"
}

export function EmptyState({ title, body, action, meta, className, align = "center" }: EmptyStateProps) {
  return (
    <div
      data-slot="empty-state"
      className={cn(
        "flex flex-col gap-1 px-5 py-8",
        align === "center" ? "items-center text-center" : "items-start text-left",
        className
      )}
    >
      <p className="text-body font-medium text-ink">{title}</p>
      {body ? (
        <p className={cn("max-w-[340px] text-body text-ink-3", align === "center" && "mx-auto")}>{body}</p>
      ) : null}
      {meta ? <p className="mt-1 font-mono text-[11px] text-ink-3">{meta}</p> : null}
      {action ? <div className="mt-3">{action}</div> : null}
    </div>
  )
}
