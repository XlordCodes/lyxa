import { describe, expect, it } from 'vitest'
import { errorMessage } from './pagination'

/**
 * The reader's job: say what the server said, in words a person can act on.
 *
 * The failure this file exists for is the sentence that names nothing. A 422
 * answers with the envelope "Some fields need fixing." - a sentence, and not a
 * useful one, because the person still cannot tell which field. The field list
 * is right there in the same body; the reader now reads it first.
 */

function axiosError(status: number, data: unknown, message = `Request failed with status code ${status}`) {
  return { isAxiosError: true, message, response: { status, data } }
}

describe('the sentence a failed request puts on screen', () => {
  it('names the fields a 422 refused, not just that some need fixing', () => {
    const error = axiosError(422, {
      error: {
        code: 'validation_error',
        message: 'Some fields need fixing.',
        fields: [
          { field: 'sku', message: 'String should have at most 40 characters', type: 'string_too_long' },
          { field: 'price', message: 'Input should be greater than 0', type: 'greater_than' },
        ],
      },
    })

    const sentence = errorMessage(error)

    expect(sentence).toContain('sku: string should have at most 40 characters')
    expect(sentence).toContain('price: input should be greater than 0')
    // The sentence that names nothing is not the answer when the fields are known.
    expect(sentence).not.toBe('Some fields need fixing.')
  })

  it('names a field the server gave no message for', () => {
    const error = axiosError(422, {
      error: { message: 'Some fields need fixing.', fields: [{ field: 'due_date' }] },
    })

    const sentence = errorMessage(error)

    expect(sentence).toContain('due_date: needs a different value')
  })

  it('shows the server’s sentence for a refusal that carries one', () => {
    const error = axiosError(400, {
      error: { code: 'not_on_whatsapp', message: '919444285541 is not on WhatsApp, so nothing was delivered.' },
    })

    expect(errorMessage(error)).toBe('919444285541 is not on WhatsApp, so nothing was delivered.')
  })

  it('keeps the envelope sentence for a 503, which says which capability is missing', () => {
    const error = axiosError(503, {
      error: { message: 'AI Service not configured. Add a key in Settings to use it.' },
    })

    expect(errorMessage(error)).toBe('AI Service not configured. Add a key in Settings to use it.')
  })

  it('says a timeout was a timeout, and that nothing changed', () => {
    const error = { code: 'ECONNABORTED', message: 'timeout of 20000ms exceeded' }

    const sentence = errorMessage(error)

    expect(sentence).toContain('did not answer within 20 seconds')
    expect(sentence).toContain('Nothing was changed.')
  })

  it('says a request that never reached the server never reached it', () => {
    expect(errorMessage({ code: 'ERR_NETWORK', message: 'Network Error' })).toBe(
      "Couldn't reach the server. Check the connection, then try again.",
    )
  })
})
