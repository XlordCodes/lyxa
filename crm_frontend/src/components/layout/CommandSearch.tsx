import { useState, useEffect } from "react"
import { useNavigate } from "react-router-dom"
import { Users, Building2, Package, Inbox as InboxIcon, Receipt, LayoutDashboard, Search } from "lucide-react"
import {
    CommandDialog,
    CommandEmpty,
    CommandGroup,
    CommandInput,
    CommandItem,
    CommandList,
    CommandSeparator,
} from "@/components/ui/command"

export function CommandSearch() {
    const [open, setOpen] = useState(false)
    const navigate = useNavigate()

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

    const runCommand = (command: () => void) => {
        setOpen(false)
        command()
    }

    return (
        <>
            <button
                onClick={() => setOpen(true)}
                aria-label="Search contacts, deals, or ask Northstar"
                className="group flex h-[30px] w-full items-center gap-2 rounded-sm border border-line bg-panel px-2 text-body text-ink-3 transition-colors duration-1 ease-standard hover:border-line-strong hover:text-ink-2 focus-visible:border-accent"
            >
                <Search className="size-3.5 shrink-0" strokeWidth={1.5} />
                <span className="flex-1 truncate text-left">Search contacts, deals, or ask Northstar</span>
                <kbd className="rounded-xs border border-line bg-sunken px-1 py-[3px] font-mono text-[10px] leading-none text-ink-3">
                    ⌘K
                </kbd>
            </button>
            <CommandDialog open={open} onOpenChange={setOpen}>
                <CommandInput placeholder="Type a command or search..." />
                <CommandList>
                    <CommandEmpty>No results found.</CommandEmpty>
                    
                    <CommandGroup heading="Suggestions">
                        <CommandItem onSelect={() => runCommand(() => navigate("/pipeline"))}>
                            <Building2 className="mr-2 h-4 w-4" />
                            <span>Pipeline</span>
                        </CommandItem>
                        <CommandItem onSelect={() => runCommand(() => navigate("/contacts"))}>
                            <Users className="mr-2 h-4 w-4" />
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
                            <LayoutDashboard className="mr-2 h-4 w-4" />
                            <span>Dashboard</span>
                        </CommandItem>
                        <CommandItem onSelect={() => runCommand(() => navigate("/finance"))}>
                            <Receipt className="mr-2 h-4 w-4" />
                            <span>Finance</span>
                        </CommandItem>
                        <CommandItem onSelect={() => runCommand(() => navigate("/inventory"))}>
                            <Package className="mr-2 h-4 w-4" />
                            <span>Inventory</span>
                        </CommandItem>
                    </CommandGroup>
                </CommandList>
            </CommandDialog>
        </>
    )
}
