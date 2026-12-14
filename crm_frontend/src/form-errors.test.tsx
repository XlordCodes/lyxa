// src/form-errors.test.tsx
/**
 * An error message has to belong to the field it is about.
 *
 * The register form showed its errors as plain paragraphs: visible, and nothing
 * more. A screen reader moving through the form heard the fields, not the
 * sentences explaining what was wrong with them, and nothing marked the field
 * itself invalid. This checks the three pieces that fix that - aria-invalid on
 * the field, aria-describedby pointing at the message, and the message carrying
 * an id and a role so it is announced when it appears.
 */

import { describe, expect, it } from 'vitest';
import { fireEvent, screen, waitFor } from '@testing-library/react';

import Register from '@/pages/Register';
import { renderScreen } from '@/test/render-screen';

describe('the register form', () => {
  it('marks each field invalid and points it at its own message', async () => {
    renderScreen(<Register />, '/register');

    // Submitting the form itself rather than clicking the button: the point of
    // this test is the error wiring, not the click target.
    const form = await screen.findByRole('form').catch(() => document.querySelector('form'));
    fireEvent.submit(form as HTMLFormElement);

    await waitFor(() => {
      expect(screen.getByLabelText('Full Name')).toHaveAttribute('aria-invalid', 'true');
    });

    for (const [label, id] of [
      ['Full Name', 'name-error'],
      ['Email Address', 'email-error'],
      ['Password', 'password-error'],
    ]) {
      const field = screen.getByLabelText(label);
      expect(field).toHaveAttribute('aria-describedby', id);
      const message = document.getElementById(id);
      expect(message, `${id} is missing`).not.toBeNull();
      expect(message?.getAttribute('role')).toBe('alert');
      expect((message?.textContent ?? '').trim().length).toBeGreaterThan(0);
    }
  });
});
