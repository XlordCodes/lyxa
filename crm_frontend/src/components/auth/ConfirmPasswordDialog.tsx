import { useEffect, useRef, useState } from "react"
import { answerPasswordPrompt, usePendingPasswordPrompt } from "@/lib/confirm-password"
import {
    Dialog,
    DialogContent,
    DialogDescription,
    DialogFooter,
    DialogHeader,
    DialogTitle,
} from "@/components/ui/dialog"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"

/**
 * One dialog for every destructive action in the app.
 *
 * It says what is about to happen in the caller's own words, because "confirm
 * your password" on its own is a prompt people type into without reading. The
 * password is sent with the request that needed it and is not kept anywhere
 * after this dialog closes.
 */
export function ConfirmPasswordDialog() {
    const pending = usePendingPasswordPrompt()
    const [password, setPassword] = useState("")
    const passwordField = useRef<HTMLInputElement>(null)
    // Where focus was before the dialog opened. The dialog is opened from a
    // pending promise rather than from a DialogTrigger, so nothing else knows
    // what to give focus back to.
    const returnFocusTo = useRef<HTMLElement | null>(null)

    useEffect(() => {
        // A fresh question starts with an empty field: a password left in a
        // closed dialog is a password in the DOM for no reason.
        if (!pending) return
        setPassword("")
        returnFocusTo.current =
            document.activeElement instanceof HTMLElement ? document.activeElement : null
    }, [pending])

    useEffect(() => {
        // Hand focus back when the dialog closes. Without this the keyboard user
        // who pressed the delete button lands on the page body and has to start
        // tabbing from the top again.
        if (pending) return
        const previous = returnFocusTo.current
        if (previous && document.contains(previous)) previous.focus()
        returnFocusTo.current = null
    }, [pending])

    const submit = () => {
        const answer = password.trim()
        if (!answer) return
        answerPasswordPrompt(answer)
    }

    return (
        <Dialog
            open={!!pending}
            onOpenChange={(open) => {
                if (!open) answerPasswordPrompt(null)
            }}
        >
            <DialogContent
                className="sm:max-w-[420px]"
                // Radix focuses the first focusable element, which here is
                // Cancel. The field is what the dialog is asking for, so focus
                // goes there and a keyboard user can type straight away.
                onOpenAutoFocus={(event) => {
                    event.preventDefault()
                    passwordField.current?.focus()
                }}
            >
                <DialogHeader>
                    <DialogTitle>Confirm it is you</DialogTitle>
                    <DialogDescription>
                        {pending?.reason}. Enter your password to continue. This cannot be undone.
                    </DialogDescription>
                </DialogHeader>
                <form
                    onSubmit={(event) => {
                        event.preventDefault()
                        submit()
                    }}
                >
                    <div className="space-y-2 py-4">
                        <Label htmlFor="confirm-password">Your password</Label>
                        <Input
                            id="confirm-password"
                            ref={passwordField}
                            type="password"
                            autoFocus
                            autoComplete="current-password"
                            value={password}
                            onChange={(event) => setPassword(event.target.value)}
                            className="h-9"
                        />
                    </div>
                    <DialogFooter className="gap-2">
                        <Button type="button" variant="ghost" onClick={() => answerPasswordPrompt(null)}>
                            Cancel
                        </Button>
                        <Button type="submit" disabled={!password.trim()}>
                            Continue
                        </Button>
                    </DialogFooter>
                </form>
            </DialogContent>
        </Dialog>
    )
}
