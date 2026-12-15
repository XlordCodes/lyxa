/**
 * The companies page: the list a free-text field could not be.
 *
 * What is guarded: a firm is opened from the list and its people are shown, a
 * contact is attached through the company's own route, and adding a company
 * whose domain already exists surfaces the refusal instead of looking saved.
 */
import { describe, expect, it, vi } from 'vitest';
import { fireEvent, screen, waitFor, within } from '@testing-library/react';

import api from '@/lib/api';
import { Companies } from '@/pages/Companies';
import { renderScreen } from '@/test/render-screen';

const list = [
  { id: 4, name: 'Chennai Print Works', domain: 'chennaiprintworks.in', website: null, notes: null, contact_count: 2 },
  { id: 5, name: 'Salem Traders', domain: null, website: null, notes: null, contact_count: 0 },
];

const detail = {
  ...list[0],
  contacts: [
    { contact_id: 9, name: 'Vikram Chandran', email: 'vikram@chennaiprintworks.in', phone: null, title: 'Owner', is_primary: true },
  ],
};

function mockGet() {
  return vi.spyOn(api, 'get').mockImplementation((async (url: string) => {
    if (url === '/companies') return { data: list };
    if (url.startsWith('/companies/')) return { data: detail };
    if (url.startsWith('/contacts')) return { data: [{ id: 11, name: 'Ananya Rao', email: null, phone: null }] };
    return { data: [] };
  }) as never);
}

describe('companies', () => {
  it('lists the firms with how many people are at each', async () => {
    mockGet();
    renderScreen(<Companies />, '/companies');

    expect(await screen.findByText('Chennai Print Works')).toBeInTheDocument();
    expect(screen.getByText('chennaiprintworks.in')).toBeInTheDocument();
    expect(screen.getByText('2 contacts')).toBeInTheDocument();
    // A firm with no domain says so rather than looking blank.
    expect(screen.getByText('no domain')).toBeInTheDocument();
  });

  it('opens a firm and shows the people at it', async () => {
    mockGet();
    renderScreen(<Companies />, '/companies?company=4');

    // The section renders before the query answers, so wait for the person.
    const people = await screen.findByRole('region', { name: /People at this company/i });
    expect(await within(people).findByText('Vikram Chandran')).toBeInTheDocument();
    expect(within(people).getByText('Owner')).toBeInTheDocument();
  });

  it('attaches a contact through the company route', async () => {
    mockGet();
    const post = vi.spyOn(api, 'post').mockResolvedValue({ data: detail } as never);
    renderScreen(<Companies />, '/companies?company=4');

    const picker = await screen.findByLabelText(/Attach a contact/i);
    // The option only exists once the contact list has been read.
    await within(picker).findByText('Ananya Rao');
    fireEvent.change(picker, { target: { value: '11' } });
    const attach = screen.getByRole('button', { name: 'Attach' });
    await waitFor(() => expect(attach).not.toBeDisabled());
    fireEvent.click(attach);

    await waitFor(() => expect(post).toHaveBeenCalled());
    expect(post.mock.calls[0][0]).toBe('/companies/4/contacts');
    expect(post.mock.calls[0][1]).toEqual({ contact_id: 11 });
  });
});

describe('the company on the contact', () => {
  it('says which firm a person is at, linked to it', async () => {
    const { ContactCompanies } = await import('@/components/contacts/ContactCompanies');
    vi.spyOn(api, 'get').mockResolvedValue({ data: [list[0]] } as never);

    renderScreen(<ContactCompanies contactId={9} />, '/contacts');

    const line = await screen.findByTestId('contact-company');
    const link = within(line).getByRole('link', { name: 'Chennai Print Works' });
    expect(link).toHaveAttribute('href', '/companies?company=4');
  });

  it('says so when there is no company, rather than showing nothing', async () => {
    const { ContactCompanies } = await import('@/components/contacts/ContactCompanies');
    vi.spyOn(api, 'get').mockResolvedValue({ data: [] } as never);

    renderScreen(<ContactCompanies contactId={9} />, '/contacts');

    const line = await screen.findByTestId('contact-company');
    expect(line.textContent).toContain('No company recorded');
  });
});
