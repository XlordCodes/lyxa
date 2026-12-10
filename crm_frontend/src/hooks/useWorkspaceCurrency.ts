import { useAuth } from '@/contexts/AuthContext'

/**
 * The workspace's currency, in three letters.
 *
 * Deals and inventory prices carry no currency of their own, so they are shown
 * in this one. An invoice carries its own code and that code wins: it is a
 * document a customer keeps, and its currency is part of the document.
 *
 * The code travels on the signed-in user's profile (/auth/users/me) because
 * every role needs it and the tenant endpoint is admin-only. USD is the
 * fallback only for the moment before the profile has loaded, and it matches
 * the server-side default.
 */
export function useWorkspaceCurrency(): string {
  const { user } = useAuth()
  const code = typeof user?.workspace_currency === 'string' ? user.workspace_currency.trim().toUpperCase() : ''
  return code.length === 3 ? code : 'USD'
}
