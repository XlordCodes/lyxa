// src/saved-views-hook.test.tsx
/**
 * The saved-views hook, called for real.
 *
 * The component test mocks this hook entirely, so nothing proved that a view is
 * saved with the filters the screen is showing, that a refusal reaches the
 * person, or that a 401 does not - the session gate owns that one, and two
 * toasts for one expired session is noise on a screen that is about to redirect.
 *
 * The class: a hook whose request shape and error path exist only in a mock.
 */
import { describe, expect, it, vi } from 'vitest';
import { fireEvent, screen, waitFor } from '@testing-library/react';

import api from '@/lib/api';
import { useSavedViews } from '@/hooks/useSavedViews';
import { renderScreen } from '@/test/render-screen';

const toastError = vi.fn();
const toastSuccess = vi.fn();
vi.mock('sonner', () => ({
    toast: {
        error: (...args: unknown[]) => toastError(...args),
        success: (...args: unknown[]) => toastSuccess(...args),
    },
}));

function Probe() {
    const views = useSavedViews('leads');
    return (
        <div>
            <span>{views.views.data?.length ?? 0} views</span>
            <button onClick={() => views.create.mutate({ name: 'Hot', filters: { stage: 'new' } })}>
                save
            </button>
        </div>
    );
}

describe('the saved-views hook', () => {
    it('saves the view with the entity and the filters the screen is showing', async () => {
        const post = vi
            .spyOn(api, 'post')
            .mockResolvedValue({ data: { id: 1, name: 'Hot', entity: 'leads', filters: {} } } as never);
        renderScreen(<Probe />, '/leads', [['/saved-views?entity=leads', []]]);

        fireEvent.click(await screen.findByRole('button', { name: 'save' }));

        await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
        const [url, body] = post.mock.calls[0] as [string, Record<string, unknown>];
        expect(url).toBe('/saved-views');
        expect(body).toEqual({ entity: 'leads', name: 'Hot', filters: { stage: 'new' } });
        await waitFor(() => expect(toastSuccess).toHaveBeenCalledWith('Saved as Hot'));
    });

    it('shows a refusal, and stays quiet when the session is the problem', async () => {
        const post = vi.spyOn(api, 'post').mockRejectedValue({
            response: { status: 422, data: { detail: 'A view needs a name' } },
        } as never);
        renderScreen(<Probe />, '/leads', [['/saved-views?entity=leads', []]]);

        fireEvent.click(await screen.findByRole('button', { name: 'save' }));
        await waitFor(() => expect(toastError).toHaveBeenCalled());

        toastError.mockClear();
        post.mockRejectedValue({ response: { status: 401, data: { detail: 'Not authenticated' } } } as never);
        fireEvent.click(screen.getByRole('button', { name: 'save' }));
        await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
        // The gate that redirects owns an expired session; a toast on top of it
        // is a second answer to the same question.
        expect(toastError).not.toHaveBeenCalled();
    });
});
