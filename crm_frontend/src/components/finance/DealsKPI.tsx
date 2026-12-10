import { DealOut } from '@/types/crm';
import { CircleDollarSign, Target, TrendingUp } from 'lucide-react';

interface DealsKPIProps {
    deals: DealOut[];
}

export function DealsKPI({ deals }: DealsKPIProps) {
    const totalPipelineValueCents = deals.reduce((acc, deal) => acc + deal.value_cents, 0);
    const totalPipelineValueDollars = totalPipelineValueCents / 100;
    
    const count = deals.length;
    
    const averageSizeDollars = count > 0 ? totalPipelineValueDollars / count : 0;

    const formatMoney = (val: number) => {
        return new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' }).format(val);
    };

    return (
        <div className="grid grid-cols-1 md:grid-cols-3 gap-6 mb-8">
            <div className="bg-panel rounded-md shadow-e1 p-6 flex flex-col justify-between border border-transparent">
                <div className="flex items-center gap-3 mb-2">
                    <div className="p-2 bg-accent-quiet rounded-sm text-accent-ink">
                        <CircleDollarSign className="w-5 h-5" />
                    </div>
                    <h3 className="text-sm font-medium text-ink-3">Total Pipeline Value</h3>
                </div>
                <div className="text-3xl font-semibold text-ink mt-2">
                    {formatMoney(totalPipelineValueDollars)}
                </div>
            </div>

            <div className="bg-panel rounded-md shadow-e1 p-6 flex flex-col justify-between border border-transparent">
                <div className="flex items-center gap-3 mb-2">
                    <div className="p-2 bg-positive-quiet rounded-sm text-positive">
                        <Target className="w-5 h-5" />
                    </div>
                    <h3 className="text-sm font-medium text-ink-3">Total Deals Won</h3>
                </div>
                <div className="text-3xl font-semibold text-ink mt-2">
                    {count}
                </div>
            </div>

            <div className="bg-panel rounded-md shadow-e1 p-6 flex flex-col justify-between border border-transparent">
                <div className="flex items-center gap-3 mb-2">
                    <div className="p-2 bg-attention-quiet rounded-sm text-attention">
                        <TrendingUp className="w-5 h-5" />
                    </div>
                    <h3 className="text-sm font-medium text-ink-3">Average Deal Size</h3>
                </div>
                <div className="text-3xl font-semibold text-ink mt-2">
                    {formatMoney(averageSizeDollars)}
                </div>
            </div>
        </div>
    );
}
