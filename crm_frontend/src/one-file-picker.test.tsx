import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'

/**
 * One file picker.
 *
 * A raw `<input type="file">` cannot be styled: it is a grey rectangle whose
 * size, wording and font are the browser's, and each screen that had one ended
 * up with its own version of it and its own half-sentence about what it takes.
 * Import, the deal panel and the invoice document dialog all had one before this
 * test existed. The rule is one component - components/ui/file-picker.tsx - and
 * this fails the moment a second spelling appears.
 */
function sources(dir: string, found: string[] = []): string[] {
    for (const entry of readdirSync(dir)) {
        const path = join(dir, entry)
        if (statSync(path).isDirectory()) {
            sources(path, found)
        } else if (/\.tsx?$/.test(entry) && !/\.test\.tsx?$/.test(entry)) {
            found.push(path)
        }
    }
    return found
}

describe('file inputs', () => {
    it('are only spelled in the one component that styles them', () => {
        const offenders = sources(__dirname)
            .filter((path) => !path.endsWith(join('ui', 'file-picker.tsx')))
            .filter((path) => /type=["']file["']/.test(readFileSync(path, 'utf8')))
            .map((path) => path.slice(__dirname.length + 1))

        expect(offenders).toEqual([])
    })
})
