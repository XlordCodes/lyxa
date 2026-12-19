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
  it('names the fields a 422 refused, in words rather than Pydantic\'s', () => {
    const error = axiosError(422, {
      error: {
        code: 'validation_error',
        message: 'Some fields need fixing.',
        fields: [
          { field: 'sku', message: 'String should have at most 40 characters', type: 'string_too_long', limit: 40 },
          { field: 'price', message: 'Input should be greater than 0', type: 'greater_than', limit: 0 },
          { field: 'due_date', message: 'Input should be a valid date', type: 'date_parsing' },
        ],
      },
    })

    const sentence = errorMessage(error)

    expect(sentence).toBe(
      'Some fields need fixing. Sku: use 40 characters or fewer. Price: must be more than 0. Due date: pick a date.',
    )
    // The sentence that names nothing is not the answer when the fields are known.
    expect(sentence).not.toBe('Some fields need fixing.')
    // And no type names: "string", "input", "valid" are the model's words.
    expect(sentence).not.toMatch(/string|input|pydantic/i)
  })

  it('keeps the server\'s own sentence when a validator wrote one', () => {
    // The inverse of the class, in the one place it applies: a value_error is
    // prose somebody wrote on purpose, and replacing it with "needs a different
    // value" throws away the only actionable words in the response.
    const error = axiosError(422, {
      error: {
        message: 'Some fields need fixing.',
        fields: [
          {
            field: 'phone',
            type: 'value_error',
            message: 'Value error, A phone number is digits, spaces, dashes, brackets and one leading plus.',
          },
        ],
      },
    })

    expect(errorMessage(error)).toBe(
      'Some fields need fixing. Phone: a phone number is digits, spaces, dashes, brackets and one leading plus.',
    )
  })

  it('says the email sentence in exactly these words', () => {
    // Pinned because the useful half is a decision: the auditor wanted only
    // "must have an @-sign", and the product keeps the fuller sentence. Without
    // this test the trimming can be removed and the suite stays green.
    const error = axiosError(422, {
      error: {
        message: 'Some fields need fixing.',
        fields: [
          {
            field: 'email',
            type: 'value_error',
            message: 'value is not a valid email address: An email address must have an @-sign.',
          },
        ],
      },
    })

    expect(errorMessage(error)).toBe(
      'Some fields need fixing. Email: an email address must have an @-sign.',
    )
  })

  it('says how many items a list needs', () => {
    const error = axiosError(422, {
      error: {
        message: 'Some fields need fixing.',
        fields: [{ field: 'items', type: 'too_short', message: 'List should have at least 1 item', limit: 1 }],
      },
    })

    expect(errorMessage(error)).toBe('Some fields need fixing. Items: use at least 1 item.')
  })

  it('names a field whose constraint it does not know, without printing a type', () => {
    const error = axiosError(422, {
      error: {
        message: 'Some fields need fixing.',
        fields: [{ field: 'gstin', message: 'Not a shape we recognise', type: 'something_new' }],
      },
    })

    const sentence = errorMessage(error)

    expect(sentence).toBe('Some fields need fixing. Gstin: needs a different value.')
    expect(sentence).not.toMatch(/pydantic|should/i)
  })

  it('uses a top-level message when the body carries one', () => {
    // Not the envelope, but the server's own sentence all the same. Answering
    // "Request failed with status code 400" here is the swallow this reader
    // exists to prevent.
    const error = axiosError(400, {
      message: 'The file has 3 rows with no phone number. Add one to each row, or remove them.',
    })

    expect(errorMessage(error)).toBe(
      'The file has 3 rows with no phone number. Add one to each row, or remove them.',
    )
  })

  it('names a field the server sent nothing about', () => {
    const error = axiosError(422, {
      error: { message: 'Some fields need fixing.', fields: [{ field: 'due_date' }] },
    })

    const sentence = errorMessage(error)

    expect(sentence).toContain('Due date: needs a different value')
  })

  it('shows the server’s sentence for a refusal that carries one', () => {
    const error = axiosError(400, {
      error: { code: 'not_on_whatsapp', message: '919000000001 is not on WhatsApp, so nothing was delivered.' },
    })

    expect(errorMessage(error)).toBe('919000000001 is not on WhatsApp, so nothing was delivered.')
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
