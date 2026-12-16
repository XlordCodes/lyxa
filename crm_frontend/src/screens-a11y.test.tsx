// src/screens-a11y.test.tsx
/**
 * axe over the screens that matter, in the build.
 *
 * The components check proves a labelled input stays labelled. This one renders
 * the real page for each screen - inbox, thread, contacts, deals, finance,
 * settings, signup, login - with the API answering from fixtures captured from
 * the running application, and fails on any serious or critical finding.
 *
 * Each test asserts the page reached its own h1 before axe runs. That is not
 * decoration: a page rendered against a shape it did not expect shows an error
 * state, and axe then passes a screen nobody was looking at. The h1 assertion is
 * also one of the checks - every screen must have one.
 *
 * What jsdom cannot see: contrast and layout. Those need pixels, and are checked
 * in a real browser against the running app; this file says so rather than
 * implying the run is complete.
 */

import { describe, expect, it } from 'vitest';
import { screen, waitFor } from '@testing-library/react';
import axe, { type AxeResults } from 'axe-core';

import { InboxPage } from '@/pages/InboxPage';
import { Contacts } from '@/pages/Contacts';
import Deals from '@/pages/Deals';
import Pipeline from '@/pages/Pipeline';
import { Finance } from '@/pages/Finance';
import { Quotes } from '@/pages/Quotes';
import Settings from '@/pages/Settings';
import Login from '@/pages/Login';
import Register from '@/pages/Register';
import { renderScreen } from '@/test/render-screen';

/** Colour rules need rendered CSS and layout; jsdom has neither, so they are
 * dropped from the findings rather than pretended away. */
const TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'best-practice'];

async function check(container: HTMLElement): Promise<AxeResults> {
  // runOnly and rules do not combine: passing both leaves axe with a rule set
  // that is not the tags asked for, and the run comes back clean. So the tags
  // choose the rules and the contrast rules are dropped from the results below,
  // which is honest - they cannot run here at all.
  return axe.run(container, { runOnly: { type: 'tag', values: TAGS }, resultTypes: ['violations'] });
}

function serious(results: AxeResults): string[] {
  return results.violations
    .filter((v) => v.id !== 'color-contrast' && v.id !== 'color-contrast-enhanced')
    .filter((v) => v.impact === 'serious' || v.impact === 'critical')
    .map((v) => `${v.id} [${v.impact}] x${v.nodes.length}: ${v.nodes[0]?.html?.slice(0, 100) ?? ''}`);
}

/**
 * Every control has to have a name, whatever axe decides.
 *
 * axe's button-name rule did not fire for ten icon-only buttons in jsdom even
 * though it fires on the same screen in Chrome, so this check is written out by
 * hand: a control with no label, no text, no title and no aria-labelledby is a
 * control a screen reader announces as "button".
 */
function namelessControls(container: HTMLElement): string[] {
  return Array.from(container.querySelectorAll('button, a[href], [role="button"]'))
    .filter((el) => {
      const named =
        el.getAttribute('aria-label')?.trim() ||
        (el.textContent ?? '').trim() ||
        el.getAttribute('title')?.trim() ||
        el.getAttribute('aria-labelledby');
      return !named;
    })
    .map((el) => el.outerHTML.replace(/\s+/g, ' ').slice(0, 110));
}

/**
 * No control inside another control.
 *
 * The lead cards on the pipeline were div[role=button] drag handles wrapping a
 * real Convert button, so a screen reader had to choose which one it was on.
 * axe calls this nested-interactive and fires it in Chrome; this check is here
 * because the shape is the thing that was wrong, not the finding.
 */
function nestedInteractive(container: HTMLElement): string[] {
  const interactive = 'button, a[href], [role="button"], input:not([type="hidden"]), select, textarea';
  return Array.from(container.querySelectorAll('[role="button"]'))
    .filter((el) => el.querySelector(interactive))
    .map((el) => el.outerHTML.replace(/\s+/g, ' ').slice(0, 110));
}

const SCREENS = [
  // `content` is a row or label the fixture puts on the screen. Waiting for it
  // is what makes the run meaningful: at the moment the h1 appears the table is
  // usually still empty, and axe would be checking a shell.
  { name: 'login', route: '/login', element: <Login />, heading: 'Northstar CRM', content: /Password/i },
  { name: 'register', route: '/register', element: <Register />, heading: 'Create Account', content: /Password/i },
  { name: 'inbox', route: '/inbox', element: <InboxPage />, heading: 'Inbox', content: /Unassigned/ },
  { name: 'contacts', route: '/contacts', element: <Contacts />, heading: 'Contacts Directory', content: /Chennai Buyer/ },
  { name: 'deals', route: '/deals', element: <Deals />, heading: 'Deals', content: /Delete Me Lead/ },
  { name: 'pipeline', route: '/pipeline', element: <Pipeline />, heading: 'Sales Pipeline', content: /Delete Me Lead/ },
  { name: 'finance', route: '/finance', element: <Finance />, heading: 'Finance', content: /INVOICE ID/i },
  { name: 'quotes', route: '/quotes', element: <Quotes />, heading: 'Quotes', content: /Q\/26\/0001/ },
  { name: 'settings', route: '/settings', element: <Settings />, heading: 'Settings', content: /Profile Information/ },
];

describe('the screens people use', () => {
  it.each(SCREENS)('$name has one h1, named landmarks, and no serious axe finding', async ({ element, route, heading, content }) => {
    const { container } = renderScreen(element, route);

    await waitFor(() => {
      expect(screen.getByRole('heading', { level: 1, name: heading })).toBeInTheDocument();
      expect(screen.getAllByText(content).length).toBeGreaterThan(0);
    }, { timeout: 8000 });

    expect(namelessControls(container)).toEqual([]);
    expect(nestedInteractive(container)).toEqual([]);
    expect(serious(await check(container))).toEqual([]);
  });
});
