import type { ReactNode } from 'react'

/*
  The line at the top of a page: what this screen is, and what you can do here.

  Below the md breakpoint the actions sit under the title rather than beside it.
  Beside it, they keep their full width and the title is squeezed into a column
  two words wide - "Contacts / Directory" over six lines of description with
  Export CSV and New Contact still at full size next to it. A page header is one
  component so a page cannot get this wrong on its own.
*/
export function PageHeader({
  title,
  description,
  actions,
}: {
  title: string
  description?: string
  actions?: ReactNode
}) {
  return (
    <div className="mb-8 flex flex-col gap-3 md:flex-row md:items-center md:justify-between">
      <div className="min-w-0">
        <h1 className="text-2xl font-semibold text-ink tracking-tight">{title}</h1>
        {description ? <p className="mt-1 text-sm text-ink-3">{description}</p> : null}
      </div>
      {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
    </div>
  )
}
