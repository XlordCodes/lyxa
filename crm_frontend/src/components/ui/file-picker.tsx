import { useRef } from 'react'
import { Paperclip } from 'lucide-react'

import { Button } from '@/components/ui/button'

/**
 * One file picker.
 *
 * The browser's own control cannot be styled, so every screen that wanted one
 * ended up with a different grey rectangle and a different sentence about what
 * it accepts. This is the single version: a button a person presses, the file
 * they chose named beside it, and the real limit written underneath. The input
 * itself is hidden, not removed - it still holds the value, it is still what
 * the browser opens, and its `aria-label` is what a screen reader announces.
 *
 * The value is cleared after every choice so picking the same file twice in a
 * row still counts as a choice.
 */
export function FilePicker({
    id,
    accept,
    onFile,
    label = 'Choose a file',
    chosen,
    hint,
    disabled,
    'aria-label': ariaLabel,
}: {
    id?: string
    accept?: string
    onFile: (file: File | null) => void
    label?: string
    chosen?: string | null
    hint?: string
    disabled?: boolean
    'aria-label'?: string
}) {
    const input = useRef<HTMLInputElement>(null)

    return (
        <div className="space-y-1.5">
            <input
                ref={input}
                id={id}
                type="file"
                accept={accept}
                disabled={disabled}
                aria-label={ariaLabel ?? label}
                className="sr-only"
                onChange={(event) => {
                    const file = event.target.files?.[0] ?? null
                    onFile(file)
                    event.target.value = ''
                }}
            />
            <div className="flex flex-wrap items-center gap-2">
                <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    disabled={disabled}
                    onClick={() => input.current?.click()}
                >
                    <Paperclip className="h-3.5 w-3.5" /> {label}
                </Button>
                <span className="text-micro text-ink-3">
                    {chosen ? <span className="text-ink-2">{chosen}</span> : 'No file chosen'}
                </span>
            </div>
            {hint ? <p className="text-micro text-ink-3">{hint}</p> : null}
        </div>
    )
}
