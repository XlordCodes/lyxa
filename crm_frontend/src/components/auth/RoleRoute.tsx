import { ReactNode } from 'react';
import { Navigate } from 'react-router-dom';
import { useAuth } from '@/contexts/AuthContext';

/**
 * A page only some roles may open.
 *
 * RoleGuard hides a control; this one is for a whole route, where hiding is not
 * enough: somebody who types the address would otherwise land on a page that
 * renders nothing, which reads as a broken product rather than as a refusal.
 * They go back to the dashboard instead, which is the page they can use.
 */
export function RoleRoute({
  children,
  allowedRoles,
}: {
  children: ReactNode;
  allowedRoles: string[];
}) {
  const { user } = useAuth();
  if (!user) return null;
  if (!user.role_name || !allowedRoles.includes(user.role_name)) {
    return <Navigate to="/" replace />;
  }
  return <>{children}</>;
}
