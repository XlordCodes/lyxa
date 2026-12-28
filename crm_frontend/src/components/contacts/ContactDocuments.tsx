import { useCallback, useMemo, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { Download, Trash2 } from 'lucide-react';

import api from '@/lib/api';
import { errorMessage } from '@/lib/pagination';
import { Button } from '@/components/ui/button';
import { FilePicker } from '@/components/ui/file-picker';

type ContactFile = {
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

/*
  The documents filed against this customer.

  Uploading goes through /files, which decides the type from the bytes and caps
  the size, and then the id is filed against the contact - the same two steps the
  deal screen takes, so a file enters this product in one place only. Unfiling
  removes the link and leaves the stored file, because another record may carry it.
*/
export function ContactDocuments({ contactId }: { contactId: number }) {
    const queryClient = useQueryClient();
    const [uploading, setUploading] = useState(false);
    const filesKey = useMemo(() => ['contact-files', contactId], [contactId]);

    const files = useQuery({
        queryKey: filesKey,
        queryFn: async () => {
            const { data } = await api.get<ContactFile[]>(`/contacts/${contactId}/attachments`);
            return data;
        },
    });

    const upload = useCallback(
        async (file: File) => {
            setUploading(true);
            try {
                const form = new FormData();
                form.append('file', file);
                const { data: stored } = await api.post<{ id: number }>('/files', form, {
                    headers: { 'Content-Type': 'multipart/form-data' },
                });
                await api.post(`/contacts/${contactId}/attachments`, { file_id: stored.id });
                await queryClient.invalidateQueries({ queryKey: filesKey });
            } catch (error) {
                toast.error(errorMessage(error) || 'That file was not attached.');
            } finally {
                setUploading(false);
            }
        },
        [contactId, filesKey, queryClient]
    );

    const detach = useCallback(
        async (fileId: number) => {
            try {
                await api.delete(`/contacts/${contactId}/attachments/${fileId}`);
                await queryClient.invalidateQueries({ queryKey: filesKey });
            } catch (error) {
                toast.error(errorMessage(error) || 'That file was not removed.');
            }
        },
        [contactId, filesKey, queryClient]
    );

    const download = useCallback(async (file: ContactFile) => {
        try {
            // The bytes come from the stored file, not from the contact: one
            // document filed against two records is still one document.
            const response = await api.get(`/files/${file.file_id}`, { responseType: 'blob' });
            const url = URL.createObjectURL(response.data as Blob);
            const link = document.createElement('a');
            link.href = url;
            link.download = file.filename;
            link.click();
            URL.revokeObjectURL(url);
        } catch (error) {
            toast.error(errorMessage(error) || 'That file could not be downloaded.');
        }
    }, []);

    const rows = files.data ?? [];

    return (
        <div className="mt-4 border-t border-line pt-4">
            <div className="mb-2 flex items-center justify-between">
                <p className="text-micro font-medium text-ink-3">Documents</p>
                <FilePicker
                    onFile={(file) => {
                        if (file) void upload(file);
                    }}
                    label={uploading ? 'Uploading' : 'Add a document'}
                    disabled={uploading}
                />
            </div>
            {files.isLoading ? (
                <p className="text-micro text-ink-3">Loading documents</p>
            ) : rows.length === 0 ? (
                <p className="text-micro text-ink-3">No documents filed against this customer yet</p>
            ) : (
                <ul className="space-y-1">
                    {rows.map((file) => (
                        <li key={file.file_id} className="flex items-center justify-between gap-2">
                            <div className="min-w-0">
                                <p className="truncate text-body text-ink">{file.filename}</p>
                                <p className="text-micro text-ink-3">{sizeLabel(file.byte_size)}</p>
                            </div>
                            <div className="flex items-center gap-1">
                                <Button
                                    size="sm"
                                    variant="ghost"
                                    className="h-7 px-2"
                                    onClick={() => download(file)}
                                    aria-label={`Download ${file.filename}`}
                                >
                                    <Download className="size-3.5" />
                                </Button>
                                <Button
                                    size="sm"
                                    variant="ghost"
                                    className="h-7 px-2"
                                    onClick={() => detach(file.file_id)}
                                    aria-label={`Remove ${file.filename}`}
                                >
                                    <Trash2 className="size-3.5" />
                                </Button>
                            </div>
                        </li>
                    ))}
                </ul>
            )}
        </div>
    );
}
