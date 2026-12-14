/**
 * The only door a replay or analytics tool may come through.
 *
 * Nothing is installed today. That is an absence, not a control: the next
 * person who adds PostHog or Sentry replay gets a session recording of a
 * workspace's inbox by default, because every one of these tools records text
 * unless it is told not to. This module is the control. It refuses to start a
 * recorder that is not masking, and it refuses to record the surfaces that hold
 * a customer's words.
 */

/** A replay tool's own idea of a configuration, kept loose on purpose. */
export type RecorderOptions = Record<string, unknown>

export type Recorder = {
  name: string
  options: RecorderOptions
}

/**
 * The settings a recorder must carry. `maskAllText` and `maskAllInputs` are the
 * two that stop a customer's message and a phone number being recorded as
 * text; the selector list is what the message panes mark themselves with, so a
 * recorder can block the whole element rather than relying on masking.
 */
export const MASKING = {
  maskAllText: true,
  maskAllInputs: true,
} as const

/**
 * What a message-bearing element marks itself with. A recorder must block these
 * outright: masking replaces text with asterisks, blocking keeps the element
 * out of the recording at all, and a thread pane has layout worth not keeping.
 */
export const MESSAGE_SELECTORS = ['[data-message-body]', '[data-thread-pane]'] as const

/**
 * The recorders somebody has actually reviewed, with their masking settings
 * checked against this file. Empty, because nothing is installed.
 *
 * Adding a replay or analytics package to package.json without adding it here
 * fails `src/test/telemetry.test.ts`, which is the point: the decision to record
 * people's screens should be made once, on purpose, in a file that says what
 * the tool is allowed to keep.
 */
export const REVIEWED_RECORDERS: readonly string[] = []

export class UnsafeRecorder extends Error {
  constructor(message: string) {
    super(message)
    this.name = 'UnsafeRecorder'
  }
}

export function assertSafeRecorder(recorder: Recorder): void {
  const { name, options } = recorder
  if (options.maskAllText !== true) {
    throw new UnsafeRecorder(
      `${name} would record the text of customer messages. Set maskAllText: true.`
    )
  }
  if (options.maskAllInputs !== true) {
    throw new UnsafeRecorder(
      `${name} would record what people type, including phone numbers. Set maskAllInputs: true.`
    )
  }
  const blocked = String(options.blockSelector ?? '')
  const missing = MESSAGE_SELECTORS.filter((selector) => !blocked.includes(selector))
  if (missing.length > 0) {
    throw new UnsafeRecorder(
      `${name} would record the message panes. Add ${missing.join(', ')} to blockSelector.`
    )
  }
}

/**
 * Start a recorder, or refuse to.
 *
 * Called with nothing - which is what the app does today - this does nothing at
 * all. Called with a recorder it has not cleared, it throws rather than starting
 * something that records a customer's words.
 */
export function initTelemetry(recorder?: Recorder): void {
  if (!recorder) return
  assertSafeRecorder(recorder)
  // A cleared recorder would be started here. Nothing is installed, so there is
  // nothing to start: the guard above is the whole point of this module today.
}
