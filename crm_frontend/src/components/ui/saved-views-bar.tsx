import { useState } from 'react'
import { Bookmark, Trash2 } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { useSavedViews, type SavedViewEntity } from '@/hooks/useSavedViews'

/**
 * The saved views on one list screen.
 *
 * It shows the filters the screen is applying right now, lets somebody keep
 * them under a name, and puts them back when they pick it. A view is a smart
 * list: picking it re-runs the filters against the records as they are now, so
 * "Hot leads" means the hot leads today, not the ones that were hot when it was
 * saved.
 *
 * Nothing here narrows a list on its own. The filters go to the screen, and the
 * screen asks the server, exactly as it does when somebody types in the search
 * box.
 */
export function SavedViewsBar({
    entity,
    filters,
    onApply,
}: {
    entity: SavedViewEntity
    /** The filters the screen is applying now. Empty means the whole list. */
    filters: Record<string, unknown>
    onApply: (filters: Record<string, unknown>) => void
}) {
    const { views, create, update, remove } = useSavedViews(entity)
    const [selected, setSelected] = useState<string>('')
    const [naming, setNaming] = useState(false)
    const [name, setName] = useState('')

    const rows = views.data ?? []
    const current = rows.find((row) => String(row.id) === selected) ?? null
    const nothingToSave = Object.keys(filters).length === 0

    return (
        <div className="flex flex-wrap items-end gap-2">
            <div className="space-y-1.5">
                <label className="text-[11px] text-ink-3" htmlFor={`saved-views-${entity}`}>
                    Saved view
                </label>
                <Select
                    value={selected}
                    onValueChange={(value) => {
                        setSelected(value)
                        const view = rows.find((row) => String(row.id) === value)
                        if (view) onApply(view.filters as Record<string, unknown>)
                    }}
                >
                    <SelectTrigger id={`saved-views-${entity}`} className="h-8 w-56 text-[12px]">
                        <SelectValue placeholder={rows.length ? 'Pick a view' : 'No views saved yet'} />
                    </SelectTrigger>
                    <SelectContent>
                        {rows.map((row) => (
                            <SelectItem key={row.id} value={String(row.id)}>
                                {row.name}
                            </SelectItem>
                        ))}
                    </SelectContent>
                </Select>
            </div>

            {naming ? (
                <div className="flex items-end gap-2">
                    <div className="space-y-1.5">
                        <label className="text-[11px] text-ink-3" htmlFor={`saved-view-name-${entity}`}>
                            Name this view
                        </label>
                        <Input
                            id={`saved-view-name-${entity}`}
                            autoFocus
                            value={name}
                            maxLength={80}
                            placeholder="Hot leads"
                            className="h-8 w-48 text-[12px]"
                            onChange={(event) => setName(event.target.value)}
                            onKeyDown={(event) => {
                                if (event.key === 'Enter' && name.trim() && !create.isPending) {
                                    create.mutate({ name: name.trim(), filters })
                                    setNaming(false)
                                    setName('')
                                }
                            }}
                        />
                    </div>
                    <Button
                        type="button"
                        size="sm"
                        disabled={!name.trim() || create.isPending}
                        onClick={() => {
                            create.mutate({ name: name.trim(), filters })
                            setNaming(false)
                            setName('')
                        }}
                    >
                        {create.isPending ? 'Saving…' : 'Save'}
                    </Button>
                    <Button type="button" size="sm" variant="ghost" onClick={() => setNaming(false)}>
                        Cancel
                    </Button>
                </div>
            ) : (
                <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    onClick={() => setNaming(true)}
                    title={
                        nothingToSave
                            ? 'Narrow the list first: a view of everything is the screen you already have.'
                            : 'Keep these filters under a name'
                    }
                >
                    <Bookmark className="h-3.5 w-3.5" /> Save this view
                </Button>
            )}

            {current ? (
                <>
                    <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        disabled={update.isPending}
                        onClick={() => update.mutate({ id: current.id, filters })}
                    >
                        Update {current.name}
                    </Button>
                    <Button
                        type="button"
                        size="sm"
                        variant="ghost"
                        aria-label={`Delete the view ${current.name}`}
                        disabled={remove.isPending}
                        onClick={() => {
                            remove.mutate(current.id)
                            setSelected('')
                        }}
                    >
                        <Trash2 className="h-3.5 w-3.5" />
                    </Button>
                </>
            ) : null}
        </div>
    )
}
