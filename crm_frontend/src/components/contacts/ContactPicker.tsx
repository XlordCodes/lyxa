import { useState } from 'react';
import { useContacts } from '@/hooks/useContacts';
import { Input } from '@/components/ui/input';

export interface PickedContact {
    id: number;
    name: string;
}

interface ContactPickerProps {
    value: PickedContact | null;
    onChange: (contact: PickedContact | null) => void;
    /** Wording under the field. The caller says why the link matters. */
    hint?: string;
    /** What the field says when nothing is linked and nothing is typed. */
    emptyLabel?: string;
    disabled?: boolean;
}

/**
 * Search this workspace's contacts and pick one.
 *
 * The same shape as the invoice form's picker: type, see matches, choose. It
 * never guesses: a lead is linked because someone chose a contact, not because
 * an email or phone happened to match. Optional everywhere it is used, because
 * a lead that was never linked is a normal state, not a missing value.
 */
export function ContactPicker({
    value,
    onChange,
    hint,
    emptyLabel = 'No contact linked',
    disabled = false,
}: ContactPickerProps) {
    const [query, setQuery] = useState('');
    const { data, isLoading } = useContacts(1, 8, query);
    const matches = data?.items ?? [];
    const total = data?.total ?? 0;

    if (value) {
        return (
            <div className="space-y-2">
                <div className="flex items-center justify-between rounded-md border border-line-strong px-3 py-2">
                    <span className="text-[13px] text-ink">{value.name}</span>
                    <button
                        type="button"
                        onClick={() => onChange(null)}
                        disabled={disabled}
                        className="text-[12px] text-ink-3 hover:text-ink disabled:opacity-50"
                    >
                        Change
                    </button>
                </div>
                {hint ? <p className="text-[12px] text-ink-3">{hint}</p> : null}
            </div>
        );
    }

    return (
        <div className="space-y-2">
            <Input
                placeholder="Search contacts by name, email or phone"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                disabled={disabled}
                className="h-9 border-line-strong focus-visible:ring-zinc-900 text-[13px]"
            />
            {!isLoading && total === 0 && query.trim() === '' ? (
                <p className="text-[12px] text-ink-3">
                    This workspace has no contacts yet.{' '}
                    <a href="/contacts" className="underline hover:text-ink">
                        Add one first
                    </a>
                    , then it can be linked here.
                </p>
            ) : matches.length > 0 ? (
                <ul className="max-h-44 overflow-y-auto rounded-md border border-line">
                    {matches.map((c) => (
                        <li key={c.id}>
                            <button
                                type="button"
                                onClick={() => {
                                    onChange({ id: c.id, name: c.name });
                                    setQuery('');
                                }}
                                className="w-full px-3 py-2 text-left text-[13px] text-ink hover:bg-panel-alt"
                            >
                                {c.name}
                                {c.email ? <span className="ml-2 text-ink-3">{c.email}</span> : null}
                            </button>
                        </li>
                    ))}
                </ul>
            ) : query.trim() !== '' && !isLoading ? (
                <p className="text-[12px] text-ink-3">No contact matches "{query}".</p>
            ) : (
                <p className="text-[12px] text-ink-3">{emptyLabel}</p>
            )}
            {hint ? <p className="text-[12px] text-ink-3">{hint}</p> : null}
        </div>
    );
}
