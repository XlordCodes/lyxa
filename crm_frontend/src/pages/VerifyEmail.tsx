import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import api from '@/lib/api'
import { errorMessage } from '@/lib/pagination'

/*
  The page the confirmation link lands on.

  The token in the address is the whole authorisation: the person clicking it is
  usually not signed in, and often not on the device they signed up from. One
  call, one answer, and a way onward either way.
*/

type State = 'working' | 'done' | 'failed'

export default function VerifyEmail() {
  const [params] = useSearchParams()
  const token = params.get('token') ?? ''
  const [state, setState] = useState<State>('working')
  const [message, setMessage] = useState('')

  useEffect(() => {
    let cancelled = false
    if (!token) {
      setState('failed')
      setMessage('This link is missing its code. Open the link from your email again, or sign in and ask for a new one.')
      return () => { cancelled = true }
    }
    const run = async () => {
      try {
        // Typed for the same reason as the resend banner: the server's own
        // sentence, not a transport message.
        const response = await api.post<{ message?: string }>('/auth/email/verify', { token })
        if (cancelled) return
        setState('done')
        setMessage(response.data?.message ?? 'Your address is verified.')
      } catch (caught) {
        if (cancelled) return
        setState('failed')
        setMessage(errorMessage(caught))
      }
    }
    void run()
    return () => { cancelled = true }
  }, [token])

  return (
    <div className="mx-auto flex min-h-screen w-full max-w-[440px] flex-col justify-center gap-4 p-[18px]">
      <div className="rounded-md border border-line bg-surface p-6">
        <h1 className="text-[15px] font-medium text-ink">
          {state === 'working' ? 'Confirming your address' : state === 'done' ? 'Address confirmed' : 'That link did not work'}
        </h1>
        <p
          role={state === 'failed' ? 'alert' : 'status'}
          className={`mt-2 text-[12px] leading-5 ${state === 'failed' ? 'text-risk' : 'text-ink-3'}`}
        >
          {state === 'working' ? 'One moment.' : message}
        </p>
        <div className="mt-4 flex items-center gap-3 text-[12px]">
          <Link to="/" className="text-accent underline-offset-2 hover:underline">
            Go to the workspace
          </Link>
          {state === 'failed' ? (
            <Link to="/login" className="text-ink-3 underline-offset-2 hover:underline">
              Sign in
            </Link>
          ) : null}
        </div>
      </div>
    </div>
  )
}
