import { useState } from 'react';
import { toast } from 'sonner';

import {
    FieldDefinition,
    useCreateField,
    useDeleteField,
    useFieldDefinitions,
} from '@/hooks/useCustomFields';
import { errorMessage } from '@/lib/pagination';
import { useCanWrite } from '@/hooks/useCanWrite';
import { ListState } from '@/components/ui/list-state';
import { Button } from '@/components/ui/button';
import { Card, CardContent } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import {
    Select,
    SelectContent,
    SelectItem,
    SelectTrigger,
    SelectValue,
} from '@/components/ui/select';

const TYPES: FieldDefinition['field_type'][] = ['text', 'number', 'date', 'boolean', 'select'];

/**
 * The fields this workspace says its records carry.
 *
 * A field defined here is a key a value can be saved under, checked against the
 * type chosen here. Without it a value is a string under a key somebody guessed,
 * and two spellings of one field are two fields.
 */
export default function CustomFields() {
    const [entity, setEntity] = useState<'contact' | 'company'>('contact');
    const fields = useFieldDefinitions(entity);
    const create = useCreateField();
    const remove = useDeleteField();
    const canWrite = useCanWrite();

    const [label, setLabel] = useState('');
    const [key, setKey] = useState('');
    const [fieldType, setFieldType] = useState<FieldDefinition['field_type']>('text');
    const [choices, setChoices] = useState('');

    const rows = (fields.data ?? []) as FieldDefinition[];
    const status = fields.isLoading
        ? 'loading'
        : fields.isError
          ? 'error'
          : rows.length === 0
            ? 'empty'
            : 'ready';

    const onAdd = () => {
        const options =
            fieldType === 'select'
                ? choices
                      .split(',')
                      .map((choice) => choice.trim())
                      .filter(Boolean)
                : null;
        create.mutate(
            { entity, key, label, field_type: fieldType, options },
            {
                onSuccess: () => {
                    toast.success('Field added');
                    setLabel('');
                    setKey('');
                    setChoices('');
                },
                onError: (error) => toast.error(errorMessage(error) || 'The field was not added'),
            },
        );
    };

    const onRemove = (id: number) => {
        remove.mutate(id, {
            onSuccess: () => toast.success('Field removed, and the values already saved stay'),
            onError: (error) => toast.error(errorMessage(error) || 'The field was not removed'),
        });
    };

    return (
        <div className="px-8 pt-8 animate-in fade-in duration-500">
            <h1 className="mb-2 text-2xl font-bold tracking-tight text-ink">Custom fields</h1>
            <p className="mb-6 text-[13px] font-medium text-ink-3">
                Define the fields your records carry, and what a value in each one has to be
            </p>

            <div className="mb-6 flex items-center gap-1 rounded-md border border-line bg-panel p-0.5 w-fit">
                {(['contact', 'company'] as const).map((kind) => (
                    <button
                        key={kind}
                        type="button"
                        aria-pressed={entity === kind}
                        onClick={() => setEntity(kind)}
                        className={`tap-24 rounded-sm px-3 py-1 text-micro font-medium capitalize transition-colors ${
                            entity === kind ? 'bg-sunken text-ink' : 'text-ink-3 hover:text-ink'
                        }`}
                    >
                        {kind}s
                    </button>
                ))}
            </div>

            {canWrite ? (
            <Card className="mb-6 border-line bg-panel py-0 shadow-e1">
                <CardContent className="grid gap-3 p-4 sm:grid-cols-5 sm:items-end">
                    <div className="sm:col-span-2">
                        <Label htmlFor="field-label" className="text-micro text-ink-3">
                            Label
                        </Label>
                        <Input
                            id="field-label"
                            className="h-9 border-line-strong text-[13px]"
                            value={label}
                            onChange={(event) => setLabel(event.target.value)}
                            placeholder="Budget"
                        />
                    </div>
                    <div>
                        <Label htmlFor="field-key" className="text-micro text-ink-3">
                            Key
                        </Label>
                        <Input
                            id="field-key"
                            className="h-9 border-line-strong text-[13px]"
                            value={key}
                            onChange={(event) => setKey(event.target.value)}
                            placeholder="budget"
                        />
                    </div>
                    <div>
                        <Label className="text-micro text-ink-3">Type</Label>
                        <Select
                            value={fieldType}
                            onValueChange={(value) =>
                                setFieldType(value as FieldDefinition['field_type'])
                            }
                        >
                            <SelectTrigger className="h-9 border-line-strong text-[13px]">
                                <SelectValue />
                            </SelectTrigger>
                            <SelectContent>
                                {TYPES.map((type) => (
                                    <SelectItem key={type} value={type}>
                                        {type}
                                    </SelectItem>
                                ))}
                            </SelectContent>
                        </Select>
                    </div>
                    <Button
                        className="h-9"
                        disabled={create.isPending || !label.trim() || !key.trim()}
                        onClick={onAdd}
                        aria-label="Add the field"
                    >
                        Add field
                    </Button>
                    {fieldType === 'select' && (
                        <div className="sm:col-span-5">
                            <Label htmlFor="field-choices" className="text-micro text-ink-3">
                                Choices, separated by commas
                            </Label>
                            <Input
                                id="field-choices"
                                className="h-9 border-line-strong text-[13px]"
                                value={choices}
                                onChange={(event) => setChoices(event.target.value)}
                                placeholder="gold, silver"
                            />
                        </div>
                    )}
                </CardContent>
            </Card>
            ) : null}

            {status !== 'ready' ? (
                <ListState
                    status={status}
                    noun="fields"
                    error={fields.error}
                    onRetry={() => fields.refetch()}
                    retrying={fields.isFetching}
                    emptyTitle="No fields defined"
                    emptyBody={
                        canWrite
                            ? 'Add one and it becomes a key a value can be saved under.'
                            : 'An admin or member can add one.'
                    }
                />
            ) : (
                <ul className="flex flex-col gap-2">
                    {rows.map((field) => (
                        <li key={field.id}>
                            <Card className="border-line bg-panel py-0 shadow-e1">
                                <CardContent className="flex items-center justify-between p-3">
                                    <div>
                                        <p className="text-body font-medium text-ink">
                                            {field.label}
                                            {field.required ? ' (required)' : ''}
                                        </p>
                                        <p className="mt-0.5 text-micro text-ink-3">
                                            {field.key} · {field.field_type}
                                            {field.options?.length
                                                ? ` · ${field.options.join(', ')}`
                                                : ''}
                                        </p>
                                    </div>
                                    {canWrite ? (
                                        <Button
                                            size="sm"
                                            variant="ghost"
                                            className="h-7"
                                            disabled={remove.isPending}
                                            onClick={() => onRemove(field.id)}
                                            aria-label={`Remove the ${field.label} field`}
                                        >
                                            Remove
                                        </Button>
                                    ) : null}
                                </CardContent>
                            </Card>
                        </li>
                    ))}
                </ul>
            )}
        </div>
    );
}
