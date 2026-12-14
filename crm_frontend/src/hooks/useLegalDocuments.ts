import { useQuery } from '@tanstack/react-query'
import api from '@/lib/api'

/** The documents a signup has to accept, and the version this deployment publishes. */
export interface LegalDocumentVersion {
    document: 'terms' | 'privacy'
    version: string
    published: boolean
}

export function useLegalDocuments() {
    return useQuery<LegalDocumentVersion[]>({
        queryKey: ['legal-documents'],
        queryFn: async (): Promise<LegalDocumentVersion[]> => {
            const response = await api.get<LegalDocumentVersion[]>('/legal/documents')
            return response.data
        },
        staleTime: 5 * 60 * 1000,
    })
}
