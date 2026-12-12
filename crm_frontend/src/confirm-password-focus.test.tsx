// src/confirm-password-focus.test.tsx
/**
 * Where the keyboard goes when the password prompt opens and closes.
 *
 * The prompt is opened from a pending promise rather than from a DialogTrigger,
 * so it has no trigger of its own to hand focus back to. Before this test the
 * dialog opened with focus on Cancel - the first focusable element - so a
 * keyboard user who asked to delete something had to tab to the field before
 * typing, and after closing it landed on the page body and had to start from
 * the top of the page.
 *
 * Both are checked here, in the same place the accessibility check runs, so a
 * change to the dialog has to keep them true.
 */

import { describe, expect, it } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import { ConfirmPasswordDialog } from '@/components/auth/ConfirmPasswordDialog';
import { answerPasswordPrompt, askForPassword } from '@/lib/confirm-password';

describe('the password prompt', () => {
  it('puts the cursor in the field, and gives focus back when it closes', async () => {
    const user = userEvent.setup();
    render(
      <div>
        <button type="button" onClick={() => void askForPassword('This deletes the deal')}>
          Delete deal 4
        </button>
        <ConfirmPasswordDialog />
      </div>,
    );

    const trigger = screen.getByRole('button', { name: 'Delete deal 4' });
    trigger.focus();
    await user.click(trigger);

    const field = await screen.findByLabelText('Your password');
    await waitFor(() => expect(document.activeElement).toBe(field));

    await user.keyboard('{Escape}');

    await waitFor(() => expect(screen.queryByLabelText('Your password')).toBeNull());
    await waitFor(() => expect(document.activeElement).toBe(trigger));

    // Clean up the pending promise so a later test does not inherit it.
    answerPasswordPrompt(null);
  });

  it('says what is about to happen, in the caller\'s words', async () => {
    const user = userEvent.setup();
    render(
      <div>
        <button type="button" onClick={() => void askForPassword('This deletes the deal')}>
          Delete deal 5
        </button>
        <ConfirmPasswordDialog />
      </div>,
    );

    await user.click(screen.getByRole('button', { name: 'Delete deal 5' }));

    expect(await screen.findByText(/This deletes the deal/)).toBeInTheDocument();

    answerPasswordPrompt(null);
  });
});
