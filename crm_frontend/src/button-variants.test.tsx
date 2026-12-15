/**
 * A button's label has to be visible at every size it ships in.
 *
 * `text-label` and `text-ink-inverse` both start with text-, so the class merger
 * treated them as one group and dropped the colour when a size was set. The
 * result was a primary button at size sm that rendered ink-on-ink: a black
 * rectangle with no words in it, which is what the consent panel shipped.
 */
import { describe, expect, it } from 'vitest';
import { render } from '@testing-library/react';

import { Button } from '@/components/ui/button';

const COLOURED = ['default', 'destructive', 'link'] as const;

describe('button label colour', () => {
  it.each(COLOURED)('%s keeps a label colour at the small sizes', (variant) => {
    for (const size of ['sm', 'xs'] as const) {
      const { getByRole, unmount } = render(
        <Button variant={variant} size={size}>
          Save
        </Button>,
      );
      expect(getByRole('button').className).toMatch(/\[color:var\(--color-/);
      unmount();
    }
  });
});
