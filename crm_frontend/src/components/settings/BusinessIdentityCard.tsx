import { useEffect, useState } from 'react'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { ListState } from '@/components/ui/list-state'
import { useAuth } from '@/hooks/useAuth'
import { useGstSupplier } from '@/hooks/useGstSupplier'
import { useUpdateTenant } from '@/hooks/useUpdateTenant'
import { errorMessage } from '@/lib/pagination'

/*
  The workspace's own tax identity.

  This is what an issued invoice prints as the supplier, and what the issue
  route refuses to run without. Until it is set, a workspace can draft invoices
  and attach documents but cannot issue one of its own - which is the state
  every new workspace started in, because nothing in the product could write
  these fields.

  It stays editable after the first invoice on purpose. An invoice keeps the
  details it was issued under, so correcting an address here cannot rewrite a
  document that is already in a customer's hands; the change is audited
  instead.
*/

interface Form {
  legal_name: string
  gstin: string
  state_code: string
  address_line1: string
  address_line2: string
  city: string
  postal_code: string
}

const EMPTY: Form = {
  legal_name: '',
  gstin: '',
  state_code: '',
  address_line1: '',
  address_line2: '',
  city: '',
  postal_code: '',
}

export function BusinessIdentityCard() {
  const { user } = useAuth()
  const supplier = useGstSupplier()
  const update = useUpdateTenant()
  const [form, setForm] = useState<Form>(EMPTY)
  const [problem, setProblem] = useState<string | null>(null)

  useEffect(() => {
    if (!supplier.data) return
    setForm({
      legal_name: supplier.data.legal_name ?? '',
      gstin: supplier.data.gstin ?? '',
      state_code: supplier.data.state_code ?? '',
      address_line1: supplier.data.address_line1 ?? '',
      address_line2: supplier.data.address_line2 ?? '',
      city: supplier.data.city ?? '',
      postal_code: supplier.data.postal_code ?? '',
    })
  }, [supplier.data])

  const status = supplier.isLoading ? 'loading' : supplier.error ? 'error' : !supplier.data ? 'empty' : 'ready'

  const field = (name: keyof Form) => ({
    id: `identity_${name}`,
    value: form[name],
    onChange: (event: React.ChangeEvent<HTMLInputElement>) =>
      setForm((current) => ({ ...current, [name]: event.target.value })),
    className: 'h-9',
  })

  const save = (event: React.FormEvent) => {
    event.preventDefault()
    setProblem(null)
    if (!user?.tenant_id) return
    update.mutate(
      { tenantId: user.tenant_id, ...form },
      {
        onSuccess: () => toast.success('Business identity saved'),
        onError: (error) =>
          setProblem(errorMessage(error) || 'That could not be saved. Check the fields and try again.'),
      },
    )
  }

  // What is on the server decides whether invoices can be issued, not what is
  // in the form: a card that says "complete" while the server has just refused
  // the values on screen is worse than saying nothing.
  const complete = Boolean(
    supplier.data?.legal_name && supplier.data?.gstin && supplier.data?.state_code && supplier.data?.address_line1,
  )
  const saved = supplier.data
  const dirty = Boolean(
    saved &&
      (saved.legal_name !== form.legal_name ||
        (saved.gstin ?? '') !== form.gstin ||
        (saved.state_code ?? '') !== form.state_code ||
        (saved.address_line1 ?? '') !== form.address_line1 ||
        (saved.address_line2 ?? '') !== form.address_line2 ||
        (saved.city ?? '') !== form.city ||
        (saved.postal_code ?? '') !== form.postal_code),
  )

  return (
    <Card>
      <CardHeader>
        <CardTitle>Business identity</CardTitle>
        <CardDescription>
          Your registered name, GSTIN, state and address. This is what every invoice you issue prints
          as the supplier, and an invoice cannot be issued until it is complete.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <ListState
          status={status}
          rows={2}
          noun="your business identity"
          error={supplier.error}
          onRetry={() => supplier.refetch()}
          retrying={supplier.isFetching}
          emptyTitle="Nothing set yet"
          emptyBody="Fill this in to be able to issue invoices."
        >
          <form className="space-y-3" onSubmit={save}>
            <div className="grid gap-3 sm:grid-cols-2">
              <div className="space-y-1.5">
                <Label htmlFor="identity_legal_name" className="text-[12px] text-ink-2">
                  Registered name
                </Label>
                <Input {...field('legal_name')} autoComplete="organization" required />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="identity_gstin" className="text-[12px] text-ink-2">
                  GSTIN
                </Label>
                <Input {...field('gstin')} className="h-9 font-mono uppercase" maxLength={15} required />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="identity_state_code" className="text-[12px] text-ink-2">
                  State code
                </Label>
                <Input
                  {...field('state_code')}
                  className="h-9 w-24 font-mono"
                  inputMode="numeric"
                  maxLength={2}
                  placeholder="33"
                  required
                />
                <p className="text-[11px] text-ink-4">
                  The two-digit GST state code, not the name. 33 is Tamil Nadu.
                </p>
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="identity_city" className="text-[12px] text-ink-2">
                  City
                </Label>
                <Input {...field('city')} required />
              </div>
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="identity_address_line1" className="text-[12px] text-ink-2">
                Address
              </Label>
              <Input {...field('address_line1')} required />
              <Input {...field('address_line2')} placeholder="Building, floor (optional)" />
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="identity_postal_code" className="text-[12px] text-ink-2">
                PIN code
              </Label>
              <Input {...field('postal_code')} className="h-9 w-32 font-mono" inputMode="numeric" maxLength={6} required />
            </div>

            {problem ? (
              <p role="alert" className="rounded-sm border border-risk/30 bg-risk-quiet px-2.5 py-2 text-[12px] text-ink">
                {problem}
              </p>
            ) : null}

            <div className="flex flex-wrap items-center gap-3">
              <Button type="submit" size="sm" disabled={update.isPending}>
                {update.isPending ? 'Saving…' : 'Save identity'}
              </Button>
              <span className="text-[12px] text-ink-3">
                {dirty
                  ? 'Not saved yet. Save to apply these details.'
                  : complete
                    ? 'Complete. Invoices you issue print these details.'
                    : 'Incomplete. Invoices cannot be issued until the name, GSTIN, state and address are set.'}
              </span>
            </div>
          </form>
        </ListState>
      </CardContent>
    </Card>
  )
}
