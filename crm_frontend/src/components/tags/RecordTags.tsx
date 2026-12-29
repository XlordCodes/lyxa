import { useCallback, useMemo, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { X } from 'lucide-react';

import api from '@/lib/api';
import { errorMessage } from '@/lib/pagination';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';

type Tag = { id: number; name: string };
type TagCount = Tag & { count: number };

/*
  The labels on one contact or one deal.

  A segment is a rule the server evaluates; this is a decision somebody made about
  one record - "the people I met at the trade fair" is not a rule anything can
  evaluate. The chips are the labels this record carries, the box adds one, and
  the suggestions are the labels the workspace already uses so the second person
  to tag something picks the word the first one picked.

  One component for both records because the routes are the same shape: an entity
  and an id, and nothing about a label depends on which of the two it is on.
*/
export function RecordTags({ entity, recordId }: { entity: 'contact' | 'deal'; recordId: number }) {
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState('');
  const [busy, setBusy] = useState(false);

  const onThisRecord = useMemo(() => ['tags', entity, recordId], [entity, recordId]);
  // Two literal paths rather than one built from the entity: the action inventory
  // reads the calls out of this source to check each one against the routes the
  // backend serves, and a path assembled from a variable has nothing to read.
  const path =
    entity === 'contact' ? `/contacts/${recordId}/tags` : `/deals/${recordId}/tags`;
  const listId = `tag-suggestions-${entity}-${recordId}`;

  const tags = useQuery({
    queryKey: onThisRecord,
    queryFn: async () => {
      const { data } = await api.get<Tag[]>(path);
      return data;
    },
  });

  const known = useQuery({
    queryKey: ['tags'],
    queryFn: async () => {
      const { data } = await api.get<TagCount[]>('/tags');
      return data;
    },
    staleTime: 30_000,
  });

  const refresh = useCallback(async () => {
    await queryClient.invalidateQueries({ queryKey: onThisRecord });
    await queryClient.invalidateQueries({ queryKey: ['tags'] });
  }, [onThisRecord, queryClient]);

  const add = useCallback(async () => {
    const name = draft.trim();
    if (!name) return;
    setBusy(true);
    try {
      await api.post(path, { name });
      setDraft('');
      await refresh();
    } catch (error) {
      toast.error(errorMessage(error) || 'That label was not added.');
    } finally {
      setBusy(false);
    }
  }, [draft, path, refresh]);

  const remove = useCallback(
    async (tagId: number) => {
      try {
        const removal =
          entity === 'contact'
            ? `/contacts/${recordId}/tags/${tagId}`
            : `/deals/${recordId}/tags/${tagId}`;
        await api.delete(removal);
        await refresh();
      } catch (error) {
        toast.error(errorMessage(error) || 'That label was not removed.');
      }
    },
    [entity, recordId, refresh],
  );

  return (
    <div className="mt-6 border-t border-line pt-4">
      <h4 className="text-micro font-medium text-ink-3">Tags</h4>

      {tags.data && tags.data.length > 0 ? (
        <ul className="mt-2 flex flex-wrap gap-1.5">
          {tags.data.map((tag) => (
            <li
              key={tag.id}
              className="inline-flex items-center gap-1 rounded-full border border-line bg-panel-alt px-2 py-0.5 text-micro text-ink"
            >
              {tag.name}
              <Button
                type="button"
                variant="ghost"
                size="icon"
                className="size-5"
                aria-label={`Remove the tag ${tag.name}`}
                onClick={() => remove(tag.id)}
              >
                <X className="size-3" />
              </Button>
            </li>
          ))}
        </ul>
      ) : (
        <p className="mt-2 text-micro text-ink-2">No tags yet, and one is enough to group a list</p>
      )}

      <div className="mt-2 flex items-end gap-2">
        <div className="flex-1">
          <label htmlFor={`tag-input-${entity}-${recordId}`} className="sr-only">
            Add a tag
          </label>
          <Input
            id={`tag-input-${entity}-${recordId}`}
            list={listId}
            value={draft}
            placeholder="Add a tag"
            maxLength={48}
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === 'Enter') {
                event.preventDefault();
                void add();
              }
            }}
          />
          <datalist id={listId}>
            {(known.data ?? []).map((tag) => (
              <option key={tag.id} value={tag.name} />
            ))}
          </datalist>
        </div>
        <Button type="button" size="sm" onClick={() => void add()} disabled={busy || !draft.trim()}>
          Add
        </Button>
      </div>
    </div>
  );
}
