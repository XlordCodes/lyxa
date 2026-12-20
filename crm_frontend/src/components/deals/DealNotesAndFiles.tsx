import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { Paperclip, Trash2 } from 'lucide-react';

import api from '@/lib/api';
import { errorMessage } from '@/lib/pagination';
import { formatDate } from '@/lib/dates';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';

type DealNote = {
    id: number;
    body: string;
    occurred_at: string;
    created_at?: string | null;
};

type DealFile = {
    file_id: number;
    filename: string;
    mime_type: string;
    byte_size: number;
    created_at: string;
};

function sizeLabel(bytes: number): string {
    if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
    if (bytes >= 1024) return `${Math.round(bytes / 1024)} KB`;
    return `${bytes} B`;
}

/**
 * What was said about this deal, and what came with it.
 *
 * Two panels, one dialog, because a rep looking at a deal wants both: the note
 * they wrote after the call, and the quote PDF the call was about. A note is
 * written on the deal and on the customer behind it (the server does that, not
 * this screen), and a file is uploaded once through /files and then linked - so
 * the type check and the size cap live in one place rather than here.
 */
export function DealNotesAndFiles({ dealId }: { dealId: number }) {
    const queryClient = useQueryClient();
    const [draft, setDraft] = useState('');
    const [saving, setSaving] = useState(false);
    const [uploading, setUploading] = useState(false);
    const fileInput = useRef<HTMLInputElement | null>(null);

    // Memoised because they are dependencies of the callbacks below: a fresh
    // array on every render would rebuild them on every render too.
    const notesKey = useMemo(() => ['deal-notes', dealId], [dealId]);
    const filesKey = useMemo(() => ['deal-files', dealId], [dealId]);

    const notes = useQuery({
        queryKey: notesKey,
        queryFn: async () => {
            const { data } = await api.get<DealNote[]>(`/deals/${dealId}/notes`);
            return data;
        },
    });

    const files = useQuery({
        queryKey: filesKey,
        queryFn: async () => {
            const { data } = await api.get<DealFile[]>(`/deals/${dealId}/attachments`);
            return data;
        },
    });

    const addNote = useCallback(async () => {
        const body = draft.trim();
        if (!body) return;
        setSaving(true);
        try {
            await api.post(`/deals/${dealId}/notes`, { body });
            setDraft('');
            await queryClient.invalidateQueries({ queryKey: notesKey });
        } catch (error) {
            toast.error(errorMessage(error) || 'The note was not saved.');
        } finally {
            setSaving(false);
        }
    }, [draft, dealId, notesKey, queryClient]);

    const upload = useCallback(
        async (file: File) => {
            setUploading(true);
            try {
                // Upload first, then link: POST /files is the one place a file
                // enters this product, and it is where the type is decided from
                // the bytes rather than from the name.
                const form = new FormData();
                form.append('file', file);
                const { data: stored } = await api.post<{ id: number }>('/files', form, {
                    headers: { 'Content-Type': 'multipart/form-data' },
                });
                await api.post(`/deals/${dealId}/attachments`, { file_id: stored.id });
                await queryClient.invalidateQueries({ queryKey: filesKey });
            } catch (error) {
                toast.error(errorMessage(error) || 'That file was not attached.');
            } finally {
                setUploading(false);
                if (fileInput.current) fileInput.current.value = '';
            }
        },
        [dealId, filesKey, queryClient]
    );

    const detach = useCallback(
        async (fileId: number) => {
            try {
                await api.delete(`/deals/${dealId}/attachments/${fileId}`);
                await queryClient.invalidateQueries({ queryKey: filesKey });
            } catch (error) {
                toast.error(errorMessage(error) || 'That file was not removed.');
            }
        },
        [dealId, filesKey, queryClient]
    );

    const download = useCallback(
        async (file: DealFile) => {
            try {
                const response = await api.get(
                    `/deals/${dealId}/attachments/${file.file_id}`,
                    { responseType: 'blob' }
                );
                const url = URL.createObjectURL(response.data as Blob);
                const link = document.createElement('a');
                link.href = url;
                link.download = file.filename;
                link.click();
                URL.revokeObjectURL(url);
            } catch (error) {
                toast.error(errorMessage(error) || 'That file could not be downloaded.');
            }
        },
        [dealId]
    );

    // The dialog is opened per deal; a stale note list from another deal would be
    // the sort of thing that makes a person distrust the whole screen.
    useEffect(() => {
        setDraft('');
    }, [dealId]);

    return (
        <div className="space-y-6">
            <section aria-label="Notes about this deal">
                <h3 className="text-micro font-medium uppercase tracking-wide text-ink-3">Notes</h3>
                <div className="mt-2 flex gap-2">
                    <Input
                        aria-label="Add a note about this deal"
                        className="h-9"
                        placeholder="Called him, he wants it after Diwali"
                        value={draft}
                        onChange={(event) => setDraft(event.target.value)}
                        onKeyDown={(event) => {
                            if (event.key === 'Enter' && !event.shiftKey) {
                                event.preventDefault();
                                void addNote();
                            }
                        }}
                    />
                    <Button
                        type="button"
                        className="h-9"
                        onClick={() => void addNote()}
                        disabled={saving || draft.trim().length === 0}
                    >
                        {saving ? 'Saving…' : 'Add note'}
                    </Button>
                </div>
                {notes.isLoading ? (
                    <p className="mt-2 text-micro text-ink-3">Loading notes…</p>
                ) : notes.isError ? (
                    <p className="mt-2 text-micro text-ink-3">
                        The notes could not be read. {errorMessage(notes.error)}
                    </p>
                ) : notes.data && notes.data.length > 0 ? (
                    <ul className="mt-3 space-y-2">
                        {notes.data.map((note) => (
                            <li key={note.id} className="rounded-sm border border-line bg-canvas px-3 py-2">
                                <p className="text-small text-ink whitespace-pre-wrap">{note.body}</p>
                                <p className="mt-1 text-micro text-ink-4">{formatDate(note.occurred_at)}</p>
                            </li>
                        ))}
                    </ul>
                ) : (
                    <p className="mt-2 text-micro text-ink-3">Nothing written about this deal yet.</p>
                )}
            </section>

            <section aria-label="Files on this deal">
                <h3 className="text-micro font-medium uppercase tracking-wide text-ink-3">Files</h3>
                <div className="mt-2 flex items-center gap-2">
                    <input
                        ref={fileInput}
                        type="file"
                        aria-label="Choose a file to attach"
                        className="text-micro text-ink-3"
                        onChange={(event) => {
                            const file = event.target.files?.[0];
                            if (file) void upload(file);
                        }}
                    />
                    {uploading ? <span className="text-micro text-ink-3">Attaching…</span> : null}
                </div>
                <p className="mt-1 text-micro text-ink-4">
                    PDF, PNG or JPEG, up to the store's size limit. The type is read from the file itself.
                </p>
                {files.isLoading ? (
                    <p className="mt-2 text-micro text-ink-3">Loading files…</p>
                ) : files.isError ? (
                    <p className="mt-2 text-micro text-ink-3">
                        The files could not be read. {errorMessage(files.error)}
                    </p>
                ) : files.data && files.data.length > 0 ? (
                    <ul className="mt-3 space-y-1">
                        {files.data.map((file) => (
                            <li key={file.file_id} className="flex items-center gap-2 text-small">
                                <Paperclip className="size-3.5 shrink-0 text-ink-3" strokeWidth={1.5} />
                                <button
                                    type="button"
                                    className="truncate text-left text-ink underline-offset-2 hover:underline"
                                    onClick={() => void download(file)}
                                >
                                    {file.filename}
                                </button>
                                <span className="shrink-0 text-micro text-ink-4">
                                    {sizeLabel(file.byte_size)} · {formatDate(file.created_at)}
                                </span>
                                <button
                                    type="button"
                                    aria-label={`Remove ${file.filename} from this deal`}
                                    onClick={() => void detach(file.file_id)}
                                    className="ml-auto rounded-sm p-1 text-ink-3 hover:bg-sunken hover:text-ink"
                                >
                                    <Trash2 className="size-3.5" strokeWidth={1.5} />
                                </button>
                            </li>
                        ))}
                    </ul>
                ) : (
                    <p className="mt-2 text-micro text-ink-3">No files on this deal yet.</p>
                )}
            </section>
        </div>
    );
}
