import * as React from "react"
import { cva, type VariantProps } from "class-variance-authority"
import { Slot } from "radix-ui"

import { cn } from "@/lib/utils"

/*
  Buttons, per DESIGN.md section 7.
  Primary is ink, one per view region. Secondary is a panel with a hairline.
  Destructive is risk text on a panel, never a filled red button.
  Heights: xs 24, sm 24, default 28, lg 32.
*/
const buttonVariants = cva(
  "inline-flex shrink-0 items-center justify-center gap-1.5 rounded-sm text-label whitespace-nowrap transition-colors duration-1 ease-standard outline-none focus-visible:outline-none focus-visible:ring-[3px] focus-visible:ring-accent/20 disabled:pointer-events-none disabled:opacity-50 aria-invalid:border-risk aria-invalid:ring-[3px] aria-invalid:ring-risk/20 [&_svg]:pointer-events-none [&_svg]:shrink-0 [&_svg:not([class*='size-'])]:size-3.5",
  {
    variants: {
      variant: {
        // The label colour is written as a custom property, not a text-* token.
        // tailwind-merge reads `text-label` (the size) and `text-ink-inverse` (the
        // colour) as the same group and drops one, so a primary button at size sm
        // rendered ink-on-ink: a black rectangle with no words in it.
        default: "bg-ink [color:var(--color-ink-inverse)] hover:bg-ink/90",
        secondary:
          "border border-line-strong bg-panel text-ink shadow-e1 hover:bg-panel-alt",
        outline:
          "border border-line bg-transparent text-ink-2 hover:bg-sunken hover:text-ink",
        ghost: "bg-transparent text-ink-2 hover:bg-sunken hover:text-ink",
        destructive:
          "border border-risk/35 bg-panel [color:var(--color-risk)] hover:bg-risk-quiet",
        link: "[color:var(--color-accent)] underline-offset-4 hover:underline",
      },
      size: {
        default: "h-7 px-2.5 has-[>svg]:px-2",
        xs: "h-6 gap-1 px-2 text-micro has-[>svg]:px-1.5 [&_svg:not([class*='size-'])]:size-3",
        sm: "h-6 gap-1.5 px-2 text-label has-[>svg]:px-1.5",
        lg: "h-8 px-3 has-[>svg]:px-2.5",
        icon: "size-7",
        "icon-xs": "size-6 [&_svg:not([class*='size-'])]:size-3",
        "icon-sm": "size-7",
        "icon-lg": "size-8",
      },
    },
    defaultVariants: {
      variant: "default",
      size: "default",
    },
  }
)

export interface ButtonProps
  extends React.ButtonHTMLAttributes<HTMLButtonElement>,
    VariantProps<typeof buttonVariants> {
  asChild?: boolean
}

const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant = "default", size = "default", asChild = false, ...props }, ref) => {
    const Comp = asChild ? Slot.Root : "button"
    return (
      <Comp
        data-slot="button"
        data-variant={variant}
        data-size={size}
        className={cn(buttonVariants({ variant, size, className }))}
        ref={ref}
        {...props}
      />
    )
  }
)
Button.displayName = "Button"

export { Button, buttonVariants }
