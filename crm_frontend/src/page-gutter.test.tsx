// src/page-gutter.test.tsx
/**
 * The class this pins: a page whose content touches the screen edge.
 *
 * At 640px the Settings page had no horizontal gutter at all - the title, the
 * tab row and the cards all started at x=0 - because its top-level `container`
 * carried `py-6` and no `px-*`. Tailwind v4's `container` sets width, not
 * padding, so the padding is the page's job. Every other screen had it, which
 * is exactly why nobody saw this one: it was the exception, and an exception is
 * what a person finds by accident.
 *
 * The rule, mechanically: a `className` that uses the `container` utility also
 * carries a horizontal gutter (px-*, p-*, or a left/right one). A new page that
 * copies Settings' line fails here instead of shipping flush to the edge.
 */

import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

const PAGES = join(process.cwd(), 'src', 'pages');
const GUTTER = /(^|\s)(p|px|pl|pr)-\S+/;

function classNameLiterals(source: string): string[] {
  const found: string[] = [];
  for (const match of source.matchAll(/className=(?:"([^"]*)"|\{`([^`]*)`\})/g)) {
    found.push(match[1] ?? match[2] ?? '');
  }
  return found;
}

describe('every page leaves the screen edge alone', () => {
  it('gives a container a horizontal gutter', () => {
    const offenders: string[] = [];

    for (const file of readdirSync(PAGES).filter((f) => f.endsWith('.tsx'))) {
      const source = readFileSync(join(PAGES, file), 'utf8');
      for (const literal of classNameLiterals(source)) {
        const usesContainer = /(^|\s)container(\s|$)/.test(literal);
        if (usesContainer && !GUTTER.test(literal)) {
          offenders.push(`${file}: ${literal.trim()}`);
        }
      }
    }

    expect(offenders).toEqual([]);
  });
});
