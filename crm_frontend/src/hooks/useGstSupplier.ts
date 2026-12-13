import { useQuery } from '@tanstack/react-query';
import api from '@/lib/api';

export interface GstSupplier {
    legal_name: string | null;
    gstin: string | null;
    state_code: string | null;
    address_line1: string | null;
    address_line2: string | null;
    city: string | null;
    postal_code: string | null;
}

/** The workspace's own tax identity, which an issued invoice prints. */
export function useGstSupplier() {
    return useQuery<GstSupplier>({
        queryKey: ['gst-supplier'],
        queryFn: async (): Promise<GstSupplier> => {
            const response = await api.get<GstSupplier>('/finance/gst/supplier');
            return response.data;
        },
        staleTime: 5 * 60_000,
    });
}
