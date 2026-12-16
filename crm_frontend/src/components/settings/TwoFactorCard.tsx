import { useState } from 'react'
import { toast } from 'sonner'
import { Copy } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { ListState } from '@/components/ui/list-state'
import { useConfirmMfa, useDisableMfa, useEnrolMfa, useMfaStatus } from '@/hooks/useMfa'
import { errorMessage } from '@/lib/pagination'
import { formatDateTime } from '@/lib/dates'

/*
  The second factor, on the screen where the password lives.

  Two things this card refuses to do, because both would make the factor
  decorative. It does not call the account protected until a code from the app
  has come back and been checked, so a half-finished setup leaves the account
  exactly as it was. And it shows the recovery codes once, in the same breath as
  the code that switched it on, because they are stored hashed and cannot be
  shown again.

  There is no QR image: the secret and the otpauth:// link are both printed as
  text, which any authenticator app can take by hand or by pasting the link.
*/

function CopyField({ label, value }: { label: string; value: string }) {
  return (
    <div className="space-y-1">
      <div className="flex items-center justify-between gap-2">
        <span className="text-[11px] uppercase tracking-wide text-ink-4">{label}</span>
        <Button
          type="button"
          size="sm"
          variant="ghost"
          onClick={() => {
            navigator.clipboard.writeText(value)
            toast.success(`${label} copied`)
          }}
        >
          <Copy className="h-3.5 w-3.5" aria-hidden="true" />
          <span className="sr-only">Copy {label}</span>
        </Button>
      </div>
      <code className="block break-all rounded-sm border border-line bg-sunken px-2.5 py-2 font-mono text-[12px] text-ink">
        {value}
      </code>
    </div>
  )
}

export function TwoFactorCard() {
  const { data, isLoading, error, refetch, isFetching } = useMfaStatus()
  const enrol = useEnrolMfa()
  const confirm = useConfirmMfa()
  const disable = useDisableMfa()

  const [secret, setSecret] = useState<string | null>(null)
  const [uri, setUri] = useState<string | null>(null)
  const [code, setCode] = useState('')
  const [codes, setCodes] = useState<string[] | null>(null)
  const [password, setPassword] = useState('')
  const [confirmError, setConfirmError] = useState<string | null>(null)
  const [disableError, setDisableError] = useState<string | null>(null)

  const status = isLoading ? 'loading' : error ? 'error' : !data ? 'empty' : 'ready'
  const on = Boolean(data?.enabled)

  const startSetup = () => {
    setConfirmError(null)
    setCodes(null)
    enrol.mutate(undefined, {
      onSuccess: (enrolment) => {
        setSecret(enrolment.secret)
        setUri(enrolment.otpauth_uri)
      },
      onError: (err) => setConfirmError(errorMessage(err) || 'Could not start the setup.'),
    })
  }

  const finishSetup = (event: React.FormEvent) => {
    event.preventDefault()
    setConfirmError(null)
    confirm.mutate(code.trim(), {
      onSuccess: (result) => {
        setCodes(result.recovery_codes)
        setSecret(null)
        setUri(null)
        setCode('')
        toast.success('Two-factor authentication is on')
      },
      onError: (err) =>
        setConfirmError(errorMessage(err) || 'That code was not accepted. Check the app and try the current one.'),
    })
  }

  const turnOff = (event: React.FormEvent) => {
    event.preventDefault()
    setDisableError(null)
    disable.mutate(password, {
      onSuccess: () => {
        setPassword('')
        setCodes(null)
        toast.success('Two-factor authentication is off')
      },
      onError: (err) => setDisableError(errorMessage(err) || 'That password was not accepted.'),
    })
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Two-factor authentication</CardTitle>
        <CardDescription>
          A six-digit code from your authenticator app, asked for after your password. If someone
          learns your password, this is the part they still do not have.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <ListState
          status={status}
          rows={1}
          noun="your two-factor setting"
          error={error}
          onRetry={() => refetch()}
          retrying={isFetching}
          emptyTitle="Not set up"
          emptyBody="Turn it on to require a code at sign-in."
        >
          <div className="flex flex-wrap items-center gap-2">
            <span
              className={`rounded-sm border px-2 py-0.5 text-[11px] ${
                on ? 'border-line bg-sunken text-ink' : 'border-line bg-panel text-ink-3'
              }`}
            >
              {on ? 'On' : 'Off'}
            </span>
            {on && data?.enabled_at ? (
              <span className="text-[12px] text-ink-3">since {formatDateTime(data.enabled_at)}</span>
            ) : null}
            {on ? (
              <span className="text-[12px] text-ink-3">
                {data?.recovery_codes_left ?? 0} recovery code
                {(data?.recovery_codes_left ?? 0) === 1 ? '' : 's'} left
              </span>
            ) : null}
          </div>

          {!on && !secret && !codes ? (
            <div>
              <Button size="sm" disabled={enrol.isPending} onClick={startSetup}>
                {enrol.isPending ? 'Starting…' : 'Set up two-factor'}
              </Button>
            </div>
          ) : null}

          {secret ? (
            <form className="space-y-3 rounded-sm border border-line bg-panel-alt p-3" onSubmit={finishSetup}>
              <p className="text-[12px] text-ink-2">
                Add this to your authenticator app, then enter the six-digit code it shows. Nothing
                changes until that code is accepted.
              </p>
              <CopyField label="Setup key" value={secret} />
              <CopyField label="Setup link" value={uri ?? ''} />
              <div className="space-y-2">
                <Label htmlFor="mfa_code" className="text-[12px] text-ink-2">
                  Six-digit code
                </Label>
                <Input
                  id="mfa_code"
                  inputMode="numeric"
                  autoComplete="one-time-code"
                  maxLength={6}
                  value={code}
                  onChange={(event) => setCode(event.target.value.replace(/\D/g, ''))}
                  className="h-9 w-32 font-mono tracking-widest"
                  required
                />
              </div>
              {confirmError ? (
                <p role="alert" className="rounded-sm border border-risk/30 bg-risk-quiet px-2.5 py-2 text-[12px] text-ink">
                  {confirmError}
                </p>
              ) : null}
              <div className="flex flex-wrap gap-2">
                <Button type="submit" size="sm" disabled={confirm.isPending || code.length !== 6}>
                  {confirm.isPending ? 'Checking…' : 'Turn it on'}
                </Button>
                <Button
                  type="button"
                  size="sm"
                  variant="ghost"
                  onClick={() => {
                    setSecret(null)
                    setUri(null)
                    setCode('')
                    setConfirmError(null)
                  }}
                >
                  Cancel
                </Button>
              </div>
            </form>
          ) : null}

          {codes ? (
            <div className="space-y-2 rounded-sm border border-line bg-panel-alt p-3">
              <p className="text-[12px] font-medium text-ink">
                Save these recovery codes now. This is the only time they are shown.
              </p>
              <p className="text-[12px] text-ink-3">
                Each one signs you in once if you lose your phone. They are stored hashed, so nobody
                can show them to you again, not even us.
              </p>
              <ul className="grid grid-cols-2 gap-1 font-mono text-[12px] text-ink">
                {codes.map((recoveryCode) => (
                  <li key={recoveryCode}>{recoveryCode}</li>
                ))}
              </ul>
              <div className="flex flex-wrap gap-2">
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  onClick={() => {
                    navigator.clipboard.writeText(codes.join('\n'))
                    toast.success('Recovery codes copied')
                  }}
                >
                  <Copy className="mr-1.5 h-3.5 w-3.5" aria-hidden="true" />
                  Copy all
                </Button>
                <Button type="button" size="sm" onClick={() => setCodes(null)}>
                  I have saved them
                </Button>
              </div>
            </div>
          ) : null}

          {on ? (
            <form className="space-y-2 border-t border-line pt-3" onSubmit={turnOff}>
              <Label htmlFor="mfa_disable_password" className="text-[12px] text-ink-2">
                Turn it off
              </Label>
              <p className="text-[12px] text-ink-3">
                Confirm your password to remove the second factor from this account.
              </p>
              <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
                <Input
                  id="mfa_disable_password"
                  type="password"
                  autoComplete="current-password"
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                  className="h-9 sm:max-w-xs"
                  required
                />
                <Button type="submit" size="sm" variant="outline" disabled={disable.isPending}>
                  {disable.isPending ? 'Turning off…' : 'Turn off'}
                </Button>
              </div>
              {disableError ? (
                <p role="alert" className="rounded-sm border border-risk/30 bg-risk-quiet px-2.5 py-2 text-[12px] text-ink">
                  {disableError}
                </p>
              ) : null}
            </form>
          ) : null}
        </ListState>
      </CardContent>
    </Card>
  )
}
