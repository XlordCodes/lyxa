import { useState } from 'react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { useConsent, useRecordConsent } from '@/hooks/useConsent'

const WORDING_PLACEHOLDER =
  'The exact words the customer saw, e.g. "Yes, text me offers and updates on WhatsApp."'

/**
 * What this customer agreed to, and the two things a person actually does here:
 * record a yes they gave, or record that they said stop.
 *
 * The wording field is not optional for a yes. An explicit consent with no
 * record of what was asked cannot be shown to anyone later, which is the whole
 * point of recording it.
 */
export function ConsentPanel({ contactId }: { contactId: number }) {
  const consent = useConsent(contactId)
  const record = useRecordConsent(contactId)
  const [wording, setWording] = useState('')

  const marketing = consent.data?.whatsapp?.marketing
  const status = marketing?.status ?? 'none'

  const grant = async () => {
    if (!wording.trim()) {
      toast.error('Record the words the customer agreed to before saving a yes')
      return
    }
    try {
      await record.mutateAsync({
        channel: 'whatsapp',
        purpose: 'marketing',
        action: 'granted',
        wording: wording.trim(),
      })
      toast.success('Marketing consent recorded for WhatsApp')
      setWording('')
    } catch (error) {
      const detail =
        (error as { response?: { data?: { detail?: string } } })?.response?.data?.detail ||
        'Could not record that consent'
      toast.error(detail)
    }
  }

  const revoke = async () => {
    try {
      await record.mutateAsync({
        channel: 'whatsapp',
        purpose: 'marketing',
        action: 'revoked',
        note: 'recorded from the contact panel',
      })
      toast.success('Marketing consent revoked')
    } catch (error) {
      const detail =
        (error as { response?: { data?: { detail?: string } } })?.response?.data?.detail ||
        'Could not record that'
      toast.error(detail)
    }
  }

  return (
    <div className="mt-6 border-t border-line pt-4">
      <p className="text-micro font-medium text-ink-3">Marketing consent, WhatsApp</p>
      <p className="mt-1 text-body text-ink">
        {status === 'granted'
          ? 'Given'
          : status === 'revoked'
            ? 'Withdrawn'
            : 'Never recorded'}
      </p>
      {marketing?.wording && (
        <p className="mt-1 text-micro text-ink-2">They agreed to: “{marketing.wording}”</p>
      )}
      <p className="mt-1 text-micro text-ink-3">
        A campaign will not message this customer without a yes here. A message they send you can
        still be answered from the inbox.
      </p>

      <div className="mt-3 space-y-2">
        <Label htmlFor={`consent-wording-${contactId}`} className="text-micro text-ink-3">
          Words they agreed to
        </Label>
        <Input
          id={`consent-wording-${contactId}`}
          value={wording}
          onChange={(event) => setWording(event.target.value)}
          placeholder={WORDING_PLACEHOLDER}
        />
        <div className="flex gap-2">
          <Button type="button" size="sm" onClick={grant} disabled={record.isPending}>
            Record a yes
          </Button>
          <Button
            type="button"
            size="sm"
            variant="outline"
            onClick={revoke}
            disabled={record.isPending || status === 'revoked'}
          >
            They said stop
          </Button>
        </div>
      </div>
    </div>
  )
}
