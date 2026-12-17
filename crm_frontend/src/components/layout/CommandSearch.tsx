import { errorMessage } from '@/lib/pagination'
import { useCallback, useEffect, useState } from "react"
import { useNavigate } from "react-router-dom"
import axios from "axios"
import {
    AlertTriangle,
    Building2,
    DollarSign,
    Inbox as InboxIcon,
    LayoutDashboard,
    MessageSquare,
    Network,
    Package,
    Receipt,
    RefreshCw,
    Search,
    Users,
} from "lucide-react"
import {
    CommandDialog,
    CommandEmpty,
    CommandGroup,
    CommandInput,
    CommandItem,
    CommandList,
    CommandSeparator,
} from "@/components/ui/command"
import api from "@/lib/api"
import { formatMoneyFromCents } from "@/lib/money"
import { useWorkspaceCurrency } from "@/hooks/useWorkspaceCurrency"
import { useModuleEnabled } from "@/hooks/useModules"

/*
  Command palette. With an empty query it is navigation; with a query it is
  record search, done server-side.

  Two rules it has to keep:
  - The client no longer holds the full set (that was the point of pagination),
    so matches come from the API, five rows per kind.
  - Keystrokes are debounced and the in-flight request is aborted on the next
    keystroke, so a slow answer for "sar" can never land on top of "sara".
*/

const DEBOUNCE_MS = 220
const MIN_QUERY = 2
const PER_KIND = 5

/** What /inbox/search answers with, per matched message. */
interface MessageSearchRow {
    message_id: number
    conversation_id: number
    customer_number: string | null
    snippet: string
}

interface ContactRow {
    id: number
    name: string
    email?: string
    phone?: string
    custom_fields?: { company?: string }
}

interface LeadRow {
    id: number
    name: string
    status?: string
    email?: string
}

interface DealRow {
    id: number
    lead?: { name?: string }
    lead_name?: string
    value_cents: number
    lead_id: number
}

interface Hit {
    kind: "contact" | "lead" | "deal" | "message"
    id: number
    title: string
    detail: string
    href: string
}



export function CommandSearch() {
    const [open, setOpen] = useState(false)
    const [query, setQuery] = useState("")
    const [debounced, setDebounced] = useState("")
    const [hits, setHits] = useState<Hit[]>([])
    const [loading, setLoading] = useState(false)
    const [failure, setFailure] = useState<string | null>(null)
    const [attempt, setAttempt] = useState(0)
    const navigate = useNavigate()
    const currency = useWorkspaceCurrency()
    // Search offers what this workspace has: a placeholder promising deals in a
    // workspace without them is the same lie as a nav row that 404s.
    const leadsEnabled = useModuleEnabled("leads")
    const dealsEnabled = useModuleEnabled("deals")
    const placeholder = `Search ${["contacts", "messages", dealsEnabled ? "deals" : null, leadsEnabled ? "leads" : null]
        .filter(Boolean)
        .join(", ")}`

    useEffect(() => {
        const down = (e: KeyboardEvent) => {
            if (e.key === "k" && (e.metaKey || e.ctrlKey)) {
                e.preventDefault()
                setOpen((open) => !open)
            }
        }
        document.addEventListener("keydown", down)
        return () => document.removeEventListener("keydown", down)
    }, [])

    // Debounce the keystrokes.
    useEffect(() => {
        const t = setTimeout(() => setDebounced(query.trim()), DEBOUNCE_MS)
        return () => clearTimeout(t)
    }, [query])

    // Search, and cancel whatever was in flight the moment the query moves on.
    useEffect(() => {
        if (debounced.length < MIN_QUERY) {
            setHits([])
            setLoading(false)
            setFailure(null)
            return
        }
        const controller = new AbortController()
        setLoading(true)
        setFailure(null)

        const params = { q: debounced, limit: PER_KIND }
        const get = (path: string) => api.get(path, { params, signal: controller.signal })

        // Only the modules this workspace has. Asking for a disabled module's
        // list answers 404, and one rejected request would empty the whole
        // search instead of the part that is missing.
        // Named rather than positional: the message search was added beside the
        // three record searches, and an index that shifts when a module is off
        // is how the wrong rows end up under the wrong heading.
        const wanted: { kind: Hit["kind"]; path: string }[] = [
            { kind: "contact", path: "/contacts" },
            { kind: "message", path: "/inbox/search" },
        ]
        if (leadsEnabled) wanted.push({ kind: "lead", path: "/leads/" })
        if (dealsEnabled) wanted.push({ kind: "deal", path: "/deals/" })

        Promise.all(wanted.map((want) => get(want.path)))
            .then((results) => {
                const byKind = new Map<Hit["kind"], unknown[]>()
                wanted.forEach((want, index) => byKind.set(want.kind, results[index].data ?? []))
                if (controller.signal.aborted) return
                const next: Hit[] = []
                for (const m of (byKind.get("message") ?? []) as MessageSearchRow[]) {
                    next.push({
                        kind: "message",
                        id: m.message_id,
                        title: m.customer_number || `Conversation #${m.conversation_id}`,
                        detail: m.snippet,
                        href: `/inbox?thread=${m.conversation_id}&message=${m.message_id}`,
                    })
                }
                for (const c of (byKind.get("contact") ?? []) as ContactRow[]) {
                    next.push({
                        kind: "contact",
                        id: c.id,
                        title: c.name,
                        detail: c.email || c.phone || c.custom_fields?.company || "Contact",
                        href: `/contacts?contact=${c.id}`,
                    })
                }
                for (const l of (byKind.get("lead") ?? []) as LeadRow[]) {
                    next.push({
                        kind: "lead",
                        id: l.id,
                        title: l.name,
                        detail: `${l.status || "lead"}${l.email ? " · " + l.email : ""}`,
                        // A lead hit opens the lead. It used to open the pipeline,
                        // which is where a lead ends up, not where it lives.
                        href: `/leads?lead=${l.id}`,
                    })
                }
                for (const d of (byKind.get("deal") ?? []) as DealRow[]) {
                    next.push({
                        kind: "deal",
                        id: d.id,
                        title: d.lead?.name || d.lead_name || `Deal #${d.id}`,
                        detail: formatMoneyFromCents(d.value_cents, currency),
                        href: `/pipeline?lead=${d.lead_id}`,
                    })
                }
                setHits(next)
            })
            .catch((error) => {
                if (axios.isCancel(error) || error?.name === "CanceledError") return
                if (controller.signal.aborted) return
                setHits([])
                setFailure(errorMessage(error) || "The search request failed.")
            })
            .finally(() => {
                if (!controller.signal.aborted) setLoading(false)
            })

        return () => controller.abort()
    }, [debounced, attempt, currency, dealsEnabled, leadsEnabled])

    const runCommand = useCallback(
        (command: () => void) => {
            setOpen(false)
            command()
        },
        []
    )

    const searching = debounced.length >= MIN_QUERY
    const grouped: Record<Hit["kind"], Hit[]> = { contact: [], lead: [], deal: [], message: [] }
    for (const hit of hits) grouped[hit.kind].push(hit)

    const icon = (kind: Hit["kind"]) =>
        kind === "contact" ? Users : kind === "lead" ? Network : kind === "message" ? MessageSquare : DollarSign

    return (
        <>
            {/* No aria-label here on purpose: the visible text names the button.
                An aria-label that does not contain what is on screen breaks voice
                control ("click Search") even when it reads well to a person. */}
            <button
                onClick={() => setOpen(true)}
                className="group flex h-[30px] w-full items-center gap-2 rounded-sm border border-line bg-panel px-2 text-body text-ink-3 transition-colors duration-1 ease-standard hover:border-line-strong hover:text-ink-2 focus-visible:border-accent"
            >
                <Search className="size-3.5 shrink-0" strokeWidth={1.5} />
                <span className="flex-1 truncate text-left">{placeholder}</span>
                <kbd className="rounded-xs border border-line bg-sunken px-1 py-[3px] font-mono text-[10px] leading-none text-ink-3">
                    ⌘K
                </kbd>
            </button>

            <CommandDialog open={open} onOpenChange={setOpen} shouldFilter={false}>
                <CommandInput
                    value={query}
                    onValueChange={setQuery}
                    placeholder="Search by name, email, phone, company or what was said"
                />
                <CommandList>
                    {/* Loading: no empty-state words, because we do not know yet. */}
                    {searching && loading && (
                        <div
                            data-state="loading"
                            aria-busy="true"
                            className="px-3 py-6 text-center text-micro text-ink-3"
                        >
                            Searching…
                        </div>
                    )}

                    {/* Failed: says what failed, and offers the retry. */}
                    {searching && !loading && failure && (
                        <div role="alert" className="m-2 rounded-sm border border-risk/40 bg-risk-quiet px-3 py-3">
                            <p className="flex items-center gap-2 text-body font-medium text-ink">
                                <AlertTriangle className="size-3.5 text-risk" strokeWidth={1.5} />
                                Search failed
                            </p>
                            <p className="mt-1 text-micro text-ink-2">{failure}</p>
                            <button
                                onClick={() => setAttempt((n) => n + 1)}
                                className="mt-2 inline-flex items-center gap-1.5 rounded-sm border border-line bg-panel px-2 py-1 text-micro text-ink-2 hover:text-ink"
                            >
                                <RefreshCw className="size-3" strokeWidth={1.5} /> Retry
                            </button>
                        </div>
                    )}

                    {/* Empty: nothing matched, which is a different sentence. */}
                    {searching && !loading && !failure && hits.length === 0 && (
                        <CommandEmpty>No matches for “{debounced}”</CommandEmpty>
                    )}

                    {searching && !loading && !failure && hits.length > 0 && (
                        <>
                            {(["message", "contact", "lead", "deal"] as const).map((kind) => {
                                const Icon = icon(kind)
                                const rows = grouped[kind]
                                if (rows.length === 0) return null
                                return (
                                    <CommandGroup
                                        key={kind}
                                        heading={
                                            kind === "contact" ? "Contacts"
                                                : kind === "lead" ? "Leads"
                                                    : kind === "deal" ? "Deals"
                                                        : "Messages"
                                        }
                                    >
                                        {rows.map((hit) => (
                                            <CommandItem
                                                key={`${hit.kind}-${hit.id}`}
                                                value={`${hit.kind}-${hit.id}-${hit.title}`}
                                                onSelect={() => runCommand(() => navigate(hit.href))}
                                            >
                                                <Icon className="mr-2 h-4 w-4" />
                                                <span className="flex-1 truncate">{hit.title}</span>
                                                <span className="ml-2 shrink-0 truncate text-micro text-ink-3">
                                                    {hit.detail}
                                                </span>
                                            </CommandItem>
                                        ))}
                                    </CommandGroup>
                                )
                            })}
                        </>
                    )}

                    {!searching && (
                        <>
                            <CommandGroup heading="Go to">
                                <CommandItem onSelect={() => runCommand(() => navigate("/pipeline"))}>
                                    <Building2 className="h-4 w-4" />
                                    <span>Pipeline</span>
                                </CommandItem>
                                <CommandItem onSelect={() => runCommand(() => navigate("/contacts"))}>
                                    <Users className="h-4 w-4" />
                                    <span>Contacts</span>
                                </CommandItem>
                                <CommandItem onSelect={() => runCommand(() => navigate("/inbox"))}>
                                    <InboxIcon className="mr-2 h-4 w-4" />
                                    <span>Inbox</span>
                                </CommandItem>
                            </CommandGroup>

                            <CommandSeparator />

                            <CommandGroup heading="Modules">
                                <CommandItem onSelect={() => runCommand(() => navigate("/"))}>
                                    <LayoutDashboard className="h-4 w-4" />
                                    <span>Dashboard</span>
                                </CommandItem>
                                <CommandItem onSelect={() => runCommand(() => navigate("/finance"))}>
                                    <Receipt className="h-4 w-4" />
                                    <span>Finance</span>
                                </CommandItem>
                                <CommandItem onSelect={() => runCommand(() => navigate("/inventory"))}>
                                    <Package className="h-4 w-4" />
                                    <span>Inventory</span>
                                </CommandItem>
                            </CommandGroup>
                        </>
                    )}
                </CommandList>
            </CommandDialog>
        </>
    )
}
