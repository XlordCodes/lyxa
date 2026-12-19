import { useState } from 'react';
import { Download, Loader2 } from 'lucide-react';
import { toast } from 'sonner';
import api from '@/lib/api';
import { errorMessage } from '@/lib/pagination';
import { Button } from '@/components/ui/button';

/*
  One export affordance for every list screen.

  The file is built by the API, not here, so it holds the same rows the screen
  is showing: the same filters go up, the same workspace scope applies, and a
  large workspace does not have to be assembled in the browser.

  A big export takes longer than a request should: the API builds it in the
  background and the button asks how it is getting on. The wait is shown as a
  wait, because a download that silently takes thirty seconds looks broken.
*/
export type ExportKind = 'contacts' | 'leads' | 'deals' | 'invoices';

type ExportButtonProps = {
    kind: ExportKind;
    /*
      Required, not optional: the file holds the rows the screen is showing, so
      every screen has to say which filters those are. A contacts list exported
      with the search left out downloaded the whole directory while the table
      showed one row, and an export that quietly holds more than the screen is
      how somebody sends a customer list they did not mean to send. A screen
      with no filters passes {} and says so.
    */
    filters: Record<string, string | number | undefined | null>;
    label?: string;
    className?: string;
};

type Job = {
    id: number;
    status: 'queued' | 'running' | 'ready' | 'failed';
    row_count?: number | null;
    truncated?: boolean;
    error?: string | null;
};

const POLL_MS = 1500;
// Long enough for a fifty-thousand row file on a busy workspace, short enough
// that nobody watches a spinner for ever.
const GIVE_UP_MS = 90_000;

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

export function ExportButton({ kind, filters, label = 'Export CSV', className }: ExportButtonProps) {
    const [busy, setBusy] = useState(false);
    const [waiting, setWaiting] = useState(false);

    const save = async (job: Job) => {
        const response = await api.get(`/exports/jobs/${job.id}/download`, {
            responseType: 'blob',
            timeout: 60000,
        });
        const disposition = (response.headers['content-disposition'] as string | undefined) ?? '';
        const name = /filename="?([^";]+)"?/.exec(disposition)?.[1] ?? `${kind}.csv`;

        const url = URL.createObjectURL(response.data as Blob);
        const anchor = document.createElement('a');
        anchor.href = url;
        anchor.download = name;
        document.body.appendChild(anchor);
        anchor.click();
        anchor.remove();
        URL.revokeObjectURL(url);

        const cut = response.headers['x-export-truncated'] === '1' || job.truncated;
        if (cut) {
            toast.error(`That export is larger than 50,000 rows. ${name} holds the first 50,000.`);
        } else {
            toast.success(`${name} downloaded`);
        }
    };

    const run = async () => {
        setBusy(true);
        setWaiting(false);
        try {
            const clean = Object.fromEntries(
                Object.entries(filters ?? {}).filter(([, value]) => value !== undefined && value !== null && value !== '')
            );
            const started = await api.post('/exports/jobs', { kind, filters: clean });
            let job: Job = started.data;
            setWaiting(true);

            const deadline = Date.now() + GIVE_UP_MS;
            while (job.status === 'queued' || job.status === 'running') {
                if (Date.now() > deadline) {
                    // The file is not lost: it is built on the server and kept
                    // for a day, so the honest thing is to say so.
                    toast.error(
                        'This export is taking longer than usual. It is still being built and will be ready when you try again in a minute.'
                    );
                    return;
                }
                await sleep(POLL_MS);
                const polled = await api.get(`/exports/jobs/${job.id}`);
                job = polled.data;
            }

            if (job.status === 'failed') {
                toast.error(job.error || 'The export could not be built. Try again.');
                return;
            }

            await save(job);
        } catch (error) {
            // The whole point of an export is that the file is the record, so a
            // failure has to say that nothing was saved rather than go quiet.
            toast.error(errorMessage(error) || 'Export failed. Nothing was downloaded.');
        } finally {
            setBusy(false);
            setWaiting(false);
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
            {busy ? <Loader2 className="w-4 h-4 animate-spin" /> : <Download className="w-4 h-4" />}
            {busy ? (waiting ? 'Preparing…' : 'Starting…') : label}
        </Button>
    );
}
