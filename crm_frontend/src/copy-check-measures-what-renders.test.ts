/**
 * A string is measured as the screen, not as the source.
 *
 * What this guards: the copy check read the literal in the source, so a line
 * that is short in code and long on a phone passed a 90-character limit. The
 * line under the template dialog's title read
 *
 *     To {to}: templates are the only messages WhatsApp delivers outside the 24-hour reply window.
 *
 * which is 104 characters with a phone number in it, and the check called it
 * fine because the literal is short once the value is taken out. Every string
 * with a value spliced into it was measured as if the value were empty.
 */
import { describe, expect, it } from 'vitest';
import fs from 'node:fs';
import path from 'node:path';

// @ts-expect-error - the check is plain JS and carries no type declarations
import { INTERPOLATION_CHARS, MAX_CHARS, stringsInSource } from '../scripts/copy-check.mjs';

const measure = (source: string) => stringsInSource(source, 'fixture.tsx', 'fixture.tsx');

describe('a string is measured as the screen, not the source', () => {
  it('counts the value spliced into a sentence at its rendered width', () => {
    const found = measure(
      '<p>To {to}: templates are the only messages WhatsApp delivers outside the 24-hour reply window.</p>',
    );
    const line = found.find((item: { text: string }) => item.text.startsWith('To '));
    expect(line).toBeTruthy();
    // The literal alone is 82 characters. With a phone number in it, it is not.
    expect(line.length).toBeGreaterThan(MAX_CHARS);
    expect(line.length - line.text.length).toBe(INTERPOLATION_CHARS - '{…}'.length);
  });

  it('measures a template literal with a value in it', () => {
    const found = measure("toast.success(`Sent again to ${email}, and the old link no longer works.`)");
    expect(found).toHaveLength(1);
    expect(found[0].length).toBe('Sent again to , and the old link no longer works.'.length + INTERPOLATION_CHARS);
  });

  it('does not treat a row of values with no words as a sentence', () => {
    const found = measure('<div>{a} {b} {c}</div>');
    expect(found).toHaveLength(0);
  });

  it('leaves every string in the template dialog inside the limit', () => {
    const file = path.join(process.cwd(), 'src', 'components', 'inbox', 'SendTemplateDialog.tsx');
    const found = stringsInSource(fs.readFileSync(file, 'utf8'), 'SendTemplateDialog.tsx', file);
    expect(found.length).toBeGreaterThan(3);
    for (const item of found) {
      expect(item.length, `${item.file}:${item.line} ${item.text}`).toBeLessThanOrEqual(MAX_CHARS);
    }
  });
});
