import { useState } from "react"
import { useProducts } from "@/hooks/useProducts"
import { useCanWrite } from "@/hooks/useCanWrite"
import { DEFAULT_PAGE_SIZE } from "@/lib/pagination"
import { ListState } from "@/components/ui/list-state"
import { Pagination } from "@/components/ui/pagination"
import { useCreateProduct } from "@/hooks/useCreateProduct"
import { useAdjustStock } from "@/hooks/useAdjustStock"
import { errorMessage } from "@/lib/pagination"
import { toast } from "sonner"
import { useWorkspaceCurrency } from "@/hooks/useWorkspaceCurrency"
import { formatMoney } from "@/lib/money"
import { ProductCreate } from "@/types/inventory"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { PackagePlus, SlidersHorizontal } from "lucide-react"
import {
    Dialog,
    DialogContent,
    DialogDescription,
    DialogFooter,
    DialogHeader,
    DialogTitle,
} from "@/components/ui/dialog"
import {
    Sheet,
    SheetContent,
    SheetDescription,
    SheetHeader,
    SheetTitle,
    SheetTrigger,
} from "@/components/ui/sheet"

export function Inventory() {
    const [page, setPage] = useState(1)
    const [pageSize, setPageSize] = useState(DEFAULT_PAGE_SIZE)
    const { data, isLoading, isError, error, isFetching, refetch } = useProducts(page, pageSize)
    const products = data?.items ?? []
    const total = data?.total ?? 0
    const status = isLoading ? 'loading' : isError ? 'error' : products.length === 0 ? 'empty' : 'ready'
    const createProduct = useCreateProduct()
    const adjustStock = useAdjustStock()
    // The product whose stock is being moved, and the three fields the server
    // needs: a non-zero quantity, a reason, and an optional reference such as a
    // purchase order. A negative quantity takes stock out.
    const [adjusting, setAdjusting] = useState<{ id: number; name: string; stock: number } | null>(null)
    // Adding a product and moving stock are writes; a viewer is offered neither.
    const canWrite = useCanWrite()
    const [adjustQty, setAdjustQty] = useState("")
    const [adjustReason, setAdjustReason] = useState("")
    const [adjustReference, setAdjustReference] = useState("")
    const [adjustError, setAdjustError] = useState<string | null>(null)
    // Inventory prices carry no currency of their own: they are in the
    // workspace's currency.
    const currency = useWorkspaceCurrency()

    const [isSheetOpen, setIsSheetOpen] = useState(false)
    const [sku, setSku] = useState("")
    const [name, setName] = useState("")
    const [description, setDescription] = useState("")
    const [price, setPrice] = useState("")
    const [reorderPoint, setReorderPoint] = useState("10")

    const handleSubmit = async (e: React.FormEvent) => {
        e.preventDefault()

        const data: ProductCreate = {
            sku,
            name,
            description: description.trim() || undefined,
            price: Number(price),
            reorder_point: Number(reorderPoint)
        }

        try {
            await createProduct.mutateAsync(data)
            setIsSheetOpen(false)
            setSku("")
            setName("")
            setDescription("")
            setPrice("")
            setReorderPoint("10")
        } catch {
            // Handled globally by the hook's onError
        }
    }

    const formatCurrency = (amount: number) => formatMoney(amount, currency)

    const closeAdjust = () => {
        setAdjusting(null)
        setAdjustQty("")
        setAdjustReason("")
        setAdjustReference("")
        setAdjustError(null)
    }

    const submitAdjust = () => {
        if (!adjusting || adjustStock.isPending) return
        const qty = Number(adjustQty)
        if (!Number.isInteger(qty) || qty === 0) {
            setAdjustError("Enter a whole number. Positive adds stock, negative takes it out.")
            return
        }
        adjustStock.mutate(
            {
                product_id: adjusting.id,
                qty,
                reason: adjustReason.trim(),
                ...(adjustReference.trim() ? { reference_id: adjustReference.trim() } : {}),
            },
            {
                onSuccess: () => {
                    toast.success(`${adjusting.name}: ${qty > 0 ? "+" : ""}${qty} on the stock ledger.`)
                    closeAdjust()
                },
                onError: (error: unknown) => setAdjustError(errorMessage(error) || "Not adjusted. The server refused it."),
            },
        )
    }

    return (
        <div className="p-8 max-w-7xl mx-auto w-full">
            <div className="flex justify-between items-end mb-8">
                <div>
                    <h1 className="text-2xl font-bold text-ink tracking-tight mb-2">Inventory</h1>
                    <p className="text-ink-3 text-[13px] font-medium tracking-tight">Manage your product catalog and stock levels.</p>
                </div>
                <Sheet open={isSheetOpen} onOpenChange={setIsSheetOpen}>
                    {canWrite ? (
                    <SheetTrigger asChild>
                        <Button className="bg-ink hover:bg-ink/90 text-white rounded-md shadow-e1 h-9 px-4 text-[13px] font-medium tracking-tight">
                            <PackagePlus className="w-4 h-4" />
                            New Product
                        </Button>
                    </SheetTrigger>
                    ) : null}
                    <SheetContent className="p-6 overflow-y-auto sm:max-w-md">
                        <SheetHeader>
                            <SheetTitle className="text-ink font-semibold tracking-tight">New Product</SheetTitle>
                            <SheetDescription className="text-ink-3 text-[13px] tracking-tight">
                                New product, starting with no stock
                            </SheetDescription>
                        </SheetHeader>
                        <form onSubmit={handleSubmit} className="mt-6 space-y-4">
                            <div className="space-y-2">
                                <Label className="text-[13px] font-medium text-ink">Name *</Label>
                                <Input required value={name} onChange={e => setName(e.target.value)} className="h-9 border-line-strong focus-visible:ring-zinc-900 text-[13px]" />
                            </div>
                            <div className="space-y-2">
                                <Label className="text-[13px] font-medium text-ink">SKU *</Label>
                                <Input required value={sku} onChange={e => setSku(e.target.value)} className="h-9 border-line-strong focus-visible:ring-zinc-900 text-[13px]" />
                            </div>
                            <div className="space-y-2">
                                <Label className="text-[13px] font-medium text-ink">Description</Label>
                                <Input value={description} onChange={e => setDescription(e.target.value)} className="h-9 border-line-strong focus-visible:ring-zinc-900 text-[13px]" />
                            </div>
                            <div className="grid grid-cols-2 gap-4">
                                <div className="space-y-2">
                                    <Label className="text-[13px] font-medium text-ink">Price ($) *</Label>
                                    <Input required type="number" step="0.01" min="0" value={price} onChange={e => setPrice(e.target.value)} className="h-9 border-line-strong focus-visible:ring-zinc-900 text-[13px]" />
                                </div>
                                <div className="space-y-2">
                                    <Label className="text-[13px] font-medium text-ink">Reorder Point</Label>
                                    <Input required type="number" min="0" value={reorderPoint} onChange={e => setReorderPoint(e.target.value)} className="h-9 border-line-strong focus-visible:ring-zinc-900 text-[13px]" />
                                </div>
                            </div>
                            
                            <Button disabled={createProduct.isPending} type="submit" className="w-full mt-4 bg-ink hover:bg-ink/90 text-white shadow-e1 font-medium tracking-tight">
                                {createProduct.isPending ? "Creating..." : "Save Product"}
                            </Button>
                        </form>
                    </SheetContent>
                </Sheet>
            </div>

            <div className="flex flex-col overflow-hidden rounded-md border border-line bg-panel shadow-e1">
                <ListState
                    status={status}
                    noun="products"
                    error={error}
                    onRetry={() => refetch()}
                    retrying={isFetching}
                    rows={6}
                    className="flex-1 justify-center"
                    emptyTitle="No products yet"
                    emptyBody="Products you stock appear here, with their price, SKU and stock level."
                    emptyAction={
                        canWrite ? (
                            <Button variant="outline" size="sm" onClick={() => setIsSheetOpen(true)}>
                                Add your first product
                            </Button>
                        ) : null
                    }
                >
                {/* The five columns need about 560px and the card is 344 at 640, so the

                    stock and the adjust action were drawn past the card edge and clipped

                    with no way to reach them. The wrapper scrolls instead of the page. */}
                <div className="overflow-x-auto">
                <table className="w-full text-left border-collapse">
                    <thead>
                        <tr className="bg-panel-alt border-b border-line">
                            <th scope="col" className="px-6 py-4 text-[12px] font-semibold text-ink tracking-tight">PRODUCT</th>
                            <th scope="col" className="px-6 py-4 text-[12px] font-semibold text-ink tracking-tight">SKU</th>
                            <th scope="col" className="px-6 py-4 text-[12px] font-semibold text-ink tracking-tight">PRICE</th>
                            <th scope="col" className="px-6 py-4 text-[12px] font-semibold text-ink tracking-tight">STOCK</th>
                            <th scope="col" className="px-6 py-4 text-right text-[12px] font-semibold text-ink tracking-tight">ADJUST</th>
                        </tr>
                    </thead>
                    <tbody className="divide-y divide-zinc-100">
                        {products.map((product) => {
                                const isLowStock = product.stock <= product.reorder_point
                                return (
                                    <tr key={product.id} className="hover:bg-panel-alt transition-colors">
                                        <td className="px-6 py-4">
                                            <p className="text-[14px] font-medium text-ink">{product.name}</p>
                                            {product.description && (
                                                <p className="text-[12px] text-ink-3 mt-0.5 max-w-xs truncate">{product.description}</p>
                                            )}
                                        </td>
                                        <td className="px-6 py-4 text-[13px] text-ink-3">{product.sku}</td>
                                        <td className="px-6 py-4 text-[13px] font-medium text-ink">{formatCurrency(product.price)}</td>
                                        <td className="px-6 py-4">
                                            <div className="flex items-center gap-2">
                                                <span className={`inline-flex items-center px-2 py-0.5 rounded-full text-[12px] font-medium
                                                    ${isLowStock ? 'bg-risk-quiet text-risk' : 'bg-sunken text-ink'}`}>
                                                    {product.stock}
                                                </span>
                                                {isLowStock && <span className="text-[11px] text-red-500 font-semibold">Low</span>}
                                            </div>
                                        </td>
                                        <td className="px-6 py-4 text-right">
                                            {canWrite ? (
                                            <Button
                                                variant="ghost"
                                                size="sm"
                                                className="h-7 px-2 text-[12px] text-ink-3 hover:text-ink"
                                                aria-label={`Adjust stock for ${product.name}`}
                                                onClick={() => {
                                                    setAdjusting({ id: product.id, name: product.name, stock: product.stock })
                                                    setAdjustQty("")
                                                    setAdjustReason("")
                                                    setAdjustReference("")
                                                    setAdjustError(null)
                                                }}
                                            >
                                                <SlidersHorizontal className="w-3.5 h-3.5" aria-hidden="true" />
                                                Adjust
                                            </Button>
                                            ) : null}
                                        </td>
                                    </tr>
                                )
                            })}
                    </tbody>
                </table>
                </div>
                </ListState>
                {!isError && total > 0 ? (
                    <Pagination
                        page={page}
                        pageSize={pageSize}
                        total={total}
                        noun="products"
                        onPageChange={setPage}
                        onPageSizeChange={(size) => { setPageSize(size); setPage(1) }}
                        isLoading={isFetching}
                    />
                ) : null}
            </div>

            {/* Stock moves in and out by hand: restocks, damage, a correction
                after a count. The server already wrote the audit entry and raised
                the low-stock event; the only thing missing was a way to ask. */}
            <Dialog open={!!adjusting} onOpenChange={(open) => (open ? null : closeAdjust())}>
                <DialogContent className="sm:max-w-[420px]">
                    <DialogHeader>
                        <DialogTitle>Adjust stock</DialogTitle>
                        <DialogDescription>
                            {adjusting
                                ? `${adjusting.name}, ${adjusting.stock} in stock now. Positive adds, negative takes out.`
                                : null}
                        </DialogDescription>
                    </DialogHeader>
                    <form
                        onSubmit={(event) => {
                            event.preventDefault()
                            submitAdjust()
                        }}
                    >
                        <div className="space-y-3 py-4">
                            <div className="space-y-1">
                                <Label htmlFor="adjust-qty">Quantity</Label>
                                <Input
                                    id="adjust-qty"
                                    type="number"
                                    step="1"
                                    value={adjustQty}
                                    onChange={(event) => setAdjustQty(event.target.value)}
                                    placeholder="12 or -3"
                                    className="h-9"
                                />
                            </div>
                            <div className="space-y-1">
                                <Label htmlFor="adjust-reason">Reason</Label>
                                <Input
                                    id="adjust-reason"
                                    value={adjustReason}
                                    onChange={(event) => setAdjustReason(event.target.value)}
                                    placeholder="Restock, damage, stock count correction"
                                    className="h-9"
                                    maxLength={120}
                                />
                            </div>
                            <div className="space-y-1">
                                <Label htmlFor="adjust-reference">Reference (optional)</Label>
                                <Input
                                    id="adjust-reference"
                                    value={adjustReference}
                                    onChange={(event) => setAdjustReference(event.target.value)}
                                    placeholder="PO-500"
                                    className="h-9"
                                />
                            </div>
                            <p className="text-micro text-ink-3">
                                Written to the audit trail with your name on it.
                            </p>
                            {adjustError ? (
                                <p role="alert" className="rounded-sm border border-risk/30 bg-risk-quiet px-2.5 py-2 text-body text-ink">
                                    {adjustError}
                                </p>
                            ) : null}
                        </div>
                        <DialogFooter className="gap-2">
                            <Button type="button" variant="ghost" onClick={closeAdjust}>
                                Cancel
                            </Button>
                            <Button
                                type="submit"
                                disabled={adjustStock.isPending || !adjustQty.trim() || adjustReason.trim().length < 3}
                            >
                                {adjustStock.isPending ? "Adjusting..." : "Adjust stock"}
                            </Button>
                        </DialogFooter>
                    </form>
                </DialogContent>
            </Dialog>
        </div>
    )
}
