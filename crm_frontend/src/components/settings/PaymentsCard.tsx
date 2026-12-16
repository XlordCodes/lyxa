import { useState } from 'react'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { StatusPill } from '@/components/ui/status-pill'
import {
  useConnectProvider,
  useDisconnectProvider,
  usePaymentsProvider,
} from '@/hooks/usePaymentsProvider'
import { errorMessage } from '@/lib/pagination'

/**
 * Taking payment online: the workspace's own Razorpay account.
 *
 * Two things this screen refuses to do:
 *
 * - pretend it is ready. With nothing connected it says what is missing and
 *   where to get it, and the pay page keeps telling customers to reply instead
 *   of offering a button;
 * - show a secret back. The key secret and the webhook secret are typed once and
 *   never displayed again, not even masked, because a masked field invites
 *   somebody to "check" it and the API cannot answer.
 */
export function PaymentsCard() {
  const provider = usePaymentsProvider()
  const connect = useConnectProvider()
  const disconnect = useDisconnectProvider()

  const [editing, setEditing] = useState(false)
  const [keyId, setKeyId] = useState('')
  const [keySecret, setKeySecret] = useState('')
  const [webhookSecret, setWebhookSecret] = useState('')
  const [error, setError] = useState<string | null>(null)

  const state = provider.data
  const connected = state?.connected ?? false

  const submit = async () => {
    if (!keyId.trim()) {
      setError('The key id is the short one Razorpay shows beside the secret.')
      return
    }
    if (!keySecret.trim() && !state?.key_secret_set) {
      setError('The key secret is needed as well: Razorpay shows both together.')
      return
    }
    try {
      await connect.mutateAsync({
        key_id: keyId.trim(),
        key_secret: keySecret.trim() || undefined,
        webhook_secret: webhookSecret.trim() || undefined,
      })
      toast.success('Razorpay connected.')
      // Cleared from the form the moment it is stored: it is not shown again.
      setKeySecret('')
      setWebhookSecret('')
      setKeyId('')
      setError(null)
      setEditing(false)
    } catch (caught) {
      setError(errorMessage(caught) || 'Could not save those keys.')
    }
  }

  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div>
            <CardTitle>Online payment</CardTitle>
            <CardDescription>
              Your own Razorpay account, so a customer can pay an invoice from the link you send them.
            </CardDescription>
          </div>
          <StatusPill tone={connected ? 'positive' : 'neutral'}>
            {connected ? 'Connected' : 'Not connected'}
          </StatusPill>
        </div>
      </CardHeader>

      <CardContent className="space-y-4">
        {provider.isError ? (
          <p className="text-micro text-ink-2">
            Could not read this setting. {errorMessage(provider.error)}
          </p>
        ) : null}

        {!connected && !editing ? (
          <div className="space-y-3">
            <p className="text-body text-ink-2">
              Nothing is connected yet, so invoices carry no pay link and the pay page tells
              customers to reply to your message. To turn it on you need a Razorpay account.
            </p>
            <ol className="list-decimal space-y-1 pl-5 text-micro text-ink-2">
              <li>
                Create an account at razorpay.com and finish their KYC. Payments cannot be received
                until that clears, and only you can do it.
              </li>
              <li>
                In the Razorpay dashboard open <strong>Account &amp; Settings → API Keys</strong> and
                generate a key. It gives you a key id and a key secret, shown once.
              </li>
              <li>
                Under <strong>Settings → Webhooks</strong> add this URL, choose the{' '}
                <code className="rounded bg-sunken px-1">payment.captured</code> and{' '}
                <code className="rounded bg-sunken px-1">order.paid</code> events, and set a secret
                for it:
                <div className="mt-1 break-all rounded-sm border border-line bg-sunken px-2 py-1 font-mono text-micro text-ink">
                  {state?.webhook_url ?? 'https://your-app/v1/api/pay/{token}/webhook'}
                </div>
              </li>
              <li>Paste the key id, the key secret and the webhook secret here.</li>
            </ol>
          </div>
        ) : null}

        {connected && !editing ? (
          <div className="space-y-2">
            <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-body">
              <dt className="text-ink-3">Provider</dt>
              <dd className="text-ink">Razorpay</dd>
              <dt className="text-ink-3">Key id</dt>
              <dd className="font-mono text-ink">{state?.key_id}</dd>
              <dt className="text-ink-3">Key secret</dt>
              <dd className="text-ink">Set, and never shown again</dd>
              <dt className="text-ink-3">Webhook secret</dt>
              <dd className="text-ink">{state?.webhook_secret_set ? 'Set' : 'Not set'}</dd>
            </dl>
            {!state?.webhook_secret_set ? (
              <p className="text-micro text-ink-2">
                Without a webhook secret no payment can be confirmed, so invoices will not be marked
                paid. Add it below.
              </p>
            ) : null}
          </div>
        ) : null}

        {editing ? (
          <form
            className="space-y-3"
            onSubmit={(event) => {
              event.preventDefault()
              submit()
            }}
          >
            <div>
              <Label htmlFor="razorpay-key-id" className="text-micro text-ink-2">
                Key id
              </Label>
              <Input
                id="razorpay-key-id"
                value={keyId}
                onChange={(event) => setKeyId(event.target.value)}
                placeholder="rzp_live_..."
                autoComplete="off"
              />
            </div>
            <div>
              <Label htmlFor="razorpay-key-secret" className="text-micro text-ink-2">
                Key secret{state?.key_secret_set ? ' (leave blank to keep the one stored)' : ''}
              </Label>
              <Input
                id="razorpay-key-secret"
                type="password"
                value={keySecret}
                onChange={(event) => setKeySecret(event.target.value)}
                autoComplete="new-password"
              />
              <p className="mt-1 text-micro text-ink-3">
                Stored encrypted and never shown again, not even to you.
              </p>
            </div>
            <div>
              <Label htmlFor="razorpay-webhook-secret" className="text-micro text-ink-2">
                Webhook secret{state?.webhook_secret_set ? ' (leave blank to keep it)' : ''}
              </Label>
              <Input
                id="razorpay-webhook-secret"
                type="password"
                value={webhookSecret}
                onChange={(event) => setWebhookSecret(event.target.value)}
                autoComplete="new-password"
              />
            </div>
            {error ? (
              <p role="alert" className="text-micro text-risk">
                {error}
              </p>
            ) : null}
            <div className="flex flex-wrap justify-end gap-2">
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => {
                  setEditing(false)
                  setError(null)
                  setKeySecret('')
                  setWebhookSecret('')
                }}
              >
                Cancel
              </Button>
              <Button type="submit" size="sm" disabled={connect.isPending}>
                {connect.isPending ? 'Saving…' : 'Save keys'}
              </Button>
            </div>
          </form>
        ) : null}
      </CardContent>

      {!editing ? (
        <div className="flex flex-wrap items-center gap-2 px-6 pb-6">
          <Button type="button" size="sm" variant={connected ? 'outline' : 'default'} onClick={() => setEditing(true)}>
            {connected ? 'Replace keys' : 'Connect Razorpay'}
          </Button>
          {connected ? (
            <Button
              type="button"
              size="sm"
              variant="ghost"
              disabled={disconnect.isPending}
              onClick={async () => {
                try {
                  await disconnect.mutateAsync()
                  toast.success('Razorpay disconnected. Pay links already sent no longer work.')
                } catch (caught) {
                  toast.error(errorMessage(caught) || 'Could not disconnect.')
                }
              }}
            >
              Disconnect
            </Button>
          ) : null}
        </div>
      ) : null}
    </Card>
  )
}
