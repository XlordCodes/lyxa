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
 * There is one reader, lib/pagination.ts errorMessage().
 *
 * THIS TEST IS THE CHEAP FIRST NET, NOT THE GUARD. It reads files as text, so it
 * sees one spelling (`.message`) and misses the shapes a careful developer
 * writes next - `err["message"]`, `(err as any).message`, `String(e)`, `${err}`
 * in a template, or the same access behind a differently named variable. It also
 * cannot see a file that does not parse, because reading text does not need a
 * parser: the break that failed this branch's own build would pass here.
 *
 * The guard is the typed lint rule in eslint-rules/no-transport-words.js, run by
 * `npm run lint` and by the gate's frontend slice. This test stays because it
 * fails in a tenth of the time and names the file and line, which is the right
 * first thing to read at 2am.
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

  it('cannot be switched off for a whole file', () => {
    // The hole this closes: a file-level `/* eslint-disable local/no-transport-words */`
    // at the top of a module turns BOTH guards off for every line in it - the
    // lint rule by the comment, and the grep test because it only knows the
    // spelling `err.message`. A per-line disable with a reason is a decision
    // somebody made and a reviewer can see; a file-level one is the rule being
    // deleted quietly.
    const offenders: string[] = []
    for (const file of sourceFiles(SRC)) {
      const rel = relative(SRC, file).split('\\').join('/')
      readFileSync(file, 'utf8')
        .split('\n')
        .forEach((line, index) => {
          if (!/eslint-disable[^-]/.test(line) && !/eslint-disable$/.test(line.trim())) return
          if (!line.includes('local/no-transport-words')) return
          offenders.push(`${rel}:${index + 1}: ${line.trim()}`)
        })
    }
    expect(
      offenders,
      'A file-level disable turns the rule off for every line in the file. Use eslint-disable-next-line with a reason on the line that needs it.',
    ).toEqual([])
  })
})
