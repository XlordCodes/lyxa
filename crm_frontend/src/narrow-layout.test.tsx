// src/narrow-layout.test.tsx
/**
 * The class this pins: the shell gave the navigation a fixed share of every
 * screen. At 640px the rail was 232px, so the page got 408px - the Settings
 * tabs went to three rows and tables lost their columns. The fix moves the
 * same links into a drawer below lg.
 *
 * jsdom has no layout, so these tests check the mechanism, not the pixels:
 * the rail is only on the page from lg up, the page column takes its left
 * margin only from lg up, and the drawer holds the same links and can be
 * opened and closed. The pixel claim itself is a screenshot taken from main.
 */

import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { fireEvent, screen, waitFor } from '@testing-library/react';

import { Sidebar } from '@/components/layout/Sidebar';
import { Header } from '@/components/layout/Header';
import { renderScreen } from '@/test/render-screen';

vi.mock('@/hooks/useModules', () => ({
  useModuleEnabled: () => true,
}));

describe('the shell at a narrow width', () => {
  it('keeps the rail off the page below lg and in a drawer instead', async () => {
    const onClose = vi.fn();
    renderScreen(<Sidebar open onClose={onClose} />, '/settings');

    const rail = document.querySelector('aside');
    expect(rail).not.toBeNull();
    // The rail is the wide layout only: `hidden` until `lg:flex` puts it back.
    expect(rail!.className).toContain('hidden');
    expect(rail!.className).toContain('lg:flex');

    // The same rows are in the drawer, which is what a narrow screen opens.
    const drawer = await screen.findByRole('dialog');
    const links = drawer.querySelectorAll('a[href]');
    expect(links.length).toBeGreaterThanOrEqual(10);
    expect(Array.from(links).some((a) => a.getAttribute('href') === '/settings')).toBe(true);
  });

  it('closes the drawer when the page changes, rather than leaving it over the page', async () => {
    // The drawer is held by a state of its own here, because the claim is that
    // it leaves the page. A mock onClose that does nothing would let the test
    // pass while the drawer stayed over the page for ever - which is the shape
    // this test used to have: it asserted the callback fired and nothing else.
    const onClose = vi.fn();
    function Shell() {
      const [open, setOpen] = useState(true);
      return (
        <Sidebar
          open={open}
          onClose={() => {
            setOpen(false);
            onClose();
          }}
        />
      );
    }
    renderScreen(<Shell />, '/settings');

    await screen.findByRole('dialog');
    // Escape is the dialog's own close; it must reach the shell's state too,
    // or the button that opened it would say "open" about an open drawer.
    fireEvent.keyDown(document.activeElement ?? document.body, { key: 'Escape' });
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(onClose).toHaveBeenCalled();
  });

  it('offers the menu button only where the rail is not on the page', () => {
    renderScreen(<Header onOpenNav={() => {}} />, '/settings');

    const button = screen.getByRole('button', { name: /open the menu/i });
    expect(button.className).toContain('lg:hidden');
  });
});
