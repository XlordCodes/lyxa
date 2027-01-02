import { ReactNode } from 'react';
import { useAuth } from '@/hooks/useAuth';
import { Role, roleAllows } from '@/lib/roles';

interface RoleGuardProps {
    children: ReactNode;
    allowedRoles: string[];
}

/**
 * What the signed-in person may see, by the same rule the API uses.
 *
 * The comparison goes through `roleAllows` rather than `allowedRoles.includes`:
 * a role name that arrives as "Admin" or "ADMIN" used to fail a case-sensitive
 * check and hide the screen from an administrator, and a role this build does not
 * know is a reader rather than nobody.
 */
export function RoleGuard({ children, allowedRoles }: RoleGuardProps) {
    const { user } = useAuth();

    if (!user) return null;

    if (!roleAllows(user.role_name, allowedRoles as Role[])) return null;

    return <>{children}</>;
}
