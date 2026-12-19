import { useState } from 'react'
import { Button } from '@/components/ui/button'
import { useAuth } from '@/hooks/useAuth'
import { errorMessage } from '@/lib/pagination'
import api from '@/lib/api'

/*
  One line in the shell for an account that has not confirmed its address.

  It says what is true and what to do about it, and it goes away the moment the
  address is confirmed. A workspace with no email sender configured answers with
  that instead of pretending a link is on its way.
*/

export function VerifyEmailBanner() {
  const { user } = useAuth()
  const [sent, setSent] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  if (!user || user.email_verified !== false) return null

  const resend = async () => {
    setBusy(true)
    setError(null)
    setSent(null)
    try {
      // Typed, so the response's own sentence is distinguishable from an
      // error's message: the rule reports a message read off anything the
      // compiler cannot name, and an untyped axios body is exactly that.
      const response = await api.post<{ message?: string }>('/auth/email/resend')
      setSent(response.data?.message ?? 'A confirmation link is on its way.')
    } catch (caught) {
      setError(errorMessage(caught))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div
      role="status"
      className="flex flex-wrap items-center justify-between gap-2 border-b border-line bg-warn-quiet px-4 py-2 text-[12px] text-ink"
    >
      <span>
        Confirm your email address to finish setting up this account.
        {sent ? <span className="text-ink-3"> {sent}</span> : null}
        {error ? <span className="text-risk"> {error}</span> : null}
      </span>
      <Button size="sm" variant="outline" disabled={busy} onClick={() => void resend()}>
        {busy ? 'Sending…' : 'Send the link again'}
      </Button>
    </div>
  )
}
