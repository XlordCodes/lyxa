// src/components/contacts/PortalLinkButton.tsx
/**
 * Hand the customer their own page, or call the one they have back.
 *
 * The page itself is served by the API, not by this app: it is for somebody who
 * is not a user of the product and has no session, so it is a link to copy and
 * send rather than a route in here. What this button does is get that link and
 * put it on the clipboard, because a link nobody can find is a feature that only
 * exists in the API.
 */
import { useState } from 'react'
import { Link2 } from 'lucide-react'
import { toast } from 'sonner'

import api from '@/lib/api'
import { Button } from '@/components/ui/button'
import { errorMessage } from '@/lib/pagination'

interface PortalLinkButtonProps {
  contactId: number
}

export function PortalLinkButton({ contactId }: PortalLinkButtonProps) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  // Shown when the browser will not put it on the clipboard: losing the link
  // silently would be worse than a sentence nobody can paste.
  const [shown, setShown] = useState<string | null>(null)

  const call = async (method: 'get' | 'post', path: string, done: string) => {
    setBusy(true)
    setError(null)
    try {
      const response =
        method === 'get'
          ? await api.get<{ url: string }>(path)
          : await api.post<{ url: string }>(path, {})
      const url = response.data.url
      setShown(url)
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(url)
        toast.success(done)
      }
    } catch (err) {
      setError(errorMessage(err) || 'The server refused it.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="flex flex-wrap items-center gap-2">
      <Button
        variant="ghost"
        size="sm"
        className="h-8"
        disabled={busy}
        onClick={() => call('get', `/contacts/${contactId}/portal-link`, 'Portal link copied')}
      >
        <Link2 className="mr-1 size-3.5" />
        Copy portal link
      </Button>
      <Button
        variant="ghost"
        size="sm"
        className="h-8"
        disabled={busy}
        onClick={() =>
          call('post', `/contacts/${contactId}/portal-link/revoke`, 'Old link cancelled, new one copied')
        }
      >
        Cancel old link
      </Button>
      {error ? (
        <p role="alert" className="text-micro text-risk">
          {error}
        </p>
      ) : null}
      {shown ? (
        <p className="w-full text-micro text-ink-3">
          If it did not copy, the link is <span className="break-all">{shown}</span>
        </p>
      ) : null}
    </div>
  )
}
