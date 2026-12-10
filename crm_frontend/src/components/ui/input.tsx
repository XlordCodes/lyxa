import * as React from "react"

import { cn } from "@/lib/utils"

/*
  Inputs, per DESIGN.md section 7: 32px tall, hairline, panel fill.
  Focus is a 1px accent border plus a 3px accent halo. Invalid adds a risk
  border and the same halo, and the message below names the fix.
*/
const Input = React.forwardRef<HTMLInputElement, React.ComponentProps<"input">>(
  ({ className, type, ...props }, ref) => {
    return (
      <input
        type={type}
        data-slot="input"
        className={cn(
          "h-8 w-full min-w-0 rounded-sm border border-line-strong bg-panel px-2.5 py-1 text-body text-ink transition-colors duration-1 ease-standard outline-none",
          "file:inline-flex file:h-6 file:border-0 file:bg-transparent file:text-label file:font-medium file:text-ink",
          "placeholder:text-ink-3 disabled:pointer-events-none disabled:cursor-not-allowed disabled:bg-sunken disabled:text-ink-3",
          "focus-visible:border-accent focus-visible:ring-[3px] focus-visible:ring-accent/15",
          "aria-invalid:border-risk aria-invalid:ring-[3px] aria-invalid:ring-risk/15",
          className
        )}
        ref={ref}
        {...props}
      />
    )
  }
)
Input.displayName = "Input"

export { Input }
