import { errorMessage } from '@/lib/pagination'
import { useState } from 'react'
import { format } from 'date-fns'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { useConsent, useRecordConsent } from '@/hooks/useConsent'

/**
 * Where a yes came from. One click, because the alternative was typing a
 * sentence nobody typed, and a yes that never got recorded is a customer who
 * never gets asked.
 */
export const CONSENT_SOURCES = [
  { value: 'inbound', label: 'They messaged us first' },
  { value: 'website', label: 'Signed up on the site' },
  { value: 'in_person', label: 'Told us in the shop' },
  { value: 'import', label: 'Imported with confirmation' },
  { value: 'other', label: 'Other' },
] as const

export type ConsentSource = (typeof CONSENT_SOURCES)[number]['value']

const SOURCE_LABEL: Record<string, string> = Object.fromEntries(
  CONSENT_SOURCES.map((s) => [s.value, s.label.toLowerCase()]),
)

/**
 * What this customer agreed to, as one line, and the two things a person does
 * here: record a yes they gave, or record that they said stop.
 *
 * The line carries the whole record - status, where the yes came from, and the
 * date - because that is what a request to show consent evidence asks for. The
 * form only appears while a yes is being recorded, so nothing sits under the
 * buttons pretending to be a field that has to be filled in.
 */
export function ConsentPanel({ contactId }: { contactId: number }) {
  const consent = useConsent(contactId)
  const record = useRecordConsent(contactId)
  const [recording, setRecording] = useState(false)
  const [source, setSource] = useState<ConsentSource>('in_person')
  const [note, setNote] = useState('')

  const marketing = consent.data?.whatsapp?.marketing
  const status = marketing?.status ?? 'none'
  const when = marketing?.at ? format(new Date(marketing.at), 'd MMM yyyy') : null

  // What the state means for the next send, in the same breath as the state
  // itself: nobody should have to work out which kind of message the yes unlocks.
  const effect =
    status === 'granted'
      ? 'A campaign will message them. A reply never needed this.'
      : status === 'revoked'
        ? 'A campaign will not message them until they say yes again. A reply still goes through.'
        : 'A campaign will skip them. A reply to their own message still goes through.'

  const state =
    status === 'granted'
      ? ['Given', marketing?.source ? SOURCE_LABEL[marketing.source] ?? marketing.source : null, when]
      : status === 'revoked'
        ? ['Withdrawn', when]
        : ['Not recorded']

  const grant = async () => {
    try {
      await record.mutateAsync({
        channel: 'whatsapp',
        purpose: 'marketing',
        action: 'granted',
        source,
        note: note.trim() || undefined,
      })
      toast.success('Marketing messages allowed on WhatsApp')
      setRecording(false)
      setNote('')
    } catch (error) {
      toast.error(errorMessage(error) || 'Could not record that consent')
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
      toast.success('Marketing messages switched off')
    } catch (error) {
      toast.error(errorMessage(error) || 'Could not record that')
    }
  }

  return (
    <div className="mt-6 border-t border-line pt-4">
      <p className="text-micro font-medium text-ink-3">      Marketing messages, WhatsApp</p>
      <p className="mt-1 text-body text-ink" data-testid="consent-state">
        {state.filter(Boolean).join(' · ')}
      </p>
      <p className="mt-1 text-micro text-ink-3" data-testid="consent-effect">
        {effect}
      </p>

      {recording ? (
        <div className="mt-3 space-y-2">
          <div>
            <Label htmlFor={`consent-source-${contactId}`} className="text-micro text-ink-3">
              Where the yes came from
            </Label>
            <select
              id={`consent-source-${contactId}`}
              value={source}
              onChange={(event) => setSource(event.target.value as ConsentSource)}
              className="mt-1 h-9 w-full rounded-md border border-input bg-transparent px-3 text-sm"
            >
              {CONSENT_SOURCES.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </div>
          <div>
            <Label htmlFor={`consent-note-${contactId}`} className="text-micro text-ink-3">
              Note (optional)
            </Label>
            <Input
              id={`consent-note-${contactId}`}
              value={note}
              onChange={(event) => setNote(event.target.value)}
              placeholder="Anything worth remembering about it"
            />
          </div>
          <div className="flex flex-wrap gap-2">
            <Button type="button" size="sm" onClick={grant} disabled={record.isPending}>
              Save the yes
            </Button>
            <Button
              type="button"
              size="sm"
              variant="outline"
              onClick={() => setRecording(false)}
              disabled={record.isPending}
            >
              Cancel
            </Button>
          </div>
        </div>
      ) : (
        <div className="mt-3 flex flex-wrap gap-2">
          <Button type="button" size="sm" onClick={() => setRecording(true)} disabled={record.isPending}>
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
      )}
    </div>
  )
}
