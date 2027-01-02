import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { toast } from 'sonner'

import { errorMessage } from '@/lib/pagination'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { ListState } from '@/components/ui/list-state'
import { Sheet, SheetContent, SheetHeader, SheetTitle, SheetDescription } from '@/components/ui/sheet'
import { useCompanies, useCompany, useCreateCompany, useLinkContact, useUnlinkContact } from '@/hooks/useCompanies'
import { useCanWrite } from '@/hooks/useCanWrite'
import { useContacts } from '@/hooks/useContacts'

/**
 * The firms this workspace deals with, and who is at each one.
 *
 * This is the page the old free-text field could not be: a list you can scan,
 * search by name or domain, and open to see the people at that firm. The
 * alternative, today, is remembering which contact's notes mention them.
 */
export function Companies() {
  const [search, setSearch] = useState('')
  const [debounced, setDebounced] = useState('')
  const [searchParams, setSearchParams] = useSearchParams()
  const focus = searchParams.get('company')
  const focusId = focus && /^\d+$/.test(focus) ? Number(focus) : null

  useEffect(() => {
    const timer = setTimeout(() => setDebounced(search.trim()), 250)
    return () => clearTimeout(timer)
  }, [search])

  const companies = useCompanies(debounced || undefined)
  const rows = companies.data ?? []
  const state = companies.isLoading
    ? 'loading'
    : companies.isError
      ? 'error'
      : rows.length === 0
        ? 'empty'
        : 'ready'

  const open = (id: number) => {
    const next = new URLSearchParams(searchParams)
    next.set('company', String(id))
    setSearchParams(next)
  }
  const close = () => {
    const next = new URLSearchParams(searchParams)
    next.delete('company')
    setSearchParams(next, { replace: true })
  }

  return (
    <div className="w-full px-4 py-6 lg:px-8">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-title font-semibold text-ink">Companies</h1>
          <p className="mt-1 text-micro text-ink-3">
            The firms behind your customers, one record per firm
          </p>
        </div>
        <NewCompany />
      </div>

      <div className="mb-3 max-w-sm">
        <Label htmlFor="company-search" className="sr-only">
          Search companies
        </Label>
        <Input
          id="company-search"
          value={search}
          onChange={(event) => setSearch(event.target.value)}
          placeholder="Search by name or domain"
        />
      </div>

      <ListState
        status={state}
        noun="companies"
        error={companies.error}
        onRetry={() => companies.refetch()}
        retrying={companies.isFetching}
        emptyTitle="No companies yet"
        emptyBody="A company appears here when you add one, or when a contact's address matches a domain you have added."
      >
        <ul className="divide-y divide-line rounded-sm border border-line bg-panel">
          {rows.map((company) => (
            <li key={company.id}>
              <button
                type="button"
                onClick={() => open(company.id)}
                className="flex w-full flex-wrap items-baseline gap-x-3 gap-y-1 px-4 py-2 text-left hover:bg-panel-alt"
              >
                <span className="text-body text-ink">{company.name}</span>
                <span className="text-micro text-ink-3">{company.domain ?? 'no domain'}</span>
                <span className="ml-auto text-micro text-ink-2">
                  {company.contact_count} {company.contact_count === 1 ? 'contact' : 'contacts'}
                </span>
              </button>
            </li>
          ))}
        </ul>
      </ListState>

      <Sheet open={focusId !== null} onOpenChange={(isOpen) => (isOpen ? undefined : close())}>
        {/* The sheet's content is flush to the viewport edge by default, which
            put the Remove buttons and the Attach control right against the
            screen edge where they read as cut off. Padding, and a scroller for
            a long list of people. */}
        <SheetContent className="w-full overflow-y-auto px-4 py-4 sm:max-w-md">
          {focusId !== null ? <CompanyDetailSheet companyId={focusId} /> : null}
        </SheetContent>
      </Sheet>
    </div>
  )
}

function NewCompany() {
  const create = useCreateCompany()
  const canWrite = useCanWrite()
  const [open, setOpen] = useState(false)
  const [name, setName] = useState('')
  const [domain, setDomain] = useState('')
  const [error, setError] = useState<string | null>(null)

  const submit = async () => {
    if (!name.trim()) {
      setError('Give the company a name.')
      return
    }
    try {
      await create.mutateAsync({ name: name.trim(), domain: domain.trim() || undefined })
      toast.success('Company added.')
      setName('')
      setDomain('')
      setError(null)
      setOpen(false)
    } catch (caught) {
      // A domain that already has a record is the answer, not a failure: it
      // names the record so the person can go to it.
      setError(errorMessage(caught) || 'Could not add that company.')
    }
  }

  if (!open) {
    // A viewer reads the list and changes nothing, so the control that starts a
    // new company is not offered to them.
    if (!canWrite) return null
    return (
      <Button type="button" size="sm" onClick={() => setOpen(true)}>
        New company
      </Button>
    )
  }

  return (
    <form
      className="w-full max-w-sm space-y-2 rounded-sm border border-line bg-panel p-3"
      onSubmit={(event) => {
        event.preventDefault()
        submit()
      }}
    >
      <div>
        <Label htmlFor="company-name" className="text-micro text-ink-2">
          Name
        </Label>
        <Input id="company-name" value={name} onChange={(e) => setName(e.target.value)} className="h-8" />
      </div>
      <div>
        <Label htmlFor="company-domain" className="text-micro text-ink-2">
          Domain (optional)
        </Label>
        <Input
          id="company-domain"
          value={domain}
          onChange={(e) => setDomain(e.target.value)}
          placeholder="chennaiprintworks.in"
          className="h-8"
        />
      </div>
      {error ? (
        <p role="alert" className="text-micro text-risk">
          {error}
        </p>
      ) : null}
      <div className="flex justify-end gap-2">
        <Button type="button" variant="ghost" size="sm" onClick={() => setOpen(false)}>
          Cancel
        </Button>
        <Button type="submit" size="sm" disabled={create.isPending}>
          Add company
        </Button>
      </div>
    </form>
  )
}

function CompanyDetailSheet({ companyId }: { companyId: number }) {
  const detail = useCompany(companyId)
  const link = useLinkContact(companyId)
  const unlink = useUnlinkContact(companyId)
  const [contactId, setContactId] = useState('')
  const contacts = useContacts(1, 50, '')
  // The people list is a read; removing somebody from it is a write.
  const canWrite = useCanWrite()

  const company = detail.data

  return (
    <div className="space-y-4">
      <SheetHeader>
        <SheetTitle>{company?.name ?? 'Company'}</SheetTitle>
        <SheetDescription>{company?.domain ?? 'No domain recorded'}</SheetDescription>
      </SheetHeader>

      {detail.isError ? (
        <p className="text-micro text-ink-2">Could not read this company. {errorMessage(detail.error)}</p>
      ) : null}

      <section aria-label="People at this company">
        <h3 className="text-micro font-semibold uppercase tracking-wide text-ink-3">People</h3>
        {company && company.contacts.length === 0 ? (
          <p className="mt-1 text-micro text-ink-3">Nobody at this firm yet.</p>
        ) : null}
        <ul className="mt-1 divide-y divide-line">
          {(company?.contacts ?? []).map((person) => (
            <li key={person.contact_id} className="flex flex-wrap items-baseline gap-x-2 py-2">
              <span className="text-body text-ink">{person.name}</span>
              {person.title ? <span className="text-micro text-ink-3">{person.title}</span> : null}
              {canWrite ? (
                <button
                  type="button"
                  className="ml-auto text-micro text-ink-3 underline hover:text-ink"
                  aria-label={`Remove ${person.name} from this company`}
                  onClick={() => unlink.mutate(person.contact_id)}
                >
                  Remove
                </button>
              ) : null}
            </li>
          ))}
        </ul>
      </section>

      <section aria-label="Attach a person" className="space-y-2">
        <Label htmlFor="attach-contact" className="text-micro text-ink-2">
          Attach a contact
        </Label>
        <div className="flex flex-wrap gap-2">
          <select
            id="attach-contact"
            value={contactId}
            onChange={(event) => setContactId(event.target.value)}
            className="h-8 min-w-0 flex-1 rounded-md border border-input bg-transparent px-2 text-sm"
          >
            <option value="">Choose a contact</option>
            {(contacts.data?.items ?? []).map((contact) => (
              <option key={contact.id} value={contact.id}>
                {contact.name}
              </option>
            ))}
          </select>
          <Button
            type="button"
            size="sm"
            disabled={!contactId || link.isPending}
            onClick={() => {
              link.mutate(Number(contactId), { onSuccess: () => setContactId('') })
            }}
          >
            Attach
          </Button>
        </div>
      </section>
    </div>
  )
}
