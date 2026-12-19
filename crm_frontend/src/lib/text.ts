/**
 * A value from the API, as text for a screen.
 *
 * The tenant response is untyped (`useTenant` hands back whatever the body was),
 * so a retention setting arrives as `any`. This says what a form field needs:
 * a number or a string prints, anything else falls back. It lives here rather
 * than in the page because `String(unknownValue)` inside a page is exactly what
 * the transport-words rule is for - and a helper in the UI path would only move
 * the problem one file along.
 *
 * This is not an error reader. A failure a person reads still goes through
 * errorMessage().
 */
export function asText(value: unknown, fallback = ''): string {
  if (typeof value === 'number') return String(value)
  if (typeof value === 'string') return value
  return fallback
}
