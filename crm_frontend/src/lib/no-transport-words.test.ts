import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'
import { describe, expect, it } from 'vitest'

/**
 * The class: a surface that shows the transport's words instead of the
 * server's.
 *
 * axios's Error.message for a refused request is "Request failed with status
 * code 400". That is not a sentence about the person's work, it names nothing
 * they can fix, and it hides the sentence the server wrote for them under
 * response.data.error.message (or the older {detail}). It reached people in
 * eight places at once - the invoice send dialog, contacts, invoices, products,
 * leads, WhatsApp templates, modules, bulk import - because each module grew its
 * own reader that looked at `detail` and fell back to `error.message`.
 *
 * There is one reader, lib/pagination.ts errorMessage(). This test fails the
 * build if a module goes back to reading the transport's own words, so the
 * class cannot come back one module at a time.
 */

//: The reader itself, and the render-error boundary, whose errors are React's
//: own and not a request that a server answered. Both are reasons, not
//: exceptions to the rule.
const ALLOWED = new Set([
  'lib/pagination.ts',
  'components/ui/error-boundary.tsx',
])

const SRC = join(__dirname, '..')

function sourceFiles(dir: string): string[] {
  const found: string[] = []
  for (const entry of readdirSync(dir)) {
    const path = join(dir, entry)
    if (statSync(path).isDirectory()) {
      if (entry === 'node_modules') continue
      found.push(...sourceFiles(path))
      continue
    }
    if (!/\.(ts|tsx)$/.test(entry)) continue
    if (/\.test\.(ts|tsx)$/.test(entry)) continue
    found.push(path)
  }
  return found
}

describe('the words a person reads when a request fails', () => {
  it('come from the server, never from the transport', () => {
    const offenders: string[] = []
    for (const file of sourceFiles(SRC)) {
      const rel = relative(SRC, file).split('\\').join('/')
      if (ALLOWED.has(rel)) continue
      const lines = readFileSync(file, 'utf8').split('\n')
      lines.forEach((line, index) => {
        // A react-hook-form field error is a validation message the form wrote,
        // not a request that failed.
        if (/\berrors?\.\w+\.message\b/.test(line)) return
        if (/^\s*(\/\/|\*|\/\*)/.test(line)) return
        if (/\b(error|err|e|ex)\.message\b/.test(line)) {
          offenders.push(`${rel}:${index + 1}: ${line.trim()}`)
        }
      })
    }
    expect(
      offenders,
      `These read the transport's own words. Use errorMessage() from '@/lib/pagination', which knows the app's error envelope, the field list a 422 carries, and the difference between a timeout and a refusal.`,
    ).toEqual([])
  })
})
