import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from '@/components/ui/card'
import { ListState } from '@/components/ui/list-state'
import { useEndOtherSessions, useEndSession, useSessions, type DeviceSession } from '@/hooks/useSessions'
import { formatDateTime } from '@/lib/dates'

/*
  Where you are signed in.

  A device in this list is a row the server keeps, and End session ends that row:
  the token stops working on its next request, on that device, without touching
  the others and without changing the password. The device name is read from the
  browser's own user agent for the person to recognise; it is never trusted for
  a decision.
*/

function deviceName(userAgent: string | null): string {
  if (!userAgent) return 'Unknown device'
  const browser =
    /Edg\//.test(userAgent) ? 'Edge'
    : /OPR\//.test(userAgent) ? 'Opera'
    : /Firefox\//.test(userAgent) ? 'Firefox'
    : /Chrome\//.test(userAgent) ? 'Chrome'
    : /Safari\//.test(userAgent) ? 'Safari'
    : 'Browser'
  const system =
    /iPhone|iPad|iPod/.test(userAgent) ? 'iOS'
    : /Android/.test(userAgent) ? 'Android'
    : /Mac OS X/.test(userAgent) ? 'macOS'
    : /Windows/.test(userAgent) ? 'Windows'
    : /Linux/.test(userAgent) ? 'Linux'
    : ''
  return system ? `${browser} on ${system}` : browser
}

function when(session: DeviceSession): string {
  if (session.revoked_at) return `ended ${formatDateTime(session.revoked_at)}`
  if (session.last_seen_at) return `last used ${formatDateTime(session.last_seen_at)}`
  return `started ${formatDateTime(session.created_at)}`
}

export function SignedInDevices() {
  const { data, isLoading, error, refetch, isFetching } = useSessions()
  const endOne = useEndSession()
  const endOthers = useEndOtherSessions()

  const active = (data ?? []).filter((session) => !session.revoked_at)
  const status = isLoading ? 'loading' : error ? 'error' : !data ? 'empty' : 'ready'

  return (
    <Card>
      <CardHeader>
        <CardTitle>Where you are signed in</CardTitle>
        <CardDescription>
          Each device here holds a session of its own. Ending one signs that device out on its next
          request and leaves the others alone.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <ListState
          status={status}
          rows={2}
          noun="your sessions"
          error={error}
          onRetry={() => refetch()}
          retrying={isFetching}
          emptyTitle="No sessions recorded"
          emptyBody="A session appears here each time you sign in."
        >
          <ul className="flex flex-col">
            {(data ?? []).map((session) => (
              <li
                key={session.id}
                className="flex flex-wrap items-center justify-between gap-2 border-t border-line py-2 first:border-t-0"
              >
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    <span className="text-[12px] font-medium text-ink">{deviceName(session.user_agent)}</span>
                    {session.current ? (
                      <span className="rounded-sm border border-line bg-sunken px-1.5 py-0.5 text-[10px] text-ink-3">
                        this device
                      </span>
                    ) : null}
                  </div>
                  <div className="mt-0.5 text-[11px] text-ink-4">
                    {when(session)}
                    {session.ip_address ? ` · ${session.ip_address}` : ''}
                  </div>
                </div>
                {session.revoked_at ? (
                  <span className="text-[11px] text-ink-4">signed out</span>
                ) : (
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={endOne.isPending}
                    onClick={() => endOne.mutate(session.id)}
                  >
                    End session
                  </Button>
                )}
              </li>
            ))}
          </ul>
        </ListState>
        {endOne.error || endOthers.error ? (
          <p role="alert" className="mt-2 text-[12px] text-risk">
            That did not go through. Try again.
          </p>
        ) : null}
      </CardContent>
      {active.length > 1 ? (
        <CardFooter className="justify-end">
          <Button
            size="sm"
            variant="outline"
            disabled={endOthers.isPending}
            onClick={() => endOthers.mutate()}
          >
            {endOthers.isPending ? 'Ending…' : 'End every other session'}
          </Button>
        </CardFooter>
      ) : null}
    </Card>
  )
}
