/**
 * A sortable column says which way it is sorted, to a screen reader and on
 * screen.
 *
 * The class this guards: a sortable header that carries no sort state at all.
 * Both tables used to render the same two-arrow icon whatever the state and put
 * nothing on the header cell, so a screen reader heard "Name" and stopped. It
 * was reported as a broken glyph - the arrows at 12px read as characters in a
 * screenshot - which is the same defect seen from the other side: the header
 * said nothing legible about sorting.
 *
 * aria-sort is only valid on a column header, so the assertion is on the th, not
 * on the button inside it.
 */
import { describe, expect, it } from 'vitest';
import { fireEvent, screen, waitFor } from '@testing-library/react';

import { Contacts } from '@/pages/Contacts';
import { renderScreen } from '@/test/render-screen';

const sortableHeader = async (label: string) => {
  const button = await screen.findByRole('button', { name: new RegExp(`^${label}`) });
  const th = button.closest('th');
  if (!th) throw new Error(`the ${label} header is not inside a th`);
  return { button, th };
};

describe('sortable column headers', () => {
  it('contacts: Name announces none, ascending, then descending', async () => {
    renderScreen(<Contacts />, '/contacts');
    await screen.findByText('Contacts Directory');

    const { button, th } = await sortableHeader('Name');
    expect(th.getAttribute('aria-sort')).toBe('none');

    fireEvent.click(button);
    await waitFor(() => expect(th.getAttribute('aria-sort')).toBe('ascending'));

    fireEvent.click(button);
    await waitFor(() => expect(th.getAttribute('aria-sort')).toBe('descending'));
  });

  it('contacts: Created announces the sort the table opens with', async () => {
    // The list opens sorted by Created, newest first. The header has to say so
    // rather than say nothing, which is what "none" would have meant.
    renderScreen(<Contacts />, '/contacts');
    await screen.findByText('Contacts Directory');

    const { th } = await sortableHeader('Created');
    expect(['ascending', 'descending']).toContain(th.getAttribute('aria-sort'));
  });

  it('a column that cannot be sorted carries no aria-sort', async () => {
    renderScreen(<Contacts />, '/contacts');
    await screen.findByText('Contacts Directory');

    const email = await screen.findByRole('columnheader', { name: 'Email' });
    expect(email.getAttribute('aria-sort')).toBeNull();
  });
});
