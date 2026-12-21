import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { Code2, Copy, RefreshCw } from 'lucide-react'

import api, { API_BASE } from '@/lib/api'
import { useAuth } from '@/hooks/useAuth'
import { formSnippet, pageViewSnippet } from '@/lib/form-snippet'
import { errorMessage } from '@/lib/pagination'
import { isUnauthorized } from '@/lib/failure'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { ListState } from '@/components/ui/list-state'
import { StatusPill } from '@/components/ui/status-pill'

/**
 * The form a shop puts on its own website.
 *
 * The token is public by design - it is in the page the shop publishes - so it
 * is shown, not hidden, and rotating it is the answer to a copy that got
 * scraped. What is not public is the ceiling: a submission is answered the same
 * way whether the token was real, the form was off, the honeypot was filled or
 * the lead was written, so nobody can probe this from outside. The limits are
 * written on the screen rather than left to be discovered, because a shop that
 * expects a hundred enquiries an hour needs to know where the edge is.
 */
interface CaptureForm {
    token: string
    label: string
    enabled: boolean
    //: Enquiries a ceiling refused in the last hour. null when it could not be
    //: counted, which is not the same as none.
    held_back_last_hour?: number | null
}

export function LeadCaptureCard() {
    const queryClient = useQueryClient()
    const { user } = useAuth()
    const [confirmingRotate, setConfirmingRotate] = useState(false)
    const [showingCode, setShowingCode] = useState(false)

    const form = useQuery({
        queryKey: ['capture-form'],
        queryFn: async () => (await api.get<CaptureForm>('/capture/form')).data,
    })

    // The revisit bell is a workspace setting, not a form setting: it decides
    // whether the shop hears about a returning customer, and the evidence is
    // recorded either way.
    const tenant = useQuery({
        queryKey: ['tenant-revisit-bell', user?.tenant_id],
        queryFn: async () =>
            (await api.get<{ page_revisit_alerts: boolean }>(`/tenants/${user?.tenant_id}`)).data,
        enabled: Boolean(user?.tenant_id),
    })

    const refresh = () => queryClient.invalidateQueries({ queryKey: ['capture-form'] })
    const failed = (error: unknown) => {
        if (isUnauthorized(error)) return
        toast.error(errorMessage(error))
    }

    const setRevisitBell = useMutation({
        mutationFn: async (on: boolean) =>
            (
                await api.patch<{ page_revisit_alerts: boolean }>(`/tenants/${user?.tenant_id}`, {
                    page_revisit_alerts: on,
                })
            ).data,
        onSuccess: (data) => {
            toast.success(data.page_revisit_alerts ? 'You will hear when a customer comes back' : 'The bell is off')
            queryClient.invalidateQueries({ queryKey: ['tenant-revisit-bell'] })
        },
        onError: failed,
    })


    const setEnabled = useMutation({
        // Two spelled-out addresses rather than one built from a ternary: the
        // inventory reads the paths the frontend calls, and a computed one is a
        // route nobody can check.
        mutationFn: async (on: boolean) =>
            (await api.post<CaptureForm>(on ? '/capture/form/enable' : '/capture/form/disable')).data,
        onSuccess: (data) => {
            toast.success(data.enabled ? 'The form is on' : 'The form is off')
            refresh()
        },
        onError: failed,
    })

    const rotate = useMutation({
        mutationFn: async () => (await api.post<CaptureForm>('/capture/form/rotate')).data,
        onSuccess: () => {
            setConfirmingRotate(false)
            toast.success('New token. The old one stopped working.')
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

    const data = form.data

    return (
        <Card>
            <CardHeader>
                <CardTitle>Lead form on your website</CardTitle>
                <CardDescription>
                    A form you paste into your own site that puts an enquiry straight into this workspace, with
                    no account and no sign-in for the person filling it in.
                </CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
                <ListState
                    status={form.isPending ? 'loading' : form.isError ? 'error' : 'ready'}
                    noun="form"
                    error={form.error}
                    onRetry={() => form.refetch()}
                    retrying={form.isFetching}
                    rows={2}
                >
                    {data ? (
                        <div className="space-y-4">
                            <div className="flex flex-wrap items-center gap-3">
                                <StatusPill tone={data.enabled ? 'positive' : 'neutral'}>
                                    {data.enabled ? 'Accepting enquiries' : 'Off'}
                                </StatusPill>
                                <Button
                                    type="button"
                                    size="sm"
                                    variant={data.enabled ? 'outline' : 'default'}
                                    onClick={() => setEnabled.mutate(!data.enabled)}
                                    disabled={setEnabled.isPending}
                                >
                                    {data.enabled ? 'Turn it off' : 'Turn it on'}
                                </Button>
                                <span className="text-micro text-ink-3">
                                    {data.enabled
                                        ? 'A form that is off answers a visitor exactly like a token that does not exist.'
                                        : 'Nothing is accepted until you turn it on.'}
                                </span>
                            </div>

                            <div className="space-y-1.5">
                                <div className="text-micro font-medium uppercase tracking-wide text-ink-3">
                                    This form's address
                                </div>
                                <div className="flex flex-wrap gap-2">
                                    <code className="min-w-0 flex-1 break-all rounded-sm border border-line bg-sunken px-2 py-1.5 font-mono text-micro text-ink-2">
                                        {API_BASE}/capture/{data.token}
                                    </code>
                                    <Button
                                        type="button"
                                        size="sm"
                                        variant="outline"
                                        onClick={() => copy(`${API_BASE}/capture/${data.token}`, 'Address')}
                                    >
                                        <Copy className="h-3.5 w-3.5" /> Copy
                                    </Button>
                                </div>
                                <p className="text-micro text-ink-3">
                                    Public, because it is in the page you publish. If it ends up somewhere you did
                                    not put it, rotate it: the old address stops working at once.
                                </p>
                            </div>

                            <div className="space-y-1.5">
                                <div className="text-micro font-medium uppercase tracking-wide text-ink-3">
                                    Already have a form? Point it here
                                </div>
                                <div className="flex flex-wrap gap-2">
                                    <code className="min-w-0 flex-1 break-all rounded-sm border border-line bg-sunken px-2 py-1.5 font-mono text-micro text-ink-2">
                                        {API_BASE}/capture/hook/{data.token}
                                    </code>
                                    <Button
                                        type="button"
                                        size="sm"
                                        variant="outline"
                                        onClick={() => copy(`${API_BASE}/capture/hook/${data.token}`, 'Webhook address')}
                                    >
                                        <Copy className="h-3.5 w-3.5" /> Copy
                                    </Button>
                                </div>
                                <p className="text-micro text-ink-3">
                                    Post JSON to this address and the enquiry lands the same way. Your field names can
                                    stay as they are: name, full_name, your-name, mobile, phone, email, message and
                                    their common spellings are all understood, and anything else is ignored. Someone
                                    who writes in twice is one lead, and the door they first came through stays the
                                    one recorded.
                                </p>
                            </div>

                            <div className="flex flex-wrap items-center gap-3 rounded-md border border-line bg-sunken/40 p-3">
                                <div className="min-w-0 flex-1">
                                    <p className="text-sm font-medium">Tell me when a customer comes back</p>
                                    <p className="text-micro text-ink-3">
                                        When somebody already in this workspace opens a page again after a real gap,
                                        whoever owns them gets one notice a day. Turning it off stops the notice, not
                                        the record: the pages are still there under Who's looking.
                                    </p>
                                </div>
                                <Button
                                    type="button"
                                    size="sm"
                                    variant={tenant.data?.page_revisit_alerts ? 'outline' : 'default'}
                                    disabled={setRevisitBell.isPending || !tenant.data}
                                    onClick={() => setRevisitBell.mutate(!tenant.data?.page_revisit_alerts)}
                                >
                                    {tenant.data?.page_revisit_alerts ? 'Turn it off' : 'Turn it on'}
                                </Button>
                            </div>

                            <div className="flex flex-wrap items-center gap-2">
                                <Button
                                    type="button"
                                    size="sm"
                                    variant="outline"
                                    onClick={() => setShowingCode((shown) => !shown)}
                                >
                                    <Code2 className="h-3.5 w-3.5" /> {showingCode ? 'Hide the HTML' : 'Show the HTML'}
                                </Button>
                                <Button
                                    type="button"
                                    size="sm"
                                    variant="outline"
                                    onClick={() => copy(formSnippet(data.token), 'HTML')}
                                >
                                    <Copy className="h-3.5 w-3.5" /> Copy the HTML
                                </Button>
                                <Button
                                    type="button"
                                    size="sm"
                                    variant="outline"
                                    onClick={() =>
                                        copy(`${formSnippet(data.token)}\n${pageViewSnippet(data.token)}`, 'HTML')
                                    }
                                >
                                    <Copy className="h-3.5 w-3.5" /> Copy with page views
                                </Button>
                                <Button
                                    type="button"
                                    size="sm"
                                    variant="outline"
                                    onClick={() => setConfirmingRotate(true)}
                                >
                                    <RefreshCw className="h-3.5 w-3.5" /> New address
                                </Button>
                            </div>

                            <p className="text-micro text-ink-3">
                                The page-view script is optional. It keeps a random id in the visitor's browser and
                                records which page they opened, so "who has been looking at the price page" has an
                                answer; when that same browser writes in, those visits become theirs. It is not a
                                fingerprint, and a visit nobody has identified is never guessed into a person.
                            </p>

                            {showingCode ? (
                                <pre className="max-h-72 overflow-auto rounded-sm border border-line bg-sunken p-3 text-[11px] leading-relaxed text-ink-2">
                                    {formSnippet(data.token)}
                                    {'\n'}
                                    {pageViewSnippet(data.token)}
                                </pre>
                            ) : null}

                            {confirmingRotate ? (
                                <div className="rounded-md border border-line bg-panel p-3">
                                    <p className="text-body">
                                        Give the form a new address? The one on your site stops working the moment
                                        you do, so the page needs the new HTML in the same sitting.
                                    </p>
                                    <div className="mt-2 flex gap-2">
                                        <Button
                                            type="button"
                                            size="sm"
                                            onClick={() => rotate.mutate()}
                                            disabled={rotate.isPending}
                                        >
                                            {rotate.isPending ? 'Rotating…' : 'Rotate it'}
                                        </Button>
                                        <Button
                                            type="button"
                                            size="sm"
                                            variant="ghost"
                                            onClick={() => setConfirmingRotate(false)}
                                        >
                                            Cancel
                                        </Button>
                                    </div>
                                </div>
                            ) : null}

                            {data.held_back_last_hour ? (
                                <div className="rounded-sm border border-attention/60 bg-panel p-3 text-micro text-ink-2">
                                    <span className="font-medium">
                                        {data.held_back_last_hour}{' '}
                                        {data.held_back_last_hour === 1 ? 'enquiry was' : 'enquiries were'} held
                                        back by the hourly limit in the last hour
                                    </span>{' '}
                                    and {data.held_back_last_hour === 1 ? 'was' : 'were'} not saved. Nothing is lost
                                    silently: this is the count. The limit is a flood stop, so if it keeps happening
                                    the form is busier than it is meant to be.
                                </div>
                            ) : null}

                            <div className="rounded-sm border border-line bg-panel p-3 text-micro text-ink-3">
                                <div className="font-medium text-ink-2">What it will and will not take</div>
                                <ul className="mt-1 list-disc space-y-0.5 pl-4">
                                    <li>
                                        200 enquiries an hour for this form, and a flood stop of 1,000 an hour from
                                        any one address. A shared or carrier address can carry a busy hour, so the
                                        address limit is not a business limit.
                                    </li>
                                    <li>A visitor who fills the hidden field is ignored and nothing is written.</li>
                                    <li>
                                        Every answer looks the same and takes the same time, so nobody can use the
                                        form to find out which addresses are real.
                                    </li>
                                    <li>
                                        Name, phone, email and message only. No files, and nothing is sent back to
                                        the person who wrote in.
                                    </li>
                                </ul>
                            </div>
                        </div>
                    ) : null}
                </ListState>
            </CardContent>
        </Card>
    )
}
