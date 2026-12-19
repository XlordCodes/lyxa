import { Component, type ErrorInfo, type ReactNode } from "react"
import { AlertTriangle, RefreshCw } from "lucide-react"
import { cn } from "@/lib/utils"
import { Button } from "@/components/ui/button"

/*
  A screen that throws is not a blank page.

  React unmounts the whole tree when a render throws, so without this the user
  gets white space and no way back. Two placements, two jobs:

  - root:   around the whole app. Nothing rendered at all, so the copy is the
            only thing on the page: what happened, and a link that starts over.
  - route:  around a page, inside the shell. The sidebar and header stay alive,
            so the user can walk to another screen, and the boundary clears
            itself when the route changes instead of sticking.

  The fallback never renders children, never reads context, and never calls a
  hook, because whatever broke may be the provider above it.
*/

/*
  What a user is allowed to see when something breaks.

  The raw exception is a description of the inside of the app: field names, file
  shapes, sometimes data. Useful while building, a gift to anyone who can make a
  crash happen in production. So the message itself is development-only, and a
  production build shows a reference the user can quote and support can match
  against the console.
*/
const IS_DEV = import.meta.env.DEV

function referenceFor(error: Error): string {
    let hash = 0
                        {/* eslint-disable-next-line local/no-transport-words -- React's own render error, not a request a server answered; there is no envelope to read. */}
    const seed = `${error.name}:${error.message}`
    for (let i = 0; i < seed.length; i += 1) {
        hash = (hash * 31 + seed.charCodeAt(i)) | 0
    }
    return `ERR-${Math.abs(hash).toString(36).toUpperCase().padStart(6, "0").slice(0, 6)}`
}

interface ErrorBoundaryProps {
    children: ReactNode
    /** Changing this clears the caught error. Routes pass the pathname. */
    resetKey?: string
    variant?: "root" | "route" | "panel"
    /** Panel: what this panel was, in its own words ("the assistant"). */
    noun?: string
}

interface ErrorBoundaryState {
    error: Error | null
    resetKey?: string
}

export class ErrorBoundary extends Component<ErrorBoundaryProps, ErrorBoundaryState> {
    state: ErrorBoundaryState = { error: null, resetKey: this.props.resetKey }

    static getDerivedStateFromError(error: Error): Partial<ErrorBoundaryState> {
        return { error }
    }

    static getDerivedStateFromProps(
        props: ErrorBoundaryProps,
        state: ErrorBoundaryState
    ): Partial<ErrorBoundaryState> | null {
        if (props.resetKey !== state.resetKey) {
            return { error: null, resetKey: props.resetKey }
        }
        return null
    }

    componentDidCatch(error: Error, info: ErrorInfo) {
        // The console is where a developer looks; the user gets the panel below.
        console.error(
            `Screen failed to render (${referenceFor(error)}):`,
            error,
            info.componentStack
        )
    }

    private retry = () => this.setState({ error: null })

    render() {
        const { error } = this.state
        if (!error) return this.props.children

        const { variant = "route", noun = "this panel" } = this.props

        if (variant === "panel") {
            return (
                <div
                    role="alert"
                    data-state="error"
                    className="flex flex-col gap-1 rounded-md border border-risk/30 bg-risk-quiet p-3.5"
                >
                    <p className="flex items-center gap-1.5 text-body font-medium text-ink">
                        <AlertTriangle className="size-4 text-risk" strokeWidth={1.5} />
                        {noun} stopped working
                    </p>
                    <p className="text-body text-ink-2">
                        It failed while drawing, so it is showing nothing rather than something wrong.
                    </p>
                    <div className="mt-1.5">
                        <Button size="sm" variant="secondary" onClick={this.retry}>
                            <RefreshCw className="size-3.5" strokeWidth={1.5} />
                            Try again
                        </Button>
                    </div>
                </div>
            )
        }

        if (variant === "root") {
            return (
                <div
                    role="alert"
                    data-state="error"
                    className="flex min-h-screen w-full flex-col items-center justify-center gap-2 bg-canvas px-6 text-center font-sans"
                >
                    <AlertTriangle className="mb-1 size-6 text-risk" strokeWidth={1.5} />
                    <h1 className="text-title font-semibold text-ink">The app stopped working</h1>
                    <p className="max-w-[460px] text-body text-ink-2">
                        Something failed while drawing this page, so nothing is shown. Your data was not
                        changed by this.
                    </p>
                    {IS_DEV ? (
                        <pre className="mt-1 max-w-[560px] overflow-x-auto rounded-sm border border-line bg-panel px-3 py-2 text-left font-mono text-micro text-ink-3">
                        {/* eslint-disable-next-line local/no-transport-words -- React's own render error, not a request a server answered; there is no envelope to read. */}
                            {error.message}
                        </pre>
                    ) : (
                        <p className="mt-1 font-mono text-micro text-ink-3">
                            Reference {referenceFor(error)}
                        </p>
                    )}
                    <div className="mt-3 flex items-center gap-2">
                        <Button onClick={() => window.location.reload()} className="bg-ink text-white hover:bg-ink/90">
                            <RefreshCw className="size-3.5" strokeWidth={1.5} />
                            Reload the app
                        </Button>
                        <Button variant="secondary" onClick={() => window.location.assign("/")}>
                            Start over
                        </Button>
                    </div>
                </div>
            )
        }

        return (
            <div
                role="alert"
                data-state="error"
                className={cn(
                    "mx-auto flex max-w-[560px] flex-col items-center justify-center gap-2",
                    "px-6 py-16 text-center"
                )}
            >
                <AlertTriangle className="mb-1 size-6 text-risk" strokeWidth={1.5} />
                <h2 className="text-title font-semibold text-ink">This screen stopped working</h2>
                <p className="max-w-[440px] text-body text-ink-2">
                    It failed while drawing, so it is showing nothing rather than something wrong. The rest
                    of the app still works: pick another screen from the sidebar, or try this one again.
                </p>
                {IS_DEV ? (
                    <pre className="mt-1 max-w-[520px] overflow-x-auto rounded-sm border border-line bg-panel px-3 py-2 text-left font-mono text-micro text-ink-3">
                        {/* eslint-disable-next-line local/no-transport-words -- React's own render error, not a request a server answered; there is no envelope to read. */}
                        {error.message}
                    </pre>
                ) : (
                    <p className="mt-1 font-mono text-micro text-ink-3">Reference {referenceFor(error)}</p>
                )}
                <Button onClick={this.retry} className="mt-2 bg-ink text-white hover:bg-ink/90">
                    <RefreshCw className="size-3.5" strokeWidth={1.5} />
                    Try this screen again
                </Button>
            </div>
        )
    }
}
