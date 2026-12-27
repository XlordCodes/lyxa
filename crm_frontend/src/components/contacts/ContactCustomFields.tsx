import { useEffect, useState } from 'react'
import { toast } from 'sonner'

import { FieldDefinition, useFieldDefinitions, useSetFieldValues } from '@/hooks/useCustomFields'
import { errorMessage } from '@/lib/pagination'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import {
    Select,
    SelectContent,
    SelectItem,
    SelectTrigger,
    SelectValue,
} from '@/components/ui/select'

/*
  The fields this workspace defined, with this contact's values in them.

  Only defined fields are shown: a value under a key nobody defined is a string
  somebody typed under a name they guessed, and offering it back as a field would
  make that guess look official. A refused value names the field, because the API
  refuses the whole payload and the form has to say which one to fix.
*/
export function ContactCustomFields({
    contactId,
    values,
}: {
    contactId: number
    values?: Record<string, unknown> | null
}) {
    const fields = useFieldDefinitions('contact')
    const save = useSetFieldValues('contact', contactId)
    const [draft, setDraft] = useState<Record<string, string>>({})

    useEffect(() => {
        const next: Record<string, string> = {}
        for (const [key, value] of Object.entries(values ?? {})) {
            next[key] = value === null || value === undefined ? '' : String(value)
        }
        setDraft(next)
    }, [values])

    const rows = (fields.data ?? []) as FieldDefinition[]
    if (fields.isLoading || fields.isError || rows.length === 0) return null

    const onSave = () => {
        const payload: Record<string, unknown> = {}
        for (const field of rows) {
            const raw = draft[field.key]
            if (raw === undefined || raw === '') continue
            payload[field.key] =
                field.field_type === 'number'
                    ? Number(raw)
                    : field.field_type === 'boolean'
                      ? raw === 'true'
                      : raw
        }
        save.mutate(payload, {
            onSuccess: () => toast.success('Saved'),
            onError: (error) => toast.error(errorMessage(error) || 'The values were not saved'),
        })
    }

    return (
        <div className="mt-4 border-t border-line pt-4">
            <p className="mb-2 text-micro font-medium text-ink-3">More fields</p>
            <div className="space-y-3">
                {rows.map((field) => (
                    <div key={field.id}>
                        <Label htmlFor={`cf-${field.key}`} className="text-micro font-medium text-ink-3">
                            {field.label}
                        </Label>
                        {field.field_type === 'select' ? (
                            <Select
                                value={draft[field.key] ?? ''}
                                onValueChange={(value) =>
                                    setDraft((current) => ({ ...current, [field.key]: value }))
                                }
                            >
                                <SelectTrigger
                                    id={`cf-${field.key}`}
                                    className="h-9 border-line-strong text-[13px]"
                                >
                                    <SelectValue placeholder="—" />
                                </SelectTrigger>
                                <SelectContent>
                                    {(field.options ?? []).map((option) => (
                                        <SelectItem key={option} value={option}>
                                            {option}
                                        </SelectItem>
                                    ))}
                                </SelectContent>
                            </Select>
                        ) : (
                            <Input
                                id={`cf-${field.key}`}
                                className="h-9 border-line-strong text-[13px]"
                                type={
                                    field.field_type === 'number'
                                        ? 'number'
                                        : field.field_type === 'date'
                                          ? 'date'
                                          : 'text'
                                }
                                value={draft[field.key] ?? ''}
                                onChange={(event) =>
                                    setDraft((current) => ({
                                        ...current,
                                        [field.key]: event.target.value,
                                    }))
                                }
                            />
                        )}
                    </div>
                ))}
            </div>
            <Button
                size="sm"
                className="mt-3 h-8"
                disabled={save.isPending}
                onClick={onSave}
                aria-label="Save the extra fields"
            >
                Save fields
            </Button>
        </div>
    )
}
