// src/components/settings/ModulesCard.tsx
/**
 * Which parts of the product this workspace uses.
 *
 * Two things matter on this screen. The list says what each module is, because
 * "Pipeline and deals" means nothing to somebody who has never used a CRM. And
 * a module that is off takes its screens and its endpoints with it, so the copy
 * says that plainly rather than pretending it is a display preference.
 *
 * The profiles exist because "which modules do you want" is a hard question
 * from an empty list and an easy one from a shape that already exists.
 */

import { useApplyModuleProfile, useModules, useUpdateModule } from '@/hooks/useModules';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { StatusPill } from '@/components/ui/status-pill';
import { errorMessage } from '@/lib/pagination';

export function ModulesCard() {
  const { data, isLoading, isError, error } = useModules();
  const update = useUpdateModule();
  const applyProfile = useApplyModuleProfile();

  return (
    <Card>
      <CardHeader>
        <CardTitle>Modules</CardTitle>
        <CardDescription>
          What this workspace uses. A module that is off is gone from the app and from the API,
          not just hidden: its screens answer 404.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        {isLoading ? (
          <p className="text-[13px] text-ink-3">Loading…</p>
        ) : isError ? (
          <p role="alert" className="text-[13px] text-risk">
            {/* Both halves: which thing failed, then why. The reader always
                returns a string, so a fallback after it could never appear - and
                "Couldn't reach the server" on a settings page does not say what
                could not be reached. */}
            The module list could not be read. {errorMessage(error)}
          </p>
        ) : (
          <ul className="divide-y divide-line">
            {(data?.modules ?? []).map((module) => (
              <li key={module.name} className="flex items-start justify-between gap-6 py-3">
                <div>
                  <div className="flex items-center gap-2">
                    <p className="text-[13px] font-medium text-ink">{module.label}</p>
                    <StatusPill tone={module.enabled ? 'positive' : 'neutral'}>
                      {module.enabled ? 'on' : 'off'}
                    </StatusPill>
                  </div>
                  <p className="mt-1 max-w-xl text-[12px] text-ink-3">{module.description}</p>
                </div>
                <Button
                  variant="outline"
                  size="sm"
                  disabled={update.isPending}
                  onClick={() => update.mutate({ module: module.name, enabled: !module.enabled })}
                >
                  {module.enabled ? 'Turn off' : 'Turn on'}
                </Button>
              </li>
            ))}
          </ul>
        )}

        <div className="flex flex-wrap items-center gap-2 border-t border-line pt-4">
          <p className="mr-2 text-[12px] text-ink-3">Start from a shape:</p>
          {(data?.profiles ?? []).map((profile) => (
            <Button
              key={profile.name}
              variant="outline"
              size="sm"
              disabled={applyProfile.isPending}
              title={profile.description}
              onClick={() => applyProfile.mutate(profile.name)}
            >
              {profile.label}
            </Button>
          ))}
        </div>
      </CardContent>
    </Card>
  );
}
