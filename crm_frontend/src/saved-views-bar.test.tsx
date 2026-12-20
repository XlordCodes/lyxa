import { beforeAll, describe, expect, it, vi, beforeEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'

import { SavedViewsBar } from '@/components/ui/saved-views-bar'

/**
 * The bar is a control, not a query.
 *
 * Two things have to stay true or a saved view becomes a promise the screen
 * does not keep: picking one hands the screen the filters that were stored, and
 * saving one sends the filters the screen is applying right now - not a guess
 * and not the whole list.
 */
// jsdom has no pointer capture, and the select's trigger asks for it before it
// opens. Without these three stubs the list never renders.
beforeAll(() => {
    Element.prototype.hasPointerCapture = () => false
    Element.prototype.releasePointerCapture = () => {}
    Element.prototype.scrollIntoView = () => {}
})

const create = vi.fn()
const update = vi.fn()
const remove = vi.fn()
let views: { id: number; entity: string; name: string; filters: Record<string, unknown> }[] = []

vi.mock('@/hooks/useSavedViews', () => ({
    useSavedViews: () => ({
        views: { data: views, isPending: false, isError: false, error: null },
        create: { mutate: create, isPending: false },
        update: { mutate: update, isPending: false },
        remove: { mutate: remove, isPending: false },
    }),
}))

describe('saved views bar', () => {
    beforeEach(() => {
        create.mockReset()
        update.mockReset()
        remove.mockReset()
        views = [
            { id: 7, entity: 'leads', name: 'New leads', filters: { statuses: ['new'], q: 'textile' } },
        ]
    })

    it('hands the screen the filters a view stored', async () => {
        const onApply = vi.fn()
        render(<SavedViewsBar entity="leads" filters={{ q: '' }} onApply={onApply} />)

        await userEvent.click(screen.getByRole('combobox', { name: /saved view/i }))
        await userEvent.click(await screen.findByText('New leads'))

        await waitFor(() => expect(onApply).toHaveBeenCalledWith({ statuses: ['new'], q: 'textile' }))
    })

    it('saves the filters the screen is applying now', async () => {
        const filters = { q: 'anita', statuses: ['new'] }
        render(<SavedViewsBar entity="leads" filters={filters} onApply={vi.fn()} />)

        await userEvent.click(screen.getByRole('button', { name: /save this view/i }))
        await userEvent.type(screen.getByLabelText(/name this view/i), 'Anita, new')
        await userEvent.click(screen.getByRole('button', { name: /^save$/i }))

        await waitFor(() =>
            expect(create).toHaveBeenCalledWith({ name: 'Anita, new', filters }),
        )
    })

    it('does not send a name it does not have', async () => {
        render(<SavedViewsBar entity="leads" filters={{ q: 'anita' }} onApply={vi.fn()} />)

        await userEvent.click(screen.getByRole('button', { name: /save this view/i }))
        expect(screen.getByRole('button', { name: /^save$/i })).toBeDisabled()
    })
})
