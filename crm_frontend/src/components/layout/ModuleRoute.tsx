// src/components/layout/ModuleRoute.tsx
/**
 * A route that only exists for a workspace that has its module.
 *
 * The server already answers 404 for a disabled module, so this is not the
 * security boundary; it is what keeps a stale bookmark or a typed URL from
 * landing on an error page for a screen the workspace has chosen not to have.
 * The redirect goes to the dashboard, which always exists.
 */

import { Navigate } from 'react-router-dom';
import { useModuleEnabled } from '@/hooks/useModules';

export function ModuleRoute({
  module,
  children,
}: {
  module: string;
  children: React.ReactNode;
}) {
  const enabled = useModuleEnabled(module);
  if (!enabled) {
    return <Navigate to="/" replace />;
  }
  return <>{children}</>;
}
