// src/pages/Audit.tsx
/**
 * The workspace's own audit trail.
 *
 * The checklist question this screen answers: as an owner, find yesterday's
 * permission change without asking anyone. That means the change has to be in
 * the trail (the role route writes it), the owner has to be able to read it
 * (the route is tenant-scoped, and only an admin or manager sees this page), and
 * the row has to say enough to be evidence on its own: what changed, from what,
 * to what, by whom, and when in the reader's own clock.
 *
 * Deliberately not a live feed. The trail is a record of what already happened,
 * so it loads on open and when the filters change, and it does not poll.
 */

import { useEffect, useState } from 'react';
import { ShieldCheck } from 'lucide-react';
import { useAuditLogs } from '@/hooks/useAuditLogs';
import type { AuditValue } from '@/types/audit';
import { ListState } from '@/components/ui/list-state';
import { Button } from '@/components/ui/button';
import { formatDateTime } from '@/lib/dates';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { AuditLogOut } from '@/types/audit';
import { ScrollableTable } from '@/components/ui/scrollable-table'

/** How many rows one step of the window adds. */
const PAGE = 50;

/**
 * One line a person can read without opening anything.
 *
 * A change is stored as {"field": {"old": x, "new": y}} so it can be diffed;
 * this turns that shape into "role: member → viewer" and leaves anything else
 * as a short JSON rendering rather than dropping it.
 */
function describeChange(changes: AuditLogOut['changes']): string {
  if (!changes || Object.keys(changes).length === 0) return '';
  const parts: string[] = [];
  for (const [field, value] of Object.entries(changes)) {
    const pair = value as { old?: AuditValue; new?: AuditValue } | null;
    if (pair && typeof pair === 'object' && ('old' in pair || 'new' in pair)) {
      const before = pair.old === null || pair.old === undefined ? 'nothing' : String(pair.old);
      const after = pair.new === null || pair.new === undefined ? 'nothing' : String(pair.new);
      parts.push(`${field}: ${before} → ${after}`);
    } else {
      // A plain column value rather than a pair: it is a scalar, so print it as
      // one rather than serialising the whole change object.
      parts.push(`${field}: ${value === null ? 'nothing' : String(value)}`);
    }
  }
  return parts.join(' · ');
}

function actionWord(action: string): string {
  const words: Record<string, string> = {
    create: 'created',
    update: 'changed',
    delete: 'deleted',
    promote: 'promoted',
    convert: 'converted',
  };
  return words[action] ?? action;
}

export function Audit() {
  const [entity, setEntity] = useState<string>('all');
  const [limit, setLimit] = useState(PAGE);
  const query = useAuditLogs({ entity: entity === 'all' ? undefined : entity, limit });
  const rows = query.data ?? [];

  // The endpoint filters by entity server-side and answers with no list of the
  // entities it holds, so the choices are the ones this trail has actually
  // shown. A workspace that has only ever changed contacts sees only Contact.
  const [knownEntities, setKnownEntities] = useState<string[]>([]);
  useEffect(() => {
    if (entity !== 'all' || !query.data) return;
    const seen = new Set(query.data.map((row) => row.entity));
    setKnownEntities((current) => {
      const next = new Set([...current, ...seen]);
      return next.size === current.length ? current : [...next].sort();
    });
  }, [query.data, entity]);

  const status = query.isLoading
    ? 'loading'
    : query.isError
      ? 'error'
      : rows.length === 0
        ? 'empty'
        : 'ready';

  return (
    <div className="mx-auto w-full max-w-7xl p-8">
      <div className="mb-8 flex flex-col gap-3 md:flex-row md:items-end md:justify-between">
        <div>
          <h1 className="mb-2 text-2xl font-bold tracking-tight text-ink">Audit trail</h1>
          <p className="text-[13px] font-medium tracking-tight text-ink-3">
            Every change in this workspace, what it was, who made it and when. Nobody outside this
            workspace can read it.
          </p>
        </div>
        <div className="w-52">
          <Select
            value={entity}
            onValueChange={(next) => {
              setEntity(next);
              setLimit(PAGE);
            }}
          >
            <SelectTrigger aria-label="Show one kind of record">
              <SelectValue placeholder="Everything" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">Everything</SelectItem>
              {knownEntities.map((name) => (
                <SelectItem key={name} value={name}>
                  {name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      </div>

      <ListState
        status={status}
        rows={6}
        noun="changes"
        emptyTitle="Nothing has changed yet"
        emptyBody="Creating a contact, moving a deal or changing somebody's role lands here."
        error={query.error}
        onRetry={() => query.refetch()}
        retrying={query.isFetching}
      >
        <ScrollableTable label="Audit trail, scrollable" className="rounded-md border border-line">
          <table className="w-full border-collapse text-left">
            <thead>
              <tr className="border-b border-line bg-panel-alt">
                <th scope="col" className="px-3 py-2 text-micro font-medium text-ink-3">
                  When
                </th>
                <th scope="col" className="px-3 py-2 text-micro font-medium text-ink-3">
                  Who
                </th>
                <th scope="col" className="px-3 py-2 text-micro font-medium text-ink-3">
                  What
                </th>
                <th scope="col" className="px-3 py-2 text-micro font-medium text-ink-3">
                  Change
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.id} className="border-b border-line last:border-b-0">
                  <td className="whitespace-nowrap px-3 py-2.5 text-label text-ink-2">
                    {formatDateTime(row.created_at)}
                  </td>
                  <td className="px-3 py-2.5 text-label text-ink-2">
                    {row.actor?.email ?? (
                      <span className="text-ink-4">Northstar, on its own</span>
                    )}
                  </td>
                  <td className="px-3 py-2.5 text-label text-ink">
                    <span className="font-medium">{row.entity}</span>
                    {row.entity_id !== null ? (
                      <span className="text-ink-4"> #{row.entity_id}</span>
                    ) : null}
                    <span className="text-ink-3"> {actionWord(row.action)}</span>
                  </td>
                  <td className="px-3 py-2.5 text-label text-ink-3">
                    {describeChange(row.changes) || <span className="text-ink-4">no fields recorded</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </ScrollableTable>

        <div className="mt-3 flex items-center justify-between">
          <p className="text-micro text-ink-3">
            The most recent {rows.length} {rows.length === 1 ? 'change' : 'changes'}
            {entity !== 'all' ? ` on ${entity}` : ''}.
          </p>
          {rows.length >= limit ? (
            <Button
              variant="outline"
              className="h-8 text-[13px]"
              onClick={() => setLimit((current) => Math.min(current + PAGE, 1000))}
              disabled={query.isFetching}
            >
              Show {PAGE} more
            </Button>
          ) : null}
        </div>
      </ListState>

      <p className="mt-6 flex items-center gap-1.5 text-micro text-ink-4">
        <ShieldCheck className="size-3.5" strokeWidth={1.5} />
        Rows are append-only. Nothing on this screen can be edited or removed.
      </p>
    </div>
  );
}
