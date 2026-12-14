import { readFileSync } from 'node:fs'
import { join } from 'node:path'

import { describe, expect, it } from 'vitest'

import {
  initTelemetry,
  MESSAGE_SELECTORS,
  MASKING,
  REVIEWED_RECORDERS,
  UnsafeRecorder,
} from '../lib/telemetry'

/** The packages that record a session. A prefix match is enough: they rename. */
const RECORDING_PACKAGES = [
  'posthog',
  'rrweb',
  '@sentry/replay',
  '@sentry/browser',
  'logrocket',
  'fullstory',
  '@fullstory',
  'mixpanel',
  'amplitude',
  'heap',
  'clarity',
  '@microsoft/clarity',
]

function installedRecordingPackages(): string[] {
  const manifest = JSON.parse(
    readFileSync(join(process.cwd(), 'package.json'), 'utf8')
  ) as { dependencies?: Record<string, string>; devDependencies?: Record<string, string> }
  const installed = Object.keys({ ...manifest.dependencies, ...manifest.devDependencies })
  return installed.filter((name) =>
    RECORDING_PACKAGES.some((prefix) => name === prefix || name.startsWith(`${prefix}/`) || name.startsWith(prefix))
  )
}

describe('the telemetry door', () => {
  it('does nothing when no recorder is configured', () => {
    expect(() => initTelemetry()).not.toThrow()
  })

  it('refuses a recorder that would capture the text on screen', () => {
    expect(() =>
      initTelemetry({ name: 'posthog', options: { maskAllInputs: true, blockSelector: MESSAGE_SELECTORS.join(',') } })
    ).toThrow(UnsafeRecorder)
  })

  it('refuses a recorder that would capture what people type', () => {
    expect(() =>
      initTelemetry({ name: 'posthog', options: { maskAllText: true, blockSelector: MESSAGE_SELECTORS.join(',') } })
    ).toThrow(UnsafeRecorder)
  })

  it('refuses a recorder that does not block the message panes', () => {
    expect(() =>
      initTelemetry({ name: 'posthog', options: { maskAllText: true, maskAllInputs: true, blockSelector: '#nothing' } })
    ).toThrow(UnsafeRecorder)
  })

  it('starts a recorder that masks text, inputs and the message panes', () => {
    expect(() =>
      initTelemetry({
        name: 'posthog',
        options: { ...MASKING, blockSelector: MESSAGE_SELECTORS.join(',') },
      })
    ).not.toThrow()
  })

  it('has a reviewed entry for every recording package that is installed', () => {
    const installed = installedRecordingPackages()
    const unreviewed = installed.filter((name) => !REVIEWED_RECORDERS.includes(name))
    expect(
      unreviewed,
      `These packages record sessions and are not reviewed in src/lib/telemetry.ts: ${unreviewed.join(', ')}. ` +
        'Add each one to REVIEWED_RECORDERS after checking its masking options, and start it through initTelemetry.'
    ).toEqual([])
  })
})
