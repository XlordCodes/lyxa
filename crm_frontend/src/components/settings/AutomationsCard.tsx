import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { Plus, PlayCircle, Trash2 } from 'lucide-react'

import api from '@/lib/api'
import { errorMessage } from '@/lib/pagination'
import { isUnauthorized } from '@/lib/failure'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { ListState } from '@/components/ui/list-state'
import { StatusPill } from '@/components/ui/status-pill'

/**
 * Rules: when something happens, wait, then do one thing.
 *
 * A new rule is saved off, and switching it on is its own click, so nothing
 * starts writing tasks or sending messages because somebody typed a name and
 * pressed enter. The consent question is asked when a message actually goes
 * out, not when the rule was written, and the screen says so instead of
 * leaving a person to assume a rule that ran for a month is still allowed to.
 *
 * The dry run is the honest part: it answers what this rule would do to one
 * real record right now, including "no, and here is why" - the refusal is the
 * useful answer when a customer never agreed to marketing.
 */
interface Automation {
    id: number
    name: string
    trigger: string
    wait_minutes: number
    action: string
    channel: string | null
    template_id: number | null
    task_title: string | null
    enabled: boolean
}

interface Fields {
    triggers: Record<string, { subject: string; label: string }>
    actions: Record<string, { label: string; needs: string[] }>
}

interface DryRun {
    automation_id: number
    name: string
    enabled: boolean
    due_at: string
    would_run: boolean
    allowed: boolean
    reason: string
}

const WAITS = [0, 5, 15, 60, 240, 1440]

const waitLabel = (minutes: number) => {
    if (!minutes) return 'straight away'
    if (minutes < 60) return `${minutes} min`
    if (minutes < 1440) return `${Math.round(minutes / 60)} h`
    return `${Math.round(minutes / 1440)} day${minutes >= 2880 ? 's' : ''}`
}

export function AutomationsCard() {
    const queryClient = useQueryClient()
    const [adding, setAdding] = useState(false)
    const [name, setName] = useState('')
    const [trigger, setTrigger] = useState('lead.created')
    const [action, setAction] = useState('create_task')
    const [waitMinutes, setWaitMinutes] = useState(0)
    const [taskTitle, setTaskTitle] = useState('')
    const [dryRunOn, setDryRunOn] = useState<number | null>(null)
    const [subjectId, setSubjectId] = useState('1')
    const [dryRun, setDryRun] = useState<DryRun | null>(null)

    const fields = useQuery({
        queryKey: ['automation-fields'],
        queryFn: async () => (await api.get<Fields>('/automations/fields')).data,
    })

    const rules = useQuery({
        queryKey: ['automations'],
        queryFn: async () => (await api.get<Automation[]>('/automations')).data,
    })

    const refresh = () => queryClient.invalidateQueries({ queryKey: ['automations'] })
    const failed = (error: unknown) => {
        if (isUnauthorized(error)) return
        toast.error(errorMessage(error))
    }

    const create = useMutation({
        mutationFn: async () =>
            (
                await api.post<Automation>('/automations', {
                    name: name.trim(),
                    trigger,
                    action,
                    wait_minutes: waitMinutes,
                    channel: action === 'send_template' ? 'whatsapp' : null,
                    template_id: null,
                    task_title: action === 'create_task' ? taskTitle.trim() : null,
                })
            ).data,
        onSuccess: (row) => {
            setAdding(false)
            setName('')
            setTaskTitle('')
            toast.success(`${row.name} saved. It is off until you switch it on.`)
            refresh()
        },
        onError: failed,
    })

    const toggle = useMutation({
        mutationFn: async (rule: Automation) =>
            (await api.patch<Automation>(`/automations/${rule.id}`, { enabled: !rule.enabled })).data,
        onSuccess: (row) => {
            toast.success(row.enabled ? `${row.name} is on` : `${row.name} is off`)
            refresh()
        },
        onError: failed,
    })

    const remove = useMutation({
        mutationFn: async (rule: Automation) => api.delete(`/automations/${rule.id}`),
        onSuccess: () => {
            toast.success('Rule deleted')
            refresh()
        },
        onError: failed,
    })

    const runDry = useMutation({
        mutationFn: async (rule: Automation) =>
            (
                await api.post<DryRun>(`/automations/${rule.id}/dry-run`, {
                    subject_type: fields.data?.triggers[rule.trigger]?.subject ?? 'lead',
                    subject_id: Number(subjectId) || 1,
                })
            ).data,
        onSuccess: (data) => setDryRun(data),
        onError: failed,
    })

    const triggerOptions = Object.entries(fields.data?.triggers ?? {})
    const actionOptions = Object.entries(fields.data?.actions ?? {})

    return (
        <Card>
            <CardHeader className="flex flex-row items-start justify-between gap-3 space-y-0">
                <div>
                    <CardTitle>Rules</CardTitle>
                    <CardDescription>
                        When something happens, wait, then do one thing. A new rule starts off. Every
                        message asks the customer's consent at the moment it goes out, not when the rule
                        was written.
                    </CardDescription>
                </div>
                {!adding && (
                    <Button size="sm" onClick={() => setAdding(true)}>
                        <Plus className="mr-1 h-4 w-4" /> New rule
                    </Button>
                )}
            </CardHeader>
            <CardContent className="space-y-4">
                {adding && (
                    <div className="space-y-3 rounded-lg border p-4">
                        <div className="grid gap-3 sm:grid-cols-2">
                            <div className="space-y-1">
                                <Label htmlFor="rule-name">Name</Label>
                                <Input
                                    id="rule-name"
                                    value={name}
                                    placeholder="Welcome a new lead"
                                    onChange={(event) => setName(event.target.value)}
                                />
                            </div>
                            <div className="space-y-1">
                                <Label htmlFor="rule-when">Starts when</Label>
                                <select
                                    id="rule-when"
                                    className="h-9 w-full rounded-md border bg-transparent px-2 text-sm"
                                    value={trigger}
                                    onChange={(event) => setTrigger(event.target.value)}
                                >
                                    {triggerOptions.map(([value, meta]) => (
                                        <option key={value} value={value}>
                                            {meta.label}
                                        </option>
                                    ))}
                                </select>
                            </div>
                            <div className="space-y-1">
                                <Label htmlFor="rule-do">Then</Label>
                                <select
                                    id="rule-do"
                                    className="h-9 w-full rounded-md border bg-transparent px-2 text-sm"
                                    value={action}
                                    onChange={(event) => setAction(event.target.value)}
                                >
                                    {actionOptions.map(([value, meta]) => (
                                        <option key={value} value={value}>
                                            {meta.label}
                                        </option>
                                    ))}
                                </select>
                            </div>
                            <div className="space-y-1">
                                <Label htmlFor="rule-wait">After waiting</Label>
                                <select
                                    id="rule-wait"
                                    className="h-9 w-full rounded-md border bg-transparent px-2 text-sm"
                                    value={waitMinutes}
                                    onChange={(event) => setWaitMinutes(Number(event.target.value))}
                                >
                                    {WAITS.map((minutes) => (
                                        <option key={minutes} value={minutes}>
                                            {waitLabel(minutes)}
                                        </option>
                                    ))}
                                </select>
                            </div>
                        </div>
                        {action === 'create_task' && (
                            <div className="space-y-1">
                                <Label htmlFor="rule-task">The task's title</Label>
                                <Input
                                    id="rule-task"
                                    value={taskTitle}
                                    placeholder="Call the new lead"
                                    onChange={(event) => setTaskTitle(event.target.value)}
                                />
                            </div>
                        )}
                        <div className="flex gap-2">
                            <Button
                                size="sm"
                                disabled={!name.trim() || create.isPending}
                                onClick={() => create.mutate()}
                            >
                                Save rule
                            </Button>
                            <Button size="sm" variant="ghost" onClick={() => setAdding(false)}>
                                Cancel
                            </Button>
                        </div>
                    </div>
                )}

                <ListState
                    status={
                        rules.isLoading
                            ? 'loading'
                            : rules.error
                              ? 'error'
                              : !rules.data?.length
                                ? 'empty'
                                : 'ready'
                    }
                    error={rules.error}
                    onRetry={() => void rules.refetch()}
                    noun="your rules"
                    emptyTitle="No rules yet"
                    emptyBody="A rule watches for one thing and then does one thing, so nobody has to remember."
                >
                    <ul className="divide-y">
                        {(rules.data ?? []).map((rule) => (
                            <li key={rule.id} className="space-y-2 py-3">
                                <div className="flex flex-wrap items-center justify-between gap-2">
                                    <div className="min-w-0">
                                        <p className="truncate font-medium">{rule.name}</p>
                                        <p className="text-sm text-muted-foreground">
                                            {fields.data?.triggers[rule.trigger]?.label ?? rule.trigger}
                                            {', wait '}
                                            {waitLabel(rule.wait_minutes)}
                                            {', then '}
                                            {(fields.data?.actions[rule.action]?.label ?? rule.action).toLowerCase()}
                                            {rule.task_title ? `: ${rule.task_title}` : ''}
                                        </p>
                                    </div>
                                    <div className="flex items-center gap-2">
                                        <StatusPill tone={rule.enabled ? 'positive' : 'neutral'}>
                                            {rule.enabled ? 'On' : 'Off'}
                                        </StatusPill>
                                        {/* Two literal labels rather than one ternary:
                                            the action inventory reads the words on a
                                            control, and a computed one leaves a button
                                            nobody can name in the document. */}
                                        {rule.enabled ? (
                                            <Button
                                                size="sm"
                                                variant="outline"
                                                disabled={toggle.isPending}
                                                onClick={() => toggle.mutate(rule)}
                                            >
                                                Turn off
                                            </Button>
                                        ) : (
                                            <Button
                                                size="sm"
                                                variant="outline"
                                                disabled={toggle.isPending}
                                                onClick={() => toggle.mutate(rule)}
                                            >
                                                Turn on
                                            </Button>
                                        )}
                                        <Button
                                            size="sm"
                                            variant="ghost"
                                            onClick={() => {
                                                setDryRunOn(dryRunOn === rule.id ? null : rule.id)
                                                setDryRun(null)
                                            }}
                                        >
                                            <PlayCircle className="mr-1 h-4 w-4" /> Try it
                                        </Button>
                                        <Button
                                            size="sm"
                                            variant="ghost"
                                            aria-label="Delete this rule"
                                            onClick={() => remove.mutate(rule)}
                                        >
                                            <Trash2 className="h-4 w-4" />
                                        </Button>
                                    </div>
                                </div>
                                {dryRunOn === rule.id && (
                                    <div className="space-y-2 rounded-lg border bg-muted/30 p-3">
                                        <p className="text-sm text-muted-foreground">
                                            What would this rule do to one record right now? Nothing is
                                            written or sent.
                                        </p>
                                        <div className="flex flex-wrap items-end gap-2">
                                            <div className="space-y-1">
                                                <Label htmlFor={`subject-${rule.id}`}>
                                                    {fields.data?.triggers[rule.trigger]?.subject === 'deal'
                                                        ? 'Deal id'
                                                        : 'Lead id'}
                                                </Label>
                                                <Input
                                                    id={`subject-${rule.id}`}
                                                    className="w-28"
                                                    value={subjectId}
                                                    onChange={(event) => setSubjectId(event.target.value)}
                                                />
                                            </div>
                                            <Button
                                                size="sm"
                                                disabled={runDry.isPending}
                                                onClick={() => runDry.mutate(rule)}
                                            >
                                                Run the check
                                            </Button>
                                        </div>
                                        {dryRun && dryRun.automation_id === rule.id && (
                                            <div className="space-y-1 text-sm">
                                                <p>
                                                    <StatusPill tone={dryRun.would_run ? 'positive' : 'attention'}>
                                                        {dryRun.would_run ? 'Would run' : 'Would not run'}
                                                    </StatusPill>{' '}
                                                    at {new Date(dryRun.due_at).toLocaleString()}
                                                </p>
                                                <p className="text-muted-foreground">{dryRun.reason}</p>
                                            </div>
                                        )}
                                    </div>
                                )}
                            </li>
                        ))}
                    </ul>
                </ListState>
            </CardContent>
        </Card>
    )
}
