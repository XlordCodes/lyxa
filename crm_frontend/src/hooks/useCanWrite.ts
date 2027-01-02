// src/hooks/useCanWrite.ts
/**
 * Whether the signed-in person may write at all.
 *
 * The API is the authority - `require_member()` on every write route - but a
 * viewer who is shown a Convert button, a Launch button or a delete control has
 * been told the product will do something it then refuses. Hiding the control is
 * not security, it is honesty: the refusal still happens on the server, and this
 * only stops the screen from offering what the server will not do.
 *
 * `roleAllows` is the same rule the API's role check encodes, and it treats an
 * unknown role name as a reader, because a workspace created before the three
 * roles existed can still hold one.
 */
import { useAuth } from '@/hooks/useAuth'
import { WRITERS, roleAllows } from '@/lib/roles'

export function useCanWrite(): boolean {
  const { user } = useAuth()
  return roleAllows(user?.role_name, WRITERS)
}
