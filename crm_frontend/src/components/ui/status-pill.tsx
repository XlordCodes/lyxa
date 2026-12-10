import { cva, type VariantProps } from "class-variance-authority"

import { cn } from "@/lib/utils"

/*
  Status pill, per DESIGN.md section 7.
  Tint fill, a 1px border of the same hue, 11px label, and a 5px dot.
  A state is never carried by colour alone: the word is the point.
*/
const statusPillVariants = cva(
  "inline-flex items-center gap-1.5 rounded-full border px-1.5 text-micro whitespace-nowrap",
  {
    variants: {
      tone: {
        positive: "border-positive/25 bg-positive-quiet text-positive",
        attention: "border-attention/25 bg-attention-quiet text-attention",
        risk: "border-risk/25 bg-risk-quiet text-risk",
        info: "border-info/25 bg-info-quiet text-info",
        neutral: "border-line bg-sunken text-ink-2",
      },
    },
    defaultVariants: {
      tone: "neutral",
    },
  }
)

export type StatusTone = NonNullable<VariantProps<typeof statusPillVariants>["tone"]>

interface StatusPillProps extends VariantProps<typeof statusPillVariants> {
  children: React.ReactNode
  dot?: boolean
  className?: string
}

export function StatusPill({ tone = "neutral", dot = true, className, children }: StatusPillProps) {
  return (
    <span data-slot="status-pill" className={cn(statusPillVariants({ tone }), "h-5", className)}>
      {dot ? <span aria-hidden className="size-1.5 rounded-full bg-current" /> : null}
      {children}
    </span>
  )
}

