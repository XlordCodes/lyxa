import { useState } from 'react';
import { toast } from 'sonner';

import { PriceBookItem, useAddPrice, usePriceBook, useRemovePrice } from '@/hooks/usePriceBook';
import { errorMessage } from '@/lib/pagination';
import { ListState } from '@/components/ui/list-state';
import { Button } from '@/components/ui/button';
import { Card, CardContent } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';

/**
 * What this workspace sells, and what it charges.
 *
 * The list exists because a price typed on a quote was the only record of it: the
 * same service was a different number on the next quote, and nothing noticed. An
 * item here is what a quote or invoice line names instead.
 */
export default function PriceBook() {
    const prices = usePriceBook();
    const add = useAddPrice();
    const remove = useRemovePrice();

    const [name, setName] = useState('');
    const [sku, setSku] = useState('');
    const [price, setPrice] = useState('');
    const [rate, setRate] = useState('0');
    const [unit, setUnit] = useState('');
    const [hsn, setHsn] = useState('');

    const rows = (prices.data ?? []) as PriceBookItem[];
    const status = prices.isLoading
        ? 'loading'
        : prices.isError
          ? 'error'
          : rows.length === 0
            ? 'empty'
            : 'ready';

    const onAdd = () => {
        add.mutate(
            {
                name,
                sku: sku || null,
                unit_price: price,
                tax_rate_bp: Number(rate) || 0,
                unit: unit || null,
                hsn_sac: hsn || null,
            },
            {
                onSuccess: () => {
                    toast.success('Price added');
                    setName('');
                    setSku('');
                    setPrice('');
                    setRate('0');
                    setUnit('');
                    setHsn('');
                },
                onError: (error) => toast.error(errorMessage(error) || 'The price was not added'),
            },
        );
    };

    const onRemove = (id: number) => {
        remove.mutate(id, {
            onSuccess: () => toast.success('Removed, and quotes already written keep their price'),
            onError: (error) => toast.error(errorMessage(error) || 'The price was not removed'),
        });
    };

    return (
        <div className="px-8 pt-8 animate-in fade-in duration-500">
            <h1 className="mb-2 text-2xl font-bold tracking-tight text-ink">Price book</h1>
            <p className="mb-6 text-[13px] font-medium text-ink-3">
                What you sell and what you charge, so a quote line can name it instead of retyping a price
            </p>

            <Card className="mb-6 border-line bg-panel py-0 shadow-e1">
                <CardContent className="grid gap-3 p-4 sm:grid-cols-6 sm:items-end">
                    <div className="sm:col-span-2">
                        <Label htmlFor="price-name" className="text-micro text-ink-3">
                            Name
                        </Label>
                        <Input
                            id="price-name"
                            className="h-9 border-line-strong text-[13px]"
                            value={name}
                            onChange={(event) => setName(event.target.value)}
                            placeholder="Offset printing"
                        />
                    </div>
                    <div>
                        <Label htmlFor="price-sku" className="text-micro text-ink-3">
                            Code
                        </Label>
                        <Input
                            id="price-sku"
                            className="h-9 border-line-strong text-[13px]"
                            value={sku}
                            onChange={(event) => setSku(event.target.value)}
                            placeholder="PRINT-4C"
                        />
                    </div>
                    <div>
                        <Label htmlFor="price-amount" className="text-micro text-ink-3">
                            Price
                        </Label>
                        <Input
                            id="price-amount"
                            className="h-9 border-line-strong text-[13px]"
                            value={price}
                            onChange={(event) => setPrice(event.target.value)}
                            placeholder="12.50"
                        />
                    </div>
                    <div>
                        <Label htmlFor="price-rate" className="text-micro text-ink-3">
                            Tax basis points
                        </Label>
                        <Input
                            id="price-rate"
                            className="h-9 border-line-strong text-[13px]"
                            value={rate}
                            onChange={(event) => setRate(event.target.value)}
                            placeholder="1200"
                        />
                    </div>
                    <Button
                        className="h-9"
                        disabled={add.isPending || !name.trim() || !price.trim()}
                        onClick={onAdd}
                        aria-label="Add the price"
                    >
                        Add price
                    </Button>
                    <div className="sm:col-span-2">
                        <Label htmlFor="price-unit" className="text-micro text-ink-3">
                            Unit
                        </Label>
                        <Input
                            id="price-unit"
                            className="h-9 border-line-strong text-[13px]"
                            value={unit}
                            onChange={(event) => setUnit(event.target.value)}
                            placeholder="SHT"
                        />
                    </div>
                    <div>
                        <Label htmlFor="price-hsn" className="text-micro text-ink-3">
                            HSN or SAC
                        </Label>
                        <Input
                            id="price-hsn"
                            className="h-9 border-line-strong text-[13px]"
                            value={hsn}
                            onChange={(event) => setHsn(event.target.value)}
                            placeholder="4911"
                        />
                    </div>
                </CardContent>
            </Card>

            {status !== 'ready' ? (
                <ListState
                    status={status}
                    noun="prices"
                    error={prices.error}
                    onRetry={() => prices.refetch()}
                    retrying={prices.isFetching}
                    emptyTitle="Nothing in the price book"
                    emptyBody="Add what you sell and a quote line can name it."
                />
            ) : (
                <ul className="flex flex-col gap-2">
                    {rows.map((item) => (
                        <li key={item.id}>
                            <Card className="border-line bg-panel py-0 shadow-e1">
                                <CardContent className="flex items-center justify-between p-3">
                                    <div>
                                        <p className="text-body font-medium text-ink">{item.name}</p>
                                        <p className="mt-0.5 text-micro text-ink-3">
                                            {[item.sku, item.unit_price, `${item.tax_rate_bp} bp`, item.unit, item.hsn_sac]
                                                .filter(Boolean)
                                                .join(' · ')}
                                        </p>
                                    </div>
                                    <Button
                                        size="sm"
                                        variant="ghost"
                                        className="h-7"
                                        disabled={remove.isPending}
                                        onClick={() => onRemove(item.id)}
                                        aria-label={`Remove ${item.name}`}
                                    >
                                        Remove
                                    </Button>
                                </CardContent>
                            </Card>
                        </li>
                    ))}
                </ul>
            )}
        </div>
    );
}
