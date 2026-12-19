import { useMutation, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import api from '@/lib/api';
import { ProductCreate, ProductResponse } from '@/types/inventory';
import { errorMessage } from '@/lib/pagination';

function extractErrorMessage(error: unknown): string {
    // The shared reader, not a private one: it knows the app's error envelope
    // ({error: {message}}), the field list a 422 carries, and the difference
    // between a timeout and a refusal. The private copy here read only `detail`,
    // so a 400 from an envelope route surfaced as "Request failed with status
    // code 400" - axios's words instead of the server's sentence.
    return errorMessage(error);
}

interface ProductContext {
    previousProducts: ProductResponse[] | undefined;
}

export function useCreateProduct() {
    const queryClient = useQueryClient();

    return useMutation<ProductResponse, Error, ProductCreate, ProductContext>({
        mutationFn: async (data: ProductCreate): Promise<ProductResponse> => {
            const response = await api.post<ProductResponse>('/inventory/products', data);
            return response.data;
        },

        onMutate: async (newProduct) => {
            await queryClient.cancelQueries({ queryKey: ['products'] });

            const previousProducts = queryClient.getQueryData<ProductResponse[]>(['products', 0, 100]);

            if (previousProducts) {
                const optimistic: ProductResponse = {
                    id: -Date.now(),
                    tenant_id: 0,
                    sku: newProduct.sku,
                    name: newProduct.name,
                    description: newProduct.description ?? null,
                    price: newProduct.price,
                    reorder_point: newProduct.reorder_point ?? 10,
                    stock: 0, // Freshly created products have 0 stock
                    created_at: new Date().toISOString(),
                };
                queryClient.setQueryData<ProductResponse[]>(
                    ['products', 0, 100],
                    [optimistic, ...previousProducts]
                );
            }

            return { previousProducts };
        },

        onError: (error, _variables, context) => {
            if (context?.previousProducts) {
                queryClient.setQueryData(['products', 0, 100], context.previousProducts);
            }
            toast.error(extractErrorMessage(error));
        },

        onSuccess: () => {
            toast.success('Product created');
        },

        onSettled: () => {
            queryClient.invalidateQueries({ queryKey: ['products'] });
        },
    });
}
