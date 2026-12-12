import { formatDateTime } from "@/lib/dates";
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { Copy, KeyRound, RefreshCw, ShieldOff } from 'lucide-react'

import api from '@/lib/api'
import { errorMessage } from '@/lib/pagination'
import { isUnauthorized } from '@/lib/failure'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Label } from '@/components/ui/label'
import { ListState } from '@/components/ui/list-state'
import { StatusPill } from '@/components/ui/status-pill'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { askForPassword, passwordHeaders } from "@/lib/confirm-password"

/**
 * Ingest keys.
 *
 * A key is a credential: it is what a mail provider forwards to and what a
 * calendar poller uses. So the screen shows the prefix and the timestamps, and
 * the full secret exactly once - at issue or rotation - with a copy button and
 * a warning. No endpoint shows it again, and this screen does not pretend
 * otherwise: once the panel is dismissed the key is gone, and rotating is the
 * only way to get another.
 */
interface IngestKey {
    id: number
    label: string
    prefix: string
    created_at?: string | null
    last_used_at?: string | null
    revoked_at?: string | null
    feed_url?: string | null
    feed_last_polled_at?: string | null
    feed_last_error?: string | null
}

interface IssuedKey extends IngestKey {
    secret: string
    address: string
}

function when(value?: string | null) {
    return formatDateTime(value) || '—'
}

export function IngestKeys() {
    const queryClient = useQueryClient()
    const [label, setLabel] = useState('Mail forwarder')
    const [issued, setIssued] = useState<IssuedKey | null>(null)
    const [confirming, setConfirming] = useState<{ kind: 'revoke' | 'rotate'; key: IngestKey } | null>(null)
    const [feedDraft, setFeedDraft] = useState<Record<number, string>>({})

    const keys = useQuery({
        queryKey: ['ingest-keys'],
        queryFn: async () => (await api.get<IngestKey[]>('/ingest-keys')).data,
    })

    const rows = keys.data ?? []
    const status = keys.isPending
        ? 'loading'
        : keys.isError
          ? 'error'
          : rows.length
            ? 'ready'
            : 'empty'

    const refresh = () => queryClient.invalidateQueries({ queryKey: ['ingest-keys'] })
    const failed = (error: unknown) => {
        if (isUnauthorized(error)) return
        toast.error(errorMessage(error))
    }

    const issue = useMutation({
        mutationFn: async () => (await api.post<IssuedKey>('/ingest-keys', { label })).data,
        onSuccess: (data) => {
            setIssued(data)
            refresh()
        },
        onError: failed,
    })

    const rotate = useMutation({
        mutationFn: async (id: number) => (await api.post<IssuedKey>(`/ingest-keys/${id}/rotate`)).data,
        onSuccess: (data) => {
            setIssued(data)
            setConfirming(null)
            refresh()
        },
        onError: failed,
    })

    const revoke = useMutation({
        mutationFn: async ({ id, password }: { id: number; password: string }) =>
            (await api.delete(`/ingest-keys/${id}`, { headers: passwordHeaders(password) })).data,
        onSuccess: () => {
            setConfirming(null)
            refresh()
        },
        onError: failed,
    })

    const saveFeed = useMutation({
        mutationFn: async ({ id, feed_url }: { id: number; feed_url: string }) =>
            (await api.put(`/ingest-keys/${id}/feed`, { feed_url: feed_url.trim() || null })).data,
        onSuccess: () => {
            toast.success('Calendar feed saved')
            refresh()
        },
        onError: failed,
    })

    const copy = async (value: string, what: string) => {
        try {
            await navigator.clipboard.writeText(value)
            toast.success(`${what} copied`)
        } catch {
            toast.error('Could not copy. Select the text and copy it yourself.')
        }
    }

    const feedKey = rows[0]

    return (
        <div className="space-y-4">
            {issued && (
                <Card className="border-attention/50">
                    <CardHeader>
                        <CardTitle className="flex items-center gap-2">
                            <KeyRound className="h-4 w-4" /> Your new key
                        </CardTitle>
                        <CardDescription>
                            Copy it now. This is the only time it is shown: it is stored as a hash, so nobody can
                            show it again, and rotating is the only way to get a new one.
                        </CardDescription>
                    </CardHeader>
                    <CardContent className="space-y-3">
                        <div className="space-y-1.5">
                            <Label htmlFor="issued-secret">Key</Label>
                            <div className="flex gap-2">
                                <Input id="issued-secret" readOnly value={issued.secret} className="font-mono" />
                                <Button type="button" variant="outline" onClick={() => copy(issued.secret, 'Key')}>
                                    <Copy className="h-4 w-4" />
                                </Button>
                            </div>
                        </div>
                        <div className="space-y-1.5">
                            <Label htmlFor="issued-address">Forward email to</Label>
                            <div className="flex gap-2">
                                <Input id="issued-address" readOnly value={issued.address} className="font-mono" />
                                <Button type="button" variant="outline" onClick={() => copy(issued.address, 'Address')}>
                                    <Copy className="h-4 w-4" />
                                </Button>
                            </div>
                            <p className="text-micro text-ink-3">
                                Point a mail rule or your provider's forwarding at this address. Anything sent there
                                is captured for this workspace.
                            </p>
                        </div>
                        <Button type="button" variant="ghost" onClick={() => setIssued(null)}>
                            I have copied it
                        </Button>
                    </CardContent>
                </Card>
            )}

            <Card>
                <CardHeader>
                    <CardTitle>Ingest keys</CardTitle>
                    <CardDescription>
                        What lets email, calendars and scripts put a message into this workspace. Each key works for
                        this workspace only, and stops the moment you revoke or rotate it.
                    </CardDescription>
                </CardHeader>
                <CardContent className="space-y-4">
                    <div className="flex flex-wrap items-end gap-2">
                        <div className="space-y-1.5">
                            <Label htmlFor="key-label">What is it for?</Label>
                            <Input
                                id="key-label"
                                value={label}
                                onChange={(event) => setLabel(event.target.value)}
                                placeholder="Mail forwarder"
                                className="w-64"
                            />
                        </div>
                        <Button
                            type="button"
                            onClick={() => issue.mutate()}
                            disabled={issue.isPending || !label.trim()}
                        >
                            {issue.isPending ? 'Issuing…' : 'Issue a key'}
                        </Button>
                    </div>

                    <ListState
                        status={status}
                        noun="keys"
                        error={keys.error}
                        onRetry={() => keys.refetch()}
                        retrying={keys.isFetching}
                        rows={3}
                        emptyTitle="No keys yet"
                        emptyBody="Issue one to let email or a calendar feed into this workspace. Nothing arrives until you do."
                    >
                        <Table>
                            <TableHeader>
                                <TableRow>
                                    <TableHead>Key</TableHead>
                                    <TableHead>For</TableHead>
                                    <TableHead>Issued</TableHead>
                                    <TableHead>Last used</TableHead>
                                    <TableHead>State</TableHead>
                                    <TableHead className="text-right">Actions</TableHead>
                                </TableRow>
                            </TableHeader>
                            <TableBody>
                                {rows.map((row: IngestKey) => {
                                    const revoked = Boolean(row.revoked_at)
                                    return (
                                        <TableRow key={row.id}>
                                            <TableCell className="font-mono text-micro">{row.prefix}…</TableCell>
                                            <TableCell>
                                                <div>{row.label}</div>
                                                {row.feed_url ? (
                                                    <div className="text-micro text-ink-3">
                                                        Calendar: {row.feed_last_error ? row.feed_last_error : 'polling'}
                                                    </div>
                                                ) : null}
                                            </TableCell>
                                            <TableCell className="text-micro">{when(row.created_at)}</TableCell>
                                            <TableCell className="text-micro">{when(row.last_used_at)}</TableCell>
                                            <TableCell>
                                                <StatusPill tone={revoked ? 'neutral' : 'positive'}>
                                                    {revoked ? 'Revoked' : 'Active'}
                                                </StatusPill>
                                            </TableCell>
                                            <TableCell className="text-right">
                                                {revoked ? (
                                                    <span className="text-micro text-ink-3">—</span>
                                                ) : (
                                                    <div className="flex justify-end gap-2">
                                                        <Button
                                                            type="button"
                                                            size="sm"
                                                            variant="outline"
                                                            onClick={() => setConfirming({ kind: 'rotate', key: row })}
                                                        >
                                                            <RefreshCw className="h-3.5 w-3.5" /> Rotate
                                                        </Button>
                                                        <Button
                                                            type="button"
                                                            size="sm"
                                                            variant="outline"
                                                            onClick={() => setConfirming({ kind: 'revoke', key: row })}
                                                        >
                                                            <ShieldOff className="h-3.5 w-3.5" /> Revoke
                                                        </Button>
                                                    </div>
                                                )}
                                            </TableCell>
                                        </TableRow>
                                    )
                                })}
                            </TableBody>
                        </Table>
                    </ListState>

                    <div className="space-y-1.5">
                        <Label htmlFor="feed-url">Calendar feed</Label>
                        <div className="flex flex-wrap gap-2">
                            <Input
                                id="feed-url"
                                placeholder="https://calendar.example.com/private/feed.ics"
                                className="w-[28rem]"
                                value={feedKey ? (feedDraft[feedKey.id] ?? feedKey.feed_url ?? '') : ''}
                                onChange={(event) =>
                                    feedKey && setFeedDraft((draft) => ({ ...draft, [feedKey.id]: event.target.value }))
                                }
                                disabled={!feedKey || Boolean(feedKey.revoked_at)}
                            />
                            <Button
                                type="button"
                                variant="outline"
                                disabled={!feedKey || saveFeed.isPending}
                                onClick={() =>
                                    feedKey &&
                                    saveFeed.mutate({
                                        id: feedKey.id,
                                        feed_url: feedDraft[feedKey.id] ?? feedKey.feed_url ?? '',
                                    })
                                }
                            >
                                Save feed
                            </Button>
                        </div>
                        <p className="text-micro text-ink-3">
                            The calendar's secret ICS address, attached to your most recent key. It is read every 15
                            minutes, and only public addresses are fetched.
                        </p>
                    </div>

                    {confirming && (
                        <div className="rounded-md border border-line bg-panel p-3">
                            <p className="text-body">
                                {confirming.kind === 'revoke'
                                    ? `Revoke the key ${confirming.key.prefix}…? Anything using it stops working immediately.`
                                    : `Rotate the key ${confirming.key.prefix}…? The old key stops working immediately and you get a new one, shown once.`}
                            </p>
                            <div className="mt-2 flex gap-2">
                                <Button
                                    type="button"
                                    size="sm"
                                    onClick={async () => {
                                        if (confirming.kind !== 'revoke') {
                                            rotate.mutate(confirming.key.id)
                                            return
                                        }
                                        // A revoked key cannot be brought back, so the
                                        // person proves it is them first.
                                        const password = await askForPassword(
                                            `Revoke the key ${confirming.key.label || confirming.key.prefix}`,
                                        )
                                        if (!password) return
                                        revoke.mutate({ id: confirming.key.id, password })
                                    }}
                                    disabled={revoke.isPending || rotate.isPending}
                                >
                                    {confirming.kind === 'revoke' ? 'Revoke it' : 'Rotate it'}
                                </Button>
                                <Button type="button" size="sm" variant="ghost" onClick={() => setConfirming(null)}>
                                    Cancel
                                </Button>
                            </div>
                        </div>
                    )}
                </CardContent>
            </Card>
        </div>
    )
}
