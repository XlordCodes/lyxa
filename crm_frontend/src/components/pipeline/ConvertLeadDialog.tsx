import { useCallback, useEffect, useState } from "react"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import api from "@/lib/api"
import { LeadOut } from "@/types/crm"
import { Button } from "@/components/ui/button"
import {
    Dialog,
    DialogContent,
    DialogDescription,
    DialogFooter,
    DialogHeader,
    DialogTitle,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"

interface ConvertLeadDialogProps {
    /**
     * The lead to convert, or null when the dialog is closed. One dialog serves
     * the board and the list, so converting works the same from both and from
     * the keyboard, not only by dragging a card onto a lane.
     */
    lead: LeadOut | null
    onClose: () => void
}

/**
 * Converting a lead is how every deal is born, so it cannot be a gesture only a
 * pointer can make. The card and the row both open this.
 */
export function ConvertLeadDialog({ lead, onClose }: ConvertLeadDialogProps) {
    const queryClient = useQueryClient()
    const [dealValue, setDealValue] = useState("")

    useEffect(() => {
        if (!lead) setDealValue("")
    }, [lead])

    const convertDealMutation = useMutation<unknown, Error, { id: number; valueCents: number }>({
        mutationFn: async ({ id, valueCents }) => {
            const response = await api.post(`/leads/${id}/convert?value_cents=${valueCents}`)
            return response.data
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ["leads"] })
            toast.success("Lead converted to deal successfully")
            onClose()
        },
        onError: () => {
            toast.error("Failed to convert lead")
        },
    })

    const handleSubmit = useCallback(
        (e: React.FormEvent) => {
            e.preventDefault()
            if (!lead || !dealValue) return
            convertDealMutation.mutate({
                id: lead.id,
                valueCents: Math.round(parseFloat(dealValue) * 100),
            })
        },
        [lead, dealValue, convertDealMutation]
    )

    return (
        <Dialog open={lead !== null} onOpenChange={open => { if (!open) onClose() }}>
            <DialogContent className="bg-panel border-none shadow-e2 sm:max-w-md rounded-md">
                <form onSubmit={handleSubmit}>
                    <DialogHeader className="space-y-3">
                        <DialogTitle className="text-xl font-semibold text-ink">Convert Lead</DialogTitle>
                        <DialogDescription className="text-ink-3 text-sm">
                            Convert <span className="font-medium text-ink">{lead?.name}</span> into an active
                            deal. Please enter the expected deal value.
                        </DialogDescription>
                    </DialogHeader>
                    <div className="py-6">
                        <Label htmlFor="deal-value" className="text-ink-2 text-sm font-medium mb-2 block">
                            Deal Value ($)
                        </Label>
                        <Input
                            id="deal-value"
                            type="number"
                            step="0.01"
                            min="0"
                            value={dealValue}
                            onChange={e => setDealValue(e.target.value)}
                            placeholder="e.g. 5000"
                            required
                            autoFocus
                            className="bg-panel border-line h-11 rounded-md shadow-none px-4 focus-visible:ring-1 focus-visible:ring-slate-900"
                        />
                    </div>
                    <DialogFooter className="gap-2 sm:gap-0">
                        <Button type="button" variant="ghost" onClick={onClose} className="rounded-md h-10">
                            Cancel
                        </Button>
                        <Button
                            type="submit"
                            disabled={convertDealMutation.isPending || !dealValue}
                            className="bg-ink hover:bg-slate-800 text-white rounded-md shadow-none h-10"
                        >
                            {convertDealMutation.isPending ? "Saving..." : "Convert"}
                        </Button>
                    </DialogFooter>
                </form>
            </DialogContent>
        </Dialog>
    )
}
