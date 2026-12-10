import {
  CircleCheckIcon,
  InfoIcon,
  Loader2Icon,
  OctagonXIcon,
  TriangleAlertIcon,
} from "lucide-react"
import { Toaster as Sonner, type ToasterProps } from "sonner"

/*
  Toasts, per DESIGN.md section 7: inverse surface, sm radius, e2, one at a
  time, bottom left. Dark mode is deferred, so the theme is pinned to light
  rather than following the OS and landing on tokens that do not exist yet.
*/
const Toaster = ({ ...props }: ToasterProps) => {
  return (
    <Sonner
      theme="light"
      position="bottom-left"
      className="toaster group"
      icons={{
        success: <CircleCheckIcon className="size-3.5" />,
        info: <InfoIcon className="size-3.5" />,
        warning: <TriangleAlertIcon className="size-3.5" />,
        error: <OctagonXIcon className="size-3.5" />,
        loading: <Loader2Icon className="size-3.5 animate-spin" />,
      }}
      style={
        {
          "--normal-bg": "var(--color-inverse)",
          "--normal-text": "var(--color-ink-inverse)",
          "--normal-border": "var(--color-line-inverse)",
          "--border-radius": "var(--radius-sm)",
          "--success-bg": "var(--color-inverse)",
          "--success-text": "var(--color-ink-inverse)",
          "--error-bg": "var(--color-inverse)",
          "--error-text": "var(--color-ink-inverse)",
        } as React.CSSProperties
      }
      {...props}
    />
  )
}

export { Toaster }
