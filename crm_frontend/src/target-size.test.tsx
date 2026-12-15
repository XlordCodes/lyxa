// src/target-size.test.tsx
/**
 * Nothing a person has to hit is smaller than 24 by 24 CSS pixels.
 *
 * That is WCAG 2.2 AA, 2.5.8, so it is conformance rather than taste. jsdom has
 * no layout, so this cannot measure a box: what it can do is require that every
 * interactive control carries something that guarantees the height - the tap-24
 * utility (min-height 24, text centred) or an explicit Tailwind height of 24 or
 * more. The pixel measurement happens in a real browser and is reported
 * separately; this is the part that keeps a new chip or link from slipping
 * under the line after the fix.
 */

import { describe, expect, it } from 'vitest';
import { screen, waitFor } from '@testing-library/react';

import { InboxPage } from '@/pages/InboxPage';
import { Contacts } from '@/pages/Contacts';
import Deals from '@/pages/Deals';
import Pipeline from '@/pages/Pipeline';
import { Finance } from '@/pages/Finance';
import Settings from '@/pages/Settings';
import Login from '@/pages/Login';
import Register from '@/pages/Register';
import { renderScreen } from '@/test/render-screen';

/** Height classes that are already 24px or more (h-6 = 24px in Tailwind). */
const TALL_ENOUGH = /\b(?:tap-24|h-(?:6|7|8|9|10|11|12|14|16|20|24|full)|min-h-(?:6|7|8|9|10|11|12)|size-(?:6|7|8|9|10))\b|h-\[calc\(100%/;

const SCREENS = [
  { name: 'login', route: '/login', element: <Login />, heading: 'Northstar CRM', content: /Password/i },
  { name: 'register', route: '/register', element: <Register />, heading: 'Create Account', content: /Password/i },
  { name: 'inbox', route: '/inbox', element: <InboxPage />, heading: 'Inbox', content: /Active threads/ },
  { name: 'contacts', route: '/contacts', element: <Contacts />, heading: 'Contacts Directory', content: /Chennai Buyer/ },
  { name: 'deals', route: '/deals', element: <Deals />, heading: 'Deals', content: /Delete Me Lead/ },
  // The pipeline is here because it was the screen the gate never rendered,
  // and its Convert button was 19px tall in the built app while this file
  // passed. A gate that skips a screen is not a gate.
  { name: 'pipeline', route: '/pipeline', element: <Pipeline />, heading: 'Sales Pipeline', content: /Delete Me Lead/ },
  { name: 'finance', route: '/finance', element: <Finance />, heading: 'Finance', content: /INVOICE ID/i },
  { name: 'settings', route: '/settings', element: <Settings />, heading: 'Settings', content: /Profile Information/ },
];

function undersized(container: HTMLElement): string[] {
  const controls = Array.from(
    // Native controls and tabs. A div with role=button is a deal card here:
    // its size comes from its content, so a height class tells you nothing.
    container.querySelectorAll('button, a[href], select, textarea, input:not([type="hidden"]), [role="tab"]'),
  );
  return controls
    .filter((el) => {
      if (el.getAttribute('aria-hidden') === 'true') return false;
      // A control that is visually hidden until focused (the skip link) is not
      // something a pointer has to hit.
      if (el.className.includes('sr-only')) return false;
      return !TALL_ENOUGH.test(el.className);
    })
    .map((el) => {
      const label = (el.getAttribute('aria-label') || el.textContent || el.getAttribute('type') || el.tagName)
        .replace(/\s+/g, ' ')
        .trim()
        .slice(0, 50);
      return `${el.tagName.toLowerCase()} "${label}" class="${el.className.slice(0, 80)}"`;
    });
}

describe('pointer targets', () => {
  it.each(SCREENS)('$name has no control under 24px', async ({ element, route, heading, content }) => {
    const { container } = renderScreen(element, route);
    await waitFor(() => {
      expect(screen.getByRole('heading', { level: 1, name: heading })).toBeInTheDocument();
      expect(screen.getAllByText(content).length).toBeGreaterThan(0);
    }, { timeout: 8000 });

    expect(undersized(container)).toEqual([]);
  });
});
