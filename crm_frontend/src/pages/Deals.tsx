import { useState } from 'react';
import { useDeals } from '@/hooks/useDeals';
import { DEFAULT_PAGE_SIZE } from '@/lib/pagination';
import { ListState } from '@/components/ui/list-state';
import { Pagination } from '@/components/ui/pagination';
import { DealsKPI } from '@/components/finance/DealsKPI';
import { DealsTable } from '@/components/finance/DealsTable';

export function Deals() {
    const [page, setPage] = useState(1);
    const [pageSize, setPageSize] = useState(DEFAULT_PAGE_SIZE);
    const { data, isLoading, isError, error, isFetching, refetch } = useDeals(page, pageSize);

    const deals = data?.items ?? [];
    const total = data?.total ?? 0;
    const status = isLoading ? 'loading' : isError ? 'error' : deals.length === 0 ? 'empty' : 'ready';

    return (
        <div className="flex-1 space-y-8 max-w-7xl mx-auto w-full px-8 py-8">
            <div className="flex items-center justify-between mb-2">
                <div>
                    <h1 className="text-2xl font-semibold text-ink tracking-tight">Finance &amp; Deals</h1>
                    <p className="text-sm text-ink-3 mt-1">Track your won pipeline revenue and closed deals.</p>
                </div>
            </div>

            <ListState
                status={status}
                noun="deals"
                error={error}
                onRetry={() => refetch()}
                retrying={isFetching}
                rows={6}
                    className="flex-1 justify-center"
                emptyTitle="No deals yet"
                emptyBody="A deal appears here when you convert a lead from the pipeline."
            >
                <div className="space-y-0 rounded-md border border-line bg-panel shadow-e1">
                    <DealsKPI deals={deals} total={total} />
                    <DealsTable deals={deals} />
                    <Pagination
                        page={page}
                        pageSize={pageSize}
                        total={total}
                        noun="deals"
                        onPageChange={setPage}
                        onPageSizeChange={(size) => { setPageSize(size); setPage(1); }}
                        isLoading={isFetching}
                    />
                </div>
            </ListState>
        </div>
    );
}
