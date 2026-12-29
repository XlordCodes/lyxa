import { useCallback, useMemo, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';

import api from '@/lib/api';
import { errorMessage } from '@/lib/pagination';
import { askForPassword, passwordHeaders } from '@/lib/confirm-password';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { useWorkspaceTags } from '@/hooks/useTags';

/*
  What can be done to a selection of customers.

  Three things, and they are the three that make sense for a list rather than a
  record: hand the lot to yourself, put one label on the lot, or remove the lot.
  A generic "edit field across twenty rows" is not here on purpose - that is a
  data-entry accident waiting to happen.

  Deleting asks for the password again, the same way the single delete does,
  because one request that removes a list is exactly the shape a stolen session
  would use.
*/
export function ContactsBulkBar({
  contactIds,
  userId,
  onDone,
}: {
  contactIds: number[];
  userId: number;
  onDone: () => void;
}) {
  const queryClient = useQueryClient();
  const [tagOpen, setTagOpen] = useState(false);
  const [tagName, setTagName] = useState('');
  const [busy, setBusy] = useState(false);
  const { data: known = [] } = useWorkspaceTags();

  const count = contactIds.length;
  const noun = count === 1 ? 'customer' : 'customers';

  const refresh = useCallback(async () => {
    await queryClient.invalidateQueries({ queryKey: ['contacts'] });
    await queryClient.invalidateQueries({ queryKey: ['tags'] });
  }, [queryClient]);

  const assignToMe = useCallback(async () => {
    setBusy(true);
    try {
      const { data } = await api.post<{ affected: number }>('/contacts/bulk-assign', {
        contact_ids: contactIds,
        owner_id: userId,
      });
      toast.success(`${data.affected} ${data.affected === 1 ? noun : 'customers'} assigned to you`);
      await refresh();
      onDone();
    } catch (error) {
      toast.error(errorMessage(error) || 'Those customers were not assigned.');
    } finally {
      setBusy(false);
    }
  }, [contactIds, noun, onDone, refresh, userId]);

  const tagThem = useCallback(async () => {
    const name = tagName.trim();
    if (!name) return;
    setBusy(true);
    try {
      const { data } = await api.post<{ affected: number }>('/contacts/bulk-tag', {
        contact_ids: contactIds,
        name,
      });
      toast.success(`Tagged ${data.affected} ${data.affected === 1 ? noun : 'customers'}`);
      setTagOpen(false);
      setTagName('');
      await refresh();
      onDone();
    } catch (error) {
      toast.error(errorMessage(error) || 'Those customers were not tagged.');
    } finally {
      setBusy(false);
    }
  }, [contactIds, noun, onDone, refresh, tagName]);

  const removeThem = useCallback(async () => {
    const password = await askForPassword(`Delete ${count} ${noun}`);
    if (!password) return;
    setBusy(true);
    try {
      const { data } = await api.post<{ affected: number }>(
        '/contacts/bulk-delete',
        { contact_ids: contactIds },
        { headers: passwordHeaders(password) },
      );
      toast.success(`Deleted ${data.affected} ${data.affected === 1 ? noun : 'customers'}`);
      await refresh();
      onDone();
    } catch (error) {
      // The server's own words: it names the customers whose deals or schedules
      // stop the delete, which is the only answer a person can act on.
      toast.error(errorMessage(error) || 'Those customers were not deleted.');
    } finally {
      setBusy(false);
    }
  }, [contactIds, count, noun, onDone, refresh]);

  const listId = useMemo(() => 'bulk-tag-suggestions', []);

  return (
    <div className="flex flex-wrap items-center gap-2 border-b border-line bg-panel-alt px-3.5 py-2">
      <span className="text-[13px] font-medium text-ink">
        {count} {noun} selected
      </span>
      <Button type="button" size="sm" variant="outline" onClick={() => void assignToMe()} disabled={busy}>
        Assign to me
      </Button>
      <Button type="button" size="sm" variant="outline" onClick={() => setTagOpen(true)} disabled={busy}>
        Add a tag
      </Button>
      <Button type="button" size="sm" variant="outline" onClick={() => void removeThem()} disabled={busy}>
        Delete
      </Button>
      <Button type="button" size="sm" variant="ghost" onClick={onDone} disabled={busy}>
        Clear
      </Button>

      <Dialog open={tagOpen} onOpenChange={setTagOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Tag {count} {noun}</DialogTitle>
            <DialogDescription>
              One tag goes on all of them, and a new name makes one tag, not {count}.
            </DialogDescription>
          </DialogHeader>
          <div className="mt-2">
            <Label htmlFor="bulk-tag-name">Tag</Label>
            <Input
              id="bulk-tag-name"
              list={listId}
              value={tagName}
              maxLength={48}
              placeholder="trade fair"
              onChange={(event) => setTagName(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === 'Enter') {
                  event.preventDefault();
                  void tagThem();
                }
              }}
            />
            <datalist id={listId}>
              {known.map((tag) => (
                <option key={tag.id} value={tag.name} />
              ))}
            </datalist>
          </div>
          <DialogFooter>
            <Button type="button" size="sm" onClick={() => void tagThem()} disabled={busy || !tagName.trim()}>
              Add the tag
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
