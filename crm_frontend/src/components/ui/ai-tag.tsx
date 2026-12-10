import { cn } from "@/lib/utils"

/*
  Machine output tag, per DESIGN.md section 8.
  The only place a chip labels the assistant. No sparkle icons, no gradient.
*/
export function AiTag({
  children = "ASSISTANT",
  className,
}: {
  children?: React.ReactNode
  className?: string
}) {
  return (
    <span
      data-slot="ai-tag"
      className={cn(
        "inline-flex h-4 items-center rounded-xs border border-accent/25 bg-accent-quiet px-1 font-mono text-[9px] leading-none tracking-[0.04em] text-accent-ink",
        className
      )}
    >
      {children}
    </span>
  )
}

/*
  Provenance line: what the answer read, and how long it took.
  Appears when an answer completes, never before.
*/
export function ProvenanceLine({ read, took, className }: { read: string; took?: string; className?: string }) {
  return (
    <p data-slot="provenance" className={cn("text-micro font-normal text-ink-3", className)}>
      {read}
      {took ? (
        <>
          <span aria-hidden className="mx-1.5 text-ink-4">·</span>
          {took}
        </>
      ) : null}
    </p>
  )
}
