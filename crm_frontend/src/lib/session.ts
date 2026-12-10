/*
  One place that knows a token stopped working mid-session.

  The axios interceptor cannot open a dialog and the dialog cannot see inside
  axios, so the interceptor announces it here and the gate subscribes. Kept out
  of the query cache on purpose: this is a fact about the session, not data.
*/
type Listener = () => void

const listeners = new Set<Listener>()

export function onSessionExpired(listener: Listener): () => void {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

export function notifySessionExpired(): void {
  listeners.forEach((listener) => listener())
}
