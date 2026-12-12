import { useSyncExternalStore } from "react"

/**
 * The password prompt for the actions that cannot be undone.
 *
 * The server refuses a delete or a role change without the caller's own
 * password, because a session token alone is not proof that the person is at the
 * keyboard. That refusal has to be answerable from the screen, so this module
 * owns one dialog for the whole app rather than a copy of it per screen.
 *
 * Usage is a plain function, because the question is asked from a click handler:
 *
 *   const password = await askForPassword("Delete this deal")
 *   if (!password) return
 *   removeDeal.mutate({ id, password })
 *
 * A cancelled prompt resolves to null, and the caller does nothing. Nothing here
 * stores the password: it goes straight into the request header and is dropped.
 */

interface PendingPrompt {
    reason: string
    resolve: (password: string | null) => void
}

let pending: PendingPrompt | null = null
const listeners = new Set<() => void>()

function emit() {
    listeners.forEach((listener) => listener())
}

function subscribe(listener: () => void) {
    listeners.add(listener)
    return () => {
        listeners.delete(listener)
    }
}

/** Ask the person for their password. Resolves with it, or null if they cancel. */
export function askForPassword(reason: string): Promise<string | null> {
    return new Promise((resolve) => {
        pending = { reason, resolve }
        emit()
    })
}

/** Called by the dialog: hands the answer back and closes it. */
export function answerPasswordPrompt(password: string | null) {
    const asked = pending
    pending = null
    emit()
    asked?.resolve(password)
}

/** What the host dialog renders: the pending question, if there is one. */
export function usePendingPasswordPrompt(): PendingPrompt | null {
    return useSyncExternalStore(subscribe, () => pending, () => null)
}

/** The header the server reads. Kept here so a call site cannot misspell it. */
export const CONFIRM_PASSWORD_HEADER = "X-Confirm-Password"

export function passwordHeaders(password: string): Record<string, string> {
    return { [CONFIRM_PASSWORD_HEADER]: password }
}
