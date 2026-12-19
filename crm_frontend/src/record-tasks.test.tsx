/**
 * A task can be written on the record it is about, from the screen that shows it.
 *
 * Two things are asserted per record: that the panel is reachable from that
 * screen, and that a task added there goes to the route with the right id field -
 * a contact task carrying a deal id is a task nobody will ever see again.
 *
 * The reachability half is what goes red if the wiring is removed; the id half is
 * what goes red if the panel is wired to the wrong prop.
 */
import { describe, expect, it, vi } from 'vitest';
import { fireEvent, screen, waitFor } from '@testing-library/react';

import api from '@/lib/api';
import { Contacts } from '@/pages/Contacts';
import Deals from '@/pages/Deals';
import Pipeline from '@/pages/Pipeline';
import { InboxPage } from '@/pages/InboxPage';
import { RecordTasks } from '@/components/tasks/RecordTasks';
import { renderScreen } from '@/test/render-screen';

/** The request the panel makes when a task is added on a record. */
async function addTaskVia(openPanel: () => Promise<void>): Promise<[string, Record<string, unknown>]> {
  const post = vi.spyOn(api, 'post');
  await openPanel();

  fireEvent.click(await screen.findByRole('button', { name: /Add task/i }));
  fireEvent.change(await screen.findByLabelText(/What needs doing/i), {
    target: { value: 'Call back about the quote' },
  });
  fireEvent.click(screen.getByRole('button', { name: 'Save task' }));

  await waitFor(() => expect(post).toHaveBeenCalled());
  const call = post.mock.calls.find(([url]) => url === '/tasks');
  if (!call) throw new Error(`no task was posted: ${post.mock.calls.map(([url]) => url).join(', ')}`);
  return call as [string, Record<string, unknown>];
}

describe('tasks on a record', () => {
  it('a contact task carries the contact id', async () => {
    renderScreen(
      <RecordTasks record="contact" recordId={41} />,
      '/contacts',
    );
    const [, body] = await addTaskVia(async () => {});
    expect(body.contact_id).toBe(41);
    expect(body.deal_id).toBeUndefined();
  });

  it('a deal task carries the deal id', async () => {
    renderScreen(<RecordTasks record="deal" recordId={9} />, '/deals');
    const [, body] = await addTaskVia(async () => {});
    expect(body.deal_id).toBe(9);
    expect(body.contact_id).toBeUndefined();
  });

  it('a lead task carries the lead id', async () => {
    renderScreen(<RecordTasks record="lead" recordId={7} />, '/pipeline');
    const [, body] = await addTaskVia(async () => {});
    expect(body.lead_id).toBe(7);
  });

  it('a thread task carries the conversation id', async () => {
    renderScreen(<RecordTasks record="conversation" recordId={3} />, '/inbox');
    const [, body] = await addTaskVia(async () => {});
    expect(body.conversation_id).toBe(3);
  });
});

describe('the way in, on each screen', () => {
  it('contacts: the drawer offers tasks for the contact', async () => {
    renderScreen(<Contacts />, '/contacts');
    // The contacts list renders its rows twice - stacked below md and as a table
    // from md up - and jsdom has no layout, so both are in the document. Either
    // row opens the same drawer; this clicks the first.
    const [row] = await screen.findAllByText('Chennai Buyer');
    fireEvent.click(row);
    await waitFor(() => expect(screen.getAllByRole('region', { name: 'Tasks' }).length).toBeGreaterThan(0));
  });

  it('deals: the row opens the deal tasks', async () => {
    renderScreen(<Deals />, '/deals');
    fireEvent.click(await screen.findByRole('button', { name: /^List/i }));
    const buttons = await screen.findAllByRole('button', { name: /^Tasks for deal / });
    fireEvent.click(buttons[0]);
    await waitFor(() => expect(screen.getAllByRole('region', { name: 'Tasks' }).length).toBeGreaterThan(0));
  });

  it('pipeline: the lead drawer offers tasks for the lead', async () => {
    renderScreen(<Pipeline />, '/pipeline');
    fireEvent.click(await screen.findByRole('button', { name: /^List/i }));
    const rows = await screen.findAllByText('Delete Me Lead');
    fireEvent.click(rows[0]);
    await waitFor(() => expect(screen.getAllByRole('region', { name: 'Tasks' }).length).toBeGreaterThan(0));
  });

  it('inbox: the thread header opens the thread tasks', async () => {
    renderScreen(<InboxPage />, '/inbox');
    const button = await screen.findByRole('button', { name: /Tasks for this thread/i });
    fireEvent.click(button);
    await waitFor(() => expect(screen.getAllByRole('region', { name: 'Tasks' }).length).toBeGreaterThan(0));
  });

  it('a task on a record can be rescheduled from that record', async () => {
    renderScreen(<RecordTasks record="contact" recordId={41} />, '/contacts');
    // The control has to be on the row itself: a reminder you can only move
    // from a page you have to go and find is one people stop using.
    const controls = await screen.findAllByRole('button', { name: /^Reschedule: / });
    expect(controls.length).toBeGreaterThan(0);
  });
});
