import { Link } from 'react-router-dom'

import { useContactCompanies } from '@/hooks/useCompanies'

/**
 * Which firm this person is at, on the record where you look them up.
 *
 * The company page answers "who is at this firm"; this answers the question
 * asked more often, "who does this person work for". One line, linked to the
 * firm, and nothing to configure: a person with no company says so rather than
 * leaving the reader to guess whether it was checked.
 */
export function ContactCompanies({ contactId }: { contactId: number }) {
  const companies = useContactCompanies(contactId)

  if (companies.isLoading) {
    return <p className="mt-1 text-micro text-ink-3">Reading company…</p>
  }
  if (companies.isError) {
    return (
      <p className="mt-1 text-micro text-ink-2">
        Could not read the company.{' '}
        <button type="button" className="underline" onClick={() => companies.refetch()}>
          Try again
        </button>
      </p>
    )
  }

  const rows = companies.data ?? []
  if (rows.length === 0) {
    return (
      <p className="mt-1 text-micro text-ink-3" data-testid="contact-company">
        No company recorded. Add one on the Companies page and attach this person there.
      </p>
    )
  }

  return (
    <p className="mt-1 text-body text-ink" data-testid="contact-company">
      {rows.map((company, index) => (
        <span key={company.id}>
          {index > 0 ? ', ' : ''}
          <Link to={`/companies?company=${company.id}`} className="underline underline-offset-2 hover:text-ink">
            {company.name}
          </Link>
        </span>
      ))}
    </p>
  )
}
