import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from '@/components/ui/card'
import { ListState } from '@/components/ui/list-state'
import { useBilling, useChangePlan } from '@/hooks/useBilling'
import { errorMessage } from '@/lib/pagination'

/*
  The plan, and how much of it is left.

  Seats are the part a person can act on: how many people are here, how many
  invitations are still waiting for an answer, and how many seats the plan
  covers. A pending invitation holds its seat, so the count here is the same
  count the invitation route refuses on - a screen that said "2 of 3" while the
  next invitation failed would be worse than no screen.

  Pricing is deliberately absent: the numbers are not set, and a "price not set"
  row would be a promise of a feature rather than a fact about this workspace.

  The AI allowance is the deployment's, not the plan's: it comes from the same
  function the AI routes count against, so the number here is the number a
  refusal would name. It used to be the plan's own figure, which no route read.
*/

export function PlanCard() {
  const { data, isLoading, error, refetch, isFetching } = useBilling()
  const changePlan = useChangePlan()

  const status = isLoading ? 'loading' : error ? 'error' : !data ? 'empty' : 'ready'
  const full = Boolean(data && data.seats_left === 0)
  // A workspace that already had more people than its plan covers is not a bug
  // in this screen: it is what happens when plans arrive after the customers.
  // Saying "full" would hide that, so it is named.
  const over = Boolean(data && data.seats_used > data.seats_included)

  // The catalogue arrives cheapest first, so a plan after the current one is a
  // move up, and a move up is a purchase.
  const catalogue = data?.plans ?? []
  const currentIndex = catalogue.findIndex((plan) => plan.current)
  const isUpgrade = (planId: string) =>
    currentIndex >= 0 && catalogue.findIndex((plan) => plan.id === planId) > currentIndex
  const upgrades = catalogue.filter((plan) => !plan.current && isUpgrade(plan.id))

  const moveTo = (planId: string) => {
    changePlan.mutate(planId, {
      onSuccess: (billing) => toast.success(`This business is on ${billing.plan.name} now`),
      onError: (err) => toast.error(errorMessage(err) || 'That plan change did not go through.'),
    })
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Plan and seats</CardTitle>
        <CardDescription>
          How many people this business can hold, counting invitations
        </CardDescription>
      </CardHeader>
      <CardContent>
        <ListState
          status={status}
          rows={2}
          noun="your plan"
          error={error}
          onRetry={() => refetch()}
          retrying={isFetching}
          emptyTitle="No plan on this workspace"
          emptyBody="A workspace gets a plan when it is created."
        >
          <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
            <span className="text-[15px] font-medium text-ink">{data?.plan.name}</span>
            <span className="text-[12px] text-ink-3">
              {data?.seats_used} of {data?.seats_included} seats used
            </span>
            {over ? (
              <span className="rounded-sm border border-line bg-sunken px-1.5 py-0.5 text-[10px] text-ink-2">
                over the limit
              </span>
            ) : full ? (
              <span className="rounded-sm border border-line bg-sunken px-1.5 py-0.5 text-[10px] text-ink-2">
                full
              </span>
            ) : null}
          </div>

          <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-1 text-[12px] sm:grid-cols-4">
            <div>
              <dt className="text-ink-4">People</dt>
              <dd className="text-ink">{data?.seats_people}</dd>
            </div>
            <div>
              <dt className="text-ink-4">Invitations waiting</dt>
              <dd className="text-ink">{data?.seats_pending}</dd>
            </div>
            <div>
              <dt className="text-ink-4">Seats left</dt>
              <dd className="text-ink">{data?.seats_left}</dd>
            </div>
            <div>
              <dt className="text-ink-4">AI answers a day</dt>
              <dd className="text-ink">
                {data?.ai_calls_per_day ? data.ai_calls_per_day : 'No limit'}
              </dd>
            </div>
          </dl>

          <p className="mt-3 text-[12px] text-ink-3">
            {over
              ? `This workspace has more people than the plan covers. Move to a bigger plan, or remove ${
                  (data?.seats_used ?? 0) - (data?.seats_included ?? 0)
                } before adding anybody new.`
              : full
                ? 'Every seat is taken. Move to a bigger plan to add somebody, or end an invitation that has not been accepted.'
                : `There ${data?.seats_left === 1 ? 'is' : 'are'} ${data?.seats_left} seat${
                    data?.seats_left === 1 ? '' : 's'
                  } left on this plan.`}
          </p>
        </ListState>
      </CardContent>
      <CardFooter className="flex flex-col gap-2">
        <div className="flex flex-wrap items-center gap-2">
          {(data?.plans ?? [])
            .filter((plan) => !plan.current && !isUpgrade(plan.id))
            .map((plan) => (
              <Button
                key={plan.id}
                size="sm"
                variant="outline"
                disabled={changePlan.isPending}
                onClick={() => moveTo(plan.id)}
              >
                {changePlan.isPending ? 'Moving…' : `Move to ${plan.name}`}
              </Button>
            ))}
        </div>
        {/* A button that asks the server for something it will refuse is worse
            than no button: it promises work, then answers with an error. Moving
            up is a payment, and this workspace cannot take one here yet, so the
            screen says that instead of offering the move. */}
        {upgrades.length > 0 ? (
          <p className="text-[12px] text-ink-3">
            Moving up to {upgrades.map((plan) => plan.name).join(' or ')} needs a payment, and this
            business cannot take one yet.
          </p>
        ) : null}
      </CardFooter>
    </Card>
  )
}
