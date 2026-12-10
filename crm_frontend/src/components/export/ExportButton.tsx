import { useState } from 'react';
import { Download, Loader2 } from 'lucide-react';
import { toast } from 'sonner';
import api from '@/lib/api';
import { Button } from '@/components/ui/button';

/*
  One export affordance for every list screen.

  The file is built by the API, not here, so it holds the same rows the screen
  is showing: the same filters go up, the same tenant scope applies, and a large
  workspace does not have to be assembled in the browser.
*/
type ExportButtonProps = {
    path: string;
    params?: Record<string, string | undefined>;
    label?: string;
    className?: string;
};

export function ExportButton({ path, params, label = 'Export CSV', className }: ExportButtonProps) {
    const [busy, setBusy] = useState(false);

    const run = async () => {
        setBusy(true);
        try {
            const response = await api.get(path, {
                params,
                responseType: 'blob',
                // An export is allowed to take longer than a page load.
                timeout: 60000,
            });
            const disposition = String(response.headers['content-disposition'] ?? '');
            const name = /filename="?([^";]+)"?/.exec(disposition)?.[1] ?? 'export.csv';

            const url = URL.createObjectURL(response.data as Blob);
            const anchor = document.createElement('a');
            anchor.href = url;
            anchor.download = name;
            document.body.appendChild(anchor);
            anchor.click();
            anchor.remove();
            URL.revokeObjectURL(url);

            if (response.headers['x-export-truncated'] === '1') {
                toast.error(`That export is larger than 50,000 rows. ${name} holds the first 50,000.`);
            } else {
                toast.success(`${name} downloaded`);
            }
        } catch {
            // The whole point of an export is that the file is the record, so a
            // failure has to say that nothing was saved rather than go quiet.
            toast.error('Export failed. Nothing was downloaded.');
        } finally {
            setBusy(false);
        }
    };

    return (
        <Button
            variant="secondary"
            size="sm"
            onClick={run}
            disabled={busy}
            className={className}
            aria-label={label}
        >
            {busy ? <Loader2 className="w-4 h-4 mr-2 animate-spin" /> : <Download className="w-4 h-4 mr-2" />}
            {busy ? 'Exporting…' : label}
        </Button>
    );
}
