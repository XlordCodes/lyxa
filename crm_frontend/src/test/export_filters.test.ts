import { readFileSync } from 'node:fs'
import { join } from 'node:path'

import { describe, expect, it } from 'vitest'

import {
  contactExportFilters,
  invoiceExportFilters,
  leadExportFilters,
} from '../lib/exportFilters'

/*
  The export holds the rows the screen is showing, filters included.

  A required prop proves a screen passed something, not that it passed the right
  thing: Contacts passed nothing while its table showed one search result and the
  file held the whole directory. These check what the mapping produces, and then
  that each screen actually uses it rather than writing an object of its own.
*/

describe('the filters a screen hands its export', () => {
  it('contacts exports the search it is showing, trimmed', () => {
    expect(contactExportFilters('Vikram')).toEqual({ q: 'Vikram' })
    expect(contactExportFilters('  Vikram  ')).toEqual({ q: 'Vikram' })
    // An empty box is the whole directory, not a search for nothing.
    expect(contactExportFilters('')).toEqual({ q: undefined })
    expect(contactExportFilters('   ')).toEqual({ q: undefined })
  })

  it('leads export the status and date the pipeline is filtering on', () => {
    expect(leadExportFilters('new', '2026-12-01')).toEqual({
      statuses: 'new',
      created_after: '2026-12-01',
    })
    // "All" is not a status: it means no status filter at all.
    expect(leadExportFilters('all', undefined)).toEqual({
      statuses: undefined,
      created_after: undefined,
    })
  })

  it('invoices have no filters of their own', () => {
    expect(invoiceExportFilters()).toEqual({})
  })
})

describe('every screen uses the mapping for its own kind', () => {
  const screens: [string, string][] = [
    ['Contacts.tsx', 'contactExportFilters('],
    ['Pipeline.tsx', 'leadExportFilters('],
    ['Finance.tsx', 'invoiceExportFilters('],
  ]

  for (const [file, call] of screens) {
    it(`${file} passes the filters its list is using`, () => {
      const source = readFileSync(join(__dirname, '..', 'pages', file), 'utf8')
      const button = /<ExportButton[\s\S]*?\/>/.exec(source)?.[0] ?? ''
      expect(button, `${file} renders no ExportButton`).not.toBe('')
      expect(button, `${file} builds its own filter object`).toContain(`filters={${call}`)
    })
  }
})
