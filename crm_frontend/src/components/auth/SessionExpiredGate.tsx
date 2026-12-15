import { useEffect, useRef, useState } from "react"
import { useLocation } from "react-router-dom"
import { useQueryClient } from "@tanstack/react-query"
import { AlertTriangle, Loader2 } from "lucide-react"

import { useAuth } from "@/hooks/useAuth"
import { onSessionExpired } from "@/lib/session"
import { errorMessage } from "@/lib/pagination"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import {
    Dialog,
    DialogContent,
    DialogDescription,
    DialogFooter,
    DialogHeader,
    DialogTitle,
} from "@/components/ui/dialog"

/*
  A token that expires halfway through a form.

  Bouncing to /login unmounts the page, and everything typed into it goes with
  the page. So the session is renewed in place instead: a dialog over the screen
  that still holds the work, the same email prefilled, and on success the page
  stays exactly as it was and its data refetches.

  Signing out is still there, for someone who would rather start over.
*/
export function SessionExpiredGate() {
    const { user, login, logout } = useAuth()
    const queryClient = useQueryClient()
    const location = useLocation()

    const [open, setOpen] = useState(false)
    const [email, setEmail] = useState("")
    const [password, setPassword] = useState("")
    const [error, setError] = useState<string | null>(null)
    const [isSubmitting, setIsSubmitting] = useState(false)
    // The same expiry usually fires once per in-flight request. One dialog.
    const openRef = useRef(false)

    useEffect(
        () =>
            onSessionExpired(() => {
                if (openRef.current) return
                if (location.pathname === "/login") return
                openRef.current = true
                setEmail(user?.email ?? "")
                setPassword("")
                setError(null)
                setOpen(true)
            }),
        [location.pathname, user?.email]
    )

    const close = () => {
        openRef.current = false
        setOpen(false)
        setPassword("")
        setError(null)
    }

    const handleSubmit = async (e: React.FormEvent) => {
        e.preventDefault()
        if (isSubmitting) return
        setIsSubmitting(true)
        setError(null)
        try {
            await login(email, password)
            // Everything on screen was fetched with the dead token. Ask again,
            // now that there is a live one, without moving the user.
            await queryClient.invalidateQueries()
            close()
        } catch (err) {
            setError(errorMessage(err))
        } finally {
            setIsSubmitting(false)
        }
    }

    const handleSignOut = async () => {
        close()
        // The session is already dead here, so the route answers 401; awaiting
        // it anyway keeps one path out of the app rather than two.
        await logout()
    }

    return (
        <Dialog open={open} onOpenChange={(next) => (next ? setOpen(true) : handleSignOut())}>
            <DialogContent className="sm:max-w-[420px]">
                <form onSubmit={handleSubmit}>
                    <DialogHeader>
                        <DialogTitle className="flex items-center gap-2">
                            <AlertTriangle className="size-4 text-risk" strokeWidth={1.5} />
                            Your session expired
                        </DialogTitle>
                        <DialogDescription>
                            Sign in again to carry on. This screen keeps what you have typed, and its data
                            reloads once you are back.
                        </DialogDescription>
                    </DialogHeader>

                    <div className="space-y-3 py-4">
                        <div className="space-y-1.5">
                            <Label htmlFor="session-email">Email</Label>
                            <Input
                                id="session-email"
                                type="email"
                                autoComplete="username"
                                value={email}
                                onChange={(e) => setEmail(e.target.value)}
                                required
                            />
                        </div>
                        <div className="space-y-1.5">
                            <Label htmlFor="session-password">Password</Label>
                            <Input
                                id="session-password"
                                type="password"
                                autoComplete="current-password"
                                value={password}
                                onChange={(e) => setPassword(e.target.value)}
                                autoFocus
                                required
                            />
                        </div>
                        {error ? (
                            <p role="alert" className="rounded-sm border border-risk/30 bg-risk-quiet px-2.5 py-2 text-body text-ink">
                                {error}
                            </p>
                        ) : null}
                    </div>

                    <DialogFooter className="gap-2">
                        <Button type="button" variant="ghost" onClick={handleSignOut} disabled={isSubmitting}>
                            Sign out
                        </Button>
                        <Button type="submit" disabled={isSubmitting || !email.trim() || !password}>
                            {isSubmitting ? (
                                <Loader2 className="size-3.5 animate-spin" strokeWidth={1.5} />
                            ) : null}
                            {isSubmitting ? "Signing in" : "Sign in and carry on"}
                        </Button>
                    </DialogFooter>
                </form>
            </DialogContent>
        </Dialog>
    )
}
