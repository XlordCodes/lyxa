/**
 * The class: a surface that shows the transport's words instead of the server's.
 *
 * A request that fails arrives as an Error whose `message` is written by the
 * transport, not by the product: "Request failed with status code 400",
 * "Network Error". Reading it - or stringifying the whole error, or putting it
 * in a template literal - puts that sentence in front of a person and hides the
 * one the server wrote for them, which lives under `response.data.error.message`
 * (or the older `response.data.detail`, or the field list on a 422).
 *
 * This rule bans the ACCESS rather than one spelling of it, so the evasions a
 * careful developer writes next are covered: `err.message`, `err?.message`,
 * `err["message"]`, `(err as any).message`, `String(e)`, and `${err}` in a
 * template. A grep for `.message` catches two of those. A rule that reads the
 * type catches all of them, because it asks what the value is rather than what
 * the text looks like.
 *
 * The reader that is allowed to look is lib/pagination.ts errorMessage(); it is
 * exempted in eslint.config.js, as is the render-error boundary, whose errors
 * are React's own and were never a request a server answered.
 *
 * One thing this rule cannot see, and the grep test in
 * src/lib/no-transport-words.test.ts is kept as the cheap first net for it: a
 * file that does not parse is never linted, so neither check can speak about it.
 * The gate's frontend build is what catches that, which is why it is a slice.
 */

const TRANSPORT_TYPES = new Set([
  'Error',
  'AxiosError',
  'any',
  'unknown',
  'never',
])

function typeName(type) {
  if (!type) return ''
  const symbol = type.getSymbol?.() ?? type.aliasSymbol
  const name = symbol?.getName?.() ?? ''
  // AxiosError<T> keeps its name on the symbol; a union or intersection has
  // none, so each part is asked separately by the caller.
  if (name) return name
  return type.isUnion?.() ? '' : ''
}

// TypeFlags.Any and TypeFlags.Unknown. A value the compiler cannot name is the
// most dangerous one to read a sentence off: it is what a catch parameter is,
// what an untyped promise rejects with, and what `as any` produces.
const FLAG_ANY = 1
const FLAG_UNKNOWN = 2

function isBareUnknown(type) {
  if (!type) return false
  return Boolean(type.flags & (FLAG_ANY | FLAG_UNKNOWN))
}

function isTransportValue(type) {
  if (!type) return false
  if (type.flags & (FLAG_ANY | FLAG_UNKNOWN)) return true
  if (type.isUnion?.()) return type.types.some(isTransportValue)
  if (type.isIntersection?.()) return type.types.some(isTransportValue)
  return TRANSPORT_TYPES.has(typeName(type))
}

const MESSAGE =
  'This reads the error transport\'s own words ("Request failed with status code 400") instead of the sentence the server wrote. Use errorMessage() from \'@/lib/pagination\'.'

export default {
  meta: {
    type: 'problem',
    docs: {
      description:
        'A failure shown to a person comes from the server, never from the transport',
    },
    schema: [],
    messages: { transport: MESSAGE },
  },

  create(context) {
    const services = context.sourceCode?.parserServices
    if (!services?.program) return {}
    const typeAt = (node) => services.getTypeAtLocation(node)

    // A caught value is the one thing a person is most likely to stringify:
    // `catch (e) { return String(e) }` renders "Error: Request failed with
    // status code 400". In a strict TypeScript project that value is `unknown`,
    // and so is a map entry or a header, which are not errors at all - so the
    // type alone cannot tell them apart. The catch parameter can, and the
    // traversal reaches the CatchClause before anything in its body.
    const caught = new Set()

    function report(node) {
      context.report({ node, messageId: 'transport' })
    }

    // The value under a cast, an optional chain or a pair of brackets is still
    // the caught value: (err as any).message, err?.message, (e!).message.
    function rootIdentifier(node) {
      let current = node
      while (current) {
        switch (current.type) {
          case 'Identifier':
            return current
          case 'TSAsExpression':
          case 'TSNonNullExpression':
          case 'TSTypeAssertion':
          case 'ChainExpression':
          case 'ParenthesizedExpression':
            current = current.expression
            break
          default:
            return null
        }
      }
      return null
    }

    function isCaught(node) {
      if (node.type === 'Identifier') return caught.has(node.name)
      const root = rootIdentifier(node)
      return Boolean(root && caught.has(root.name))
    }

    function looksLikeAnError(type) {
      return isTransportValue(type) && !isBareUnknown(type)
    }

    return {
      CatchClause(node) {
        if (node.param?.type === 'Identifier') caught.add(node.param.name)
      },

      // `.catch((err) => ...)` is not a CatchClause and its parameter is typed
      // any, so it needs naming to be recognised. This is a heuristic on the
      // name, used only where the type says nothing - the type is still what
      // decides for every other value.
      'FunctionExpression, ArrowFunctionExpression'(node) {
        for (const param of node.params) {
          if (param.type !== 'Identifier') continue
          if (!/^(e|err|error|ex|caught|reason|failure)$/i.test(param.name)) continue
          if (isTransportValue(typeAt(param))) caught.add(param.name)
        }
      },
      'CatchClause:exit'(node) {
        if (node.param?.type === 'Identifier') caught.delete(node.param.name)
      },

      // err.message, err?.message, (err as any).message
      "MemberExpression[property.name='message']"(node) {
        const type = typeAt(node.object)
        // A value typed Error/AxiosError is an error whatever else it is. A
        // value typed any/unknown is only an error when it is the caught one -
        // `response.data?.message` is the server's own sentence, and reporting
        // it would push people to stop reading the response at all.
        if (looksLikeAnError(type) || (isTransportValue(type) && isCaught(node.object))) {
          report(node)
        }
      },

      // err["message"]
      'MemberExpression[computed=true]'(node) {
        const key = node.property
        if (key.type !== 'Literal' || key.value !== 'message') return
        const type = typeAt(node.object)
        if (looksLikeAnError(type) || (isTransportValue(type) && isCaught(node.object))) {
          report(node)
        }
      },

      // String(e) - "Error: Request failed with status code 400"
      "CallExpression[callee.name='String']"(node) {
        const argument = node.arguments[0]
        if (!argument) return
        if (looksLikeAnError(typeAt(argument)) || isCaught(argument)) report(node)
      },

      // `${err}` and `${err.message}` inside a larger sentence
      'TemplateLiteral > .expressions'(node) {
        if (looksLikeAnError(typeAt(node)) || isCaught(node)) report(node)
      },
    }
  },
}
