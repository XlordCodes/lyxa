import { Link } from 'react-router-dom';
import { DealOut } from '@/types/crm';
import { CircleDollarSign, Target, TrendingUp } from 'lucide-react';
import { formatMoney } from '@/lib/money';
import { useWorkspaceCurrency } from '@/hooks/useWorkspaceCurrency';

interface DealsKPIProps {
    deals: DealOut[];
    /** Rows matching on the server. When it exceeds the page, the cards say so. */
    total?: number;
}

export function DealsKPI({ deals, total }: DealsKPIProps) {
    // Every deal carries its own currency. Adding rupees to dollars would give a
    // figure with no unit, so when the rows on this page disagree the cards say
    // so instead of putting one symbol in front of the sum.
    const workspaceCurrency = useWorkspaceCurrency();
    const codes = new Set(
        deals.map((deal) => (deal.currency || workspaceCurrency).trim().toUpperCase()),
    );
    const mixed = codes.size > 1;
    const currency = mixed ? '' : (Array.from(codes)[0] ?? workspaceCurrency);
    const partial = total !== undefined && total > deals.length;
    const scope = partial ? ' (this page)' : '';
    const totalPipelineValueCents = deals.reduce((acc, deal) => acc + deal.value_cents, 0);
    const totalPipelineValueDollars = totalPipelineValueCents / 100;
    
    const count = deals.length;
    
    const averageSizeDollars = count > 0 ? totalPipelineValueDollars / count : 0;


    return (
        <div className="grid grid-cols-1 md:grid-cols-3 gap-6 mb-8">
            <div className="bg-panel rounded-md shadow-e1 p-6 flex flex-col justify-between border border-transparent">
                <div className="flex items-center gap-3 mb-2">
                    <div className="p-2 bg-accent-quiet rounded-sm text-accent-ink">
                        <CircleDollarSign className="w-5 h-5" />
                    </div>
                    <h3 className="text-sm font-medium text-ink-3">Total Pipeline Value{scope}</h3>
                </div>
                <div className="text-3xl font-semibold text-ink mt-2">
                    {mixed ? 'Mixed currencies' : formatMoney(totalPipelineValueDollars, currency)}
                </div>
            </div>

            <Link
                to="/deals"
                className="bg-panel rounded-md shadow-e1 p-6 flex flex-col justify-between border border-transparent transition-shadow hover:shadow-e2 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2"
                aria-label="Open the deals screen"
            >
                <div className="flex items-center gap-3 mb-2">
                    <div className="p-2 bg-positive-quiet rounded-sm text-positive">
                        <Target className="w-5 h-5" />
                    </div>
                    <h3 className="text-sm font-medium text-ink-3">Deals Won{scope}</h3>
                </div>
                <div className="text-3xl font-semibold text-ink mt-2">
                    {count}
                </div>
            </Link>

            <div className="bg-panel rounded-md shadow-e1 p-6 flex flex-col justify-between border border-transparent">
                <div className="flex items-center gap-3 mb-2">
                    <div className="p-2 bg-attention-quiet rounded-sm text-attention">
                        <TrendingUp className="w-5 h-5" />
                    </div>
                    <h3 className="text-sm font-medium text-ink-3">Average Deal Size{scope}</h3>
                </div>
                <div className="text-3xl font-semibold text-ink mt-2">
                    {mixed ? 'Mixed currencies' : formatMoney(averageSizeDollars, currency)}
                </div>
            </div>
        </div>
    );
}
