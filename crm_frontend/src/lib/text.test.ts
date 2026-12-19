import { describe, expect, it } from 'vitest'
import { asText } from './text'

/**
 * asText is a seam, and a seam is safe only while it is tested.
 *
 * It exists because useTenant hands back an untyped body, so a form field can
 * arrive as `any`. It prints numbers and strings and falls back for everything
 * else - which means it cannot put an error's words on a screen today. The day
 * somebody adds an `instanceof Error` branch to be helpful, this test says no.
 */
describe('asText', () => {
  it('prints a number or a string', () => {
    expect(asText(40)).toBe('40')
    expect(asText('40')).toBe('40')
  })

  it('falls back for anything else, including an error', () => {
    expect(asText(undefined, '24')).toBe('24')
    expect(asText(null)).toBe('')
    // The whole point: an error's message is not text for a form field.
    expect(asText(new Error('Request failed with status code 400'))).toBe('')
    expect(asText({ message: 'Request failed with status code 400' })).toBe('')
  })
})
