import { useAuth } from '@/hooks/useAuth'

/**
 * The workspace's currency, in three letters.
 *
 * What a screen falls back to when the record itself has no code, and what a
 * new record is written in. Invoices and deals carry their own code and that
 * code wins: it is part of the record a customer keeps, so a later change to
 * the workspace's currency does not restate it. Inventory prices are still
 * shown in this one.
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
